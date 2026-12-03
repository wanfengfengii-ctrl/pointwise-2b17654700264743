import json

from tests.fixture import GuideCase


class ClosureTests(GuideCase):
    def test_stopped_session_requires_every_visitor_to_depart(self):
        self.open_example()
        first = self.issue('morning', 'first')['card_id']
        second = self.issue('morning', 'second')['card_id']
        self.assertEqual(self.stop('morning')['pending_cards'], [first, second])
        self.assertEqual(self.depart('morning', first, 'leave-first')['remaining'], 1)
        request = {'session_id': 'morning', 'closure_id': 'book'}
        denied = self.error(409, 'POST', '/closures', request, code='visitors_still_present')
        self.assertEqual(denied['pending_cards'], [second])
        self.error(404, 'GET', '/closures/book', code='closure_not_found')
        self.assertEqual(self.ok('GET', '/sessions/morning')['status'], 'stopped')
        self.assertEqual(self.depart('morning', first, 'another-scan')['remaining'], 1)
        self.assertEqual(self.depart('morning', second, 'leave-second')['remaining'], 0)
        result = self.ok('POST', '/closures', request)
        self.assertEqual(result['card_count'], 2)
        self.assertEqual(self.ok('GET', '/sessions/morning')['status'], 'closed')

    def test_empty_session_cannot_close_while_admission_is_open(self):
        self.open_example()
        self.error(404, 'POST', '/sessions/absent/stop', {}, code='session_not_found')
        request = {'session_id': 'morning', 'closure_id': 'empty-book'}
        denied = self.error(409, 'POST', '/closures', request, code='admission_not_stopped')
        self.assertEqual(denied['pending_cards'], [])
        self.error(404, 'GET', '/closures/empty-book', code='closure_not_found')
        self.assertEqual(self.stop('morning')['pending_cards'], [])
        book = self.ok('POST', '/closures', request)
        self.assertEqual((book['pages'], book['card_count']), ([], 0))
        self.assertEqual(self.ok('GET', '/closures/empty-book'), book)
        self.error(409, 'POST', '/closures', {**request, 'closure_id': 'second-book'}, code='session_already_closed')

    def test_historical_book_and_original_receipts_survive_next_session(self):
        west_session = self.open_example('west-day')
        first = self.issue('west-day', 'first')
        second = self.issue('west-day', 'second')
        self.stop('west-day')
        left_second = self.depart('west-day', second['card_id'], 'leave-second')['receipt']
        left_first = self.depart('west-day', first['card_id'], 'leave-first')['receipt']
        original = self.close_book('west-day', 'west-book')
        self.assertEqual(original['opening'], west_session['opening'])
        self.assertEqual(original['stop'], {'session_id': 'west-day'})
        self.assertEqual(original['pages'], [{'hall': 'W', 'entries': [
            {'card_id': first['card_id'], 'issue_seq': 1, 'hall': 'W', 'issue': first, 'departure': left_first},
            {'card_id': second['card_id'], 'issue_seq': 2, 'hall': 'W', 'issue': second, 'departure': left_second},
        ]}])
        self.assertEqual((original['release_id'], original['card_count']), ('west-1', 2))

        east = self.release('east')
        self.mount(east, 'east')
        self.open_session('east-day', east)
        self.assertEqual(self.issue('east-day', 'third')['hall'], 'D')
        self.assertEqual(self.ok('GET', '/panels/river/A')['target'], 'D')
        self.server.reopen()
        self.server.initialize_again()
        recovered = self.ok('GET', '/closures/west-book')
        self.assertEqual(recovered, original)
        self.assertEqual(self.close_book('west-day', 'west-book'), original)
        self.error(409, 'POST', '/closures', {'session_id': 'east-day', 'closure_id': 'west-book'},
                   code='request_conflict')
        card = self.ok('GET', '/cards/card-first')
        self.assertEqual(card, first)
        self.assertEqual(self.depart('west-day', second['card_id'], 'leave-second')['receipt'], left_second)

        expected = {'release': 'west-1', 'hall': 'W', 'cards': ['card-first', 'card-second'],
                    'departures': ['leave-first', 'leave-second']}
        page = recovered['pages'][0]
        actual = {'release': recovered['release_id'], 'hall': page['hall'],
                  'cards': [entry['card_id'] for entry in page['entries']],
                  'departures': [entry['departure']['departure_id'] for entry in page['entries']]}
        downstream_expected = {'current_target': 'D', 'original_card_hall': 'W'}
        downstream_actual = {'current_target': self.ok('GET', '/panels/river/A')['target'],
                             'original_card_hall': card['hall']}
        self.assertEqual(actual, expected)
        self.assertEqual(downstream_actual, downstream_expected)
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'V8', 'input': {'sessions': ['west-day', 'east-day'], 'closure_id': 'west-book',
                                       'west_exit_order': ['card-second', 'card-first']},
            'expected': expected, 'actual': actual, 'downstream_expected': downstream_expected,
            'downstream_actual': downstream_actual,
            'code_paths': ['guide/record/sources.py', 'guide/record/halls.py', 'guide/record/readback.py',
                           'guide/admit/receipts.py'],
            'oracle': '西场先发 first 后发 second，离场逆序可据卡号手工配对。东场的 A 指 D，西场仍按发卡顺序归 W。',
        }, ensure_ascii=False))
