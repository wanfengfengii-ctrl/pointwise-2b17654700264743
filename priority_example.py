"""Exercise the priority-turn contract against a completed implementation."""
import json
from time import monotonic, sleep

from priority_lab import DESKS, ROOT, expect, guide_lab


TURN = "/priority-turns/west-seat"
SESSION = "west-visit"


def response(lab, desk, method, path, body=None, status=200):
    actual, payload = lab.call(desk, method, path, body)
    expect((method, path, actual), (method, path, status))
    return payload


def await_result(lab, label, poll, ready):
    deadline = monotonic() + 12
    while True:
        code, view = poll()
        if ready(code, view):
            return view
        if code not in (200, 202, 404) or monotonic() >= deadline:
            raise AssertionError(f"{label}: HTTP {code}, {view!r}")
        for desk in DESKS:
            code, view = lab.call(desk, "POST", TURN + "/sync", {})
            if code not in (200, 202, 404):
                raise AssertionError(f"{desk} sync: HTTP {code}, {view!r}")
        sleep(0.05)


def open_sample(lab):
    sample = json.loads((ROOT / "samples" / "river-bank.json").read_text(encoding="utf-8"))
    response(lab, "exit", "POST", "/maps", sample["map"])
    release = response(lab, "exit", "POST", "/routes", sample["west"])
    for arrow in release["manifest"]:
        response(lab, "exit", "POST", "/installs", {**arrow, "install_id": "fit-" + arrow["panel"],
                                                    "release_id": release["release_id"]})
    response(lab, "exit", "POST", "/sessions", {"session_id": SESSION, "release_id": release["release_id"]})


def depart(lab, card_id, departure_id):
    return response(lab, "exit", "POST", "/departures", {"session_id": SESSION, "card_id": card_id,
                                                        "departure_id": departure_id})["receipt"]


def main():
    with guide_lab() as lab:
        open_sample(lab)
        for visitor in ("X", "U"):
            response(lab, "exit", "POST", "/cards", {"session_id": SESSION, "issue_id": visitor})
        await_result(lab, "register", lambda: lab.call("E", "POST", "/priority-turns", {
            "turn_id": "west-seat", "session_id": SESSION, "first_card_id": "card-X"}),
            lambda code, view: code == 200)
        issue_e = {"issue_id": "follow-E", "entrance": "E"}
        depart(lab, "card-U", "leave-U")
        response(lab, "E", "POST", TURN + "/issue", issue_e, status=202)
        await_result(lab, "transfer", lambda: lab.call("E", "POST", TURN + "/transfer", {
            "transfer_id": "move-S"}), lambda code, view: code == 200)
        first = depart(lab, "card-X", "leave-X")
        await_result(lab, "side ready", lambda: lab.call("S", "GET", TURN),
                     lambda code, view: code == 200 and view.get("ready") is True)
        cut = (("S", "E"), ("E", "S"), ("S", "exit"), ("exit", "S"))
        for source, destination in cut:
            lab.block(source, destination)
        issue_s = {"issue_id": "follow-S", "entrance": "S"}
        lab.call("S", "POST", TURN + "/issue", issue_s, drop_response=True)
        before = response(lab, "S", "GET", TURN)["continuation"]
        lab.reopen("S")
        receipt = response(lab, "S", "POST", TURN + "/issue", issue_s)
        expect(receipt, before)
        expect(receipt["turn_id"], "west-seat")
        expect(receipt["session_id"], SESSION)
        expect(receipt["issue_id"], "follow-S")
        expect(receipt["first_card_id"], "card-X")
        expect(receipt["first_departure"], first)
        expect(receipt["transfer_id"], "move-S")
        expect(receipt["entrance"], "S")
        response(lab, "E", "POST", TURN + "/issue", issue_e, status=409)
        stop_path = f"/sessions/{SESSION}/stop"
        response(lab, "exit", "POST", stop_path, {}, status=202)
        for source, destination in cut:
            lab.block(source, destination, False)
        await_result(lab, "return receipt", lambda: lab.call("exit", "GET", TURN),
                     lambda code, view: code == 200 and view.get("continuation") == receipt)
        card_id = receipt["card_id"]
        expect(response(lab, "exit", "POST", stop_path, {})["pending_cards"], [card_id])
        close = {"session_id": SESSION, "closure_id": "west-book"}
        response(lab, "exit", "POST", "/closures", close, status=409)
        last = depart(lab, card_id, "leave-S")
        book = response(lab, "exit", "POST", "/closures", close)
        expect(book["priority_turn"], receipt)
        expect(book["card_count"], 3)
        entries = {entry["card_id"]: entry for page in book["pages"] for entry in page["entries"]}
        expect(entries["card-X"]["departure"], first)
        expect(entries[card_id]["departure"], last)
        lab.reopen("exit")
        expect(response(lab, "exit", "GET", "/closures/west-book"), book)
        print(json.dumps(book, ensure_ascii=False))


if __name__ == "__main__":
    main()
