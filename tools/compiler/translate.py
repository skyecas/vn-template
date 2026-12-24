"""Translation extract, .po parsing and the translation check (design 4.9)."""

from __future__ import annotations

import re
from pathlib import Path

from .emit import node_title
from .ir import NodeIR, VariantIR
from .lexer import lex_line
from .patterns import CHOICES_PATTERN, ENDCHOICES_PATTERN

MESSAGES_DIR = Path("site/translations")
POT_PATH = MESSAGES_DIR / "messages.pot"

# a line whose branches multiply past this is too clever to translate: the
# author splits it into several lines instead (design 4.9)
MAX_RENDERINGS = 64

# body lines that carry structure and never prose (design 1.6/1.8)
CONTROL_PATTERN = re.compile(
    r"^/(?:if\b|else\b|endif\b|choices\b|endchoices\b)", re.IGNORECASE
)

VAR_PATTERN = re.compile(r"\{(\w+)\}")


class TooManyRenderings(Exception):
    """a line's branches multiply past MAX_RENDERINGS"""

    def __init__(self, count: int) -> None:
        super().__init__(count)
        self.count = count


# ---------------------------------------------------------------------------
# what a reader can see: one msgid per possible rendering of one line (4.9)
# ---------------------------------------------------------------------------


def item_keys(item: dict | list) -> list[str]:
    if isinstance(item, dict):
        return token_keys(item)
    return _seq_keys(item)


def token_keys(token: dict) -> list[str]:
    """every string this one token can contribute, markers stripped (4.9)"""
    kind = token.get("t")
    if kind == "lit":
        return [token.get("v", "")]
    if kind == "var":
        # {name} stays literal: the translator moves it, the runtime fills it
        return [f"{{{token.get('name', '')}}}"]
    if kind == "if":
        return _seq_keys(token.get("then") or []) + _seq_keys(token.get("else") or [])
    if kind == "alt":
        out: list[str] = []
        for branch in token.get("branches") or []:
            out += _seq_keys(branch)
        return out
    # markers, effects, choices and input contribute no visible text here
    return []


def _seq_keys(items: list) -> list[str]:
    """the distinct strings a run of items can render to, in order"""
    results = [""]
    for item in items:
        opts = item_keys(item)
        if not opts:
            continue
        merged = dict.fromkeys(a + b for a in results for b in opts)
        if len(merged) > MAX_RENDERINGS:
            raise TooManyRenderings(len(merged))
        results = list(merged)
    return results


def entry_msgids(entry: list) -> list[str]:
    """the keys one rendered line of this entry can carry (design 4.9)

    a block-form /if is not a line of its own: each entry inside the branch
    is, so it descends instead of concatenating them
    """
    if len(entry) == 1 and entry[0].get("t") == "if":
        out: list[str] = []
        frame = entry[0]
        for branch in (frame.get("then") or []) + (frame.get("else") or []):
            out += entry_msgids(branch)
        return out
    return _seq_keys(entry)


def _iter_choice_blocks(lines: list) -> list[dict]:
    """every inline /choices block, in source order (design 1.3)

    descends into `then` threads, where a nested block lives
    """
    blocks: list[dict] = []
    for entry in lines or []:
        if len(entry) == 1 and entry[0].get("t") == "if":
            blocks += _iter_choice_blocks(entry[0].get("then") or [])
            blocks += _iter_choice_blocks(entry[0].get("else") or [])
        elif len(entry) == 1 and entry[0].get("t") == "choices":
            blocks.append(entry[0])
            for choice in entry[0].get("choices") or []:
                if choice.get("then"):
                    blocks += _iter_choice_blocks(choice["then"])
    return blocks


class Messages:
    """msgid -> source references (design 4.9)

    body lines carry their exact `file:line`; frontmatter strings only get a
    reference when no body line already claimed the same text
    """

    def __init__(self) -> None:
        self.refs: dict[str, list[str]] = {}

    def body(self, msgid: str, ref: str) -> None:
        key = msgid.strip()
        if not key:
            return
        bucket = self.refs.setdefault(key, [])
        if ref not in bucket:
            bucket.append(ref)

    def soft(self, msgid: str, ref: str) -> None:
        key = msgid.strip()
        if key and key not in self.refs:
            self.refs[key] = [ref]

    def __len__(self) -> int:
        return len(self.refs)


def _variant_ref(variant: VariantIR) -> str:
    return f"{variant.filepath}:{variant.line}"


