"""Condition grammar: one parser, four levels, AST out (design 1.4)."""

from __future__ import annotations

import math
import re
from typing import Any

# ---------------------------------------------------------------------------
# condition grammar (design 1.4): one parser, four levels, AST out
# ---------------------------------------------------------------------------


class CondError(ValueError):
    """a condition string that does not parse"""


_COND_TOKEN = re.compile(
    r"""\s*(?:
        (?P<lparen>\()
      | (?P<rparen>\))
      | (?P<cmp>==|!=|>=|<=|>|<)
      | (?P<near>~)
      | (?P<str>"[^"]*"|'[^']*')
      | (?P<arith>[+\-*/])
      | (?P<num>-?\d+(?:\.\d+)?)
      | (?P<ident>[A-Za-z_][\w-]*)
      | (?P<dot>\.)
    )""",
    re.VERBOSE,
)
_CMP_TOKEN = re.compile(r"^(>=|<=|==|!=|>|<)$")
# keywords an ident may become (4.11 adds the two membership operators)
_KEYWORDS = {"and", "or", "not", "has", "hasnt"}


def _cond_tokens(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    while pos < len(text):
        match = _COND_TOKEN.match(text, pos)
        if not match:
            if text[pos:].strip() == "":
                break
            raise CondError(f"unexpected token {text[pos:]!r} in {text!r}")
        pos = match.end()
        kind = match.lastgroup or ""
        value = match.group(kind)
        if kind == "ident" and value.lower() in _KEYWORDS:
            kind = value.lower()
        tokens.append((kind, value))
    return tokens


class _CondParser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.tokens = _cond_tokens(text)
        self.pos = 0

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self) -> tuple[str, str]:
        token = self.peek()
        if token is None:
            raise CondError(f"unexpected end of condition {self.text!r}")
        self.pos += 1
        return token

    def expect(self, kind: str) -> str:
        token = self.take()
        if token[0] != kind:
            raise CondError(f"expected {kind}, got {token[1]!r} in {self.text!r}")
        return token[1]

    def parse(self) -> dict:
        if not self.tokens:
            raise CondError("empty condition")
        ast = self.parse_or()
        if (rest := self.peek()) is not None:
            raise CondError(f"trailing {rest[1]!r} in {self.text!r}")
        return ast

    def parse_or(self) -> dict:
        args = [self.parse_and()]
        while (token := self.peek()) and token[0] == "or":
            self.take()
            args.append(self.parse_and())
        return args[0] if len(args) == 1 else {"op": "or", "args": args}

    def parse_and(self) -> dict:
        args = [self.parse_not()]
        while (token := self.peek()) and token[0] == "and":
            self.take()
            args.append(self.parse_not())
        return args[0] if len(args) == 1 else {"op": "and", "args": args}

    def parse_not(self) -> dict:
        if (token := self.peek()) and token[0] == "not":
            self.take()
            return {"op": "not", "arg": self.parse_not()}
        return self.parse_primary()

    def parse_primary(self) -> dict:
        token = self.peek()
        if token is None:
            raise CondError(f"unexpected end of condition {self.text!r}")
        if token[0] == "lparen":
            # a group a term can continue - a comparison, an operator or a
            # membership test - opens an arithmetic term (4.16); a group
            # followed by and/or or nothing is the boolean group it always was
            if self._paren_before_term():
                return self.parse_comparison_or_truth()
            self.take()
            ast = self.parse_or()
            self.expect("rparen")
            return ast
        if token[0] in {"num", "str", "arith", "ident"}:
            return self.parse_comparison_or_truth()
        raise CondError(f"unexpected {token[1]!r} in {self.text!r}")

    def _paren_before_term(self) -> bool:
        """whether the group at the cursor sits where a term may continue"""
        depth = 0
        for index in range(self.pos, len(self.tokens)):
            kind = self.tokens[index][0]
            if kind == "lparen":
                depth += 1
            elif kind == "rparen":
                depth -= 1
                if depth == 0:
                    nxt = (
                        self.tokens[index + 1] if index + 1 < len(self.tokens) else None
                    )
                    return bool(nxt and nxt[0] in {"cmp", "has", "hasnt", "arith"})
        return False

    def parse_comparison_or_truth(self) -> dict:
        lhs = self.parse_term()
        token = self.peek()
        if token and token[0] in {"has", "hasnt"}:
            op = self.take()[1].lower()
            kind, value = self.take()
            if kind == "ident":
                atom = value
            elif kind == "str":
                atom = value[1:-1]
            else:
                raise CondError(f"expected a list item after {op} in {self.text!r}")
            return {"op": "cmp", "lhs": lhs, "cmp": op, "rhs": atom}
        if token and token[0] == "near":
            # mood.skye ~ happy or relationship.skye.nev ~ close
            # optional threshold: mood.skye ~ happy > 0.5
            self.take()  # consume ~
            kind, value = self.take()
            if kind != "ident":
                raise CondError(
                    f"expected emotion/status name after ~ in {self.text!r}"
                )
            threshold = None
            nxt = self.peek()
            if nxt and nxt[0] == "cmp" and nxt[1] in {">", ">="}:
                self.take()
                tkind, tval = self.take()
                if tkind != "num":
                    raise CondError(
                        f"expected number after ~ {value} {nxt[1]} in {self.text!r}"
                    )
                threshold = float(tval)
            if isinstance(lhs, dict) and lhs.get("op") == "mood_char":
                result = {"op": "mood_near", "char": lhs["char"], "emotion": value}
                if threshold is not None:
                    result["threshold"] = threshold
                return result
            if isinstance(lhs, dict) and lhs.get("op") == "rel_pair":
                result = {
                    "op": "rel_near",
                    "a": lhs["a"],
                    "b": lhs["b"],
                    "status": value,
                }
                if threshold is not None:
                    result["threshold"] = threshold
                return result
            raise CondError(
                f"~ operator needs mood.X or relationship.X.Y in {self.text!r}"
            )
        if token and token[0] == "cmp":
            op = self.take()[1]
            rhs = self.parse_term()
            return {"op": "cmp", "lhs": lhs, "cmp": op, "rhs": rhs}
        # a bare name is a truthiness check; dict primaries stand alone -
        # visited's desugared comparison, thread_done, and a bare thread(id)
        # desugars to presence (1.11); anything else needs a comparison
        if isinstance(lhs, str):
            return {"op": "truth", "name": lhs}
        if isinstance(lhs, dict) and lhs.get("op") in {
            "cmp",
            "thread_done",
            "unlocked",
            "from_node",
            "mood_axis",
            "rel_axis",
        }:
            return lhs
        if isinstance(lhs, dict) and lhs.get("op") == "thread":
            return {"op": "thread_open", "id": lhs["id"]}
        raise CondError(f"{self.text!r} needs a comparison operator")

    def parse_term(self) -> Any:
        # the arith level (4.16): + - bind looser than * /, both left-assoc
        left = self.parse_factor()
        while (token := self.peek()) and token[0] == "arith":
            op = self.take()[1]
            left = math_term(op, left, self.parse_factor(), self.text)
        return left

    def parse_factor(self) -> Any:
        token = self.peek()
        if token is None:
            raise CondError(f"unexpected end of condition {self.text!r}")
        if token[0] == "arith":
            sign = self.take()[1]
            operand = self.parse_factor()
            if sign == "+":
                return operand
            if isinstance(operand, (int, float)) and not isinstance(operand, bool):
                return -operand
            return math_term("-", 0, operand, self.text)
        if token[0] == "lparen":
            self.take()
            grouped = self.parse_term()
            self.expect("rparen")
            return grouped
        kind, value = self.take()
        if kind == "num":
            return float(value) if "." in value else int(value)
        if kind == "str":
            return {"str": value[1:-1]}
        if kind == "ident" and value == "meta":
            self.expect("lparen")
            name = self.expect("ident")
            self.expect("rparen")
            return {"op": "meta_var", "name": name}
        if kind == "ident" and value in {"visited", "visits"}:
            self.expect("lparen")
            name = self.expect("ident")
            self.expect("rparen")
            visits: dict = {"op": "visits", "id": name}
            if value == "visited":
                return {"op": "cmp", "lhs": visits, "cmp": ">=", "rhs": 1}
            return visits
        if (
            kind == "ident"
            and value == "count"
            and (nxt := self.peek())
            and nxt[0] == "lparen"
        ):
            self.take()
            name = self.expect("ident")
            self.expect("rparen")
            return {"op": "size", "name": name}
        if (
            kind == "ident"
            and value in {"thread", "thread_done"}
            and (nxt := self.peek())
            and nxt[0] == "lparen"
        ):
            # call form only: a bare `thread`/`thread_done` name stays a var
            self.take()
            name = self.expect("ident")
            self.expect("rparen")
            return {"op": "thread" if value == "thread" else "thread_done", "id": name}
        if (
            kind == "ident"
            and value == "unlocked"
            and (nxt := self.peek())
            and nxt[0] == "lparen"
        ):
            # call form only: a bare `unlocked` name stays a var (4.3)
            self.take()
            name = self.expect("ident")
            self.expect("rparen")
            return {"op": "unlocked", "id": name}
        if (
            kind == "ident"
            and value == "from"
            and (nxt := self.peek())
            and nxt[0] == "lparen"
        ):
            # entry-origin check: true when entered from this node
            self.take()
            name = self.expect("ident")
            self.expect("rparen")
            return {"op": "from_node", "id": name}
        if kind == "ident":
            # check for dot notation: mood.skye.valence, relationship.skye.nev.power
            path = [value]
            while self.peek() and self.peek()[0] == "dot":
                self.take()  # consume dot
                nxt = self.peek()
                if not nxt or nxt[0] != "ident":
                    raise CondError(f"expected identifier after dot in {self.text!r}")
                self.take()
                path.append(nxt[1])
            if len(path) > 1:
                # mood.char (for ~ operator), mood.char.axis, relationship.a.b (for ~), relationship.a.b.axis
                if path[0] == "mood" and len(path) == 2:
                    return {"op": "mood_char", "char": path[1]}
                if path[0] == "mood" and len(path) == 3:
                    return {"op": "mood_axis", "char": path[1], "axis": path[2]}
                if path[0] == "relationship" and len(path) == 3:
                    return {"op": "rel_pair", "a": path[1], "b": path[2]}
                if path[0] == "relationship" and len(path) == 4:
                    return {
                        "op": "rel_axis",
                        "a": path[1],
                        "b": path[2],
                        "axis": path[3],
                    }
                raise CondError(f"invalid dot path {'.'.join(path)!r} in {self.text!r}")
            return value
        raise CondError(f"unexpected {value!r} in {self.text!r}")


