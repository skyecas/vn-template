#!/usr/bin/env python3
"""Language Server over the compiler's own build (docs/design.md 4.2).

Save-only sync: opening or saving a story, config or translation file runs
`generate_story.py --diagnostics` and publishes each record as an LSP
diagnostic, so an editor underlines the story as it is written. stdio
framing, no dependencies beyond the build itself.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

GENERATOR = Path(__file__).resolve().parent / "generate_story.py"

# LSP severity: 1 = Error, 2 = Warning; showMessage type 3 = Info
SEVERITY = {"error": 1, "warning": 2}


def read_message(stream) -> dict | None:
    """one Content-Length-framed message; None at EOF"""
    length = None
    while True:
        line = stream.readline()
        if not line:
            return None
        if line in (b"\r\n", b"\n"):
            break
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":", 1)[1].strip())
    if length is None:
        return None
    body = stream.read(length)
    if not body:
        return None
    return json.loads(body)


def write_message(stream, payload: dict) -> None:
    body = json.dumps(payload).encode()
    stream.write(f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
    stream.flush()


def reply(result: object, mid: object) -> None:
    write_message(sys.stdout.buffer, {"jsonrpc": "2.0", "id": mid, "result": result})


def uri_path(uri: str) -> Path | None:
    if not uri.startswith("file://"):
        return None
    return Path(url2pathname(unquote(urlparse(uri).path)))


class Server:
    def __init__(
        self, root: str | None = None, story_dir: Path = Path("story")
    ) -> None:
        self.root = Path(root).resolve() if root else None
        self.story_dir = story_dir
        # uris the last build reported on, so a fixed file can be cleared
        self.published: set[str] = set()

    # -- request routing ---------------------------------------------------

    def run(self) -> int:
        try:
            while True:
                message = read_message(sys.stdin.buffer)
                if message is None:
                    return 0
                self.handle(message)
        except (BrokenPipeError, ConnectionResetError):
            return 0

    def handle(self, message: dict) -> None:
        method = message.get("method")
        mid = message.get("id")
        params = message.get("params") or {}

        if method == "initialize":
            if self.root is None:
                source = params.get("rootUri") or params.get("rootPath") or ""
                path = uri_path(source) if source.startswith("file://") else source
                self.root = Path(path).resolve() if path else Path.cwd()
            reply(
                {
                    "capabilities": {
                        # save-only: the build reads disk, not the buffer
                        "textDocumentSync": {"save": {"includeText": False}},
                    },
                    "serverInfo": {"name": "vn-template-lsp", "version": "1"},
                },
                mid,
            )
        elif method == "shutdown":
            reply(None, mid)
        elif method == "exit":
            sys.exit(0)
        elif method in ("textDocument/didOpen", "textDocument/didSave"):
            uri = (params.get("textDocument") or {}).get("uri", "")
            path = uri_path(uri)
            if path and self.watched(path):
                self.build()
        elif mid is not None:
            write_message(
                sys.stdout.buffer,
                {
                    "jsonrpc": "2.0",
                    "id": mid,
                    "error": {"code": -32601, "message": f"unknown method {method}"},
                },
            )

    def watched(self, path: Path) -> bool:
        """only a file the generator reads can change the build (4.2)"""
        if self.root is None:
            return False
        try:
            rel = path.resolve().relative_to(self.root)
        except ValueError:
            return False
        parts = rel.parts
        story = self.story_dir.parts
        return (
            (len(parts) == 1 and parts[0] == "config.yaml")
            or (
                # any depth under the story root, whatever --story-dir named it
                path.suffix == ".md"
                and len(parts) >= len(story)
                and parts[: len(story)] == story
            )
            or rel == Path("site/named_colours")
            or (parts[:2] == ("site", "translations"))
        )

    # -- the build as diagnostics -----------------------------------------

    def build(self) -> None:
        root = self.root or Path.cwd()
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    str(GENERATOR),
                    "--diagnostics",
                    "--story-dir",
                    str(self.story_dir),
                ],
                cwd=root,
                check=False,
                capture_output=True,
                text=True,
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            print(f"lsp: build failed: {error}", file=sys.stderr)
            return
        try:
            records = json.loads(proc.stdout)
        except ValueError:
            print(
                f"lsp: non-json build output:\n{proc.stdout}\n{proc.stderr}",
                file=sys.stderr,
            )
            return
        self.publish(root, records)

    def publish(self, root: Path, records: list[dict]) -> None:
        by_file: dict[str, list[dict]] = {}
        for record in records:
            if record.get("file"):
                by_file.setdefault(record["file"], []).append(record)
            else:
                # no file to underline: show it instead of dropping it
                write_message(
                    sys.stdout.buffer,
                    {
                        "jsonrpc": "2.0",
                        "method": "window/showMessage",
                        "params": {"type": 3, "message": record["message"]},
                    },
                )
        seen: set[str] = set()
        for rel, hits in by_file.items():
            uri = (root / rel).as_uri()
            seen.add(uri)
            self.send_diagnostics(
                uri, [self.diagnostic(root, rel, record) for record in hits]
            )
        for stale in self.published - seen:
            self.send_diagnostics(stale, [])
        self.published = seen

    @staticmethod
    def diagnostic(root: Path, rel: str, record: dict) -> dict:
        line = max((record.get("line") or 1) - 1, 0)
        end = 10000
        try:
            text = (root / rel).read_text(encoding="utf-8").splitlines()
            if line < len(text):
                # LSP characters are UTF-16 units, not codepoints
                end = len(text[line].encode("utf-16-le")) // 2
        except OSError:
            pass
        return {
            "range": {
                "start": {"line": line, "character": 0},
                "end": {"line": line, "character": end},
            },
            "severity": SEVERITY.get(record.get("severity"), 1),
            "message": record["message"],
            "source": "vn-template",
            "code": record["check"],
        }

    @staticmethod
    def send_diagnostics(uri: str, diagnostics: list[dict]) -> None:
        write_message(
            sys.stdout.buffer,
            {
                "jsonrpc": "2.0",
                "method": "textDocument/publishDiagnostics",
                "params": {"uri": uri, "diagnostics": diagnostics},
            },
        )


def main() -> int:
    args = sys.argv[1:]
    story_dir = Path("story")
    if "--story-dir" in args:
        position = args.index("--story-dir")
        value = args[position + 1] if position + 1 < len(args) else ""
        if not value or value.startswith("-"):
            print("lsp: --story-dir needs a directory", file=sys.stderr)
            return 2
        story_dir = Path(value)
        del args[position : position + 2]
    root = args[0] if args else None
    return Server(root, story_dir).run()


if __name__ == "__main__":
    sys.exit(main())
