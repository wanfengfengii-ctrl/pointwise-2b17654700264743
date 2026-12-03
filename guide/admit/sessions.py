from dataclasses import dataclass
from sqlite3 import Connection

from guide.admit.readiness import OpeningEvidence, require_opening_readiness
from guide.contracts import GuideError, identifier
from guide.route.releases import read_release
from guide.sign.reconcile import read_opening_displays


@dataclass(frozen=True)
class Session:
    session_id: str
    venue_id: str
    release_id: str
    color: str
    hall: str
    status: str
    opening: OpeningEvidence


def init_session_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS sessions (
        session_id TEXT PRIMARY KEY NOT NULL, venue_id TEXT NOT NULL,
        release_id TEXT NOT NULL REFERENCES releases(release_id), color TEXT NOT NULL, hall TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('open', 'stopped', 'closed')),
        opening_id TEXT NOT NULL UNIQUE REFERENCES opening_checks(opening_id)
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS sessions_venue_status ON sessions(venue_id, status)')


def find_session(db: Connection, session_id: str) -> Session | None:
    row = db.execute('SELECT * FROM sessions WHERE session_id = ?', (session_id,)).fetchone()
    if row is None:
        return None
    data = dict(row)
    opening_id = data.pop('opening_id')
    evidence = OpeningEvidence(opening_id, data['release_id'], read_opening_displays(db, opening_id))
    return Session(**data, opening=evidence)


def read_session(db: Connection, session_id: str) -> Session:
    session = find_session(db, session_id)
    if session is None:
        raise GuideError(404, 'session_not_found', session_id=session_id)
    return session


def open_session(db: Connection, session_id, release_id) -> Session:
    session_id = identifier(session_id, 'session_id')
    release_id = identifier(release_id, 'release_id')
    existing = find_session(db, session_id)
    if existing is not None:
        if existing.release_id != release_id:
            raise GuideError(409, 'request_conflict', session_id=session_id)
        return existing
    release = read_release(db, release_id)
    evidence = require_opening_readiness(db, session_id, release)
    db.execute('''INSERT INTO sessions(session_id, venue_id, release_id, color, hall, status, opening_id)
        VALUES (?, ?, ?, ?, ?, 'open', ?)''',
        (session_id, release.venue_id, release_id, release.color, release.hall, evidence.opening_id))
    return Session(session_id, release.venue_id, release_id, release.color, release.hall, 'open', evidence)


def set_admission_stopped(db: Connection, session_id: str) -> None:
    cursor = db.execute("UPDATE sessions SET status = 'stopped' WHERE session_id = ? AND status = 'open'",
                        (session_id,))
    if cursor.rowcount != 1:
        raise GuideError(409, 'admission_not_open', session_id=session_id)


def mark_session_closed(db: Connection, session_id: str) -> None:
    cursor = db.execute("UPDATE sessions SET status = 'closed' WHERE session_id = ? AND status = 'stopped'",
                        (session_id,))
    if cursor.rowcount != 1:
        raise GuideError(409, 'session_not_stopped', session_id=session_id)


def has_unclosed_session(db: Connection, venue_id: str) -> bool:
    return db.execute("SELECT 1 FROM sessions WHERE venue_id = ? AND status IN ('open', 'stopped') LIMIT 1",
                      (venue_id,)).fetchone() is not None
