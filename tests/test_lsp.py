"""The LSP wrapper publishes the build's diagnostics (design 4.2, 4.12).

A scripted client speaks just enough of the protocol: framed requests,
the two notifications that drive a build, and a collector for what the
server publishes back. Every build runs against a sandbox copy.
"""

from __future__ import annotations

import json
import os
import select
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Self

from test_cli import make_sandbox

ROOT = Path(__file__).resolve().parent.parent


class Client:
    """a minimal LSP client over the server's stdio

    Raw pipes with a time budget on every read: a framing bug or a silent
    server must fail the test, never wedge it. stderr is drained on a
    thread so the server can never block writing to a full pipe.
    """

    def __init__(self, root: Path, *extra: str) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "tools/lsp.py"), str(root), *extra],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        self.buf = b""
        self.notifications: list[dict] = []
        self.stderr_parts: list[bytes] = []
        threading.Thread(target=self._drain_stderr, daemon=True).start()

    def _drain_stderr(self) -> None:
        assert self.proc.stderr is not None
        for chunk in iter(lambda: self.proc.stderr.read(4096), b""):
            self.stderr_parts.append(chunk)

    def _fail(self, reason: str) -> AssertionError:
        tail = b"".join(self.stderr_parts).decode(errors="replace")[-2000:]
        return AssertionError(f"{reason}; stderr={tail}")

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        try:
            self.request("shutdown", {}, 99)
            self.send({"jsonrpc": "2.0", "method": "exit"})
            self.proc.wait(timeout=10)
        except (AssertionError, subprocess.TimeoutExpired, OSError):
            self.proc.kill()
            self.proc.wait(timeout=10)
        finally:
            for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
                if stream:
                    stream.close()

    def send(self, payload: dict) -> None:
        data = json.dumps(payload).encode()
        framed = f"Content-Length: {len(data)}\r\n\r\n".encode() + data
        assert self.proc.stdin is not None
        while framed:
            written = os.write(self.proc.stdin.fileno(), framed)
            framed = framed[written:]

    def _read_more(self, end: float) -> None:
        remaining = end - time.monotonic()
        if remaining <= 0:
            raise self._fail("timed out waiting for the server")
        ready, _, _ = select.select([self.proc.stdout], [], [], remaining)
        if not ready:
            raise self._fail("server said nothing before the deadline")
        assert self.proc.stdout is not None
        chunk = os.read(self.proc.stdout.fileno(), 65536)
        if not chunk:
            raise self._fail("server closed stdout")
        self.buf += chunk

    def receive(self, timeout: float = 60.0) -> dict:
        """one framed message; notifications also land in self.notifications"""
        end = time.monotonic() + timeout
        while True:
            header, sep, rest = self.buf.partition(b"\r\n\r\n")
            if sep:
                length = None
                for line in header.split(b"\r\n"):
                    if line.lower().startswith(b"content-length:"):
                        length = int(line.split(b":", 1)[1].strip())
                if length is not None and len(rest) >= length:
                    body, self.buf = rest[:length], rest[length:]
                    message = json.loads(body)
                    if "id" in message and "method" in message:
                        # a server-initiated request; this server sends none
                        self.notifications.append(message)
                        continue
                    if "method" in message:
                        self.notifications.append(message)
                    return message
            self._read_more(end)

    def request(self, method: str, params: dict, mid: int) -> dict:
        self.send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params})
        while True:
            message = self.receive()
            if message.get("id") == mid:
                return message

    def next_publish(self) -> dict:
        """the next publishDiagnostics notification"""
        while True:
            message = self.receive(timeout=90.0)
            if message.get("method") == "textDocument/publishDiagnostics":
                return message
            if "id" in message:
                raise AssertionError(f"unexpected reply: {message}")


def open_document(client: Client, path: Path) -> None:
    client.send(
        {
            "jsonrpc": "2.0",
            "method": "textDocument/didOpen",
            "params": {
                "textDocument": {
                    "uri": path.as_uri(),
                    "languageId": "markdown",
                    "version": 1,
                    "text": path.read_text(encoding="utf-8"),
                }
            },
        }
    )


