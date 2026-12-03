"""Priority-turn state machine shared by the E, S and exit desks.

Facts only advance. Every desk keeps its own durable copy; peer exchanges are
idempotent so lost replies and reopened processes can replay the same request.
Each state mutation runs in its own short transaction, so a 202 "evidence
pending" answer still leaves the durable, retryable work behind it.
"""
from guide.contracts import GuideError, identifier
from guide.priority import store
from guide.priority.transport import PeerUnavailable, call_peer, local_desk

ENTRANCES = ('E', 'S')


class Pending(GuideError):
    def __init__(self, turn: dict, code: str = 'evidence_pending'):
        super().__init__(202, code, view=build_view(turn))


def build_view(turn: dict) -> dict:
    desk = local_desk()
    departure = _known_departure(turn)
    ready = False
    if desk == 'E':
        ready = bool(turn['registered'] and turn['transfer_id'] is None
                     and departure is not None and turn['issue_id'] is None)
    elif desk == 'S':
        ready = bool(turn['transfer_status'] == 'confirmed' and departure is not None
                     and turn['issue_id'] is None)
    return {
        'turn_id': turn['turn_id'],
        'session_id': turn['session_id'],
        'first_card_id': turn['first_card_id'],
        'transfer_id': turn['transfer_id'],
        'first_departure': departure,
        'continuation': turn['issue_receipt'],
        'ready': ready,
    }


def _known_departure(turn: dict) -> dict | None:
    if turn['first_departure'] is not None:
        return turn['first_departure']
    ledger = turn.get('ledger')
    if ledger is not None:
        return ledger.get('departures', {}).get(turn['first_card_id'])
    return None


def _merge_ledger(left: dict | None, right: dict | None) -> dict | None:
    if left is None:
        return right
    merged = dict(left)
    for key in ('cards', 'departures', 'sessions'):
        merged[key] = {**left.get(key, {}), **right.get(key, {})}
    if right.get('session') is not None:
        merged['session'] = right['session']
    return merged


def _mutate(database, turn_id: str, mutation):
    """Commit a single turn mutation in its own write transaction."""
    with store.connect(database, write=True) as db:
        turn = store.require_turn(db, turn_id)
        result = mutation(db, turn)
    return result


def _fetch_ledger(database, turn: dict) -> dict | None:
    try:
        response = call_peer('exit', 'GET', f"/priority-turns/ledger/{turn['session_id']}")
    except PeerUnavailable:
        return None
    if response.status != 200:
        return None
    snapshot = response.payload

    def apply(db, current):
        current['ledger'] = _merge_ledger(current.get('ledger'), snapshot)
        departure = _known_departure(current)
        if departure is not None and current['first_departure'] is None:
            current['first_departure'] = departure
        store.save_turn(db, current)
        return current

    return _mutate(database, turn['turn_id'], apply)


def _check_register_snapshot(snapshot: dict, first_card_id: str) -> None:
    card = snapshot.get('cards', {}).get(first_card_id)
    if card is None:
        raise GuideError(404, 'card_not_found', card_id=first_card_id)
    if card['session_id'] != snapshot['session']['session_id']:
        raise GuideError(409, 'foreign_card', card_id=first_card_id,
                         session_id=snapshot['session']['session_id'])
    if first_card_id in snapshot.get('departures', {}):
        raise GuideError(409, 'card_already_departed', card_id=first_card_id)
    if snapshot['session']['status'] != 'open':
        raise GuideError(409, 'admission_unavailable', session_id=snapshot['session']['session_id'])


def _check_transfer_snapshot(snapshot: dict, first_card_id: str) -> None:
    card = snapshot.get('cards', {}).get(first_card_id)
    if card is None:
        raise GuideError(404, 'card_not_found', card_id=first_card_id)
    if card['session_id'] != snapshot['session']['session_id']:
        raise GuideError(409, 'foreign_card', card_id=first_card_id,
                         session_id=snapshot['session']['session_id'])
    if snapshot['session']['status'] != 'open':
        raise GuideError(409, 'admission_unavailable', session_id=snapshot['session']['session_id'])


def _read_turn(database, turn_id: str) -> dict:
    with store.connect(database, write=False) as db:
        return store.require_turn(db, turn_id)


def register(database, body: dict) -> dict:
    desk = local_desk()
    if desk != 'E':
        raise GuideError(409, 'entrance_mismatch', entrance=desk)
    turn_id = identifier(body['turn_id'], 'turn_id')
    session_id = identifier(body['session_id'], 'session_id')
    first_card_id = identifier(body['first_card_id'], 'first_card_id', limit=85)
    with store.connect(database, write=True) as db:
        existing = store.get_turn(db, turn_id)
        if existing is not None:
            if (existing['session_id'], existing['first_card_id']) != (session_id, first_card_id):
                raise GuideError(409, 'request_conflict', turn_id=turn_id)
        else:
            if store.find_turn_for_session(db, session_id) is not None:
                raise GuideError(409, 'session_turn_exists', session_id=session_id)
            store.insert_turn(db, turn_id, session_id, first_card_id)
    return _finish_registration(database, turn_id)


