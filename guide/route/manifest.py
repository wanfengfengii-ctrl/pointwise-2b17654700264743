from dataclasses import dataclass

from guide.route.drafts import RouteDraft
from guide.route.walks import StartWalk


@dataclass(frozen=True)
class ExpectedArrow:
    panel: str
    color: str
    target: str


def build_manifest(draft: RouteDraft, walks: tuple[StartWalk, ...]) -> tuple[ExpectedArrow, ...]:
    by_panel = {}
    for walk in walks:
        for panel, target in zip(walk.steps, walk.steps[1:]):
            if panel not in by_panel:
                by_panel[panel] = ExpectedArrow(panel, draft.color, target)
    return tuple(by_panel.values())
