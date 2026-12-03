import json
from dataclasses import asdict
from sqlite3 import Connection

from guide.admit.sessions import mark_session_closed
from guide.contracts import GuideError, identifier
from guide.record.entries import build_entries
from guide.record.halls import group_entries_by_hall
from guide.record.readback import StoredClosure, find_closure, find_closure_for_session, read_closure
from guide.record.sources import collect_closure_sources


def init_closure_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS closures (
        closure_id TEXT PRIMARY KEY NOT NULL,
        session_id TEXT NOT NULL UNIQUE REFERENCES sessions(session_id), snapshot TEXT NOT NULL
    )''')


def freeze_closure(db: Connection, closure_id, session_id) -> StoredClosure:
    closure_id = identifier(closure_id, 'closure_id')
    session_id = identifier(session_id, 'session_id')
    existing = find_closure(db, closure_id)
    if existing is not None:
        if existing.session_id != session_id:
            raise GuideError(409, 'request_conflict', closure_id=closure_id)
        return existing
    existing = find_closure_for_session(db, session_id)
    if existing is not None:
        raise GuideError(409, 'session_already_closed', closure_id=existing.closure_id)
    sources = collect_closure_sources(db, session_id)
    entries = build_entries(sources)
    session = sources.session
    snapshot = {
        'closure_id': closure_id,
        'session_id': session_id,
        'venue_id': session.venue_id,
        'release_id': session.release_id,
        'color': session.color,
        'hall': session.hall,
        'opening': asdict(session.opening),
        'stop': asdict(sources.stop),
        'card_count': len(entries),
        'pages': [asdict(page) for page in group_entries_by_hall(entries)],
    }
    db.execute('INSERT INTO closures(closure_id, session_id, snapshot) VALUES (?, ?, ?)',
               (closure_id, session_id, json.dumps(snapshot, ensure_ascii=False)))
    mark_session_closed(db, session_id)
    return read_closure(db, closure_id)
