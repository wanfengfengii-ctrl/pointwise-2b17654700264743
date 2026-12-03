from concurrent.futures import ThreadPoolExecutor

from tests.fixture import GuideCase


class DepartureTests(GuideCase):
    def test_foreign_card_with_existing_receipt_does_not_change_current_session(self):
        self.open_example('old')
        old = self.issue('old', 'old-guest')
        first = self.depart('old', old['card_id'], 'leave-old')
        self.stop('old')
        self.close_book('old', 'old-book')

        east = self.release('east')
        self.mount(east, 'afternoon')
        self.open_session('new', east)
        new = self.issue('new', 'new-guest')
        before = self.stop('new')
        self.assertEqual(before['pending_cards'], [new['card_id']])
        wrong = {'departure_id': 'new-scan', 'session_id': 'new', 'card_id': old['card_id']}
        self.error(409, 'POST', '/departures', wrong, code='foreign_card')
        self.assertEqual(self.stop('new'), before)
        self.assertEqual(self.depart('old', old['card_id'], 'leave-old'), first)
        self.assertEqual(self.depart('new', new['card_id'], 'new-scan')['remaining'], 0)
        book = self.close_book('new', 'new-book')
        entries = book['pages'][0]['entries']
        self.assertEqual([entry['departure']['card_id'] for entry in entries], [new['card_id']])

    def test_unknown_card_does_not_reserve_request_or_change_presence(self):
        self.open_example()
        card = self.issue('morning', 'visitor')
        unknown = {'departure_id': 'scan', 'session_id': 'morning', 'card_id': 'card-absent'}
        self.error(404, 'POST', '/departures', unknown, code='card_not_found')
        self.assertEqual(self.stop('morning')['pending_cards'], [card['card_id']])
        self.assertEqual(self.depart('morning', card['card_id'], 'scan')['remaining'], 0)

    def test_duplicate_departures_return_first_receipt_and_current_count(self):
        self.open_example()
        first = self.issue('morning', 'first')['card_id']
        second = self.issue('morning', 'second')['card_id']
        original = self.depart('morning', first, 'leave-first')
        self.assertEqual(original, {'receipt': {'departure_id': 'leave-first', 'session_id': 'morning',
                                                 'card_id': first}, 'remaining': 1})
        self.assertEqual(self.depart('morning', first, 'leave-first'), original)
        self.assertEqual(self.depart('morning', first, 'leave-first-again'), original)
        self.error(409, 'POST', '/departures', {'departure_id': 'leave-first-again',
                                                'session_id': 'morning', 'card_id': second},
                   code='request_conflict')
        self.assertEqual(self.stop('morning')['pending_cards'], [second])
        self.assertEqual(self.depart('morning', second, 'leave-second')['remaining'], 0)
        self.assertEqual(self.depart('morning', first, 'leave-first-again'), {**original, 'remaining': 0})
        entries = self.close_book('morning', 'book')['pages'][0]['entries']
        self.assertEqual([entry['departure']['departure_id'] for entry in entries], ['leave-first', 'leave-second'])

    def test_concurrent_requests_share_one_actual_departure(self):
        self.open_example()
        card = self.issue('morning', 'visitor')['card_id']
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda number: self.server.request('POST', '/departures', {
                'session_id': 'morning', 'card_id': card, 'departure_id': f'scan-{number}',
            }), [1, 2]))
        self.assertEqual([status for status, _ in results], [200, 200])
        self.assertEqual(results[0][1], results[1][1])
        receipt = results[0][1]['receipt']
        self.assertIn(receipt['departure_id'], {'scan-1', 'scan-2'})
        self.assertEqual(results[0][1]['remaining'], 0)
        self.stop('morning')
        book = self.close_book('morning', 'book')
        self.assertEqual(book['card_count'], 1)
        self.assertEqual(book['pages'][0]['entries'][0]['departure'], receipt)
