from dataclasses import dataclass
from sqlite3 import Connection

from guide.admit.cards import list_issued_cards
from guide.admit.receipts import IssueReceipt, read_issue_receipt_for_card
from guide.admit.sessions import Session, read_session
from guide.contracts import GuideError
from guide.exit.closing import StopRecord, require_close_ready
from guide.exit.receipts import DepartureReceipt, list_departures


@dataclass(frozen=True)
class CardFacts:
    issue: IssueReceipt
    departure: DepartureReceipt


@dataclass(frozen=True)
class ClosureSources:
    session: Session
    stop: StopRecord
    cards: tuple[CardFacts, ...]


def collect_closure_sources(db: Connection, session_id: str) -> ClosureSources:
    stop = require_close_ready(db, session_id)
    session = read_session(db, session_id)
    cards = list_issued_cards(db, session_id)
    departures = {receipt.card_id: receipt for receipt in list_departures(db, session_id)}
    if {card.card_id for card in cards} != set(departures):
        raise GuideError(409, 'closure_facts_do_not_match', session_id=session_id)
    pairs = tuple(CardFacts(read_issue_receipt_for_card(db, card.card_id), departures[card.card_id])
                  for card in cards)
    return ClosureSources(session, stop, pairs)
