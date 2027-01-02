import json
import os
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from chat import agents
from chat.models import Conversation, Message


def fake_response(text='Hi there', stop_reason='end_turn'):
    return SimpleNamespace(stop_reason=stop_reason,
                           content=[SimpleNamespace(type='thinking', thinking=''),
                                    SimpleNamespace(type='text', text=text)])


class FakeStream:
    """Stands in for anthropic's BetaMessageStream: text_stream yields the deltas (an Exception
    item is raised instead), get_final_message returns the accumulated message."""

    def __init__(self, chunks, final):
        self._chunks = chunks
        self._final = final

    @property
    def text_stream(self):
        for c in self._chunks:
            if isinstance(c, Exception):
                raise c
            yield c

    def get_final_message(self):
        return self._final


class FakeStreamManager:
    def __init__(self, stream=None, enter_error=None):
        self.stream = stream
        self.enter_error = enter_error
        self.exited = False

    def __enter__(self):
        if self.enter_error is not None:
            raise self.enter_error
        return self.stream

    def __exit__(self, *exc):
        self.exited = True
        return False


@override_settings(CHAT_DAILY_LIMIT=2, CHAT_MODEL='claude-opus-5-5')
class ChatTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('alice', 'a@example.org', 'pw-alice-123')
        self.other = User.objects.create_user('bob', 'b@example.org', 'pw-bob-123')
        self.conv = Conversation.objects.create(user=self.user)
        self.client.force_login(self.user)
        self.api = mock.MagicMock()
        self.set_stream(['Hi ', 'there'], fake_response('Hi there'))
        p = mock.patch.object(agents, '_get_client', return_value=self.api)
        p.start()
        self.addCleanup(p.stop)

    def set_stream(self, chunks, final, **kw):
        self.stream_mgr = FakeStreamManager(FakeStream(chunks, final), **kw)
        self.api.beta.messages.stream.return_value = self.stream_mgr

    def send(self, text, conv=None):
        return self.client.post(reverse('chat_send', args=[(conv or self.conv).id]), {'content': text})

    def events(self, r):
        """Consume an SSE response into [(event name, parsed data), ...]."""
        body = b''.join(r.streaming_content).decode()
        out = []
        for block in body.strip().split('\n\n'):
            name, data = None, None
            for line in block.splitlines():
                if line.startswith('event:'):
                    name = line[6:].strip()
                elif line.startswith('data:'):
                    data = json.loads(line[5:].strip())
            out.append((name, data))
        return out

    def test_login_required(self):
        self.client.logout()
        r = self.client.get(reverse('chat_index'))
        self.assertEqual(r.status_code, 302)
        self.assertIn('/accounts/login/', r['Location'])

    def test_reply_streams_and_request_shape(self):
        r = self.send('What is a compound heterozygote?')
        self.assertEqual(r['Content-Type'], 'text/event-stream')
        evs = self.events(r)
        self.assertEqual([n for n, _ in evs], ['delta', 'delta', 'done'])
        self.assertEqual(evs[0][1]['text'], 'Hi ')
        self.assertEqual(evs[1][1]['text'], 'there')
        self.assertEqual(evs[-1][1]['message']['content'], 'Hi there')
        kw = self.api.beta.messages.stream.call_args.kwargs
        self.assertEqual(kw['model'], 'claude-opus-5-5')
        self.assertEqual(kw['messages'], [{'role': 'user', 'content': 'What is a compound heterozygote?'}])
        self.assertEqual(kw['fallbacks'], 'default')
        self.assertEqual(kw['betas'], ['server-side-fallback-2026-07-01'])
        self.assertTrue(self.stream_mgr.exited)
        self.assertEqual(Message.objects.get(role='assistant').content, 'Hi there')
        self.assertEqual(Conversation.objects.get(pk=self.conv.pk).title, 'What is a compound heterozygote?')

    def test_other_users_conversation_is_404(self):
        theirs = Conversation.objects.create(user=self.other)
        self.assertEqual(self.send('hi', theirs).status_code, 404)
        self.assertEqual(self.client.get(reverse('chat_conversation', args=[theirs.id])).status_code, 404)

    def test_daily_limit(self):
        self.events(self.send('one'))
        self.events(self.send('two'))
        r = self.send('three')
        self.assertIn('Daily limit', r.json()['message']['content'])
        self.assertEqual(self.api.beta.messages.stream.call_count, 2)
        self.assertEqual(Message.objects.filter(role='user').count(), 2)

    def test_annotate_does_not_use_ai_or_limit_and_stays_out_of_history(self):
        for _ in range(3):
            r = self.send('/annotate list')
            self.assertIn('No individuals', r.json()['message']['content'])
        self.api.beta.messages.stream.assert_not_called()
        self.events(self.send('real question'))
        sent = self.api.beta.messages.stream.call_args.kwargs['messages']
        self.assertEqual(sent, [{'role': 'user', 'content': 'real question'}])

    def test_api_error_is_generic(self):
        self.api.beta.messages.stream.side_effect = RuntimeError('secret internal detail')
        with self.assertLogs('chat.views', level='ERROR'):
            r = self.send('hi')
        self.assertNotIn('secret internal detail', r.json()['message']['content'])
        # a failed AI call must not stay in the history or count toward the daily limit
        self.assertEqual(Message.objects.count(), 0)

    def test_stream_open_error_is_generic(self):
        self.set_stream([], fake_response(), enter_error=RuntimeError('secret internal detail'))
        with self.assertLogs('chat.views', level='ERROR'):
            r = self.send('hi')
        self.assertNotIn('secret internal detail', r.json()['message']['content'])
        self.assertEqual(Message.objects.count(), 0)

    def test_mid_stream_error_keeps_partial_reply(self):
        self.set_stream(['Partial ', RuntimeError('boom')], fake_response('Partial '))
        with self.assertLogs('chat.views', level='ERROR'):
            evs = self.events(self.send('hi'))
        self.assertEqual([n for n, _ in evs], ['delta', 'done'])
        stored = Message.objects.get(role='assistant').content
        self.assertEqual(stored, 'Partial\n\n[Reply interrupted — connection lost.]')
        self.assertEqual(evs[-1][1]['message']['content'], stored)

    def test_mid_stream_error_before_text_drops_the_attempt(self):
        self.set_stream([RuntimeError('boom')], fake_response())
        with self.assertLogs('chat.views', level='ERROR'):
            evs = self.events(self.send('hi'))
        self.assertEqual([n for n, _ in evs], ['error'])
        self.assertIn('could not answer', evs[0][1]['content'])
        self.assertEqual(Message.objects.count(), 0)

    def test_index_creates_one_conversation(self):
        User.objects.create_user('dave', 'd@example.org', 'pw-dave-123')
        self.client.force_login(User.objects.get(username='dave'))
        r1 = self.client.get(reverse('chat_index'))
        r2 = self.client.get(reverse('chat_index'))
        self.assertEqual(r1.status_code, 302)
        self.assertEqual(r1['Location'], r2['Location'])
        self.assertEqual(Conversation.objects.filter(user__username='dave').count(), 1)

    def test_too_long(self):
        r = self.send('x' * 5000)
        self.assertIn('too long', r.json()['message']['content'])
        self.api.beta.messages.stream.assert_not_called()

    def test_refusal(self):
        self.set_stream([], fake_response('', 'refusal'))
        evs = self.events(self.send('hi'))
        self.assertEqual(evs[-1][0], 'done')
        self.assertIn("can't help", evs[-1][1]['message']['content'])

    def test_cut_short_marker(self):
        self.set_stream(['long...'], fake_response('long...', 'max_tokens'))
        evs = self.events(self.send('hi'))
        self.assertTrue(evs[-1][1]['message']['content'].endswith('[Reply cut short: too long.]'))


class ChatNotConfiguredTest(TestCase):
    def test_without_key(self):
        user = User.objects.create_user('carol', 'c@example.org', 'pw-carol-123')
        conv = Conversation.objects.create(user=user)
        self.client.force_login(user)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('ANTHROPIC_API_KEY', None)
            with mock.patch.object(agents, '_client', None):
                r = self.client.post(reverse('chat_send', args=[conv.id]), {'content': 'hi'})
        self.assertIn('not configured', r.json()['message']['content'])
        self.assertEqual(Message.objects.count(), 0)


class ChatClientConfigTest(TestCase):
    def test_client_fits_inside_gunicorn_worker_timeout(self):
        # gunicorn runs with --timeout 120: one attempt at <= 60 s and no retry keeps the worst case
        # under it (90 s x 2 attempts could exceed 120 s and get the worker killed).
        with mock.patch.object(agents, '_client', None), \
                mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'test-key'}), \
                mock.patch('anthropic.Anthropic') as ctor:
            agents._get_client()
        kwargs = ctor.call_args.kwargs
        self.assertEqual(kwargs['max_retries'], 0)
        self.assertLessEqual(kwargs['timeout'], 60.0)
