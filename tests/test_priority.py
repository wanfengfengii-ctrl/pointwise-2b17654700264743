"""Priority-turn contract tests across the three independent desks."""
import unittest
from concurrent.futures import ThreadPoolExecutor

from priority_lab import guide_lab
from priority_example import SESSION, TURN, await_result, depart, open_sample


class PriorityLabCase(unittest.TestCase):
    def setUp(self):
        self.stack = guide_lab()
        self.lab = self.stack.__enter__()
        self.addCleanup(self.stack.__exit__, None, None, None)
        open_sample(self.lab)
        for visitor in ('X', 'U'):
            status, _ = self.lab.call('exit', 'POST', '/cards',
                                     {'session_id': SESSION, 'issue_id': visitor})
            self.assertEqual(status, 200)

    def call(self, desk, method, path, body=None, **kwargs):
        return self.lab.call(desk, method, path, body, **kwargs)

    def ok(self, desk, method, path, body=None):
        status, payload = self.call(desk, method, path, body)
        self.assertEqual(status, 200, payload)
        return payload

    def wait(self, label, poll, ready):
        return await_result(self.lab, label, poll, ready)

    def register(self, turn_id='west-seat', first_card='card-X', session=SESSION, desk='E'):
        return self.wait(
            'register',
            lambda: self.call(desk, 'POST', '/priority-turns',
                              {'turn_id': turn_id, 'session_id': session,
                               'first_card_id': first_card}),
            lambda code, view: code == 200)

    def test_transfer_after_departure_issued_by_s_with_replay_guard(self):
        self.register(turn_id='seat-late')
        first = depart(self.lab, 'card-X', 'leave-X')
        transfer = self.wait(
            'late transfer',
            lambda: self.call('E', 'POST', '/priority-turns/seat-late/transfer',
                              {'transfer_id': 'move-late'}),
            lambda code, view: code == 200)
        self.assertEqual(transfer, {'turn_id': 'seat-late', 'transfer_id': 'move-late',
                                    'entrance': 'S'})
        receipt = self.wait(
            'S issue',
            lambda: self.call('S', 'POST', '/priority-turns/seat-late/issue',
                              {'issue_id': 'follow-late', 'entrance': 'S'}),
            lambda code, view: code == 200)
        self.assertEqual(receipt['first_departure'], first)
        self.assertEqual(receipt['transfer_id'], 'move-late')
        # A second transfer is refused; the issued continuation also locks the turn.
        status, payload = self.call('E', 'POST', '/priority-turns/seat-late/transfer',
                                    {'transfer_id': 'move-again'})
        self.assertEqual((status, payload['error']), (409, 'continuation_already_issued'))
        # E can no longer issue, even with a fresh issue id.
        status, payload = self.call('E', 'POST', '/priority-turns/seat-late/issue',
                                    {'issue_id': 'follow-e-now', 'entrance': 'E'})
        self.assertEqual((status, payload['error']), (409, 'issue_authority_transferred'))
        # Replaying the departure cannot create a second card.
        for _ in range(2):
            replay = depart(self.lab, 'card-X', 'leave-X-again')
            self.assertEqual(replay, first)
        view = self.ok('S', 'GET', '/priority-turns/seat-late')
        self.assertEqual(view['continuation'], receipt)
        self.assertEqual(view['first_departure'], first)

    def test_no_transfer_e_issues_and_lost_reply_still_blocks_transfer(self):
        self.register(turn_id='seat-e')
        depart(self.lab, 'card-U', 'leave-U')
        depart(self.lab, 'card-X', 'leave-X')
        body = {'issue_id': 'follow-e', 'entrance': 'E'}
        self.assertIsNone(self.call('E', 'POST', '/priority-turns/seat-e/issue', body,
                                    drop_response=True))
        receipt = self.wait(
            'reclaim issue',
            lambda: self.call('E', 'POST', '/priority-turns/seat-e/issue', body),
            lambda code, view: code == 200)
        self.assertEqual(receipt['entrance'], 'E')
        self.assertIsNone(receipt['transfer_id'])
        self.assertEqual(receipt['card_id'], 'card-follow-e')
        # The same successful issue request always returns the original receipt.
        self.assertEqual(self.ok('E', 'POST', '/priority-turns/seat-e/issue', body), receipt)
        status, payload = self.call('E', 'POST', '/priority-turns/seat-e/transfer',
                                    {'transfer_id': 'move-too-late'})
        self.assertEqual((status, payload['error']), (409, 'continuation_already_issued'))
        # A different issue id on the same turn is a conflict, not a second card.
        status, payload = self.call('E', 'POST', '/priority-turns/seat-e/issue',
                                    {'issue_id': 'follow-e-other', 'entrance': 'E'})
        self.assertEqual((status, payload['error']), (409, 'request_conflict'))
        # The continuation receipt reaches the original ledger after sync.
        self.wait('checkin', lambda: self.call('exit', 'GET', '/priority-turns/seat-e'),
                  lambda code, view: code == 200 and view.get('continuation') == receipt)
        self.assertEqual(
            self.ok('exit', 'GET', '/cards/card-follow-e')['card_id'], 'card-follow-e')

    def test_registration_and_issue_guard_rails(self):
        self.register()
        # One turn per open session.
        status, payload = self.call('E', 'POST', '/priority-turns',
                                    {'turn_id': 'seat-dup', 'session_id': SESSION,
                                     'first_card_id': 'card-X'})
        self.assertEqual((status, payload['error']), (409, 'session_turn_exists'))
        # Replaying the same registration returns the same local view.
        status, view = self.call('E', 'POST', '/priority-turns',
                                 {'turn_id': 'west-seat', 'session_id': SESSION,
                                  'first_card_id': 'card-X'})
        self.assertEqual(status, 200)
        # Changing the parameters of an existing turn is a conflict.
        status, payload = self.call('E', 'POST', '/priority-turns',
                                    {'turn_id': 'west-seat', 'session_id': SESSION,
                                     'first_card_id': 'card-U'})
        self.assertEqual((status, payload['error']), (409, 'request_conflict'))
        # The first card must still be on site at registration time.
        status, payload = self.call('E', 'POST', '/priority-turns',
                                    {'turn_id': 'seat-gone', 'session_id': SESSION,
                                     'first_card_id': 'card-X'})
        self.assertEqual((status, payload['error']), (409, 'session_turn_exists'))
        # A departed card cannot be registered in a fresh session.
        fresh = 'west-visit-2'
        self.ok('exit', 'POST', '/sessions', {'session_id': fresh, 'release_id': 'west-1'})
        self.ok('exit', 'POST', '/cards', {'session_id': fresh, 'issue_id': 'gone'})
        self.ok('exit', 'POST', '/departures',
                {'session_id': fresh, 'card_id': 'card-gone', 'departure_id': 'leave-gone'})
        status, payload = self.call('E', 'POST', '/priority-turns',
                                    {'turn_id': 'seat-gone-2', 'session_id': fresh,
                                     'first_card_id': 'card-gone'})
        self.assertEqual((status, payload['error']), (409, 'card_already_departed'))
        # Unknown references and foreign desks.
        status, payload = self.call('E', 'POST', '/priority-turns',
                                    {'turn_id': 'seat-unknown', 'session_id': 'no-such-session',
                                     'first_card_id': 'card-X'})
        self.assertEqual((status, payload['error']), (404, 'session_not_found'))
        status, payload = self.call('S', 'POST', '/priority-turns',
                                    {'turn_id': 'seat-s', 'session_id': SESSION,
                                     'first_card_id': 'card-X'})
        self.assertEqual((status, payload['error']), (409, 'entrance_mismatch'))
        status, payload = self.call('E', 'GET', '/priority-turns/no-such-turn')
        self.assertEqual(status, 404)
        # Field and identifier validation.
        status, payload = self.call('E', 'POST', '/priority-turns',
                                    {'turn_id': 'west-seat', 'session_id': SESSION})
        self.assertEqual((status, payload['error']), (400, 'invalid_fields'))
        status, payload = self.call('S', 'POST', '/priority-turns/west-seat/issue',
                                    {'issue_id': 'follow-wrong', 'entrance': 'E'})
        self.assertEqual((status, payload['error']), (409, 'entrance_mismatch'))

    def test_offline_issue_and_pending_stop_gate(self):
        self.register()
        depart(self.lab, 'card-U', 'leave-U')
        self.wait(
            'transfer',
            lambda: self.call('E', 'POST', TURN + '/transfer', {'transfer_id': 'move-S'}),
            lambda code, view: code == 200)
        first = depart(self.lab, 'card-X', 'leave-X')
        self.wait('ready', lambda: self.call('S', 'GET', TURN),
                  lambda code, view: code == 200 and view.get('ready') is True)
        for link in (('S', 'E'), ('E', 'S'), ('S', 'exit'), ('exit', 'S')):
            self.lab.block(*link)
        body = {'issue_id': 'follow-offline', 'entrance': 'S'}
        status, receipt = self.call('S', 'POST', TURN + '/issue', body)
        self.assertEqual(status, 200, receipt)
        self.assertEqual(receipt['first_departure'], first)
        # While the continuation is not checked back, stop stays at 202.
        status, payload = self.call('exit', 'POST', f'/sessions/{SESSION}/stop', {})
        self.assertEqual(status, 202)
        self.assertEqual(payload['error'], 'continuation_pending')
        for link in (('S', 'E'), ('E', 'S'), ('S', 'exit'), ('exit', 'S')):
            self.lab.block(*link, False)
        # Reopen the issuing desk and reclaim with the same parameters: still one card.
        self.lab.reopen('S')
        reclaimed = self.wait(
            'reclaim',
            lambda: self.call('S', 'POST', TURN + '/issue', body),
            lambda code, view: code == 200)
        self.assertEqual(reclaimed, receipt)
        self.wait('checkin', lambda: self.call('exit', 'GET', TURN),
                  lambda code, view: code == 200 and view.get('continuation') == receipt)
        stop = self.ok('exit', 'POST', f'/sessions/{SESSION}/stop', {})
        self.assertEqual(stop['pending_cards'], [receipt['card_id']])
        # Closing while the continuation card is still on site is refused.
        close = {'session_id': SESSION, 'closure_id': 'offline-book'}
        status, payload = self.call('exit', 'POST', '/closures', close)
        self.assertEqual((status, payload['error']), (409, 'visitors_still_present'))
        last = depart(self.lab, receipt['card_id'], 'leave-offline')
        book = self.ok('exit', 'POST', '/closures', close)
        self.assertEqual(book['priority_turn'], receipt)
        self.assertEqual(book['card_count'], 3)
        entries = {entry['card_id']: entry for page in book['pages']
                   for entry in page['entries']}
        self.assertEqual(entries['card-X']['departure'], first)
        self.assertEqual(entries[receipt['card_id']]['departure'], last)
        # The frozen book survives a process reopen.
        self.lab.reopen('exit')
        self.assertEqual(self.ok('exit', 'GET', '/closures/offline-book'), book)

    def test_issue_waits_for_actual_first_card_departure(self):
        self.register(turn_id='seat-wait')
        depart(self.lab, 'card-U', 'leave-U')
        # Transfer before the first card has left is allowed.
        self.wait(
            'early transfer',
            lambda: self.call('E', 'POST', '/priority-turns/seat-wait/transfer',
                              {'transfer_id': 'move-early'}),
            lambda code, view: code == 200)
        status, payload = self.call('S', 'POST', '/priority-turns/seat-wait/issue',
                                    {'issue_id': 'follow-wait', 'entrance': 'S'})
        self.assertEqual(status, 202)
        self.assertIn('view', payload)
        self.assertIsNone(payload['view']['first_departure'])
        first = depart(self.lab, 'card-X', 'leave-wait')
        receipt = self.wait(
            'issue after departure',
            lambda: self.call('S', 'POST', '/priority-turns/seat-wait/issue',
                              {'issue_id': 'follow-wait', 'entrance': 'S'}),
            lambda code, view: code == 200)
        self.assertEqual(receipt['first_departure'], first)
        # Queries never advance the business.
        before = self.ok('E', 'GET', '/priority-turns/seat-wait')
        for _ in range(3):
            self.assertEqual(self.ok('E', 'GET', '/priority-turns/seat-wait'), before)

    def test_parallel_and_replayed_issues_share_one_continuation(self):
        self.register(turn_id='seat-race')
        depart(self.lab, 'card-X', 'leave-X')
        body = {'issue_id': 'follow-race', 'entrance': 'E'}
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(
                lambda _: self.call('E', 'POST', '/priority-turns/seat-race/issue', body),
                range(4)))
        self.assertEqual([status for status, _ in results], [200] * 4)
        receipts = {payload['card_id'] for _, payload in results}
        self.assertEqual(receipts, {'card-follow-race'})
        # Repeated handoff of the first departure never mints another card.
        turn = self.ok('E', 'GET', '/priority-turns/seat-race')
        for _ in range(3):
            status, _ = self.lab.via('E', 'exit', 'POST',
                                     '/priority-turns/seat-race/handoff', turn)
            self.assertEqual(status, 200)
        for _ in range(3):
            self.assertEqual(
                self.ok('E', 'POST', '/priority-turns/seat-race/issue', body)['card_id'],
                'card-follow-race')
        self.wait('checkin', lambda: self.call('exit', 'GET', '/priority-turns/seat-race'),
                  lambda code, view: code == 200
                  and view.get('continuation', {}).get('card_id') == 'card-follow-race')
        ledger = self.ok('exit', 'GET', '/priority-turns/ledger/west-visit')
        self.assertIn('card-follow-race', ledger['cards'])
        self.assertEqual(len([card for card in ledger['cards']
                              if card == 'card-follow-race']), 1)

    def test_ordinary_sessions_and_books_keep_original_contract(self):
        # A session without any priority turn stops and closes unchanged.
        depart(self.lab, 'card-U', 'leave-U')
        depart(self.lab, 'card-X', 'leave-X')
        stop = self.ok('exit', 'POST', f'/sessions/{SESSION}/stop', {})
        self.assertEqual(stop['pending_cards'], [])
        book = self.ok('exit', 'POST', '/closures',
                       {'session_id': SESSION, 'closure_id': 'plain-book'})
        self.assertNotIn('priority_turn', book)
        self.assertEqual(book['card_count'], 2)
        self.assertEqual(self.ok('exit', 'GET', '/closures/plain-book'), book)
        # Ordinary issue idempotency remains in force after the book is frozen.
        status, payload = self.call('exit', 'POST', '/cards',
                                    {'session_id': SESSION, 'issue_id': 'X'})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload['card_id'], 'card-X')


if __name__ == '__main__':
    unittest.main()