def parse_condition_str(text: str) -> dict:
    """level 4: one full expression -> CondAST (design 1.4)"""
    return _CondParser(text).parse()


def _cond_and(args: list[dict]) -> dict:
    if len(args) == 1:
        return args[0]
    return {"op": "and", "args": args}


def _is_literal(value: Any) -> bool:
    """a plain number, never a bool (true reads as 1 only at runtime, 4.16)"""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _fold_math(op: str, lhs: float, rhs: float) -> float:
    """constant arithmetic at build time; both runtimes read the same literal"""
    if op == "+":
        total = lhs + rhs
    elif op == "-":
        total = lhs - rhs
    elif op == "*":
        total = lhs * rhs
    else:
        total = lhs / rhs
    if isinstance(total, float):
        if not math.isfinite(total):  # the runtime's own guard, folded early
            return 0
        if total.is_integer():
            return int(total)
    return total


def math_term(op: str, lhs: Any, rhs: Any, text: str) -> Any:
    """one arithmetic node (4.16): strings and visited() refuse, constants fold"""
    for side in (lhs, rhs):
        if isinstance(side, dict) and "str" in side:
            raise CondError(f"a string cannot be used in arithmetic in {text!r}")
        if isinstance(side, dict) and side.get("op") == "cmp":
            raise CondError(
                f"visited() cannot be used in arithmetic in {text!r}; use visits()"
            )
    if op == "/" and _is_literal(rhs) and rhs == 0:
        raise CondError(f"division by zero in {text!r}")
    if _is_literal(lhs) and _is_literal(rhs):
        return _fold_math(op, lhs, rhs)
    return {"op": "math", "fn": op, "lhs": lhs, "rhs": rhs}


