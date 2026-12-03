from dataclasses import dataclass
from sqlite3 import Connection

from guide.admit.receipts import IssueReceipt, find_issue_receipt, save_issue_receipt
from guide.admit.sessions import find_session
from guide.contracts import GuideError, identifier


@dataclass(frozen=True)
class GuideCard:
    card_id: str
    session_id: str
    release_id: str
    color: str
    hall: str
    opening_id: str
    issue_seq: int


def init_card_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS cards (
        issue_seq INTEGER PRIMARY KEY, card_id TEXT NOT NULL UNIQUE,
        session_id TEXT NOT NULL REFERENCES sessions(session_id),
        release_id TEXT NOT NULL REFERENCES releases(release_id), color TEXT NOT NULL, hall TEXT NOT NULL,
        opening_id TEXT NOT NULL REFERENCES opening_checks(opening_id)
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS cards_session_order ON cards(session_id, issue_seq)')


def issue_card(db: Connection, session_id, issue_id) -> IssueReceipt:
    session_id = identifier(session_id, 'session_id')
    issue_id = identifier(issue_id, 'issue_id')
    receipt = find_issue_receipt(db, issue_id)
    if receipt is not None:
        if receipt.session_id != session_id:
            raise GuideError(409, 'request_conflict', issue_id=issue_id)
        return receipt
    session = find_session(db, session_id)
    if session is None or session.status != 'open':
        raise GuideError(409, 'admission_unavailable', session_id=session_id)
    card_id = f'card-{issue_id}'
    db.execute('''INSERT INTO cards(card_id, session_id, release_id, color, hall, opening_id)
        VALUES (?, ?, ?, ?, ?, ?)''',
        (card_id, session_id, session.release_id, session.color, session.hall, session.opening.opening_id))
    return save_issue_receipt(db, issue_id, card_id)


def read_card(db: Connection, card_id: str) -> GuideCard:
    row = db.execute('SELECT * FROM cards WHERE card_id = ?', (card_id,)).fetchone()
    if row is None:
        raise GuideError(404, 'card_not_found', card_id=card_id)
    return GuideCard(**dict(row))


def list_issued_cards(db: Connection, session_id: str) -> tuple[GuideCard, ...]:
    rows = db.execute('SELECT * FROM cards WHERE session_id = ? ORDER BY issue_seq', (session_id,))
    return tuple(GuideCard(**dict(row)) for row in rows)
