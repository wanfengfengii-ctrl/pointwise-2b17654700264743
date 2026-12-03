import json
from dataclasses import asdict, dataclass
from sqlite3 import Connection

from guide.contracts import GuideError, identifier
from guide.route.drafts import prepare_draft
from guide.route.manifest import ExpectedArrow, build_manifest
from guide.route.maps import read_map
from guide.route.walks import StartWalk, walk_all_starts


@dataclass(frozen=True)
class RouteRelease:
    release_id: str
    map_id: str
    venue_id: str
    color: str
    hall: str
    walks: tuple[StartWalk, ...]
    manifest: tuple[ExpectedArrow, ...]


def init_release_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS releases (
        release_id TEXT PRIMARY KEY NOT NULL, map_id TEXT NOT NULL REFERENCES maps(map_id),
        payload TEXT NOT NULL
    )''')


def freeze_route(db: Connection, release_id, map_id, color, hall, arrows) -> RouteRelease:
    release_id = identifier(release_id, 'release_id')
    map_id = identifier(map_id, 'map_id')
    if db.execute('SELECT 1 FROM releases WHERE release_id = ?', (release_id,)).fetchone():
        raise GuideError(409, 'release_exists', release_id=release_id)
    physical = read_map(db, map_id)
    draft = prepare_draft(physical, release_id, color, hall, arrows)
    walks = walk_all_starts(physical, draft)
    release = RouteRelease(draft.release_id, physical.map_id, physical.venue_id, draft.color,
                           draft.hall, walks, build_manifest(draft, walks))
    db.execute('INSERT INTO releases(release_id, map_id, payload) VALUES (?, ?, ?)',
               (release_id, map_id, json.dumps(asdict(release), ensure_ascii=False)))
    return release


def read_release(db: Connection, release_id: str) -> RouteRelease:
    row = db.execute('SELECT payload FROM releases WHERE release_id = ?', (release_id,)).fetchone()
    if row is None:
        raise GuideError(404, 'release_not_found', release_id=release_id)
    data = json.loads(row['payload'])
    data['walks'] = tuple(StartWalk(walk['start'], tuple(walk['steps'])) for walk in data['walks'])
    data['manifest'] = tuple(ExpectedArrow(**arrow) for arrow in data['manifest'])
    return RouteRelease(**data)
