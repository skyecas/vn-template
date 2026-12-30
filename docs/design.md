# vn-template v2 design

Status: approved for implementation, 2026-11-25.
This document is the contract for the compiler rewrite. Syntax changes get recorded here first, never hacked in during implementation.

## 0. Principles

1. **Compiler, not interpreter.** `story/` markdown is parsed into an IR, validated, and emitted as `story.json`. The artifact contains no syntax left to parse: conditions are ASTs, text is token streams, markers are structured records, effects are ordered lists.
2. **Python owns all logic** (parsing, validation, simulation). **JS is a dumb renderer** of tokens plus an input handler.
3. **One grammar per concept:** one condition grammar (three call sites), one effect grammar (three spellings), one marker definition (Python parser + JS renderer cannot disagree).
4. **Purity rule:** render never mutates state. Effects run only inside the transition function. Replaying from empty state reproduces any step exactly; the Python simulator and the browser runtime share this rule.
5. **Breaking changes are fine.** `story.json` gets `version: 2`, state blobs get `v: 2`; old URLs and saves are refused, not migrated.
6. **Every feature ships with a demo page** in `story/` and a README entry. If a feature cannot be demoed in under 20 lines, the design is wrong.

## 1. Authoring format

### 1.1 File layout

- `story/<id>.md` - one node, filename = node id
- `story/<dir>/<name>.md` - variant of node `<dir>` (random pick on first entry)
- `story/_...` - not nodes; shared macro/include/choice files (`_shared/`, `_macros/`)
- Frontmatter is YAML; body is prose with line markers. The frontmatter
  must be a key table - a list or scalar there is a build error naming
  the file, not a crash

### 1.2 Node frontmatter

| Key | Type | Status | Meaning |
|---|---|---|---|
| `start` | bool | keep | start candidate (runtime picks one at random) |
| `end` | bool | keep | **segment terminator**; see tunnels (1.9). No choices, no `next` |
| `revisit` | bool | keep | node may be re-entered through a loop; **default false** - a choice back to a node the path already visited hides |
| `title` | str | **new** | display name for saves, recap, debug (default: first text line) |
| `chapter` | str | **new** | sticky status-bar label until another `chapter:` is set (P3) |
| `sets` | str/list | keep | sugar for effect `name` (set true) |
| `clear` | str/list | **new** | sugar for effect `clear name` |
| `vars` | map | keep | assign (`n`, `"str"`, `[atom, ...]`) or delta (`"+n"`/`"-n"`); strings now allowed; values are literals - arithmetic lives in the `effects:`/`/set` spellings (P18, 4.16) |
| `threads` | list | **new** | plot threads opened on entry; lifecycle and conditions in 1.11 |
| `next` | node id | **new** | unconditional continuation (structural edge for the validator) |
| `if` (alongside `next`) | cond | **new** | conditional fall-through; false = fall through to choices; accepts all 4 levels |
| `choices_from` | path | **new** | merge `choices:` from a `story/_` file (1.8); the copies ride as `menu: true` and hide their target once visited (1.2 note) |
| `push` | bool | **new** | the file's own `choices:` ride every node until picked or gated out (1.12) |
| `storylets` | list | **new** | pool of storylet ids this node surfaces (1.10) |
| `storylet` | map | **new** | makes the node storylet content: `when`, `weight`, `label` (1.10) |
| `pace` `colour` `effect` `pov` `message-pov` `message-title` `background` `weather` `image` `music` | | keep | unchanged |
| `atmosphere` `accent` | str | **new** | scene lighting: the page wash and the UI highlight colour (P16, 4.14) |
| `atmosphere-mood` `accent-mood` | str/num | **new** | strength term for the two dials (P16, 4.14) |
| `bars` | bool | **new** | cinematic letterbox bars while the node draws (P16, 4.14) |
| `after` | list | **new** | effects queued for `in:` turns later: `- in: 2 / effects: [...]` (P17, 4.15) |
| `presentation` | str | **new** | `book` (default) or `textbox`: overrides `config.yaml`'s `presentation:` while this node is the live draw (4.21); a reader who has chosen a presentation in Settings outranks it (4.32) |
| `transition` | str | **new** | entrance style for this node's draw: `rise` (default), `fade`, `drop`, `zoom` or `none` (4.29) |

Unknown node or choice keys are a **build error** (`unknown_keys`), not silently ignored.

`revisit` defaults to **false**: a story-authored choice whose target the
current path has already visited hides, so loops are opt-in. Nodes a
walkthrough enters twice - shared rooms, tunnel halls, hub pages a back-edge
returns to - declare `revisit: true` explicitly. The shared menu is exempt
from the target's flag: choices copied by `choices_from` ride as
`menu: true` and hide as soon as their target has been read, so the demo
index never re-offers a finished page even when that page keeps a declared
loop for its own lesson. `duplicate_choices` follows the same rule: a menu
copy pointing at the page it sits on can never show while that page is on
screen, so it does not count as a second route to it - an authored loop
beside it is the re-entry, not a rival button.

### 1.3 Choices

```yaml
choices:
    - label: Pay the toll
      to: gate-open
      if:
          - met_guard
          - gold >= 5
      effects:
          - gold -5
          - paid_toll
    - label: Ask about the road
      to: toll-keeper
      once: true
    - label: Force the gate
      to: gate-forced
      chance: 25
    - label: Bluff your way through
      to: gate-open
      if: bluffed >= 2
```

| Key | Type | Meaning |
|---|---|---|
| `label` | str | required, unique within the node (incl. merged `choices_from` and every inline block); formatted like prose (4.4) |
| `to` | node id | target; may be omitted when `return: true`, or on an inline choice to continue the node |
| `at` | anchor name | land partway into `to`'s node at `/anchor <name>` (1.6); requires `to` |
| `if` | cond | gate; 4 levels (1.4); false = choice hidden, or locked visible with `lock`'s reason (4.4) |
| `lock` | str | reason shown with the choice when its `if` fails and nothing else hides it (4.4); requires `if` |
| `effects` | list | effect grammar entries (1.5), applied at click, before the snapshot |
| `once` | bool | consumed after picking; recorded in `state.used` as `node:variant:index` |
| `chance` | int 0-100 | probability of being offered; validator warns if it is the node's only exit |
| `fallback` | bool | auto-picked when nothing else is visible |
| `call` | bool | push current node onto `call` stack before following `to:` (1.9) |
| `return` | bool | pop the call stack instead of navigating (early tunnel exit) |
| `timeout` | float seconds | frontmatter only: starts a countdown when the node's choices appear; on expiry this choice fires (4.5) |
| `timeoutTo` | node id | with `timeout`: expiry enters this node instead of taking the choice; cannot combine with `call`, `return`, `at` or `chance` other than 100 (4.5) |
| `then` | line-list | inline-only: the thread body a continue pick plays before the gather (1.3); a frontmatter `then` is `unknown_keys` |
| `heading` | str | a section header instead of a choice: the entry carries only this key and renders as non-clickable text above its group (4.19) |

`chance` is a pure offer predicate over the state blob - seeded rng, node id, choice index, visit number - so render and replay derive the same roll without writing to state; a failed roll hides the choice exactly like a false `if`. `fallback` choices render as ordinary buttons while any non-fallback choice is visible; when only fallbacks remain the node offers no buttons and the first fallback is taken on advance. `timeout`/`timeoutTo` are frontmatter-only - one `timeout` per part (`duplicate_timeout`), and an inline block that lists them is a build error.

#### Inline choices (mid-node)

A `/choices` ... `/endchoices` block in the body offers choices at that point in the
text instead of at the node's end:

```markdown
The guard dozes at his post.

/choices
- label: Slip past him
  effects:
    - sneaked_past
- label: Wake him
  to: caught
/endchoices

You hold your breath and move.
```

- Same choice grammar as frontmatter (label/to/at/if/lock/effects/once/chance/fallback/call/return);
  labels stay unique across the whole node. Frontmatter `choices:` remain the node's
  end-of-node offering and are unchanged. The two keys a block does not take are
  `timeout` and `timeoutTo` - clocks belong to the end-of-node offering (4.5);
  the one key a block adds is `then` (below), inline-only.
- **`to` omitted = continue:** effects apply, the rest of the node's lines reveal as if
  nothing happened (the small-effect case: stat pokes, a line of changed dialogue).
- **`then:` = thread (weave):** a continue choice may carry `then`, its thread body -
  a YAML block scalar (`|`) of lines lexed exactly like node text (markers, `/if`,
  braces, macros; 1.6-1.8):

  ```markdown
  /choices
  - label: Slip past him
    effects:
      - sneaked_past
    then: |
      You ease around the sleeping guard.
      /if sneaked_past
      The corridor lies quiet.
      /endif
  - label: Wake him
    to: caught
  /endchoices

  You hold your breath and move.
  ```

  The lines after `/endchoices` are the **gather**: they resume for everyone, once
  the thread (or nothing, for a choice without `then`) has played.
  - `then` needs a plain continue: combined with `to`, `return`, `call` or `at` it
    is a build error naming the `/choices` line - an exit has no gather to resume,
    and a landing cannot know which thread ran. `/anchor` inside a thread body is a
    build error for the same reason.
  - thread `fx` do not run at node entry (the entry walk skips `choices` tokens);
    they run at pick time (2.3), so state moves only when the thread is taken; pov
    colours for povs a thread names assign then too.
  - nested `/choices` inside a thread are allowed and take block positions in source
    order (the shared counter); they offer when the walk reaches them inside the
    thread, and their records append to the same step.
  - replay is unchanged (2.2): records stay `{b,c}` and the thread is found from the
    recorded choice; an empty visible set still passes through with no buttons and
    no thread.
- **`to` present = exit:** the remaining lines are never shown, live or on replay; the
  transition runs exactly like an end-of-node pick. `return: true` pops a tunnel early
  from mid-passage the same way.
- An empty visible set (every `if` false, every `chance` failed) passes through with no
  buttons: the rest of the node reveals. `fallback` inside a block behaves as at node end.
- Skip/auto-advance stop at a block with visible choices, like any branching point.
- One block fires per position per visit; `once:` consumes as usual (`state.used`).
- Replay: the pick is recorded per path step in `state.inline` (2.2), so Back, loads and
  shared links reproduce the exact branch taken; blocks add no path entries, and each
  pick still pushes its own history entry (Back undoes the pick, not the node).

#### Anchors (`at`)

`/anchor <name>` marks a line as a landing point; a choice with `at: <name>` and
`to: <node>` starts display at that line instead of the node's first. Entry is otherwise
a normal fresh entry - variant pick, node effects, `visits++` and entry-time line `fx`
all run in source order over the whole node (2.3 step 4), so state never depends on where
display starts; the pick records `at` into `state.anchors` for the entered step (2.2), so
replay and shared links land on the same line. Anchors are per node, unique within it,
and validated against the target's anchors (`anchor_unknown`, `anchor_duplicate`).

### 1.4 Conditions - four levels, one grammar

**Level 1 - the default; a list read top to bottom:**

```yaml
if:
    - met_guard
    - not in_hurry
    - gold >= 5
```

**Level 2 - entries are full expressions** (each entry parsed with the same grammar; simple terms are the degenerate case):

```yaml
if:
    - met_guard
    - gold >= 5 or bluffed >= 2
```

**Level 3 - structured groups; every line stays one atomic condition:**

```yaml
if:
    all:
        - met_guard
        - not in_hurry
    any:
        - gold >= 5
        - bluffed >= 2
    at_least 2:
        - sneaky >= 10
        - fast >= 8
        - charm >= 6
    at_most 1:
        - paid_toll
        - bluffed
    exactly 1:
        - rolled_high
        - rolled_low
```

Level 3 keys:

| Key | Meaning |
|---|---|
| `all:` | every entry true (desugars to `count(min=len, max=len)`) |
| `any:` | at least one true (`count(1, null)`) |
| `none:` | zero true (`count(0, 0)`) |
| `at_least N:` | >= N entries true (`count(N, null)`) |
| `at_most N:` | <= N entries true (`count(0, N)`) |
| `exactly N:` | exactly N entries true (`count(N, N)`) |
| `between N and M:` | N..M entries true (`count(N, M)`); replaces pairing `at_least N` with `at_most M` on the same list |

Rules:
- All groups in one map are **ANDed** together (`at_least 2` + `at_most 3` = "between 2 and 3")
- No nesting inside groups; deeper structure = level 4 string (validator error says so)
- `N`/`M` must satisfy `0 <= N <= M <= len(entries)` (`count_range` error); `exactly N` with `N > len` is caught as never-true by satisfiability
- Level 3 is **frontmatter-only**; `/if` and inline sites are single-line and take level 4

**Level 4 - one full expression**; the only form the single-line sites accept:

```yaml
if: (gold >= 5 or bluffed >= 2) and met_guard and not in_hurry
```

**Grammar (written once, used by all sites):**

```
expr     := or
or       := and ("or" and)*
and      := not ("and" not)*
not      := "not" not | primary
primary  := "(" expr ")" | comparison | truth | visited(id) | thread_done(id)
          | unlocked(id)
comparison := term (==|!=|>|>=|<|<=) term | term (has|hasnt) atom
term     := arith
arith    := mul (("+" | "-") mul)*
mul      := factor (("*" | "/") factor)*
factor   := number | string | name | "(" arith ")" | ("+" | "-") factor
          | visits(id) | count(name) | thread(id) | thread_done(id) | visited(id)
atom     := ident | string          # a list item (4.11), never a variable
truth    := name                  # bare name = non-zero / non-empty / true
```

- **Arithmetic (P18)** sits inside a comparison's terms: `+`/`-` bind looser than
  `*`/`/`, both associate left, and `(...)` groups (`(gold + 5) * 2 >= 20`).
  Operands are numbers, names, `visits()`/`count()`/`thread()` terms and other
  groups. A string literal never appears in arithmetic and a literal `0` divisor
  fails the parse - both land as `bad` nodes under `condition_syntax`. A `-`
  between a name and a number needs the space: `gold - 5` is subtraction while
  `gold-5` is one hyphenated name. A `(` whose matching `)` is followed by a
  comparison operator opens an arithmetic group; anywhere else it opens a
  boolean group as before. A bare arithmetic term (`if: gold + 5`) still needs
  its comparison, like any other non-name primary
- `visited(id)` desugars to `visits(id) >= 1`; `visits(id)` is a number term
- `unlocked(id)` stands alone like `thread_done(id)` and reads the persistent
  content gate that an `unlock <id>` effect grants when `config.yaml`
  `unlocks:` declares the id (4.3); the id is never a variable name, so no
  var check sees it - `unlocked_unknown` owns undeclared ids
  (P11 fixes the desugar: the old parser demanded a second comparison after
  the already-desugared node, so a bare `visited(id)` failed as
  `condition_syntax` despite the grammar; it now parses wherever `primary`
  allows)
- `thread(id)` is a number term - the beat count, `0` when never opened
  (1.11); a bare `thread(id)` desugars to presence (the `thread_open` op:
  true once opened and still true when done), and `thread_done(id)` is a
  boolean term. `thread` is not a keyword: a bare `thread` name stays an
  ordinary var read, only `thread(` is the call form
- `name has atom` / `name hasnt atom` test membership in a list (4.11). The atom
  side is never a variable, so `pack has sword` means the literal item `sword`;
  an unset or non-list name holds nothing, so `has` is false and `hasnt` true.
  `has`/`hasnt` join `and`/`or`/`not` as keywords, so no var may carry one of
  those names
- `count(name)` is a number term: how many items the list holds (`0` when
  unset), so `count(pack) >= 2` compares like any other number
- `if:` accepts string | list (AND) | level-3 map at **every** frontmatter site (`choices[].if`, node `next`+`if`); line/brace sites accept level 4 strings only

### 1.5 Effects - one grammar, three spellings

```
paid_toll            # set true
clear paid_toll      # delete
gold = 10            # assign (number, bool, string)
gold -5 / gold +1    # delta
gold += 5            # assign an expression: sugar for gold = gold + 5
gold -= toll         # the same with - * / : score = gold * 2 + 1, hp /= 2
player = "Ash"       # string assign
roll sneaky 1d20     # seeded RNG write (dice: NdM with optional +/- K)
trust %+ 10 / trust %- 5   # fairmath: delta clamped into 0..100 (4.10)
pack + rope / pack - rope  # list: append / remove one atom (4.11)
pack = [rope, lantern]     # list: assign a literal (items are atoms)
unlock gallery_gate  # grants whichever registry declares the id (4.3)
thread mystery        # open a plot thread (1.11)
thread mystery +2     # advance it by two beats
thread mystery done   # complete it (terminal)
```

| Site | Spelling |
|---|---|
| Node frontmatter | `sets:` / `clear:` / `vars:` / `threads:` (structured YAML; desugars to the same EffectIR) |
| Node frontmatter, delayed | `after:` - a list of `- in: N` + `effects:`; queued when the node is entered (4.15) |
| Choice / anywhere in a list | `effects:` - one entry per line, grammar above |
| Text line | `/set gold -5`, `/clear paid_toll`, `/roll sneaky 1d20`, `/set trust %+ 10`, `/set pack + rope`, `/set score += gold * 2` |
| Text line, delayed | `/after 3 gold -5`, `/after 1 clear paid_toll`, `/after clear` (4.15) |

Assignment vs delta is never encoded as string punctuation (`"+n"` and `"%+n"` at node level are YAML sugar that desugar to `add` and `fair`; the choice/line spellings are always explicit).

A sign before a number is a delta, a sign before an atom is a list append or
remove: the two never match the same regex, so `pack + 5` stays the numeric
delta (and `list_types` rejects it on a list, 4.11) while `pack + rope` is the
list op.

