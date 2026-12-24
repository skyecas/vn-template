#!/usr/bin/env python3
"""Dump a set of story states through headless Chromium and assert on the DOM.

Builds tests/render/_build first (setup_build.py); every dump and every
file read comes from there, except the committed-thumbnail check, which
reads the checkout's own story.json (design 4.12).
"""

from __future__ import annotations

import base64
import html
import json
import re
import subprocess
import sys

from harness import BUILD, ROOT, find_browser, require_build, served

# set by main() once the scratch copy is being served
BASE = ""


def state(path: list[str], variants: list | None = None) -> str:
    payload = {"v": 2, "path": path, "variants": variants or [], "povColours": {}}
    return base64.b64encode(json.dumps(payload).encode()).decode()


def raw(payload) -> str:
    return base64.b64encode(json.dumps(payload).encode()).decode()


def dump(browser: str, name: str, query: str = "", target: str | None = None) -> str:
    target = target or f"{BASE}{query}"
    dest = BUILD / f"static-{name}.html"
    with dest.open("w") as fh:
        subprocess.run(
            [
                browser,
                "--headless",
                "--disable-gpu",
                "--no-sandbox",
                "--virtual-time-budget=150000",
                "--dump-dom",
                target,
            ],
            check=False,
            stdout=fh,
            stderr=subprocess.DEVNULL,
            timeout=90,
        )
    return dest.read_text()


