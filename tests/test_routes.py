from tests.fixture import GuideCase


class RouteTests(GuideCase):
    def test_shared_suffix_and_manifest_union(self):
        physical = self.register_example()
        self.assertEqual(physical, self.sample['map'])
        release = self.release(arrows={**self.sample['west']['arrows'], 'B': 'W'})
        self.assertEqual(release['walks'], [
            {'start': 'E', 'steps': ['E', 'A', 'W']},
            {'start': 'S', 'steps': ['S', 'A', 'W']},
        ])
        self.assertEqual(release['manifest'], [
            {'panel': 'E', 'color': 'blue', 'target': 'A'},
            {'panel': 'A', 'color': 'blue', 'target': 'W'},
            {'panel': 'S', 'color': 'blue', 'target': 'A'},
        ])
        self.assertEqual(self.ok('GET', '/routes/west-1'), release)
        receipts = self.mount(release, 'first')
        opened = self.open_session('morning', release)
        expected = [('E', 'A', 'first-E', 1), ('A', 'W', 'first-A', 2), ('S', 'A', 'first-S', 3)]
        actual = [(item['panel'], item['target'], item['install_id'], item['display_seq'])
                  for item in opened['opening']['displays']]
        self.assertEqual(actual, expected)
        self.assertEqual([item['display_seq'] for item in receipts], [1, 2, 3])
        self.error(404, 'GET', '/panels/river/B', code='display_not_found')

    def test_reversed_link_is_rejected(self):
        self.register_example()
        self.assertEqual(self.release()['walks'][0]['steps'], ['E', 'A', 'W'])
        route = {**self.sample['west'], 'release_id': 'reversed',
                 'arrows': {'E': 'A', 'S': 'A', 'A': 'B', 'B': 'W'}}
        error = self.error(409, 'POST', '/routes', route, code='invalid_direction')
        self.assertEqual((error['panels'], error['target']), (['A'], 'B'))
        self.error(404, 'GET', '/routes/reversed', code='release_not_found')
        self.error(404, 'POST', '/installs', {'install_id': 'unused', 'release_id': 'reversed',
                                             'panel': 'A', 'color': 'blue', 'target': 'W'},
                   code='release_not_found')

    def test_cycle_reports_members_and_excludes_approach(self):
        self.register_example()
        draft = {**self.sample['west'], 'release_id': 'cycle', 'arrows': {'E': 'A', 'A': 'E', 'S': 'A'}}
        error = self.error(409, 'POST', '/routes', draft, code='route_cycle')
        self.assertEqual((error['start'], error['panels']), ('E', ['E', 'A']))
        self.error(404, 'GET', '/routes/cycle', code='release_not_found')

        physical = self.sample['map']
        self.ok('POST', '/maps', {**physical, 'map_id': 'with-loop', 'links': [*physical['links'], ['A', 'B']]})
        longer = {**draft, 'map_id': 'with-loop', 'release_id': 'later-loop',
                  'arrows': {'E': 'A', 'A': 'B', 'B': 'A', 'S': 'A'}}
        error = self.error(409, 'POST', '/routes', longer, code='route_cycle')
        self.assertEqual((error['start'], error['panels']), ('E', ['A', 'B']))
        self.error(404, 'GET', '/routes/later-loop', code='release_not_found')

    def test_missing_or_empty_arrow_is_a_route_conflict(self):
        self.register_example()
        for unset in ({}, {'A': None}, {'A': ''}):
            with self.subTest(unset=unset):
                draft = {**self.sample['west'], 'arrows': {'E': 'A', 'S': 'A', **unset}}
                error = self.error(409, 'POST', '/routes', draft, code='missing_arrow')
                self.assertEqual((error['start'], error['panels']), ('E', ['A']))
                self.error(404, 'GET', '/routes/west-1', code='release_not_found')
        self.assertEqual(self.release()['manifest'][1]['target'], 'W')

    def test_reaching_the_wrong_hall_is_a_route_conflict(self):
        self.register_example()
        draft = {**self.sample['west'], 'arrows': self.sample['east']['arrows']}
        error = self.error(409, 'POST', '/routes', draft, code='wrong_hall')
        self.assertEqual((error['panels'], error['promised_hall'], error['actual_hall']), (['A'], 'W', 'D'))
        self.error(404, 'GET', '/routes/west-1', code='release_not_found')

    def test_bad_map_endpoints_and_start_sets_cannot_be_registered(self):
        original = self.sample['map']
        for change, code in (
            ({'links': [['A', 'missing']]}, 'invalid_link_endpoint'),
            ({'links': [['W', 'A']]}, 'invalid_link_endpoint'),
            ({'links': [['A']]}, 'invalid_link'),
            ({'starts': []}, 'invalid_collection'),
            ({'starts': ['W']}, 'invalid_start'),
        ):
            with self.subTest(change=change):
                self.error(400, 'POST', '/maps', {**original, **change}, code=code)
                self.error(404, 'GET', '/maps/river-map', code='map_not_found')
        self.assertEqual(self.register_example(), original)
        self.error(409, 'POST', '/maps', {**original, 'starts': ['S']}, code='map_exists')
        self.assertEqual(self.ok('GET', '/maps/river-map'), original)
