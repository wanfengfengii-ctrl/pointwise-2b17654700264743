from dataclasses import dataclass, fields
from sqlite3 import Connection

from guide.contracts import GuideError, identifier
from guide.route.maps import has_directed_link, read_map
from guide.route.releases import read_release
from guide.sign.install_window import require_install_window
from guide.sign.panels import set_display
from guide.sign.receipts import InstallReceipt, append_install_receipt, find_install_receipt


@dataclass(frozen=True)
class InstallRequest:
    install_id: str
    release_id: str
    panel: str
    color: str
    target: str


def install_panel(db: Connection, request: InstallRequest) -> InstallReceipt:
    for field in fields(request):
        identifier(getattr(request, field.name), field.name)
    original = find_install_receipt(db, request.install_id)
    if original is not None:
        if any(getattr(request, field.name) != getattr(original, field.name) for field in fields(request)):
            raise GuideError(409, 'request_conflict', install_id=request.install_id)
        return original
    release = read_release(db, request.release_id)
    require_install_window(db, release.venue_id)
    physical = read_map(db, release.map_id)
    if request.panel not in physical.panels or not has_directed_link(physical, request.panel, request.target):
        raise GuideError(400, 'invalid_install_arrow', panel=request.panel, target=request.target)
    receipt = append_install_receipt(db, request.install_id, release.release_id, release.venue_id,
                                     request.panel, request.color, request.target)
    set_display(db, receipt.display_seq)
    return receipt
