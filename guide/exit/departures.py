from dataclasses import dataclass
from sqlite3 import Connection

from guide.contracts import GuideError, identifier
from guide.exit.presence import read_presence
from guide.exit.receipts import (
    DepartureReceipt, bind_departure_request, find_departure_for_card,
    find_departure_request, save_first_departure,
)
from guide.exit.validation import require_card_for_session


@dataclass(frozen=True)
class DepartureResult:
    receipt: DepartureReceipt
    remaining: int


def register_departure(db: Connection, departure_id, session_id, card_id) -> DepartureResult:
    departure_id = identifier(departure_id, 'departure_id')
    session_id = identifier(session_id, 'session_id')
    card_id = identifier(card_id, 'card_id', limit=85)
    receipt = find_departure_request(db, departure_id)
    if receipt is not None:
        if (receipt.session_id, receipt.card_id) != (session_id, card_id):
            raise GuideError(409, 'request_conflict', departure_id=departure_id)
    else:
        card = require_card_for_session(db, session_id, card_id)
        receipt = find_departure_for_card(db, card.card_id)
        if receipt is None:
            receipt = save_first_departure(db, departure_id, card.session_id, card.card_id)
        bind_departure_request(db, departure_id, receipt)
    return DepartureResult(receipt, read_presence(db, session_id).remaining)
