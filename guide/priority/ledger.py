"""Exit-desk ledger access used to verify and check in priority turns."""
import json
import sqlite3

from guide.admit.cards import list_issued_cards
from guide.admit.sessions import find_session
from guide.contracts import GuideError
from guide.exit.presence import read_presence
from guide.exit.receipts import find_departure_for_card, find_departure_request
from guide.priority import store


def ledger_snapshot(db, session_id: str) -> dict:
    session = find_session(db, session_id)
    if session is None:
        raise GuideError(404, 'session_not_found', session_id=session_id)
    cards = {}
    departures = {}
    for card in list_issued_cards(db, session_id):
        cards[card.card_id] = {
            'card_id': card.card_id, 'session_id': card.session_id, 'release_id': card.release_id,
            'color': card.color, 'hall': card.hall, 'opening_id': card.opening_id,
            'issue_seq': card.issue_seq,
        }
        departure = find_departure_for_card(db, card.card_id)
        if departure is not None:
            departures[card.card_id] = {
                'departure_id': departure.departure_id, 'session_id': departure.session_id,
                'card_id': departure.card_id,
            }
    return {
        'session': {'session_id': session.session_id, 'venue_id': session.venue_id,
                    'release_id': session.release_id, 'color': session.color, 'hall': session.hall,
                    'status': session.status},
        'cards': cards,
        'departures': departures,
    }


def _receipt_doc(body: dict) -> dict:
    return {field: body[field] for field in (
        'turn_id', 'session_id', 'first_card_id', 'first_departure', 'card_id',
        'issue_id', 'entrance', 'transfer_id')}


def checkin_continuation(db, body: dict) -> dict:
    """Verify an issued continuation against the original ledger and admit it."""
    receipt = _receipt_doc(body)
    turn = store.get_turn(db, receipt['turn_id'])
    if turn is not None and turn['issue_status'] == 'verified':
        existing = turn['issue_receipt']
        if existing['issue_id'] != receipt['issue_id'] or existing['card_id'] != receipt['card_id']:
            raise GuideError(409, 'confirmation_rejected', turn_id=receipt['turn_id'])
        return existing
    session = find_session(db, receipt['session_id'])
    if session is None:
        raise GuideError(404, 'session_not_found', session_id=receipt['session_id'])
    if receipt['entrance'] not in ('E', 'S'):
        raise GuideError(409, 'confirmation_rejected', turn_id=receipt['turn_id'])
    if receipt['entrance'] == 'S' and not receipt['transfer_id']:
        raise GuideError(409, 'confirmation_rejected', turn_id=receipt['turn_id'])
    first_departure = find_departure_for_card(db, receipt['first_card_id'])
    if (first_departure is None
            or first_departure.departure_id != receipt['first_departure']['departure_id']):
        raise GuideError(202, 'departure_pending', turn_id=receipt['turn_id'])
    bound = find_departure_request(db, receipt['first_departure']['departure_id'])
    if bound is not None and bound.card_id != receipt['first_card_id']:
        raise GuideError(409, 'confirmation_rejected', turn_id=receipt['turn_id'])
    existing_issue = db.execute('SELECT card_id FROM issue_receipts WHERE issue_id = ?',
                                (receipt['issue_id'],)).fetchone()
    if existing_issue is not None:
        if existing_issue['card_id'] != receipt['card_id']:
            raise GuideError(409, 'confirmation_rejected', issue_id=receipt['issue_id'])
        return _confirm(db, receipt)
    if db.execute('SELECT 1 FROM cards WHERE card_id = ?', (receipt['card_id'],)).fetchone() is not None:
        raise GuideError(409, 'confirmation_rejected', card_id=receipt['card_id'])
    try:
        db.execute('''INSERT INTO cards(card_id, session_id, release_id, color, hall, opening_id)
            VALUES (?, ?, ?, ?, ?, ?)''',
                   (receipt['card_id'], session.session_id, session.release_id, session.color,
                    session.hall, session.opening.opening_id))
        db.execute('INSERT INTO issue_receipts(issue_id, card_id) VALUES (?, ?)',
                   (receipt['issue_id'], receipt['card_id']))
    except sqlite3.IntegrityError as error:
        raise GuideError(409, 'confirmation_rejected', turn_id=receipt['turn_id']) from error
    return _confirm(db, receipt)


def _confirm(db, receipt: dict) -> dict:
    incoming = {
        'turn_id': receipt['turn_id'], 'session_id': receipt['session_id'],
        'first_card_id': receipt['first_card_id'], 'registered': 1,
        'transfer_id': receipt['transfer_id'],
        'transfer_status': 'confirmed' if receipt['transfer_id'] else None,
        'first_departure': receipt['first_departure'], 'issue_id': receipt['issue_id'],
        'entrance': receipt['entrance'], 'card_id': receipt['card_id'],
        'issue_status': 'verified', 'issue_receipt': receipt,
    }
    store.merge_turn(db, incoming)
    return receipt


def stop_blocker(db, session_id: str) -> dict | None:
    turn = store.find_turn_for_session(db, session_id)
    if turn is None or turn['issue_status'] == 'verified':
        return None
    presence = read_presence(db, session_id)
    return {'error': 'continuation_pending', 'turn_id': turn['turn_id'],
            'pending_cards': list(presence.pending_cards), 'remaining': presence.remaining}


def closure_priority_turn(db, session_id: str) -> dict | None:
    turn = store.find_turn_for_session(db, session_id)
    if turn is None or turn['issue_status'] != 'verified' or turn['issue_receipt'] is None:
        return None
    return turn['issue_receipt']


def attach_closure_priority(db, session_id: str, snapshot: dict) -> None:
    """Persist the continuation first receipt into a trial-session closure."""
    receipt = closure_priority_turn(db, session_id)
    if receipt is None:
        return
    row = db.execute('SELECT closure_id, snapshot FROM closures WHERE session_id = ?',
                     (session_id,)).fetchone()
    if row is None:
        return
    book = json.loads(row['snapshot'])
    book['priority_turn'] = receipt
    db.execute('UPDATE closures SET snapshot = ? WHERE closure_id = ?',
               (json.dumps(book, ensure_ascii=False), row['closure_id']))
    snapshot['priority_turn'] = receipt
