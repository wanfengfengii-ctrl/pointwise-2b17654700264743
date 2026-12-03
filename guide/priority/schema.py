from sqlite3 import Connection


def init_priority_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS priority_turns (
        turn_id TEXT PRIMARY KEY NOT NULL,
        session_id TEXT NOT NULL UNIQUE,
        first_card_id TEXT NOT NULL,
        registered INTEGER NOT NULL DEFAULT 0,
        transfer_id TEXT,
        transfer_status TEXT CHECK(transfer_status IS NULL OR transfer_status IN ('proposed', 'confirmed')),
        first_departure TEXT,
        issue_id TEXT,
        entrance TEXT,
        card_id TEXT,
        issue_status TEXT CHECK(issue_status IS NULL OR issue_status IN ('issued', 'verified', 'rejected')),
        issue_receipt TEXT,
        ledger TEXT
    )''')
