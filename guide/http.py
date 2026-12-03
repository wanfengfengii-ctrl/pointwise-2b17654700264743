from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from guide.admit.cards import init_card_schema, issue_card
from guide.admit.receipts import init_issue_receipt_schema, read_issue_receipt_for_card
from guide.admit.sessions import init_session_schema, open_session, read_session
from guide.contracts import GuideError, check_fields, identifier
from guide.exit.closing import init_stop_schema, stop_admission
from guide.exit.departures import register_departure
from guide.exit.presence import read_presence
from guide.exit.receipts import init_departure_schema
from guide.priority.http_api import handle_priority
from guide.priority.ledger import attach_closure_priority, stop_blocker
from guide.priority.schema import init_priority_schema
from guide.record.closure import freeze_closure, init_closure_schema
from guide.record.readback import read_closure
from guide.route.maps import init_map_schema, read_map, register_map
from guide.route.releases import freeze_route, init_release_schema, read_release
from guide.sign.installs import InstallRequest, install_panel
from guide.sign.panels import init_panel_schema, read_display
from guide.sign.receipts import init_install_receipt_schema
from guide.sign.reconcile import init_readiness_schema


@contextmanager
def _transaction(database, *, write: bool):
    with closing(sqlite3.connect(database, timeout=5, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        with db:
            yield db


def initialize_database(database) -> None:
    with _transaction(database, write=True) as db:
        for initialize in (
            init_map_schema, init_release_schema, init_install_receipt_schema, init_panel_schema,
            init_readiness_schema, init_session_schema, init_card_schema, init_issue_receipt_schema,
            init_departure_schema, init_stop_schema, init_closure_schema, init_priority_schema,
        ):
            initialize(db)


def _install(db, **body):
    return install_panel(db, InstallRequest(**body))


def _close(db, **body):
    stored = freeze_closure(db, **body)
    book = stored.book
    attach_closure_priority(db, body['session_id'], book)
    return book


_POST = {
    'maps': (register_map, ('map_id', 'venue_id', 'panels', 'halls', 'links', 'starts')),
    'routes': (freeze_route, ('release_id', 'map_id', 'color', 'hall', 'arrows')),
    'installs': (_install, ('install_id', 'release_id', 'panel', 'color', 'target')),
    'sessions': (open_session, ('session_id', 'release_id')),
    'cards': (issue_card, ('session_id', 'issue_id')),
    'departures': (register_departure, ('departure_id', 'session_id', 'card_id')),
    'closures': (_close, ('closure_id', 'session_id')),
}

_GET = {
    'maps': (read_map, 'map_id'),
    'routes': (read_release, 'release_id'),
    'sessions': (read_session, 'session_id'),
    'cards': (read_issue_receipt_for_card, 'card_id'),
    'closures': (read_closure, 'closure_id'),
}


class GuideRequestHandler(BaseHTTPRequestHandler):
    server: GuideHTTPServer

    def log_message(self, format, *args):
        return

    def do_GET(self):
        self._handle(write=False)

    def do_POST(self):
        self._handle(write=True)

    def _read_body(self) -> dict:
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError as error:
            raise GuideError(400, 'invalid_content_length') from error
        if length < 0 or length > 1_048_576:
            raise GuideError(400, 'invalid_content_length')
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise GuideError(400, 'incomplete_body')
        try:
            body = json.loads(raw.decode('utf-8'))
        except (UnicodeError, ValueError, RecursionError) as error:
            raise GuideError(400, 'invalid_json') from error
        if not isinstance(body, dict):
            raise GuideError(400, 'expected_object')
        return body

    def _write_result(self, db, parts, body):
        if len(parts) == 1 and parts[0] in _POST:
            operation, fields = _POST[parts[0]]
            check_fields(body, *fields)
            return operation(db, **body)
        match parts:
            case ['sessions', raw_id, 'stop']:
                check_fields(body)
                session_id = identifier(raw_id, 'session_id')
                blocker = stop_blocker(db, session_id)
                if blocker is not None:
                    raise GuideError(202, blocker.pop('error'), **blocker)
                stop = stop_admission(db, session_id)
                presence = read_presence(db, session_id)
                return {'stop': asdict(stop), 'pending_cards': presence.pending_cards,
                        'remaining': presence.remaining}
        raise GuideError(404, 'endpoint_not_found')

    def _read_result(self, db, parts):
        match parts:
            case ['panels', raw_venue, raw_panel]:
                venue_id = identifier(raw_venue, 'venue_id')
                panel = identifier(raw_panel, 'panel')
                display = read_display(db, venue_id, panel)
                if display is None:
                    raise GuideError(404, 'display_not_found', venue_id=venue_id, panel=panel)
                return display
            case [resource, raw_id] if resource in _GET:
                operation, field = _GET[resource]
                resource_id = identifier(raw_id, field, limit=85 if resource == 'cards' else 80)
                result = operation(db, resource_id)
                return result.book if resource == 'closures' else result
        raise GuideError(404, 'endpoint_not_found')

    def _handle(self, *, write: bool) -> None:
        try:
            parts = [unquote(part) for part in urlsplit(self.path).path.split('/')[1:]]
            body = self._read_body() if write else None
            if parts and parts[0] == 'priority-turns':
                result = handle_priority(self.server.database, self.command, parts, body)
                self._send(200, result)
                return
            with _transaction(self.server.database, write=write) as db:
                result = self._write_result(db, parts, body) if write else self._read_result(db, parts)
            self._send(200, result if isinstance(result, dict) else asdict(result))
        except GuideError as error:
            self._send(error.status, {'error': error.code, **error.details})
        except sqlite3.OperationalError as error:
            code = getattr(error, 'sqlite_errorcode', 0) & 255
            if code not in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
                raise
            self._send(503, {'error': 'database_busy'})

    def _send(self, status: int, payload: dict) -> None:
        content = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        try:
            self.end_headers()
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            return


class GuideHTTPServer(ThreadingHTTPServer):
    def __init__(self, address, database):
        self.database = database
        super().__init__(address, GuideRequestHandler)


def main() -> int:
    parser = argparse.ArgumentParser(description='河岸科学展馆导览服务')
    parser.add_argument('--db', required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('init')
    serve = commands.add_parser('serve')
    serve.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    initialize_database(args.db)
    if args.command == 'init':
        return 0
    with GuideHTTPServer(('127.0.0.1', args.port), args.db) as server:
        print(json.dumps({'port': server.server_port}), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
