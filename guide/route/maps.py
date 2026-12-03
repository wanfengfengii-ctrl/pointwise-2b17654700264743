import json
from dataclasses import asdict, dataclass
from sqlite3 import Connection

from guide.contracts import GuideError, identifier


@dataclass(frozen=True)
class PhysicalMap:
    map_id: str
    venue_id: str
    panels: tuple[str, ...]
    halls: tuple[str, ...]
    links: tuple[tuple[str, str], ...]
    starts: tuple[str, ...]


def init_map_schema(db: Connection) -> None:
    db.execute('''CREATE TABLE IF NOT EXISTS maps (
        map_id TEXT PRIMARY KEY NOT NULL, payload TEXT NOT NULL
    )''')


def _identifiers(values, field: str) -> tuple[str, ...]:
    if not isinstance(values, list) or not values:
        raise GuideError(400, 'invalid_collection', field=field)
    result = tuple(identifier(value, field) for value in values)
    if len(set(result)) != len(result):
        raise GuideError(400, 'duplicate_identifier', field=field)
    return result


def _directed_links(links, panels: set[str], halls: set[str]) -> tuple[tuple[str, str], ...]:
    if not isinstance(links, list):
        raise GuideError(400, 'invalid_collection', field='links')
    endpoints = panels | halls
    result = []
    seen = set()
    for index, pair in enumerate(links):
        if not isinstance(pair, list) or len(pair) != 2:
            raise GuideError(400, 'invalid_link', index=index)
        source = identifier(pair[0], 'link.source')
        target = identifier(pair[1], 'link.target')
        if source not in panels or target not in endpoints:
            raise GuideError(400, 'invalid_link_endpoint', index=index, source=source, target=target)
        edge = (source, target)
        if edge in seen:
            raise GuideError(400, 'duplicate_link', index=index, source=source, target=target)
        seen.add(edge)
        result.append(edge)
    return tuple(result)


def register_map(db: Connection, map_id, venue_id, panels, halls, links, starts) -> PhysicalMap:
    map_id = identifier(map_id, 'map_id')
    venue_id = identifier(venue_id, 'venue_id')
    panels = _identifiers(panels, 'panels')
    halls = _identifiers(halls, 'halls')
    starts = _identifiers(starts, 'starts')
    panel_set, hall_set = set(panels), set(halls)
    if panel_set & hall_set:
        raise GuideError(400, 'overlapping_endpoints', endpoints=sorted(panel_set & hall_set))
    if not set(starts) <= panel_set:
        raise GuideError(400, 'invalid_start', starts=[start for start in starts if start not in panel_set])
    physical = PhysicalMap(map_id, venue_id, panels, halls,
                           _directed_links(links, panel_set, hall_set), starts)
    if db.execute('SELECT 1 FROM maps WHERE map_id = ?', (map_id,)).fetchone():
        raise GuideError(409, 'map_exists', map_id=map_id)
    db.execute('INSERT INTO maps(map_id, payload) VALUES (?, ?)',
               (map_id, json.dumps(asdict(physical), ensure_ascii=False)))
    return physical


def read_map(db: Connection, map_id: str) -> PhysicalMap:
    row = db.execute('SELECT payload FROM maps WHERE map_id = ?', (map_id,)).fetchone()
    if row is None:
        raise GuideError(404, 'map_not_found', map_id=map_id)
    data = json.loads(row['payload'])
    return PhysicalMap(data['map_id'], data['venue_id'], tuple(data['panels']), tuple(data['halls']),
                       tuple((source, target) for source, target in data['links']), tuple(data['starts']))


def has_directed_link(physical: PhysicalMap, source: str, target: str) -> bool:
    return (source, target) in physical.links
