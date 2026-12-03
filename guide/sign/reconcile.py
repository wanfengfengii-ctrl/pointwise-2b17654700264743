import json
from dataclasses import asdict, dataclass
from sqlite3 import Connection

from guide.route.releases import RouteRelease
from guide.sign.panels import PanelDisplay, read_display


@dataclass(frozen=True)
class ReadinessCheck:
    release_id: str
    missing: tuple[str, ...]
    mismatched: tuple[str, ...]
    displays: tuple[PanelDisplay, ...]


def init_readiness_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS opening_checks (
        opening_id TEXT PRIMARY KEY NOT NULL,
        release_id TEXT NOT NULL REFERENCES releases(release_id), displays TEXT NOT NULL
    )''')


def check_release_display(db: Connection, release: RouteRelease) -> ReadinessCheck:
    missing = []
    mismatched = []
    matching = []
    for expected in release.manifest:
        current = read_display(db, release.venue_id, expected.panel)
        if current is None:
            missing.append(expected.panel)
        elif (current.color, current.target) != (expected.color, expected.target):
            mismatched.append(expected.panel)
        else:
            matching.append(current)
    return ReadinessCheck(release.release_id, tuple(missing), tuple(mismatched), tuple(matching))


def save_opening_check(db: Connection, opening_id: str, check: ReadinessCheck) -> None:
    displays = json.dumps([asdict(display) for display in check.displays], ensure_ascii=False)
    db.execute('INSERT INTO opening_checks(opening_id, release_id, displays) VALUES (?, ?, ?)',
               (opening_id, check.release_id, displays))


def read_opening_displays(db: Connection, opening_id: str) -> tuple[PanelDisplay, ...]:
    row = db.execute('SELECT displays FROM opening_checks WHERE opening_id = ?', (opening_id,)).fetchone()
    if row is None:
        raise ValueError('session has no opening check')
    return tuple(PanelDisplay(**data) for data in json.loads(row['displays']))
