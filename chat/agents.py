"""Chat backends: Claude (Anthropic API, streamed) and a small /annotate status helper.

Only the text a user types in the chat is sent to the Anthropic API. No genome, VCF or
sample data is attached. Cost is bounded by settings.CHAT_DAILY_LIMIT messages per user per day.
"""
import json
import logging
import os

from django.conf import settings
from django.utils.text import slugify

from individuals.models import Individual

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    'You are the assistant inside Mendel,MD, a web platform where researchers and clinicians upload '
    'VCF files, annotate them, and filter variants to find disease-causing candidates. Help with variant '
    'interpretation concepts, bioinformatics questions and how to use the platform. You cannot see the '
    "user's samples or files; if they need sample-specific facts, ask them to paste the relevant details. "
    'Be concise and accurate, and say when something needs confirmation by a clinical geneticist.'
)
HISTORY_MESSAGES = 20  # earlier turns sent with each request (text only)

_client = None


class ChatNotConfigured(Exception):
    pass


def _get_client():
    global _client
    if _client is None:
        if not os.environ.get('ANTHROPIC_API_KEY'):
            raise ChatNotConfigured()
        import anthropic
        # Must finish well inside gunicorn's 120 s worker timeout (--timeout 120, 3 sync workers):
        # 60 s per request and NO retry, so the worst case is ~60 s. (90 s + 1 retry could run ~180 s
        # and the worker would be killed first, or three slow chats would hold all three workers.)
        _client = anthropic.Anthropic(timeout=60.0, max_retries=0)
    return _client


def _history(conversation):
    # Only Claude turns: /annotate commands and replies (sample names, statuses) never go to the API.
    msgs = list(conversation.messages.filter(role__in=('user', 'assistant'), agent='claude')
                .order_by('-created_at', '-id')[:HISTORY_MESSAGES + 1])
    msgs.reverse()
    history = [{'role': m.role, 'content': m.content} for m in msgs]
    while history and history[0]['role'] != 'user':  # the API requires a user turn first
        history.pop(0)
    return history


def claude_stream(conversation):
    """Open a streamed reply to the conversation whose last message is the user's new message.

    Returns the SDK's stream context manager: ``with cm as stream: stream.text_stream ...``.
    Entering it sends the request (API errors surface there); ChatNotConfigured is raised first
    when no key is set. The last message is read with ``stream.get_final_message()``.
    """
    client = _get_client()
    return client.beta.messages.stream(
        model=settings.CHAT_MODEL,
        max_tokens=16000,
        output_config={'effort': 'low'},
        betas=['server-side-fallback-2026-07-01'],
        fallbacks='default',
        system=SYSTEM_PROMPT,
        messages=_history(conversation),
    )


def claude_reply_text(response):
    """The text to store for a finished response (refusal, cut-short marker, empty reply)."""
    if response.stop_reason == 'refusal':
        return "Sorry, I can't help with that request."
    text = '\n'.join(b.text for b in response.content if b.type == 'text').strip()
    if response.stop_reason == 'max_tokens':
        text += '\n\n[Reply cut short: too long.]'
    return text or '(no reply)'


def run_annotation_agent(command, user):
    parts = command.strip().split()
    sub = parts[0].lower() if parts else ''
    if sub == 'list':
        individuals = Individual.objects.filter(user=user).order_by('-id')[:10]
        if not individuals:
            return 'No individuals found.'
        return '\n'.join(['Recent individuals:'] +
                         ['  #%s %s - status: %s' % (i.id, i.name, i.status) for i in individuals])
    if sub == 'status' and len(parts) >= 2:
        try:
            ind = Individual.objects.get(pk=int(parts[1]), user=user)
        except (ValueError, Individual.DoesNotExist):
            return 'Individual #%s not found.' % parts[1]
        progress_path = os.path.join(settings.BASE_DIR, 'genomes', slugify(ind.user.username), str(ind.id),
                                     'annotation.progress.json')
        progress = {}
        try:
            with open(progress_path) as f:
                progress = json.load(f)
        except (OSError, ValueError):
            pass
        return ('Individual #%s - %s\n  Status : %s\n  Stage  : %s\n  Percent: %s%%\n  Message: %s'
                % (ind.id, ind.name, ind.status, progress.get('stage') or ind.status,
                   progress.get('percent', 0) or 0, progress.get('message', '')))
    return ('Annotation commands:\n'
            '  /annotate list          - list your recent individuals\n'
            '  /annotate status <id>   - annotation progress for one of your individuals')


HELP = ('Ask anything about variants, genetics or using Mendel,MD.\n'
        '/annotate list, /annotate status <id> - check your samples (does not use the AI).\n'
        'Your samples are never sent to the AI; only what you type here is.')


def dispatch(user_message, user):
    """Local commands that never call the AI (/annotate, /help). Returns (agent, reply)."""
    msg = user_message.strip()
    if msg.startswith('/annotate'):
        return 'annotation', run_annotation_agent(msg[len('/annotate'):], user)
    return 'annotation', HELP


def uses_ai(user_message):
    return not user_message.strip().startswith(('/annotate', '/help'))
