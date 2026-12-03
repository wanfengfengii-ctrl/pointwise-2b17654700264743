"""Loopback transport and process controls for the three guide desks."""
import json
import os
import sys
from contextlib import ExitStack, closing, contextmanager
from functools import partial
from http.client import HTTPConnection, HTTPException, RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from demo import run_day
from tests.fixture import ROOT, ServerProcess


DESKS = ("E", "S", "exit")
HOP_HEADERS = {"connection", "keep-alive", "proxy-connection", "te", "trailer",
               "transfer-encoding", "upgrade", "host", "content-length"}


class DeskRelay(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def send_bytes(self, status, headers, body):
        self.send_response_only(status)
        for name, value in headers:
            if name.lower() not in HOP_HEADERS:
                self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_transport_error(self, status, code):
        body = json.dumps({"error": code}).encode("utf-8")
        self.send_bytes(status, [("Content-Type", "application/json")], body)

    def forward(self):
        parts = self.path.split("/", 3)
        lab = self.server.lab
        if len(parts) != 4 or parts[1] not in DESKS or parts[2] not in DESKS or parts[1] == parts[2]:
            self.send_transport_error(404, "unknown_link")
            return
        _, source, destination, path = parts
        link = (source, destination)
        with lab.lock:
            blocked = link in lab.blocked
        target = lab.nodes.get(destination)
        port = None if target is None else target.port
        if blocked or port is None:
            self.send_transport_error(503, "link_unavailable")
            return

        length = int(self.headers.get("Content-Length", "0"))
        payload = self.rfile.read(length) if length else None
        headers = {key: value for key, value in self.headers.items() if key.lower() not in HOP_HEADERS}
        try:
            with closing(HTTPConnection("127.0.0.1", port, timeout=4)) as upstream:
                upstream.request(self.command, "/" + path, payload, headers)
                with upstream.getresponse() as response:
                    status, received_headers, body = response.status, response.getheaders(), response.read()
        except (OSError, HTTPException):
            self.send_transport_error(503, "peer_unreachable")
            return

        with lab.lock:
            lost = status == 200 and link in lab.drop_next
            if lost:
                lab.drop_next.remove(link)
        if lost:
            self.close_connection = True
            return
        try:
            self.send_bytes(status, received_headers, body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    do_GET = forward
    do_POST = forward


class Lab:
    def __init__(self):
        self.nodes = {}
        self.lock = Lock()
        self.blocked = set()
        self.drop_next = set()

    def call(self, desk, method, path, body=None, *, drop_response=False):
        return self.nodes[desk].request(method, path, body, drop_response=drop_response)

    def via(self, source, destination, method, path, body=None, *, drop_response=False):
        url_path = f"/{source}/{destination}{path}"
        data = None if body is None else json.dumps(body).encode("utf-8")
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=6)) as connection:
            connection.request(method, url_path, data, {"Content-Type": "application/json"})
            try:
                with connection.getresponse() as response:
                    result = response.status, json.loads(response.read())
            except RemoteDisconnected:
                if drop_response:
                    return None
                raise
        if drop_response:
            raise AssertionError(f"expected the reply to be lost, received {result!r}")
        return result

    def hold(self, source, destination, method, path, body=None):
        frozen = None if body is None else json.loads(json.dumps(body))
        return partial(self.via, source, destination, method, path, frozen)

    def block(self, source, destination, blocked=True):
        with self.lock:
            if blocked:
                self.blocked.add((source, destination))
            else:
                self.blocked.discard((source, destination))

    def lose_next_success(self, source, destination):
        with self.lock:
            self.drop_next.add((source, destination))

    def reopen(self, desk):
        self.nodes[desk].reopen()


@contextmanager
def guide_lab():
    lab = Lab()
    with TemporaryDirectory(prefix="guide-priority-") as directory, ExitStack() as cleanup:
        relay = cleanup.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), DeskRelay))
        relay.lab = lab
        lab.port = relay.server_port
        worker = Thread(target=relay.serve_forever)
        worker.start()

        def stop_relay():
            relay.shutdown()
            worker.join()

        cleanup.callback(stop_relay)
        for desk in DESKS:
            database = Path(directory) / f"{desk}.sqlite"
            peers = {peer: f"http://127.0.0.1:{lab.port}/{desk}/{peer}" for peer in DESKS if peer != desk}
            node = ServerProcess(database)
            node.command = [sys.executable, "-B", str(Path(__file__).resolve()), "node", desk,
                            json.dumps(peers), "--db", str(database)]
            lab.nodes[desk] = node
            cleanup.callback(node.stop)
            node.start()
        yield lab


def expect(value, expected):
    if value != expected:
        raise AssertionError(f"expected {expected!r}, received {value!r}")


def smoke():
    sample = json.loads((ROOT / "samples" / "river-bank.json").read_text(encoding="utf-8"))
    with guide_lab() as lab:
        run_day(lab.nodes["exit"].port, sample)
        original = sample["map"]
        path = "/maps/river-map"
        expect(lab.call("S", "GET", path)[0], 404)
        expect(lab.via("E", "exit", "GET", path), (200, original))
        delayed = lab.hold("S", "exit", "GET", path)
        lab.block("S", "exit")
        expect(delayed()[0], 503)
        expect(lab.via("E", "exit", "GET", path), (200, original))
        lab.block("S", "exit", False)
        expect(delayed(), (200, original))

        relayed = {**original, "map_id": "relay-map"}
        lab.lose_next_success("E", "S")
        expect(lab.via("E", "S", "POST", "/maps", relayed, drop_response=True), None)
        lab.reopen("S")
        expect(lab.via("E", "S", "GET", "/maps/relay-map"), (200, relayed))
        expect(lab.call("exit", "GET", "/maps/relay-map")[0], 404)
        print(json.dumps({"west_routes": ["E-A-W", "S-A-W"], "reopened_desk": "S",
                          "read_back_map": relayed["map_id"], "blocked_link": "S -> exit"}))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "node":
        from guide.http import main as serve

        _, _, desk, peers, *args = sys.argv
        os.environ["POINTWISE_GUIDE_DESK"] = desk
        os.environ["POINTWISE_GUIDE_PEERS"] = peers
        sys.argv = [sys.argv[0], *args]
        return serve()
    if len(sys.argv) != 1:
        raise SystemExit("usage: python3 -B priority_lab.py")
    smoke()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