def _finish_registration(database, turn_id: str) -> dict:
    turn = _read_turn(database, turn_id)
    try:
        response = call_peer('exit', 'GET', f"/priority-turns/ledger/{turn['session_id']}")
    except PeerUnavailable:
        raise Pending(turn)
    if response.status == 404:
        raise GuideError(404, 'session_not_found', session_id=turn['session_id'])
    if response.status != 200:
        raise Pending(turn)
    snapshot = response.payload
    _check_register_snapshot(snapshot, turn['first_card_id'])

    def confirm(db, current):
        current['registered'] = 1
        current['ledger'] = _merge_ledger(current.get('ledger'), snapshot)
        store.save_turn(db, current)
        return current

    turn = _mutate(database, turn_id, confirm)
    _gossip(database, turn, except_desk='exit')
    return build_view(turn)


def transfer(database, turn_id: str, body: dict) -> dict:
    desk = local_desk()
    if desk != 'E':
        raise GuideError(409, 'entrance_mismatch', entrance=desk)
    turn_id = identifier(turn_id, 'turn_id')
    transfer_id = identifier(body['transfer_id'], 'transfer_id')
    with store.connect(database, write=True) as db:
        turn = store.require_turn(db, turn_id)
        if turn['issue_id'] is not None:
            raise GuideError(409, 'continuation_already_issued', turn_id=turn_id)
        if turn['transfer_status'] == 'confirmed':
            raise GuideError(409, 'transfer_already_completed', turn_id=turn_id)
        if turn['transfer_id'] is not None and turn['transfer_id'] != transfer_id:
            raise GuideError(409, 'transfer_conflict', turn_id=turn_id)
        if turn['transfer_id'] is None:
            turn['transfer_id'] = transfer_id
            turn['transfer_status'] = 'proposed'
            store.save_turn(db, turn)
    turn = _read_turn(database, turn_id)
    try:
        response = call_peer('S', 'POST', f"/priority-turns/{turn_id}/handoff", turn)
    except PeerUnavailable:
        raise Pending(turn)
    if response.status == 200:
        def confirm(db, current):
            current['transfer_status'] = 'confirmed'
            store.save_turn(db, current)
            return current

        turn = _mutate(database, turn_id, confirm)
        _gossip(database, turn, except_desk='S')
        return {'turn_id': turn_id, 'transfer_id': transfer_id, 'entrance': 'S'}
    if response.status == 202:
        raise Pending(_read_turn(database, turn_id))
    raise GuideError(response.status, response.payload.get('error', 'transfer_rejected'),
                     turn_id=turn_id)


def issue(database, turn_id: str, body: dict) -> dict:
    desk = local_desk()
    turn_id = identifier(turn_id, 'turn_id')
    issue_id = identifier(body['issue_id'], 'issue_id')
    entrance = body['entrance']
    if entrance not in ENTRANCES or entrance != desk:
        raise GuideError(409, 'entrance_mismatch', entrance=entrance)
    with store.connect(database, write=True) as db:
        turn = store.require_turn(db, turn_id)
        if desk == 'E' and turn['transfer_status'] == 'confirmed':
            raise GuideError(409, 'issue_authority_transferred', turn_id=turn_id)
        if turn['issue_id'] is not None:
            if turn['issue_id'] != issue_id or turn['entrance'] != entrance:
                raise GuideError(409, 'request_conflict', turn_id=turn_id)
            return turn['issue_receipt']
        if desk == 'E':
            if turn['transfer_id'] is not None:
                raise Pending(turn)
        elif turn['transfer_status'] != 'confirmed':
            raise GuideError(409, 'transfer_required', turn_id=turn_id)
        if not turn['registered']:
            raise Pending(turn)
    turn = _fetch_ledger(database, _read_turn(database, turn_id)) or _read_turn(database, turn_id)
    departure = _known_departure(turn)
    if departure is None:
        raise Pending(turn)
    card = (turn.get('ledger') or {}).get('cards', {}).get(turn['first_card_id'])
    if card is None:
        raise Pending(turn)
    card_id = f'card-{issue_id}'
    if card_id in (turn.get('ledger') or {}).get('cards', {}):
        raise GuideError(409, 'issue_conflict', issue_id=issue_id)
    receipt = {
        'turn_id': turn_id,
        'session_id': turn['session_id'],
        'first_card_id': turn['first_card_id'],
        'first_departure': departure,
        'card_id': card_id,
        'issue_id': issue_id,
        'entrance': entrance,
        'transfer_id': turn['transfer_id'] if entrance == 'S' else None,
    }

    def commit(db, current):
        current['issue_id'] = issue_id
        current['entrance'] = entrance
        current['card_id'] = card_id
        current['issue_status'] = 'issued'
        current['issue_receipt'] = receipt
        store.save_turn(db, current)
        return current

    _mutate(database, turn_id, commit)
    _checkin(database, turn_id)
    return _read_turn(database, turn_id)['issue_receipt']