def _variant_messages(variant: VariantIR, messages: Messages) -> None:
    """body lines, /message-title markers and inline choice labels (4.9)"""
    block_refs: dict[int, str] = {}
    # /choices nests inside a `then` thread, so the scan tracks depth and
    # counts every block in source order to match the lexer's numbering (1.3)
    depth = 0
    block = -1

    for index, (line_no, raw) in enumerate(variant.src):
        stripped = raw.strip()
        if not stripped:
            continue
        origin = (
            variant.origins[index] if index < len(variant.origins) else variant.filepath
        )
        ref = f"{origin}:{line_no}"
        if CHOICES_PATTERN.match(stripped):
            depth += 1
            block += 1
            block_refs[block] = ref
            continue
        if ENDCHOICES_PATTERN.match(stripped):
            depth = max(0, depth - 1)
            continue
        if depth or CONTROL_PATTERN.match(stripped):
            continue  # the YAML labels are read from the token tree below
        try:
            tokens = lex_line(raw)
        except ValueError:
            continue  # the loader already failed the build on this line
        if not tokens:
            continue
        try:
            keys = entry_msgids(tokens)
        except TooManyRenderings as e:
            raise ValueError(
                f"{ref}: a line expands past {MAX_RENDERINGS} renderings "
                f"({e.count}); split it into several lines"
            ) from None
        for key in keys:
            messages.body(key, ref)
        first = tokens[0]
        if first.get("t") == "mk" and first.get("k") == "messageTitle":
            messages.body(first.get("v", ""), ref)

    for choice_block in _iter_choice_blocks(variant.lines):
        ref = block_refs.get(choice_block.get("b", -1), _variant_ref(variant))
        for choice in choice_block.get("choices") or []:
            messages.body(str(choice.get("label", "")), ref)
            if choice.get("lock"):
                # a lock reason reads like the label it sits under (4.4)
                messages.body(str(choice["lock"]), ref)
            # thread lines: the token tree is the only place they show (the
            # src scan skips the YAML), referenced by their block's line (1.3)
            for entry in choice.get("then") or []:
                try:
                    keys = entry_msgids(entry)
                except TooManyRenderings as e:
                    raise ValueError(
                        f"{ref}: a thread line expands past {MAX_RENDERINGS} "
                        f"renderings ({e.count}); split it into several lines"
                    ) from None
                for key in keys:
                    messages.body(key, ref)
                if (
                    len(entry) == 1
                    and entry[0].get("t") == "mk"
                    and entry[0].get("k") == "messageTitle"
                ):
                    messages.body(entry[0].get("v", ""), ref)


def collect_messages(parts: dict[str, NodeIR]) -> Messages:
    """every string a reader sees, with the source line it came from (4.9)"""
    messages = Messages()
    for node in parts.values():
        for variant in node.variants:
            _variant_messages(variant, messages)
            messages.soft(str(variant.messagetitle or ""), _variant_ref(variant))
            for choice in variant.choices:
                # choices_from declares its labels in the shared file, so the
                # reference follows the choice rather than the node offering it
                messages.soft(choice.label, f"{choice.file}:{choice.line}")
                if choice.lock:
                    messages.soft(choice.lock, f"{choice.file}:{choice.line}")
        ref = _variant_ref(node.variants[0]) if node.variants else f"{node.filepath}:1"
        title = node.title or node_title(node)
        if title:
            messages.soft(title, ref)
        if node.chapter:
            messages.soft(node.chapter, ref)
    return messages


# ---------------------------------------------------------------------------
# the template: --translations only ever writes this, never a .po (design 4.9)
# ---------------------------------------------------------------------------


def _po_quote(text: str) -> str:
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def _po_unescape(raw: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(raw):
        char = raw[index]
        if char == "\\" and index + 1 < len(raw):
            nxt = raw[index + 1]
            out.append(
                {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}.get(nxt, nxt)
            )
            index += 2
        else:
            out.append(char)
            index += 1
    return "".join(out)


def write_pot(messages: Messages) -> Path:
    """write site/translations/messages.pot, never touching a .po (4.9)"""
    MESSAGES_DIR.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Translation template, regenerated by --translations (design 4.9).",
        "# Keep the #:/references: they name the source line of each string.",
        "",
        'msgid ""',
        'msgstr ""',
        '"Content-Type: text/plain; charset=UTF-8\\n"',
        '"Content-Transfer-Encoding: 8bit\\n"',
        "",
    ]
    for msgid, refs in messages.refs.items():
        for ref in refs:
            lines.append(f"#: {ref}")
        lines.append(f"msgid {_po_quote(msgid)}")
        lines.append('msgstr ""')
        lines.append("")
    POT_PATH.write_text("\n".join(lines), encoding="utf-8")
    return POT_PATH


# ---------------------------------------------------------------------------
# .po parsing: enough of gettext to read what a translator hands back (4.9)
# ---------------------------------------------------------------------------


class PoEntry:
    def __init__(self, msgid: str, msgstr: str, line: int) -> None:
        self.msgid = msgid
        self.msgstr = msgstr
        self.line = line


