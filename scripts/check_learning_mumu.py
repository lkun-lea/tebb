import argparse
import base64
import hashlib
import http.server
import json
import os
import secrets
import socketserver
import subprocess as sp
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo))
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
args = argparse.ArgumentParser(
    description="Verify paired learning on a dedicated MuMu test package via encrypted localhost relay"
)
args.add_argument("--output", type=Path, required=True)
config = args.parse_args()
from desk_companion.local_api import paired_workspace as ws
from tests.test_execution_flow import ExecutionFlowTests

flow = ExecutionFlowTests()
flow.setUp()
device = secrets.token_hex(16)
access = secrets.token_urlsafe(24)
rows = {}
auth = secrets.token_urlsafe(24)


def reply(path, body):
    if body:
        assert body["device"] == device
        rows[body["stream"]] = body["sealed"]
        return {}
    query = urllib.parse.parse_qs(urllib.parse.urlparse(path).query)
    assert query["device"] == [device]
    return dict(sealed=rows.get(query["stream"][0]))


class Server(http.server.BaseHTTPRequestHandler):
    def emit(self, body=None):
        assert self.headers["Authorization"] == auth
        data = json.dumps(reply(self.path, body)).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.emit()

    def do_POST(self):
        self.emit(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

    def log_message(self, *args):
        pass


class Phone(socketserver.StreamRequestHandler):
    def handle(self):
        r = json.loads(self.rfile.readline())
        assert r["key"] == access
        self.wfile.write(json.dumps(reply(r["path"], r.get("body"))).encode() + b"\n")


def start(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_address[1]


stop = threading.Event()


def run(*args, **kw):
    return sp.check_output(args, **kw)


root = config.output
root.mkdir(parents=True, exist_ok=True)
with (
    tempfile.TemporaryDirectory() as temp,
    http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server) as host,
    socketserver.ThreadingTCPServer(("127.0.0.1", 0), Phone) as phone,
):
    ws.ORIGIN = "http://127.0.0.1:" + str(start(host))
    port = start(phone)
    chat = "dm-tebb"
    created = flow.service.learning_action(
        dict(
            type="create",
            operation_id="qa-plan",
            conversation=chat,
            template="ai-infra",
        )
    )
    record = Path(temp) / "pair.json"
    record.write_text(
        json.dumps(
            dict(
                id=device,
                relay_key=base64.b64encode(
                    hashlib.sha256(("tebb-relay-v1:" + access).encode()).digest()
                ).decode(),
                account="qa",
                shared_chats=[],
                shared_learning_plans=[created["plans"][0]["id"]],
                write_grants=["learning.study"],
            )
        )
    )
    pair = SimpleNamespace(
        record=record,
        account="qa",
        lock=threading.RLock(),
        active=lambda: True,
        calendar=None,
        collaboration=lambda: flow.service,
    )

    def publish():
        while not stop.is_set():
            ws.exchange(pair, lambda: {"Authorization": auth})
            stop.wait(0.6)

    thread = threading.Thread(target=publish, daemon=True)
    thread.start()
    pkg = "dev.tebb.mobile.learning374"
    try:
        run("adb", "reverse", "tcp:" + str(port), "tcp:" + str(port))
        # Install only builds verified by the caller as the isolated learning374 variant.
        installed = (
            run("adb", "shell", "pm", "list", "packages", pkg).decode().splitlines()
        )
        if not {"package:" + pkg, "package:" + pkg + ".test"}.issubset(
            set(x.strip() for x in installed)
        ):
            raise RuntimeError(
                "Install dev.tebb.mobile.learning374 and its instrumentation package first"
            )
        run("adb", "shell", "run-as", pkg, "mkdir", "-p", "cache")
        run(
            "adb",
            "shell",
            f'run-as {pkg} sh -c "cat > cache/learning-qa.json"',
            input=json.dumps(
                dict(id=device, access=access, port=port, owner="qa", chat=chat)
            ).encode(),
        )
        res = run(
            "adb",
            "shell",
            "am",
            "instrument",
            "-w",
            "-e",
            "learning",
            "true",
            "-e",
            "capturePages",
            "true",
            pkg + ".test/dev.tebb.mobile.PersonalAgentAcceptance",
            timeout=300,
        )
        print(res.decode("utf8", "replace"), flush=True)
        assert b"PASS" in res
        state = flow.service.learning_workspace(chat)["plans"][0]
        assert len(state["attempts"]) == 1
        for theme in ("light", "dark", "today"):
            (root / f"android-learning-{theme}.png").write_bytes(
                run("adb", "exec-out", "run-as", pkg, "cat", f"cache/qa342-learning-{theme}.png")
            )
        print(
            "real phone, relay cipher, PC database: one attempt persisted", flush=True
        )
        flow.service.learning_action(
            dict(type="create", operation_id="qa-private", template="ai-infra")
        )
        visible = flow.service.mobile_learning_workspace([created["plans"][0]["id"]])
        assert [p["id"] for p in visible["plans"]] == [created["plans"][0]["id"]]
        assert not flow.service.mobile_learning_workspace([])["plans"]
        print("unshared and revoked plans absent", flush=True)
    finally:
        stop.set()
        thread.join(10)
        host.shutdown()
        phone.shutdown()
        run("adb", "reverse", "--remove", "tcp:" + str(port))
        flow.tearDown()
