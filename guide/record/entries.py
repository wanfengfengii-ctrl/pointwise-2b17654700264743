from dataclasses import dataclass

from guide.admit.receipts import IssueReceipt
from guide.exit.receipts import DepartureReceipt
from guide.record.sources import ClosureSources


@dataclass(frozen=True)
class ClosureEntry:
    card_id: str
    issue_seq: int
    hall: str
    issue: IssueReceipt
    departure: DepartureReceipt


def build_entries(sources: ClosureSources) -> tuple[ClosureEntry, ...]:
    return tuple(ClosureEntry(pair.issue.card_id, pair.issue.issue_seq, pair.issue.hall,
                              pair.issue, pair.departure) for pair in sources.cards)
