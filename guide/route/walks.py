from dataclasses import dataclass

from guide.route.drafts import RouteConflict, RouteDraft
from guide.route.maps import PhysicalMap


@dataclass(frozen=True)
class StartWalk:
    start: str
    steps: tuple[str, ...]


def walk_from_start(physical: PhysicalMap, draft: RouteDraft, start: str) -> StartWalk:
    steps = []
    seen_at = {}
    panel = start
    while True:
        if panel in seen_at:
            raise RouteConflict('route_cycle', steps[seen_at[panel]:], start=start)
        seen_at[panel] = len(steps)
        steps.append(panel)
        target = draft.arrows.get(panel)
        if target is None:
            raise RouteConflict('missing_arrow', (panel,), start=start)
        if target in physical.halls:
            if target != draft.hall:
                raise RouteConflict('wrong_hall', (panel,), start=start,
                                    actual_hall=target, promised_hall=draft.hall)
            return StartWalk(start, (*steps, target))
        panel = target


def walk_all_starts(physical: PhysicalMap, draft: RouteDraft) -> tuple[StartWalk, ...]:
    return tuple(walk_from_start(physical, draft, start) for start in physical.starts)
