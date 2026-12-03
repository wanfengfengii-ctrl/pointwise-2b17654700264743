import json
from dataclasses import dataclass
from sqlite3 import Connection

from guide.contracts import GuideError


@dataclass(frozen=True)
class StoredClosure:
    closure_id: str
    session_id: str
    book: dict


def _decode(row) -> StoredClosure | None:
    if row is None:
        return None
    return StoredClosure(row['closure_id'], row['session_id'], json.loads(row['snapshot']))


def find_closure(db: Connection, closure_id: str) -> StoredClosure | None:
    row = db.execute('SELECT * FROM closures WHERE closure_id = ?', (closure_id,)).fetchone()
    return _decode(row)


def read_closure(db: Connection, closure_id: str) -> StoredClosure:
    result = find_closure(db, closure_id)
    if result is None:
        raise GuideError(404, 'closure_not_found', closure_id=closure_id)
    return result


def find_closure_for_session(db: Connection, session_id: str) -> StoredClosure | None:
    row = db.execute('SELECT * FROM closures WHERE session_id = ?', (session_id,)).fetchone()
    return _decode(row)