def math_names(node: dict) -> set[str]:
    """var names an arithmetic term reads; dict terms are walk_cond's domain"""
    names: set[str] = set()
    for side in (node.get("lhs"), node.get("rhs")):
        if isinstance(side, str):
            names.add(side)
        elif isinstance(side, dict) and side.get("op") == "math":
            names |= math_names(side)
    return names - {""}


def parse_arith(text: str) -> Any:
    """effect-side arithmetic (4.16): one expression, no comparison"""
    parser = _CondParser(text)
    if not parser.tokens:
        raise CondError(f"empty expression {text!r}")
    ast = parser.parse_term()
    if (rest := parser.peek()) is not None:
        raise CondError(f"trailing {rest[1]!r} in {text!r}")
    return ast


def parse_condition(raw: Any) -> dict | None:
    """all four frontmatter levels; None means "no condition"."""
    if raw is None:
        return None
    if isinstance(raw, str):
        if not raw.strip():
            return None
        try:
            return parse_condition_str(raw)
        except CondError as e:
            return {"op": "bad", "raw": raw, "why": str(e)}
    if isinstance(raw, list):
        if not raw:
            return None
        args = []
        for entry in raw:
            if not isinstance(entry, str):
                return {
                    "op": "bad",
                    "raw": repr(entry),
                    "why": "level 1/2 entries must be strings",
                }
            try:
                args.append(parse_condition_str(entry))
            except CondError as e:
                return {"op": "bad", "raw": entry, "why": str(e)}
        return _cond_and(args)
    if isinstance(raw, dict):
        return parse_condition_map(raw)
    return {
        "op": "bad",
        "raw": repr(raw),
        "why": "condition must be a string, list or group map",
    }


