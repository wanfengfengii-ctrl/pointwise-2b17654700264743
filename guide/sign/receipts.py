from dataclasses import dataclass
from sqlite3 import Connection


@dataclass(frozen=True)
class InstallReceipt:
    install_id: str
    release_id: str
    venue_id: str
    panel: str
    color: str
    target: str
    display_seq: int


def init_install_receipt_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS install_receipts (
        display_seq INTEGER PRIMARY KEY,
        install_id TEXT NOT NULL UNIQUE, release_id TEXT NOT NULL REFERENCES releases(release_id),
        venue_id TEXT NOT NULL, panel TEXT NOT NULL, color TEXT NOT NULL, target TEXT NOT NULL
    )''')


def find_install_receipt(db: Connection, install_id: str) -> InstallReceipt | None:
    row = db.execute('SELECT * FROM install_receipts WHERE install_id = ?', (install_id,)).fetchone()
    return InstallReceipt(**dict(row)) if row is not None else None


def append_install_receipt(db: Connection, install_id: str, release_id: str, venue_id: str,
                           panel: str, color: str, target: str) -> InstallReceipt:
    cursor = db.execute('''INSERT INTO install_receipts(install_id, release_id, venue_id, panel, color, target)
        VALUES (?, ?, ?, ?, ?, ?)''', (install_id, release_id, venue_id, panel, color, target))
    return InstallReceipt(install_id, release_id, venue_id, panel, color, target, cursor.lastrowid)
