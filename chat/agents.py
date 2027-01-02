"""Chat backends: DeepSeek (chat-completions API, streamed) and a small /annotate status helper.

Only the text a user types in the chat is sent to the DeepSeek API. No genome, VCF or
sample data is attached. Cost is bounded by settings.CHAT_DAILY_LIMIT messages per user per day.
"""
import json
import logging
import os
from types import SimpleNamespace

import requests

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
DEEPSEEK_URL = 'https://api.deepseek.com/chat/completions'
AGENT = 'claude'  # the stored agent id for AI replies (kept for existing rows/limits)


class ChatNotConfigured(Exception):
    pass


class ChatStreamError(Exception):
    pass


def _api_key():
    key = os.environ.get('DEEPSEEK_API_KEY')
    if not key:
        raise ChatNotConfigured()
    return key


def _history(conversation):
    # Only AI turns: /annotate commands and replies (sample names, statuses) never go to the API.
    msgs = list(conversation.messages.filter(role__in=('user', 'assistant'), agent=AGENT)
                .order_by('-created_at', '-id')[:HISTORY_MESSAGES + 1])
    msgs.reverse()
    history = [{'role': m.role, 'content': m.content} for m in msgs]
    while history and history[0]['role'] != 'user':  # keep the conversation starting with a user turn
        history.pop(0)
    return history


class _StreamResponse:
    """One streamed DeepSeek reply: text_stream yields the content deltas (reasoning_content is
    ignored), get_final_message() returns the accumulated reply for reply_text()."""

    def __init__(self, resp):
        self._resp = resp
        self._parts = []
        self._finish_reason = None

    @property
    def text_stream(self):
        for line in self._resp.iter_lines(decode_unicode=True):
            if not line or not line.startswith('data:'):
                continue
            data = line[5:].strip()
            if data == '[DONE]':
                break
            try:
                chunk = json.loads(data)
            except ValueError:
                continue
            choice = (chunk.get('choices') or [{}])[0]
            piece = (choice.get('delta') or {}).get('content')
            if piece:
                self._parts.append(piece)
                yield piece
            if choice.get('finish_reason'):
                self._finish_reason = choice['finish_reason']

    def get_final_message(self):
        stop = 'max_tokens' if self._finish_reason == 'length' else 'end_turn'
        return SimpleNamespace(stop_reason=stop,
                               content=[SimpleNamespace(type='text', text=''.join(self._parts))])

    def close(self):
        self._resp.close()


class _StreamContext:
    """Context manager returned by chat_stream(); opens the HTTP request on __enter__."""

    def __init__(self, conversation, key):
        self._conversation = conversation
        self._key = key
        self._stream = None

    def __enter__(self):
        payload = {
            'model': settings.CHAT_MODEL,
            'messages': [{'role': 'system', 'content': SYSTEM_PROMPT}] + _history(self._conversation),
            'stream': True,
            'max_tokens': settings.CHAT_MAX_TOKENS,
            'reasoning_effort': settings.CHAT_REASONING_EFFORT,
        }
        # Must finish well inside gunicorn's 120 s worker timeout (--timeout 120, 3 sync workers):
        # one request, no retry, 60 s read timeout, bounded output.
        resp = requests.post(DEEPSEEK_URL, json=payload, stream=True, timeout=(10, 60),
                             headers={'Authorization': 'Bearer ' + self._key})
        if resp.status_code != 200:
            resp.close()
            raise ChatStreamError('DeepSeek API returned HTTP %s' % resp.status_code)
        self._stream = _StreamResponse(resp)
        return self._stream

    def __exit__(self, *exc):
        if self._stream is not None:
            self._stream.close()
        return False


def chat_stream(conversation):
    """Streamed reply to the conversation whose last message is the user's new message.

    Returns a context manager: ``with chat_stream(conv) as stream: stream.text_stream ...``.
    Entering it sends the request (API errors surface there); ChatNotConfigured is raised first
    when no key is set. The stored text comes from ``reply_text(stream.get_final_message())``.
    """
    return _StreamContext(conversation, _api_key())


def reply_text(response):
    """The text to store for a finished response (cut-short marker, empty reply)."""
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