_LEVEL3_KEY = re.compile(
    r"^(all|any|none)$|^(at_least|at_most|exactly) (\d+)$|^between (\d+) and (\d+)$"
)


def parse_condition_map(raw: dict) -> dict:
    """level 3: structured count groups, all groups ANDed (design 1.4)"""
    if not raw:
        return {"op": "bad", "raw": "{}", "why": "empty condition map"}
    groups = []
    for key, entries in raw.items():
        if not isinstance(key, str) or not _LEVEL3_KEY.match(key):
            return {
                "op": "bad",
                "raw": repr(key),
                "why": f"unknown group {key!r} (level 4 string for deeper structure)",
            }
        if not isinstance(entries, list) or not entries:
            return {
                "op": "bad",
                "raw": repr(key),
                "why": f"group {key!r} needs a list of expressions",
            }
        args = []
        for entry in entries:
            if not isinstance(entry, str):
                return {
                    "op": "bad",
                    "raw": repr(entry),
                    "why": "no nesting inside groups; use a level 4 string",
                }
            try:
                args.append(parse_condition_str(entry))
            except CondError as e:
                return {"op": "bad", "raw": entry, "why": str(e)}
        bound = _LEVEL3_KEY.match(key)
        if bound.group(1) == "all":
            minimum, maximum = len(args), len(args)
        elif bound.group(1) == "any":
            minimum, maximum = 1, None
        elif bound.group(1) == "none":
            minimum, maximum = 0, 0
        elif bound.group(2) == "at_least":
            minimum, maximum = int(bound.group(3)), None
        elif bound.group(2) == "at_most":
            minimum, maximum = 0, int(bound.group(3))
        elif bound.group(2) == "exactly":
            minimum = maximum = int(bound.group(3))
        else:  # between N and M
            minimum, maximum = int(bound.group(4)), int(bound.group(5))
        groups.append({"op": "count", "min": minimum, "max": maximum, "args": args})
    return _cond_and(groups)


def walk_cond(cond: dict | None) -> dict:
    """yield every cond node in an AST (for checks)

    `lhs`/`rhs` recurse too: `count(pack) >= 2` and `visited(x)` hang their
    own nodes off a comparison
    """
    if not cond:
        return
    yield cond
    for key in ("args", "arg", "lhs", "rhs"):
        child = cond.get(key)
        if isinstance(child, dict):
            yield from walk_cond(child)
        elif isinstance(child, list):
            for item in child:
                if isinstance(item, dict):
                    yield from walk_cond(item)


def cond_names(cond: dict | None) -> set[str]:
    """every variable name a condition reads"""
    names: set[str] = set()
    for node in walk_cond(cond):
        op = node.get("op")
        if op in {"truth", "size"}:
            names.add(node.get("name", ""))
        elif op == "visits":
            names.add(node.get("id", ""))
        elif op == "math":
            names |= math_names(node)
        elif op == "cmp":
            sides = (node.get("lhs"),)
            if node.get("cmp") not in {"has", "hasnt"}:
                # the atom side of has/hasnt is a literal, never a name
                sides = (node.get("lhs"), node.get("rhs"))
            for side in sides:
                if isinstance(side, str):
                    names.add(side)
                elif isinstance(side, dict) and side.get("op") == "visits":
                    names.add(side.get("id", ""))
                elif isinstance(side, dict) and side.get("op") == "size":
                    names.add(side.get("name", ""))
                elif isinstance(side, dict) and side.get("op") in {
                    "mood_axis",
                    "rel_axis",
                }:
                    # mood/relationship axes are not vars
                    pass
    return names - {""}


def thread_reads(cond: dict | None) -> set[str]:
    """every plot thread a condition reads (1.11); its own domain, never vars"""
    return {
        node.get("id", "")
        for node in walk_cond(cond)
        if node.get("op") in {"thread", "thread_open", "thread_done"}
    } - {""}


def unlock_reads(cond: dict | None) -> set[str]:
    """every persistent unlock a condition reads (4.3); its own domain, never vars"""
    return {
        node.get("id", "") for node in walk_cond(cond) if node.get("op") == "unlocked"
    } - {""}
