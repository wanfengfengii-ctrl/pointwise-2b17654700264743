from dataclasses import dataclass
from sqlite3 import Connection


@dataclass(frozen=True)
class DepartureReceipt:
    departure_id: str
    session_id: str
    card_id: str


def init_departure_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS departures (
        departure_id TEXT PRIMARY KEY NOT NULL,
        session_id TEXT NOT NULL REFERENCES sessions(session_id),
        card_id TEXT NOT NULL UNIQUE REFERENCES cards(card_id)
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS departures_session ON departures(session_id)')
    db.execute('''CREATE TABLE IF NOT EXISTS departure_requests (
        request_id TEXT PRIMARY KEY NOT NULL,
        departure_id TEXT NOT NULL REFERENCES departures(departure_id)
    )''')


def find_departure_request(db: Connection, request_id: str) -> DepartureReceipt | None:
    row = db.execute('''SELECT d.* FROM departure_requests AS r JOIN departures AS d USING (departure_id)
        WHERE r.request_id = ?''', (request_id,)).fetchone()
    return DepartureReceipt(**dict(row)) if row is not None else None


def find_departure_for_card(db: Connection, card_id: str) -> DepartureReceipt | None:
    row = db.execute('SELECT * FROM departures WHERE card_id = ?', (card_id,)).fetchone()
    return DepartureReceipt(**dict(row)) if row is not None else None


def save_first_departure(db: Connection, departure_id: str, session_id: str,
                         card_id: str) -> DepartureReceipt:
    db.execute('INSERT INTO departures(departure_id, session_id, card_id) VALUES (?, ?, ?)',
               (departure_id, session_id, card_id))
    return DepartureReceipt(departure_id, session_id, card_id)


def bind_departure_request(db: Connection, request_id: str, receipt: DepartureReceipt) -> None:
    db.execute('INSERT INTO departure_requests(request_id, departure_id) VALUES (?, ?)',
               (request_id, receipt.departure_id))


def list_departures(db: Connection, session_id: str) -> tuple[DepartureReceipt, ...]:
    rows = db.execute('SELECT * FROM departures WHERE session_id = ? ORDER BY card_id', (session_id,))
    return tuple(DepartureReceipt(**dict(row)) for row in rows)
