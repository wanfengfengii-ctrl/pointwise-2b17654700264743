from dataclasses import dataclass
from sqlite3 import Connection

from guide.admit.sessions import read_session, set_admission_stopped
from guide.contracts import GuideError
from guide.exit.presence import read_presence


@dataclass(frozen=True)
class StopRecord:
    session_id: str


def init_stop_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS stops (
        session_id TEXT PRIMARY KEY NOT NULL REFERENCES sessions(session_id)
    )''')


def read_stop_record(db: Connection, session_id: str) -> StopRecord | None:
    row = db.execute('SELECT session_id FROM stops WHERE session_id = ?', (session_id,)).fetchone()
    return StopRecord(row['session_id']) if row is not None else None


def stop_admission(db: Connection, session_id: str) -> StopRecord:
    read_session(db, session_id)
    existing = read_stop_record(db, session_id)
    if existing is not None:
        return existing
    set_admission_stopped(db, session_id)
    db.execute('INSERT INTO stops(session_id) VALUES (?)', (session_id,))
    return StopRecord(session_id)


def require_close_ready(db: Connection, session_id: str) -> StopRecord:
    session = read_session(db, session_id)
    stop = read_stop_record(db, session_id)
    presence = read_presence(db, session_id)
    if stop is None or session.status != 'stopped':
        raise GuideError(409, 'admission_not_stopped', pending_cards=presence.pending_cards)
    if presence.pending_cards:
        raise GuideError(409, 'visitors_still_present', pending_cards=presence.pending_cards)
    return stop
