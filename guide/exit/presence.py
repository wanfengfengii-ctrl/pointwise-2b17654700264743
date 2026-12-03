from dataclasses import dataclass
from sqlite3 import Connection

from guide.admit.cards import list_issued_cards
from guide.exit.receipts import list_departures


@dataclass(frozen=True)
class Presence:
    pending_cards: tuple[str, ...]

    @property
    def remaining(self) -> int:
        return len(self.pending_cards)


def read_presence(db: Connection, session_id: str) -> Presence:
    departed = {receipt.card_id for receipt in list_departures(db, session_id)}
    pending = tuple(card.card_id for card in list_issued_cards(db, session_id) if card.card_id not in departed)
    return Presence(pending)
