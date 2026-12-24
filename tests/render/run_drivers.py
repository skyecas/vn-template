#!/usr/bin/env python3
"""Run the interaction drivers over the built scratch copy (design 4.12).

Each mode drives the page headless and asserts on the log the page emits;
the expected PASS count per mode lives in DRIVERS. `--list` prints the mode
array as JSON for the CI matrix, `--only MODE` runs a single mode (extras2
runs its phase-1 prerequisite first: phase 2 reads the meta phase 1
persisted into the shared browser profile).
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
import subprocess
import sys
import tempfile

from harness import BUILD, find_browser, require_build, served

DRIVERS = {
    "main": 77,
    "flags": 10,
    "media": 15,
    "next": 12,
    "tunnel": 15,
    "inline": 20,
    "extras": 10,
    "extras2": 7,
    "p3b": 36,
    "p3c": 27,
    "p3d": 25,
    "sprites": 17,
    "scene": 9,
    "after": 9,
    "math": 10,
    "voice": 13,
    "translations": 19,
    "fairmath": 15,
    "lists": 16,
    "storylets": 14,
    "weave": 15,
    "thread": 27,
    "rollback": 18,
    "gating": 20,
    "unlocks": 23,
    "textbox": 20,
}
PREREQS = {"extras2": ["extras"]}
# drivers whose pages wait out multi-second reveals under virtual time
LONG_BUDGET = (
    "inline",
    "p3c",
    "p3d",
    "next",
    "sprites",
    "scene",
    "after",
    "voice",
    "translations",
    "fairmath",
    "lists",
    "storylets",
    "weave",
    "thread",
    "rollback",
    "gating",
    "unlocks",
)


def driver_url(mode: str, page: str) -> str:
    if mode == "extras":
        # land straight on the gallery page, like the next/tunnel links do
        payload = json.dumps(
            {
                "v": 2,
                "path": ["achievements-test"],
                "variants": [0],
                "vars": {},
                "visits": {},
                "used": [],
                "rng": {"seed": 1, "n": 0},
                "call": [],
                "povColours": {},
            }
        ).encode()
        blob = base64.b64encode(payload).decode()
        return f"{page}?driver=extras&state={blob}"
    return f"{page}?driver={mode}"


def run_driver(
    mode: str, browser: str, page: str, profile: str
) -> tuple[int, int, list[str]]:
    url = driver_url(mode, page)
    args = [browser, "--headless", "--disable-gpu", "--no-sandbox"]
    # voice wants the real reveal, sprites wants the juice motion (4.13) and
    # extras wants the toast pop (4.13): these run with motion on, so the
    # typewriter, the node entrance, the slide/shake/flash and the toast
    # actually draw; every other mode runs instant
    if mode not in ("voice", "sprites", "extras"):
        args.append("--force-prefers-reduced-motion")
    args += [
        "--run-all-compositor-stages-before-draw",
        # the inline driver replays five nodes on Back, which re-types all of them;
        # p3c holds clocks paused across multi-second waits; p3d replays a run
        # that already holds its answers; next redraws the whole shared menu
        # twice before the live copy accepts a click; after replays its whole
        # run on Back with that menu redrawn at every step; sprites waits out a
        # full node reveal three times over; voice types whole pages out four
        # times over
        # the floor is 150000 because fairmath needs ~59000 virtual ms on its
        # own (every hub return redraws the whole menu in one group fade); the
        # budget is only a cap - the dump fires when the driver finishes, so
        # headroom costs no wall time
        "--virtual-time-budget=400000"
        if mode in LONG_BUDGET
        else "--virtual-time-budget=150000",
        "--window-size=1280,2600",
        "--dump-dom",
    ]
    if mode.startswith("extras"):
        args.append(f"--user-data-dir={profile}")
    args.append(url)
    proc = subprocess.run(
        args,
        check=False,
        capture_output=True,
        text=True,
        # translations loads the page twice (?lang= redirect) and unlocks
        # twice (?phase=2 redirect), so their virtual budget spans two
        # documents; a full pass measures ~600s wall clock
        timeout=660 if mode in ("translations", "unlocks") else 180,
    )
    m = re.search(r'<pre id="test-out">([^<]*)', proc.stdout)
    if not m:
        return 0, 0, [f"NO test-out emitted (stderr tail: {proc.stderr[-300:]})"]
    lines = html.unescape(m.group(1)).splitlines()
    passed = sum(1 for line in lines if line.startswith("PASS "))
    failed = [line for line in lines if line.startswith(("FAIL ", "THROW"))]
    return passed, len(lines), failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--list", action="store_true", help="print the mode array as JSON (CI matrix)"
    )
    parser.add_argument(
        "--only", metavar="MODE", help="run one mode, prerequisites first"
    )
    args = parser.parse_args(argv)
    if args.list:
        print(json.dumps(list(DRIVERS)))
        return 0
    if args.only:
        if args.only not in DRIVERS:
            parser.error(f"unknown mode {args.only!r}; choices: {', '.join(DRIVERS)}")
        modes = [*PREREQS.get(args.only, []), args.only]
    else:
        modes = list(DRIVERS)

    require_build()
    browser = find_browser()
    if not browser:
        print("no browser found - set CHROME=/path/to/chrome")
        return 1
    # one profile per run: extras2 reads the meta phase 1 persisted into it
    profile = tempfile.mkdtemp(prefix="vn-render-profile-")

    bad = 0
    with served(BUILD) as base:
        page = f"{base}/site/index.html"
        for mode in modes:
            passed, total, failed = run_driver(mode, browser, page, profile)
            status = "OK" if not failed and total == DRIVERS[mode] else "MISMATCH"
            if status != "OK":
                bad += 1
            print(f"{mode}: {passed}/{total} (expected {DRIVERS[mode]}) {status}")
            for line in failed:
                print(f"  {line}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
