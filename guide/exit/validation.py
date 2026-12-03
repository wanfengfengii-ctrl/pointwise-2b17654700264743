from sqlite3 import Connection

from guide.admit.cards import GuideCard, read_card
from guide.contracts import GuideError


def require_card_for_session(db: Connection, session_id: str, card_id: str) -> GuideCard:
    card = read_card(db, card_id)
    if card.session_id != session_id:
        raise GuideError(409, 'foreign_card', card_id=card_id, session_id=session_id)
    return card