def _checkin(database, turn_id: str) -> None:
    # The continuation card is already committed locally: a lost reply or a
    # not-yet-checkable exit never changes this request's result. Sync retries
    # the check-in until the original ledger confirms it.
    turn = _read_turn(database, turn_id)
    try:
        response = call_peer('exit', 'POST',
                             f"/priority-turns/{turn_id}/checkin", turn['issue_receipt'])
    except PeerUnavailable:
        return
    if response.status == 200:
        def verify(db, current):
            current['issue_status'] = 'verified'
            store.save_turn(db, current)
            return current

        turn = _mutate(database, turn_id, verify)
        _gossip(database, turn, except_desk='exit')
    elif response.status == 409:
        raise GuideError(409, response.payload.get('error', 'confirmation_rejected'),
                         turn_id=turn_id)


def facts(database, turn_id: str) -> dict:
    with store.connect(database, write=False) as db:
        return store.require_turn(db, turn_id)


def handoff(database, turn_id: str, body: dict) -> dict:
    desk = local_desk()
    turn_id = identifier(turn_id, 'turn_id')
    body['turn_id'] = turn_id
    with store.connect(database, write=True) as db:
        turn = store.merge_turn(db, body)
        if desk == 'S' and turn['transfer_id'] is not None and turn['transfer_status'] != 'confirmed' \
                and turn['issue_id'] is None:
            _try_confirm_transfer(db, turn)
        turn = store.get_turn(db, turn_id)
        confirmed = turn['transfer_status'] == 'confirmed'
        still_pending = (desk == 'S' and not confirmed and turn['issue_id'] is None
                         and turn['transfer_id'] is not None)
    if still_pending:
        raise Pending(_read_turn(database, turn_id))
    return {'status': 'confirmed' if confirmed else 'merged'}


def _try_confirm_transfer(db, turn: dict) -> None:
    snapshot = None
    try:
        response = call_peer('exit', 'GET', f"/priority-turns/ledger/{turn['session_id']}")
    except PeerUnavailable:
        response = None
    if response is not None and response.status == 200:
        turn['ledger'] = _merge_ledger(turn.get('ledger'), response.payload)
        snapshot = turn['ledger']
    elif turn.get('ledger') is not None and turn['ledger'].get('session') is not None:
        snapshot = turn['ledger']
    if snapshot is None or snapshot.get('session', {}).get('session_id') != turn['session_id']:
        store.save_turn(db, turn)
        return
    _check_transfer_snapshot(snapshot, turn['first_card_id'])
    turn['transfer_status'] = 'confirmed'
    store.save_turn(db, turn)


def sync(database, turn_id: str) -> dict:
    desk = local_desk()
    turn_id = identifier(turn_id, 'turn_id')
    turn = _read_turn(database, turn_id)
    for peer in ('E', 'S', 'exit'):
        if peer == desk:
            continue
        try:
            response = call_peer(peer, 'GET', f'/priority-turns/{turn_id}/facts')
        except PeerUnavailable:
            continue
        if response.status == 200:
            with store.connect(database, write=True) as db:
                store.merge_turn(db, response.payload)
    turn = _read_turn(database, turn_id)
    refreshed = _fetch_ledger(database, turn)
    if refreshed is not None:
        turn = refreshed
    if desk == 'E' and not turn['registered']:
        try:
            _finish_registration(database, turn_id)
        except Pending:
            pass
    turn = _read_turn(database, turn_id)
    if desk == 'E' and turn['transfer_id'] is not None \
            and turn['transfer_status'] != 'confirmed' and turn['issue_id'] is None:
        try:
            response = call_peer('S', 'POST', f"/priority-turns/{turn_id}/handoff", turn)
            if response.status == 200:
                def confirm(db, current):
                    current['transfer_status'] = 'confirmed'
                    store.save_turn(db, current)
                    return current

                _mutate(database, turn_id, confirm)
        except (PeerUnavailable, GuideError):
            pass
    turn = _read_turn(database, turn_id)
    if desk == 'S' and turn['transfer_id'] is not None \
            and turn['transfer_status'] != 'confirmed' and turn['issue_id'] is None:
        with store.connect(database, write=True) as db:
            _try_confirm_transfer(db, store.get_turn(db, turn_id))
    turn = _read_turn(database, turn_id)
    if desk in ENTRANCES and turn['issue_status'] == 'issued':
        _checkin(database, turn_id)
    turn = _read_turn(database, turn_id)
    _gossip(database, turn)
    turn = _read_turn(database, turn_id)
    provisional = ((not turn['registered'])
                   or (turn['transfer_id'] is not None and turn['transfer_status'] != 'confirmed')
                   or turn['issue_status'] == 'issued')
    if provisional:
        raise Pending(turn)
    return build_view(turn)


def _gossip(database, turn: dict, *, except_desk: str | None = None) -> None:
    desk = local_desk()
    for peer in ('E', 'S', 'exit'):
        if peer == desk or peer == except_desk:
            continue
        try:
            call_peer(peer, 'POST', f"/priority-turns/{turn['turn_id']}/handoff", turn)
        except PeerUnavailable:
            continue
