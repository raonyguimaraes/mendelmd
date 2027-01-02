import json
import logging

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db import transaction
from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import Conversation, Message
from .agents import ChatNotConfigured, claude_reply_text, claude_stream, dispatch, uses_ai

log = logging.getLogger(__name__)


@login_required
def index(request):
    # Auto-create a conversation on first visit. The per-user row lock stops two
    # simultaneous first visits from creating two conversations.
    with transaction.atomic():
        User.objects.select_for_update().get(pk=request.user.pk)
        conv = Conversation.objects.filter(user=request.user).first()
        if conv is None:
            conv = Conversation.objects.create(user=request.user)
    return redirect('chat_conversation', conversation_id=conv.id)


@login_required
def conversation(request, conversation_id):
    conv = get_object_or_404(Conversation, pk=conversation_id, user=request.user)
    conversations = Conversation.objects.filter(user=request.user)
    return render(request, 'chat/chat.html', {
        'conversation': conv,
        'conversations': conversations,
        'messages': conv.messages.all(),
    })


@login_required
@require_POST
def new_conversation(request):
    conv = Conversation.objects.create(user=request.user, title='New conversation')
    return redirect('chat_conversation', conversation_id=conv.id)


def ai_messages_today(user):
    since = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return Message.objects.filter(conversation__user=user, role='user', agent='claude',
                                  created_at__gte=since).count()


def _title_if_first(conv, content):
    if conv.messages.filter(role='user').count() == 1:
        conv.title = content[:60]
    conv.save()  # bumps updated_at so the conversation list stays in order


@login_required
@require_POST
def send_message(request, conversation_id):
    conv = get_object_or_404(Conversation, pk=conversation_id, user=request.user)
    content = request.POST.get('content', '').strip()
    if not content:
        return JsonResponse({'error': 'empty'}, status=400)
    if len(content) > settings.CHAT_MAX_CHARS:
        return _notice('Message too long (max %d characters).' % settings.CHAT_MAX_CHARS)

    ai = uses_ai(content)
    # Serialize this user's sends (the per-user row lock is held only around the check and
    # the insert, not during the AI call) so two tabs cannot both slip past the daily limit.
    with transaction.atomic():
        User.objects.select_for_update().get(pk=request.user.pk)
        if ai and ai_messages_today(request.user) >= settings.CHAT_DAILY_LIMIT:
            return _notice('Daily limit reached (%d AI messages per day). It resets at midnight UTC.'
                           % settings.CHAT_DAILY_LIMIT)
        user_msg = Message.objects.create(conversation=conv, role='user', agent='claude' if ai else 'annotation',
                                          content=content)
    if not ai:
        agent, reply = dispatch(content, request.user)
        msg = Message.objects.create(conversation=conv, role='assistant', agent=agent, content=reply)
        _title_if_first(conv, content)
        return JsonResponse({'message': msg.to_dict()})

    # Open the stream before replying, so a missing key or an immediate API error can still come
    # back as a plain JSON notice (nothing streamed yet).
    try:
        stream_cm = claude_stream(conv)
        stream = stream_cm.__enter__()
    except ChatNotConfigured:
        user_msg.delete()  # a failed AI call must not stay in the history or count toward the limit
        return _notice('The AI assistant is not configured on this server yet.')
    except Exception:
        log.exception('chat reply failed (conversation %s)', conv.id)
        user_msg.delete()
        return _notice('The assistant could not answer just now. Please try again in a minute.')
    response = StreamingHttpResponse(_stream_events(stream_cm, stream, conv, user_msg, content),
                                     content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache'
    response['X-Accel-Buffering'] = 'no'  # nginx: forward each chunk as it arrives, do not buffer
    return response


def _sse(event, data):
    return 'event: %s\ndata: %s\n\n' % (event, json.dumps(data))


def _stream_events(stream_cm, stream, conv, user_msg, content):
    """Server-sent events for one streamed Claude reply: delta* then done, or error."""
    parts = []
    try:
        try:
            for text in stream.text_stream:
                parts.append(text)
                yield _sse('delta', {'text': text})
            final = stream.get_final_message()
        finally:
            stream_cm.__exit__(None, None, None)
    except Exception:
        log.exception('chat stream failed (conversation %s)', conv.id)
        partial = ''.join(parts).rstrip()
        if partial:  # keep what the user already saw, marked as cut off
            msg = Message.objects.create(conversation=conv, role='assistant', agent='claude',
                                         content=partial + '\n\n[Reply interrupted — connection lost.]')
            _title_if_first(conv, content)
            yield _sse('done', {'message': msg.to_dict()})
        else:
            user_msg.delete()
            yield _sse('error', {'content': 'The assistant could not answer just now. Please try again in a minute.'})
        return
    msg = Message.objects.create(conversation=conv, role='assistant', agent='claude',
                                 content=claude_reply_text(final))
    _title_if_first(conv, content)
    yield _sse('done', {'message': msg.to_dict()})


def _notice(text):
    """A red system bubble for the user; never saved to the conversation."""
    return JsonResponse({'message': {'id': 'notice', 'role': 'system', 'agent': '', 'content': text,
                                     'created_at': ''}})


@login_required
def poll_messages(request, conversation_id):
    conv = get_object_or_404(Conversation, pk=conversation_id, user=request.user)
    try:
        since_id = int(request.GET.get('since', 0))
    except ValueError:
        since_id = 0
    msgs = conv.messages.filter(id__gt=since_id)
    return JsonResponse({'messages': [m.to_dict() for m in msgs]})
