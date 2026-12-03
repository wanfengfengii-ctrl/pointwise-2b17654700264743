"""HTTP route handling for the priority-turn feature."""
from guide.contracts import GuideError, check_fields, identifier
from guide.priority import ledger, service, store
from guide.priority.transport import local_desk

RECEIPT_FIELDS = ('turn_id', 'session_id', 'first_card_id', 'first_departure',
                  'card_id', 'issue_id', 'entrance', 'transfer_id')
TURN_IDENTITY = ('turn_id', 'session_id', 'first_card_id')


def handle_priority(database, method: str, parts: list[str], body: dict) -> dict:
    if len(parts) == 2 and parts[0] == 'priority-turns':
        if method != 'GET':
            raise GuideError(404, 'endpoint_not_found')
        turn_id = identifier(parts[1], 'turn_id')
        turn = service.facts(database, turn_id)
        return service.build_view(turn)
    if parts == ['priority-turns']:
        if method != 'POST':
            raise GuideError(404, 'endpoint_not_found')
        check_fields(body, 'turn_id', 'session_id', 'first_card_id')
        return service.register(database, body)
    if len(parts) == 3 and parts[0] == 'priority-turns' and parts[1] == 'ledger':
        return _ledger(database, method, parts[2])
    if len(parts) != 3 or parts[0] != 'priority-turns':
        raise GuideError(404, 'endpoint_not_found')
    turn_id = identifier(parts[1], 'turn_id')
    action = parts[2]
    if action in ('sync', 'transfer', 'issue', 'handoff', 'checkin') and method != 'POST':
        raise GuideError(404, 'endpoint_not_found')
    if action == 'facts' and method != 'GET':
        raise GuideError(404, 'endpoint_not_found')
    if action == 'sync':
        check_fields(body)
        return service.sync(database, turn_id)
    if action == 'transfer':
        check_fields(body, 'transfer_id')
        return service.transfer(database, turn_id, body)
    if action == 'issue':
        check_fields(body, 'issue_id', 'entrance')
        return service.issue(database, turn_id, body)
    if action == 'facts':
        return service.facts(database, turn_id)
    if action == 'handoff':
        missing = [field for field in TURN_IDENTITY if field not in body]
        if missing or body['turn_id'] != turn_id:
            raise GuideError(400, 'invalid_fields', missing=sorted(missing), unexpected=[])
        return service.handoff(database, turn_id, body)
    if action == 'checkin':
        if local_desk() != 'exit':
            raise GuideError(404, 'endpoint_not_found')
        check_fields(body, *RECEIPT_FIELDS)
        with store.connect(database, write=True) as db:
            return ledger.checkin_continuation(db, body)
    raise GuideError(404, 'endpoint_not_found')


def _ledger(database, method: str, session_id: str) -> dict:
    if method != 'GET' or local_desk() != 'exit':
        raise GuideError(404, 'endpoint_not_found')
    session_id = identifier(session_id, 'session_id')
    with store.connect(database, write=False) as db:
        return ledger.ledger_snapshot(db, session_id)
