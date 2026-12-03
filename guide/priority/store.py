"""Durable storage and monotonic fact merging for one desk's priority turns."""
import json
import sqlite3
from contextlib import closing, contextmanager

from guide.contracts import GuideError

TURN_FIELDS = (
    'turn_id', 'session_id', 'first_card_id', 'registered', 'transfer_id', 'transfer_status',
    'first_departure', 'issue_id', 'entrance', 'card_id', 'issue_status', 'issue_receipt', 'ledger',
)


@contextmanager
def connect(database, *, write: bool):
    with closing(sqlite3.connect(database, timeout=5, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        try:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        except sqlite3.OperationalError as error:
            code = getattr(error, 'sqlite_errorcode', 0) & 255
            if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise GuideError(503, 'database_busy') from error
            raise
        with db:
            yield db


def _decode(row) -> dict | None:
    if row is None:
        return None
    view = dict(row)
    for key in ('first_departure', 'issue_receipt', 'ledger'):
        view[key] = None if view[key] is None else json.loads(view[key])
    return view


def get_turn(db, turn_id: str) -> dict | None:
    row = db.execute('SELECT * FROM priority_turns WHERE turn_id = ?', (turn_id,)).fetchone()
    return _decode(row)


def require_turn(db, turn_id: str) -> dict:
    turn = get_turn(db, turn_id)
    if turn is None:
        raise GuideError(404, 'turn_not_found', turn_id=turn_id)
    return turn


def find_turn_for_session(db, session_id: str) -> dict | None:
    row = db.execute('SELECT * FROM priority_turns WHERE session_id = ?', (session_id,)).fetchone()
    return _decode(row)


def insert_turn(db, turn_id: str, session_id: str, first_card_id: str) -> dict:
    try:
        db.execute('''INSERT INTO priority_turns(turn_id, session_id, first_card_id, registered)
            VALUES (?, ?, ?, 0)''', (turn_id, session_id, first_card_id))
    except sqlite3.IntegrityError as error:
        raise GuideError(409, 'session_turn_exists', session_id=session_id) from error
    return require_turn(db, turn_id)


def save_turn(db, turn: dict) -> None:
    encoded = dict(turn)
    for key in ('first_departure', 'issue_receipt', 'ledger'):
        encoded[key] = None if encoded[key] is None else json.dumps(encoded[key], ensure_ascii=False)
    placeholders = ', '.join(f'{field} = :{field}' for field in TURN_FIELDS if field != 'turn_id')
    db.execute(f'UPDATE priority_turns SET {placeholders} WHERE turn_id = :turn_id', encoded)


def _max_ledger(left: dict | None, right: dict | None) -> dict | None:
    if left is None:
        return right
    if right is None:
        return left
    merged = dict(left)
    merged['cards'] = {**left.get('cards', {}), **right.get('cards', {})}
    merged['departures'] = {**left.get('departures', {}), **right.get('departures', {})}
    merged['sessions'] = {**left.get('sessions', {}), **right.get('sessions', {})}
    return merged


def merge_turn(db, incoming: dict) -> dict:
    """Merge another desk's view of a turn using monotonic, keyed facts."""
    turn = get_turn(db, incoming['turn_id'])
    if turn is None:
        turn = insert_turn(db, incoming['turn_id'], incoming['session_id'], incoming['first_card_id'])
    else:
        if (turn['session_id'], turn['first_card_id']) != (
                incoming['session_id'], incoming['first_card_id']):
            raise GuideError(409, 'request_conflict', turn_id=incoming['turn_id'])
    if incoming.get('registered'):
        turn['registered'] = 1
    if incoming.get('transfer_id') is not None:
        if turn['transfer_id'] is not None and turn['transfer_id'] != incoming['transfer_id']:
            raise GuideError(409, 'transfer_conflict', turn_id=incoming['turn_id'])
        turn['transfer_id'] = incoming['transfer_id']
        if incoming.get('transfer_status') == 'confirmed' or turn['transfer_status'] == 'confirmed':
            turn['transfer_status'] = 'confirmed'
        elif turn['transfer_status'] is None:
            turn['transfer_status'] = incoming.get('transfer_status') or 'proposed'
    if incoming.get('first_departure') is not None:
        turn['first_departure'] = incoming['first_departure']
    if incoming.get('issue_id') is not None:
        if turn['issue_id'] is not None and turn['issue_id'] != incoming['issue_id']:
            raise GuideError(409, 'issue_conflict', turn_id=incoming['turn_id'])
        turn['issue_id'] = incoming['issue_id']
        turn['entrance'] = incoming.get('entrance') or turn['entrance']
        turn['card_id'] = incoming.get('card_id') or turn['card_id']
        if turn['issue_status'] != 'verified':
            turn['issue_status'] = incoming.get('issue_status') or turn['issue_status']
        if incoming.get('issue_receipt') is not None:
            turn['issue_receipt'] = incoming['issue_receipt']
    turn['ledger'] = _max_ledger(turn.get('ledger'), incoming.get('ledger'))
    save_turn(db, turn)
    return require_turn(db, turn['turn_id'])


def list_turn_ids(db) -> tuple[str, ...]:
    rows = db.execute('SELECT turn_id FROM priority_turns ORDER BY turn_id')
    return tuple(row['turn_id'] for row in rows)