def test_server_advertises_save_only_sync(tmp_path: Path) -> None:
    box = make_sandbox(tmp_path / "box")
    with Client(box) as client:
        result = client.request("initialize", {"rootUri": box.as_uri()}, 1)
        capabilities = result["result"]["capabilities"]
        assert capabilities["textDocumentSync"]["save"] == {"includeText": False}
        assert result["result"]["serverInfo"]["name"] == "vn-template-lsp"


def test_opening_a_story_file_publishes_the_baseline(tmp_path: Path) -> None:
    box = make_sandbox(tmp_path / "box")
    with Client(box) as client:
        client.request("initialize", {"rootUri": box.as_uri()}, 1)
        open_document(client, box / "story/colour-test.md")
        # one publish per file that carries a hit; colour-test is not the
        # first, so collect until it shows up (65 files can report)
        published: list[dict] = []
        while len(published) < 70 and not any(
            message["params"]["uri"].endswith("colour-test.md") for message in published
        ):
            published.append(client.next_publish())
        assert any(
            message["params"]["uri"].endswith("colour-test.md") for message in published
        ), "colour-test's contrast pair has to be published"

        diagnostics = [
            diagnostic
            for message in published
            for diagnostic in message["params"]["diagnostics"]
        ]
        assert diagnostics, "the baseline warnings have to surface"
        for diagnostic in diagnostics:
            assert set(diagnostic) >= {"range", "severity", "message", "source", "code"}
            assert diagnostic["range"]["start"]["line"] >= 0
            assert diagnostic["message"]
            assert diagnostic["severity"] == 2  # every baseline hit is a warning
        uris = {message["params"]["uri"] for message in published}
        assert all(uri.endswith(".md") for uri in uris)
        assert any(uri.endswith("colour-test.md") for uri in uris)
        assert {diagnostic["code"] for diagnostic in diagnostics} <= {
            "contrast",
            "invalid_links",
            "escapable_looping_nodes",
            "line_effect_divergence",
        }


def test_the_lsp_builds_whatever_tree_the_flag_roots(tmp_path: Path) -> None:
    # design 4.2: --story-dir reaches the LSP's own build and save filter
    box = make_sandbox(tmp_path / "box")
    shutil.move(str(box / "story"), str(box / "chapters"))
    with Client(box, "--story-dir", "chapters") as client:
        client.request("initialize", {"rootUri": box.as_uri()}, 1)
        open_document(client, box / "chapters/colour-test.md")
        published: list[dict] = []
        while len(published) < 70 and not any(
            message["params"]["uri"].endswith("colour-test.md") for message in published
        ):
            published.append(client.next_publish())
        assert any(
            message["params"]["uri"].endswith("colour-test.md") for message in published
        ), "the story-dir tree's own contrast hit has to be published"
        uris = {message["params"]["uri"] for message in published}
        assert any("chapters/" in uri for uri in uris), uris
        assert not any("/story/" in uri for uri in uris), uris


def test_saving_an_unwatched_file_does_not_build(tmp_path: Path) -> None:
    box = make_sandbox(tmp_path / "box")
    (box / "notes.md").write_text("not part of the build\n", encoding="utf-8")
    with Client(box) as client:
        client.request("initialize", {"rootUri": box.as_uri()}, 1)
        open_document(client, box / "notes.md")
        # a round trip proves the notification was handled; a build would
        # have published diagnostics before the reply could come back
        client.request("shutdown", {}, 2)
        assert client.notifications == []


def test_a_record_without_a_file_becomes_a_message(tmp_path: Path) -> None:
    box = make_sandbox(tmp_path / "box")
    # no starting or ending part: the fatal records name no file, so they
    # must arrive as window/showMessage rather than a file-less diagnostic
    for stray in (box / "story").glob("*.md"):
        stray.unlink()
    (box / "story" / "empty.md").write_text("", encoding="utf-8")

    with Client(box) as client:
        client.request("initialize", {"rootUri": box.as_uri()}, 1)
        open_document(client, box / "story/empty.md")
        shown: list[dict] = []
        while not shown:
            message = client.receive(timeout=90.0)
            if message.get("method") == "window/showMessage":
                shown.append(message)
        assert shown[0]["params"]["message"]
        assert shown[0]["params"]["type"] == 3
