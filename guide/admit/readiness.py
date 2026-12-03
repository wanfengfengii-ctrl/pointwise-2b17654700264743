from dataclasses import dataclass
from sqlite3 import Connection

from guide.contracts import GuideError
from guide.route.releases import RouteRelease
from guide.sign.panels import PanelDisplay
from guide.sign.reconcile import check_release_display, save_opening_check


@dataclass(frozen=True)
class OpeningEvidence:
    opening_id: str
    release_id: str
    displays: tuple[PanelDisplay, ...]


def require_opening_readiness(db: Connection, opening_id: str, release: RouteRelease) -> OpeningEvidence:
    check = check_release_display(db, release)
    blocked = set(check.missing) | set(check.mismatched)
    if blocked:
        raise GuideError(409, 'display_not_ready', release_id=release.release_id,
                         panels=[arrow.panel for arrow in release.manifest if arrow.panel in blocked],
                         missing=check.missing, mismatched=check.mismatched)
    save_opening_check(db, opening_id, check)
    return OpeningEvidence(opening_id, release.release_id, check.displays)
