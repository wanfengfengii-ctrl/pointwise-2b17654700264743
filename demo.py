import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import Request, urlopen

from guide.http import GuideHTTPServer, initialize_database


def run_day(port: int, sample: dict) -> None:
    def call(path, body=None):
        data = None if body is None else json.dumps(body).encode('utf-8')
        request = Request(f'http://127.0.0.1:{port}{path}', data=data,
                          headers={'Content-Type': 'application/json'})
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    registered = call('/maps', sample['map'])
    release = call('/routes', sample['west'])
    receipts = [call('/installs', {'install_id': f'fit-{arrow["panel"]}',
                                  'release_id': release['release_id'], **arrow})
                for arrow in release['manifest']]
    opened = call('/sessions', {'session_id': 'morning', 'release_id': release['release_id']})
    card = call('/cards', {'session_id': 'morning', 'issue_id': 'visitor-1'})
    stopped = call('/sessions/morning/stop', {})
    departure = call('/departures', {'departure_id': 'leave-1', 'session_id': 'morning',
                                     'card_id': card['card_id']})
    book = call('/closures', {'closure_id': 'morning-book', 'session_id': 'morning'})
    readback = call('/closures/morning-book')

    expected = {
        'walks': [{'start': 'E', 'steps': ['E', 'A', 'W']}, {'start': 'S', 'steps': ['S', 'A', 'W']}],
        'manifest': [{'panel': 'E', 'color': 'blue', 'target': 'A'},
                     {'panel': 'A', 'color': 'blue', 'target': 'W'},
                     {'panel': 'S', 'color': 'blue', 'target': 'A'}],
    }
    actual = {'walks': release['walks'], 'manifest': release['manifest']}
    downstream_expected = {
        'opening_receipts': ['fit-E', 'fit-A', 'fit-S'],
        'card': ['blue', 'W'], 'pending_at_stop': ['card-visitor-1'],
        'remaining_after_exit': 0, 'hall_cards': [['W', ['card-visitor-1']]],
    }
    downstream_actual = {
        'opening_receipts': [item['install_id'] for item in opened['opening']['displays']],
        'card': [card['color'], card['hall']], 'pending_at_stop': stopped['pending_cards'],
        'remaining_after_exit': departure['remaining'],
        'hall_cards': [[page['hall'], [entry['card_id'] for entry in page['entries']]]
                       for page in readback['pages']],
    }
    opened_orders = [item['display_seq'] for item in opened['opening']['displays']]
    installed_orders = [receipt['display_seq'] for receipt in receipts]
    if (registered != sample['map'] or actual != expected or downstream_actual != downstream_expected
            or opened_orders != installed_orders or readback != book):
        raise RuntimeError('演示结果与实际刷牌及手算路径不符')
    entry = readback['pages'][0]['entries'][0]
    if entry['issue'] != card or entry['departure'] != departure['receipt']:
        raise RuntimeError('收场册未保留发卡及离场原执')
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'V1', 'input': sample['west'], 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': ['guide/route/walks.py', 'guide/route/manifest.py', 'guide/sign/reconcile.py',
                       'guide/admit/cards.py', 'guide/record/closure.py'],
        'oracle': '按样例有向连廊分别手走 E、S 至 W，A 只领一次安装项，逐牌对照开场所引实显序，并复领原册。',
    }, ensure_ascii=False))


def main() -> None:
    sample = json.loads((Path(__file__).with_name('samples') / 'river-bank.json').read_text(encoding='utf-8'))
    with TemporaryDirectory(prefix='guide-demo-') as directory:
        database = Path(directory) / 'guide.sqlite'
        initialize_database(database)
        with GuideHTTPServer(('127.0.0.1', 0), database) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                run_day(server.server_port, sample)
            finally:
                server.shutdown()
                worker.join()


if __name__ == '__main__':
    main()
