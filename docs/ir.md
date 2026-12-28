# IR reference

The typed IR between the loader and the emitter (design 3.1-3.2), one
section per dataclass. Field tables give the Python type, the default,
and the `story.json` key the emitter writes it as (design 2.1); "source
only" means the field never reaches the artifact - diagnostics, checks
and macro chains use it and it stops there. The machine-readable shape
of the artifact side is `schema/story.schema.json` (design 2.5); the
authoring syntax behind each field is `docs/design.md` section 1.

Code lives in `tools/compiler/ir.py` (the dataclasses), `lexer.py` (token
dicts), `load.py` (frontmatter -> IR) and `emit.py` (IR -> JSON).
Serialization is mechanical: `emit.py` makes no decisions, so what is
listed here is exactly what `site/story.json` contains.

## `Suppression` (NamedTuple)

| Field | Type | Meaning |
|---|---|---|
| `file` | `str` | the file the `// lint: ignore` sat in |
| `line` | `int` | its line |
| `check` | `str` | registry name it silences |
| `reason` | `str` | mandatory reason text |

Source only: suppressions shape the check run (4.1), never the artifact.

## `NodeIR`

One node = one entry under `story.json` `nodes`.

| Field | Type | Default | Emits as |
|---|---|---|---|
| `id` | `str` | - | the key under `nodes` |
| `filepath` | `Path` | - | source only (diagnostics) |
| `line` | `int` | `1` | source only |
| `variants` | `list[VariantIR]` | `[]` | `variants` (min one) |
| `is_start` | `bool` | `False` | `start` |
| `is_end` | `bool` | `False` | `end` |
| `title` | `str \| None` | `None` | `title` (falls back to the first text line at emit, 1.2) |
| `chapter` | `str \| None` | `None` | `chapter` |
| `next` | `str \| None` | `None` | `next` (key omitted when `None`) |
| `next_if` | `dict \| None` | `None` | `nextIf` (key omitted when `None`) |
| `presentation` | `str \| None` | `None` | `presentation` = `book` or `textbox` (key omitted when `None`; display only, 4.21) |
| `storylet` | `dict \| None` | `None` | source only: `{when, weight, label}` (1.10); pool expansion runs at the end of load and prepends generated choices |
| `revisit` | property | - | `revisit` = `all(variant.revisit)` (1.2) |

`choices_from` is not stored: `load_choices_from` merges those choices
into `variant.choices` during load and flags each copy `menu: true`
(1.2), so the emitter never sees the reference.

## `VariantIR`

One story file; the unit every check reports on. Its presentation fields
are the frontmatter keys renamed to their v1 renderer spellings.

| Field | Type | Default | Emits as |
|---|---|---|---|
| `filepath` | `Path` | - | source only |
| `pathname` | `str` | - | source only (check reports) |
| `line` | `int` | - | source only |
| `src` | `list[tuple[int, str]]` | - | source only (expanded body lines for regex-based checks) |
| `origins` | `list[Path]` | `[]` | source only (macro origin chain, 1.8) |
| `vias` | `list[tuple[Path, int] \| None]` | `[]` | source only (the `{{...}}` line that pulled each line in) |
| `lines` | `list[list[dict]]` | `[]` | `lines` (token lines, see below) |
| `block_error` | `str \| None` | `None` | source only (malformed inline block) |
| `choices` | `list[ChoiceIR]` | `[]` | `choices` (always present, may be empty) |
| `effects` | `list[dict]` | `[]` | `effects` (key omitted when empty) |
| `storylets` | `list[str]` | `[]` | source only (pool ids this variant declares, 1.10) |
| `unknown_keys` | `list[str]` | `[]` | source only (`unknown_keys` check) |
| `expand_errors` | `list[tuple[str, str]]` | `[]` | source only (include/macro failures) |
| `revisit` | `bool` | `False` | source only per-variant; feeds `NodeIR.revisit` |
| `pace` ... `bars` | see below | `None` | same-named variant key, omitted when unset |

Presentation keys (`PRESENTATION_KEYS`, frontmatter name -> emitted
name): `pace`, `colour`, `effect`, `pov`, `message-pov` ->
`messagepov`, `message-title` -> `messagetitle`, `background`,
`weather`, `image`, `music`, `atmosphere`, `atmosphere-mood` ->
`atmosphermood`, `accent`, `accent-mood` -> `accentmood`, `bars`.
Types: strings, except `bars: bool` and the two mood dials
(`str | float` - a named mood like `dusk` or a number like `0`).
Emit writes a key when the value is truthy **or** the name is in
`SCENE_KEYS` (`atmosphermood`, `accentmood`, `bars`): `mood: 0` and
`bars: false` are real settings (4.14), not absences.

