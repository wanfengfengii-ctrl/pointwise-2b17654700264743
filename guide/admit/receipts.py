from dataclasses import dataclass
from sqlite3 import Connection

from guide.contracts import GuideError


@dataclass(frozen=True)
class IssueReceipt:
    issue_id: str
    card_id: str
    session_id: str
    release_id: str
    color: str
    hall: str
    opening_id: str
    issue_seq: int


def init_issue_receipt_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS issue_receipts (
        issue_id TEXT PRIMARY KEY NOT NULL,
        card_id TEXT NOT NULL UNIQUE REFERENCES cards(card_id)
    )''')


def _read(db: Connection, column: str, value: str) -> IssueReceipt | None:
    row = db.execute(f'''SELECT r.issue_id, c.* FROM issue_receipts AS r
        JOIN cards AS c USING (card_id) WHERE {column} = ?''', (value,)).fetchone()
    return IssueReceipt(**dict(row)) if row is not None else None


def find_issue_receipt(db: Connection, issue_id: str) -> IssueReceipt | None:
    return _read(db, 'r.issue_id', issue_id)


def save_issue_receipt(db: Connection, issue_id: str, card_id: str) -> IssueReceipt:
    db.execute('INSERT INTO issue_receipts(issue_id, card_id) VALUES (?, ?)', (issue_id, card_id))
    return read_issue_receipt_for_card(db, card_id)


def read_issue_receipt_for_card(db: Connection, card_id: str) -> IssueReceipt:
    receipt = _read(db, 'c.card_id', card_id)
    if receipt is None:
        raise GuideError(404, 'card_not_found', card_id=card_id)
    return receipt
