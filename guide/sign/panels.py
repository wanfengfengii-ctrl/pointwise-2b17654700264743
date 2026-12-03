from dataclasses import dataclass
from sqlite3 import Connection


@dataclass(frozen=True)
class PanelDisplay:
    venue_id: str
    panel: str
    color: str
    target: str
    install_id: str
    display_seq: int


def init_panel_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS panels (
        venue_id TEXT NOT NULL, panel TEXT NOT NULL,
        display_seq INTEGER NOT NULL UNIQUE REFERENCES install_receipts(display_seq),
        PRIMARY KEY (venue_id, panel)
    )''')


def read_display(db: Connection, venue_id: str, panel: str) -> PanelDisplay | None:
    row = db.execute('''SELECT p.venue_id, p.panel, r.color, r.target, r.install_id, r.display_seq
        FROM panels AS p JOIN install_receipts AS r USING (display_seq)
        WHERE p.venue_id = ? AND p.panel = ?''', (venue_id, panel)).fetchone()
    return PanelDisplay(**dict(row)) if row is not None else None


def set_display(db: Connection, display_seq: int) -> None:
    cursor = db.execute('''INSERT INTO panels(venue_id, panel, display_seq)
        SELECT venue_id, panel, display_seq FROM install_receipts WHERE display_seq = ?
        ON CONFLICT(venue_id, panel) DO UPDATE SET display_seq = excluded.display_seq''',
        (display_seq,))
    if cursor.rowcount != 1:
        raise ValueError('panel display requires one install receipt')
