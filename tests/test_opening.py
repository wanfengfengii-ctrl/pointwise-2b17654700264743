from tests.fixture import GuideCase


class OpeningTests(GuideCase):
    def test_opening_requires_current_display_instead_of_history(self):
        self.register_example()
        west = self.release()
        self.mount(west, 'west')
        east = self.release('east')
        self.ok('POST', '/installs', self.install_body(east, 'A', 'east-A'))
        current = self.ok('GET', '/panels/river/A')
        self.assertEqual((current['target'], current['install_id'], current['display_seq']), ('D', 'east-A', 4))
        request = {'session_id': 'direction-change', 'release_id': 'west-1'}
        failure = self.error(409, 'POST', '/sessions', request, code='display_not_ready')
        self.assertEqual((failure['panels'], failure['missing'], failure['mismatched']), (['A'], [], ['A']))
        self.error(404, 'GET', '/sessions/direction-change', code='session_not_found')
        self.error(409, 'POST', '/cards', {'session_id': 'direction-change', 'issue_id': 'too-soon'},
                   code='admission_unavailable')
        self.ok('POST', '/installs', self.install_body(west, 'A', 'restore-A'))
        opened = self.ok('POST', '/sessions', request)
        self.assertEqual([display['install_id'] for display in opened['opening']['displays']],
                         ['west-E', 'restore-A', 'west-S'])
        self.assertEqual(self.issue('direction-change', 'too-soon')['hall'], 'W')

    def test_opening_reports_absent_panel_and_wrong_color(self):
        self.register_example()
        west = self.release()
        self.ok('POST', '/installs', self.install_body(west, 'A', 'wrong-color', color='green'))
        self.ok('POST', '/installs', self.install_body(west, 'S', 'matched-S'))
        failure = self.error(409, 'POST', '/sessions', {'session_id': 'morning', 'release_id': 'west-1'},
                             code='display_not_ready')
        self.assertEqual(failure['panels'], ['E', 'A'])
        self.assertEqual(failure['missing'], ['E'])
        self.assertEqual(failure['mismatched'], ['A'])

    def test_install_replay_preserves_overwritten_panel_and_sequence(self):
        self.register_example()
        west = self.release()
        east = self.release('east')
        mounted = self.mount(west, 'west')
        first = self.install_body(west, 'A', 'west-A')
        self.assertEqual(self.ok('POST', '/installs', first), mounted[1])
        second = self.ok('POST', '/installs', self.install_body(east, 'A', 'east-A'))
        self.assertEqual(second['display_seq'], 4)
        self.assertEqual(self.ok('POST', '/installs', first), mounted[1])
        self.error(409, 'POST', '/installs', {**first, 'target': 'D'}, code='request_conflict')
        panel = self.ok('GET', '/panels/river/A')
        self.assertEqual((panel['target'], panel['display_seq'], panel['install_id']), ('D', 4, 'east-A'))
        self.error(409, 'POST', '/sessions', {'session_id': 'west-not-ready', 'release_id': 'west-1'},
                   code='display_not_ready')
        fifth = self.ok('POST', '/installs', self.install_body(east, 'E', 'fresh-E'))
        self.assertEqual(fifth['display_seq'], 5)
        opened = self.open_session('east-ready', east)
        self.assertEqual([item['install_id'] for item in opened['opening']['displays']],
                         ['fresh-E', 'east-A', 'west-S'])
        card = self.issue('east-ready', 'east-guest')
        self.assertEqual((card['release_id'], card['color'], card['hall'], card['opening_id']),
                         ('east-1', 'blue', 'D', 'east-ready'))

    def test_panel_lock_holds_through_stop_and_lifts_after_closure(self):
        session = self.open_example()
        east = self.release('east')
        card = self.issue('morning', 'guest')
        change = self.install_body(east, 'A', 'east-A')
        replay = self.install_body(self.ok('GET', '/routes/west-1'), 'A', 'mount-A')
        original_display = self.ok('GET', '/panels/river/A')
        self.assertEqual(session['opening']['displays'][1], original_display)
        self.error(409, 'POST', '/installs', change, code='panels_protected')
        self.assertEqual(self.stop('morning')['pending_cards'], [card['card_id']])
        self.error(409, 'POST', '/installs', change, code='panels_protected')
        self.assertEqual(self.ok('POST', '/installs', replay)['display_seq'], original_display['display_seq'])
        self.assertEqual(self.ok('GET', '/panels/river/A'), original_display)
        self.depart('morning', card['card_id'], 'leave-guest')
        self.error(409, 'POST', '/installs', change, code='panels_protected')
        self.close_book('morning', 'book')
        self.assertEqual(self.ok('POST', '/installs', change)['display_seq'], 4)
        self.assertEqual(self.ok('GET', '/panels/river/A')['target'], 'D')

    def test_held_install_and_lost_response_recover_on_restart(self):
        self.register_example()
        west = self.release()
        for panel in ['E', 'S']:
            self.ok('POST', '/installs', self.install_body(west, panel, f'mount-{panel}'))
        install = self.install_body(west, 'A', 'mount-A')
        held = self.server.hold_request('POST', '/installs', install)
        self.error(404, 'GET', '/panels/river/A', code='display_not_found')
        failure = self.error(409, 'POST', '/sessions', {'session_id': 'morning', 'release_id': 'west-1'},
                             code='display_not_ready')
        self.assertEqual(failure['missing'], ['A'])
        self.assertIsNone(held(drop_response=True))
        self.server.reopen()
        original = self.ok('POST', '/installs', install)
        self.assertEqual(original, {**install, 'venue_id': 'river', 'display_seq': 3})
        self.assertEqual(self.ok('GET', '/panels/river/A')['display_seq'], 3)
        opened = self.open_session('morning', west)
        self.assertEqual([entry['display_seq'] for entry in opened['opening']['displays']], [1, 3, 2])

    def test_lost_card_response_and_durable_ledger(self):
        self.open_example()
        custom = {**self.sample['map'], 'map_id': 'staff-survey', 'starts': ['S']}
        self.ok('POST', '/maps', custom)
        current = self.ok('GET', '/panels/river/A')
        request = {'session_id': 'morning', 'issue_id': 'early'}
        self.assertIsNone(self.server.request('POST', '/cards', request, drop_response=True))
        original = self.ok('GET', '/cards/card-early')
        self.server.reopen()
        self.server.initialize_again()
        self.assertEqual(self.ok('GET', '/maps/river-map'), self.sample['map'])
        self.assertEqual(self.ok('GET', '/maps/staff-survey'), custom)
        self.assertEqual(self.ok('GET', '/panels/river/A'), current)
        self.assertEqual(self.ok('POST', '/cards', request), original)
        self.assertEqual((original['issue_seq'], original['color'], original['hall']), (1, 'blue', 'W'))
        self.assertEqual(self.stop('morning')['pending_cards'], ['card-early'])

    def test_successful_card_request_still_replays_after_stop(self):
        self.open_example()
        request = {'session_id': 'morning', 'issue_id': 'early'}
        self.assertIsNone(self.server.request('POST', '/cards', request, drop_response=True))
        stopped = self.stop('morning')
        self.assertEqual(stopped['remaining'], 1)
        self.server.reopen()
        original = self.ok('POST', '/cards', request)
        self.assertEqual(original, self.ok('GET', '/cards/card-early'))
        self.assertEqual((original['release_id'], original['hall']), ('west-1', 'W'))
        self.error(409, 'POST', '/cards', {**request, 'session_id': 'other'}, code='request_conflict')
        self.error(409, 'POST', '/cards', {**request, 'issue_id': 'late'}, code='admission_unavailable')
        self.error(404, 'GET', '/cards/card-late', code='card_not_found')
        self.assertEqual(self.stop('morning'), stopped)