**Expressions (P18, 4.16):** the right side of `=` and every compound
assignment (`+=`, `-=`, `*=`, `/=`) takes an arithmetic expression over names
and numbers - the 1.4 grammar's `arith` level, so `score = gold * 2 + 1` and
`gold += toll` work wherever an effect does. `name += expr` desugars to
`name = name + expr` (one `assign` whose value reads the target's old value),
and a right side with no operator keeps today's literal spelling exactly, so
`player = "Ash"` and `gold = 10` never became expressions. Frontmatter `vars:`
stays literal - its quoted strings are values, not code - and the legacy
`gold +5` delta stays digits-only; a value that parses as arithmetic but names
nothing the story writes fails `unknown_names`, and a literal used where a
number is needed later fails `expression`.

### 1.6 Text markup

**Line-only markers** (entire line): all current (`/pace`, `/colour`, `/background`, `/pov`, `/message*`, `/message-title`, `/pause`, `/focus`, `/effect reset`, `/weather`, `/sfx`, `/if` `/else` `/endif`) plus:

| Marker | Meaning |
|---|---|
| `/set <effect>` | apply one effect mid-prose (1.5) |
| `/clear <name>` | remove a var/flag |
| `/roll <var> <dice>` | seeded roll into a var |
| `/input <var>` | P3: inline text entry written to a string var (length-capped) |
| `/show <name>[@<pos>]` | P4: reveal a sprite in the `left`/`center`/`right` slot (4.7) |
| `/expr <name>[@<expr>]` | P4: change a sprite's expression, or back to its default face (4.7) |
| `/hide <name>` / `/hide all` | P4: take one sprite, or the whole stage, off screen (4.7) |
| `/move [left\|right\|off]` | P15: entry style for every `/show` that follows (4.13) |
| `/flip <name>` | P15: mirror a sprite; `config.yaml` `flip:` picks the verb (4.13) |
| `/shake [px]` | P15: shake the screen once; `shakeScale` sets the default (4.13) |
| `/flash [colour]` | P15: full-screen flash that fades over `fadeDuration` (4.13) |
| `/background <colour> [fade\|cut]` | P15: the background marker's transition word, `cut` is instant (4.13) |
| `/atmosphere <colour>` | P16: a lighting wash over the story; clear words take it off (4.14) |
| `/atmosphere-mood <term>` | P16: the wash's strength, a stat term scaled 0-1 (4.14) |
| `/accent <colour>` | P16: retint the UI highlight and the sprites' glow (4.14) |
| `/accent-mood <term>` | P16: the accent's strength, same term grammar (4.14) |
| `/bars [on\|off]` | P16: cinematic letterbox bars over the page (4.14) |
| `/after <n> <effect>` | P17: queue one effect to apply `<n>` turns later (4.15) |
| `/after clear` | P17: wipe every effect still queued (4.15) |
| `/voice <file>` / `/voice none` | P4: set the typewriter blip for the lines that follow (4.8) |
| `/letter <text>` | a line of a letter; consecutive lines share one paper sheet (4.23) |
| `/handwriting <text>` | a line of a handwritten note; consecutive lines share one sheet (4.23) |
| `/note <text>` | a sticky note in the flow; consecutive lines share one card (4.26) |
| `/aside <text>` | an out-of-character aside; consecutive lines share one block (4.26) |
| `/journal <text>` | files the line into the reader's journal panel; draws nothing (4.26) |
| `/ambience <file>` / `/ambience none` | loop `site/audio/<file>` as a sound bed under the music until changed or cleared (4.24) |
| `/anchor <name>` | landing point for a choice's `at` (1.3); unique per node, invisible |
| `/recap [n]` | push the last `n` messages of the saved thread back on screen, default 2 (4.39) |
| `/day <label>` | centered day divider between messages (4.39) |
| `/time <label>` | centered time stamp between messages (4.39) |
| `/read` | flip your messages on screen from Delivered to Read (4.39) |
| `/edit <text>` | replace the nearest sent message's text, tagged `(edited)` (4.39) |
| `/delete [text]` | tombstone the nearest message; no text is the fixed chrome line (4.39) |
| `/react [<name>]<emoji>` | reaction chip on the nearest sent message (4.39) |
| `/reply [<anchor>]` | make the nearest message a reply quoting the named message (4.39) |
| `/target <anchor>` | point later events at that anchored message instead of the nearest (4.39) |
| `/message-deleted <name> [text]` | draw a tombstone bubble directly, with no message above it (4.39) |
| `/choices` ... `/endchoices` | inline choice block (1.3); YAML choice list between the markers, with an optional `then` thread per continue choice |
| `[...]` | echo the choice-response in brackets (4.4); only as the whole line - anywhere else it is literal text |

**Inline / brace rules** (single rule: `{` + bare name = variable; anything else = block):

```markdown
You have {gold} coins.                            # substitution (strings too)
{score >= 10: You feel rich.|You count twice.}    # inline conditional (level 4 cond)
{first visit.|second visit.|again.}               # sequence keyed off visits(id)
{&He nods.|She shrugs.}                          # cycle every visit
{~A cat.|A crow.|A rat.}                         # shuffle, no repeat until exhausted
```

- `// comment` at line start: stripped at build, never reaches `story.json`; `// lint: ignore <check>: <reason>` carries a payload read before the strip (4.1)
- Unknown markers remain a build error (`unknown_markers`), now checked on macro-expanded text

**Branch shape for `if`/`alt`** (both token kinds store the same thing): a branch is an *array of line-entries*, i.e. exactly the shape of `lines` (each entry = one lexed line's token list). Two modes:

- **block mode** - the line's sole token is an `if` built from `/if` ... `/else` ... `/endif`; `then`/`else` hold the lines between the markers (an `alt` never occurs here).
- **inline mode** - the `{...}` brace appears mid-line and matches the shape below. Inline `if` is `{cond: then|else}` (a colon before the first pipe; no colon-before-pipe = not an if site): first pipe branch = one entry in `then`, second pipe branch = one entry in `else` (no second pipe = empty `else`; more than two pipes is `condition_syntax`). Inline `alt` (`{a|b}`, `{&a|b}`, `{~a|b}`): every pipe branch is one entry in `branches`. Braces matching no shape stay literal text.

### 1.7 Visibility rule for `/if`

Effects inside conditional lines execute in source order during entry (state evolves as the walk proceeds). Display visibility is evaluated against the post-entry state. Divergence is possible only when an `/if` (block or inline) depends on a var that a line effect *further down the same walk* mutates: the entry walk decides the branch where it stands, display decides again from the state entry left behind, so the branch whose `fx` ran and the branch that draws can disagree. One exemption is sound: an `/if` whose branches can draw nothing (fx-only, the lazy-init idiom `/if not x /set x = 0 /endif`) never warns - display picks a branch nobody sees and entry's pick already settled the state. Otherwise documented, accepted (rare); `line_effect_divergence` (4.1) warns on it, conservatively - a static read cannot know which conditional `fx` actually run, and the walk domains are separate (node entry pairs only with node-entry `fx`; an inline choice's `then` block pairs only with its own, since a choice gate never runs mid-walk).

### 1.8 Macros and includes

```markdown
story/_shared/omen.md          # no params = plain include
A crow watches from the wall.

story/_macros/greet.md
---
params: [who]
---
/pov {who} Well met, {who}.
```

```markdown
# in any node body
The gate swings open.
{{_shared/omen}}
{{_macros/greet Alice}}
```

- Paths are relative to `story/`, minus `.md`; `_` prefix required (subdirs are otherwise variants)
- `params:` binds positional args (`{{_macros/greet Lady Alice}}` - quoted string args supported); `{who}` substitutes during expansion
- **Compile-time expansion** before validation, so reachability/`unknown_markers`/condition checks see real text
- **File shapes:** a macro file may carry frontmatter with `params: [names]`, then its body; an include's frontmatter is ignored entirely and only its body splices in
- **Substitution:** each declared param substitutes `{name}` everywhere in the macro body (prose and markers); calling with the wrong number of arguments is a `macro_params` error; a `{name}` that is not a declared param stays literal and lexes as a variable
- **Comments:** `//` at line start (indentation allowed) strips the whole line; applied after expansion (macro bodies may carry comments) and before lexing, so it never reaches `story.json`
- Recursion: depth limit 16 + cycle check (`macro_recursion` error); a `{{...}}` path that is missing or not `_`-prefixed is an `include_missing` error
- Diagnostics carry the origin chain: `story/_macros/greet.md:4 (via story/include-test.md:15): unknown marker /pv`
- `choices_from: _shared/menu` merges a file's frontmatter `choices:` (body includes cannot reach frontmatter; this is the shared-menu mechanism)
- Merge semantics: only the file's `choices:` list is merged (its other frontmatter keys are ignored); the node's own choices come first and the merged choices follow; the merged file may itself carry `choices_from`, which chains with a cycle check; a missing file, a file with no `choices:`, or duplicate labels across the merged whole are build errors (P2's `choices_from_clash` will name the last one)

### 1.9 Tunnels

**Rule: `end: true` means "this segment ends here." The call site is the only opt-in; the finish needs no marker.**

```yaml
# corridor.md
choices:
    - label: Submit to the search
      to: search
      call: true              # push corridor
```

```yaml
# search.md
---
end: true
---
He finds nothing.
```

- Flow: click -> push -> sub-scene runs normally (edges, `next`, effects, choices) -> terminator text reveals -> advance (or `autoAdvance`) performs the pop -> caller's choices offer again
- **Push:** `call: true` requires `to:`; the stack record is `{id, variant}` - the caller's id and its picked variant at push time; the sub-node then enters fresh (front matter, variant pick, visits all run)
- **Pop:** on an `end:` node with a non-empty call stack, advance pops instead of offering restart; the caller is appended to the path as a *resume step* (`state.resume[i] = true`) that renders **its choices only** - no text, no effects, no variant re-pick, no visit increment, no rng draws (the transcript keeps the tunnel content above it)
- **Early exit:** choice-level `return: true` (a reader decision, not bookkeeping); it runs its own `effects` first, then pops one level; with `to:` the pop is followed by a fresh entry into `to:`, without it the caller resumes as a resume step; an empty stack means no navigation (`orphan_return` warns at build). `call: true` and `return: true` cannot share a choice
- **Resume rule:** a return transition does not re-apply the caller's effects and does not re-pick its variant (only fresh-entry transitions do); `gold +1` on the caller cannot double-fire
- **State:** `call` is a stack of `{id, variant}` records in the state blob; `resume` is a boolean array parallel to `path`; shared links and saves replay resume steps by popping (`computeStepStates`)
- **Nested tunnels:** pop one level per terminator; `call` is a stack in the state blob
- **Gallery:** an `end:` node records a finishing only when the stack was empty
- **Rendering intent:** tunnel content appends to the log transcript-style; after the pop, the caller's choices render at the bottom (refine in P2; no DOM snapshotting)
- **Validator:** every `call` target must reach an `end:` or a `return` choice on all paths (tunnel-never-pops = trap; a `return` pops the same way); `return` choice in a node no `call` targets = warning; `end:` with `next:`/choices = error (extends `continuing_ends`)

**Reuse matrix:**

| Need | Mechanism |
|---|---|
| Shared paragraph or choice list | `{{macro}}` / `choices_from` (compile-time, no flow) |
| Shared scene, return target always the same | hub-and-spoke node + plain edges (zero features) |
| Shared scene, return to whoever called | tunnel |
| Parameterized scene | choice `effects:` sets vars, then `call:`; vars are the arguments |
| Return values | deferred; vars cover it |

### 1.10 Storylets

Content that offers itself instead of being hand-wired: a node carrying a
`storylet:` block is storylet content, and a node listing ids in `storylets:`
is a pool that surfaces them.

```yaml
# storylet-guard.md - the offer travels with the content
---
title: The side gate
storylet:
    when: gold >= 5
    weight: 30
    label: Bribe the guard
next: storylet-hub
---

# storylet-hub.md - the pool decides what this node offers
---
revisit: true
storylets: [storylet-vendor, storylet-guard, storylet-sky]
---
```

- `storylet.when` - condition, all 4 levels (1.4); omitted = always offered.
  False hides the generated choice exactly like a choice `if`
- `storylet.weight` - integer, default 10; available storylets sort
  descending, ties keep pool order. Static: the compiler sorts at build time,
  urgency never reorders at runtime
- `storylet.label` - the generated choice's text; defaults to the target's
  `title:`
- Unknown keys inside the block are `unknown_keys` errors like every other
  frontmatter key; a non-int `weight` or non-list `storylets:` is a build
  error at load
- **Expansion is compile-time:** after every file loads, each pool appends one
  generated choice per entry (`label`, `to`, `if: when`, `once: true`) at the
  FRONT of the node's choice list - above authored and `choices_from` choices,
  so urgency sits at the top and the shared menu stays at the bottom.
  `story.json`, the renderer and the simulator see ordinary choices: saves,
  replay, `?debug`, `--dot` and `--sim` need no storylet awareness
- **Once by construction:** generated choices are `once: true`, recorded in
  `state.used` under the generated index; a consumed storylet never re-offers
  (Back restores the older snapshot, like any `once`). A node's pool is the
  union of its variants' `storylets:` lists in file order; a target's block is
  the first declaration across its variants
- Checks: `invalid_links` also reports pool entries pointing at missing
  nodes; `storylet_pool` (error) pools a node that exists but carries no
  `storylet:` block; `storylet_orphan` (warning) flags a `storylet:` node no
  pool lists. A generated label colliding with an existing choice label fails
  the build like any label clash (1.3)
- Demo: the render fixtures (`tests/render/fixtures.py`) pool
  `storylet-vendor.md` (gated on a stat), `storylet-guard.md` (weight 30,
  flips the flag and the stat) and `storylet-sky.md` (weight 50, gated on
  the flag); the hub and its menu entry went in 4.38's further cuts

### 1.11 Plot threads

A plot thread is a named narrative arc with a lifecycle: it opens, takes
beats, and completes. Threads are their own state domain - not vars - so an
arc groups, counts and terminates as a unit ("three clues, then the case
closes") instead of scattered flags the story has to police by hand.

| Site | Spelling |
|---|---|
| Node frontmatter | `threads: [mystery]` - open on entry (1.2) |
| Choice / effects list | `thread mystery` (open), `thread mystery +2` (advance), `thread mystery done` (complete) |
| Text line | `/set thread mystery +1` (1.5's grammar, as always) |

**Lifecycle** (state 2.2: `"threads": {"mystery": {"n": 3, "done": false}}`):

- absent -> `thread x` (or `threads: [x]`) creates `{n: 0, done: false}`;
  open is idempotent and never resets a live thread
- `thread x +n` (integer `n >= 1`) auto-opens when absent and adds `n`
  beats; `thread x -n` does not parse, so it fails at the effect site like
  any malformed effect
- `thread x done` creates when absent and marks done, beats unchanged.
  Done is terminal: later beats and opens are no-ops, so a completed arc
  cannot drift
- a missing key reads as beats 0 / not done / not opened; `sanitizeState`
  drops malformed entries; old links default to `{}` (additive, like
  `inline`)

**Conditions** (1.4): `thread(id)` in a comparison reads the beat count -
`thread(mystery) >= 3`; bare, it desugars to presence - `if: thread(mystery)`
(and `not thread(mystery)` is "never started"); `thread_done(id)` tests
resolution. The three AST ops (`thread`, `thread_open`, `thread_done`) carry
`id` like `visits`, so the var-domain read collectors skip them by
construction; the three effect ops (`thread_open`, `thread_beat` with `val`,
`thread_done`) carry `name`, and the var-domain write collectors
(`_effect_writes`, `_part_writes`, `_set_sites`) skip those ops explicitly -
thread writes feed a parallel thread-writes set instead. A var and a thread
may share a name; the domains never meet.

**Where effects run** (2.3): nowhere new. `threads:` desugars to
`thread_open` entries in the node's frontmatter effects, so entry opens run
with step 4, choice beats run with step 2, and `/set thread ...` or a
`then` body's fx run in their existing walks. Threads live only in the
state blob, so replay, Back, jump-to-step and share links reproduce them
like every other writer.

**Checks** (4.1): no new checks, still 66. `unknown_names` flags a
`thread(x)` / `thread_done(x)` read nothing opens, beats or completes;
`set_but_never_read` flags a thread written and never read;
`satisfiability` bails on any condition mentioning a thread read (treated
as satisfiable), so `not thread(x)` is never reported never-true and
losing a never-true verdict on a mixed cond is accepted. The shared walk
under it does read the runtime domains though: `unlocked(id)` and every
thread read are searched as free gates rather than assumed, which is what
keeps a flag written only behind a negated gate settable. That half has
no bail of its own - `_settable_names` decides whether a name can become
true at all, and a name it drops reads never-true at every `if:` naming
it.

**Tracker panel:** the reader-visible list of open and done threads ships as
its own wave, 4.17; P11 is the state and the gates over it.

**Demo:** `story/thread-test.md` -> `story/thread-after.md`: a
presence-gated choice (`if: not thread(mystery)`), beats chained behind
`thread(mystery) >= n` gates, a completion gate into the second node, and
frontmatter `threads: [epilogue]` on the second node; a line gated on bare
`visited(thread-test)` exercises the 1.4 parse fix. Menu entry + README
section.

### 1.12 Forward pushing choices

A choice can be defined once and ride along: while its gate passes it is
appended to every node's choice list, even nodes that never mention it,
and it stops riding when it is picked or invalidated. This is the carried
action - the brass key that offers `Use the brass pass` on every page
until the door opens.

- **Declaration:** `push: true` in the frontmatter of any file that
  carries `choices:` - a shared `story/_` file (the natural home) or a
  node itself. Only the file's own `choices:` list pushes; choices it
  merges in through `choices_from` stay local to it (1.8)
- **Expansion is compile-time**, like storylets (1.10): after every file
  loads, each origin's choices are appended to every node's choice list,
  skipping the origin node itself (its copies are already there, marked)
  and skipping `end:` terminators and nodes falling through an
  unconditional `next:` - those never stop for choices. Position: after
  the node's authored choices and before the `choices_from` menu, so the
  shared menu keeps its place at the bottom; the full order is storylets
  at the front (1.10), authored, pushed, menu
- **A pushed choice is an ordinary choice** carrying one extra field:
  every copy holds `push: "<origin>#<i>"`, the origin path minus `.md`
  and the index within its list. `story.json`, the renderer, saves,
  replay, `?debug`, `--dot` and `--sim` see choices; only the consumed
  key changes
- **Until picked:** `once` defaults to **true** for pushed choices (an
  author may set `once: false`). Consumption records the `push:` marker
  itself in `state.used` - one global key on both the JS runtime and the
  Python simulator, which prefer it over `usedKey(node, variant, index)`
  whenever a choice carries it - so picking it on any node hides it on
  every node, origin included, and Back restores it like any `once`
- **Until invalidated:** the gate is an ordinary `if` (all 4 levels,
  1.4); false hides the copy on that node exactly like any conditional
  choice, `lock` and its reason included (4.4). "Gone once taken" needs
  nothing extra - the default `once` is that half; "gone when some flag
  flips" is the author writing that flag into the gate
- **Checks:** the merge family covers pushes - `choices_from_clash`
  (extended again) reports a pushed label colliding with any label on any
  node (frontmatter, `choices_from`, inline blocks, storylet-generated),
  and a `push:` file carrying no `choices:` fails the build like an empty
  `choices_from` target. `push` must be a bool, a load error otherwise,
  the way `storylets` types. No new registry entries: 75 stays
- **Not pushed:** inline `/choices` blocks (a push rides node choice
  lists only), `menu:` copies and their target-hiding (1.2), and tunnel
  pops, which resume a caller instead of offering a list
- **Demo:** `story/_shared/pushes.md` (`push: true`) carries two choices:
  one gated on a flag `story/push-test.md` raises on entry (it sits on
  that page and every page after, and vanishes everywhere the moment it
  is taken), one whose gate `story/push-2.md` flips off through an
  authored choice without the pushed one ever being picked (invalidated);
  `story/push-gate.md` receives the pick and reads as spent. Hub: "How do
  I push a choice onto every page" under Structure and data. README: a
  `## Forward pushing choices` section under 20 non-empty lines

## 2. Artifact and runtime

### 2.1 `story.json` v2

```json
{
  "version": 2,
  "nodes": {
    "gate": {
      "start": false, "end": false, "revisit": true,
      "title": "The Gate", "chapter": null,
      "next": "shop", "nextIf": {"op": "truth", "name": "has_key"},
      "variants": [{
        "lines": [
          [{"t": "lit", "v": "The guard blocks the road."}],
          [{"t": "mk", "k": "pov", "v": "alice"}, {"t": "lit", "v": "You again?"}],
          [{"t": "fx", "op": "roll", "var": "sneaky", "dice": [1, 20, 0]}],
          [{"t": "lit", "v": "You scored "}, {"t": "var", "name": "sneaky"}, {"t": "lit", "v": "."}],
          [{"t": "if", "cond": {"op": "cmp", "lhs": "sneaky", "cmp": ">=", "rhs": 15},
            "then": [{"t": "lit", "v": "He waves you through."}],
            "else": [{"t": "lit", "v": "He shakes his head."}]}]
        ],
        "effects": [
          {"op": "set", "name": "met_alice"},
          {"op": "clear", "name": "guard_suspicious"},
          {"op": "assign", "name": "gold", "val": 10},
          {"op": "assign", "name": "score",
           "val": {"op": "math", "fn": "*", "lhs": "gold", "rhs": 2}},
          {"op": "add", "name": "trust_alice", "val": 1},
          {"op": "set", "name": "guard_left", "after": 3}
        ],
        "choices": [
          {"label": "Pay the toll", "to": "gate-open",
           "cond": {"op": "and", "args": [{"op": "truth", "name": "met_guard"},
                                          {"op": "cmp", "lhs": "gold", "cmp": ">=", "rhs": 5}]},
           "effects": [{"op": "add", "name": "gold", "val": -5},
                       {"op": "set", "name": "paid_toll"}],
           "once": false, "chance": 100, "fallback": false, "call": false, "return": false,
           "menu": false,
           "timeout": null, "timeoutTo": null}
        ]
      }]
    }
  },
  "ends": ["end"],
  "meta": {"endings": [{"id": "end", "title": "The End"}]}
}
```

Token types: `lit`, `mk` (marker record, incl. `anchor`), `var`, `input` (the `/input` prompt, 4.6), `echo` (a whole-line `[...]`, 4.4), `if`, `alt` (mode: `seq`|`cycle`|`shuffle`), `fx`, `choices` (inline block: the block's choice list, one entry at its text position; `/anchor` lines collapse to an `mk` token so `at` can resolve the line index).
Condition AST ops: `truth`, `not`, `and`, `or`, `cmp` (including the `has`/`hasnt` arms, 4.11), `visits`, `count` (`min`/`max`/`args`; `null` max = unbounded), `size` (the `count(name)` term, 4.11), `thread` (beat count), `thread_open` (presence), `thread_done` (1.11), `unlocked` (the persistent content gate, 4.3), `math` (an arithmetic term: `fn` one of `+ - * /` over `lhs`/`rhs`, P18/4.16 - constant subexpressions fold at build time, so `gold >= 5 + 5` carries `rhs: 10`).
Effect ops: `set`, `clear`, `assign`, `add`, `roll`, `fair`, `append`, `remove`, `unlock`, `thread_open`, `thread_beat` (`val`), `thread_done` (1.11), `later_clear` (wipes the queue, 4.15). An `assign`'s `val` is a literal or a `math` expression evaluated against the state when it applies (P18, 4.16). Any op may carry an extra `after: N` field: the effect is queued for `N` turns instead of applying now (4.15).
Choice keys gain `at` (anchor name or `null`), `timeout` (seconds or `null`) and
`timeoutTo` (node id or `null`); frontmatter and inline choices share one
shape, but only frontmatter choices carry `menu`, `timeout` and `timeoutTo` -
a clock is frontmatter-only (4.5) and `menu` only arrives through
`choices_from` (1.2).

### 2.2 State blob v2

```json
{
  "v": 2,
  "path": ["gate", "gate-open"],
  "variants": [0, 1],
  "vars": {"gold": 5, "player": "Ash", "paid_toll": true},
  "visits": {"gate": 1},
  "used": ["gate:0:1"],
  "rng": {"seed": 41771, "n": 3},
  "call": ["corridor"],
  "inline": [null, [{"b": 0, "c": 1}]],
  "picks": [null, 1],
  "anchors": [null, "gate-mid"],
  "threads": {"mystery": {"n": 3, "done": false}},
  "later": [{"n": 2, "fx": {"op": "set", "name": "guard_left"}}],
  "povColours": {"alice": "mediumpurple"}
}
```

- **Flags and vars are unified:** one `vars` map holding bool/number/string/list (a list is an array of string atoms, 4.11). `sets:` is sugar for `name = true`; `if: paid_toll` is a truthy check; `not` works on anything; one unknown-name check, one satisfiability domain
- `visits` auto-tracked (sequences, `visited()`, recap); `used` = once-only choices; `rng` = seeded (saves reproduce; Python sim and JS are diff-tested on one seed by `tests/test_parity.py`); `call` = tunnel stack
- `inline` is an array **parallel to `path`** (like `resume`): entry `i` lists the inline picks fired during step `i` in order (`null`/`[]` when none); each record is `{b, c}` = the block's position in the token stream and the chosen index within it - enough for replay to find the exact choice and its effects. A continue-flavor pick appends to the current step's list (no path entry); an exit-flavor pick also appends a path entry for its target, so its record sits on the step it left. Additive and default-empty: old links/saves without the field sanitize to all-`null` and replay as before
- `anchors` is an array **parallel to `path`** (like `resume`): entry `i` is the `/anchor` name step `i`'s display starts at (`null` = from the top); only a choice's `at:` sets it on the entry it leads to, every other entry clears it. State effects never depend on where display starts (2.3 step 4) - only the visible text does
- `picks` is an array **parallel to `path`** (like `resume`): entry `i` is the index of the choice that entered step `i`, within that node's variant (`null` for `start`, `advance`, pop, resume and inline-exit steps - an inline exit's response rides the record of the step it left). The choice-response echo reads it (4.4); `computeStepStates` derives it while replaying and prefers the recorded index (mapped into the visible list) over the first-choice-to-the-target guess, so a same-target choice echoes its real label on a shared link. Additive and default-empty: old links/saves without the field sanitize to all-`null` and replay falls back to that same first-choice guess, so they echo too; `v` stays 2
- Everything (URL, save slots, history step, Back, jump-to-step, share permalink) is **selecting a blob**; one code path; each inline pick pushes its own history entry like any choice, so the blob itself is the snapshot Back restores. A history entry also names the step it was drawn in, so clicking one selects `stepStates[i]` (4.4); from P12 it also carries its own state snapshot when the blob moved, so a same-step click lands on that exact line (4.4)
- `sanitizeState` validates every field; string values length-capped (URL bloat guard); a list var survives only when every entry is a string or a number (numbers become their text), anything else drops the var; `v` must equal 2 or the state is refused
- `later` (P17, 4.15) is the pending effect queue: an array of `{n, fx}` where `n` is the turns left and `fx` one effect. Additive and default-empty: a link or save without it sanitizes to `[]` and replays as before, and `sanitizeState` keeps only an integer `n >= 1` paired with a well-formed effect, so a hand-edited queue degrades to a shorter one instead of a broken run
- `unlocks` (4.3) is runtime-only: the grant an `unlock` effect writes into run state so `unlocked(id)` reads the same thing on both the Python simulator and the browser; `sanitizeState` never takes it from a blob - a shared link or save cannot hand over gates - it is rebuilt from the reader's own `meta.unlocks`, so it is absent from the serialized example above

### 2.3 Transition sequence

`applyTransition(state, action)` where action = choice click | implicit advance | inline pick | return | restart:

1. Consume the choice (`once` -> `used`; `chance` offer predicate from 1.3)
2. Apply choice `effects`
3. Flow: push (`call`) / pop (`return` / terminator) / append path / follow `next`. Every path append is a **turn** (4.15): the `later` queue ticks down once and every entry that reaches 0 applies there and then, in the order it was queued - before the fresh entry's own work
4. Fresh entry only: pick variant (stored index wins), apply node `effects`, walk lines applying visible `fx` in source order, `visits++`
5. Return/resume transitions **skip step 4's effects and variant pick** (the queue still ticks - the reader did enter a node)

**Inline picks** (mid-node): the record is appended to `state.inline[currentStep]` (2.2) and, for an exit-flavor pick, the target is appended to `path` like a normal choice; a continue-flavor pick changes no path entry. A pick carrying a `then` thread walks the thread body right after the choice's effects and before the record: `fx` apply in source order and pov colours assign, through the same walk as step 4 over the thread's lines only (entry never walked them). Render then either cuts the remaining lines (exit) or reveals them (continue) from the recorded position - a continue with a thread draws the thread in place first, then the gather resumes.

**Anchors:** a choice carrying `at:` sets `state.anchors` on the fresh entry it leads to (2.2); any other entry clears that step's anchor. The anchor only redirects display - entry effects and `visits` run the same either way.

Render receives the finished blob and draws it; it never writes to it.

### 2.4 Runtime responsibilities

**Does:** load `story.json` + `config.yaml`; own the state blob (URL sync incl. `pushState`/`replaceState`, 3 save slots, popstate, history snapshots, jump-to-step, line-level rollback); run the transition function; render token streams through the existing visual machinery under the active presentation mode (4.21); input (advance/reveal, click-to-advance, 1-9 hotkeys, arrow-key choice browsing (4.28), auto-advance, timed choices, panels, toolbar).

**Stops doing:** parsing any syntax - no marker regexes, no condition regexes, no `{}` logic, no frontmatter awareness.

**Unchanged surface:** config.yaml `theme:` block, toolbar/panels/settings UI, weather canvas, audio pipeline (music crossfade, sfx, volume), POV headers/boxes, message bubbles, title screen, reduced-motion/high-contrast handling, `ResizeObserver` toolbar height.

### 2.5 `story.json` JSON Schema

`schema/story.schema.json` is the machine-readable half of 2.1: a JSON
Schema (draft 2020-12) describing every key the emitter can write -
root, node, variant, token (one arm per `t`), condition (one arm per
`op`), effect (one arm per `op`), frontmatter and inline choices,
`meta`, `i18n`. It is strict exactly where the compiler is closed:
`unevaluatedProperties: false` on every structural object and const
discriminators on `t`, `op`, `mode`, `fn` and the comparison
operators, so a key or op the runtime does not know fails validation
instead of silently rendering as nothing.

The schema validates the artifact, not the story, so it sits outside
the 75-check registry (4.1) - those own markdown-level problems - and
the generator stays stage-5 serialization only (3.1): nothing in the
build imports the schema. Verification is `tests/test_schema.py`: it
checks the schema is itself a valid schema, that the built
`site/story.json` validates against it, and that mutated artifacts (a
wrong `version`, an unknown token `t`) are rejected, so both halves of
the contract have teeth. `jsonschema` is the one dependency it adds
(requirements.txt). The prose side of the same contract is
`docs/ir.md` (3.2): every IR field and the `story.json` key it emits
as.

## 3. Parser and IR

### 3.1 Pipeline

```
story/*.md
  -> 1. load + YAML frontmatter (file:line spans kept)
  -> 2. lex body lines into tokens        <- the one marker grammar
  -> 3. build typed IR (dataclasses)
  -> 4. validate IR                       <- all checks live here
  -> 5. emit story.json                   <- serialization only
  optional: --sim N | --dot | --report | --watch | --github | --translations | --check-translations
```

Code layout mirrors the stages: `tools/generate_story.py` is the thin entry (argv, check registry,
runner); `tools/compiler/` holds one module per stage or concept - `patterns`, `conditions`,
`effects`, `frontmatter`, `lexer`, `expand`, `ir`, `load`, `checks`, `emit`, `report`, `tools`
(graph/HTML/watch outputs for the 4.2 analysis tools), `translate` (message extract, `.po`
parse and the translation check, 4.9).

The split is by what ships: `tools/` holds the whole Python toolchain (entry, compiler,
simulator, player, LSP, screenshots) and never deploys; `site/` is the Pages root, served
verbatim, so no `.py` or `__pycache__` can reach a deployed copy. `site/story.json` and the
4.2 artefacts (`story.dot`, `story.mmd`, `report.html`, `graph.html`) are build output
regenerated beside it, never committed.

### 3.2 IR sketch

```
NodeIR    : id, flags(start/end/revisit), title, chapter, next(+cond),
            choices_from, storylet(when,weight,label)|None, effects[EffectIR],
            presentation, variants[VariantIR]
VariantIR : lines[list[TokenIR]], choices[ChoiceIR], effects[EffectIR],
            storylets[ids]        # the pool this variant declares (1.10)
TokenIR   : Lit | Var | Marker(k,v) | If(cond, then, else) | Alt(mode, branches) | Fx(op,...)
           | Choices(block[ChoiceIR], pos)     # inline block at its text position (1.3)
           # Marker carries `anchor` (k="anchor"); then/else/branches = arrays of
           # line-entries (same shape as lines); see 1.6
ChoiceIR  : label, to(+at), cond(CondAST|None), effects, once, chance, fallback, call, return
           # `at` = anchor name or null; `to` null + no return = continue-flavor inline
           # `then` (inline-only) = thread body, a line-list shaped like VariantIR.lines (1.3)
CondAST   : Truth | Not | And/Or(args) | Cmp(lhs,cmp,rhs) | Visits(id) | Count(min,max,args)
           | Thread(id) | ThreadOpen(id) | ThreadDone(id)     # plot threads (1.11)
EffectIR  : Set | Clear | Assign | Add | Roll | Fair | Append | Remove | Unlock
           | ThreadOpen | ThreadBeat(val) | ThreadDone
```

Pools expand into generated `ChoiceIR` at the end of load (1.10): storylet
choices prepend the variant's list, weight-sorted, `once: true`.

Every IR node carries `(file, line)`. Expanded lines also carry the file they
came from and the `{{...}}` line that pulled them in, so a diagnostic can name
both ends of a macro chain (1.8).

The sketch above is deliberately compressed; `docs/ir.md` is the
field-by-field reference - every dataclass with its types and defaults,
the token/condition/effect shapes as JSON, and the `story.json` key each
field emits as (2.1, 2.5).

### 3.3 Diagnostics

- Format: `story/gate.md:14: message` - the file and line the bad thing sat
  in, then what failed; a line that arrived through a macro keeps the chain
  (`story/_macros/greet.md:4 (via story/include-test.md:15): cannot parse effect ...`),
  and a frontmatter error that cannot pin a line says
  `story/gate.md: frontmatter line 4, column 4: ...`. A check reports the
  same shape when it knows the line - `conditional_blocks` names where the
  block went wrong (`story/gate.md:12: an /if is never closed with /endif`)
  and the marker checks name the line they fired on (4.1) - and a check that
  only knows which part names the part. Stage tags belong to the trace lines
  below, never to an error
- Stage flags: `-lex`, `-parse`, `-check` trace one stage of the build
  instead of v1's single `-DEBUG` trace - lines and tokens per part, parts
  assembled from their files (includes and storylets), every check as it
  runs - each line tagged with its stage; `-d`, `-debug` and `-DEBUG`
  still trace all three
- Argv: `--help` / `-h` prints the flag list and exits 0; any other
  unrecognised token fails before the build with `unknown flag: <token>`
  (or `unexpected argument:` for a bare word), so a typo never builds
  without its flag. The walk is sequential and consumes each value flag's
  argument as it goes, so stage flags and `--sim 200 --strict` still read
  clean; a missing value keeps its own per-flag message
- `--github`: emit `::error file=...,line=...::` annotations for PR inline display

## 4. Validation and tooling

### 4.1 Checks

All **44 existing checks migrate** to the IR (conditions are now ASTs, not regex hits). New checks:

| Check | Severity | Catches |
|---|---|---|
| `unknown_keys` | error | misspelled/unknown node and choice frontmatter keys |
| `condition_syntax` (extended) | error | unparseable conditions at all three sites; illegal level-3 nesting |
| `count_range` | error | `at_least N` etc. with `N` outside `0..len` |
| `unknown_names` | warning | flags/vars/`{vars}` in text that nothing sets, and `thread()`/`thread_done()` reads nothing opens or advances (replaces `unknown_flags`+`unknown_vars`; thread domain added in 1.11) |
| `set_but_never_read` | warning | names set but never tested or displayed, threads included |
| `line_effect_divergence` | warning | an `/if` reading a var that a later line `fx` in the same walk mutates, so entry and display can pick different branches (1.7) |
| `satisfiability` | error | never-true conditions: `a and not a`, `exactly N` > len, flags only set behind their own negation (memoised walk over the flag/var domain, with `unlocked()` reads searched as free gates, 4.3; `count` nodes are cheap predicates inside it) |
| `chance_only_exit` | warning | `chance` on the node's only visible exit |
| `tunnel_no_end` | error | `call` target with no path to `end:` or a `return` |
| `orphan_return` | warning | `return` choice in a node no `call` targets |
| `macro_recursion` | error | macro cycle / depth overflow |
| `include_missing` | error | `{{...}}` include/macro path missing or not `_`-prefixed |
| `macro_params` | error | macro called with the wrong number of arguments |
| `next_targets` | error | `next`/`next if` pointing at missing nodes (folded into `invalid_links`) |
| `contrast` | warning | authored `colour`/`background` pairs below WCAG AA ratio (computed from `named_colours` luminance) |
| `unlock_unknown` | error | `unlock <id>` effect ids not declared in `config.yaml` `achievements:` or `unlocks:` (4.3) |
| `unlocked_unknown` | error | `unlocked(id)` condition ids not declared in `config.yaml` `unlocks:` (4.3) |
| `anchor_unknown` | error | choice `at:` naming a `/anchor` the target node lacks, or `at:` without `to:` |
| `anchor_duplicate` | error | two `/anchor <name>` markers with the same name in one node |
| `missing_sprites` | error | `/show` or `/expr` naming a sprite with no file in `site/sprites/`, or a value that tries to leave the folder (4.7) |
| `choices_from_clash` (extended) | error | duplicate labels after merging, now across frontmatter, `choices_from`, and every inline block in the node |
| `juice_config` | error | `config.yaml` `flip` outside `mirror`/`scale`/`none`, or `shakeScale` that is not a number >= 0 (4.13) |
| `scene_values` | error | a bad atmosphere/accent mood term, a frontmatter scene colour outside the named/hex vocabulary, or a `bars:` that is not a bool (4.14) |
| `delayed_effects` | error | a `/after` or frontmatter `after:` delay of 0 turns, or an `in:` that is not an integer (4.15) |
| `expression` | error | a name used in arithmetic that the story writes as a string, a bool or a list, at a condition site or inside an effect's expression (4.16) |
| `prose_lint` | error | a repeated word ("many many") or a double space inside a prose line; marker, blank and comment lines are not prose |
| `message_events` | error | message events out of order: a bare `/message` with no draft to send, an indicator never sent, an `/edit`, `/edited` or `/react` on anything but a sent one, a `/delete` with nothing to delete, a `/reply` with nothing earlier to quote, a `/target` naming no message, a `/read` with nothing of yours on screen (4.39) |

The registry holds **77 checks** today - the generator prints each one as
`index/77` against that list, and the README's Checks line says the same.
Every per-wave count written elsewhere here (`64` at P7, `66` through P11)
is that wave's total, not today's.

Suppressions: `// lint: ignore <check>: <reason>` (a normal comment, so it
never reaches `story.json`) silences that check on the comment's own line
and the line below it, in that file - put it on the first body line to
cover a node-level hit (which reports at the body's start), or directly
above a line-level hit like contrast. The check name must be a registry
name and the reason is mandatory; anything else is a build error naming
the comment's file and line. A suppressed hit is gone everywhere the hit
would have shown: the listing, `--github`, `--diagnostics` and `--graph`'s
badges, and the check's own pass/fail counts what is left, so silencing
every hit of a check turns its warning off. `--report` gains a
Suppressions table - file, line, check, reason and whether it still
fires - so a suppression that stopped matching is visible instead of
silently wrong.

Weave (`then`, 1.3) adds no checks: its violations fail at lex time. A
frontmatter `then` reports under `unknown_keys`; `then` with `to`/`return`/
`call`/`at`, an `/anchor` inside a thread, or a malformed thread line are
build errors naming the `/choices` line, and an unbalanced `/if` or nested
`/choices` in a thread reports under `conditional_blocks` like anywhere else.

Plot threads (1.11) add no checks either: `unknown_names` and
`set_but_never_read` grow a thread domain, `satisfiability` frees any
condition mentioning a thread read, and the var-domain collectors skip
thread ops by construction; the total stays 66.

The accepted warning baseline for the repo story is exactly four warnings
(`contrast`, `invalid_links`, `escapable_looping_nodes`,
`line_effect_divergence` - 7 lists the causes); `tests/test_baseline.py`
locks the set, and a fifth warning means a story change moved the baseline
along with the README.

A check's detail line prints the first eight names it reports, sorted and
deduplicated, then `... and N more` over that same set. The count runs over
names rather than raw hits because some checks report paths: a loop check
returns whole cycles, so one part sitting in thousands of them would claim
thousands of extra problems in a story that has none.

Marker and metadata checks report located messages rather than parts - one
`story/<file>.md:<line>: <problem>` per hit, carrying the `(via ...)` origin
chain when the line was spliced in from a macro (1.8), the shape `contrast`,
`scene_values` and `juice_config` already use. The detail line prints those
messages as the names, and `--github` annotates the exact line instead of
the node's first line.

The two loop checks share one walk. `looping_nodes` searches every path
from every start node for a cycle, trims each hit to the first repeat and
rotates it to its smallest spelling so every entry point of the same loop
collapses to one form, then keeps the first of each form; the escapable
and inescapable checks filter that same list, so the walk is memoised on
the parts dict the way `_nodes_reaching_end` already is, and the canonical
forms are compared through a set - a dense menu yields tens of thousands of
cycles over a handful of parts, and a list membership there cost more than
the whole rest of the build. The walk stops after 50 000 steps so a dense
graph cannot hang the build; the cap bounds the work rather than the
answer, so only a part the walk reached before it can be reported.

`abnormal_paths` walks the same way - every complete route from a start,
deduplicated by its full node sequence under the same cap - then averages
the route lengths and returns the routes more than one node off that
average. It resolves a part's exits once per name and carries the prefix
down as a tuple, because rebuilding either per visit cost more than the
rest of the check put together.

`contrast` pairing mirrors the renderer, per variant over the expanded `src` lines
(these are design 2.x facts, pinned here so the check and the player agree):

- text = line `/colour` marker (first marker of the line wins) > frontmatter
  `colour:` > theme `textColour`, except when the variant authors a
  background: then the renderer's pick between `textColour` and
  `darkTextColour` applies (keep the light one while the brightness
  difference exceeds 60, the JS `contrast()` scale)
- background = line `/background` marker (takes effect from the next line;
  markers are full-line; it takes an optional `fade`/`cut` transition word,
  4.13) > frontmatter `background:` > theme
  `backgroundColour`; `reset` resolves to the theme default
- the theme's own pair (neither side authored) is fixed in `config.yaml` and
  skipped; each variant starts from the theme background - cross-variant
  background persistence is path-dependent and out of scope
- ratio is WCAG 2.x relative luminance, `(L1 + 0.05) / (L2 + 0.05) >= 4.5`
  (AA normal text); one warning per distinct `(variant, text, background)`
  triple at the variant's `(file, line)`. Name -> RGB comes from a table in
  `compiler.patterns` over the same `named_colours` list; PIL is not a build
  dependency.

Final count lands in the README at implementation time.

### 4.2 Analysis tools

| Tool | Output |
|---|---|
| `--sim N` | seeded random walks over the compiled artifact: unreached nodes, ending distribution, dead-end walks, choice pick heat |
| `--dot` | `story.dot` (Graphviz) + `story.mmd` (Mermaid): node graph with choice edges, `next` edges dashed, end nodes boxed |
| `--graph` | `site/graph.html`: the `--dot` graph as one self-contained page in a dark-default theme (light toggle, shared `vn-tools-theme` key) - chapter-row layout with the route spread inside each row, wheel zoom, zoom +/-/fit buttons, drag to pan or rearrange a node, keyboard pan/zoom (`+`/`-`/`f`/`0`/arrows, `/` filter, Esc clear or deselect), a jump-to picker, click or Enter on a focusable node for its source `file:line`, all variant excerpts (switchable) and warnings, a warning badge on every node a check hit (records from the same mapping `--diagnostics` emits), a filter over ids/titles/choices/conditions/state/warnings/excerpts with hide-vs-dim and quick chips (warnings, endings, unreachable), a legend for node/edge styles and the warning badge, a synthetic "return to caller" node for return edges, deep links `?node=`, `?q=` and `?chips=` kept in the URL, a copy-link button, a `Report row` link to `report.html?node=<id>`, and an `aria-live` panel |
| `--report` | `report.html`, the author's diagnostic dashboard in the same dark-default theme (light toggle, shared key): a **verdict line** first (checks passing, warning and error hits, walk outcomes), then **Problems** - every check hit with its check, severity, `file:line` and message, the same records `--diagnostics` serialises and `--graph` badges - **Simulation** (ending shares, dead-end walks carrying their cause, the last pick and the path that entered them, capped walks that hit the step limit, funnels taking 20%+ of walks), a distribution strip (where walks end, walk-length histogram from the simulator's `walk_lengths`), **Reachability** (the static `unreachable_nodes` verdict beside the sim's sample for every node no walk found), **Ending difficulty** (shortest choice-path from a start beside each ending's share), then branch heat, reading time, **asset weight per route**, set-but-never-read, for every unsatisfiable/locked condition an **example state that would unlock it**, and every `lock:`-ed choice with the reason it shows (4.4); with any `// lint: ignore` present it also carries a Suppressions table (file, line, check, reason, fired). A sticky header holds a filter (tables, findings, statcards and node cards; matches auto-open, empty sections hide, hidden count, persisted in `?q=`), the counts/ratios and static-states toggles, a section contents nav, heading/finding anchors, sortable headers with direction indicators and `aria-sort` (skipped on one-row tables), node ids linking to `graph.html?node=<id>`, `?node=<id>` focusing and highlighting that node card or row, a cross-link to the graph, and print styles that open `<details>` and force light colours |
| `tools/play.py` | interactive terminal player over the same artifact: numbered choices, `back`, `state`, `save`/`load`; shares the simulator with `--sim` |
| `--watch` | file watcher -> rebuild -> live-reload: a small built-in server serves `site/` with an injected reload socket, so the open browser refreshes on every change |
| `--github` | `::error file=...,line=...::` / `::warning ...::` annotations for inline PR display (one per failing part, or per line for a located message) |
| `--translations` | `site/translations/messages.pot`: every translatable string with a `#:` reference to its source line (4.9) |
| `--check-translations` | per-language report over `site/translations/*.po`: entries, translated, untranslated, and every error with file and line (4.9) |
| `--diff PATH` | stdout report of what changed between the build just run and an older `story.json`: nodes added / removed / changed (which aspects moved: text, choices, effects, conditions, next, markers, flags) and endings added / removed / retitled |
| `--strict` | the same build with warnings failing too: exit non-zero on any ⚠️, so CI can hold a story to a clean baseline once the four accepted warnings are fixed |
| `--diagnostics` | one JSON array on stdout and no other build output: a record per hit (`file`, `line`, `message`, `severity`, `check`) plus one `check: "build"` record for a fatal error, for editors and the LSP wrapper; same exit codes as a human build |
| `--preview NODE [k=v,...]` | print a deep link that boots the player parked on `NODE` (a `?state=` blob from `empty_state()` with the node on `path` and the assignments in `vars`); pair with `--watch` so the link serves |
| `--story-dir DIR` | read story markdown from `DIR` instead of `story/` (the default): loads, includes, macros, `choices_from`, push origins, suppressions and `--watch`'s rebuild glob all root there, so a second story tree builds from the same engine without touching `story/`; node files name `DIR/...` and the rest of the build is unchanged |
| `tools/lsp.py` | a stdio Language Server over the same build: save-only sync, every save of a story/config/translation file runs `--diagnostics` and publishes one LSP diagnostic per record, so an editor underlines problems in place |
| `tools/shots.py` | `site/images/endings/<id>.png` - one thumbnail per catalogue ending, rendered headless at 640x400 from a seeded `?state=` blob; the gallery shows it beside a reached title (4.3) |
| `?debug` (runtime) | overlay: current node/variant, full state dump, per-choice condition results **with the reason a hidden choice failed**, and every locked (`lock`) choice with its reason |
| `?meta=` (testing) | base64 JSON meta override, decoded once at boot; a test hook in the `?debug` family for headless gallery checks and screenshots, never emitted into a shared link |
| `?extras=` (testing) | `1` opens the Extras panel as soon as the title screen is up, so one headless capture shows the gallery |
| `?stats=1` (testing) | opens the Stats panel as soon as the page is up, so one headless dump shows the personal counts (4.3) |

Tool notes:

- `--dot`, `--report`, `--graph` run after a successful build and write
  `site/story.dot`, `site/story.mmd`, `site/report.html` and `site/graph.html`
  beside `story.json`, so a served `site/` exposes them; none are generated
  by default. `--graph`'s page carries the check records as badges on the
  node whose file and line they name, so it stays in step with
  `--diagnostics` without re-running anything. Both pages keep their theme
  choice under `vn-tools-theme`, deep link to each other (`graph.html?node=`
  and `report.html?node=`) and remember their filter in the URL so a shared
  link opens the same view; unnumbered graph nodes fall back to their
  shortest-path depth from a start, so loops cannot run rows away
- `--diagnostics` silences the build's own progress and check listing (and
  the stage traces); the analysis flags keep their own output. Its records
  are the same mapping `--github` annotates from, so an editor and a CI
  annotation always agree about a hit's file and line
- `--preview`'s blob is the shape `?state=` and the render battery already
  use, so the link is an ordinary player boot with `path` starting at that
  node; the node must exist in the built parts or the build fails
- `tools/lsp.py [root] [--story-dir DIR]` speaks LSP framing on stdio (root
  defaults to the client's `rootUri`, then cwd); a record with no file goes out as
  `window/showMessage` instead of a diagnostic, range ends count UTF-16
  units so non-ASCII prose underlines to the end of its line, and a build
  that stops reporting a file clears its previous diagnostics. The story
  dir is forwarded to the build and decides which `.md` saves trigger it
- `--report` runs a `--sim` pass (walk count defaults to 200 unless `--sim` also
  given); asset weight = bytes of every referenced image/music/sfx file summed
  over each simulated route; reading time = story words / 200 wpm; for every
  condition that is false at the start state but satisfiable it shows an
  example state that would unlock it - flags and vars, `visits` counts, list
  membership and length, thread progress, the `unlocks` a gate reads, and
  linear arithmetic solved to its boundary value (4.16) - while never-true
  conditions are the `satisfiability` errors, not examples
- The report's diagnostics reuse the build's own data: Problems is the
  `records` list `--diagnostics` serialises (so the page, an editor and a
  CI annotation cannot disagree), the static Reachability column is
  `unreachable_nodes` and Ending difficulty is a breadth-first
  `shortest_paths` over the same edges (conditions ignored, ends never
  expanded); dead-end rows carry the simulator's first walk per stuck node
  (cause, last pick, path tail) and capped walks count the walks that hit
  `max_steps`, loop evidence beside `escapable_looping_nodes`
- `--github` runs with the checks and prints one annotation per failing part
  or located line, `::error` for required checks and `::warning` otherwise,
  keyed to the IR `(file, line)` (a located message carries its own); results
  with only a node id resolve the line through that node
- `--translations` writes the template and never a `.po`, so re-extracting
  cannot lose a translation; `--check-translations` checks against the live
  extract rather than the stored `.pot`, so a stale template cannot hide an
  error. Both run over the parts a normal build already loaded
- `--watch` rebuilds on changes to `story/`, `config.yaml` or
  `site/named_colours`, serves `site/` (default port 8000), pushes a live-reload
  event over SSE, and shows build errors in a page overlay until a rebuild
  succeeds
- `--story-dir DIR` moves the story root for one build: `load.STORY_DIR`
  roots `find_parts`' glob, include/macro targets, `choices_from`, push
  origins (1.12) and suppressions, `expand_body` takes the root as a
  parameter rather than reading it back, and `--watch`'s poll pattern and
  the LSP's save filter follow the same value. An absent or mistyped
  directory fails before any file is read
- `--diff PATH` runs after a successful build and compares the fresh JSON
  against `PATH` (any older `story.json`); one section per kind of change, a
  `no differences` line when nothing moved, exit 0 - a report, never a build
  failure. A missing or non-v2 file fails the run
- `shots.py` serves the repo root on a loopback port (the page's
  `../config.yaml` fallback resolves against it), loads each `meta.endings`
  id with a `?state=` blob and screenshots it headless (`CHROME` env
  overrides the browser binary); the blob is the simulator's `empty_state()`
  with `path`/`variants` aimed at the ending and `rng` seeded, so a key
  added to the state schema cannot go missing from a capture, and it is
  URL-quoted so base64's `+` never decodes to a space in the query; the
  thumbnails are committed, so rerun it after retitling or rewriting an
  ending

### 4.3 Runtime meta (P3)

localStorage `vn-template.meta`:

```json
{"endings": [], "achievements": [], "unlocks": {}, "read": [],
 "lastRun": {"path": [], "at": 0, "title": ""}, "playtime": 0}
```

- `endings` - ids of finished endings; `achievements` - ids granted by the
  `unlock` effect; `unlocks` - persistent content gates (the NG+ half):
  `config.yaml` `unlocks:` maps id -> title, an `unlock <id>` whose id that
  block declares writes the gate (the `achievements:` block declares the
  badge registry instead), and `unlocked(id)` reads it at any condition
  site; the grant persists in localStorage like the badges, so a gate
  opened in one session stays open in every later one, and a shared link
  never carries it; `read` - node ids whose text has fully revealed (skip
  stops at the first node not in it); a mid-node exit-flavor pick leaves its
  node out of `read` (the rest never showed), so skip stops there next run;
  `lastRun` - `{path, at, title}` of the previous session, saved on unload;
  `playtime` - seconds the tab was visible, across runs

Ids must be declared: `achievements:` for badges, `unlocks:` for gates. An
`unlock <id>` naming neither block fails `unlock_unknown`; an `unlocked(id)`
naming anything outside `unlocks:` fails `unlocked_unknown`. The static
solver reads `unlocked(id)` as a free gate - searched, never assumed - so a
negated gate beside a flag stays satisfiable rather than falsely never-true,
while a gate contradicting itself inside one condition is still never-true.
The endings gallery is driven by `story.json` `meta.endings` (the `end: true`
nodes that are not exclusively call targets - a tunnel terminator is not an
ending); a finishing is recorded when the runtime reaches an ending state with
an empty call stack (1.9), and only on the live path.

Feeds, all from the live transition path only - replaying (Back, load,
jump-to-step, a shared link) recomputes effects for the state blob but never
grants meta, so a shared link cannot hand over the sharer's badges:

- endings gallery ("3/7" on the title screen behind an Extras button;
  unreached endings show as `???`, reached ones by their title plus their
  `shots.py` thumbnail when `site/images/endings/<id>.png` exists - no file,
  no picture, the title stands alone)
- achievement toasts (bottom-right, ~4 s, first grant only; they pop in
  with a shine sweep, 4.13)
- returning-reader recap (title-screen line: previous run's node title and
  date plus gallery/achievement counts, shown when `lastRun` exists)
- skip-read (skip stops at first node not in `read`), unlocks list in
  Extras (id -> title behind `???` until granted, exactly like achievements;
  the first grant pops an `Unlocked: <title>` toast)

#### Personal stats panel

- A `Stats` toolbar button opens `stats-panel`: one row per number, label
  over value - Play time (`h:mm:ss` from `playtime`), Endings, Achievements
  and Unlocks (granted against `story.json` `meta.endings` and config.yaml
  `achievements:`/`unlocks:`), Nodes read (`meta.read` against the node
  count) and Saves written (the slots in `vn-template.saves`), each count
  in the `x/y` shape the gallery already uses
- Rendered on open from localStorage like Extras, so a fresh profile reads
  `0:00:00` and `0/N`; `?stats=1` parks the panel open at boot for a
  headless dump, the sibling of the `?extras=1` hook

### 4.4 Reading surface - history jump, skip, saves (P3-B)

The three reader-facing pieces of P3 after the gallery all work on the same
blob as Back and the save slots (2.2): none of them gets its own snapshot
format or its own restore path.

#### History jump-to-step

- Every line pushed onto `storyHistory` also records `step`, the path index it
  was drawn in; activating it restores the snapshot at or before that line -
  the step's entry state, or a later line's own state where one exists (P12) -
  through one `restoreState()` call: same blob, same replay, same URL
- Activating an entry (click, or Enter/Space: it is a `role="button"` list
  item) arms the same gate a same-step rollback uses (P12): the URL is pushed,
  the path truncates to that step, the replay redraws the prefix and parks on
  the line you clicked - that line is the last one drawn and each press draws
  one more, so a cross-step jump is line-precise like every other history
  entry (4.31). The newest entry (`history-current`) is the one inert row:
  that is where the reader already is
- The panel stays open across a jump and repaints at the park, so jumps can
  be chained; because the jump pushes state, browser Back walks back through
  it like any choice
- A jump is a replay (4.3): it recomputes effects but grants no meta, and it
  never removes anything from `read` - rewinding does not un-read a node

#### Skip-read

- `meta.read` gains a node id when its text fully reveals on the live path
  (`renderText` returning without a mid-node stop). A resume step (1.9) draws
  no text and never marks its caller, and replay - Back, load, jump, shared
  link, reload - never writes `read`
- A mid-node exit-flavor pick takes the id back out if an earlier run put it
  there: the rest of that node never showed, so skip must stop there next run
- Skip itself is unchanged: it fast-forwards the current node whatever its
  read state (the reader asked for it - a click during a reveal does the
  same). P3-B adds the stop rule: the moment a transition adds a fresh path
  entry whose node is not in `read`, `skipMode` clears *before* that node
  draws. Skip therefore runs through reread content and stops at the first
  new node; `clearView` still clears it
- A node that finishes revealing while skip is on still counts as read - the
  text did show, all at once

#### Quicksave hotkeys

- `Ctrl+S` / `Cmd+S` quicksaves, `Ctrl+Shift+S` / `Cmd+Shift+S` loads it
  back; both are swallowed with `preventDefault()` so the browser's own save
  dialog never opens, and both are ignored while a form control has focus,
  like every other key
- Slot 0 is the Save panel's first row, labelled `Quicksave`, with the same
  Save/Load/Delete buttons as the numbered slots; with no story on screen the
  save key does nothing, a load with no slot written says so in the toast, and
  a confirmed save or load reports itself there too

#### Save metadata

- A slot stores `{...state, savedAt, title, playtime, thumb}`: `title` is the last
  path entry's `title` (1.2: frontmatter, else the first text line) or its
  id, `playtime` is `meta.playtime` seconds at the moment of the save,
  `savedAt` is epoch ms
- `thumb` is a canvas snapshot of the stage at save time: a 160x90
  offscreen canvas filled with the scene's background colour, the scene
  image cover-fitted once it has loaded, and every visible sprite drawn
  bottom-aligned in its left/center/right third, exported as a WebP data
  URL (JPEG when the browser has no WebP encoder). CSS-only dressing -
  glow, flip, slide, weather - is not rasterised: the thumb approximates
  the stage, it does not mirror it
- The row shows the thumb at its left; an empty slot or one written by an
  older build gets a placeholder frame instead. A stage with no scene
  image and no sprites draws the save's excerpt into the swatch instead
  of a flat colour, so a text-only page still previews as itself (4.37).
  Restore ignores `thumb` - `sanitizeState` rebuilds the blob from the
  fields it knows, so a loaded save behaves exactly as before
- Alongside `thumb` the payload carries `excerpt` (the newest history
  row's text, plain, capped) and `chapter` (the sticky label at save
  time); both are additive, so a slot written without them renders as it
  always did (4.37)
- The row reads `Slot i - <title>`, then `<chapter> - <excerpt>` when the
  payload has them, then
  `<n> steps - played <h:mm:ss> - saved <locale date time>`; a slot
  written by an older build shows the step count alone

#### Autosave

- A safety net under the manual slots: every state move (a choice, a load,
  a rollback, a step Back) writes the blob to its own key,
  `vn-template.autosave`, as `{...state, savedAt}` - no `thumb`, no
  `title`, no `playtime`: a canvas capture per step is not worth it for a
  row nothing renders, and `sanitizeState` rebuilds whatever a restore
  needs anyway. An empty path never overwrites a real autosave (backing
  out to the title keeps the run it held)
- The title screen offers **Continue** whenever a run sits behind it: the
  parked run from the Title button (4.5), or - on a fresh visit whose URL
  carries no `state=` - the stored autosave, which restores through the
  same `restoreState()` a save slot uses. A URL state always wins: a
  shared link or a reload replays from the address bar and never consults
  the autosave
- Author switch: `autosave: false` in config.yaml stops the writes and
  hides the boot-time Continue; absent means on. The Save panel and the
  saves-written stat do not change - autosave is not a slot
- Ship shape: `config.yaml` `autosave: true`, a paragraph in
  `story/settings-test.md`, a config presence check in `static_test.py`,
  driver mode `main`

#### Rollback (P12)

Ren'Py-style step-back over the lines themselves, not just the node steps
jump-to-step already handles. The blob format is unchanged: a rollback
selects a state the run already produced, like every other reader control.

- **Snapshots:** every `storyHistory` push also clones the render's state
  when the serialized blob moved since the previous entry (`entry.state`).
  Plain lines between two state changes share the earlier snapshot, so a
  rollback that crosses no pick or answer restores byte-identical state.
  The clone reads `ctx.state` - the step's own object - so a replay
  rebuilding history for older nodes snapshots those nodes' historical
  states, not the final one
- **`rollbackTo(index)`:** resolve the entry's snapshot (walking back to
  the nearest entry that has one), then the same `restoreState()` a jump
  uses plus a history target: the re-render rebuilds `storyHistory` from
  empty and parks the last node's walk the moment it holds `index + 1`
  entries - line `index` is on screen by then, so the entry picked is the
  last line shown and its snapshot is the state that line had. The park
  happens inside `renderLineList` exactly where the walk stood - nested
  `/if` branches and blocks included - and `clearView`'s generation bump
  aborts a stale park
- **Advancing out of a park:** a click (or Space/Enter) re-arms the target
  one entry further and releases the gate, so each press draws exactly one
  more line; Skip releases the target entirely and fast-forwards the rest;
  reaching a live inline block parks there as usual with the gate already
  spent. The Rollback button and `Ctrl+Z`/`Cmd+Z` (ignored while a form
  control has focus, like the quicksave keys) also work while parked: each
  press re-restores one entry further back
- **Inert while typing:** during an ordinary reveal the key and button do
  nothing - the reader lets the line finish first. With one entry or fewer,
  or on the title screen, the button disables
- **Semantics:** a rollback is a jump in disguise - replay re-derives but
  grants no meta, `read` never unwinds, the URL pushes the selected state so
  browser Back walks forward through rollbacks again, and the history panel
  repaints with everything after the target gone until it re-reveals. Line
  effects ran at entry (2.3 step 4), so rolling back inside a node undoes
  picks and input answers, not `/set` lines already applied when the node
  was entered: the display hides them, the state keeps them
- **Panel:** a same-step entry older than the newest becomes a rollback
  target (click, or Enter/Space: still a `role="button"` list item); the
  newest entry keeps `history-current`. Cross-step entries keep jumping to
  their step's snapshot with the full node redraw they always had
- **Reload quirk:** the URL carries the state, not the pause position - a
  reload redraws the node up to the next live pick instead of parking on
  the same line

#### Gating and prose UX (P13)

Four reader-facing pieces: a gate the reader can see and read the reason
for, labels that format like prose, and an echo of the choice that got
you here.

- **Locked-visible choices (`lock`):** a choice may carry `lock: <reason>`
  beside its `if:`; when the `if` is the gate that fails, the button stays
  on screen - disabled, reason under the label - instead of vanishing. The
  key pairs with `if` (a `lock` without one is a build error naming the
  choice, like `call` needs a `to`), and every other gate keeps hiding
  unchanged: `once` spent, a failed `chance`, a revisit-blocked target, an
  already-read menu entry and a live `next` all hide a locked choice exactly
  as they hide any other.
  Frontmatter and inline choices both take it (1.3); the reason formats
  like a label (below) and extracts for translations the same way.
  `lock` is display-only: `visibleChoices` and every transition it feeds
  stay untouched, so lone-button advance, fallbacks, `once` consumption
  and timeout expiry behave exactly as today. The renderer adds the
  disabled button (`.story-choice.locked`) in source order among the
  clickable ones; every `:not(:disabled)` live-button path skips it, and a
  node with no clickable choice left renders its ending/restart
  affordance as it does today (locked buttons are informational, not
  exits). `?debug` marks them `[~] label (locked: reason)` beside the
  existing hidden-choice reasons, and the report lists each `lock` choice
  with its `if` and reason beside the condition analysis (4.2)
- **Label formatting:** choice labels and lock reasons format like prose:
  `t()` fills `{var}` on both the translated and untranslated paths (a
  `{name}` with no value stays literal, the var-token rule), then
  `marked.parseInline` + `DOMPurify.sanitize` render `*italic*`, `**bold**`,
  `~~strike~~` and backtick code; raw HTML never reaches the button. The
  source string stays the translation key (markup included), so
  translators move the markup with the words. Python mirrors (`play.py`,
  the simulator) substitute vars and print markup as source. The var
  collectors scan labels and reasons like text, so `unknown_names` sees
  an unset label var and `set_but_never_read` stops flagging a var only a
  label reads
- **Choice-response echo (`[...]`):** a line whose entire content is
  `[...]` draws the label of the pick that got you here, in brackets -
  `[Slip past him]` - rendered like a label (translated, substituted,
  marked up; brackets are fixed punctuation, so the echo contributes no
  translation key of its own). The response is the most recent pick at or
  before the line: the render walk carries it - set at a step's entry
  from `state.picks` (2.2) when the step was entered by a pick, updated
  when a pick applies (live, or from a block's record as it is drawn, so
  a `then` thread and its gather echo the thread's own pick) and
  inherited across steps an `advance` or pop crossed - so an exit's
  target inherits the exit pick. A pass that starts mid-route seeds the
  response by replaying the picks of the steps it does not draw (entry
  picks then inline records, in order). With no response yet the line
  draws nothing: a drawing-nothing marker - no text, no history entry,
  no rollback target. Replay derives `picks` from the blob and prefers
  the recorded index (mapped into the visible list) over the
  first-choice-to-the-target guess, so a same-target choice echoes its
  real label on a shared link
- **Ship shape:** demos `story/gating-test.md` (hub: a warmth gate with a
  readable reason, interpolated labels, entry echo) and `story/gating-hall.md`
  (inline lock, marked-up labels, thread echo), driver mode `gating`

#### Var type checking (P14)

`vars` holds bool/number/string/list (2.2) and the runtime trusts the author:
`==`/`!=` compare strict (`===`), so a number never equals a string literal,
and a relational compare of a string against a number reads `NaN` and stays
false. `var_types` (check 67, error) pins every name to one scalar type:

- **Write types:** `set` and `= true`/`= false` are bool; `= <number>`, `+N`,
  `%+ N` and `roll` are number; `= "text"` and `/input` are string. A name
  written as two different scalars fails at every part contributing a
  conflicting write. `clear` is neutral (it deletes whatever came before),
  list writes stay `list_types`' domain (4.11), and thread/unlock ops never
  touch `vars`
- **Read types:** a `==`/`!=` between a known-typed name and a literal - or
  another name - of a different type can never match under strict equality;
  a relational compare of a string-typed name against a number term reads
  `NaN`. Both fail at the reading part. Truth reads, `{var}` fills, `has`/
  `count` and bool-against-number relational (JS coerces `true` to `1`) are
  left alone; `unknown_names` owns names nothing writes
- Severity is error like `list_types`; the corpus ships at zero. The demo is
  the pytest fixture (`tests/test_var_types.py`) - a failing story cannot
  live in `story/` without breaking the build

### 4.5 Pacing, sharing and the HUD (P3-C)

Four reader-facing pieces: how fast the story moves by itself, how to hand
the exact run to someone else, and what the screen always tells you.

#### Timed choices

- `timeout: <seconds>` (frontmatter choices only, positive number, at most
  one per part - `duplicate_timeout` is an error) starts a countdown the
  moment the node's choices finish appearing: text fully revealed, buttons
  enabled. The clock is UI state, never part of the blob - a replay, load or
  jump re-arms it from full
- **On expiry the choice fires exactly as if clicked** - its `effects`,
  `once` bookkeeping and `to` all run - unless `timeoutTo: <node>` is set,
  in which case the transition enters that node instead (the choice's
  effects still run; `at` does not apply). `timeoutTo` requires `timeout`
  and cannot combine with `call`, `return`, `at` or `chance` other than 100
  (all parse errors); its target counts as a real edge for links,
  reachability, loops and the endings catalogue
- A thin bar sits with the choices and drains over the duration; it pauses
  while any panel is open or the tab is hidden and resumes when both clear.
  Picking, jumping, Back, a load or a restart cancel it. The Settings
  toggle **Timed choices** (default on) is the kill-switch: turning it off
  cancels a running countdown and never arms a new one - the story then
  waits for a click
- Skip runs a countdown at zero delay (a read-through never waits on a
  clock); while a countdown is armed the single-choice auto-follow does not
  arm - the clock owns the progression
- A clock arms only when its choice is among the shown buttons: fallback-only
  and ending nodes have no buttons to race, and a timed choice hidden by
  `if`/`once`/`chance` just leaves the node waiting, as if it were absent

#### Auto reading mode

- The Settings toggle **Auto reading** (default off) makes the page flow on
  its own: everywhere `autoAdvance` would wait - a lone choice, a fallback
  pick, a tunnel pop - it waits `config.autoAdvance` milliseconds, or 1000
  when that is 0, then continues; a live `next` node advances the same way
  (config `autoAdvance` alone never moved `next` pages, the mode does)
- Like Ren'Py's auto mode it **stops at a branching point**: two or more
  visible choices means the mode waits for the reader and picks up again
  after the pick; endings and parked inline blocks with buttons wait too
- Reader input still cancels the pending advance for the current node (the
  reader's click wins) and the next node re-arms; both toggles persist with
  the other settings. Skip stays instant, and an armed countdown still owns
  the progression, so auto reading never races a clock
- The toggle takes effect from the next node; the kill-switch alone also
  cancels a countdown already running

#### Share permalink

- The toolbar's **Share** button hands over the exact run: the URL is
  rewritten in place (`replaceState`, no history entry) with the same
  `?state=` blob Back and loads already use, then copied to the clipboard
- The toast reports the outcome: `Link copied`; with no clipboard permission
  the address bar already holds the link and the toast says so; with no
  story on screen there is nothing to share yet
- Opening the link replays the run from its own seed (2.2), so a reader
  lands on the same line the sharer was reading

#### Return to title

- The toolbar's **Title** button parks the run behind the title screen:
  no state moves (2.2), so the URL still holds the blob, Back still walks
  the choices, history, saves and the recap are untouched, and a reload
  resumes the run exactly where it stood - the title is a pause menu, not
  an ending. A pending auto-follow cancels on the way in like any reader
  input (4.5); an armed countdown pauses instead and resumes when the
  title closes, exactly like an open panel
- The title screen shows a **Continue** button only while a run is parked
  behind it; it closes the title back onto the same line. **New story**
  still begins fresh (`resetStory`), and **Load game** / **Settings**
  open their panels over the title the way they do at boot
- Author customisation: `titleButton` in config.yaml - absent or a string
  shows the button (`Title` is the default label, a string replaces it),
  `false` leaves it off the bar. Settings' **Restart story** stays the
  immediate start-over; Title is the way back to the menu
- Ship shape: `config.yaml` `titleButton: "Title"`, a paragraph in
  `story/settings-test.md`, a presence check in `static_test.py`, driver
  mode `main`

#### Route-aware recap

- The title screen's welcome-back line reads the stored `lastRun.path`
  (4.3) and says whether the run **finished** (its last node is an ending)
  or **stopped at** a node, then lists the chapters the route passed -
  `Route: Menu > Saves and history` - in order, consecutive repeats
  collapsed, before the endings/achievements counts it already showed
- The route is derived, not stored: an older `lastRun` blob gets the same
  reading as a fresh one

#### Chapter label and HUD

- `chapter:` on a node (1.2) is a sticky label: the bar shows the chapter of
  the last node on `state.path` that set one, derived by walking the path -
  render never stores it, so replay, Back and jumps re-derive it (purity)
- `hud: [name, ...]` in config.yaml lists the vars the bar shows beside the
  chapter; each renders as `name: value` only while it exists in
  `state.vars` (a var nobody has set yet simply leaves its slot empty),
  booleans read yes/no
- The bar (`#hud`) is fixed at the bottom of the viewport and hides whenever
  it would be empty: title screen, no chapter and no listed var set

#### Stat bars

- `hud_bars: {<var>: <max>}` in config.yaml maps a var name to the positive
  number that fills its bar; `renderHud` draws them after the `hud:` text
  entries, in config order, as label, track, fill and a `v/max` value in the
  x/y shape the stats panel counts use (4.3)
- The fill covers `clamp(value, 0, max) / max` and the value clamps with it,
  so a value past the max reads `max/max` and stops; a var nobody has set
  leaves its slot out exactly like a `hud:` entry, while a var set to zero
  draws an empty track - the slot is there, only the magnitude is nothing
- Numbers only: booleans and strings leave the slot out (a bar measures
  magnitude; the `hud:` text entry still reads booleans yes/no). An entry
  whose max is not a positive number draws nothing at runtime - the engine
  guards its own config the way `hud:` is unguarded, no build check, so the
  registry stays at 75
- A var named in both lists draws as its bar, one slot rather than two; the
  label and value text carry the number for screen readers and the fill is
  decoration
- The bar is rebuilt with the rest of `#hud` on every state move, so the
  fill redraws instantly: no width animation, nothing for reduced motion to
  outrank and no number ever mid-tween under an open panel; it hides with
  the bar whenever it would be empty

### 4.6 Text input and font size (P3-D)

#### `/input <var>` - inline text entry

- Syntax: a line-only marker `/input <var>` (1.6), where `<var>` is a bare
  identifier; the whole line is the marker. Compiles to a line token
  `{"t": "input", "var": "<name>"}` in the node's `lines` - not an entry
  effect, because the value arrives from the reader mid-reveal
- The entry is length-capped at **64 characters** (trimmed); longer pastes
  truncate. An empty submit is allowed (the var becomes `""`)
- On the live path, when the reveal reaches an `input` token:
  1. If `state.vars[var]` already holds a value (replay, Back, load, shared
     link), the renderer prints that value as plain text and moves on - no
     prompt. The blob is the source of truth, so a replay never asks twice
  2. Otherwise the line reveal pauses and an inline text field appears in the
     story column (not a panel): a single-line `<input>` plus a Confirm
     button; Enter or the button submits
  3. On submit the trimmed string is written to `state.vars[var]` and the
     reveal continues with the following lines. The write is a normal state
     mutation, so the next transition snapshots it into `stepStates` and every
     later `{var}` substitution reads it
- Skip (`triggerSkip`) **stops** at an unprompted input the way it stops at
  an unread node: there is nothing to wait out and no value to invent
- Auto reading (4.5) also stops and waits at an unprompted input, exactly as
  it stops at a multi-choice node
- The prompt holds the countdown (4.5) the way an open panel does: an armed
  clock is paused while the field is up, resumed on submit
- Simulator: an `input` token writes a fixed placeholder string
  (`"traveller"`) so conditions and substitutions downstream stay exerciseable
- Checks: the marker is known (never `unknown_markers`); no new graph check -
  the var is ordinary state

#### Font-size setting

- Settings gains a **Font size** range (like text speed): 80 % to 160 % of
  the base story size, step 5, default 100 %. Stored with the other settings
  under `vn-template.settings.v2` as `fontSize` (a percentage integer)
- Applied as `--story-font-scale` on `:root`; the story column's font size
  becomes `calc(1.1rem * var(--story-font-scale, 1))` so only the prose
  grows - toolbar, panels and HUD keep their UI sizes
- Takes effect immediately on change (no reload), same as text speed

### 4.7 Sprites (P4-A)

#### Assets

- Sprites live in `site/sprites/` and are addressed by **name only** - no path,
  no extension: `/show guide@left` looks for `guide` in that folder
- A name resolves to `<name>.<ext>` and an expression to `<name>-<expr>.<ext>`,
  trying these extensions in order: `png`, `webp`, `svg`, `gif`, `jpg`, `jpeg`,
  `avif`. The first file that exists wins, and the **resolved file name is
  compiled into the token** (`"file": "guide-happy.svg"`), so the runtime never
  probes for files and a rename fails the build instead of blanking the stage
- Names and expressions match `[\w-]+`; a value containing `/`, `\` or `..` is
  refused, so the layer never escapes `site/sprites/`

#### Markers (whole line, exclusive - the 1.6 family)

| marker | effect |
|---|---|
| `/show <name>[@<pos>]` | reveal the sprite in slot `<pos>`: `left`, `center` or `right`, default `center`. Already on stage: it moves to the new slot without fading out first |
| `/expr <name>[@<expr>]` | swap the picture to that expression; with no `@expr` it returns to the default face (`<name>.<ext>`). Already on stage: the new picture crossfades in place |
| `/hide <name>` | take one sprite off the stage |
| `/hide all` | clear the stage |

- One marker per line and the whole line is the marker. A marker written into
  a sentence, two markers on one line, or a misspelt position (`@midle`)
  matches no pattern, so it reaches `unknown_markers` as a build error instead
  of printing literal markup at the reader
- The markers are **display commands**, the same family as `/weather` and
  `/sfx`: they write no state, join no graph, and cost no reveal time (an
  exclusive marker draws nothing). They need no slot in the state blob because
  every render either appends to the view an earlier render already set up, or
  - Back, load, share link, jump-to-step, restart - replays from step 0 after
  the wipe. Juice (`/move` entry styles, `/flip` mirroring) extends this same
  family in 4.13: display-only, pattern-strict, replayed from step zero
  `clearView()` has emptied the layer. The stage is therefore always a pure
  function of the path
- `/if` guards them like any other line, so a sprite can appear only on the
  branch that earned it
- Skip and Auto reading pass straight through: there is nothing to wait out

#### Stage

- `<div id="sprite-layer" aria-hidden="true">` sits directly after
  `#scene-image` and paints **above the prose** (`z-index: 2`, under the
  weather canvas). The story's scrim would otherwise wash a bottom-aligned
  sprite out, and the layer is `pointer-events: none`, so a click still
  advances the story exactly as it does over the text column
- Each sprite is an `<img>` bottom-aligned in its slot (`flex-start`, `center`,
  `flex-end`), capped at `72vh` tall and `40vw` wide so a portrait figure never
  swallows the column
- Entering and leaving fade over `config.fadeDuration`; `motionReduced()` takes
  the instant path, the same contract as `updateImage()`. A picture that fails
  to load keeps the one already showing rather than flashing a broken image
- `clearView()` empties the layer, so a restart or a reload never inherits a
  sprite from the wiped run

#### Checks and tooling

| check | severity | catches |
|---|---|---|
| `missing_sprites` | error | a name or expression with no matching file in `site/sprites/`, and any value that tries to leave the folder |

- The three sprite patterns join `STRIPPABLE_MARKERS`, which is what keeps a
  *valid* sprite line out of `unknown_markers`; the patterns themselves are
  strict, so an unknown position never matches in the first place
- `simulator.EXCLUSIVE_MARKERS` gains `show`, `expr` and `hide` alongside
  `script.js`, so `--sim`, `--report` and `play.py` print nothing for a sprite
  line and no walk changes
- No new graph check: the stage is presentation and nothing reads it back

### 4.8 Typewriter reveal, `/voice` and node transitions (P4-B/C)

#### Typewriter reveal

- `config.yaml` gains `typewriter: true`. While it is on, a story line's
  characters reveal one at a time instead of the whole line fading in; `false`
  restores the old line fade
- Mechanics: once the line's HTML is built (and `storyHistory` has snapshotted
  it, so the history panel keeps clean markup), every text node's characters
  are wrapped in `<span class="tw-char">` spans. The line's own opacity goes
  straight to its final value - the spans control visibility, so layout and
  the accessibility tree never change as the line types
- `textSpeed` in `config.yaml` is **ms per character**, not per line: the
  default is 10, the Settings range runs 0-100 in steps of 5 and reads
  `Nms/char`. A line's window is `rate x characters`, where
  `rate = pace multiplier x partPace x textSpeed`, so long lines take
  proportionally longer and every slider step changes the feel. This
  replaces the per-line value and its `max(speed, scaled fadeDuration)`
  floor, which made every setting from 0 to `fadeDuration` behave
  identically (100ms did exactly what 400ms did). Raw-ms paces (`/pace
  200ms`, frontmatter `pace: 200ms`) are ms per character too - one unit
  everywhere. The settings key bumps to `vn-template.settings.v2` so a
  stored per-line `textSpeed` from an older visit cannot freeze the story
- The reveal spends the window one character at a time. Steps wait through
  `wait()` in groups of at least ~4 ms (the browser's nested-timer clamp),
  revealing `ceil(4ms / rate)` characters per step, so a fast rate or a
  long line keeps its total instead of inflating one timeout at a time; a
  rate of 0 shows the line at once
- The fade path keeps `fadeDuration` as its transition and waits
  `max(window, scaled fadeDuration)`, so `typewriter: false` reads as the
  fade it always did, with the window as the line's budget
- Skip and click-to-finish keep their contract: the steps run through
  `pendingWaits`, so `triggerSkip` drains the current one and the loop then
  sees `skipMode` and reveals the rest of the line at once, silently
- Reduced motion (the Settings toggle or the OS setting) does no wrapping at
  all: the line appears at once and waits the window - "keep the pacing,
  drop the animation", same as the fade it replaced

#### Scroll follow

- `keepView()` used to scroll the window to the document's bottom before
  every reveal, fade, input and choice, so a reader who had scrolled up to
  re-read was yanked back down on the next line. It now follows a reader
  who never left the bottom: the view tracks an `atBottom` flag from the
  scroll events themselves - set whenever the reader sits within 120 px of
  the bottom, cleared the moment they scroll up - and a keep fires while
  it stands, whatever pause came before the append. A reader who scrolled
  away keeps their place, and scrolling back down re-arms the follow by
  distance alone
- The flag answers "where was the reader before this content existed", so
  an append taller than the old 120 px window (a long paragraph, a whole
  choice group) still follows: measuring after the append could only ever
  confirm the reader had already been left behind, and once `followActive`
  had expired the view never re-engaged. `followActive` stays as the
  in-flight guard - a keep sets it, `scrollend` with a 1.2 s timeout
  fallback clears it - so a follow mid-glide absorbs content appended
  mid-animation without stranding the view short of it
- The text-input confirm field still focuses natively: an input the story
  is waiting on scrolls itself into view whether the reader had left the
  bottom or not

#### `/voice` (whole line, exclusive - the 1.6 family)

| marker | effect |
|---|---|
| `/voice <file>` | set the blip that later lines tap while they type: `site/audio/<file>`, exact name like `/sfx` |
| `/voice none` | stop the blip (`reset` and `clear` clear it too) |

- The voice is **display state**, the same family as `/weather`: a
  module-level "current voice" that `clearView()` wipes, so Back, a load, a
  shared link or jump-to-step replay the markers from step zero and land on
  the same voice, while a live forward render carries it across node
  boundaries without re-running earlier markers. Nothing enters the state
  blob and nothing joins the graph
- The blip reuses the `/sfx` pipeline (`playSfx`, the sfx cache, the volume
  slider and mute) and fires only while a line is *typing* with a voice set,
  at most once per `blipInterval` ms (`config.yaml`, default 60) - the first
  step of a line always taps once. Skip reveals instantly, so it blips
  nothing; reduced motion has no reveal, so it blips nothing either
- `/if` guards it like any other line, so a voice can start only on the
  branch that earned it; the marker itself costs no reveal time

#### Node transitions

- `config.yaml` gains `nodeTransitionTime: 400` (ms; `0` disables). When
  `renderNode` appends a `.story-node`, it enters with a short fade-and-rise
  over that duration, published as `--node-enter-dur` on `:root` at config
  load
- The `node-enter` class is only added when `!motionReduced()` and skip is
  off, which covers both the Settings toggle and the OS setting (the CSS
  media rule alone cannot see the in-page toggle) and keeps a skip drawing
  everything instantly; the keyframes leave no transform behind once they
  finish
- Every node drawn animates, so a replay or a Back re-runs the entrance as
  the page redraws - the page is being drawn fresh, exactly as its text
  re-types
- A node's `transition:` front matter (4.29) picks which keyframes the
  class runs; the guards above outrank it, so reduced motion, skip and a
  zero duration still draw instantly whatever the style says

#### Checks and tooling

| check | severity | catches |
|---|---|---|
| `missing_voice` | error | a `/voice` naming no file in `site/audio/`, and any value that tries to leave the folder |

- `VOICE_PATTERN` joins `STRIPPABLE_MARKERS`, which keeps a *valid* voice
  line out of `unknown_markers`; the pattern is strict, so a malformed line
  (`/voice blip.wav extra`) never matches and reaches `unknown_markers`
  anyway rather than printing markup at the reader
- `simulator.EXCLUSIVE_MARKERS` gains `voice` alongside `script.js`, so
  `--sim`, `--report` and `play.py` print nothing for a voice line and no
  walk changes
- 60 checks total (59 + `missing_voice`); no new graph check - voice and the
  reveal are presentation
- Demo: the voice driver's fixture page (`tests/render/fixtures.py`; cut
  from the shipped story in 4.38's further cuts)

### 4.9 Translations (P5)

#### What is translatable

- The build walks the IR and collects every string a reader sees: a body
  line's visible text, a choice label, a node's `title:` (or the first line
  the emitter derives one from), its `chapter:`, a message title from
  `/message-title` or frontmatter, and an ending's title in the gallery
- Marker values that are names rather than prose are not translatable: `/pov`,
  `/weather`, sprite, flag and variable names, and everything in `config.yaml`.
  The story reads those back, so a translation would break the read
- One msgid per *possible rendering* of a line: line-wide markers are stripped,
  `{name}` stays literal, and every branch of an inline construct
  (`{cond: a|b}`, `{a|b}`, `{&a|b}`, `{~a|b}`) becomes its own msgid, so a
  translator never has to guess which branch a string belongs to. A line that
  expands past 64 renderings fails the build - it is too clever to translate,
  and splitting it is the fix

#### Files

| file | written by |
|---|---|
| `site/translations/messages.pot` | `--translations`, regenerated whenever the story changes |
| `site/translations/<lang>.po` | the translator: Poedit, Weblate or a text editor |

- gettext `.pot`/`.po`, the format every translation tool already speaks. The
  file's stem is the language's code everywhere (`?lang=fr`), and every
  message carries a `#:` reference (`story/translations-test.md:16`) back to its
  source line
- `--translations` only ever writes the template: it never touches a `.po`, so
  re-extracting cannot lose a translation

#### The check

| severity | catches |
|---|---|
| error | a `.po` that will not parse, a duplicated msgid, a msgid the story no longer has, a `{name}` set that differs between msgid and msgstr |
| not checked | a message with no translation - it falls back to the source language, which is what an unfinished translation should do |

- `translation_errors` joins the registry as check 61 and reads
  `site/translations/*.po` the way `missing_sfx` reads `site/audio/`: no folder,
  nothing to report, so a story that ships no translations builds exactly as
  before. A broken `.po` stops the build the way a missing image does, so CI
  needs no extra step
- `--check-translations` prints the author's report - per language: entries,
  translated, untranslated, and every error with its file and line - and exits
  non-zero on an error
- 61 checks total (60 + `translation_errors`); the warning count does not move

#### Applying it

- `story.json` gains `i18n: {<lang>: {msgid: msgstr}}`, built on every run.
  Language is presentation: it never enters the state blob, the graph or a
  check, so two readers on different languages share one save and one link
- The renderer keeps a line's source form beside its substituted one
  (`marks.key`, `{name}` literal), looks *that* up, and runs the translation
  through the same `{name}` substitution the source line would have had. `t()`
  does the same one-string lookup for choice labels, titles, chapter labels,
  message titles and the gallery
- The language is `?lang=<code>` (a shareable link) over the Settings choice
  over the source language. Switching redraws the current run from its
  snapshots - no state moves, so Back, saves and jump-to-step are unaffected -
  and writes the code into the query string with `replaceState`
- The Settings row lists the languages the story ships and is hidden when it
  ships none
- Demo: `story/translations-test.md` with `site/translations/fr.po`

### 4.10 Fairmath (P6)

ChoiceScript's fairmath: a stat that is always a number in `0..100`. Two ops in
the effect grammar (1.5) move it, and the clamp is what separates them from
`add`:

```
trust %+ 10   # add 10, never above 100
trust %- 25   # subtract 25, never below 0
```

- The base reads exactly like `add` (`Number(x) || 0`: an unset name starts at
  0, a flag coerces to `1`), then the result is clamped into `0..100`. A delta
  may be any size and may be fractional - `%- 500` from 3 is `0`, not `-497` -
  so the clamp, not the delta, is what bounds the stat
- Frontmatter spells the same op as YAML sugar, mirroring `"+n"`:
  `vars: {trust: "%+10"}` desugars to `fair`; a plain number still assigns the
  starting value, so `vars: {trust: 50}` stays the normal opening
- All three spellings work (1.5): `sets:`/`vars:` in frontmatter, `effects:`
  lists, and the line marker (`/set trust %+ 10`); `clear:` still deletes the
  name, and a later `fair` write starts it over from 0
- The clamp lives in both appliers - `script.js::applyEffect` and
  `simulator.py::apply_effect` - so a live run, a replay from a snapshot and
  the `--sim` walk agree; `{trust}`, `hud:` and conditions then read the
  clamped number like any other var

#### The checks

| severity | catches |
|---|---|
| error | `fair_bounds`: a condition a bounded stat can never satisfy (`trust > 100`, `trust < 0`, `trust == 150`) |
| warning | `fair_mixed`: a name `fair` also writes unbounded (`add`, `roll`, an out-of-range or non-numeric `assign`, `/input`), so the `0..100` bound does not hold |

- A name is **fair-bounded** when it has at least one `fair` write and *every*
  write to it stays inside the bound: another `fair`, an `assign` of a number
  literal in `0..100`, or a `set`/`clear` (a flag coerces to `1` and a cleared
  name reads as `undefined`; both stay inside every claim below). Anything else
  can leave `0..100`, so `fair_bounds` skips that name and `fair_mixed`
  reports the write instead
- `fair_bounds` calls a condition impossible only when the bound alone proves
  it: a capped name against a literal number (`>100`, `>=101`, `<0`, `<=-1`,
  `==150`), then `and` (one impossible child), `or` (all impossible) and
  `count` (too few possible children for `min`). `not`, a second name, a string
  literal and `visits()` stay "maybe" - a name read before any write is
  `undefined`, so nothing is reported unless the range rules it out on its own
- `fair` writes carry the name under the `name` key, so `unknown_names` and
  `set_but_never_read` see them with no change
- 63 checks total (61 + `fair_bounds` + `fair_mixed`); a story that ships no
  fairmath passes both untouched, since a bounded name needs a `fair` write
- Demo: `story/fairmath-test.md` (intro, frontmatter sugar), `fairmath-room.md`
  (ceiling + gated choice), `fairmath-pit.md` (floor), `fairmath-help.md`
  (`/set` line on entry)

### 4.11 Lists (P7)

A **list** is an ordered set of string atoms in one `vars` entry: an
inventory, a party, a set of keys. It is the one `vars` value that is not a
scalar, so it gets its own reads and writes and one type check.

#### Spellings

| Site | Spelling |
|---|---|
| Node frontmatter | `vars: {pack: [rope, lantern]}` - a YAML list assigns the opening items (`[]` starts empty) |
| Choice / anywhere in a list | `effects: [pack + bread]`, `effects: [pack - rope]`, `effects: [clear pack]` |
| Text line | `/set pack + bread`, `/set pack - rope`, `/clear pack` |
| Assign a literal | `pack = [rope, lantern]` - everywhere an effect parses |

- Atoms are identifiers or quoted strings (`pack + "long sword"`); a number
  written as an item is its text (`pack = [1, 2]` holds `"1"`, `"2"`) and a
  bool in `vars:` is a type error like any other bad `vars:` value
- `pack + atom` appends and is **idempotent**: a name holds unique items, so
  `count()` means "how many different things". `pack - atom` removes every
  occurrence, `clear pack` deletes the var, `pack = [...]` replaces it
- A base that is not a list starts from `[]` at runtime; a story that mixes
  the two is rejected at build time (below), so that path never matters

#### Reads

| Form | Meaning |
|---|---|
| `pack has bread` | the item is in the list; false on an unset or non-list name |
| `pack hasnt bread` | the negation; true on an unset name |
| `count(pack) >= 2` | item count as a number term (`0` when unset) |
| `if: pack` | a list is true when it holds at least one item (an empty list is **false**, unlike bare JS) |
| `{pack}` | `rope, lantern`; an empty list prints `nothing` |

- The atom side of `has`/`hasnt` is never a variable: `pack has sword` tests
  the literal `sword`. Two lists never compare - `==`/`!=`/`<`/`>`/`<=`/`>=`
  on a list name is a build error, so no array ever reaches a relational
  operator and the numeric `cmp` arms stay scalar
- `has`, `hasnt`, `count()` and truth are the whole read surface; membership
  does not care about order

#### Both appliers

- `script.js::applyEffect` gains `append`/`remove`; `evalCond` gains the
  `has`/`hasnt` arm of `cmp`, the `size` term and the empty-list truth rule;
  `substVars` and the HUD share one formatter (`join(", ")`, `nothing` when
  empty) so text and status bar agree
- `simulator.py::apply_effect`/`eval_cond` mirror them, so a `--sim` walk, a
  replay from a snapshot and a live run agree
- `sanitizeState` keeps an array var only when every entry is a string or a
  number (numbers become their text); anything else drops the var, so a
  hand-edited share URL cannot smuggle a nested structure into `vars`
- A list write is a `break` for `fair_mixed` (4.10), so a fairmath name that
  turns into a list is reported there as well

#### The checks

| severity | catches |
|---|---|
| error | `list_types`: a name written both as a list and as a scalar (a list assign/append/remove next to a number delta, `fair`, `roll`, `set`, a non-list `assign` or `/input`), a list name read through `==`/`!=`/`<`/`<=`/`>`/`>=`, or a name read with `has`/`hasnt`/`count()` no list write ever touches |

- A name is **list-typed** when any write assigns a list, appends or removes,
  or any read uses `has`/`hasnt`/`count()`; `clear` is neutral (it deletes
  whatever the name held) and a `{pack}` substitution reads neither kind
- One report per offending part, first message that fits: mixed writes, then
  the relational read, then "read as a list but never written as one"
- 64 checks total (63 + `list_types`); a story with no list passes untouched,
  since nothing is list-typed without a list write or a `has`/`count()` read
- Demo: `story/list-test.md` (frontmatter list, `count` gate), `list-room.md`
  (`/set pack + bread` on entry, choice `effects:` remove and clear, `has` gate),
  `list-empty.md` (the empty substitution), `list-full.md` (both gates paid off)

### 4.12 Test suite (P14)

Three layers over the compiler and the two runtimes; every layer runs in CI.

#### Unit suite (`tests/`)

- `pyproject.toml` points pytest at `tools` (`pythonpath`) and `tests`
  (`testpaths`); `python3 -m pytest` runs it, and CI's `test` job builds
  `story.json` first
- `conftest.py::build_parts` writes a temp `story/` and returns the parsed
  parts: a check whose demo cannot live in `story/` (a build-breaking one)
  gets its demo as a fixture here
- coverage: the effect grammar (`parse_effect`), the condition grammar
  (four levels, desugars, bad-node handling), frontmatter desugars, spot
  checks over the registry (`duplicate_choices`, `list_types`,
  `unknown_names`), the `line_effect_divergence` pairing (1.7), `var_types`
  (4.5), and the accepted warning baseline -
  only `contrast`, `invalid_links`, `escapable_looping_nodes` and
  `line_effect_divergence` may fire (design 7)
- the documented flags run in a sandboxed copy of `story/`, `config.yaml`
  and `site/` so the repo's own artefacts stay untouched
  (`tests/test_cli.py`): one build carrying `--sim`, `--dot`, `--report`,
  `--github`, `--translations` and `--check-translations` asserts each
  stdout marker and artefact, a second pairs a saved `story.json` with
  `--diff`, a third runs `-lex` against `-d` to prove the stage flags
  (3.3) narrow the trace, `--strict` fails a warnings-only build,
  `--diagnostics`/`--preview` assert the JSON array and the decoded deep
  link, and `--graph` asserts `site/graph.html` carries the sandbox's node
  ids and its baseline warning messages; `--watch` (a port and a rebuild
  loop) is the one flag left out
- `prose_lint`'s demo lives in a `build_parts` fixture - an error check
  cannot ship a firing demo in `story/` - and `tests/test_lint.py` pins
  the suppression contract the same way: a `// lint: ignore` on the hit's
  line or the line above drops it from the check's value, `--diagnostics`
  records agree with the listing, an unknown check name fails the build
  naming the comment, and `--report`'s Suppressions table marks fired and
  unfired suppressions
- the reader-facing wave features pin where they run: `p3b` asserts a
  quicksave carries a `data:image/` stage thumbnail that renders as an
  `<img>` in its save row, and that the Stats button opens counts in the
  `x/y` shape with play time as `h:mm:ss`; `static_test`'s `?stats=1`
  dump shows the same numbers on a fresh profile
- `tests/test_lsp.py` speaks LSP framing to `tools/lsp.py` (4.2) as a
  scripted client: initialize advertises save-only sync, opening a story
  file publishes the baseline warnings as diagnostics, an unwatched file
  triggers no build, and a record with no file arrives as
  `window/showMessage`
- `tests/test_fuzz.py` throws seeded garbage at the front door: random
  bytes and line soup through `parse_markdown`, `expand_body` and
  `lex_body`, random strings through `parse_effect` and `parse_condition`,
  plus mutations of real story files (truncated frontmatter, unbalanced
  `/if`, marker soup). The contract is that every failure leaves through
  the controlled channel - `ValueError`/`TypeError` (the grammar errors
  subclass `ValueError`) - and never as `IndexError`, `KeyError`, a
  `RecursionError` past the macro depth limit, or a hang; the seed is
  fixed so a failure reproduces exactly
- `tests/test_play.py` drives the terminal player (4.2) through one scripted
  session - a pick, `back`, `state`, `save`/`load` and two bad inputs -
  because the only honest way to cover an interactive prompt is to answer it

#### Mirror parity (`tests/test_parity.py`, `tests/js/parity_run.mjs`)

- 2.2's one-seed diff: `simulate(..., record=True)` logs each seeded walk's
  action sequence; the runner replays that log through the real `script.js`
  (`applyTransition`) in a `node:vm` sandbox (node or deno) and both state
  blobs must match at every step, plus the `computeStepStates` rebuild
- the sandbox stubs the boot surface (document, Audio, canvas); named
  colours resolve through a map precomputed from Python's `parse_color`, so
  the canvas serialisation boundary is shared while the contrast math still
  runs in each runtime
- the only excluded state: `/input` vars (4.6) - the simulator's
  `traveller` placeholder is designed to be simulator-only

#### Render battery (`tests/render/`)

- `setup_build.py` builds `_build/` (gitignored): a scratch copy of the
  checkout plus driver-only crash fixtures and generated media, the
  error-capture + `driver.js` injection into `index.html`, and a generator
  run with `--graph` - the production `story/` never carries a fixture
- `static_test.py`: DOM assertions over `?state=` dumps (title, malformed
  states, alt/clear/chance, tunnels, gallery, HUD, committed thumbnails)
  plus `graph.html`, whose counts span, node groups and fully placed edge
  lines prove the graph's script ran to completion; exits non-zero on any
  failure
- `run_drivers.py`: the interaction driver modes with expected PASS counts
  (`DRIVERS`); `--list` prints the mode array for the CI matrix,
  `--only MODE` runs one mode (extras2 runs its phase-1 prerequisite
  first: phase 2 reads the meta phase 1 persisted into the profile)
- one browser convention with `shots.py` (4.2): `CHROME` overrides, then
  `google-chrome-stable`, `google-chrome`, `chromium-browser`, `chromium`,
  then the snap; both scripts serve `_build/` themselves on a loopback
  ephemeral port, so one command runs anywhere
- CI: `.github/workflows/render.yml` - a plan job emits the mode array,
  then one job per mode plus the static job (headless Chrome,
  `--no-sandbox`); push, PR and dispatch, like Lint

### 4.13 Sprite juice (P15)

Five display commands that give transitions weight: a sprite slides in,
mirrors, the screen shakes, a flash pops, backgrounds hard-cut. All five are
line-only exclusive markers, and all of them are display state - they write
nothing to the state blob, so Back, a reload and a shared link replay them
from step zero exactly like 4.7's stage markers.

#### Markers

| marker | effect |
|---|---|
| `/move [left\|right\|off]` | the entry style every `/show` that follows inherits: the picture slides in from that side of the screen while it fades up, measured off-screen from the slot it lands in so any slot clears the edge. `off` (the default) fades in place. Display state: it holds until the next `/move` and dies with the page wipe |
| `/flip <name>` | mirror the sprite. `config.yaml` `flip:` picks the verb: `mirror` (default) toggles a persistent `scaleX(-1)` that survives `/hide` and a re-show, `scale` plays a one-off zoom-pop instead (now if the sprite is on stage, otherwise on its next `/show`), `none` turns `/flip` into a no-op |
| `/shake [px]` | rattle every story layer at once for 350 ms; `px` overrides `shakeScale` (clamped 0-60, `0` disables) |
| `/flash [colour]` | drop a full-screen overlay in that colour (default `white`) and fade it out over `fadeDuration` |
| `/background <colour> [fade\|cut]` | extends the existing marker: `fade` (default) crossfades over `backgroundTransitionTime` as before, `cut` switches instantly - the hard cut a flashback wants. Every background write states its own transition, so a cut never leaks into the next fade |

Motion gates: the `/move` slide, `/shake`, `/flash` and the `scale` zoom all
stand down under `motionReduced()` (the Settings toggle and the OS setting)
and while skip-read runs - a skipped page must not strobe. The `/flip` mirror
and `cut` are state rather than motion and always apply, the same split the
node entrance (4.11) draws. A sprite's transform also transitions now
(`.3` s), so a re-slot glides instead of jumping and the mirror toggles
with a flourish; reduced motion gets the instant version through the CSS
media rule.

#### Config

- `config.yaml` gains `flip: mirror` (the `/flip` verb: `mirror`, `scale` or
  `none`) and `shakeScale: 9` (px, the `/shake` default; `0` disables)

#### Toast juice (4.3)

- the achievement toast gets a real entrance: `showToast` arms a `pop` class
  that scales the card up and sweeps a shine across it, re-armed on every
  grant - the old `cardIn` ran once at page load while the toast sat hidden
  and never showed again. Reduced motion skips the class and the toast simply
  appears

#### Checks

| check | severity | catches |
|---|---|---|
| `juice_config` | error | `config.yaml` `flip` outside `mirror`/`scale`/`none`, or `shakeScale` that is not a number >= 0 |

- The check returns one located message per bad value (`config.yaml:<line>:
  ...`) rather than parts: the problem lives in the config file, so the
  report line and the `--github` annotation point there instead of at an
  arbitrary node
- The marker grammar needs no check of its own: `/move sideways`, `/shake
  hard` or a junk `/flash` never match their patterns and fail as
  `unknown_markers` with the line printed - the same net a misspelt slot
  falls into (4.7)

#### Tooling

- parity: the four new tokens join `EXCLUSIVE_MARKERS` in `script.js` and
  `simulator.py` - they draw and wait, they never write, so the state blobs
  stay equal; the parity sandbox's element stub grows `setAttribute` and
  friends so a walk that lands on the stage still runs
- drivers: `sprites` mode walks `story/sprite-juice.md` (slide, mirror,
  shake, flash, hard cut) and `extras` asserts the toast pops; both counts
  move in `DRIVERS`

### 4.14 Scene atmosphere (P16)

Three dials give a node its look without touching `config.yaml`: a lighting
wash over the page, a retint of the story's highlight colour, and cinematic
letterbox bars. The five markers are display commands in 4.7's family - they
write nothing to the state blob, so Back, a reload and a shared link rebuild
them from step zero - and the same five dials are node frontmatter, so a node
carries its own look (1.2).

#### Markers

| marker | effect |
|---|---|
| `/atmosphere <colour>` | lay a wash of that colour over everything but the toolbar and the status bar (prose, stage, weather, vignette), easing over 900 ms. The natural strength is 45% of the colour: enough to change the light, shallow enough that the theme's colours still read through it. Clear words (`off`, `none`, `reset`, `clear`) take the wash off |
| `/atmosphere-mood <term>` | scale the wash: `0` clears it, `1` is the natural 45%, in between interpolates; the clear words return to the natural strength. `<term>` is `name`, `name op name` or `name op number` with `+ - * /`, where a name is a var the state holds - read when the marker runs, so a later `/set` repaints on the next marker or node rather than live. A name the state does not hold leaves the dial where it was |
| `/accent <colour>` | retint `--accent`, the colour every highlighted edge wears (choice borders, links, focus rings, the status bar's marks); the stage picks it up too - an active sprite wears it as a soft glow that grows with the mood. Clear words send it back to `theme.accentColour` |
| `/accent-mood <term>` | the same term grammar, scaling the accent: `0` fades the highlight out, `1` (the default) is the full colour |
| `/bars [on\|off]` | slide cinematic letterbox bars over the top and bottom of the page (11vh each), under the status bar and the toolbar so the controls stay reachable; bare `/bars` is `on`. State rather than motion: the marker applies it the moment it runs |

Colour values take the vocabulary `/background` already enforces (a named
colour or hex), so a misspelt one never matches its pattern and falls into
`unknown_markers` with the line printed - the same net a misspelt `/move`
value falls into (4.13).

#### Node frontmatter

`atmosphere:`, `atmosphere-mood:`, `accent:`, `accent-mood:` and `bars:` are
the same five dials applied on node entry. Absent keeps whatever the path has
built up: the dials persist across nodes until a marker or another node says
otherwise, and the clear words (plus `bars: false`) turn a dial off again. A
frontmatter colour takes the markers' vocabulary, a mood takes the term
grammar, and `bars:` is a bool.

#### Motion, gates and the contrast check

The wash and the bars ease through CSS transitions (900 ms and 500 ms) that
the reduced-motion media rule flattens to instant, the same settlement the
background crossfade relies on; the accent write and the sprite glow are
state and always apply, so skip-read lands on its final light too. The wash
composites over the page after the fact, so `contrast` keeps checking the
authored pairs rather than the tinted ones: the check judges what is written,
and the 45% cap keeps the wash a change of light instead of a repaint of the
theme's colours.

#### Checks

| check | severity | catches |
|---|---|---|
| `scene_values` | error | a mood term outside the grammar, a frontmatter scene colour outside the named/hex/clear vocabulary, or a `bars:` that is not a bool |

- Marker moods are lexed as-is (any value after the marker), so the check
  reads the raw lines and reports the bad one as `story/<file>.md:<line>: ...`
  the way `contrast` does; frontmatter values report at the line their key
  sits on
- The var names a mood term reads join `iter_var_names`, so `unknown_names`
  and `set_but_never_read` see them like any `{var}` site - a mood over a
  name nothing writes fails, and a name only a mood reads counts as read

#### Tooling

- parity: the five new tokens join `EXCLUSIVE_MARKERS` in `script.js` and
  `simulator.py` - they draw and wait, they never write, so the state blobs
  stay equal
- drivers: a new `scene` mode walks `story/scene-atmosphere.md` and samples
  the wash, the accent and the bars across the draw (entry state from
  frontmatter, both moods, the clear words); its count joins `DRIVERS`

### 4.15 Delayed effects (P17)

Some changes have to land later: the toll is paid two scenes on, the guard's temper boils after three more nodes, the amnesty arrives at the end of the chapter. An effect can be **queued** instead of applied, and the queue lives in the state blob (2.2), so Back, a reload and a shared link all rebuild it exactly.

#### Marker

| marker | effect |
|---|---|
| `/after <n> <effect>` | queue one effect for `<n>` turns later. `<effect>` is the 1.5 grammar verbatim - `/after 3 gold = 5`, `/after 1 clear paid_toll`, `/after 2 roll sneaky 1d20` - with no `/set` prefix, because everything after the count can only be an effect |
| `/after clear` | wipe everything still pending; `none`, `reset` and `off` work too |

Both are whole-line `fx` in the `/set` family: they run at entry in source order, inside `/if` blocks and `then` threads like any other line effect, and they draw nothing. `<n>` is a plain integer - the arithmetic of 4.16 covers the effect, not the count.

#### Turns and the queue

**A turn is one node the reader enters.** Every transition that appends to `state.path` - a choice, an implicit advance, an inline exit, a pop - counts one; an inline continue, which stays on its step, does not. On each turn every queued entry counts down by one, and an entry reaching 0 applies immediately, in the order it was queued.

The tick runs at the end of 2.3 step 3: the step lands, the queue ticks and due effects apply, then the fresh entry picks its variant, applies its `effects:` and walks its lines. A node's own entry therefore overrides what the world did on the way in, and a pop ticks the queue even though it applies no node effects of its own. `start` and `restart` empty the queue.

`state.later` is an array of `{n, fx}`: turns left, and one effect with its delay already stripped (a fired effect must never re-queue itself). Scheduling pushes, the tick decrements and drops what fires, `/after clear` empties it.

One rule makes both spellings work: **an effect carrying an `after` field schedules instead of applying.** The marker's token and the frontmatter's desugared entry are ordinary effects with that extra field, so every write-shaped check - `unknown_names`, `set_but_never_read`, `var_types`, `list_types`, the thread and unlock walks - already sees a queued write as a write.

#### Node frontmatter

```yaml
after:
    - in: 2
      effects:
          - gold = 5
          - paid_toll
```

Each entry queues its `effects:` for `in:` turns when the node is entered, alongside the node's other entry effects - so the countdown starts at this node, not at the last one. `in:` must be an integer of at least 1; the effect strings take the choice `effects:` spelling. An absent `after:` queues nothing, but a queue started earlier keeps ticking while the reader moves through nodes that never mention it.

#### Checks

| check | severity | catches |
|---|---|---|
| `delayed_effects` | error | a `/after` or frontmatter `after:` delay of 0 turns, or an `in:` that is not an integer |

- A malformed `/after` line - no count, no effect - never matches its pattern and fails as `unknown_markers` with the line printed; an effect inside it that does not parse fails at lex time as `story/<file>.md:N: cannot parse effect ...`, the same net a bad `/set` falls into
- Frontmatter shape (a list of `{in, effects}` whose effects parse) raises at load like `sets:`; the check owns the numbers and reports them located, at the `/after` line or at the `after:` key's line, the way `contrast` does
- A queued write joins `iter_fx` and `part.effects` like any other, so a name only a delayed effect writes still counts as written, and one nothing reads still warns

#### Tooling

- parity: the queue is state, never display - `emptyState`/`empty_state`, `sanitizeState`, the `start` reset and the tick mirror each other in `script.js` and `simulator.py`, so the blobs stay equal; `/after` is an `fx` token and never joins `EXCLUSIVE_MARKERS`
- drivers: a new `after` mode walks `story/delayed-effects.md` and samples `state.later` across four nodes - queued, counting down, fired, wiped - and its count joins `DRIVERS`

### 4.16 Arithmetic expressions (P18)

Stats compose: half the gold, twice the base, a toll that scales with what the
reader carries. Arithmetic is a **term-level** feature - it lives wherever a
comparison term or an effect value lives (1.4, 1.5), never in text substitution
(`{gold + 5}` stays literal text) and never in an `/after` count (4.15).

#### Grammar and spelling

The condition grammar gains the `arith`/`mul`/`factor` levels (1.4): `+`/`-`
bind looser than `*`/`/`, both associate left, `(...)` groups, a leading `-`
negates (`-gold >= 0`), and operands are numbers, names, `visits()`/`count()`/
`thread()` terms and nested groups. The effect grammar takes the same levels on
the right of `=` and through the compound assignments `+=`, `-=`, `*=`, `/=`,
which desugar to a self-referencing assign: `gold += toll` is exactly
`gold = gold + toll`, one `assign` whose `math` value reads the target's old
value before writing it. The legacy digits-only deltas (`gold +5`) and the
frontmatter `vars:` map are untouched: frontmatter values are quoted strings
and numbers, so `vars: {gold: "gold + 5"}` assigns that string - the `expression`
check turns the mistake into a build error the moment the name is read as a
number.

Two spellings stop at the parser rather than the check: a string literal inside
arithmetic (`gold + "x"`) and a literal `0` divisor (`gold / (2 - 2)` folds to
one first) raise where every malformed condition and effect already fails -
`bad` nodes under `condition_syntax`, `cannot parse effect` at lex or load
time. A `-` between a name and a number needs its space (`gold - 5` reads as
subtraction; `gold-5` is one hyphenated name), the same gotcha the list
remove spelling documents in 1.5.

#### Numbers

- Values are the state's own: integers stay integers, authored decimals stay
  decimals, and `/` is true division - `7 / 2` is `3.5`, not `3`. A constant
  expression folds at build time (`score = 2 * 3` stores `6`), so folding never
  disagrees between the two runtimes
- A name operand reads through JS `Number` semantics on both sides: a number is
  itself, a bool reads `1`/`0`, a string that names a number reads that number,
  and anything else - unset, a list, a non-numeric string - reads `0`. The
  Python side runs the same rule through `js_number` and normalizes an
  integral result back to `int`, so `story.json`, the URL blob and the saves
  serialize identically
- A divisor the state holds as `0` reads as `0` (the parser already rejected a
  literal one), and a result too large to hold reads as `0` rather than `Infinity`
 - both runtimes guard the same two cases, because Python would otherwise
  raise where JS would not. This differs from 4.14's mood dial on purpose: a
  mood term that cannot evaluate leaves the display alone, while arithmetic
  always produces a number the state can store
- A `math` node inside `state.later` evaluates when the queue fires it (4.15),
  against the state as it stands on that turn, not the state that queued it

#### Checks

| check | severity | catches |
|---|---|---|
| `expression` | error | a name used as an arithmetic operand that the story writes as a string, a bool or a list - at a condition site (`next if`, choice gates, `/if`, `{cond:}`, storylet `when`) or inside an effect's expression |

- `expression` reads the same single-type map `var_types` builds and the list
  write sites `list_types` builds, so a name with no writes or conflicting
  writes is already owned by `unknown_names`/`var_types` and stays out of the
  arithmetic report; the message names the part like those two do
- `var_types` grows one rule rather than a check: a `math` term reads as a
  number, so a comparison pairing it against a string (`player + 1 == "2"`)
  fails there with the usual type message
- `unknown_names` and `set_but_never_read` walk into expressions - every name
  inside a condition's `math` nodes and inside an effect's `val` - so a stat
  only arithmetic ever reads is read, and one arithmetic reads but nothing
  writes is flagged like anywhere else
- `fair_bounds` and `satisfiability` keep their current discipline: a
  comparison whose side is an expression cannot be decided from the 0..100
  bound or the flag domain alone, so neither reports it (no false positives;
  no new proofs either)

#### Tooling

- `--report` renders expressions back level-4 style in its condition column
  (parenthesized by precedence), and its example-state solver solves a
  locked condition with a linear side - one variable, affine (`a * n + b`
  against a constant, either side) - to the boundary value that opens it;
  a side that is not linear (two variables, a variable in a divisor, a flag
  or `visited()` operand) still yields no example rather than guess
- drivers: a `math` mode walks `story/expressions*.md` - initial assigns, a
  gate that opens only once the arithmetic clears, compound deltas landing
  between nodes, and a Back snapshot - and its count joins `DRIVERS`

### 4.17 Thread tracker panel (P19)

Reader UI over P11's thread state (2.2): the panel only reads - no compiler,
walker, check, simulator or blob change anywhere in this wave.

**Surface:** a **Threads** toolbar button, after History, opens
`threads-panel` through the panel machinery every other panel uses
(`openPanel`, the close button, Escape, the clock pausing while a panel holds,
4.5). The button is always present; it has no hotkey, and an empty state
answers for itself rather than hiding the control.

**Listing:** the open threads first, each as `id - n beats` (`1 beat` for
one), then the done ones as `id - done`, insertion order inside each group.
Ids render raw, the way the HUD renders var names (4.5), and a thread the
story has not opened does not appear; before the first open the panel reads
`No plot threads yet.` in the history panel's empty-row style (4.4). The
split follows `done` directly, so the moment `thread ... done` runs the row
moves groups on the next repaint.

**Freshness:** rendered when the panel opens and repainted wherever the
history panel repaints (jump-to-step, Back and popstate, the language
redraw, the rollback park), so a panel left open never shows a stale list.
It floats over the story column the way the history panel does - no input
guard, no pick blocked; a choice outside its box lands exactly as it does
with any panel open.

**Demo and tests:** the `story/thread-test.md` chain already walks every
state the panel shows - absent, open at zero beats, beats banking, done plus
the frontmatter `epilogue` opening behind it - so the `thread` driver mode
grows four panel checks (23 -> 27) and `static_test.py` grows a button and
panel presence check (132 -> 133). README gains a `## Thread tracker`
section.

### 4.18 Author styling - theme chrome colours and `custom`

The `theme:` block grows four chrome keys and one escape hatch; every one is
optional and the defaults reproduce today's look exactly.

- **New keys:** `panelColour` (panels, title screen and its card),
  `toolbarColour` (toolbar and the bottom bar), `choiceColour` (choice
  button fills and borders), `toastColour` (achievement toast card). Each
  maps to one CSS variable - `--panel`, `--bar`, `--choice`, `--toast` -
  and the stylesheet mixes from it exactly where it mixes from `--bg` /
  `--accent` today, so the frosted transparency, blur and border recipes
  are unchanged; only the base colour moves
- **Absent keys follow today's chain:** `--panel` and `--bar` resolve from
  `--bg`, `--choice` from `--accent` (so `/accent` (4.14) still retints
  the choices when the author sets no `choiceColour`), `--toast` from the
  `bg`-to-white mix the toast wears now. `choiceColour` is documented but
  left out of the shipped `config.yaml` for that reason
- **`custom`:** a map of CSS custom property names to values, applied to
  `documentElement` after the named keys, so it can set anything -
  including overriding one of them. A name is used as written when it
  starts with `--`, otherwise prefixed; values are stringified. This is the
  hole for variables the engine does not name (`--fg`, future hooks)
- **Scope:** chrome only. The Contrast check (4.1) keeps watching story
  text pairs: panel/toolbar/toast colours sit behind `--text`, which the
  reader already controls through font size and high contrast, so they are
  the author's call and never a build failure
- **Ship shape:** `panelColour`, `toolbarColour`, `toastColour` and
  `custom` in `config.yaml`'s theme (values equal to today's look, so the
  demo changes nothing visible), a paragraph in `story/settings-test.md`,
  a config presence check in `static_test.py` (142 -> 143), four checks in
  driver mode `main` (44 -> 48): the three named vars landed on the root
  and `--choice` still following the accent

### 4.19 Choice headings - grouped menus

A `choices` list may carry section headers, so a long menu reads as
grouped sections instead of one flat run of buttons.

- **Grammar:** an entry that carries only `heading: <str>` - any other
  key beside it (`label`, `to`, `if`, ...) is a build error, and the
  value must be a non-empty string. Headings work in frontmatter
  `choices:` and in `choices_from` shared files; an inline `/choices`
  block does not accept them (`unknown_keys`), because a mid-page block
  is a short sequence, not a menu
- **Not a choice:** a heading has no target, is never clickable, and is
  excluded from `single_choice`, `duplicate_choices`, graph edges, the
  `once`/`chance`/timeout machinery and both runtimes' visible-choice
  lists. It does share the label rules: unique within the node (incl.
  merged `choices_from` and every inline label), formatted like prose
  (4.4) with `{name}` substitution, and collected for translations (4.9)
- **Rendering:** headings draw in source order between the buttons as a
  `.choice-heading` div rather than a button, staggered into the same
  fade-in as the choices around them. A heading whose section shows no
  choice (every target read, every gate closed) hides with it, so an
  empty section leaves no orphan header
- **Indexes:** a heading occupies its slot in `variant.choices`, so
  `state.used` keys and `chance` hashes shift by position exactly like
  any other list edit; the Python simulator and `script.js` count the
  same way, which keeps parity (4.12)
- **Ship shape:** the demo hub (`story/_shared/menu.md`) groups its
  index with headings (4.20); README's Choices section documents the
  entry; `static_test.py` pins the rendered heading on the hub
  (143 -> 145); pytest pins the parse errors, the schema shape and the
  single-choice accounting

### 4.20 Demo story structure - intro path and grouped hub

The repo's demo story opens with a short guided intro instead of
dropping the reader onto the hub cold.

- **Start node:** `story/intro.md` carries `start: true` and walks the
  reader into the demo in two beats (`intro.md` -> `intro-about.md`);
  each node authors two choices with distinct targets, so the
  four-warning baseline (7) gains no `single_choice` or
  `duplicate_choices` entry. The hub keeps its inbound edge, so
  reachability is unchanged
- **Hub:** `story/colour-test.md` (`chapter: The hub`) stays the index
  page; its `choices_from: _shared/menu` list is grouped with `heading`
  entries (4.19) into Basics, Visuals and audio, Story state,
  Structure and data, and Advanced, in that order. Every label the
  render battery clicks or orders by stays verbatim - only the order
  and the headers move
- **Render battery:** the drivers start from their own fixture
  (`story/aaa.md`); `setup_build.py` drops `intro.md` and
  `intro-about.md` from the scratch copy - nothing there links to the
  intro, so keeping it would trip `unreachable_nodes`, and the real
  start node is exercised by the generator baseline instead
- **Prose:** demo pages read as polished example content rather than
  test scaffolding. Every string the battery pins - driver
  `includes()`/`clickChoice` anchors and static_test text pins - stays
  verbatim; those anchors are the regression net, the prose around
  them is what gets rewritten

### 4.21 Presentation modes - book default and classic textbox

The reading surface so far is one shape: a scrolling document where every
node stacks below the last and the view follows the bottom (2.4).
`presentation:` makes that shape a choice: `book` stays the default and
ships unchanged, `textbox` is the classic visual-novel page - one node on
screen in a fixed bottom box, every line after the first waiting for a
click.

#### Selection

- `config.yaml` gains `presentation: book`; absent means `book`, so every
  existing story renders exactly as before
- A node's frontmatter `presentation:` overrides the config while that
  node is the live draw, so a story can flip into the box for one scene
  and fall back on the next node (a node with no key takes the config
  value again)
- The value must be `book` or `textbox`. An invalid frontmatter value is
  a load-time build error (`presentation must be 'book' or 'textbox'`),
  raised beside the other frontmatter diagnostics and not as a registry
  check - the registry stays at 74 checks and four baseline warnings. An
  invalid config value is ignored at runtime: the reader gets `book`
- IR and artifact: `NodeIR.presentation: str | None`, emitted as
  `presentation` on the node when set (schema: optional enum, 2.5).
  Presentation is display only - it never enters the state blob, the
  graph, the URL or any check, like language (4.9)

#### The box

- `body.presentation-textbox` restyles `#story-container` into a fixed
  bottom box: its own scrollbar, a max height around 40vh, the panel
  chrome from `theme.panelColour`, and clearance for the toolbar and the
  bottom bar. The stage, sprites and scene keep the space above it. It is
  the same container - no second text surface - so history, rollback,
  `/input`, message bubbles, POV blocks, anchors and the redo button all
  land in the box with no per-feature branch
- One page at a time: the live node's container wears `.live` (marked
  on every draw, in both modes) and CSS hides every other `.story-node`
  under the textbox body class. A resume step (1.9) is choice-only, so
  its caller's text node wears `.live` beside it - a tunnel return shows
  the scene it resumes instead of an empty box. Nothing leaves the DOM:
  the history panel, skip's `read` marking and any `textContent` read
  see every node exactly as book mode does
- `keepView()` follows the box's own scroll position under the same
  120px rule it uses on the window; in book mode the window follow is
  untouched

#### One line per click

- A draw of exactly one fresh step - a choice pick, a `next:`
  fall-through, a fresh run's first node, a shared link whose path is one
  node - paces: the line loop parks before every line after the first
  that actually draws, and the line waits until the reader clicks or
  presses Space/Enter. The first line draws on entry so the box is never
  empty, and the node's choices appear after the last line with no extra
  click
- The park is the rollback park's shape (4.4): a waiter the advance
  releases, aborted by a `clearView` generation bump on wake. A click
  while the current line is still typing finishes that line (the existing
  click-to-finish contract) and is consumed there, so one press never
  skips a line: the advance releases a pending park before it reaches
  the reveal
- A draw of more than one step (Back, load, jump, a shared link onto a
  longer path, a jump-to-step) draws instantly with no parks: history the
  reader has already read is never re-clicked. Skip drains a pending
  park like any wait, so skip-read still fast-forwards the whole node
- Nothing else moves: inline blocks and `/input` already stop the line
  loop where they sit, so pacing stops there too; auto-advance, timed
  choices, the echo, the 1-9 hotkeys and the single-choice advance all
  fire exactly when they do in book mode, just after the last line
  instead of after an automatic reveal

#### Unchanged contract

State, transitions, the URL, saves, history, rollback, the toolbar and
every check behave identically in both modes; a presentation flip is a
repaint concern, never a state one. The simulator mirrors none of it -
there is nothing to mirror.

- **Ship shape:** `story/textbox-test.md` opts in from the hub's Visuals
  section; README gains a Presentation modes section, a frontmatter table
  row and a Configuration note; `static_test.py` dumps a one-node textbox
  state and pins the body class, the single `.live` node and the park
  (one line drawn, no choices); `run_drivers.py` gains a `textbox` mode
  that clicks through the demo - one press per line, the choices after
  the last line with no press of their own, the box dropping on the next
  node; pytest pins the closed value's build error and the schema enum;
  the generator stays at 74 checks and the four baseline warnings

### 4.22 Reader-facing polish - history, view return, choice layout, toolbar scope

Everything here is display or reader preference: no IR, no config keys, no
checks. State, saves, the URL and every jump keep the exact shape 4.4 gave
them.

#### History panel formatting

- Every history entry also records `chapter`, the sticky label derived at
  draw time exactly the way the HUD derives it (4.5); a run that never sets
  `chapter:` records null throughout
- The list renders a `.history-head` row whenever the chapter changes, so a
  long read groups under its chapters; a chapter-less story gets no headers
  and keeps the flat list
- The entry the reader is on wears an accent bar and a small "you are here"
  tag instead of the inline suffix
- The panel opens at the current line (scrolled to the bottom) and follows
  new lines only when it was already at the bottom, so reading upward is
  never yanked down; headers are plain rows, never jump targets, and every
  entry keeps its 4.4 click and rollback behaviour
- 4.34 builds on this: a live search filter over the rows, pick rows
  rendered as echo chips, hairline separators and contained scrolling;
  the jump and rollback behaviour above does not move

#### Jump to the live line

- Book mode only (the textbox scrolls itself): while the window sits more
  than 120px from the bottom - the same rule the follow uses - a fixed
  "Jump to latest" button shows bottom-right, above the HUD bar
- Scroll position drives it (a window scroll listener plus the draw path),
  so it appears the moment the reader scrolls up and hides on the title
  screen, in the textbox, and back at the bottom
- Clicking it scrolls to the bottom (instant under reduced motion) and
  re-arms the follow for the duration of the glide, so a draw landing
  mid-glide keeps the view

#### Choice presentation settings

- Two reader settings, persisted with the rest under `SETTINGS_KEY`, both
  off by default: `compactChoices`, `wideChoices`
- Compact (`body.compact-choices`) tightens the choice blocks: less padding
  and gap, a smaller label
- Wide (`body.wide-choices`) breaks the choice block out of the 700px text
  column to `min(100vw - 4rem, 96rem)` centred on the viewport and lays the
  choices in a wrapping grid (`repeat(auto-fill, minmax(min(16rem, 100%),
  1fr))`), so a long menu reads as columns and rows of small boxes rather
  than one tall stack of full-width rows; section headings and the countdown
  bar span the whole row. Book mode only (the box already spans);
  `overflow-x: clip` guards a scrollbar wider than the 4rem gutter
- The Settings panel gains three rows after Timed choices; the toggles only
  touch body classes and one loop guard, so the default (all off) leaves
  every driver, static case and check exactly where it was

#### Toolbar scope

- `body.on-title`, set by `showTitle` and cleared by `hideTitle` (every
  path into both, popstate included): the bar keeps only Settings and Stats
  - Back, Rollback, History, Skip, Save, Share, Title and the overflow
  cannot act without a live run
- During a run, Threads and Share sit behind a `⋯` overflow (`btn-more` to
  `more-menu`): the menu is a `.panel` like every other, so the existing
  toggle wiring, Esc and open-one-panel-at-a-time rules apply unchanged,
  and the buttons keep their ids and handlers, so drivers and aria are
  untouched. Picking a menu entry opens its panel and closes the menu
- Run bar: Back, Rollback, History, Skip, Save, Stats, Title, Settings,
  `⋯`. Title bar: Settings, Stats

#### Auto reading in the textbox (amends 4.21)

- A paced park releases itself after `autoDelay()` when `settings.autoRead`
  is on: the box steps line by line on that beat, hands-off, and a click
  still releases immediately (the next park arms its own beat)
- The beat re-checks the setting before waking: switching auto reading off
  while a line waits parks it again for a click, and switching it on while
  a line waits releases that line at once so the beat starts from there;
  Skip, load and `clearView` drain parks exactly as 4.21 describes
- Auto reading's branch behaviour (4.5) is untouched: at a choice block it
  still waits, so a textbox run ends at the same pick a book run does

#### Ship shape

- README: Controls gains the title-screen scope, the `⋯` menu and the
  jump-to-live button, the History bullet gains grouping and the current
  marker, Settings lists the three new rows, the Thread tracker points at
  `⋯`, and Presentation modes gains the auto-reading line (stays under 20
  lines)
- The scratch start fixture gains a `chapter:` so the history grouping has
  something to group under in the drivers
- Tests: main driver +13 (title scope, run bar restore, `⋯` menu, history
  grouping and open-at-current and hold-still, jump-to-live both ways,
  three settings rows) to 61; textbox driver +6 (start-menu stagger, auto
  reading steps and holds the box, off parks the line, the click lands, an
  instant menu lands together) to 20; pytest 222, generator 74 checks with
  the four baseline warnings, and static 151 all unchanged

### 4.23 Letters and handwriting - prose on paper

Two new line markers that dress prose as a document: `/letter` and
`/handwriting`. Presentation only - no IR fields, no config keys, no
frontmatter, and no new checks (the registry stays at 74). Both ride the
line the way every line marker does: the marker starts the line, one per
line, and the text after it is ordinary translatable prose.

#### Syntax and grouping

- `/letter <text>` - one line of a letter; `/handwriting <text>` - one line
  of a handwritten note. Text is required: a bare `/letter` with nothing
  after it is not the marker and fails `unknown_markers` like any other
  misspelling
- Consecutive letter lines collect into one `.letter` sheet, consecutive
  handwriting lines into one `.handwriting` sheet; the next drawn line
  without the marker closes the sheet, exactly the rule that ends a message
  thread (marker-only lines that draw nothing leave the sheet open, and the
  other marker closes it)
- A sheet sits in the story part where a `.messages` block would, holds any
  inline markup prose can (`{subs}`, emphasis, sequences), and its lines
  keep `/voice`, pacing and the typewriter reveal unchanged; sheets render
  inside the textbox like any block (4.21)

#### Presentation

- Letter: a paper card - `--panel` background, hairline border, soft shadow,
  generous padding, a hair of rotation (-0.4deg) so it reads as a sheet laid
  on the page; the story's own font carries the body, so a themed story
  stays themed
- Handwriting: the same footprint, but set in `--hand-font` (a new CSS var,
  default `"Segoe Script", "Bradley Hand", "Chalkboard SE", "URW Chancery L",
  "Z003", cursive` - the Ghostscript calligraphic faces cover the Linux box
  that has none of the first three), ink
  in `--text`, a faint ruled-line background and the opposite rotation
  (+0.3deg); authors override it through the existing `custom:` block
  (`4.18` already writes arbitrary `--` vars), so no theme key is added
- Per-sheet width follows the bubble rule (`max-width: 70%`, alternating
  margins) so a sheet never spans wider than a message would; `.unsent`
  styling, POV colours and merge classes stay message-only

#### Entrance flourish

- A sheet that draws animates once as it appears: the letter unrolls
  (fade in, drop, settle into its rotation) and the handwriting fades in
  with a small settle, both one-shot at `--node-enter-dur` and the easing
  the node transition uses
- The reduced-motion rule flattens them to instant (0.01ms, iteration 1),
  so no JS branch and no `motionReduced()` call; the typewriter keeps pacing
  the lines inside the sheet as it does anywhere else
- History records the line HTML exactly as today (4.4), so rollback and the
  transcript show the text; the grouping and the flourish are draw-time
  decoration, like the message merge classes

#### Compiler and tooling

- `patterns.py` gains `LETTER_PATTERN` / `HANDWRITING_PATTERN` (anchored,
  text required) and both join `STRIPPABLE_MARKERS`, so `unknown_markers`
  stays quiet; the lexer gets a whole-line branch next to `messageTitle`
  emitting `{"t":"mk","k":"letter"}` plus the remainder as a literal token,
  so the text flows through prose lint and `--translations` untouched; the
  `tokMk` arm of `schema/story.schema.json` requires `v` for every marker
  except the two sheet kinds, which carry none
- No check rows: the start-line and one-per-line rules are inherent to the
  whole-line branch, so `design.md` 4.1 and the README Checks line are
  unchanged; `simulator.py` needs no edit - the kind rides a multi-token
  line, so a headless walk already draws its text through the `lit` tokens
  like any prose line, and its pov scan only ever reads `pov`, `message`
  and `messageUnsent`, so the new kind passes it by

#### Demo and docs

- `story/letters-test.md` opens from the hub under Visuals and audio ("How
  do I show a letter or handwriting"): a three-line letter (salutation,
  body, signature in one sheet), a handwritten postscript, plain prose
  between them to show the sheet closing, and a closing note that
  `custom: --hand-font` swaps the hand
- README: the marker table gains the two rows and the feature list gains
  one line (stays under 20 non-empty lines); 1.6's marker table already
  carries both rows

#### Ship shape

- Checks unchanged: registry 74, baseline warnings four, pytest 222
- static +2 assertions over two new cases (each case also earns the
  no-captured-errors and status-hidden guards, so the run moves 151 ->
  157), with the two fixtures in `tests/render/fixtures.py`
- Drivers unchanged (main 61, textbox 20, the rest as they stand); ruff,
  deno and the generator stay as they are; the §7 screenshot pass covers
  the new demo's two sheets

### 4.24 Ambience - a sound bed under the music

A second looping audio layer, started from a line the way `/weather` is
started: `/ambience rain.wav` begins or swaps the bed, `/ambience none`
stops it. Music keeps its frontmatter role (one track chosen per node);
ambience is the reader's rain, wind or room-tone that outlives the node it
started in. No IR fields beyond the marker token and no config keys; one
new check takes the registry from 74 to 75.

#### Syntax and semantics

- `/ambience <file>` - exclusive line, the whole 1.6 family rule: alone on
  its line, one per line, must start it; loops `site/audio/<file>` as the
  ambience layer
- `/ambience none` stops it; `reset` and `clear` are the same stop words
  (`CLEAR_VALUES`, the family `/voice` and frontmatter `music:` already
  speak)
- The bed is line state like `/weather`: it carries across nodes until
  another `/ambience` changes it, survives ordinary choices, and dies with
  the view - `clearView()` stops it, so a reload, the browser Back button,
  a save restore and a shared link start silent and the replayed markers
  rebuild the bed exactly as they rebuild the weather (`runMarker` runs on
  every draw, live or replay; `liveRender` only silences meta grants)
- One audio bus for the reader: the bed shares `musicVolume()` and the
  music slider, crossfades over 400ms through `fadeAudio` on a swap, and
  its `play()` is allowed to fail quietly before a gesture, like music's
  and `/sfx`'s

#### Compiler and tooling

- `patterns.py` gains `AMBIENCE_PATTERN` (`^/ambience ([\w.-]+)$`,
  anchored, the file name required) and it joins `STRIPPABLE_MARKERS`, so
  `unknown_markers` stays quiet on a well-formed line; the lexer gets a
  whole-line branch next to `/voice` emitting
  `{"t":"mk","k":"ambience","v":<file>}` - a plain `tokMk`, so
  `schema/story.schema.json` needs no edit (the 4.23 arm already requires
  `v` for every non-sheet marker)
- One check: `missing_ambience` (`site/audio/<file>` must exist, folder
  escapes refused, stop words skip), the `missing_voice` shape; registry
  74 -> 75, so the 4.1 sentence and the README's Checks line both say 75.
  Placement rides `unknown_markers` exactly as `/voice`'s does - the
  anchored pattern fails to strip a bare `/ambience`, trailing text or a
  mid-line marker, so the sweep reports it - and a `commands_in_text`
  row would be dead code for an anchored pattern, so none is added
- `simulator.py` gains `ambience` in its `EXCLUSIVE_MARKERS` copy and
  `script.js`'s own set gains it too - the line draws nothing, same as
  `/sfx`, and the two lists stay in step

#### Runtime

- `runMarker` gets `case "ambience": updateAmbience(token.v)` beside
  `/sfx`; `updateAmbience` mirrors `updateMusic`: a second pair of looping
  `<audio>` elements crossfading through `fadeAudio`, keyed by
  `ambienceName` so redrawing the same marker is a no-op, stop words
  fading the pair out and nulling the name
- `clearView()` calls `stopAmbience()` next to the weather wipe;
  `resetStory` needs no separate stop because it clears first (music needs
  its own because clearView deliberately leaves the node's track playing)

#### Demo and docs

- Demo: the media fixture (`tests/render/fixtures.py`) starts `demo-loop.wav`
  under the node and stops it again; the hub's demo page and its menu entry
  went in 4.38's further cuts, README's `## Ambience` keeps the explanation
- README: a `## Ambience` section near the voice docs (under 20 non-empty
  lines), a marker-table row, and `/ambience` in the line-wide markers
  list; the Checks line moves to 75
- `tests/render/fixtures.py`: the media driver's nodes gain the marker -
  `media-demo` starts `demo-loop.wav` (and turns `revisit: true`, without
  which the revisit gate hides every choice that points back at it and the
  driver's round trip silently never happened), `media-zoom` deliberately
  carries no marker so the bed's persistence across a node change is
  observable while `music: none` clears the other layer, and a new
  non-end `media-porch` carries `/ambience none` (an `end` node draws none
  of its lines, so `media-out` cannot host the stop line)

#### Ship shape

- Registry 75 (the 4.1 sentence and the README Checks line move with it),
  baseline warnings four; pytest 222 -> 223 (one missing-file test that
  creates its `site/audio` file in the test's tmp dir, with the stop word
  and a present file passing in the same test)
- static unchanged at 157 (audio has no DOM to assert); the media driver
  moves 10 -> 14: bed started, bed persists while music clears, bed
  survives the round trip Back, `/ambience none` stops it on the porch
- The extras driver's claim window widens 80 -> 160 polls: the hub entry
  adds one button to every `choices_from` page, buttons enable only after
  the whole menu finishes its `choiceSpeed` stagger, and the gallery page
  (claim + 41 menu entries) had been clearing its fixed 20s window by
  under a second; 4.25's group fade drops the stagger and settles the
  window back to 80
- ruff, deno and the generator stay as they are; nothing new for the §7
  screenshot pass (no visual change)

### 4.25 Defaults overhaul and reset controls

Everything here is presentation and reader comfort: no IR changes, no new
checks. The config defaults shift to what a fresh reader should get, the
typography moves to a bundled Literata, the toolbar becomes context-aware,
the title screen lands on every visit, and Settings gains an escalating
reset dropdown with a confirmed clear-cache wipe.

**Numbering:** this wave takes 4.25; the roadmap's `/note` moves to 4.26
and chapter cards to 4.27.

#### Config defaults

| key | old | new | note |
|---|---|---|---|
| `textSpeed` | 10 | 15 | ms per character |
| `autoAdvance` | 0 | 800 | ms before a lone choice auto-follows and the auto-reading beat |
| `theme.accentColour` | `#0a84ff` | `#c4b5fd` | pale lilac |
| `theme.font` | Georgia... | Literata, Georgia... | bundled woff2 first |

Unchanged: `fadeDuration` 400, `nodeTransitionTime` 400 (fade+rise),
`maxTextWidth` 700, `theme.cornerRadius` 8px, `presentation: book`,
`hud: [score, coins]`, `titleButton: "Title"`, `autosave: true`.
`choiceSpeed` is removed (see group fade below).

Reader-settings defaults in `script.js`:
- `autoRead`: `false` → `true` (auto-reading ON)
- `volume`: `0.7` → `0.5` (50%)
- Text-speed slider: `step="5"` → `step="1"` (1ms precision)

#### Typography: bundled Literata

- Two woff2 files in `site/fonts/`: Literata normal (variable, wght
  400-900, so one file covers regular and bold) and Literata italic (400i);
  the OFL licence file ships alongside
- `@font-face` rules at the top of `style.css` with `font-display: swap`
- `theme.font` becomes `"Literata, Georgia, 'Iowan Old Style', serif"`; the
  CSS `:root` `--font` follows the same chain

#### Colour: pale lilac accent

- `theme.accentColour` and `:root` `--accent` default to `#c4b5fd`
- Every fallback literal `var(--accent, #0a84ff)` in CSS updates to
  `#c4b5fd` (focus rings, toast border, choice outlines)

#### Layout and chrome

- `#story-container` line-height: 1.65 → 1.75
- `#achievement-toast` moves from `right/bottom` to top-centre:
  `top: calc(var(--toolbar-height) + 0.75rem); left: 50%;
  transform: translateX(-50%)` (clearing the fixed bar); the `toast-pop`
  keyframes fold the centring offset into their `transform`

#### Choice presentation: group fade

- The choice append loop drops the per-choice `choiceSpeed` stagger: every
  choice in a node appends in one pass and fades in as a group (the CSS
  `opacity 0.4s` transition is untouched)
- `choiceSpeed` is removed from `config.yaml` (the group fade has no
  inter-choice delay); the `instantChoices` reader setting is removed too
  (there is no stagger left to disable); `compactChoices` and
  `wideChoices` stay

#### Title screen: every visit, book look

- Boot always shows the title screen, even when the URL carries `?state=`;
  **Continue** enters the run (URL state wins over the autosave, as 4.4
  specifies), **New story** resets and starts fresh
- Continue shows whenever a URL state or an autosave exists (the current
  `bootAutosave && readAutosave()` gate widens to `state.path.length ||
  readAutosave()`)
- The title card reads as a book: Literata heading, a cover-like frame
  (subtle border/texture from the panel chrome), the menu buttons centred
  in the card the way the story's own choices sit (4.33); the exact visual
  treatment is implementation freedom within the frosted-panel language
- The toolbar **Title** button (already `titleButton`-gated) parks a live
  run behind the title; the title screen itself keeps only Settings and
  Stats (4.22 scope, unchanged)

#### Context-aware toolbar

The bar shows only what can act right now; Save and Settings never park in
the `⋯` menu. Four movers - Back, Rollback, History, Skip - start parked
in the `⋯` menu and cross into the bar when their rule turns true; Stats
keeps its bar seat on every screen (4.22's title scope) and Threads,
Journal, Share and Title stay parked for good (4.32).

Relevance rules (re-evaluated on every state move, on boot, and when a
draw lands a journal entry):

| button | relevant when | sits |
|---|---|---|
| Back | `currentState.path.length > 1` (can step back) | bar (mover) |
| Rollback | `storyHistory.length >= 2` (a rollback point exists) | bar (mover) |
| History | `storyHistory.length > 0` (has read lines) | bar (mover) |
| Skip | `storyHistory.length > 0` (has read lines) | bar (mover) |
| Stats | the story tracks stats (`config.hud` non-empty, or `achievements`/`unlocks` declared) | bar (always) |
| Threads | the story defines threads (the IR contains thread ops) and a run is in progress | `⋯` |
| Journal | the story carries journal markers, a run is in progress, and at least one entry has been read (4.32) | `⋯` |
| Share | a run is in progress (`currentState.path.length > 0` and not on the title) | `⋯` |
| Title | a run is in progress (same rule as Share), while `titleButton` allows | `⋯` |

DOM structure: each button lives in exactly one place. Save, Settings and
the `⋯` toggle stay in the nav; the four movers start in the `⋯` menu and
cross over as their rules flip; the parked four live in the `⋯` menu for
good, hidden while their rule is false. `getElementById` still resolves
(one copy per id), so handlers, aria and driver lookups are unchanged; the
4.22 duplicate-id bug (nav and menu copies of Threads and Share both
shipping) is fixed by this single-copy layout. Bar order is canonical and
re-asserted on every pass - Back, Rollback, History, Skip, Stats, Save,
Settings, `⋯` - so a mover returning from the menu lands in its own slot
rather than wherever insert-before-Save dropped it (4.32).

On the title screen `⋯` is hidden (4.22), so parked buttons are invisible
there; the nav keeps Settings and Stats, plus Save only when a run exists
to save - matching the 4.22 title scope. 4.32 generalises that hide: the
`⋯` toggle also hides whenever its menu would show nothing.

#### Settings: reset buttons and clear cache

- The reset row is a grid of separate buttons, one per action, each
  carrying its own one-line explanation of exactly what it touches -
  no dropdown, no Apply step, no guessing the blast radius (4.32):
  1. **Restart story** - start the run over from the beginning; your
     settings, saves and badges stay (the existing
     `closeAllPanels(); hideTitle(); resetStory();` behaviour)
  2. **Reset settings** - every reader setting returns to its default;
     saves, autosave and meta survive
  3. **Remove achievements** - clears `meta.achievements` and
     `meta.unlocks` (the persistent badges), keeping endings, playtime,
     read nodes, saves and settings
  4. **Clear saves** - wipes the manual slots and the autosave; meta and
     settings survive
  5. **Clear personal stats** - wipes `vn-template.meta` entirely
     (endings, playtime, read nodes, lastRun, badges); saves and settings
     survive
  6. **Clear cache** - wipes every `vn-template.*` key from
     `localStorage` and reloads to the title screen
- The explanations are visible text under each button, not tooltips, so
  the reader sees the consequence before the click. The first two apply
  directly (the reader can re-make either choice); the four irreversible
  ones open a modal confirmation - a centred
  overlay in the frosted panel language with **Cancel** and the action's
  name as the confirm button; Cancel closes it, confirming performs the
  wipe (the last one then calling `window.location.reload()`)

#### Ship shape

- pytest: the settings-defaults assertions move (autoRead, volume,
  text-speed step); no count change expected beyond updated expectations
- static: config key presence checks unchanged (no removed key is
  asserted); `id="btn-share"`, `id="btn-title"` and `id="btn-threads"`
  still appear in `index.html` (now inside the `⋯` menu), so the
  presence checks pass; a new check may assert the Literata `@font-face`
  rules and the `site/fonts/*.woff2` files
- main driver: the toolbar-scope assertions (title bar hides run-only
  buttons, run bar restores them, `⋯` menu opens/closes, Threads from the
  menu) re-baseline against the single-copy layout; the "threads opens
  from the more menu" check now clicks the real menu entry (the previous
  duplicate-id bug meant it was clicking the nav copy)
- textbox driver: "start menu choices stagger in" becomes a group-fade
  check (all choices present at once); the `instantChoices` round-trip
  test is removed with the setting
- p3c driver: the auto-read toggle test flips (autoRead defaults on, so
  one click turns it off; the test either skips the click or toggles
  twice); the pacing windows absorb the 800ms default beat
- p3d driver: the text-speed slider step assertion moves from `"5"` to
  `"1"` (the font slider keeps its step of `5`)
- extras driver: the claim window settles back at 80 polls against
  group-fade choices and the 800ms auto-read beat; `instantChoices`
  references are removed
- ruff, deno and the generator are untouched; the `§7` screenshot pass
  picks up the new accent, Literata and toast position

### 4.26 Annotations - notes, asides and the journal

Three line markers that step beside the story instead of inside it: a
sticky note pinned to the page, an out-of-character aside, and a journal
entry filed into a panel the reader can open. Presentation only - no IR
fields, no config keys, no frontmatter, and no new checks (the registry
stays at 75). All three ride their line the way `/letter` does: the
marker starts the line, one per line, the text after it is ordinary
translatable prose, and a bare marker with nothing after it is not the
marker (it fails `unknown_markers` like any misspelling).

**Numbering:** this wave takes 4.26; chapter cards stay at 4.27.

#### Syntax and grouping

- `/note <text>` - one line of a sticky note; `/aside <text>` - one line
  of an out-of-character aside; `/journal <text>` - one journal entry.
  Inline markup, `{subs}` and sequences work in all three exactly as they
  do in a letter line
- Note and aside group by the 4.23 sheet rule verbatim: consecutive note
  lines share one `.note` card, consecutive aside lines one `.aside`
  block, the next drawn line without the marker closes it, a marker-only
  line draws nothing and leaves it open, and the other annotation marker
  closes it (letter and handwriting close them too, and vice versa - all
  four kinds ride the same grouping state)
- A note or aside block resets pov and message grouping behind it, the
  same courtesy a paper sheet takes (4.23), and its lines keep `/voice`,
  pacing, the typewriter reveal and a history entry like any drawn line -
  the grouping and the flourish are draw-time decoration
- `/journal <text>` draws nothing at all: no line, no history entry, no
  textbox pacing step. The line's text (after inline resolution and the
  translation lookup) is appended to the journal list instead, so a
  journal line leaves an open sheet or message thread alone - it behaves
  like every other non-drawing marker line
- One annotation marker per line is the intent; if an author combines
  them the first one on the line wins, the way every other mark does

#### Presentation

- Note: a sticky card - `--panel` background tinted toward `--accent`
  (`color-mix`, so a themed story stays themed), hairline border, soft
  shadow, a small rotation (-1.2deg) so it reads as a note stuck on the
  page; the story's own font carries the text; the bubble width rule
  (`max-width: 70%`) keeps it from spanning the column
- Aside: deliberately not a card - centred, italic, set in `--ui-font`,
  dimmed toward the background, slightly smaller than story text, with
  generous margins; it reads as the director's voice interrupting the
  scene rather than another document on it
- Both flourish once as they appear at `--node-enter-dur` (the note
  drops and settles into its rotation, the aside fades up); the global
  reduced-motion rule flattens them to instant with no JS branch, as in
  4.23; book and textbox presentations both carry them (4.21)
- History, rollback and the transcript show note and aside text exactly
  as they show any line's HTML (4.4); a journal entry never appears
  there - it was never on the page

#### The journal panel

- The `⋯` menu gains a **Journal** button beside Threads, and
  `index.html` a `journal-panel` section (panel head, close button, an
  `<ol>` list) in the same frosted language as the rest; the empty state
  is "No journal entries yet."
- The button's toolbar rule mirrors threads: `inRun()` and the story
  contains a journal line (the `storyHasThreads` scan shape over
  `storyData`, so a story that never files an entry never shows the
  button)
- `renderJournalList()` paints the entries in the order they were filed;
  it runs when the panel opens and from the same repaint sites as
  `refreshHistoryList`/`refreshThreadsList`, so an open panel stays live
  without ever painting a hidden one
- The list rebuilds exactly where history rebuilds: `clearView` empties
  it, and a replay, jump, rollback or shared-link restore re-files every
  entry whose line draws again - journal state lives and dies with the
  view, never in the state blob
- Testing hook: `?journal=1` parks the open panel for a headless dump,
  the `?stats=1` shape (4.3)

#### Compiler and tooling

- `patterns.py` gains `NOTE_PATTERN` / `ASIDE_PATTERN` / `JOURNAL_PATTERN`
  (anchored, text required) and all three join `STRIPPABLE_MARKERS`, so
  `unknown_markers` stays quiet; the lexer's whole-line branch for
  `/letter` grows to five markers, each emitting `{"t":"mk","k":...}` plus
  the remainder as a literal token - the text therefore flows through
  prose lint, `--translations` and every walker untouched, and
  `translate.py` needs no edit (the decision of 4.23 holds: the prose
  rides a literal token, not the marker's `v`)
- The `tokMk` arm of `schema/story.schema.json` adds the three kinds to
  the no-`v` list beside letter and handwriting
- `EXCLUSIVE_MARKERS` in `script.js` and `simulator.py` does not grow:
  all three carry text, so none is a whole-line command; the simulator
  needs no edit either - the text rides `lit` tokens like a letter
  line's, so a headless walk still prints it, and the filing itself is
  draw-time decoration the walkers never see
- No check rows: the start-line and one-per-line rules are inherent to
  the whole-line branch, so 4.1's registry sentence, the README Checks
  line and design 7's baseline are all unchanged

#### Demo and docs

- The annotations demo (a render fixture since 4.38's further cuts): a
  two-line sticky note closed by plain
  prose, a two-line aside closed the same way, then two journal entries
  with a closing line pointing the reader at `⋯` -> Journal; no colours,
  no links and no choice loops, so the baseline stays at four warnings
- README: the line-wide marker list and the marker table gain the three
  markers, and a `## Notes, asides and the journal` section lands under
  20 non-empty lines; 1.6's marker table in this file already carries
  the three rows

#### Ship shape

- Checks unchanged: registry 75, baseline warnings four, pytest 223
- static +5 over one new case (the case earns the no-captured-errors and
  status-hidden guards plus note grouping, aside grouping and journal
  entries, so the run moves 159 -> 164), over the demo node via `state()`
  and the `?journal=1` dump - no fixture node needed
- Drivers unchanged (main 62, textbox 20, the rest as they stand) unless
  a driver pins the `⋯` menu's button list, in which case only that
  assertion re-baselines; ruff, deno and the generator stay as they are;
  the §7 screenshot pass covers the two new blocks and the open panel

### 4.27 Chapter cards

When a live run walks into a new chapter, the page announces it: the
chapter's sticky label on a cover-frame card over a dimmed page, the
title card's visual language (4.25), holding for a beat while the
previous page still stands, then fading before the new chapter's first
line types. Presentation only - no IR fields, no config keys, no
frontmatter, no new translatable strings (the card carries `t(chapter)`
and nothing else) and no new checks: the registry stays at 75.

#### Trigger

- One guard in `renderForward`'s step loop, before `renderNode`: the
  draw announces (`announce`, a new third parameter, on by default), the
  run is live (`liveRender`) and not skipping (`!skipMode`), and the
  step's sticky chapter (`chapterForState`) differs from the chapter of
  the step behind it (`stepStates[i - 1]`; a first step compares against
  nothing, so a fresh start announces its opening chapter)
- Replays never announce: `restoreState`, popstate, jump-to-step, shared
  links and `?state=` dumps draw with `liveRender` false; the walks that
  run live - `start`, choices, inline picks, `resetStory` - are exactly
  the ones that enter a chapter
- `redrawForLanguage` is a repaint, not a walk: it passes `announce`
  false, so a language switch redraws the run without flashing the
  chapter the reader is sitting in; every other caller takes the default
- skip stays silent for the whole walk, and `stopSkipAtUnread` lands
  with the flag clear, so the node the skip stopped before announces its
  chapter if it changed
- an inline `exit` pick rides the loop it parked: the guard sees its new
  step against the one it followed, so a mid-page jump into another
  chapter announces like any other live step

#### Choreography

- The card owns the draw: `await showChapterCard(...)` sits before
  `renderNode`, so the announcement lands over the previous page and the
  new chapter's first line types only once it has faded; the await
  re-checks `renderGeneration` (the loop's own guard) before anything
  draws, so a wipe mid-hold never draws into the new view
- Timing mirrors the node entrance: fade in over `nodeTransitionTime`
  (`cardIn` from the title card), hold 1000 ms, fade out over
  `nodeTransitionTime`; the hold is a `wait()`, so skip's instant-wait
  and the drivers' virtual time price it like any other beat
- `showChapterCard` repaints the HUD as it appears, so the bar's chapter
  label and the card agree from the first frame; the card draws nothing
  else: no history row, no transcript line, no state, no URL
- `clearView` hides a card mid-hold and drops the input gate with it; a
  stale hold's pending waits resume into their generation check and
  touch nothing
- Reduced motion: the global rule (4.23) flattens both fades to instant
  with no JS branch - the beat stays, because the hold is the
  announcement rather than the motion; the drivers run under
  `--force-prefers-reduced-motion` and assert show and hide on that path

#### Input during the hold

- The veil covers the page, so the bar and the frozen choice records
  under it cannot be clicked while the card holds, and
  `advanceOrReveal` returns early on the holding flag: a click or
  Space/Enter during the beat can neither re-fire the pick that started
  the draw nor advance a node that has not drawn yet (the keys reach
  the same handler the veil cannot block). Panels and the modal sit
  above the veil and stay reachable

#### Presentation

- `index.html` gains `<div id="chapter-card" hidden aria-hidden="true">`
  beside the title screen: a full-bleed scrim (`color-mix` of `--bg`
  over the page) with the card centred in it
- The card is the title card's cover language at a smaller size:
  `--panel` ground, the accent hairline and inset second rule, the
  radius, a Literata `--font` heading around 1.5rem holding `t(chapter)`,
  no buttons and no other text; its layer sits over the story, sprites,
  bar and HUD but under the toast, the modal and panels, so an open
  panel still reads
- `cardIn` runs on show; a `.leaving` class swaps to a new `cardOut`
  (fade and a hair of drop) for the exit; book and textbox
  presentations both carry it (4.21)

#### What it is not

- No config key, no Settings row, no marker: a chapter card is what a
  `chapter:` change does, the way a sheet is what `/letter` does; a wave
  that needs the off switch can add `chapterCards: false` later
- No compiler, walker, simulator or pytest change: the label already
  flows through `t()` and the one-string lookup (4.9)

#### Demo

- `story/chapter-cards-test.md` (`chapter: First chapter`) points at the
  card the reader just saw and offers one choice into
  `story/chapter-cards-2.md` (`chapter: Second chapter`), whose prose
  names the label change and closes with the shared menu; no colours, no
  links and no choice loops, so the baseline stays at four warnings
- Hub: "How does a new chapter announce itself" under Visuals and audio,
  after the annotations entry
- README: the `chapter:` frontmatter row and the Configuration paragraph
  each gain a pointer, and a `## Chapter cards` section lands under 20
  non-empty lines

#### Ship shape

- Checks unchanged: registry 75, baseline warnings four, pytest 223
- static +4 over one new case (the case earns the no-captured-errors and
  status-hidden guards plus the card hidden in a dump and the demo prose
  drawn, so the run moves 164 -> 168), over the demo node via `state()`
- main re-baselines 62 -> 64 for two assertions after `title-start`
  (intro's `chapter: Welcome` announces itself, then the card is gone
  before the first choice); every other driver keeps its count - forced
  reduced motion flattens the fades and each hold prices as virtual time
  inside the existing budgets
- ruff, deno and the generator stay as they are; the §7 screenshot pass
  covers the card on the demo walk

### 4.28 Choice browsing

The reader can walk a choice list from the keyboard: the arrow keys move a
ring down the live choices, wrapping at either end, and `Enter` or `Space`
takes the one it sits on. The ring is focus itself - `button.focus()` plus
a `.browsing` class drawing the accent outline the Tab key already draws -
so a screen reader announces every move and the page learns no new visual
language. Presentation only: no IR fields, no config keys, no settings row,
no new UI strings and no new checks; the registry stays at 75.

#### The ring

- One branch in the `keydown` handler, ahead of the Space/Enter advance:
  `ArrowDown` and `ArrowRight` step forward, `ArrowUp` and `ArrowLeft` step
  back, both wrap, and the first press from no ring lands on the first live
  choice (on the last one when stepping back)
- Only `activeChoiceButtons()` ever rings - the live, enabled
  `.story-choice` set - so records, locked buttons, the redo button and
  buttons still in their fade-in window are all out: a replay can never
  ring a receipt
- The move stands down when the reader is not looking at the list: with the
  title screen up, or a panel or a modal open, the arrows keep their native
  scroll and ring nothing
- Focus rides with the ring, so Tab and the arrows agree on one element,
  and `focus()` scrolls a long list into view rather than ringing somewhere
  off the bottom

#### Taking the choice

- `Enter` or `Space` with a ring on a live choice (or a live choice already
  focused by Tab) activates that button and `preventDefault`s, so the
  browser's own activation cannot fire it a second time; with no ring the
  keys keep their current meaning - finish the reveal, follow the lone
  choice
- `1`-`9` still jumps straight to a numbered choice and the mouse is
  untouched; a pick freezes its block as a receipt on either pick path and
  drops the ring with it, and `clearView` clears any ring a wipe outlives
- The gate covers the frosted layers too, so the ring never moves behind an
  open panel, and `Esc` keeps closing that panel first

#### What it is not

- No config key, no Settings row, no marker: browsing is reading, not a
  feature of the story. No compiler, walker, simulator or pytest change -
  the runtime's input list (2.4) simply gains the arrows

#### Demo

- `story/keys-test.md` rings two authored choices of its own (the keyboard
  takes one, the mouse the other - an authored choice to a page the path
  has already read hides, so both land on siblings) plus the shared menu,
  and `story/keys-test-2.md` / `story/keys-test-3.md` name which input took
  the pick and close with the menu; no colours, no links and no choice
  loops, so the baseline stays at four warnings
- Hub: "How do I drive the choices from the keyboard" under Basics, after
  the text-input entry
- README: the reading list's `1`-`9` bullet gains the arrows, and a
  `## Choice browsing` section lands under 20 non-empty lines

#### Ship shape

- Checks unchanged: registry 75, baseline warnings four, pytest 223
- static +3 over one new dump case (the case earns the two generic guards
  plus one that reads the demo's own labels, so the run moves 168 -> 171)
- main re-baselines 64 -> 68 at the run's existing pick moment: the ring
  lands on the first live choice, walks on, walks back, and `Enter` takes
  the very button the click used to - the pick itself is identical, so
  every later step of the run is unchanged
- ruff, deno and the generator stay as they are; no screenshot pass (the
  ring is a focus outline)

**Numbering:** this wave takes 4.28.

### 4.29 Node transitions

A node's front matter names how it enters the page: `transition: fade`,
`drop`, `zoom` or `none`, over the `rise` the engine already draws by
default. The key is display only, the way `presentation` is (4.21): a
closed set read at load time, one value on the node entry, no config key,
no settings row and no new checks - the registry stays at 75.

#### Styles

- `rise` (default) - the fade and small rise every node has drawn since
  4.8; a node that names no style keeps it and keeps its exact markup
- `fade` - opacity alone, nothing moves
- `drop` - the node falls into place from just above, a page laid down
- `zoom` - the node scales up from 0.94 with the fade, a punchier beat
- `none` - no entrance at all: the node draws the way skip and reduced
  motion already draw, instantly
- every animated style runs over `--node-enter-dur` (the config's
  `nodeTransitionTime`) on the same `ease` curve and ends on
  `transform: none`, so no transform is left behind once it finishes (4.8)

#### Wiring

- `transition` joins `NODE_KEYS` beside `presentation` with the same
  closed-set check: a typo is a load-time build error naming the file and
  the value - not a registry check, and not a silent fall back to the
  default
- `NodeIR.transition` rides the node entry through emit, and the schema's
  enum carries the five values, so `story.json` validates what the loader
  accepted
- `renderNode`'s one guard (`!motionReduced()`, `!skipMode`, duration
  above zero) does not move; behind it the class list gains `enter-fade`,
  `enter-drop` or `enter-zoom` beside `node-enter`, while `none` and the
  default `rise` add nothing - a default node's markup does not change a
  byte, and `none` shares the reduced-motion path instead of needing its
  own
- the guard's meaning is unchanged: reduced motion, skip and a zero
  duration outrank whatever the front matter asks for, because the class
  is never added; replays and Back re-run the entrance as they always
  have (4.8)

#### What it is not

- No line-level spelling and no marker: the entrance belongs to the node
  the way `presentation` does; sheets, letters, notes and the toast keep
  their own entrances (4.26, 4.18)
- No config key: the duration already has one, and the style is per node
  by design - a story that wants one entrance everywhere stamps its nodes

#### Demo

- `story/transitions-test.md` (`transition: drop`) names the entrance the
  reader just saw and offers one choice into `story/transitions-2.md`
  (`transition: zoom`), which hands on to `story/transitions-3.md`
  (`transition: none`); each page closes with the shared menu, and the
  prose names the full set, since the walk shows three of the five; no
  colours, no links and no choice loops, so the baseline stays at four
  warnings
- Hub: "How does a page enter the screen" under Visuals and audio, after
  the textbox entry
- README: a `transition:` row in the frontmatter table and a
  `## Node transitions` section under 20 non-empty lines

#### Ship shape

- Checks unchanged: registry 75, baseline warnings four, no config
- pytest 223 -> 227: the invalid-value and lands-on-the-node pair beside
  `presentation`'s in diagnostics, plus the schema's accept/reject pair
- static 171 -> 175 over one dump case walking all three demo nodes: the
  case earns the two generic guards, plus one for the styled node's
  `node-enter enter-drop` and one for the `none` node drawing with no
  entrance class at all
- main stays at 68: every driver runs under forced reduced motion, so the
  guard keeps the class off every draw and the drivers cannot see a
  style - the dump is the runtime assertion
- ruff, deno and the generator stay as they are; no screenshot pass (the
  entrance is a keyframe, not a block)

**Numbering:** this wave takes 4.29.

### 4.30 HUD stat bars

`hud_bars: {<var>: <max>}` in config.yaml draws the listed vars as progress
bars in the bottom bar, beside the chapter label and the `hud:` text entries
(4.5 has the full rules). Display only and config-level like `hud:` itself:
no frontmatter key, no settings row, no build check - the registry stays at
75.

#### Demo

- `story/hud-test.md` opens at `coins: 12` with the bar reading `12/50`, and
  offers "Fill the bar to the stop" into `story/hud-2.md`, whose front matter
  sets `coins: 52` so the bar reads `50/50` - fill and value clamped
  together; both pages close with the shared menu, and the prose names the
  key, the clamp, the unset rule and the numbers-only rule
- config.yaml ships `hud: [score]` beside `hud_bars: {coins: 50}`, so one
  bar carries both forms: `score` reads as text once vars-test sets it,
  `coins` fills once effects-test or the demo hands some over
- Hub: "How do I show a stat as a bar" under Story state, after the
  score/number entry
- README: a `hud_bars` paragraph in Configuration under the `hud:` one, and
  a `## HUD stat bars` section under 20 non-empty lines

#### Ship shape

- Checks unchanged: registry 75, baseline warnings four, no config
  validation
- pytest stays at 227: config.yaml never enters the compiler pipeline
- static 175 -> 179 over one dump case on `hud-test`: the case earns the
  two generic guards, plus one for the bar drawing `12/50` at a 24% fill,
  plus one on an existing varless dump for the bar staying out while
  `coins` is unset
- main stays at 68: the drivers never set `coins`, so no bar enters their
  flow; `renderHud`'s plumbing is already theirs to assert and the dump
  carries this feature's markup
- ruff, deno and the generator stay as they are; no screenshot pass (the
  dump is the headless render of the bar)

**Numbering:** this wave takes 4.30.

### 4.31 Line-precise history jump

A history entry from an earlier step lands on the exact line you clicked,
the way a same-step rollback already does (4.4, P12): cross-step jumps and
same-step rollbacks are one activation path now - the snapshot at or before
the line, one `restoreState()` call with the rollback gate armed, the replay
redrawing the prefix and parking with that line as the last one drawn. Each
press then draws one more line, so the walk picks up from the landing.

#### What changed

- `jumpToStep` disappears: every jumpable row calls `rollbackTo(index)`,
  which already finds the right snapshot, carries the history prefix and
  parks the walk; only the row's tooltip differs - "Jump back to this line"
  across a step, "Rollback to this line" within one
- The panel repaints at the park - the refresh a rollback already triggers -
  instead of when a walk that no longer completes used to finish
- Everything a jump already promised stays: the URL push, browser Back
  through it, no meta grants, `read` untouched, and the newest row inert

#### Demo

- `story/jump-test.md` reads as a handful of lines and hands on to
  `story/jump-2.md`, whose prose sends the reader into the History panel to
  click any line of the last page - the landing stops on it, one press per
  line from there; both pages close with the shared menu
- Hub: "How do I jump back to an exact line" under Story state, after the
  saves and back button entry
- README: the History control's line rewritten to the exact-line promise,
  and a `## Line-precise jumps` section under 20 non-empty lines

#### Ship shape

- Checks unchanged: registry 75, baseline warnings four; pytest stays at
  227 and static at 179 - the feature is a click and no dump URL can
  perform one, so the driver carries the runtime assertion
- p3b 35 -> 36 (main stays at 68): the jump gains one check - the replay
  parks on the clicked line with the step's choices not yet drawn - and one
  press walks the park out before the flow picks a choice; the fixture
  steps are all single-line, so the park before the choices is the
  precision the fixture can show
- ruff, deno and the generator stay as they are; no screenshot pass (the
  landing is a click, not a block)

**Numbering:** this wave takes 4.31.

### 4.32 Toolbar relevance and the settings bench

The top bar reads in one canonical order and shows only what can act; the
bottom bar follows the state move instead of the finished draw; Settings
gains the options readers asked for and a reset row that explains itself.
The bar and HUD work is presentation only; the settings rows are reader
preferences persisted in `settings.v2` like the rest. No IR, no config
keys, no checks: the registry stays at 75.

#### The bar (issues 3, 4, 8, 9)

- The HUD repaints when the blob moves - every choice, advance, inline
  pick, pop, rollback, jump, load and restart calls `renderHud()` as the
  state lands, not when the draw finishes. A reader sees the new chapter
  and stats the moment the pick happens instead of after the text has
  typed itself out; the draw-end call stays as belt-and-braces and the
  chapter card's first-frame call (4.27) stays as it is
- Bar order is canonical and re-asserted on every relevance pass: Back,
  Rollback, History, Skip, Stats, Save, Settings, `⋯`. The four movers
  cross the way 4.25 describes; Threads, Journal, Share and Title never
  promote - they live in the `⋯` menu for good, hidden while irrelevant.
  The bar tops out at eight buttons instead of twelve
- The `⋯` toggle hides whenever its menu would show nothing: on the
  title screen that is always (4.22's rule, now a consequence instead of
  a special case), and early in a run before any parked rule turns true it
  is the same. Irrelevant parked buttons are hidden rather than disabled,
  so an empty menu cannot sit behind a visible toggle
- The Journal rule grows a live half: the story must carry journal
  markers AND at least one entry must have been read, and the draw
  re-runs relevance when a line lands a journal entry - the button
  arrives with its first entry instead of promising an empty panel
  (4.26's "No journal entries yet." stays for the panel itself)

#### The settings bench (issue 7)

- Eight new rows join the panel. Every one defaults to null = follow the
  story's config, and an explicit choice persists in `settings.v2` with
  the rest - the reader overrides the author's default the way text speed
  already does:

| row | control | default and reach |
|---|---|---|
| Presentation | select: Auto / Book / Classic textbox | Auto = today's behaviour (`node.presentation`, then `config.presentation`); an explicit choice outranks both |
| Type lines one at a time | checkbox | follows `config.typewriter` until touched |
| Save progress automatically | checkbox | follows `config.autosave` until touched; off stops the writes and hides boot Continue |
| Chapter announcements | checkbox | on; off skips the 4.27 card while the HUD still updates |
| Transition speed | slider 0-100 | 100 = the story's configured timings, scaling node, fade, weather and background transitions together; 0 swaps instantly. Reduced motion (4.8) still outranks it |
| Blip volume | slider 0-100 | 100 = today; scales `/voice` blips under the master volume and mute |
| Accent colour | colour input | the story's `theme.accentColour` until touched; every accent surface follows, and text on accent picks by luminance (4.33) |
| Story font | select: Story default / Sans-serif / Monospace | the story's `theme.font` until touched; the UI font never moves |

- The panel groups under short headings so the nineteen rows do not read
  as one wall: **Reading** (text speed, font size, language),
  **Presentation** (presentation, typewriter, auto read, timed choices,
  reduce motion, transition speed, chapter announcements, autosave),
  **Choices** (compact, wide), **Audio** (volume, blip volume, mute),
  **Look** (high contrast, accent colour, story font), **Resets** (the
  button grid at 4.25)
- Config stays the author's default at every level: a story shipping
  `presentation: textbox` still opens there for a reader who has not
  chosen, and a reader who has wins, kill-switch style (4.5's timed
  choices precedent)

#### Demo

- `story/settings-test.md` exercises two of the new rows in prose; its
  pinned strings stay verbatim (4.20)
- README: `## Defaults and resets` gains the new rows and the reset
  button grid; the Presentation row also joins `## Presentation modes`

#### Ship shape

- Checks unchanged: registry 75, baseline warnings four
- pytest: settings-defaults assertions grow with the new keys (exact
  count at ship)
- static: presence checks for the new rows, the group headings and the
  button grid; the toolbar-scope and title-bar assertions re-baseline
  against the canonical order and the parked four (count at ship)
- drivers: modes asserting toolbar layout or the settings panel
  re-baseline where the assertions moved (recorded at ship); no expected
  change to the pick-driven counts
- ruff, deno and the generator untouched; the §7 screenshot pass picks up
  the regrouped settings panel and the shorter bar

### 4.33 Reading surface polish

Four fixes on the reading surface itself - accent text contrast, centred
title buttons, timeout picks freezing their receipt, and the letterboxed
background asset - plus the scroll-follow bug whose spec moved to 4.8.
No IR, no config keys, no checks: registry 75, pytest 227.

#### Accent surfaces read dark (issue 1)

- Every control that paints `--accent` behind its text takes a text
  colour chosen by the accent's luminance: a light accent (the shipped
  lilac `#c4b5fd`) uses `--dark-text`, a dark accent uses the light text
  colour. The four `color: #fff` sites go (buttons, hovers, focus fills,
  the title screen), one shared rule decides
- The same luminance rule is what makes the reader's accent override
  (4.32) safe: any colour they pick keeps its buttons readable

#### Title buttons centred (issue 2)

- Story choices were already centred (inset plus `text-align: center`);
  the title screen's menu buttons were the left-aligned ones. They centre
  now, matching the choices, and 4.25's table-of-contents phrasing is
  already gone

#### Every pick path freezes its receipt (issue 6)

- A click, `1`-`9`, ring plus Enter and auto-follow already freeze the
  block: the taken choice keeps `.selected`, `unselectChoices()` disables
  and greys the rest. The timed-out pick did not - `fireCountdown` went
  straight into the transition - so the old choices stayed live-looking
  under the new page. It freezes the same way now, from the index the
  countdown already holds, and 4.28's promise ("a pick freezes its block
  as a receipt on either pick path") holds for every path

#### The background fills the viewport (issue 10)

- The CSS was never the problem: `#scene-image` is fixed, inset 0,
  `background-size: cover`. The shipped `demo-room.png` is letterboxed -
  90 uniform rows on top, 80 on the bottom - so `cover` faithfully fills
  the screen with a strip of picture and bars of its own. The asset gets
  cropped to its content rows; no CSS change, and the intro and
  images-test pages re-checked at full height

#### Scroll follow (bug; mechanism at 4.8)

- The follow re-engages from the reader's own scroll position instead of
  measuring the gap after an append, so a long paragraph or a whole
  choice group landing after a pause still tracks to the bottom; 4.8's
  Scroll follow bullets carry the mechanism

#### Demo

- No new pages: every fix shows on the existing ones (title screen,
  timed choices, images-test); prose unchanged

#### Ship shape

- Checks unchanged: registry 75, warnings four, pytest 227
- static: unchanged unless centring moves a title-layout pin (at ship)
- drivers: the timed mode gains the receipt assertion (a timeout pick
  leaves `.selected` on the taken button and none active); title-bar and
  textbox modes re-baseline if the centring moves a layout assertion (at
  ship)
- ruff, deno, generator untouched; the §7 screenshot pass re-shoots the
  title screen and images-test

### 4.34 History search and formatting

The history panel gets a live search box and reads as a list instead of a
wall; the jump and rollback behaviour 4.4 and 4.31 gave it does not move.
Presentation only: no IR, no blob change (rows are rebuilt at draw), no
checks - registry 75.

#### Search

- A search field sits under the History heading: rows filter live on a
  case-insensitive substring of the row's text, a chapter heading hides
  when nothing under it matches, and "No lines match." appears when the
  filter empties the list. A clear button empties the field; `Esc` still
  closes the panel first, per 4.28's gate
- The filter is display-only: jumps, rollback targets and the snapshots
  behind them are untouched - a hidden row is reached again by clearing
  the field

#### Formatting and scroll (issue 5)

- Rows separate with a hairline, long words wrap instead of stretching
  the panel, and a jumpable row highlights on hover as well as underline;
  the row you are on keeps the accent bar and the "you are here" pill
  (4.22)
- Your own picks read as picks: a row drawn from the standing response
  echo carries `.history-echo` - the flag rides the in-memory entry at
  record time, nothing in the blob - and renders as an accent-tinted chip
  instead of prose
- The panel owns its scroll: `overscroll-behavior: contain` stops the
  wheel chaining to the story behind it, a thin scrollbar shows whenever
  the list overflows, and the stick-to-bottom rule (4.22) - follow new
  lines only when already at the bottom - is unchanged

#### Demo

- `story/jump-test.md`'s prose gains one line pointing at the search
  field; every pinned string stays verbatim (4.20)
- README: `## Rollback` gains the search and echo-chip line

#### Ship shape

- Checks unchanged: registry 75, warnings four, pytest 227
- static: +presence checks for the search field and the echo class
  (count at ship); jump-test's pins stay, the added line joins the dump
- drivers: jump and rollback modes re-baseline only if they assert row
  classes (at ship); no count change expected
- ruff, deno, generator untouched; the screenshot pass can show the
  filtered panel

### 4.35 Keyboard affordances

Two ways to see the keyboard: digit badges on the choices `1`-`9` would
take, revealed by pressing Alt; and a shortcut overlay listing every
binding the runtime owns. Presentation only - no IR, no config key, no
settings row (Alt is a session toggle, nothing persisted): registry 75.

#### Choice key hints

- Pressing `Alt` alone toggles `body.hints-on` (`preventDefault` so the
  browser's menu bar does not steal it); the state is session-only and
  resets on reload
- While on, each of the first nine `activeChoiceButtons()` carries a
  small digit badge - a real `<span class="key-hint" aria-hidden="true">N</span>`
  before the label, so screen readers keep hearing the label alone. The
  numbering reads the same list the `1`-`9` handler reads (4.28), so a
  badge can never disagree with its key; a tenth choice gets no badge and
  no key
- Badges refresh wherever the live set changes - render, pick freeze,
  enable window - and their pill takes the accent-contrast rule (4.33).
  `1`-`9` itself is unchanged (4.28)

#### Shortcut overlay (feature)

- `?` opens the overlay from anywhere the story has focus, and a
  **Keyboard shortcuts** button in Settings opens the same one for
  readers who never guess keys. It is a `.modal`, so `Esc` closes it and
  4.28's input gate stands down the arrow ring behind it
- The table is data, not markup: one `KEYS` array in the runtime - Space
  / Enter (advance or take the ringed choice), `1`-`9` (pick that
  choice), arrows (walk the choices), `Esc` (close), `Ctrl/Cmd+S`
  (quicksave), `Ctrl/Cmd+Z` (rollback), `Alt` (choice key hints), `?`
  (this overlay) - rendered into the panel, so a future binding adds one
  line and cannot drift from the handler
- Frosted-panel language like the rest; focus moves in and returns to the
  page on close

#### Demo

- `story/keys-test.md` (4.28's page) gains prose pointing at Alt and
  `?`; its pinned strings stay verbatim
- README: `## Choice browsing` gains the Alt line, and a new
  `## Keyboard shortcuts` section under 20 non-empty lines names the
  overlay and its trigger

#### Ship shape

- Checks unchanged: registry 75, warnings four, pytest 227
- static: +presence checks for the overlay markup and the Settings
  button (count at ship); keys-test's pins unchanged
- drivers: `main` gains the badge assertion at 4.28's ring moment (hints
  on: nine badges whose digits match the live set; off: none) - count at
  ship
- new UI strings (overlay title, row descriptions, the Settings button)
  rise as untranslated in `fr.po`; `--check-translations` still fails
  only on errors
- ruff, deno, generator untouched; the screenshot pass shows the overlay
  and the badges

### 4.36 Previously picked choices

A choice the run has already taken shows a mark when it is offered again:
revisit loops and hub returns stop feeling like Groundhog Day.
Presentation only - the mark derives from what the blob already records,
so no field, no schema change, no Python change: registry 75.

#### The mark

- The derivation: for every step `i` where `state.picks[i]` is a number,
  that pick entered step `i` from `(state.path[i-1],
  state.variants[i-1], state.picks[i])` - the leaving node, its variant
  and the choice's index in that variant, exactly `usedKey`'s triple
  (2.2; 4.4's echo reads the same record). The renderer builds that key
  set once per draw and stamps `.story-choice.picked` on any live choice
  whose key is in it
- The badge is a `✓` pill after the label: accent-tinted like the history
  "you are here" pill, glyph `aria-hidden` so the label still reads
  alone
- Scope: node choices. A `return` pop records no pick (2.2: "the pop is
  no pick"), so a return choice never wears the mark; inline picks carry
  their own records and can join later without a blob change
- The mark is not a consumption: `once` still hides, `menu:` copies
  still hide on visit, and a mark can sit on a choice that is perfectly
  live - it says "you took this before", it does not stop you taking it
  again

#### Demo

- `story/marker-test.md`, `revisit: true`: two choices and a return edge;
  the second visit shows the taken one badged while the other stays live.
  Hub: "How do I show a choice I already took" under Story state. README:
  a `## Previously picked choices` section under 20 non-empty lines

#### Ship shape

- Checks unchanged: registry 75, warnings four (the demo loop stays
  escapable through the shared menu)
- pytest stays at 227 - nothing on the Python side; static cannot see a
  mark on a fresh load, so the assertion rides the driver: main gains the
  marker walk (pick, return, assert the badge and the live sibling) -
  count at ship
- ruff, deno, generator untouched; the screenshot pass shows the badged
  revisit

### 4.37 Save slot previews

The slot row previews where you were, not just what the stage looked
like: an excerpt of the line you were reading, the chapter you were in,
and a thumbnail that never comes out as a blank swatch. The payload
fields are additive and slots written by older builds render as they
always did; the payload and row bullets live at 4.4, this is the wave
record. Registry 75, pytest 227.

#### What a row shows

- `slotPayload` gains `excerpt` (the newest history row's text, plain,
  capped around 140 chars) and `chapter` (`chapterForState` at save
  time); both ride the save envelope beside `thumb` and `title`
- The row reads `Slot i - <title>`, then `<chapter> - <excerpt>`, then
  the steps/playtime/saved line (4.4); a slot without the new fields
  skips the middle line
- `captureStage` gains a text fallback: with no scene image and no
  sprites it draws the excerpt into the 160x90 swatch - wrapped, theme
  text on the stage colour - instead of shipping a flat rectangle, so a
  text-only page previews as itself
- Restore ignores the new fields the way it ignores `thumb`:
  `sanitizeState` rebuilds from what it knows

#### Demo

- `story/back-save-test.md` tells the reader to save and re-open the
  panel; its pinned strings stay verbatim (4.20)
- README: the saves line gains the excerpt and chapter promise

#### Ship shape

- Checks unchanged: registry 75, warnings four, pytest 227 (the payload
  is runtime JS; `sanitizeState` already rebuilds past unknown fields)
- static: the save-row text pins re-baseline against the new middle line
  (count at ship)
- drivers: modes asserting save-row contents re-baseline (at ship)
- ruff, deno, generator untouched; the screenshot pass shows a filled
  row and a text-fallback swatch

### 4.38 Demo diet - fewer pages, shorter pages

The demo hub had grown to 50 entries and some pages read as walls. This
wave cuts what nothing points at and tightens what stays; every anchor
the battery and the README lean on survives, or is re-pointed in the
further-cuts record below. 4.20's rules hold
throughout - pinned strings verbatim, the prose around them is the free
variable.

#### Cuts (50 -> 48 entries, four files deleted; the push and marker demos added two)

- `story/effect-test.md` ("How can I apply text effects") - the marker
  gallery duplicates the README's `## Markers` documentation, and effects
  already run live on `story/effects-test.md` (choice effects, `/set`,
  `/if`)
- `story/pov-test.md` ("How to make POV explicitly clear") - `/pov`,
  `povColours` and `povStyle` stay documented in README and config; no
  driver, static pin or README link touches the page
- `story/background-effects.md` ("How can I add extra background
  effects") - absorbed by `story/scene-atmosphere.md`; the weather cycle
  it leaned on moved to the media fixture with the further cuts below
- `story/flags-unlocked.md` ("Open the page only a flag can reach") - the
  conditional menu-entry demo; `if:` on choices and `choices_from` are
  both documented, the live example goes. This is the veto-able one: say
  the word and it stays
- Each target is linked from the menu only (checked against the inbound
  graph), so entry and file go together - `unreachable_nodes` is an
  error, no orphan lingers - and `not-done`, the deliberate
  `invalid_links` warning, stays (README documents it at the Checks
  section)

#### Optional further cuts (your call; churn named - taken in full)

| entry | churn if cut |
|---|---|
| `weather-test` | static pins move; confirm `/weather` stays covered by the media fixtures |
| `messages-test` | static pins move; confirm `/msg` stays covered by the msg fixtures |
| `stats-test` | static pins move; the Stats panel itself keeps working from the bar |
| `timed-demo`, `annotations-test`, `ambience-test`, `sprites-test`, `storylet-hub`, `voice-test` | one README pointer line each; the feature sections keep documenting the feature |
| `jump-test`, `settings-test`, `back-save-test` | keep: 4.34, 4.32 and 4.37 lean on these pages |

#### Further cuts (48 -> 39 entries, eighteen files gone)

All nine optional entries went, plus what the inbound graph forced:

- Deleted: `weather-test`, `messages-test`, `stats-test`, `ambience-test`,
  and the whole `timed-demo` chain (`timed-safe`, `timed-loot`,
  `timed-loss` - unreachable once the hub went, so their three ending
  gallery images go too). Coverage moved with the churn the table named:
  the media fixture gained a `/rain` line and the media driver asserts
  the canvas (14 -> 15), `/message` rides the msg fixtures, `timeout`
  rides p3c, the Stats panel rides p3b, `/ambience` rides the media
  fixture
- Relocated into `tests/render/fixtures.py` so the battery keeps every
  count: `sprites-test`, `voice-test`, `annotations-test` (the static
  journal pin reads it there) and the storylets quartet
  (`storylet-hub`, `storylet-vendor`, `storylet-guard`,
  `storylet-sky` - the pool only ever fired from the hub)
- The translations driver's menu-label assertions swap off the cut
  "How do I make the text type itself" onto "How do I hold items in a
  list" - that target stays unvisited in the run, so the copied choice
  stays visible - and `fr.po` trades the msgid for the new label's
  msgstr
- README: six pointer lines go (timed, storylets, sprites, voice,
  ambience, annotations); every feature section keeps its prose. The
  baseline stays four warnings and reachability ships 87/87

#### Shorter pages (the wall-of-text pass)

- The rule: no demo node over about 18 non-empty body lines - a
  three-line concept beat, one live demonstration, menu out. Every string
  a driver or static pins stays verbatim (4.20)
- Rewrite list, body lines today: `thread-test` 54, `conditions-test` 37,
  `weave-test` 28, `unlock-test` 23, `weather-test` 21,
  `line-effects-test` 21, `back-save-test` 20, `scene-atmosphere` 20,
  `messages-test` 20, `divergence-test` 20, `settings-test` 19; chain
  sub-pages follow their parent (`thread-after`, `weave-after`,
  `expressions-gate`)
- static pins that quote rewritten prose move with the text - the count
  does not move, the strings do - and every `clickChoice` label the
  battery uses is in the protected set, verbatim

#### Ship shape

- Baseline warnings stay four: no cut touches colour-test, the menu's
  `not-done`, the hub's loop or divergence-test
- README: none of the four Tier-1 cuts had a `story/` pointer line, so
  no README text is lost; `fr.po` prunes the deleted pages' msgids if
  `--check-translations` objects to the obsoletes
- generator, pytest and the registry unchanged; node reachability
  re-counted at ship (102/102); driver counts hold - no label the
  battery clicks is cut
- 4.20 stays true as written: its rules are about pinned labels and
  prose, both preserved

**Numbering:** this wave takes 1.12 and 4.32 through 4.38.

### 4.39 Messaging lifecycle - sends, edits, deletes, replies, reactions and continuity

`/message` draws a bubble and `/message-unsent` draws a faded one, but a
bubble is immutable once it lands and the thread resets at every node:
nothing ever sends, edits, deletes, quotes or reacts to it, and a later
scene cannot pick the conversation up. This wave gives the thread the
verbs a real messaging app has - sends that resolve a typing indicator
by name, edits, deletes, replies, reactions - plus the furniture around
them: day and time dividers, read receipts, a recap that pulls the last
messages of an earlier scene back on screen, and a new-messages pill.
Markers act on a message in the thread - the nearest one by default, a
named older one under `/target` - and a picture can ride in a bubble.
Presentation and validation only: no frontmatter, no config keys, no
CLI flags, and no new IR token kinds - everything rides the existing
`mk` records and literal tokens.

**Numbering:** this wave takes 4.39.

#### Syntax

Line markers, alone on their line. The first six act on the nearest
preceding message the same node drew (or the one a `/target` names);
the last four extend or dress the thread around them:

| Marker | Meaning |
|---|---|
| `/edit <text>` | replace the nearest sent message's text and tag it `(edited)` |
| `/delete [text]` | tombstone the nearest message; `text` is the tombstone the reader sees in place of the fixed line. An unsent message never went out, so it vanishes instead (text with it is an error) |
| `/react [<name>]<emoji>` | reaction chip on the nearest sent message: the emoji plus the reactor's name. `name` defaults to the part's pov |
| `/reply [<anchor>]` | the nearest message becomes a reply: a quote of the anchored message sits at the top of its bubble, or of the message before it when no anchor is named |
| `/target <anchor>` | point every later event at the message that `/anchor` named instead of the nearest one, until the next line draws a message |
| `/message-deleted <name> [text]` | draw a tombstone attributed to `name` directly, no message above it needed - the flashback form |
| `/recap [n]` | push the last `n` messages of the session's saved thread back onto the screen (default 2) - the conversation picked up later |
| `/day <label>` | centered day divider between messages (`Yesterday`); it ends a message run the way prose does |
| `/time <label>` | a lighter centered time stamp (`11:02 PM`) |
| `/read` | flip every message of yours on screen from `Delivered` to `Read` |

Inline, on the message line itself:

- `/image <file>` attaches `site/images/<file>` to the bubble and the
  rest of the line is its caption; it rides a `/message` line to pick the
  sender, or speaks as the part's pov (or the line's `/pov`) alone
- `/edited` tags the line `(edited)` without touching its text; alone on
  its line it tags the nearest message instead

Everything after `/edit` and `/delete`, everything after a
`/message-deleted` name, everything after an `/image` file and
everything after a `/day` or `/time` marker is ordinary prose: inline
markup, `{subs}` and the translation table work on it exactly as on a
`/note` line - the payload rides literal tokens beside the marker
(4.26). The two chrome strings are engine constants rather than msgids:
`(edited)` and `This message was deleted`; only an author's own
`/delete <text>` or `/message-deleted <name> <text>` reaches
`messages.pot`.

A reaction takes one or two fields - a lone emoji, or a `[\w-]+` reactor
then the emoji: `/react 👍` and `/react Alice 👍` parse, and anything
else (a lone name, a name after the emoji, a third field) fails the
build at lex with its line, the way a malformed effect does.

**Resolution.** A `/message <name>` line draws `name`'s bubble
directly, unless `name` has a typing indicator up - then it resolves
that indicator in place instead. Resolution matches by name, so several
people can type at once and a send still lands on its own indicator
while other messages arrive over it; `/target` never redirects it. With
`text` the resolved message says `text` (replacing any draft); bare it
sends the draft as it stands. A bare line whose name has no
draft-bearing indicator up fails the build - there would be nothing to
send.

#### State machine and targeting

One life per message, walked by the new `message_events` check over the
source lines of each variant. The walk keeps the chain of drawn
bubbles, which events address by position, beside a name index of the
typing indicators still outstanding, which sends address by name:

```
drawn:   (none) --/message, /image--> sent --/edit--> sent (edited)
         (none) --/message-unsent <name> [draft]--> unsent
         (none) --/message-deleted--> deleted          (terminal)
         sent --/delete--> deleted
         unsent --/delete--> vanishes (it leaves the thread)
         unsent --/message <name> [text]--> sent       (resolves in place)
         no indicator --/message <name> <text>--> sent (draws fresh)
```

- Events address the nearest preceding message of the same node's draw;
  prose, notes, sheets, day and time dividers in between never move the
  target. An `/anchor` right after a message names it, and a
  `/target <anchor>` line points every later event at that named message
  until the next line draws a message, which re-centres events on
  itself; a `/reply`'s own anchor picks what its quote shows, not what
  the reply acts on
- A send is name-keyed instead: `/message <name>` resolves that name's
  outstanding indicator wherever it sits in the chain, leaving the
  nearest pointer where it was (the bubble's own state flips unsent ->
  sent when it was the nearest), and `/target` never redirects it. With
  no indicator outstanding the line draws fresh, as it always did
- `message_events` (error) rejects: a bare `/message <name>` with no
  draft-bearing indicator of that name outstanding, a `/message-unsent`
  for a name already typing, an indicator with no draft left
  outstanding when its walk ends (a draft may dangle - the scene cuts
  away mid-typing), `/edit`, `/edited` or `/react` on anything but a
  sent message (`/edited` riding its own message line is that message's
  property, not an event), a `/delete` with no message, on a tombstone,
  or carrying text for an unsent one, a `/reply` with nothing earlier
  to quote, a `/target` whose anchor drew no message, and a `/read`
  with none of your messages proven on screen (a recap or a branch
  merge leaves that unknown, and unknown passes). While a target
  stands every event resolves against the message it names rather than
  the nearest, so the check tracks that message's state beside the
  nearest one's. It walks `/if` branches and `/choices` threads from the
  state at their entry and merges at their end, so branches that
  disagree - on a state, or on which message a target names - leave it
  unknown and later events stay unflagged until a fresh message
  re-establishes it
- `/recap` samples from outside the walk - the session's saved thread -
  so it leaves the nearest-message state unknown exactly like a branch
  merge, and its `n` parses at lex into `v` (`[1-9]\d*`, defaulting to
  2 when bare): later events stay unflagged until a fresh message
  re-establishes the target
- `anchor_unknown` grows with it: the `at` a `/reply` or `/target` names
  is a choice's `at` as far as it is concerned - checked against the same
  variant rather than a jump's target - so a typo'd anchor still fails
  the build
- At runtime an event whose message never drew (display landed past it, a
  branch hid it) does nothing, and a `/target` or `/reply` whose anchor
  named no message leaves the default target in place

#### Rendering

- Every bubble carries its author in a `data-pov` attribute, so events
  can restyle and quote without re-deriving it; the nearest message and
  the one before it live on the render context (they survive prose
  lines, which only end the merge run), the outstanding typing
  indicators live there too as a map keyed by case-folded name, each
  `/anchor` records the message drawn immediately before it, and a
  `/target` parks what its anchor named on the context as the event
  target until a message line clears it
- A send resolves in place through the map: an outstanding name's bubble
  loses the `unsent` class and its faded background, the pov colour and
  the readability check come back (the CSS transition carries the swap),
  the payload swaps the draft's text when there is one, and the dots end
  with the class. The line draws nothing of its own: it rewrites the
  indicator's history entry from the live bubble and flags that entry
  sent
- `/edit` rewrites the bubble's caption, drops any old tag and appends
  the fixed `(edited)` line - small, muted, right-aligned under the text;
  an image bubble edited gains the caption under its picture
- `/delete` on a sent message replaces the bubble's content with the
  tombstone (payload or the fixed line) behind a `deleted` class that
  drops the pov colour to a neutral surface; on an unsent one the bubble
  leaves the flow entirely - the author line it introduced goes with it
  and grouping falls back to the message above, so the next message
  joins the run the indicator interrupted
- `/reply` prepends a quote block: the quoted author's name in their pov
  colour over the quoted text, snapshotted at reply time, so a later edit
  or delete of the original never rewrites the quote
- `/react` appends a chip row - emoji plus the reactor's name in their
  pov colour - and the same emoji from the same reactor twice is one chip
- `/image` puts an `<img>` above the caption inside the same bubble, so a
  picture bubbles, merges and records like any other message
- `/day` and `/time` draw as centered divider lines in the flow, outside
  the thread container: day carries hairlines either side of its label,
  time is the quieter one. Both end the merge run like prose and neither
  moves the event target
- Messages of yours (the part's `message-pov`, else its `pov`) carry a
  muted status tag under the newest one - `Delivered`, flipping to
  `Read` when `/read` runs. A later message of yours starts at
  `Delivered` again, and other people's messages never show one
- `/recap [n]` samples the session's history entries - flagged sent,
  not a recap copy, still holding html - oldest first, and draws them
  as bubbles at the head of the thread. The log rides the session the
  way the history panel does: a reload starts it fresh and a recap
  after one degrades to nothing
- A message landing while the reader has scrolled up does not yank the
  view: a "new messages" pill floats over the thread and tapping it
  returns to the bottom. At the bottom, arrivals follow as they do
  today
- A message line stashes the history entry it pushed and flags it `msg`
  (`sent` or `unsent`); every event rewrites that entry's html from the
  live bubble, and a vanished indicator empties its row (the row stays -
  the rollback snapshot under it is what a jump restores). A recap copy
  flags `recap` beside `msg`, so a later recap never samples its own
  copies and an emptied row never samples at all. An open transcript
  re-renders after an event
- Events write no state, so rollback, saves, shared links and the parity
  walks need nothing new: replay redraws the message and re-runs its
  events, landing on the same html

#### Compiler and tooling

- `patterns.py` gains `EDIT`, `EDITED`, `DELETE`, `REPLY`, `REACT`,
  `TARGET`, `MESSAGE_DELETED`, `IMAGE`, `RECAP`, `DAY`, `TIME` and
  `READ` patterns; all twelve join `STRIPPABLE_MARKERS`, so
  `unknown_markers` stays quiet (the wave's `/send` never lands -
  resolution rides `/message`). The lexer gets whole-line branches
  beside `messageTitle` for the ten line markers: prose payloads
  (`/edit`, `/delete`, a `/message-deleted` tail, `/day`, `/time`) ride
  literal tokens beside the mk, the `/note` rule, while `/react`,
  `/reply`, `/target`, `/read` and `/recap`'s optional count parse
  there - a malformed field or a bare required payload fails at lex
  with its line, the way a malformed effect does - and two spans beside
  `/message` for `/image` and `/edited`
- The schema's `tokMk` learns `who` (reaction reactor) and `at` (the
  anchor a `/reply` or `/target` names) and its no-`v` list becomes
  `letter`, `handwriting`, `note`, `aside`, `journal`, `edit`, `delete`,
  `reply`, `target`, `day`, `time` and `read` - their payloads are
  literal tokens, or nothing at all - while a `/recap` always rides `v`,
  defaulted to 2 at lex when bare, and `docs/ir.md`'s `mk` row names
  both keys
- `message_events` joins the registry beside the message checks: the
  registry holds **77 checks**, and 4.1's sentence, the README's Checks
  line and `test_cli`'s verdict regex move with it. `missing_images`
  learns to scan lines for `/image` the way `missing_sfx` scans for
  `/sfx`, so a missing picture fails the build naming its line
- The simulator draws what the browser draws: the event markers and
  `/read` join the exclusive set and add no line of their own to a walk,
  a recap replays the last `n` sent messages the walk has drawn, day and
  time print their label as their own line, a tombstone line speaks as
  its `name` where pov colours are assigned, and no event writes state,
  so the parity test gains no new asymmetry
- `--translations` needs no edit: payloads already ride literal tokens
  and `Messages.body` drops the empty key a payload-less marker makes

#### Demo and docs

- `story/messages-test.md` opens from the hub under Visuals and audio
  ("How do I write a chat with edits and reactions") - the first page in
  `story/` to use `/message` at all: your own send resolving out of its
  typing phase, two other people typing at once with their sends landing
  out of order by name, your indicator surviving incoming messages that
  pass over it, an indicator four incoming messages later resolved by
  name after a `/target`, a bare draft sent bare, a message edited into
  its `(edited)` tag, a `/target` reaching back past replies to edit an
  older message, one delete to the fixed tombstone and one to its own
  text, a `/reply` quote, two reaction chips (named and default), a
  picture with a caption, a pure indicator vanished by `/delete`, two
  `/message-deleted` flashback tombstones (fixed and custom), day and
  time dividers mid-thread, `/read` flipping your messages, and a
  second node opening on `/recap` with the last two messages of the
  first
- README: `## Messaging` section under 20 non-empty lines, ten marker
  table rows, the line-wide list grows by the ten line markers, TOC
  regenerates at 50 entries
- design 1.6's line-only table gains the ten rows; the inline pair is
  documented here and in the README's table

#### Ship shape

- Baseline warnings stay four: no colour pair, no bad link, no `/set`
  under an `/if` on the new page; a `choices_from` page joins the
  escapable-loop set as one more of that same warning type
- registry 77 in all three places (4.1, README, `test_cli`)
- pytest green with new `message_events` cases, generator exit 0 with
  the four baseline warnings, `static_test` and every driver mode
  unchanged, `deno check site/script.js`
- screenshot of the thread showing a quote, chips, an `(edited)` tag,
  both tombstones, a day divider and a `Read` tag

## 5. Feature phases

### P0 - compiler spine (breaking; no new story-visible features except level grammar)

- Pipeline, IR, condition grammar (all 4 levels incl. count quantifiers), effect grammar, token lexer
- `story.json` v2 + state blob v2 (unified vars) + purity rule in the runtime
- All 44 checks migrated; `unknown_keys` added
- Pure-renderer rewrite of `script.js` (visual machinery untouched)
- Render drivers + static tests re-baselined for v2; demo pages ported
- `docs/design.md` (this file) committed first as the format freeze

### P1 - branching correctness

- Choice-level `effects:`, `once:`, `fallback:`, `next:` + `if`, `chance:`
- Line-level `/set`, `/clear`, `/roll`; seeded RNG in state
- String vars + `{name}` string substitution + `name == "Ash"`
- New checks: `satisfiability`, `set_but_never_read`, `unknown_names`, `chance_only_exit`
- `--sim`, `play.py`, `?debug` overlay

### P2 - reusability and authoring

- `{{includes}}` / `{{macros}}` with `params:`, `choices_from:`, `//` comments
- Tunnels (`call`, terminator pops, choice-level `return`) + tunnel checks
- `--dot`, `--report`, `--watch`, `--github`, `contrast` check

### P3 - reader and meta

- Endings gallery + achievements + persistent meta (localStorage)
- Inline choices (`/choices`...`/endchoices`, exit and continue flavors) + anchors (`/anchor` + `at:`) with `state.inline` replay
- History jump-to-step (snapshots), skip-read, quicksave hotkeys, save metadata (node title, playtime, timestamp) - specified in 4.4
- Timed choices (`timeout:` / `timeoutTo:` per choice; pause while a panel is open; settings kill-switch) - specified in 4.5
- Auto reading mode (generalizes `autoAdvance`; stops at multi-choice nodes like Ren'Py) - specified in 4.5
- Share-the-exact-run permalink, route-aware recap, chapter label + HUD caption (`hud: [gold, day]` in config) - specified in 4.5
- Text input (`/input <var>`), font-size setting - specified in 4.6

### P4 - presentation

- Sprites (`site/sprites/`, `/show name@left`, `/expr`, `/hide`, `missing_sprites` check) - specified in 4.7
- Typewriter reveal, node transitions, `/voice <file>` blips - specified in 4.8 (P4-B/C)

### P5 - translations

- Extract (`--translations`) + `--check-translations` + `story.json.i18n` and
  the runtime lookup, `?lang=` and the Settings language row - specified in 4.9

### P6 - fairmath

- Bounded `0..100` stats: `name %+ n` / `name %- n` in the effect grammar,
  `vars:` `"%+n"` sugar, clamp in both appliers - specified in 4.10
- New checks: `fair_bounds` (error), `fair_mixed` (warning)

### P7 - lists

- List vars: `[a, b]` in `vars:`, `name + atom` / `name - atom`,
  `has`/`hasnt`/`count(name)` reads, empty-list truth and `{name}`
  substitution - specified in 4.11
- New check: `list_types` (error)

### P8 - tooling wave

- `--diff PATH`: what changed in `story.json` since an older build - nodes
  added / removed / changed, endings delta - specified in 4.2
- `shots.py`: auto-screenshot gallery thumbnails (`site/images/endings/<id>.png`,
  headless, 640x400) with the gallery rendering them - specified in 4.2 / 4.3
- `?meta=` testing hook so headless checks can see a reached gallery

### P9 - storylets

- `storylet:` block (`when` / `weight` / `label`) + `storylets:` pools,
  expanded into generated choices at compile time - specified in 1.10
- New checks: `storylet_pool` (error), `storylet_orphan` (warning);
  `invalid_links` covers pool entries
- 66 checks total (64 + `storylet_pool` + `storylet_orphan`); a story with
  no `storylet:`/`storylets:` keys passes untouched

### P10 - weave

- `then:` thread bodies on plain continue inline choices + the gather (every
  line after `/endchoices`) - specified in 1.3, pick-time walk in 2.3
- No new checks (66 total) and no state-format change: `then` violations are
  lex-time build errors, records stay `{b,c}` (2.2)
- Walkers (checks, translate, diff, render, sim) descend into thread bodies;
  thread msgids reference the block's `/choices` line
- Demo `story/weave-*.md`

### P11 - threads

- Plot-thread tracking: `threads:` frontmatter, `thread x [+n | done]`
  effects, `thread(x)` beats / bare presence / `thread_done(x)` conditions -
  specified in 1.11; state map in 2.2; cond and effect ops in 2.1
- No new checks (66 total): `unknown_names` and `set_but_never_read` grow a
  thread domain; `satisfiability` frees conds mentioning a thread read;
  var-domain collectors skip thread ops by construction
- Bare `visited(id)` parses at last (documented in 1.4 since the start,
  rejected by the old parser); the demo gates a line on it
- No walker changes: threads are names, not text - `translate`, `--diff` and
  the render/sim walkers ride the existing effect and cond shapes
- Demo `story/thread-*.md`; state copies ride `structuredClone`/`deepcopy`

### P12 - rollback

- Line-level Ren'Py-style rollback over the existing jump machinery -
  snapshots per history entry, `rollbackTo(index)`, the one-line park gate
  in `renderLineList` - specified in 4.4
- No blob change: `entry.state` is in-memory only; the URL pushes the
  selected state like a jump; reload redraws to the next live pick
- New toolbar **Rollback** button + `Ctrl+Z`/`Cmd+Z`; history panel's
  same-step entries (older than the newest) become rollback targets;
  cross-step entries keep `jumpToStep`
- No compiler, walker, check or simulator changes: pure reader UI
- Demo `story/rollback-test.md`; driver mode `rollback`

### Later / deferred

- return values (vars cover it), `<<script>>`-style moddable JS (breaks the
  purity rule)

## 6. Migration (old stories -> v2)

| Old | New |
|---|---|
| `if:` list of terms | unchanged (level 1) |
| `sets:` / `vars:` with `"+n"` | unchanged semantics (sugar over effects) |
| choice-only `label`/`to` | unchanged |
| separate `flags` state | unified `vars` (truthy checks) |
| `return:` node key (never shipped) | deleted; `end:` is the terminator |
| old `?state=` URLs / saves | refused (`v` must be 2) |
| unknown frontmatter keys | now errors - audit stories with the new `unknown_keys` check |

## 7. Verification (every wave)

1. `ruff check tools/ tests/ && ruff format --check tools/ tests/`
2. Unit suite: `python3 -m pytest tests/` - checks, conditions, effects, the
   baseline and registry-size locks, the sandboxed CLI flags, the terminal
   player, the gallery screenshot helper and the mirror parity run
3. Generator: exit 0 with only the four baseline warnings the README's Checks
   section records - `contrast` (colour-test's deliberate `/green`),
   `invalid_links` (the menu's `not-done` demo link),
   `escapable_looping_nodes` (the shared-menu hub) and
   `line_effect_divergence` (divergence-test's `/set` below its `/if`)
4. Render battery: `setup_build.py`, `static_test.py` and every mode in
   `run_drivers.py`'s `DRIVERS` (CI runs the matrix per mode)
5. `deno check site/script.js`; CI loads that same file through the parity
   runner's `node:vm` sandbox, so a syntax break cannot reach `main`
6. Headless Chromium screenshots for every new demo effect
7. Commit (one sentence, no prefix) + push; watch Lint + Render + Deploy CI; verify live site