def parse_po(text: str) -> tuple[list[PoEntry], list[str]]:
    """(entries, errors); an error names its own file:line like contrast does"""
    entries: list[PoEntry] = []
    errors: list[str] = []
    msgid: str | None = None
    msgstr: str | None = None
    target: str | None = None
    start = 0

    def flush() -> None:
        nonlocal msgid, msgstr, target, start
        if msgid is not None:
            entries.append(PoEntry(msgid, msgstr or "", start))
        msgid = None
        msgstr = None
        target = None

    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            flush()
            continue
        if line.startswith("#"):
            continue  # comments and #:/references are the tool's business
        if line.startswith('"'):
            if target is None or (msgid is None and msgstr is None):
                errors.append(f"{number}: a quoted string with no msgid")
                continue
            body = _po_unescape(line[1:-1] if line.endswith('"') else line[1:])
            if target == "id":
                msgid = (msgid or "") + body
            else:
                msgstr = (msgstr or "") + body
            continue
        keyword, _, rest = line.partition(" ")
        if keyword in {"msgid", "msgstr"}:
            if keyword == "msgid" and msgid is not None:
                errors.append(f"{number}: a second msgid before the last msgstr")
                flush()
            if keyword == "msgid":
                msgid = _po_unescape(rest.strip().strip('"'))
                msgstr = None
                start = number
            else:
                if msgid is None:
                    errors.append(f"{number}: msgstr with no msgid")
                    continue
                msgstr = _po_unescape(rest.strip().strip('"'))
            target = "id" if keyword == "msgid" else "str"
            continue
        if keyword == "msgctxt":
            continue  # context is not part of this format's lookup key
        errors.append(f"{number}: cannot parse {line!r}")
    flush()
    return entries, errors


def _po_files() -> list[Path]:
    if not MESSAGES_DIR.is_dir():
        return []
    return sorted(MESSAGES_DIR.glob("*.po"))


# ---------------------------------------------------------------------------
# the check and the author's report (design 4.9)
# ---------------------------------------------------------------------------


def translation_errors(parts: dict[str, NodeIR]) -> list[str]:
    """a .po that will not parse, a stale msgid or a {name} set that moved (4.9)"""
    files = _po_files()
    if not files:
        return []  # a story that ships no translations builds as it always did
    live = collect_messages(parts).refs
    errors: list[str] = []
    for path in files:
        entries, parse_errors = parse_po(path.read_text("utf-8"))
        for message in parse_errors:
            number, _, rest = message.partition(": ")
            errors.append(f"{path}:{number}: {rest}")
        seen: dict[str, int] = {}
        for entry in entries:
            if not entry.msgid:
                continue  # the header entry
            if entry.msgid in seen:
                errors.append(
                    f"{path}:{entry.line}: duplicated msgid {entry.msgid!r} "
                    f"(first seen at line {seen[entry.msgid]})"
                )
                continue
            seen[entry.msgid] = entry.line
            if entry.msgid not in live:
                errors.append(
                    f"{path}:{entry.line}: msgid the story no longer has: "
                    f"{entry.msgid!r}"
                )
            if entry.msgstr:
                want = set(VAR_PATTERN.findall(entry.msgid))
                got = set(VAR_PATTERN.findall(entry.msgstr))
                if want != got:
                    errors.append(
                        f"{path}:{entry.line}: msgstr for {entry.msgid!r} uses "
                        f"{sorted(got)} but the msgid has {sorted(want)}"
                    )
    return errors


def build_i18n(parts: dict[str, NodeIR]) -> dict[str, dict[str, str]]:
    """{lang: {msgid: msgstr}} for story.json, {} when nothing ships (4.9)"""
    files = _po_files()
    if not files:
        return {}
    live = collect_messages(parts).refs
    out: dict[str, dict[str, str]] = {}
    for path in files:
        entries, parse_errors = parse_po(path.read_text("utf-8"))
        if parse_errors:
            continue  # the check already fails the build on these
        table: dict[str, str] = {}
        for entry in entries:
            if not entry.msgid or entry.msgid in table:
                continue
            if entry.msgstr and entry.msgid in live:
                table[entry.msgid] = entry.msgstr
        if table:
            out[path.stem] = table
    return out


def report_translations(parts: dict[str, NodeIR]) -> int:
    """per language: entries, translated, untranslated, every error (4.9)"""
    files = _po_files()
    if not files:
        print("\nTranslations: no site/translations folder, nothing to check")
        return 0
    live = collect_messages(parts).refs
    errors = translation_errors(parts)
    print(f"\nTranslations ({len(live)} messages in the story)")
    for path in files:
        entries, _ = parse_po(path.read_text("utf-8"))
        wanted = {e.msgid for e in entries if e.msgid and e.msgstr} & set(live)
        print(
            f" - {path.stem}: {len({e.msgid for e in entries if e.msgid})} entries, "
            f"{len(wanted)} translated, {len(live) - len(wanted)} untranslated"
        )
    if errors:
        print("Errors")
        for message in errors:
            print(f" - {message}")
        return 1
    print("No translation errors")
    return 0
