import unittest
from datetime import timedelta
from unittest.mock import patch
from urllib.error import URLError

from snooker_bot import run
from snooker_state import new_state
from snooker_strategy import prematch
from test_strategy import NOW, dt, q, row


class TelegramDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.state = new_state()
        upcoming = row(False)
        upcoming['quotes'] = [q('Alice', 1.50), q('Bob', 2.30)]
        self.state['prematch']['123'] = prematch(upcoming, NOW)
        self.state['prematch']['123']['kickoff'] = dt(-3600)
        self.channel = '-100123'
        self.private = '456'
        self.fetches = []

    def scan(self, live, now=NOW, *, private=None):
        def fetch(path):
            self.fetches.append(path)
            if path.startswith('/results'):
                return {'results': []}
            live['polled_at'] = now.isoformat()
            return {'matches': [live]}

        run(
            self.state, now, fetch, lambda: None, 'token', self.channel,
            private_chat=self.private if private is None else private,
        )

    @patch('snooker_bot.telegram_request')
    def test_sends_and_updates_both_copies(self, request):
        request.side_effect = [{'message_id': 10}, {'message_id': 20}, {}, {}]
        self.scan(row(True))
        self.scan(row(True, '1-1'), NOW + timedelta(minutes=20))
        calls = [(args[0], args[2]['chat_id'], args[2].get('message_id'))
                 for args, _ in request.call_args_list]
        self.assertEqual(calls, [
            ('sendMessage', self.channel, None),
            ('sendMessage', self.private, None),
            ('editMessageText', self.channel, 10),
            ('editMessageText', self.private, 20),
        ])
        self.assertEqual(self.fetches, [
            '/odds?sport=snooker', '/odds?sport=snooker', '/results?sport=snooker',
        ])

    @patch('snooker_bot.telegram_request')
    def test_channel_failure_still_allows_private_updates(self, request):
        request.side_effect = [URLError('temporary failure'), {'message_id': 20}, {}]
        self.scan(row(True))
        self.scan(row(True, '1-1'), NOW + timedelta(minutes=20))
        receipt = self.state['signals']['123']
        self.assertIsNone(receipt['telegram']['message_id'])
        self.assertEqual(receipt['telegram_private']['message_id'], 20)
        self.assertEqual(request.call_count, 3)
        self.assertEqual(request.call_args.args[2]['chat_id'], self.private)
        self.assertIn('/results?sport=snooker', self.fetches)

    @patch('snooker_bot.telegram_request')
    def test_invalid_optional_destination_keeps_channel_only(self, request):
        request.return_value = {'message_id': 10}
        self.scan(row(True), private='-100456')
        request.assert_called_once()
        self.assertEqual(request.call_args.args[2]['chat_id'], self.channel)

    @patch('snooker_bot.telegram_request')
    def test_legacy_message_still_updates(self, request):
        request.return_value = {'message_id': 10}
        self.scan(row(True), private='')
        self.scan(row(True, '1-1'), NOW + timedelta(minutes=20))
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args.args[0], 'editMessageText')
        self.assertEqual(request.call_args.args[2]['chat_id'], self.channel)
