from dataclasses import dataclass

from guide.contracts import GuideError, identifier
from guide.route.maps import PhysicalMap, has_directed_link


class RouteConflict(GuideError):
    def __init__(self, code: str, panels, **details):
        super().__init__(409, code, panels=list(panels), **details)


@dataclass(frozen=True)
class RouteDraft:
    release_id: str
    color: str
    hall: str
    arrows: dict[str, str]


def prepare_draft(physical: PhysicalMap, release_id, color, hall, arrows) -> RouteDraft:
    release_id = identifier(release_id, 'release_id')
    color = identifier(color, 'color')
    hall = identifier(hall, 'hall')
    if hall not in physical.halls:
        raise RouteConflict('unknown_promised_hall', (), hall=hall)
    if not isinstance(arrows, dict):
        raise GuideError(400, 'invalid_arrows', field='arrows')
    usable = {}
    for panel, target in arrows.items():
        panel = identifier(panel, 'arrows.panel')
        if panel not in physical.panels:
            raise RouteConflict('unknown_route_panel', (panel,))
        if target is None or target == '':
            continue
        target = identifier(target, 'arrows.target')
        if not has_directed_link(physical, panel, target):
            raise RouteConflict('invalid_direction', (panel,), target=target)
        usable[panel] = target
    return RouteDraft(release_id, color, hall, usable)
