from collections import defaultdict
from dataclasses import dataclass

from guide.record.entries import ClosureEntry


@dataclass(frozen=True)
class HallPage:
    hall: str
    entries: tuple[ClosureEntry, ...]


def group_entries_by_hall(entries: tuple[ClosureEntry, ...]) -> tuple[HallPage, ...]:
    grouped = defaultdict(list)
    for entry in entries:
        grouped[entry.hall].append(entry)
    return tuple(HallPage(hall, tuple(grouped[hall])) for hall in sorted(grouped))