## `ChoiceIR` (frontmatter choices)

| Field | Type | Default | Emits as |
|---|---|---|---|
| `label` | `str` | - | `label` |
| `target` | `str \| None` | - | `to` (`null` = continue-flavor, 1.3) |
| `file` | `Path` | - | source only |
| `line` | `int` | `1` | source only |
| `cond` | `dict \| None` | `None` | `if` (key omitted when `None`) |
| `effects` | `list[dict]` | `[]` | `effects` (key omitted when empty) |
| `once` | `bool` | `False` | `once` |
| `chance` | `int` | `100` | `chance` (offer predicate, 1.3) |
| `fallback` | `bool` | `False` | `fallback` |
| `call` | `bool` | `False` | `call` (tunnel push, 1.9) |
| `return_` | `bool` | `False` | `return` (v1 name kept on the field) |
| `at` | `str \| None` | `None` | `at` (key omitted when `None`; anchor name, 1.3) |
| `lock` | `str \| None` | `None` | `lock` (key omitted when `None`; visible-but-gated reason, 4.4) |
| `timeout` | `float \| None` | `None` | `timeout` (always present; seconds, 4.5) |
| `timeoutTo` | `str \| None` | `None` | `timeoutTo` (always present; expiry target, 4.5) |
| `menu` | `bool` | `False` | `menu` (always present; set only by `choices_from`, 1.2) |

Frontmatter choices always emit `menu`, `timeout` and `timeoutTo` (as
`false`/`null` when unset). `duplicate_choices` treats a `menu: true`
copy aimed at its own page as never-simultaneous, so it does not count
as a rival route (1.2).

## Inline choices (lexer dicts, not `ChoiceIR`)

Inline blocks are built by `lexer.py` as plain dicts inside a `choices`
token; they never become `ChoiceIR`. Always present: `label`, `to`,
`once`, `chance`, `fallback`, `call`, `return`. Optional: `if`,
`effects`, `at`, `lock`, `then`. They never carry `menu`, `timeout` or
`timeoutTo` (a clock is frontmatter-only, 4.5).

`then` (inline-only) is the thread body: an array of lines shaped like
`VariantIR.lines`, walked as a thread right after the choice's effects
(1.3, 1.11). Nested `choices` tokens inside a `then` recurse the same
way.

## Tokens (`VariantIR.lines` entries)

Each line is an array of token dicts; every token carries `t`.

| Token | Shape | Notes |
|---|---|---|
| `lit` | `{"t": "lit", "v": "<text>"}` | literal text (1.6) |
| `var` | `{"t": "var", "name": "<var>"}` | `{var}` substitution (1.6) |
| `mk` | `{"t": "mk", "k": "<marker>", "v": <string\|number>}` | marker record; optional `pos` (sprite slot), `file` (asset), `m` (transition mode), `who` (reaction reactor), `at` (reply/target anchor) keys ride along (4.7, 4.39) |
| `if` | `{"t": "if", "cond": <cond>, "then": <lines>, "else": <lines>}` | `/if` block; `then`/`else` are arrays of lines and may be empty (1.7) |
| `alt` | `{"t": "alt", "mode": "seq"\|"cycle"\|"shuffle", "branches": [<lines>, ...]}` | `/alt` block; each branch is an array of lines (1.6) |
| `fx` | `{"t": "fx", ...<effect fields>}` | an in-text effect; same fields as an effect plus `t`, optional `after` (1.5, 4.15) |
| `choices` | `{"t": "choices", "b": <int>, "choices": [<inline choice>, ...]}` | inline block at its text position; `b` is the block's index in the token stream, the same `b` the state blob's `inline` records name (1.3, 2.2) |
| `input` | `{"t": "input", "var": "<name>"}` | `/input` prompt; the value arrives from the reader mid-reveal (4.6) |
| `echo` | `{"t": "echo"}` | a whole-line `[...]`: echo the choice-response (4.4) |

`/anchor` lines collapse to an `mk` token (`k: "anchor"`) so `at` can
resolve the line index (1.3).

## Conditions (cond AST)

Used at `if` (choice and line), `nextIf`, and recursively under `not`,
`and`, `or` and a `cmp` term. Every object carries `op`; arms are
closed (no extra keys).

