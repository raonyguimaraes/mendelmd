import logging

from django.conf import settings
from django.utils import timezone
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from .models import Conversation, Message
from .agents import ChatNotConfigured, dispatch, uses_ai

log = logging.getLogger(__name__)


@login_required
def index(request):
    conversations = Conversation.objects.filter(user=request.user)
    # Auto-create a conversation on first visit
    if not conversations.exists():
        conv = Conversation.objects.create(user=request.user)
    else:
        conv = conversations.first()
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


@login_required
@require_POST
def send_message(request, conversation_id):
    conv = get_object_or_404(Conversation, pk=conversation_id, user=request.user)
    content = request.POST.get('content', '').strip()
    if not content:
        return JsonResponse({'error': 'empty'}, status=400)
    if len(content) > settings.CHAT_MAX_CHARS:
        return _system(conv, 'Message too long (max %d characters).' % settings.CHAT_MAX_CHARS, save=False)

    ai = uses_ai(content)
    if ai and ai_messages_today(request.user) >= settings.CHAT_DAILY_LIMIT:
        return _system(conv, 'Daily limit reached (%d AI messages per day). It resets at midnight UTC.'
                       % settings.CHAT_DAILY_LIMIT, save=False)

    Message.objects.create(conversation=conv, role='user', agent='claude' if ai else 'annotation',
                           content=content)
    try:
        agent, reply = dispatch(content, conv, request.user)
    except ChatNotConfigured:
        return _system(conv, 'The AI assistant is not configured on this server yet.')
    except Exception:
        log.exception('chat reply failed (conversation %s)', conv.id)
        return _system(conv, 'The assistant could not answer just now. Please try again in a minute.')
    msg = Message.objects.create(conversation=conv, role='assistant', agent=agent, content=reply)
    if conv.messages.filter(role='user').count() == 1:
        conv.title = content[:60]
    conv.save()  # bumps updated_at so the conversation list stays in order
    return JsonResponse({'message': msg.to_dict()})


def _system(conv, text, save=True):
    if save:
        msg = Message.objects.create(conversation=conv, role='system', agent='claude', content=text)
        return JsonResponse({'message': msg.to_dict()})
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
