import json
import os
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from chat import agents
from chat.models import Conversation, Message


class FakeResp:
    """Stands in for requests.Response: iter_lines yields the SSE lines (an Exception item is raised)."""

    def __init__(self, events, status_code=200):
        self.status_code = status_code
        self._events = events
        self.closed = False

    def iter_lines(self, decode_unicode=True):
        for ev in self._events:
            if isinstance(ev, Exception):
                raise ev
            yield ev

    def close(self):
        self.closed = True


def chunk(text=None, finish=None, reasoning=None):
    delta = {}
    if reasoning is not None:
        delta['reasoning_content'] = reasoning
    if text is not None:
        delta['content'] = text
    return 'data: ' + json.dumps({'choices': [{'delta': delta, 'finish_reason': finish}]})


def sse(*parts, finish='stop'):
    lines = list(parts)
    if finish is not None:
        lines.append(chunk(finish=finish))
    lines.append('data: [DONE]')
    lines.append('')
    return lines


@override_settings(CHAT_DAILY_LIMIT=2, CHAT_MODEL='deepseek-flash', CHAT_MAX_TOKENS=4096,
                   CHAT_REASONING_EFFORT='low')
class ChatTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('alice', 'a@example.org', 'pw-alice-123')
        self.other = User.objects.create_user('bob', 'b@example.org', 'pw-bob-123')
        self.conv = Conversation.objects.create(user=self.user)
        self.client.force_login(self.user)
        env = mock.patch.dict(os.environ, {'DEEPSEEK_API_KEY': 'test-key'})
        env.start()
        self.addCleanup(env.stop)
        self.post = mock.patch.object(agents.requests, 'post').start()
        self.addCleanup(mock.patch.stopall)
        self.set_resp(FakeResp(sse(chunk('Hi '), chunk('there'))))

    def set_resp(self, resp):
        self.resp = resp
        self.post.return_value = resp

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
        kw = self.post.call_args.kwargs
        payload = kw['json']
        self.assertEqual(payload['model'], 'deepseek-flash')
        self.assertTrue(payload['stream'])
        self.assertEqual(payload['max_tokens'], 4096)
        self.assertEqual(payload['reasoning_effort'], 'low')
        self.assertEqual(payload['messages'][0]['role'], 'system')
        self.assertIn('Mendel,MD', payload['messages'][0]['content'])
        self.assertEqual(payload['messages'][1:], [{'role': 'user', 'content': 'What is a compound heterozygote?'}])
        self.assertEqual(kw['headers']['Authorization'], 'Bearer test-key')
        self.assertEqual(kw['timeout'], (10, 60))
        self.assertTrue(self.resp.closed)
        self.assertEqual(Message.objects.get(role='assistant').content, 'Hi there')
        self.assertEqual(Conversation.objects.get(pk=self.conv.pk).title, 'What is a compound heterozygote?')

    def test_reasoning_content_is_not_streamed_or_stored(self):
        self.set_resp(FakeResp(sse(chunk(reasoning='secret chain of thought'), chunk('answer'))))
        evs = self.events(self.send('hi'))
        self.assertEqual([d['text'] for n, d in evs if n == 'delta'], ['answer'])
        self.assertEqual(evs[-1][1]['message']['content'], 'answer')

    def test_other_users_conversation_is_404(self):
        theirs = Conversation.objects.create(user=self.other)
        self.assertEqual(self.send('hi', theirs).status_code, 404)
        self.assertEqual(self.client.get(reverse('chat_conversation', args=[theirs.id])).status_code, 404)

    def test_daily_limit(self):
        self.events(self.send('one'))
        self.events(self.send('two'))
        r = self.send('three')
        self.assertIn('Daily limit', r.json()['message']['content'])
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(Message.objects.filter(role='user').count(), 2)

    def test_annotate_does_not_use_ai_or_limit_and_stays_out_of_history(self):
        for _ in range(3):
            r = self.send('/annotate list')
            self.assertIn('No individuals', r.json()['message']['content'])
        self.post.assert_not_called()
        self.events(self.send('real question'))
        sent = self.post.call_args.kwargs['json']['messages'][1:]
        self.assertEqual(sent, [{'role': 'user', 'content': 'real question'}])

    def test_api_error_is_generic(self):
        self.post.side_effect = RuntimeError('secret internal detail')
        with self.assertLogs('chat.views', level='ERROR'):
            r = self.send('hi')
        self.assertNotIn('secret internal detail', r.json()['message']['content'])
        # a failed AI call must not stay in the history or count toward the daily limit
        self.assertEqual(Message.objects.count(), 0)

    def test_stream_open_error_is_generic(self):
        self.set_resp(FakeResp([], status_code=500))
        with self.assertLogs('chat.views', level='ERROR'):
            r = self.send('hi')
        self.assertIn('could not answer', r.json()['message']['content'])
        self.assertTrue(self.resp.closed)
        self.assertEqual(Message.objects.count(), 0)

    def test_mid_stream_error_keeps_partial_reply(self):
        self.set_resp(FakeResp([chunk('Partial '), RuntimeError('boom')]))
        with self.assertLogs('chat.views', level='ERROR'):
            evs = self.events(self.send('hi'))
        self.assertEqual([n for n, _ in evs], ['delta', 'done'])
        stored = Message.objects.get(role='assistant').content
        self.assertEqual(stored, 'Partial\n\n[Reply interrupted — connection lost.]')
        self.assertEqual(evs[-1][1]['message']['content'], stored)

    def test_mid_stream_error_before_text_drops_the_attempt(self):
        self.set_resp(FakeResp([RuntimeError('boom')]))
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
        self.post.assert_not_called()

    def test_cut_short_marker(self):
        self.set_resp(FakeResp(sse(chunk('long...'), finish='length')))
        evs = self.events(self.send('hi'))
        self.assertTrue(evs[-1][1]['message']['content'].endswith('[Reply cut short: too long.]'))


class ChatNotConfiguredTest(TestCase):
    def test_without_key(self):
        user = User.objects.create_user('carol', 'c@example.org', 'pw-carol-123')
        conv = Conversation.objects.create(user=user)
        self.client.force_login(user)
        with mock.patch.object(agents.requests, 'post') as post:
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop('DEEPSEEK_API_KEY', None)
                r = self.client.post(reverse('chat_send', args=[conv.id]), {'content': 'hi'})
        self.assertIn('not configured', r.json()['message']['content'])
        post.assert_not_called()
        self.assertEqual(Message.objects.count(), 0)