| Op | Shape | Meaning |
|---|---|---|
| `truth` | `{"op": "truth", "name": "<var>"}` | bare name: non-zero / non-empty / true (1.4) |
| `not` | `{"op": "not", "arg": <cond>}` | negation |
| `and` / `or` | `{"op": "and", "args": [<cond>, ...]}` | n-ary group |
| `cmp` | `{"op": "cmp", "lhs": <term>, "cmp": "=="\|"!="\|">"\|">="\|"<"\|"<="\|"has"\|"hasnt", "rhs": <term>}` | comparison; `has`/`hasnt` test list membership, `rhs` is then an atom (4.11) |
| `visits` | `{"op": "visits", "id": "<node>"}` | visit count (a number term; `visited(id)` desugars to `>= 1`) |
| `count` | `{"op": "count", "min": <int>, "max": <int\|null>, "args": [<cond>, ...]}` | how many args true; `max: null` = unbounded; the level-3 groups desugar here (1.4) |
| `size` | `{"op": "size", "name": "<list>"}` | `count(name)` term: items in the list (4.11) |
| `thread` | `{"op": "thread", "id": "<thread>"}` | beat count, `0` when never opened (1.11) |
| `thread_open` | `{"op": "thread_open", "id": "<thread>"}` | thread present (bare `thread(id)` desugars here) |
| `thread_done` | `{"op": "thread_done", "id": "<thread>"}` | thread completed (1.11) |
| `unlocked` | `{"op": "unlocked", "id": "<gate>"}` | persistent content gate (4.3) |
| `math` | `{"op": "math", "fn": <one of + - * />, "lhs": <term>, "rhs": <term>}` | arithmetic term, only ever inside a `cmp` (4.16); constant subexpressions fold at build time |

A **term** (the `lhs`/`rhs` of `cmp`, the operands of `math`) is a
number, a bare string (a var name), a quoted string literal
`{"str": "<text>"}`, or a numeric term AST: `math`, `visits`, `thread`,
`size`. Strings never appear inside `math` (4.16).

## Effects

Node entry effects, choice effects and `fx` tokens share one shape; the
`fx` token just adds `"t": "fx"`. Any op may carry `after: <int >= 1>`
to queue itself for N turns instead of applying now (4.15).

| Op | Shape | Meaning |
|---|---|---|
| `set` | `{"op": "set", "name": "<var>"}` | raise a flag (`sets:` sugar, 1.5) |
| `clear` | `{"op": "clear", "name": "<var>"}` | drop a flag |
| `assign` | `{"op": "assign", "name": "<var>", "val": <literal\|math>}` | write a value: number, string, list of atoms, or a `math` expression evaluated against the state (4.16) |
| `add` | `{"op": "add", "name": "<var>", "val": <number\|math>}` | arithmetic delta |
| `roll` | `{"op": "roll", "var": "<var>", "dice": [<min>, <max>, <mod>]}` | seeded d20-style roll into a var (1.5) |
| `fair` | `{"op": "fair", "name": "<stat>", "val": <number>}` | fairmath delta on a 0..100 stat (4.10) |
| `append` | `{"op": "append", "name": "<list>", "item": "<atom>"}` | push a list item (4.11) |
| `remove` | `{"op": "remove", "name": "<list>", "item": "<atom>"}` | drop a list item (4.11) |
| `unlock` | `{"op": "unlock", "id": "<gate>"}` | grant a persistent content gate (4.3) |
| `thread_open` | `{"op": "thread_open", "name": "<thread>"}` | open a thread (effects use `name`; the condition arm uses `id`) |
| `thread_beat` | `{"op": "thread_beat", "name": "<thread>", "val": <int>}` | advance the beat count (1.11) |
| `thread_done` | `{"op": "thread_done", "name": "<thread>"}` | complete a thread (1.11) |
| `later_clear` | `{"op": "later_clear"}` | wipe the pending-effect queue (4.15) |

## Emission rules (`emit.py`)

- `next`, `nextIf`, variant `effects`, `if`, `effects`, `at`, `lock`
  and every presentation key are omitted when unset; `start`, `end`,
  `revisit`, `title`, `chapter`, `variants` and each choice's
  `label`/`to`/`once`/`chance`/`fallback`/`call`/`return`/`menu`/
  `timeout`/`timeoutTo` are always written
- `ends` lists every `is_end` node in load order; `meta.endings` is the
  gallery catalog: end nodes reachable outside a tunnel (a terminator
  only ever reached with a pushed `call` is not an ending, 1.9/4.3),
  each `{id, title}` with the same title fallback as the node
- `i18n` is written only when the story ships translations (4.9): one
  object per language, msgid -> msgstr
- storylet pools and `choices_from` are already expanded during load,
  so the artifact carries only concrete choices
