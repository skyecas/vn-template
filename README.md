# vn-template
a small template for web based choice engine stories

# Contents

- [Using the template](#using-the-template)
- [Story files](#story-files)
  - [Frontmatter keys](#frontmatter-keys)
    - [Choices](#choices)
    - [Shared menus](#shared-menus)
  - [Inline choices and anchors](#inline-choices-and-anchors)
  - [Weave (threads and gathers)](#weave-threads-and-gathers)
  - [Includes and macros](#includes-and-macros)
  - [Forward pushing choices](#forward-pushing-choices)
  - [Tunnels](#tunnels)
  - [Automatic continuation](#automatic-continuation)
  - [Conditional text](#conditional-text)
  - [Line effects and /if visibility](#line-effects-and-if-visibility)
  - [Alternate lines](#alternate-lines)
  - [Variables](#variables)
  - [HUD stat bars](#hud-stat-bars)
  - [Fairmath](#fairmath)
  - [Lists](#lists)
  - [Storylets](#storylets)
  - [Plot threads](#plot-threads)
  - [Thread tracker](#thread-tracker)
  - [Rollback](#rollback)
  - [Previously picked choices](#previously-picked-choices)
  - [Line-precise jumps](#line-precise-jumps)
  - [Choice browsing](#choice-browsing)
  - [Keyboard shortcuts](#keyboard-shortcuts)
  - [Text input](#text-input)
  - [Sprites](#sprites)
  - [Sprite juice](#sprite-juice)
  - [Scene atmosphere](#scene-atmosphere)
  - [Delayed effects](#delayed-effects)
  - [Expressions](#expressions)
  - [Typewriter and voice](#typewriter-and-voice)
  - [Ambience](#ambience)
  - [Letters and handwriting](#letters-and-handwriting)
  - [Notes, asides and the journal](#notes-asides-and-the-journal)
  - [Messaging](#messaging)
  - [Chapter cards](#chapter-cards)
  - [Node transitions](#node-transitions)
  - [Presentation modes](#presentation-modes)
  - [Translations](#translations)
  - [Achievements and the endings gallery](#achievements-and-the-endings-gallery)
  - [NG+ unlocks](#ng-unlocks)
  - [Gating and prose UX](#gating-and-prose-ux)
  - [Markers](#markers)
- [Configuration](#configuration)
- [Controls](#controls)
  - [Defaults and resets](#defaults-and-resets)
- [Media](#media)
- [Checks](#checks)

# Using the template

Install the compiler's dependencies once:

```
pip install -r requirements.txt
```

Write your story as markdown files in `story/`, then generate and validate:

```
python3 tools/generate_story.py
```

This checks the whole story for broken links, missing starts/ends, unknown markers and the like,
then writes `site/story.json`. It must be run from the repo root (it reads `story/` and `site/named_colours`);
`--story-dir DIR` reads the markdown from `DIR` instead of `story/`.

Analysis tools run on the same compiled artifact:

```
python3 tools/generate_story.py --sim 200   # seeded random walks over the story
python3 tools/generate_story.py --dot       # write site/story.dot and site/story.mmd
python3 tools/generate_story.py --report    # write site/report.html (runs a 200-walk sim)
python3 tools/generate_story.py --github    # emit ::error/::warning annotations for CI
python3 tools/generate_story.py --watch     # rebuild + live-reload dev server
python3 tools/generate_story.py --translations       # write site/translations/messages.pot
python3 tools/generate_story.py --check-translations # per-language report, non-zero on error
python3 tools/generate_story.py --diff old.json      # report changes since an older story.json
python3 tools/generate_story.py --strict             # warnings fail the build too
python3 tools/generate_story.py --diagnostics        # one JSON array of hits for editors
python3 tools/generate_story.py --preview include-test  # print a deep link that boots at a node
python3 tools/generate_story.py --graph              # interactive story graph (site/graph.html)
python3 tools/generate_story.py --story-dir DIR      # read story markdown from DIR instead of story/
python3 tools/generate_story.py --help               # list every flag
python3 tools/shots.py                     # re-screenshot the endings gallery
python3 tools/play.py                       # play it in the terminal
```

`--sim N` walks the story N times (walk `i` uses story seed `i`) and reports which nodes no walk
reached, how runs ended or where they got stuck, and how often each choice was picked. `play.py`
plays interactively: a number picks a choice, `back` undoes, `state` dumps the save, and
`save [file]` / `load [file]` write and restore one - loading replays the path exactly like a
shared link. Both run on the same simulator as the browser, so a roll that comes up 15 in the
terminal comes up 15 in the browser.

Editors get the same build live: `python3 tools/lsp.py` speaks the Language Server protocol on
stdio with save-only sync, so any generic LSP client underlines story problems in place -
it runs `--diagnostics` on every save of a story, config or translation file and publishes
the records as diagnostics.

`--dot` writes the story graph in Graphviz (`story.dot`) and Mermaid (`story.mmd`) form: choice
edges carry their labels, `next` edges are dashed, calls are bold, returns dotted into a shared
"return to caller" node, and end nodes are boxed. `--graph` writes `site/graph.html`: the same
graph as one self-contained interactive page in a dark-default theme with a light toggle (stored
in `vn-tools-theme`): wheel or button zoom, fit view, drag to pan or rearrange a node, keyboard
shortcuts, a jump-to picker, click a node for its source `file:line`, all its variant excerpts and
its warnings, a filter box with hide/dim and quick chips (warnings, endings, unreachable), a
legend, a warning badge on every node a check hit, and `?node=`/`?q=`/`?chips=` deep links; the
panel's `Report row` link opens `report.html?node=<id>`. `--report` writes `site/report.html`, the
author's diagnostic dashboard in the same theme and cross-linked from its header: a verdict line
(checks passing, warning hits, walk outcomes), every check hit with its `file:line` under
Problems, simulation shares with dead-end causes and funnels plus an ending and walk-length
distribution strip, a static-versus-sim reachability table, each ending's shortest path from a
start beside its share, branch heat, reading time, asset weight per route, variables set but never
read, locked
conditions with an example state that unlocks them, state ranges at nodes (static ones collapsed
behind a toggle), and `lock:`-ed choices with their reasons. The report filters every section
from a sticky bar (matches auto-open, empty sections hide, hidden count, `?q=` in the URL), has a
section contents nav, sortable tables, a counts/ratios toggle, node links into the graph, and
opens all `<details>` when printed; combine with `--sim N` to change the walk count. `--github`
prints one annotation per failing part or located line, keyed to the source file and line, so CI
(and the GitHub files view) shows exactly where each failure lives. `--watch [port]` (default 8000) serves `site/` with automatic rebuilds on
changes to `story/`, `config.yaml` or `site/named_colours`, pushes a live reload over SSE when
the build finishes, and shows the build errors in an overlay until the next build succeeds.

`--diff old.json` compares the build it just wrote against any older `story.json` and prints what
moved: nodes added, removed or changed - with the aspect that changed, such as text, choices or
markers - plus endings added, removed or retitled; a clean comparison says `no differences`, and a
bad path fails before the build runs. `shots.py` renders every catalogue ending headless at
640x400 into `site/images/endings/<id>.png` (`CHROME` overrides the browser); the gallery shows
that picture next to a reached ending's title and drops it, title intact, when the file is
missing. Two testing hooks ride along: `?meta=<base64 json>` seeds the stored badges and
`?extras=1` opens the Extras panel, both for headless checks and screenshots.

Serve the site over HTTP - browsers block `fetch()` on `file://`:

```
python3 -m http.server
```

Then open `http://localhost:8000/site/`.

Pass `-lex`, `-parse` or `-check` to the generator to trace one stage of the build - the lines
and tokens each part lexes to, how the parts were assembled, each check as it runs - or `-DEBUG`
(or `-d`) for all three.

# Story files

Each file in `story/` is one node. The filename (without `.md`) is the id other nodes link to.
Put files in a subdirectory to make them variants of the same node; a variant is picked at random
when the node is reached. A file or folder whose name starts with `_` is not a node: shared
menus, includes and macros live there.

```markdown
---
start: true
choices:
    - label: Where do I go next
      to: next-node
    - label: What about the ending
      to: end
    - label: Only if I found the key
      to: vault
      if: has_key
sets: [met_guard]
pace: slow
colour: red
pov: narrator
---

The text of the node goes here.
```

The shipped demo story opens at `story/intro.md` (`start: true`): a two-beat guided
walkthrough (`intro.md` -> `story/intro-about.md`) that points the reader at the hub,
`story/colour-test.md`, where the shared menu groups every demo page into sections
with `heading` entries. Keep `start: true` on one node - a random start is picked
among every node that marks it.

## Frontmatter keys

| key | meaning |
| --- | --- |
| `start: true` | a random start node is picked among all nodes marked as start |
| `end: true` | marks a node as an ending (it should have no choices) |
| `choices:` | list of choices, see below; empty or missing = dead end |
| `choices_from:` | path of a `_` file whose `choices:` are appended after this node's own; see Shared menus below |
| `storylet:` | makes this node storylet content (`when` / `weight` / `label`); see Storylets below |
| `storylets:` | list of storylet node ids this node pools as generated choices; see Storylets below |
| `sets:` | flags raised while this node is on screen, a name or a list of names |
| `clear:` | flag or var names deleted when this node is entered, a name or a list of names |
| `vars:` | numeric variables set on entry, a `name: value` map; see Variables below |
| `threads:` | plot thread names opened on entry, a name or list; see Plot threads below |
| `next:` | node id to continue to automatically; see Automatic continuation below |
| `if` (with `next`) | condition for the continuation; when false the page falls through to its choices |
| `revisit: true` | the node may be re-entered through a loop; default is `false` |
| `presentation:` | `book` (default) or `textbox`: the reading surface this node uses; see Presentation modes below |
| `transition:` | entrance style for the node's draw: `rise` (default), `fade`, `drop`, `zoom` or `none`; see Node transitions below |
| `chapter:` | sticky label for the bottom bar until another node sets one; a live change also shows a chapter card (4.27); see Configuration below |
| `pace:` | default pace for the whole node, see `/pace` below |
| `colour:` | default colour for the whole node, see `/colour` below |
| `effect:` | default effect for the whole node, see the effects below |
| `pov:` | default speaker for the whole node, see `/pov` below |
| `message-pov:` | default speaker for `/message` lines |
| `message-title:` | default chat-window title |
| `background:` | background colour on entry, same values as `/background` |
| `image:` | background image file under `site/images/` on entry; `none` clears it |
| `music:` | looping track file under `site/audio/` on entry; `none` stops it |
| `weather:` | weather effect on entry, same values as the weather markers |
| `atmosphere:` | lighting wash on entry, same values as `/atmosphere`; absent keeps the current wash |
| `atmosphere-mood:` | wash strength on entry, same term grammar as `/atmosphere-mood` |
| `accent:` | highlight retint on entry, same values as `/accent`; absent keeps the current accent |
| `accent-mood:` | accent strength on entry, same term grammar as `/accent-mood` |
| `bars:` | `true` slides the cinematic bars up while the node draws, `false` drops them |
| `after:` | effects queued for `in:` turns later: `- in: N` plus `effects:` (see Delayed effects) |

Anything referenced by a choice that does not exist is reported as an invalid link.

### Choices

Each choice needs a `label` (what the reader sees) and a `to` (the node id it leads to).
`if` is optional and gates the choice; it accepts four spellings of the same grammar:

**Level 1 - a list of terms** (every term must hold, so a list reads as `and`):

```yaml
if: [has_key, saw_notice]
```

**Level 2 - a list of full expressions** (each entry parsed on its own):

```yaml
if:
    - has_key
    - skill >= 5 or not alarmed
```

**Level 3 - grouped counts** (simple terms per group, groups ANDed together):

```yaml
if:
    all:
        - has_key
    any:
        - skill >= 5
        - luck >= 3
```

Level 3 group keys are `all:`, `any:`, `none:`, `at_least N:`, `at_most N:`, `exactly N:`
and `between N and M:`; `N` must fit inside the group's entry list.

**Level 4 - one expression string** - the only spelling `/if` and inline braces accept:

```yaml
if: has_key and (skill >= 5 or not alarmed)
```

Expressions combine flag names, `not`, comparisons (`>`, `>=`, `<`, `<=`, `==`, `!=`),
`and` / `or`, parentheses, and visit counters (`visited(node_id)`, `visits(node_id) >= 2`).

Eight optional keys on a choice shape how it behaves:

- `effects:` - a list of effects run the moment the choice is picked, before the story moves on,
  written the same way as front matter effects (`coins +1`, `took_coin`, `player = "Skye"`)
- `once: true` - the pick is consumed and recorded in the save as `node:variant:index`, so the
  choice is never offered again; Back still restores the moment before the click
- `chance: 25` - the choice is offered only when the seeded roll succeeds; a failed roll hides
  it exactly like a false `if`, and the roll reads the save's seed, so the same link always
  reveals the same way
- `fallback: true` - an ordinary button while any other choice is visible; when only fallbacks
  remain the page shows no buttons and the first one is taken on advance
- `call: true` - push this node onto the call stack before following `to:`, so the target runs
  as its own tunnel scene and the story pops back here when it ends (see Tunnels)
- `return: true` - leave a tunnel early: run the choice's `effects`, pop one level and resume
  the caller; `to:` may be omitted, and on an empty stack the choice does nothing
  (`orphan_return` warns at build)
- `timeout: 5` - front matter only: a thin bar above the choices counts five seconds down, and
  when it empties this choice fires exactly as if clicked; at most one per page
  (`duplicate_timeout` is a build error), and the Timed choices switch in Settings stops
  clocks entirely
- `timeoutTo: buried` - with `timeout:`, expiry enters this node instead of taking the choice
  (the choice's `effects` still run); it cannot combine with `call`, `return`, `at` or a
  `chance` below 100

See `story/effects-test.md` for `effects` + `once` and `story/chance-test.md` for `chance` +
`fallback`.

A `choices` entry may also be only a section header instead of a choice:

```yaml
choices:
    - heading: Basics
    - label: Read the glossary
      to: glossary
```

`heading` works in frontmatter `choices:` and in `choices_from` shared files, but not in
inline `/choices` blocks. A header is never clickable and counts as no choice for the
checks (`single_choice`, `duplicate_choices`, graph edges); it shares the label rules -
unique within the node, formatted like prose, `{name}` substitution allowed - and hides
with its section once every choice under it is gone. See `story/_shared/menu.md` for the
demo hub's grouped index.

### Shared menus

A menu written once can ship on every page with `choices_from`, instead of copying the
list into each file:

```yaml
# story/_shared/menu.md - frontmatter only, no body needed
---
choices:
    - label: Read the glossary
      to: glossary
---
```

```yaml
# in any node's frontmatter
choices:
    - label: Open the secret door
      to: secret
choices_from: _shared/menu
```

The path is relative to `story/`, minus `.md`, and must point at a `_` file; only the
file's `choices:` list is merged (its other keys are ignored). The node's own choices
come first, the merged ones follow, and a shared file may chain its own `choices_from`.
Missing files and duplicate labels across the merged whole are build errors.

Copied choices ride as menu entries: once the walk has visited their target they hide,
whatever the target's `revisit` says - the menu is an index of what you have not read
yet. Story-authored edges keep the normal `revisit` rule, so a page that wants to be
re-entered declares `revisit: true` and only story choices back into it stay on screen.
A shared list can mix in `heading` entries (see Choices) to group a long menu into
sections; the demo hub at `story/_shared/menu.md` does exactly that.

## Inline choices and anchors

A `/choices` ... `/endchoices` block in the body offers choices at that point in the text
instead of at the node's end, with the same grammar as frontmatter choices:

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

- **No `to:` = continue:** effects apply and the rest of the node reveals as if nothing
  happened; **`to:` = exit:** the remaining lines are never shown, live or on replay
  (`return: true` pops a tunnel early from mid-passage)
- One block fires per position per visit, an empty visible set passes through with no
  buttons, and skip/auto-advance stop at a block like any branching point; each pick is
  recorded per step in the save, so Back, loads and shared links reproduce the branch
- `/anchor <name>` marks a landing line; a choice with `at: <name>` (requires `to:`)
  starts display at that line instead of the node's first - entry state runs the same
  either way, only the visible text differs; anchors are unique per node and unknown or
  duplicate names fail the build

See `story/inline-test.md` for both flavors and landings.

## Weave (threads and gathers)

A continue choice in an inline block may carry `then`, a thread of its own text that plays
before the gather - the lines after `/endchoices` - resumes for everyone:

```markdown
/choices
- label: Slip past him
  effects:
    - sneaked_past
  then: |
    You ease around the sleeping guard.
/endchoices

The brazier crackles at your back: the gather picks up here
```

The body is ordinary node text: markers, `/if`, macros and even nested `/choices` blocks
work inside it, and a nested block offers where the walk reaches it. `then` needs a plain
continue - with `to`, `return`, `call` or `at`, or an `/anchor` inside the thread, the
build fails; a frontmatter `then` is `unknown_keys`. Thread `fx` run when the pick
happens, not at entry, so state moves only when the thread is taken; replay needs nothing
new, the record finds the thread. See `story/weave-test.md`.

## Includes and macros

A paragraph, a greeting, a weather beat - written once and spliced into every page that
names it, at build time:

```markdown
# story/_shared/omen.md - a plain include: a `_` file with a body, no front matter
A crow watches from the wall.
```

```markdown
# story/_macros/greet.md - a macro declares its parameters
---
params: [who]
---
/pov {who} Well met, {who}.
```

```markdown
# in any node's body
The gate swings open.
{{_shared/omen}}
{{_macros/greet Alice}}
```

The path follows the same rules as `choices_from`: relative to `story/`, minus `.md`, and a
`_` prefix required. An include's body drops in exactly where the line sat; a macro binds its
arguments to the braced names in its body first, so the argument above greets Alice by name.
A macro body may include other files too, and `//` at the start of a line is a comment:
stripped at build, it never reaches `story.json`.

Expansion runs before validation, so reachability, marker checks and the reader all see the
finished text, and a bad line inside a macro reports the chain it arrived through, like
`story/_macros/greet.md:4 (via story/include-test.md:15): cannot parse effect ...`. A missing file, a
wrong argument count, or a macro cycle stops the build (`include_missing`, `macro_params`,
`macro_recursion`). See `story/include-test.md`.

## Forward pushing choices

A choice can be defined once and ride along: put `push: true` in the frontmatter of any file
that carries `choices:` - a shared `story/_` file is the natural home - and while its gate
passes the compiler appends its choices to every node's list, even pages that never mention
them. Expansion is compile-time like storylets: after the node's authored choices and before
the `choices_from` menu, skipping `end:` terminators and nodes falling through an
unconditional `next:`; `story.json`, the renderer, saves and `--sim` only ever see ordinary
choices.

A pushed copy carries one extra field, `push: "<origin>#<i>"`, and `once` defaults true, so
picking it anywhere records that marker in `state.used` and spends every copy at once -
origin included - with Back restoring it like any `once`. The gate is an ordinary `if` at
any level: false hides the copy on that node exactly like any conditional choice, so "gone
when some flag flips" is the author writing that flag into the gate. A pushed label
colliding with any label on any node fails the build (`choices_from_clash`), a `push:` file
with no `choices:` fails like an empty `choices_from` target, and inline `/choices` blocks
and `menu:` copies never push. See `story/push-test.md` - the hub's "How do I push a choice
onto every page" entry.

## Tunnels

A tunnel is a scene that borrows the reader and gives them back: a choice with `call: true`
pushes the current node onto a call stack and follows `to:` into a sub-scene that runs as its
own story - front matter, variant pick, visits and effects all fresh. When the sub-scene
reaches an `end:` page, the advance does not restart the story, it pops the stack and the
caller reappears in the transcript with its choices ready again:

```yaml
# on a normal page's choices
- label: Search the study
  to: tunnel-search
  call: true
```

```markdown
# story/tunnel-search.md
---
end: true
---
The drawers are empty.
```

The caller returns as a *resume step* (`state.resume[i] = true`): its choices render at the
bottom, but no text, no effects, no variant re-pick and no visit bump run a second time, so a
`gold +1` on the caller cannot double-fire. A `return: true` choice leaves early - it runs its
own `effects`, pops one level and resumes the caller, or enters `to:` fresh after the pop if
one is named; on an empty stack it does nothing and the build warns (`orphan_return`).
Tunnels nest: every `call` pushes a level, every terminator or `return` pops one.

Every `call` target must be able to pop - a path to an `end:` page or a `return:` choice on
all paths - or the build fails (`tunnel_no_end`), and an `end:` page may not also carry
`next:` or choices. See `story/tunnel-test.md`, `story/tunnel-hall.md` and
`story/tunnel-search.md`.

## Automatic continuation

`next: node_id` makes a page continue on its own: while the continuation is live no choices are
offered, and a click (or Space) moves the story to the named node. Pair it with `if:` to make
it conditional - the condition accepts the same four levels as a choice, and while it is false
the page falls through to its choices as normal:

```yaml
next: epilogue
if: saw_truth
```

A live `next` wins over choices completely: even a page that lists a full menu shows none of
it. `end:` nodes never continue - they have no choices and no `next`.

Turn on **Auto reading** in Settings and the same flow goes hands-off: `next` chains, lone
choices, fallback picks and tunnel pops all advance on their own after `autoAdvance` ms - or
one second when that is `0` - while any real branching point still waits for you, so the mode
never guesses a pick.

Within a run, flags come from the `sets:` of the nodes visited so far - `clear:` is the one
way a name comes back down again - so the browser Back button and the save slots restore
exactly the flags that were live at that point. The validator warns when a node's choices are
*all* gated, because a reader missing every flag would have nowhere to go, and when a choice
is gated on a flag that nothing sets.

## Conditional text

`/if`, an optional `/else`, and `/endif` show or hide whole lines based on the same conditions
a choice uses. The markers are stripped; only the matching lines render, and hidden lines never
enter the history:

```markdown
/if has_key
The lock opens.
/else
The door stays shut.
/endif
```

Blocks nest, and `/if` takes one full level 4 expression: comparisons, `and`/`or`/`not`,
parentheses and visit counters all combine in a single line (`/if score >= 3 and visited(vault)`).

Conditions also work mid-sentence, picking a fragment instead of a whole line:
`you are reading the {has_key: unlocked|locked} branch`.

## Line effects and /if visibility

Line effects (`/set`, `/clear`, `/roll` as whole lines) run at entry in source order, but `/if`
visibility draws against the state entry left behind. When a `/set` sits *below* an `/if` that
reads the same var, the branch whose effects ran and the branch that shows can disagree; the
build warns (`line_effect_divergence`) and the fix is to put the `/set` above the `/if`. An
`/if` whose branches hold only effects never warns - there is nothing to draw either way.
See `story/divergence-test.md`.

## Alternate lines

A brace holding branches picks one of them each visit - no flags involved, three spellings:

- `{a|b|c}` - sequence: advances one branch per visit to the node and stops on the last one
- `{&a|b}` - cycle: walks the branches in order every visit and wraps back to the start
- `{~a|b|c}` - shuffle: plays one fixed seeded order, so no branch repeats until the order
  has played out, then the same order starts again

The pick is a pure function of the save state: Back, reloads and shared links all show the
same branch the first visit produced. The brace can be the whole line or sit mid-sentence,
where only the picked fragment renders. See `story/alt-test.md`.

## Variables

`vars:` in the front matter tracks anything that counts - a score, health, gold. A plain number
assigns the value; a quoted `"+1"` or `"-2"` string adjusts it:

```yaml
vars:
    score: 5
    gold: "+10"
```

Write `{name}` anywhere in the text and it is replaced with the current value when the line
renders (`Your score is {score}`). Variables also drive `if:` on choices and `/if` blocks
through comparisons (`score >= 3`, with `>`, `>=`, `<`, `<=`, `==`, `!=`). They carry through
Back, saves and the URL like flags do. `clear:` in the front matter deletes a name - flag or
var - the moment its page is entered, before any line or choice is built.

Effects are not front-matter-only: `/set name`, `/clear name` and `/roll luck 1d20` are lines,
so an effect can sit right where it happens in the prose. `/after 3 name` queues any effect
for three turns later instead, where a turn is one node the reader enters. `/roll` writes the total into the
named variable and `{luck}` reads it back on the next line. See `story/line-effects-test.md`.

Strings live in the same `vars` map: quote them in the front matter (`home: "Alder Street"`),
write them with an effect (`player = "Skye"`), compare with `==` / `!=` only, and substitute
them anywhere with `{player}`. See `story/string-test.md`.

## HUD stat bars

`hud_bars: {<var>: <max>}` in `config.yaml` draws the listed vars as progress bars in the
bottom bar, after the `hud:` text entries and in config order. Each bar shows its label, a
track filled to `clamp(value, 0, max) / max`, and the value as `v/max` - the same x/y shape
the stats panel counts use - clamped the same way, so a value past the max reads `max/max`
and stops.

A var nobody has set leaves its slot out exactly like a `hud:` entry; a var set to zero draws
an empty track, since the slot is there and only the magnitude is nothing. Numbers only: a
boolean or string value leaves the slot out, and an entry whose max is not a positive number
draws nothing at all - the engine guards its config rather than failing the build over it. A
var named in both lists draws as its bar, and the bar hides with the rest of the HUD whenever
it would be empty. See `story/hud-test.md` - the hub's "How do I show a stat as a bar" entry.

## Fairmath

A stat that must never leave `0..100` uses the fairmath ops instead of a plain delta: `trust %+ 10`
adds 10 but stops at the ceiling, `trust %- 25` subtracts 25 but stops at the floor. The base reads
like any other delta - an unset name starts at 0 - and then the result is clamped, so a huge step
saturates rather than overshoots.

They work everywhere an effect does: `effects:` on a choice, a `/set` line in the prose, and the front
matter has its own spelling over the same op, mirroring `"+1"`:

```yaml
vars:
    trust: 50       # opening value, assigned on every entry
    grit: "%+30"    # starts at 30, climbs 30 per visit, clamped at 100
```

A clamped stat is an ordinary variable from there on: `{trust}` prints it, `if: trust >= 80` gates a
choice, and `hud: [trust]` in `config.yaml` shows it in the bottom bar. Two checks watch the bound -
`fair_bounds` rejects a condition the range can never satisfy (`trust > 100`), and `fair_mixed` warns
when something else writes the same name unbounded. See `story/fairmath-test.md`.

## Lists

A list is an ordered set of items in one variable - an inventory, a party, a set of keys. Assign the
opening contents with a YAML list, then grow and shrink it with a sign before an atom:

```yaml
vars:
    pack: [rope, lantern]   # opening contents; [] starts empty
```

`pack + bread` appends (idempotently, so one item never lands twice), `pack - rope` removes every
occurrence, `pack = [rope]` replaces the whole list and `clear pack` deletes it. The same spellings
work in a choice's `effects:` and as a `/set pack + bread` line in the prose.

Read it three ways: `pack has bread` and `pack hasnt bread` test membership, `count(pack)` is the
item count as an ordinary number (`count(pack) >= 2`), and `if: pack` is true only while the list
holds something - an empty list is false, unlike bare JavaScript. `{pack}` prints the items joined
with commas, or `nothing` when the list is empty.

Two lists never compare: `==`, `!=`, `<` and `>` on a list name are a build error, so no array ever
reaches a relational operator. The `list_types` check rejects a name written both as a list and as
a scalar, a list read through a comparison, and a `has`/`count()` read nothing ever writes as one.
See `story/list-test.md`.

## Storylets

A node with a `storylet:` block is content that offers itself instead of being hand-wired:

```yaml
storylet:
    when: gold >= 5   # condition (all 4 levels); omitted = always offered
    weight: 30        # integer, default 10; higher sorts first
    label: Bribe the guard   # the generated choice's text; default is the title
```

A node with `storylets: [id, ...]` is a pool: at build time it gains one generated choice per
entry, sorted by weight descending (ties keep pool order) and placed above its authored and
`choices_from` choices, so the shared menu stays at the bottom. Generated choices are `once:
true`, so a consumed storylet never re-offers - Back restores the older snapshot like any other
`once`. The expansion happens in the compiler, so `story.json`, the renderer, saves, replay,
`?debug`, `--dot` and `--sim` only ever see ordinary choices; a false `when` hides the choice
exactly like a choice `if`.

The `storylet_pool` check rejects a pool entry pointing at a node with no `storylet:` block,
`storylet_orphan` warns about storylet content no pool ever surfaces, and a generated label
duplicating an existing choice label fails the build like any label clash. The render fixtures
(`tests/render/fixtures.py`) keep the live demo.

## Plot threads

A plot thread is a named narrative arc with a lifecycle, kept as its own state domain instead
of scattered flags: `threads: [mystery]` in frontmatter opens it on entry, and the effects
`thread mystery` (open, idempotent), `thread mystery +2` (advance; auto-opens, no-op once
done) and `thread mystery done` (complete, terminal) move it along. State reads back as
`"threads": {"mystery": {"n": 3, "done": false}}`; absent means never started.

Conditions spell it three ways: bare `thread(mystery)` is presence, `thread(mystery) >= 3`
compares the beat count, and `thread_done(mystery)` tests completion. A var may share the
name; the domains never meet. `unknown_names` and `set_but_never_read` cover threads, and
`satisfiability` skips any condition mentioning one. Old links default to no threads. See
`story/thread-test.md`.

## Thread tracker

The toolbar's **Threads** button (behind **⋯**) opens a tracker over that same state: every open thread
with its beat count (`mystery - 3 beats`), completed rows after them struck through and
marked `done`, and an empty note until the story opens the first one. Ids render raw the
way the HUD shows vars, the panel repaints on Back, jump-to-step and load the way the
history panel does, and it reads only - no effect, condition or check touches it. See
`story/thread-test.md`.

## Rollback

The toolbar's **Rollback** button (or `Ctrl+Z` / `Cmd+Z`) steps the story back one line at a
time - the Ren'Py gesture, over the same snapshots jump-to-step already uses. Each press
restores the state the run had at that line and draws everything after it away; clicking,
the key or Space then draws exactly one line forward again, and Skip walks out of the park
and fast-forwards the rest. While a line is still typing the controls wait, and with nothing
earlier left to reach the button disables.

A rollback behaves like any other jump: it recomputes without granting achievements, never
un-reads a node, pushes its state into the URL so browser Back walks forward through
rollbacks again, and repaints the history panel, whose entries inside the current node are
clickable rollback targets. The panel reads as a list: a search field under the History
heading filters the rows live (clear it and every line comes back), and a row drawn from
your own pick echoes as an accent-tinted chip rather than prose. Line effects ran when the
node was entered, so stepping back inside a node undoes picks and typed answers rather than
those effects. See `story/rollback-test.md`.

## Previously picked choices

A choice the run has already taken wears a mark when it is offered again: revisit loops and
hub returns stop feeling like Groundhog Day. The mark derives from what the state already
records - for every step where a pick sits, the renderer keys it as the leaving node, its
variant and the pick index, exactly the triple the choice-response echo reads, and stamps a
`✓` pill on any live choice whose key matches; the glyph is `aria-hidden`, so the label
still reads alone.

The mark is not a consumption: `once` still hides, `menu:` copies still hide on visit, and a
mark can sit on a choice that is perfectly live - it says "you took this before", it does
not stop you taking it again. A `return` pop records no pick, so a return choice never
wears the mark, and inline picks can join later without a blob change. See
`story/marker-test.md` - the hub's "How do I show a choice I already took" entry.

## Line-precise jumps

Every earlier row in the History panel is a landing spot: click one (or focus it and press
`Enter`) and the story truncates to the page it was read on, replays the route up to that
line and parks there - the clicked line is the last one drawn, with the rest of that page
and its choices held back until you press on, one line at a time. A row from another page
is a jump and a row from the current page a rollback; after 4.31 they are one path and land
the same way.

The landing keeps every promise a jump already made: it recomputes the route without
granting meta, never un-reads a node, pushes state so browser Back walks back through it,
and repaints the panel at the park so jumps chain. See `story/jump-test.md` - the hub's
"How do I jump back to an exact line" entry.

## Choice browsing

The arrow keys walk a ring down the choices on screen: `Down` (or `Right`) moves to the next one,
`Up` (or `Left`) back to the previous, and the list wraps, so the last choice steps round to the
first. The ring is focus itself, wearing the same accent outline the Tab key already uses, so it
announces to a screen reader and the page learns no new look.

`Enter` or `Space` takes the choice the ring sits on - the same pick a click makes - while the
keys keep their usual job everywhere else: finishing a line's reveal, following a lone choice.
`1`-`9` still jumps straight to a numbered choice, and the mouse is untouched. `Alt` on its own
stamps each live choice with the digit its key would take, a session-only toggle that resets
on reload.

The ring only ever walks choices you can see: it stands down behind the title screen and while a
panel or modal is open, where the arrows just scroll as usual, and only a live list rings at all,
so a replayed link or a picked page stays still. There is no config key, because browsing is
reading rather than a feature of the story. See `story/keys-test.md` - the hub's "How do I drive
the choices from the keyboard" entry.

## Keyboard shortcuts

`?` opens a shortcut overlay listing every binding the runtime owns, and a **Keyboard
shortcuts** button at the bottom of Settings opens the same one for readers who never guess
keys. It is an ordinary modal: `Esc` closes it, the backdrop counts as close, and the arrow
ring stands down behind it like it does for any panel.

The table is data rather than markup - one `KEYS` array in the runtime renders the rows - so a
future binding adds one line and cannot drift from the handler it documents: Space / Enter,
`1`-`9`, the arrow ring, `Esc`, `Ctrl/Cmd+S` quicksave, `Ctrl/Cmd+Z` rollback, `Alt` for the
choice key hints, and `?` itself. See `story/keys-test.md`.

## Text input

`/input <var>` on a line of its own stops the reveal and drops a single-line field into the
story column; Enter or Confirm submits it and the reveal continues. The answer is trimmed,
capped at 64 characters, and an empty submit is allowed - the var simply becomes `""`. It is
ordinary state from then on: `{name}` substitutions, `/if` conditions, choices and the HUD all
read it, and it travels with the save, the URL and Back.

A run that already holds the value never prompts again: a reload, a shared link or a jump back
into the node prints the stored answer as plain text instead. Skip stops at an unanswered
field the way it stops at an unread node, and Auto reading waits at one like a branching
point; the field also holds a running choice countdown until it is answered. See
`story/input-test.md`.

## Sprites

`/show name@left` puts a picture from `site/sprites/` on the stage, bottom-aligned in one of three
slots (`left`, `center` or `right`, `center` by default). `/expr name@happy` swaps that sprite's
picture for `name-happy.ext` - a name resolves to `name.ext` and an expression to
`name-happy.ext`, taking the first of `png`, `webp`, `svg`, `gif`, `jpg`, `jpeg`, `avif` that
exists - and `/expr name` alone returns to the default face. `/hide name` takes one sprite off,
`/hide all` clears the stage.

The three are display commands like `/weather`: they write no state, so Back, a reload, a shared
link and jump-to-step all replay them from step zero and land on the same picture. They sit above
the prose in their own click-through layer (`#sprite-layer`), fade in and out the way a background
image does, and give way to reduced motion. The build refuses a name with no file behind it
(`missing_sprites`), and a misspelt slot never matches a pattern, so it fails as an unknown
marker instead of printing markup at the reader; the render fixtures (`tests/render/fixtures.py`)
keep the live demo.

## Sprite juice

`/move left/right` makes every later `/show` slide in from that side while it fades up; `/move off`, the default, fades in
place. `/flip name` mirrors a sprite, and `config.yaml` `flip:` picks the verb: `mirror` (the default) toggles a persistent
flip that survives a hide, `scale` plays a zoom-pop instead, `none` makes it a no-op. `/shake [px]` rattles every story
layer for 350 ms (`shakeScale` in `config.yaml` sets the default amplitude, `0` disables), `/flash [colour]` pops a
full-screen flash that fades over `fadeDuration`, and `/background colour cut` hard-cuts where the plain form crossfades
over `backgroundTransitionTime`.

All five are display commands like `/weather`: they write no state, replay from step zero, and the motion - slide, shake,
flash, zoom - stands down under reduced motion and while skip-read runs (the mirror and the cut are state and always
apply). A value that never matches its pattern fails as an unknown marker, and `juice_config` stops a build on a bad
`flip` or `shakeScale` in `config.yaml`. See `story/sprite-juice.md`.

## Scene atmosphere

`/atmosphere name` lays a lighting wash over the story, the stage and the vignette but never the toolbar or the status
bar; its natural strength is capped at 45% so it reads as a change of light rather than a repaint of the page. `/atmosphere-mood term`
scales it - `0` clears it, `1` is the natural full - where `term` is `name`, `name op name` or `name op number` with
`+ - * /` over vars the state holds, read when the marker runs. `/accent name` retints every highlighted edge the UI
wears (choice borders, links, focus rings, the status bar's marks) and dresses the sprites on stage in a glow that grows
with `/accent-mood term`; the clear words (`off`, `none`, `reset`, `clear`) hand both dials back to the theme.
`/bars [on|off]` slides cinematic letterbox bars over the top and bottom of the page, under the status bar and the
toolbar so the controls stay reachable.

The same five dials are frontmatter (`atmosphere:`, `atmosphere-mood:`, `accent:`, `accent-mood:`, `bars:`), so a node
carries its own look: an absent key keeps whatever the path has built up, and the clear words (plus `bars: false`) turn
a dial off again. All five are display commands like `/weather` - they write no state, so Back, a reload and a shared
link rebuild them from step zero - and the wash and the bars ease through CSS transitions that reduced motion flattens
to instant. `scene_values` stops a build on a mood term outside the grammar, a frontmatter colour outside the named/hex
vocabulary or a `bars:` that is not a bool, reporting the real file and line. See `story/scene-atmosphere.md`.

## Delayed effects

Any effect can be written to land later instead of now: `/after 3 gold = 5` queues it for three turns, where a turn
is one node the reader enters - a choice, an implicit advance, an inline exit or a pop. The count comes first and the
rest of the line is the effect grammar verbatim (`/after 1 warned`, `/after 2 roll sneaky 1d20`); every queued entry
counts down on each turn and fires the moment it reaches zero, in the order it was queued. `/after clear` (with
`none`, `reset` or `off`) wipes everything still pending.

The same queue comes from frontmatter: `after:` is a list of `- in: N` plus `effects:`, queued when the node is
entered alongside its other entry effects, so the countdown starts at that node. The queue lives in the state blob
(`later:`), so Back, a reload and a shared link all rebuild it exactly; a node's own entry effects run after the
turn's tick, so what a page writes on arrival wins over what the world did on the way in. `delayed_effects` stops a
build on a delay below one turn, reporting the real file and line. See `story/delayed-effects.md`.

## Expressions

Conditions and effect values take arithmetic: `if: gold + 5 >= 20` on a choice, `/set score = gold * 2 + 1`
on a line, where `+`/`-` bind looser than `*`/`/`, both associate left, and `(...)` groups. Operands are
numbers, names, `visits()`/`count()`/`thread()` terms and nested groups; `/` is true division, constant
folds at build time (`5 + 3` stores `8`), and a divisor the state holds as `0` reads as `0` on both sides.
A string literal in arithmetic and a literal `/0` fail the parse, like any malformed condition or effect.

Compound assignments `+=`, `-=`, `*=` and `/=` desugar to a self-referencing assign - `gold += toll` is
exactly `gold = gold + toll`, one assign whose value reads the old gold before writing it. The legacy
digits-only deltas (`gold +5`) and frontmatter `vars:` stay literal: a quoted string there is a value, not
code. `expression` stops a build on a name used in arithmetic that the story writes as a string, a bool or
a list, and `unknown_names`/`set_but_never_read`/`var_types` all walk into expressions. See
`story/expressions.md`.

## Typewriter and voice

With `typewriter: true` in `config.yaml`, a line's characters arrive one at a time instead of
the whole line fading in, spending `textSpeed` milliseconds per character, so long lines take
proportionally longer and pacing, Auto reading and Skip keep their timings. The reveal is a
class flip per character, so the layout
never shifts, and the line is plain text again the moment it finishes. Reduced motion (the
Settings toggle or the OS setting) does no wrapping and keeps the pacing, and
`typewriter: false` returns to the line fade.

`/voice <file>` names the blip - `site/audio/`, the same rules as `/sfx` - that lines tap while
they type, at most once per `blipInterval` (60 ms by default). `/voice none` turns it off.
It is display state like `/weather`: nothing enters the state blob, nothing joins the graph,
`clearView` wipes it so a reload or a shared link rebuilds it from step zero, while a live run
carries it across nodes. Skip and reduced motion reveal instantly, so neither blips. A file
that is not there fails the build (`missing_voice`).

Every node that draws also enters with a short fade and rise (`nodeTransitionTime`, 400 ms by
default, `0` disables), unless the reader asked for reduced motion or the draw is a skip; the
render fixtures (`tests/render/fixtures.py`) keep the live demo.

## Ambience

`/ambience <file>` starts a second looping layer under the node's music: the marker sits alone on
its line, names a file in `site/audio/` (the same rules as `/sfx`), and the bed keeps playing
across nodes until another `/ambience` changes it. `/ambience none` stops it; `reset` and `clear`
are the same stop words `/voice` uses. It shares the music volume slider and mute, crossfades on
a swap the way the two music tracks do, and dies with the view: `clearView` silences it, so a
reload, the browser Back button or a shared link starts silent and the replayed markers rebuild
the bed exactly as they rebuild the weather. A file that is not there fails the build
(`missing_ambience`). Headless CI never hears any of it - the media driver asserts the layer
starts, persists onto the next node and stops on `none`.

## Letters and handwriting

`/letter <text>` and `/handwriting <text>` dress prose as a document: the marker starts the line,
one per line, and the text after it is ordinary prose with every inline rule intact. Text is
required, so a bare `/letter` fails `unknown_markers` like any misspelling. Consecutive letter
lines collect into one paper sheet and consecutive handwriting lines into one handwritten sheet;
the next drawn line without the marker closes it, the same rule that ends a message thread.

The letter sheet is a `--panel` card with a hairline border, a soft shadow and a hair of rotation,
set in the story's own font so a themed story stays themed. The handwriting sheet wears the same
footprint in `--hand-font` (`"Segoe Script", "Bradley Hand", "Chalkboard SE",
"URW Chancery L", "Z003", cursive` by default)
on ruled paper, rotated the other way; `theme.custom` in `config.yaml` overrides it like any
other `--` var. Both sheets are `max-width: 70%` like a message bubble, animate once as they
arrive at `nodeTransitionTime`, and reduced motion makes them instant. They are display only:
no state, no config key, and history records their lines exactly as it does any other. See
`story/letters-test.md` - the hub's "How do I show a letter or handwriting" entry.

## Notes, asides and the journal

`/note <text>`, `/aside <text>` and `/journal <text>` step beside the story instead of inside it,
riding their line exactly like `/letter`: the marker starts it, one per line, text required, and
every inline rule stays intact. Note and aside group by the sheet rule - consecutive note lines
share one sticky card, consecutive aside lines one block, and the next drawn line without the
marker closes them. History, rollback and the transcript carry their text like any other line.

The note is a `--panel` card tinted toward `--accent`, with a hairline border, a soft shadow and
a -1.2deg stuck-on rotation in the story's own font. The aside is deliberately not a card:
centred, italic, set in `--ui-font`, dimmed and slightly smaller, the director's voice
interrupting the scene. Both flourish once at `nodeTransitionTime`; reduced motion makes them
instant.

`/journal <text>` draws nothing at all - no line, no history entry, no pacing step. The resolved
text files into the reader's journal instead: a **Journal** button in the `⋯` menu (shown only
when the story files an entry) opens a panel listing entries in read order, rebuilt from the
lines on every replay. Journal state never touches saves or the URL, and `?journal=1` parks the
panel open for a headless dump; the render fixtures (`tests/render/fixtures.py`) keep the live
demo.

## Messaging

`/message name` dresses a line as a chat bubble from `name`; `/message-unsent name` shows it as an
unsent draft while the author is still typing, and `/message-deleted name` draws a tombstone with
its own text or the fixed "This message was deleted" line. The message marker names the author
wherever `/pov` sits, an `/image` on the line groups inside the bubble above its caption, and
`message-pov:` / `message-title:` on a node's front matter pick your send's colour and the window
title.

Seven lifecycle events write no state: `/edit` and `/delete` rewrite the anchored or nearest
bubble (`/anchor` names one, otherwise the last drawn), `/react emoji` adds a chip carrying the
reactor's name, `/reply [name]` quotes a message, `/target name` pins where your next send lands,
`/recap [n]` redraws the last `n` sent messages from the session's history, and `/read` flips your
newest message's receipt from Delivered to Read. `/day label` and `/time label` print a divider
between messages.

Typing indicators run on their own: an unsent line shows its author typing, incoming messages pass
over your pending send without hiding it, your next send resolves it in place, and new arrivals
while scrolled up raise a pill instead of yanking the view. `story/messages-test.md` walks every
case; `docs/design.md` 4.39 is the full specification.

## Chapter cards

A node's `chapter:` front matter is the sticky label the bar keeps until another node changes
it; while a live run walks into a new chapter the page also announces it with a chapter card.
The card is the title card's cover language at a smaller size - the chapter label in Literata
over a dimmed page - and it holds for a beat before the new chapter's first line types, so the
announcement lands while the previous page still stands. It draws nothing else: no history
row, no state, no URL, and the label rides `t()` like every other string.

Cards only ever announce a walk you make live: a fresh start, choices, `next:` chains and
inline picks. Replays, Back, loads, shared links and skip never flash one, and a language
switch redraws the run in place without re-announcing the chapter you are sitting in. Under
reduced motion the fades are instant and the beat stays; there is no config key, because a
chapter card is what a `chapter:` change does. See `story/chapter-cards-test.md` - the hub's
"How does a new chapter announce itself" entry.

## Node transitions

A node's `transition:` front matter names how it enters the page: `rise` (the default fade and
small rise), `fade` (opacity alone), `drop` (falls into place from just above), `zoom` (scales up
with the fade) or `none` (draws instantly). Every animated style runs over the same
`nodeTransitionTime` duration on the same curve, so a style changes the shape of an entrance,
never its length.

The key is display only, exactly like `presentation:`: it is read at load time, carries no state,
and a value outside the five fails the build naming the file rather than quietly drawing the
default. Reduced motion and Skip outrank it - they draw instantly whatever a node asks for,
because the entrance class never lands - and a replay or Back re-runs the entrance as the page
redraws. See `story/transitions-test.md` - the hub's "How does a page enter the screen" entry.

## Presentation modes

`presentation: textbox` in a node's front matter swaps the scrolling book for a classic
visual-novel box while that node is live: one node on screen, its text in a fixed panel at
the bottom with its own scrollbar, and every line after the first waiting for a click. The
first line draws on entry so the box is never empty, the choices appear after the last line
with no extra click, and a click while a line is still typing finishes that line rather than
skipping it. Skip still fast-forwards the whole node.

`config.yaml`'s `presentation: book` is the default every node without the key takes; the
value must be `book` or `textbox`, and a typo in front matter fails the build while a bad
config value falls back to `book`. The **Presentation** row in Settings outranks both: Auto
(the default) keeps the per-page rule, while Book or Classic textbox pins the whole run to one
mode until you choose Auto again. Presentation is display only: state, saves, the URL, Back,
rollback and every check behave exactly the same in both modes, and a draw of more than one
step (Back, load, a shared link onto a longer path) stays instant so history is never
re-clicked. The box wears the panel chrome from `theme.panelColour`.

With **Auto reading** on, the box steps its lines on that mode's own beat instead of
waiting for clicks; switching it off parks the line again for a click.

See `story/textbox-test.md` - the hub's "How do I switch between the book and a classic
textbox" entry.

## Translations

`python3 tools/generate_story.py --translations` writes `site/translations/messages.pot`: one
entry for every string a reader sees - body lines, choice labels, node titles, `chapter:`,
`/message-title` and the gallery - each carrying the `#:` reference of the line it came from.
Line-wide markers are stripped, `{name}` stays literal, and every branch of an inline construct
becomes its own entry, so a translator never has to guess which branch a string belongs to; a
line that multiplies past 64 renderings fails the build until you split it. Only the template
is ever written, never a `.po`, so re-extracting cannot lose a translation.

Copy it to `site/translations/<lang>.po` - Poedit, Weblate or a text editor - and fill in the
`msgstr` values; an empty one falls back to the source language, which is what an unfinished
translation should do. Every build folds the finished files into `story.json.i18n` and runs
`translation_errors` (check 61): a file that will not parse, a duplicated msgid, a msgid the
story no longer has, or a `{name}` set that differs between msgid and msgstr all stop the
build the way a missing image does, so CI needs no extra step. `--check-translations` prints
the author's report - per language: entries, translated, untranslated, and every error with
its file and line - and exits non-zero on an error.

Language is presentation: it never enters the state blob, the graph or a check, so two readers
on different languages share one save and one link. The reader picks it in Settings - the row
appears only for a story that ships translations - or follows `?lang=<code>`, which overrides
the stored choice; a switch redraws the current run from its snapshots, so Back, saves and
jump-to-step all keep working. See `story/translations-test.md`.

## Achievements and the endings gallery

Achievements are persistent badges stored in `localStorage`, outside the state blob, so they
survive reloads but never travel with a shared link or get re-granted by Back, a loaded save
or a replayed step - only a live transition grants them.

Declare the achievements in `config.yaml` as an id-to-title map:

```yaml
achievements:
    first_win: "First victory"
```

Then grant one with the `unlock` effect anywhere effects run (front matter, a choice's
`effects:`, or a `/` line effect):

```yaml
choices:
    - label: Claim the badge
      effects:
        - unlock first_win
```

An `unlock` naming an id the config never declared fails the build (`unlock_unknown`).

Endings are `end: true` nodes reached with an empty call stack (a tunnel's terminator resumes
its caller, so it does not count). Each ending you reach is recorded, and the title screen's
**Extras** button opens a gallery: reached endings by title beside their `shots.py` thumbnail,
unreached ones as `???`, plus a
ticked list of achievements (unseen ones also show `???`). The first grant pops a toast in
the bottom-right for about four seconds, with a scale-up and a shine sweep across the card
(the pop stands down under reduced motion), and the next visit greets you with a recap line -
where the last run stopped, and your endings and achievement counts.

Demo: `story/achievements-test.md` (claim a badge through a tunnel, then reach an ending) and
`story/achievements-badge.md` (the tunnel's terminator).

## NG+ unlocks

Alongside badges, `config.yaml` declares persistent content gates - the NG+ half of design
4.3: finish once, keep the content. Same `unlock` effect, own registry:

```yaml
unlocks:
    secret-door: "The secret door"
```

The declaration decides which registry takes the grant, and `unlocked(id)` reads gates back
anywhere a condition works: choice `if:` with an optional `lock:` reason, `/if` blocks, inline
`{unlocked(id): ...|...}` fragments, `next if:`. The grant writes `localStorage` like a badge,
so a gate opened in one session stays open in every later one; a shared link replays its run's
gates like any flag but never writes your meta. **Extras** lists unlocks behind `???` until
earned, exactly like achievements, and the first grant pops an `Unlocked: <title>` toast. An id
no block declares fails the build: `unlock_unknown` for effects, `unlocked_unknown` for
conditions.

Demo: `story/unlock-test.md` (the hall: wedge the door, reload, it is still open),
`story/unlock-wedge.md` (the wedge moment on the way back) and `story/unlock-bonus.md` (the
room behind it).

## Gating and prose UX

A choice may carry `lock: <reason>` beside its `if:`: when that `if` is the gate that fails,
the button stays on screen instead of vanishing - disabled, reason under the label - while
every other gate (a spent `once`, a failed `chance`, a revisit-blocked target) keeps hiding it
as before. `lock` needs an `if` (a build error without one) and is display-only, so
lone-button advance, fallbacks and timeouts behave exactly as they did. Frontmatter and inline
choices both take it, and `?debug` marks them `[~] label (locked: reason)`.

Labels and reasons format like prose: `t()` fills `{var}` on the translated and untranslated
paths alike, then `marked.parseInline` + `DOMPurify.sanitize` render `*italic*`, `**bold**`,
`~~strike~~` and backtick code, with the source string kept as the translation key. A line
whose whole content is `[...]` draws the label of the pick that brought you here in brackets;
with no response yet it draws nothing - no text, no history entry, no rollback target. See
`story/gating-test.md` and `story/gating-hall.md`.

## Markers

Colours are either a name from `site/named_colours` or a hex value like `#ef0`.

Line-wide markers must be the only thing on their line: `/pause`, `/background`, `/focus`,
`/effect reset`, `/weather`, `/sfx`, `/ambience`, `/voice`, `/message-title`, `/letter`,
`/handwriting`, `/note`, `/aside`, `/journal`, `/input`, `/show`, `/expr`,
`/hide`, `/move`, `/flip`, `/shake`, `/flash`, `/atmosphere`, `/atmosphere-mood`, `/accent`,
`/accent-mood`, `/bars` and `/after`. Everything else is inline and can sit anywhere
in the text, with the marker itself stripped out.

| marker | effect |
| --- | --- |
| `/pov name` | the rest of the line is spoken by `name`, marked in its own colour (see `theme.povStyle`) |
| `/message name` | the line renders as a chat message from `name` |
| `/message-unsent name` | same, but shown as an unsent message |
| `/message-title title` | sets the chat window title (line must not contain `/`) |
| `/colour name` or `/colour #ef0` | text colour for the line; `/reset` returns to default |
| `/background name` or `/background #ef0` | fades the page background, or hard-cuts it with a trailing `cut`; `/background reset` returns to default |
| `/focus 80%` | vignette focus around the text; `/focus reset` clears it |
| `/effect reset` | clears background effects |
| `/pause 1s` / `/pause 500ms` | waits before continuing |
| `/pace slow` | scales the typing speed of the line |
| `/pace 200ms` | absolute ms per character |
| `/bounce` `/blink` `/glow` `/wave` | animation applied to the line; several can be combined |
| `/rain` `/snow` `/fog` `/fireflies` `/sunny` | weather effect; `/clear` or `/none` stops it |
| `/sfx name` | plays `site/audio/name` once; line must contain nothing else |
| `/ambience name` | loops `site/audio/name` as a sound bed under the music; `/ambience none` stops it |
| `/show name@left` | puts a sprite from `site/sprites/` on the stage; slot is `left`, `center` or `right` |
| `/expr name@happy` | changes that sprite's picture to `name-happy.ext`; no `@expr` returns to `name.ext` |
| `/hide name` / `/hide all` | takes a sprite, or the whole stage, off screen |
| `/move left/right/off` | entry style for later `/show`s: slide in from that side, or fade in place (`off`, the default) |
| `/flip name` | mirrors the sprite; `config.yaml` `flip:` picks toggle, zoom-pop or off |
| `/shake [px]` | rattles the screen for 350 ms; `shakeScale` in `config.yaml` sets the default amplitude |
| `/flash [colour]` | full-screen flash that fades over `fadeDuration`; white when none is named |
| `/atmosphere name` | a lighting wash over the story at a 45% cap; `off`/`none`/`reset`/`clear` take it off |
| `/atmosphere-mood term` | scales the wash, `0` to `1`; `term` is `name`, `name op name` or `name op number` over vars |
| `/accent name` | retints the UI highlight and the sprites' glow; the clear words return to `theme.accentColour` |
| `/accent-mood term` | scales the accent with the same term grammar, `0` faded to `1` full |
| `/bars [on\|off]` | cinematic letterbox bars over the page; bare `/bars` is `on` |
| `/after <n> <effect>` | queues the effect for `<n>` turns later; `/after clear` wipes the queue |
| `/voice file` / `/voice none` | sets the blip later lines tap while they type; `none` stops it |
| `/letter <text>` | a line of a letter; consecutive lines share one paper sheet (4.23) |
| `/handwriting <text>` | a line of a handwritten note; consecutive lines share one sheet (4.23) |
| `/note <text>` | a sticky note card; consecutive lines share one card (4.26) |
| `/aside <text>` | an out-of-character aside, centred and italic; consecutive lines share one block (4.26) |
| `/journal <text>` | files the line into the reader's journal panel; draws nothing (4.26) |

`fastest`, `faster`, `fast`, `slow`, `slower`, `slowest` are the named paces; their multipliers
come from `paceMultipliers` in `config.yaml`.

# Configuration

`config.yaml` holds the tuning values: text/choice/fade speeds, colours, text width, pace
multipliers and the default POV colours. The site loads it directly, so edits take effect on
reload; the deploy workflow copies it next to `site/` before generating.

`autoAdvance` (ms) makes a linear story read hands-off: after a node's text finishes, its only
choice is followed automatically once the delay elapses. It only ever fires when a node has
exactly one choice, so branching points are never guessed at, and any reader input cancels it.
`0` (the default) disables it.

`typewriter: false` swaps the character-by-character reveal for the plain line fade, and
`blipInterval` (ms) is how often a line taps its `/voice` blip while it types.
`nodeTransitionTime` (ms) is how long a node takes to fade and rise in when it draws; `0`
disables the entrance.
`presentation: book` picks the default reading surface - `book` is the scrolling document,
`textbox` the classic fixed bottom box (see Presentation modes below) - and a node's
`presentation:` front matter overrides it while that node is live.

`hud: [name, ...]` lists the vars the bottom bar shows beside the current chapter label; each
renders as `name: value` once the story has set it (unset vars leave their slot out), and a
node's `chapter:` front matter is the sticky label the bar keeps until another node changes
it. The bar hides on the title screen and whenever it would be empty. A live walk into a new
chapter announces itself with a chapter card first (see Chapter cards).

`hud_bars: {<var>: <max>}` draws the listed vars as progress bars in the same bar, after the
text entries: the fill covers the value over the max and the value reads `v/max`, both clamped
(see HUD stat bars below).

`titleButton` configures the toolbar's **Title** button: a string is the label it shows (the
default is `Title`) and `false` leaves it off the bar. It parks the run behind the title
screen without moving any state, so Continue, the link and your saves all pick up where you
left off.

`autosave: false` turns off the safety net under the manual slots: every state move normally
parks the run in `localStorage`, so a fresh visit (no `?state=` in the URL) can offer
**Continue** on the title screen. A URL state always wins over the autosave, and turning it
off stops both the writes and the boot-time Continue.

The `theme:` block is the story's visual identity, applied before a reader ever touches
Settings:

- `font` / `uiFont` - font stacks for the story text and for the controls
- `textColour` / `darkTextColour` / `backgroundColour` - the core palette
- `accentColour` - primary buttons, hovers and focus rings
- `panelColour` / `toolbarColour` / `toastColour` - base colours for the frosted chrome
  (panels and the title screen, toolbar and bottom bar, achievement toast); each surface
  keeps its own transparency mix, and an absent key follows `backgroundColour`
- `choiceColour` - base colour for choice buttons (fill and border); absent, they follow
  `accentColour`, so `/accent` still retints them
- `custom` - a map of any other CSS variable to a value, applied last so it wins over the
  named keys; the `--` prefix is optional (e.g. `--fg` for the toast's text colour)
- `cornerRadius` - rounding for buttons, choices and panels
- `povStyle` - `header` for a subtle coloured heading over the block, or `box` for the
  original outlined panel

The older top-level `textColour`, `darkTextColour`, `backgroundColour` and `redoButtonColour`
keys still work; `theme:` wins when both are present.

# Controls

The toolbar at the top of the page gives you:

- **Back** - undo the last choice (also wired to the browser Back button)
- **History** - every line read so far, grouped under chapter headers with the line you are
  on marked; click an earlier line to land on that exact line and drop everything after it,
  then press on to draw one line at a time
- **Skip** - fast-forward the current node's remaining text, then keep going through nodes
  you have already read; it stops at the first node you have not
- **Save** - a Quicksave row plus three save slots in `localStorage`, with load and delete;
  each row carries a thumbnail of the stage it was written on plus the node, the chapter and
  the line you were reading, your playtime and when you saved it
- **Stats** - your personal numbers from `localStorage`: play time, endings found,
  achievements, unlocks, nodes read and saves written, each against the story's total
- **Share** - copy a link that reopens exactly this moment (the same `?state=` blob Back and
  loads already use); the address bar always holds it too
- **Title** - park the run behind the title screen (nothing is lost: the link still reopens
  this moment) and come back through Continue; `titleButton` in config.yaml relabels it, and
  `false` leaves it off the bar
- **Continue** (title screen) - resumes the parked run, or on a fresh visit the last run
  autosaved; `autosave: false` in config.yaml turns the autosave off
- **Settings** - text speed (ms per character), font size, reduced motion, high contrast, auto
  reading, timed choices, choice layout (compact, wide), volume, mute, language (when the
  story ships translations), and a Reset row
- **⋯** - whichever controls cannot act yet (Back, Rollback, History, Skip, Stats, Threads,
  Share, Title), parked disabled until their moment comes; Save and Settings never park, and
  on the title screen the bar keeps only Settings and Stats

`Esc` closes any open panel.

Append `?debug` to any URL for a debug overlay: the current node and variant, the full state
dump, and a per-choice table showing which choices are visible and exactly why a hidden one
failed - its condition, its chance roll, or a `once` already spent.

While reading you can also:

- **Click anywhere** (or press `Space` / `Enter`) - finish the current line's reveal, or, when
  the story is at a single choice, follow it; a branching point still needs an explicit pick
- **Scrolling up** pauses the follow: the story stops yanking the view down until you scroll
  back to the bottom, where tracking picks up again; a **Jump to latest** button sits
  bottom-right while you are away and returns you to the live line
- **`1`-`9`** - pick that numbered choice directly
- **Arrow keys** - walk the ring between the choices on screen; `Enter` / `Space` takes the one it
  sits on, and `1`-`9` still jumps straight to a numbered choice
- **`Ctrl+S` / `Ctrl+Shift+S`** - quicksave, and load it back again (`Cmd` on macOS); both are
  ignored while a form control has focus

## Defaults and resets

Fresh readers land on sensible defaults: text at 15ms a character, `autoAdvance` at 800ms,
Auto reading on, music at half volume, a pale lilac accent and the bundled Literata face for
the story text (SIL OFL, `site/fonts/`, so the page never waits on a font CDN). The three
libraries the renderer cannot run without - `marked` 15.0.12, `js-yaml` 4.1.0 and `DOMPurify`
3.5.0 - ship pinned in `site/vendor/` for the same reason: a dropped CDN request used to leave
the story with no text at all.

The title screen greets every visit, even with a `?state=` link in the address bar: Continue
opens that run (the URL always wins over the autosave) and New story starts over. The card is
set like a book, and a node's choices fade in as one group instead of filing in one by one.

Settings groups its rows under short headings - Reading, Presentation, Choices, Audio, Look and
Resets - and adds the options readers asked for: a Presentation kill-switch (Auto follows each
page, Book or Classic textbox pins the run), type lines one at a time, save progress
automatically, chapter announcements, transition speed (100 keeps the story's timings, 0 swaps
instantly), blip volume, an accent colour override and a story font override. Every one
defaults to following the story's config and persists in `settings.v2` with the rest.

Settings ends with a **Reset** grid of six buttons whose reach grows with every option: restart
the story or reset the settings apply at once, while removing achievements, clearing saves,
clearing personal stats or clearing the whole cache each ask in a confirmation first, because
those four cannot be undone; clear cache wipes every `vn-template.*` key and returns to the
title.

# Media

Drop files into `site/images/` (backgrounds), `site/audio/` (music and sound effects) and
`site/sprites/` (character pictures), then reference them by filename from frontmatter
(`image:`, `music:`) or a `/sfx`, `/voice`, `/show` or `/expr` marker. The
validator fails generation if a referenced file is missing. Music loops and crossfades between
nodes; the volume and mute controls in Settings apply to music and sfx alike.

A demo set ships with the template (`demo-room.png`, `demo-loop.wav`, `blip.wav`,
`confirm.wav`, `success.wav`) so the demo pages have something to play; replace or delete them
once your own media goes in.

# Checks

`python3 tools/generate_story.py` runs 77 checks over the story. Failures (❌) stop generation and
exit non-zero; warnings (⚠️) are printed but let the story through. CI runs the same generator,
`ruff check`/`ruff format --check`, the pytest suite and the render battery (headless drivers
over a scratch build, design 4.12) on every push and pull request, and deploys to GitHub Pages
from `main`.

The emitted `site/story.json` has a second, machine-readable contract: `schema/story.schema.json`
(JSON Schema draft 2020-12) describes every key the compiler can write, and `tests/test_schema.py`
validates the built artifact against it on every pytest run - a token or effect op the renderer
does not know fails the test instead of rendering as nothing. `docs/ir.md` is the field-by-field
reference for the IR the artifact is emitted from.

Two of the checks are about the words themselves: `prose_lint` fails a repeated word or a double
space in a prose line (markers and blanks are not prose). When a hit is deliberate, silence it
with a comment on the line or directly above it - `// lint: ignore invalid_links: demo choice
for the tutorial` - the check name must be real and the reason is required; suppressed hits
vanish from the listing, CI annotations and the editor's diagnostics, and `--report` lists every
suppression with whether it still fires.

Among the warnings is `contrast`: every authored colour pair (a `/colour` marker or frontmatter
`colour:` against a `/background` marker, frontmatter `background:` or the theme) has to reach
WCAG AA's 4.5:1 against the background actually in effect, and the pair is reported with its
file and line. The template keeps one deliberate failure as the live demo - `story/colour-test.md`
puts `/green` on the theme background at 3.75:1. A fresh clone warns four times in all: that
`contrast` hit, `invalid_links` from the shared menu's deliberate `to: not-done` choice (the
no-implementation demo, which the runtime answers with a placeholder page),
`escapable_looping_nodes` because every demo page cycles back through that same menu, and
`line_effect_divergence` from `story/divergence-test.md`, whose `/set` sits below the `/if`
that reads it.

The errors include `var_types`: `vars` holds bool/number/string/list and the runtime trusts you,
but `==`/`!=` compare strict and a string against a number reads `NaN`, so a name written as two
scalar types - or compared against a literal of the other type - fails the build at the writing
and reading parts. The compiler's pytest suite lives in `tests/` (`python3 -m pytest`).
