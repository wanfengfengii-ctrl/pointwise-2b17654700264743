import json
import subprocess
import sys
import unittest
from contextlib import closing
from copy import deepcopy
from functools import partial
from http.client import HTTPConnection
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Thread


ROOT = Path(__file__).resolve().parents[1]


class ServerProcess:
    def __init__(self, database):
        self.command = [sys.executable, '-B', '-m', 'guide.http', '--db', str(database)]
        self.process = None
        self.port = None

    def start(self):
        if self.process is not None:
            raise RuntimeError('service already started')
        self.process = subprocess.Popen([*self.command, 'serve', '--port', '0'], cwd=ROOT,
                                        stdout=subprocess.PIPE, text=True, encoding='utf-8')
        lines = Queue(maxsize=1)
        stdout = self.process.stdout
        reader = Thread(target=lambda: lines.put(stdout.readline()), daemon=True)
        reader.start()
        try:
            line = lines.get(timeout=10)
        except Empty as error:
            self.stop()
            raise RuntimeError('service startup did not announce a port') from error
        if not line:
            self.stop()
            raise RuntimeError('service exited before announcing a port')
        self.port = json.loads(line)['port']

    def stop(self):
        process = self.process
        if process is None:
            return
        self.process = None
        self.port = None
        try:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        finally:
            process.stdout.close()

    def reopen(self):
        self.stop()
        self.start()

    def initialize_again(self):
        subprocess.run([*self.command, 'init'], cwd=ROOT, check=True, timeout=10)

    def hold_request(self, method, path, body=None):
        return partial(self.request, method, path, deepcopy(body))

    def request(self, method, path, body=None, *, drop_response=False):
        if self.port is None:
            raise RuntimeError('service has not started')
        data = None if body is None else json.dumps(body).encode('utf-8')
        with closing(HTTPConnection('127.0.0.1', self.port, timeout=5)) as connection:
            connection.request(method, path, data, {'Content-Type': 'application/json'})
            with connection.getresponse() as response:
                if drop_response:
                    # 成功响应头在提交后发送，调用方在此丢弃完整业务回执。
                    if response.status != 200:
                        raise AssertionError(f'expected committed success before discarding response, got {response.status}')
                    return None
                return response.status, json.loads(response.read())


class GuideCase(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix='guide-test-')
        self.addCleanup(directory.cleanup)
        self.server = ServerProcess(Path(directory.name) / 'test.sqlite')
        self.addCleanup(self.server.stop)
        self.server.start()
        self.sample = json.loads((ROOT / 'samples' / 'river-bank.json').read_text(encoding='utf-8'))

    def ok(self, method, path, body=None):
        status, payload = self.server.request(method, path, body)
        self.assertEqual(status, 200, payload)
        return payload

    def error(self, expected, method, path, body=None, *, code=None):
        status, payload = self.server.request(method, path, body)
        self.assertEqual(status, expected, payload)
        if code is not None:
            self.assertEqual(payload['error'], code)
        return payload

    def register_example(self):
        return self.ok('POST', '/maps', self.sample['map'])

    def release(self, side='west', **changes):
        return self.ok('POST', '/routes', {**self.sample[side], **changes})

    def install_body(self, release, panel, install_id, **changes):
        arrow = next(item for item in release['manifest'] if item['panel'] == panel)
        return {'install_id': install_id, 'release_id': release['release_id'], **arrow, **changes}

    def mount(self, release, prefix):
        return [self.ok('POST', '/installs', self.install_body(release, arrow['panel'],
                                                              f'{prefix}-{arrow["panel"]}'))
                for arrow in release['manifest']]

    def open_session(self, session_id, release):
        return self.ok('POST', '/sessions', {'session_id': session_id, 'release_id': release['release_id']})

    def open_example(self, session_id='morning'):
        self.register_example()
        release = self.release()
        self.mount(release, 'mount')
        return self.open_session(session_id, release)

    def issue(self, session_id, issue_id):
        return self.ok('POST', '/cards', {'session_id': session_id, 'issue_id': issue_id})

    def depart(self, session_id, card_id, departure_id):
        return self.ok('POST', '/departures', {'departure_id': departure_id, 'session_id': session_id,
                                               'card_id': card_id})

    def stop(self, session_id):
        return self.ok('POST', f'/sessions/{session_id}/stop', {})

    def close_book(self, session_id, closure_id):
        return self.ok('POST', '/closures', {'session_id': session_id, 'closure_id': closure_id})