def main() -> int:
    global BASE
    require_build()
    browser = find_browser()
    if not browser:
        print("no browser found - set CHROME=/path/to/chrome")
        return 1

    checks: list[tuple[str, bool, str]] = []

    def ck(name: str, ok: bool, detail: str = "") -> None:
        checks.append((name, ok, detail))

    def body_text(doc: str) -> str:
        doc = re.sub(r"<script.*?</script>", "", doc, flags=re.DOTALL)
        return html.unescape(re.sub(r"<[^>]+>", " ", doc))

    def status(doc: str) -> tuple[bool, str]:
        m = re.search(r'<div id="status"([^>]*)>', doc)
        attrs = m.group(1) if m else ""
        t = re.search(r'<p id="status-text">([^<]*)', doc)
        return "hidden" in attrs, (t.group(1) if t else "")

    def errors(doc: str) -> list[str]:
        # Chrome's ResizeObserver loop notification is benign browser noise on
        # layout-heavy pages (CI's build emits it); every other captured
        # error still fails the check
        found = re.findall(r'id="captured-error">([^<]*)', doc)
        return [e for e in found if "ResizeObserver" not in e]

    cases = {
        "base": "",
        "msg": f"?state={state(['msg-nopov'])}",
        "title": f"?state={state(['title-meta'])}",
        "povnop": f"?state={state(['pov-nopov'])}",
        "letters": f"?state={state(['sheet-letter'])}",
        "hands": f"?state={state(['sheet-hand'])}",
        "badvariant": f"?state={state(['colour-test'], [99])}",
        "hub": f"?state={state(['colour-test'])}",
        "arraystate": f"?state={raw([1, 2, 3])}",
        "garbage": "?state=not-base64!!",
        "nodenotfound": f"?state={state(['nope-node'])}",
        "emptylist": f"?state={raw({'v': 2, 'path': [], 'variants': [], 'povColours': {}})}",
        "nextnode": f"?state={state(['next-test'])}",
        "nextfall": f"?state={state(['next-test', 'next-test-2'])}",
        "nextskip": f"?state={state(['flags-test', 'next-test', 'next-test-2'])}",
        "alt": f"?state={raw({'v': 2, 'path': ['alt-test'] * 4, 'variants': [], 'povColours': {}})}",
        "clear": f"?state={raw({'v': 2, 'path': ['clear-test', 'clear-room'], 'variants': [], 'povColours': {}})}",
        "effects": f"?state={state(['effects-test', 'effects-test'])}",
        "chancehit": f"?state={raw({'v': 2, 'path': ['chance-test', 'chance-gate'], 'variants': [], 'povColours': {}, 'rng': {'seed': 2, 'n': 0}})}",
        "chancemiss": f"?state={raw({'v': 2, 'path': ['chance-test', 'chance-gate'], 'variants': [], 'povColours': {}, 'rng': {'seed': 1, 'n': 0}})}",
        "linefx": f"?state={raw({'v': 2, 'path': ['line-effects-test'], 'variants': [], 'povColours': {}, 'rng': {'seed': 2, 'n': 0}})}",
        "string": f"?state={state(['string-test'])}",
        "stringfx": f"?state={state(['string-test', 'string-test'])}",
        "include": f"?state={state(['include-test'])}",
        "tunnelmid": f"?state={raw({'v': 2, 'path': ['tunnel-test', 'tunnel-search'], 'variants': [0, 0], 'povColours': {}})}",
        "tunnelpop": f"?state={raw({'v': 2, 'path': ['tunnel-test', 'tunnel-search', 'tunnel-test'], 'variants': [0, 0, 0], 'povColours': {}})}",
        "tunnelhall": f"?state={raw({'v': 2, 'path': ['tunnel-test', 'tunnel-hall'], 'variants': [0, 0], 'povColours': {}})}",
        "tunnelret": f"?state={raw({'v': 2, 'path': ['tunnel-test', 'tunnel-hall', 'tunnel-test'], 'variants': [0, 0, 0], 'povColours': {}})}",
        "tunnelpop2": f"?state={raw({'v': 2, 'path': ['tunnel-test', 'tunnel-hall', 'tunnel-search', 'tunnel-hall', 'tunnel-test'], 'variants': [0, 0, 0, 0, 0], 'povColours': {}})}",
        "debug": f"?state={state(['effects-test'])}&debug=1",
        "textbox": f"?state={state(['textbox-test'])}",
        "gallery": f"?meta={raw({'endings': ['end']})}",
        "metabad": "?meta=not-base64!!",
        "extrasopen": "?extras=1",
        "stats": "?stats=1",
        "annotations": f"?state={state(['annotations-test'])}&journal=1",
        "chaptercards": f"?state={state(['chapter-cards-test'])}",
        "keys": f"?state={state(['keys-test'])}",
        "transitions": (
            f"?state={state(['transitions-test', 'transitions-2', 'transitions-3'])}"
        ),
        "hudbar": f"?state={state(['hud-test'])}",
    }
    with served(BUILD) as base:
        BASE = f"{base}/site/index.html"
        docs = {name: dump(browser, name, query) for name, query in cases.items()}
        graph_doc = dump(browser, "graph", target=f"{base}/site/graph.html")

    for name, doc in docs.items():
        errs = errors(doc)
        ck(f"{name}: no captured errors", not errs, str(errs))
        hidden, text = status(doc)
        ck(f"{name}: status overlay hidden", hidden, f"text={text!r}")

    # the hub's grouped menu: heading entries render as section headers
    # between the buttons, never as choices of their own (design 4.19)
    headings = re.findall(r'<div class="choice-heading">([^<]*)</div>', docs["hub"])
    ck(
        "hub: all five section headings render in order",
        headings
        == [
            "Basics",
            "Visuals and audio",
            "Story state",
            "Structure and data",
            "Advanced",
        ],
        str(headings),
    )
    ck(
        "hub: a heading is never rendered as a choice button",
        re.search(
            r'class="story-choice[^"]*"[^>]*>\s*(Basics|Advanced)\s*<', docs["hub"]
        )
        is None,
        "",
    )

    # textbox mode (design 4.21): the single-step shared link paces, so the
    # dump holds the first line only - proof the line loop parked for a click
    textbox = docs["textbox"]
    node_divs = re.findall(r'<div class="story-node[^"]*"', textbox)
    live_nodes = [div for div in node_divs if "live" in div.split('"')[1].split()]
    lines = re.findall(r'<div class="story-line[ "]', textbox)
    ck(
        "textbox: the live node wears .live under the box body class",
        re.search(r"<body[^>]*presentation-textbox", textbox) is not None
        and len(live_nodes) == 1,
        f"live={len(live_nodes)}, nodes={len(node_divs)}",
    )
    ck(
        "textbox: the draw parked after the first line",
        len(lines) == 1 and 'class="story-choice' not in textbox,
        f"lines={len(lines)}",
    )

    # graph.html: the interactive page ran its script to completion
    # (design 4.2); a throw mid-layout leaves the counts span empty or
    # some edge without coordinates
    counts = re.search(r'id="counts">([^<]*)', graph_doc)
    counts_text = counts.group(1) if counts else ""
    edge_lines = len(re.findall(r'class="edge[ "]', graph_doc))
    placed = graph_doc.count('x1="')
    node_groups = len(re.findall(r'class="node[ "]', graph_doc))
    ck(
        "graph.html renders its nodes and edges",
        "nodes" in counts_text
        and "warnings" in counts_text
        and node_groups > 0
        and edge_lines > 0
        and placed == edge_lines,
        f"counts={counts_text!r}, {node_groups} nodes, {placed}/{edge_lines} edges",
    )

    # fresh load lands on the title, not auto-starting the story
    ck(
        "base shows title",
        'id="title-screen"' in docs["base"]
        and not re.search(r'<div id="title-screen"[^>]*hidden', docs["base"]),
    )
    ck("base has no story yet", 'class="story-choice"' not in docs["base"])
    ck(
        "title heading filled",
        re.search(r'<h1 id="title-heading">[^<]+', docs["base"]) is not None,
    )

    ck(
        "/message without metadata renders",
        "this used to crash the renderer" in body_text(docs["msg"]),
    )
    ck("message-title metadata renders", "Meta Title" in body_text(docs["title"]))
    ck(
        "/pov without part metadata renders",
        "pov marker with no pov metadata" in body_text(docs["povnop"]),
    )

    # paper sheets (design 4.23): a run of marker lines shares one element
    # and the next drawn line lands outside it
    def sheet(doc: str, cls: str) -> str:
        start = doc.find(f'<div class="{cls}"')
        if start < 0:
            return ""
        depth = 0
        for tag in re.finditer(r"<div\b|</div>", doc[start:]):
            depth = depth + 1 if tag.group(0) != "</div>" else depth - 1
            if depth == 0:
                return doc[start : start + tag.end()]
        return doc[start:]

    letter_body = body_text(sheet(docs["letters"], "letter"))
    ck(
        "letter lines share one .letter sheet, the plain line closes it",
        "The kettle is on" in letter_body
        and "Nothing else moves tonight" in letter_body
        and "closes the sheet" not in letter_body
        and "closes the sheet" in body_text(docs["letters"]),
        letter_body[:150],
    )
    hand_body = body_text(sheet(docs["hands"], "handwriting"))
    ck(
        "handwriting lines share one .handwriting sheet",
        "remember the milk" in hand_body and "blue coat" in hand_body,
        hand_body[:150],
    )

    # annotations (design 4.26): note and aside group by the sheet rule,
    # the journal files its lines into the open panel and draws nothing
    note_body = body_text(sheet(docs["annotations"], "note"))
    ck(
        "note lines share one .note card, the plain line closes it",
        "ledger copy goes in the blue box" in note_body
        and "sign it before the archive closes" in note_body
        and "closes the note" not in note_body
        and "closes the note" in body_text(docs["annotations"]),
        note_body[:150],
    )
    aside_body = body_text(sheet(docs["annotations"], "aside"))
    ck(
        "aside lines share one .aside block, the plain line closes it",
        "rain was always meant to fall here" in aside_body
        and "lamp has been broken" in aside_body
        and "closes the aside" not in aside_body
        and "closes the aside" in body_text(docs["annotations"]),
        aside_body[:150],
    )
    journal_doc = re.search(
        r'<ol id="journal-list">(.*?)</ol>', docs["annotations"], re.DOTALL
    )
    journal_html = journal_doc.group(1) if journal_doc else ""
    ck(
        "journal panel holds both filed entries and no empty state",
        "counted the shelf twice" in journal_html
        and "blue box was empty after all" in journal_html
        and "No journal entries yet." not in journal_html,
        journal_html[:200],
    )

    # the chapter card (4.27): a replay dump never announces one, so the
    # element sits hidden while the demo node's prose draws
    ck(
        "chapter card exists and stays hidden in a dump",
        re.search(r'<div id="chapter-card"[^>]*hidden', docs["chaptercards"])
        is not None,
        "",
    )
    ck(
        "chapter card demo draws its prose",
        "announced this one" in body_text(docs["chaptercards"]),
    )

    # the choice browsing demo (4.28): both authored choices draw as records
    # over the merged menu, so a reader arrives at a list worth walking
    ck(
        "keyboard demo draws both authored choices",
        "Ring this choice and press Enter" in docs["keys"]
        and "Or ring this one and click it" in docs["keys"],
        "",
    )

    # the node transitions demo (4.29): the styled node wears its class and
    # the `none` node draws as a bare container - live, but unentered
    ck(
        "styled demo node carries its entrance class",
        re.search(
            r'<div class="story-node node-enter enter-drop" data-step="0"',
            docs["transitions"],
        )
        is not None,
        "",
    )
    ck(
        "none demo node draws with no entrance class",
        re.search(r'<div class="story-node live" data-step="2"', docs["transitions"])
        is not None,
        "",
    )

    # the HUD stat bars demo (4.30): a set var draws its bar at the clamped
    # fill, and a varless dump keeps the slot out entirely
    ck(
        "hud demo draws its stat bar",
        '<span class="hud-bar"' in docs["hudbar"]
        and "width: 24%" in docs["hudbar"]
        and "12/50" in docs["hudbar"],
        "",
    )
    ck(
        "stat bar stays out while the var is unset",
        "hud-bar" not in docs["transitions"],
        "",
    )
    ck(
        "stale variant index still renders",
        "the buttons below are the whole tour" in body_text(docs["badvariant"]),
    )

    # malformed states fall back to the title rather than a broken render
    for name in ("arraystate", "garbage", "emptylist"):
        ck(
            f"{name} falls back to the title",
            "pick a scenario" not in body_text(docs[name])
            and not re.search(r'<div id="title-screen"[^>]*hidden', docs[name]),
        )

    ck(
        "unknown node shows placeholder",
        "Pathway not implemented yet" in body_text(docs["nodenotfound"]),
    )

    # next: a live continuation offers no choices and is not an ending; the
    # boundary in the pattern keeps the story-choices container out of count
    # the class list carries extra words now (4.36's picked badge marks a
    # choice that is both active and already taken), so match on the list
    def choice_count(doc: str) -> int:
        return len(re.findall(r'class="story-choice(?=[ "])[^"]*"', doc))

    def active_count(doc: str) -> int:
        return len(re.findall(r'class="story-choice(?=[ "])[^"]*\bactive\b[^"]*"', doc))

    def active_labels(doc: str) -> list[str]:
        return re.findall(
            r'class="story-choice(?=[ "])[^"]*\bactive\b[^"]*"[^>]*>([^<]*)', doc
        )

    ck(
        "next: live next node has no choices",
        choice_count(docs["nextnode"]) == 0,
        str(choice_count(docs["nextnode"])),
    )
    ck(
        "next: next node text rendered",
        "Continuing on its own" in body_text(docs["nextnode"]),
    )
    ck(
        "next: false if falls through to the menu",
        active_count(docs["nextfall"]) >= 10,
        str(active_count(docs["nextfall"])),
    )
    ck(
        "next: true if suppresses the menu",
        active_count(docs["nextskip"]) == 0
        and "Falling through to choices" in body_text(docs["nextskip"]),
        f"active={active_count(docs['nextskip'])}",
    )

    # alt: four visits of one page in a single replay - seq clamps, cycle
    # wraps, shuffle plays its order once before repeating
    alt_t = body_text(docs["alt"])

    def cnt(sub: str) -> int:
        return alt_t.count(sub)

    ck(
        "alt: sequence advances one branch per visit",
        cnt("first visit.") == 1 and cnt("second visit.") == 1,
        f"first={cnt('first visit.')} second={cnt('second visit.')}",
    )
    ck(
        "alt: sequence stops on the last branch",
        cnt("third visit.") == 2,
        f"third={cnt('third visit.')}",
    )
    ck(
        "alt: cycle wraps back to the start",
        cnt("The left path curves away.") == 2
        and cnt("The right path climbs.") == 1
        and cnt("The road doubles back.") == 1,
        f"left={cnt('The left path curves away.')}",
    )
    shuf = sorted(
        cnt(t)
        for t in (
            "A cat watches from the wall.",
            "A crow hops along the fence.",
            "A rat disappears under the stones.",
        )
    )
    ck(
        "alt: shuffle plays every branch once before repeating",
        shuf == [1, 1, 2],
        str(shuf),
    )
    ck(
        "alt: mid-sentence fragment picks too",
        "this line is the first take. of it" in alt_t,
    )

    # clear: frontmatter effects run on entry, before lines and choices
    clear_t = body_text(docs["clear"])
    ck(
        "clear: raising page shows the set branch",
        "The flag is up" in clear_t and "Impossible here" not in clear_t,
    )
    ck(
        "clear: clearing page shows the clear branch",
        "The flag is gone" in clear_t and "You still carry the flag" not in clear_t,
    )
    ck(
        "clear: gate opens while the flag lives",
        "Go to the room that clears the flag" in clear_t,
    )
    ck(
        "clear: never-visible choices stay out of the DOM",
        "This choice never appears either" not in clear_t
        and "This door never opens on this page" not in clear_t,
    )

    # P1: choice effects run at click; once consumes the choice for good
    eff_t = body_text(docs["effects"])
    ck(
        "effects: click applies effects before the redraw",
        "The coin is in your pocket" in eff_t and "Your coin count: 1" in eff_t,
    )
    ck(
        "effects: used once choice leaves the active list",
        not any("Take the coin" in label for label in active_labels(docs["effects"])),
        str(active_labels(docs["effects"]))[:160],
    )

    # chance: a pure offer predicate over the seed decides visibility, and a
    # fallback takes over when the roll hides everything else
    hit_t = body_text(docs["chancehit"])
    ck(
        "chance: winning roll offers the choice",
        any("Force the lock" in label for label in active_labels(docs["chancehit"]))
        and "The wind pushes the door open" not in hit_t,
        str(active_labels(docs["chancehit"]))[:160],
    )
    miss_t = body_text(docs["chancemiss"])
    ck(
        "chance: losing roll hides it and the fallback takes over",
        "Force the lock" not in miss_t and "The wind pushes the door open" in miss_t,
    )

    # line effects: /clear, /set and /roll all run at entry, so the display
    # judges every /if against the post-entry state
    fx_t = body_text(docs["linefx"])
    ck(
        "line effects: /clear beats the frontmatter sets",
        "Your pocket is empty" in fx_t and "key never leaves your pocket" not in fx_t,
    )
    ck(
        "line effects: /set raises a flag nothing else knows",
        "The door swings open" in fx_t,
    )
    ck(
        "line effects: /roll writes a var the text can read",
        "You rolled 15 for luck" in fx_t and "The roll smiled" in fx_t,
    )

    # string vars: substitution, == comparison, choice-effect rewrite
    str_t = body_text(docs["string"])
    ck(
        "strings: frontmatter string substitutes and compares",
        "You are Ash" in str_t and "is true: both sides quoted" in str_t,
    )
    str2_t = body_text(docs["stringfx"])
    ck(
        "strings: a choice effect rewrites the value",
        "You are Skye" in str2_t and "is false now" in str2_t,
    )

    # includes and macros: everything here happened at build time (design 1.8)
    inc_t = body_text(docs["include"])
    ck(
        "include: plain include splices the file body twice",
        inc_t.count("A crow watches from the wall") == 2,
        str(inc_t.count("A crow watches from the wall")),
    )
    ck("include: macro argument binds its param", "Well met, Alice" in inc_t)
    ck(
        "include: comment never reaches the reader",
        "this line is a comment" not in inc_t,
    )
    ck(
        "include: unmatched braces keep the text around them",
        "The crow above came from a single" in inc_t
        and "The greeting above came from one" in inc_t,
    )

    # tunnels: the terminator pops instead of restarting, and the caller
    # reappears as a resume step that renders choices only (design 1.9)
    mid_t = body_text(docs["tunnelmid"])
    ck(
        "tunnel: terminator with a stack offers no restart",
        "story-choice redo" not in docs["tunnelmid"]
        and "The study gives up nothing" in mid_t,
        str(docs["tunnelmid"].count("story-choice redo")),
    )
    pop_t = body_text(docs["tunnelpop"])
    ck(
        "tunnel: pop replays the caller with its choices active",
        any("Search the study" in label for label in active_labels(docs["tunnelpop"]))
        and "story-choice redo" not in docs["tunnelpop"]
        and docs["tunnelpop"].count('<div class="story-node') == 3,
        str(docs["tunnelpop"].count('<div class="story-node')),
    )
    ck(
        "tunnel: resume step draws no text of its own",
        pop_t.count("A tunnel is a scene that borrows you") == 1
        and "The study gives up nothing" in pop_t,
        str(pop_t.count("A tunnel is a scene that borrows you")),
    )
    ck(
        "tunnel: hall offers the early return and the nested call",
        any("Slip back out" in label for label in active_labels(docs["tunnelhall"]))
        and any(
            "Peer into the study" in label
            for label in active_labels(docs["tunnelhall"])
        ),
        str(active_labels(docs["tunnelhall"]))[:160],
    )
    ret_t = body_text(docs["tunnelret"])
    ck(
        "tunnel: return choice replays back to the caller",
        any("Search the study" in label for label in active_labels(docs["tunnelret"]))
        and "The hall is deeper than it looks" in ret_t,
        str(active_labels(docs["tunnelret"]))[:160],
    )
    pop2_t = body_text(docs["tunnelpop2"])
    ck(
        "tunnel: nested stack pops one level at a time",
        any("Search the study" in label for label in active_labels(docs["tunnelpop2"]))
        and pop2_t.count("The hall is deeper than it looks") == 1
        and pop2_t.count("The study gives up nothing") == 1,
        str(active_labels(docs["tunnelpop2"]))[:160],
    )

    # ?debug overlay: node, state dump and the choice table
    dbg = docs["debug"]
    ck(
        "debug: overlay shows node, state and choices",
        'id="debug-overlay"' in dbg
        and "choices:" in dbg
        and "rng: seed" in dbg
        and "Take the coin" in dbg,
    )

    # a11y + pins on the healthy page
    doc = docs["base"]
    ck(
        "story container is a log region",
        'role="log"' in doc and 'aria-live="polite"' in doc,
    )
    ck("canvas hidden from AT", 'id="weather-canvas" aria-hidden="true"' in doc)
    ck("effect overlay hidden from AT", 'id="effect-overlay" aria-hidden="true"' in doc)
    # the three render libraries ship in the repo at their pinned versions
    # (§7 never waits on a CDN round trip, the way the fonts already don't)
    vendor = BUILD / "site/vendor"
    ck(
        "marked vendored at the pin",
        'src="vendor/marked.min.js"' in doc
        and "marked v15.0.12" in (vendor / "marked.min.js").read_text(),
    )
    ck(
        "dompurify vendored at the pin",
        'src="vendor/purify.min.js"' in doc
        and "DOMPurify 3.5.0" in (vendor / "purify.min.js").read_text(),
    )
    ck(
        "js-yaml vendored at the pin",
        'src="vendor/js-yaml.min.js"' in doc
        and "js-yaml 4.1.0" in (vendor / "js-yaml.min.js").read_text(),
    )
    ck(
        "title screen buttons are real buttons",
        len(re.findall(r'<button id="title-(start|load|settings)"', doc)) == 3,
    )

    # persistent meta artifacts (design 4.3)
    repo = BUILD
    meta_story = json.loads((repo / "site/story.json").read_text())
    catalogued = [e["id"] for e in meta_story["meta"]["endings"]]
    ck("meta.endings catalogues the real ending", "end" in catalogued, str(catalogued))
    ck(
        "meta.endings excludes tunnel terminators",
        "tunnel-search" not in catalogued,
        str(catalogued),
    )
    cfg = (repo / "config.yaml").read_text()
    ck("achievements declared in config", "demo-badge:" in cfg)
    ck("autosave declared in config", "autosave:" in cfg)
    theme_block = cfg.split("theme:", 1)[1] if "theme:" in cfg else ""
    ck(
        "theme chrome keys declared in config",
        all(
            k in theme_block
            for k in ("panelColour", "toolbarColour", "toastColour", "custom")
        ),
    )
    # bundled Literata (design 4.25): both @font-face rules point at files
    # that ship next to the stylesheet's parent directory
    css = (repo / "site/css/style.css").read_text()
    ck(
        "Literata font-face rules present",
        css.count('font-family: "Literata"') == 2
        and "literata-latin.woff2" in css
        and "literata-italic-latin.woff2" in css,
    )
    ck(
        "Literata woff2 files and licence ship",
        (repo / "site/fonts/literata-latin.woff2").is_file()
        and (repo / "site/fonts/literata-italic-latin.woff2").is_file()
        and (repo / "site/fonts/OFL.txt").is_file(),
    )
    idx = (repo / "site/index.html").read_text()
    ck(
        "extras panel + title button present",
        'id="extras-panel"' in idx and 'id="title-extras"' in idx,
    )
    ck("achievement toast present", 'id="achievement-toast"' in idx)
    ck("title recap present", 'id="title-recap"' in idx)

    # gallery thumbnails + ?meta= testing hook (design 4.2/4.3)
    def gallery_list(doc: str) -> str:
        m = re.search(r'<ul id="gallery-list".*?</ul>', doc, flags=re.DOTALL)
        return m.group(0) if m else ""

    gal_list = gallery_list(docs["gallery"])
    total = len(meta_story["meta"]["endings"])
    ck(
        "gallery marks the seeded ending reached with its thumbnail",
        'class="done"' in gal_list
        and 'src="images/endings/end.png"' in gal_list
        and "This is just an ending node." in gal_list,
    )
    ck(
        "gallery keeps the other endings as ???",
        gal_list.count("???") == total - 1 and f">1/{total}<" in docs["gallery"],
        f"qmarks={gal_list.count('???')} total={total}",
    )
    bad_list = gallery_list(docs["metabad"])
    ck(
        "garbage ?meta= falls back to the default gallery",
        'class="done"' not in bad_list and bad_list.count("???") == total,
        str(bad_list.count("???")),
    )
    ck(
        "?extras=1 opens the Extras panel at boot",
        re.search(r'<section id="extras-panel"(?![^>]*hidden)', docs["extrasopen"])
        is not None,
    )

    # personal stats on a fresh profile (design 4.3)
    ck(
        "?stats=1 opens the Stats panel at boot",
        re.search(r'<section id="stats-panel"(?![^>]*hidden)', docs["stats"])
        is not None,
    )
    stats_m = re.search(r'<ul id="stats-list".*?</ul>', docs["stats"], flags=re.DOTALL)
    stats_body = stats_m.group(0) if stats_m else ""
    ck(
        "stats: a fresh profile reads zero play time as h:mm:ss",
        "0:00:00" in stats_body,
        stats_body[:200],
    )
    ck(
        "stats: counts read x/y against the story totals",
        re.search(r">0/\d+<", stats_body) is not None
        and "Endings" in stats_body
        and "Nodes read" in stats_body
        and "Saves written" in stats_body,
        stats_body[:400],
    )
    ck("stats: button present", 'id="btn-stats"' in idx)
    # the template's own catalogue, not the harness's driver-only endings:
    # a fresh clone must ship a thumbnail for every ending it advertises
    template_story = json.loads((ROOT / "site/story.json").read_text())
    for entry in template_story["meta"]["endings"]:
        ck(
            f"thumbnail committed for {entry['id']}",
            (ROOT / "site/images/endings" / f"{entry['id']}.png").exists(),
        )

    # pacing, sharing and the HUD (design 4.5)
    ck("share button present", 'id="btn-share"' in idx)
    ck(
        "title button + continue present",
        'id="btn-title"' in idx and 'id="title-continue"' in idx,
    )
    # thread tracker panel (design 4.17)
    ck(
        "threads button + panel present",
        'id="btn-threads"' in idx
        and 'id="threads-panel"' in idx
        and 'id="threads-list"' in idx,
    )
    ck("hud bar present", 'id="hud"' in idx)
    ck("auto reading toggle present", 'id="set-auto-read"' in idx)
    ck("timed choices toggle present", 'id="set-timed-choices"' in idx)
    ck(
        "font size range present",
        'id="set-font-size" type="range" min="80" max="160" step="5"' in idx,
    )
    ck("sprite stage present", 'id="sprite-layer" aria-hidden="true"' in idx)

    # history search and the echo chip (4.34)
    ck(
        "history search field present",
        'id="history-search"' in idx and 'id="history-search-clear"' in idx,
    )
    ck(
        "history echo class present",
        "history-echo" in (repo / "site/script.js").read_text(),
    )

    # keyboard affordances (4.35): the overlay markup and its Settings reach
    ck(
        "shortcut overlay present",
        'id="keys-modal"' in idx and 'id="keys-table"' in idx,
    )
    ck("settings shortcut button present", 'id="set-keys"' in idx)

    # the settings bench (4.32): the eight new rows, the six group
    # headings and the reset button grid
    bench_rows = (
        "set-presentation",
        "set-typewriter",
        "set-autosave",
        "set-chapter-announcements",
        "set-transition-speed",
        "set-blip-volume",
        "set-accent-colour",
        "set-story-font",
    )
    ck(
        "settings bench rows present",
        all(f'id="{row}"' in idx for row in bench_rows),
        ",".join(row for row in bench_rows if f'id="{row}"' not in idx),
    )
    ck(
        "settings groups present",
        all(
            f'class="setting-group">{name}' in idx
            for name in (
                "Reading",
                "Presentation",
                "Choices",
                "Audio",
                "Look",
                "Resets",
            )
        ),
        "",
    )
    ck(
        "reset button grid present",
        'class="reset-grid"' in idx and 'data-reset="cache"' in idx,
        "",
    )

    for name, ok, detail in checks:
        print(
            ("PASS " if ok else "FAIL ") + name + ("" if ok else "  -> " + str(detail))
        )
    passed = sum(1 for _, ok, _ in checks if ok)
    print(f"\n{passed}/{len(checks)} passed")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
