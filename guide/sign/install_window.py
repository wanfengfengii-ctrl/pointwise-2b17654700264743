from sqlite3 import Connection

from guide.admit.sessions import has_unclosed_session
from guide.contracts import GuideError


def require_install_window(db: Connection, venue_id: str) -> None:
    if has_unclosed_session(db, venue_id):
        raise GuideError(409, 'panels_protected', venue_id=venue_id)
