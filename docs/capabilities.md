# Engine capability map

A living inventory of what the engine does, so a new design section can
check what already exists without re-reading all of `design.md`. Update
this file when a wave lands; pointers are design.md sections (1.x
format, 2.x artifact, 3.x compiler, 4.x waves, 5.x phases) and README
sections. Everything below is shipped unless marked **in progress**.

## Authoring format (design 1.x)

- **Files** (1.1): `story/<id>.md` is a node, `story/<dir>/<name>.md`
  is a variant (random pick on first entry), `story/_...` is shared
  (macros, includes, `choices_from` menus); YAML frontmatter + prose
  body; an unknown key is a build error
- **Frontmatter** (1.2): structure (`start`, `end`, `revisit`, `title`,
  `chapter`, `next` + `if`, `choices_from`, `push`, `storylets`,
  `storylet`, `threads`, `sets`, `clear`, `vars`) and scene (`pace`,
  `colour`, `effect`, `pov`, `message-pov`, `message-title`,
  `background`, `weather`, `image`, `music`, `atmosphere`(+`-mood`),
  `accent`(+`-mood`), `bars`, `after`, `presentation`, `transition`)
- **Choices** (1.3): frontmatter and inline `/choices`...`/endchoices`
  carry `to`, `label`, `if`, `chance`, `once`, `fallback`, `next`,
  `at`, `lock`, `timeout`/`timeoutTo`, `then` (weave threads), exit and
  continue flavours; shared menus hide their target once read, `revisit`
  opts loops in, `push` (1.12) rides a file's choices until picked
- **Conditions** (1.4): one grammar, four levels (truth, equality,
  count quantifiers, and/or/not nesting) with `visited()`, `unlocked()`,
  `thread()`, `thread_done()`, `count()`
- **Effects** (1.5): one grammar, three spellings (frontmatter
  `vars:`/`sets:`/`clear`, line `/set` `/clear` `/roll`, choice
  `effects:`); fairmath `%+`/`%-` (4.10), list ops (4.11), arithmetic
  expressions (4.16), queued `/after` delays (4.15)
- **Text** (1.6): `{name}` subs, inline `{cond|...}`, sequences
  `{first.|again.}` and `{&...}`/`{~...}` cycles, `/if` visibility rule
  (1.7)
- **Structure**: includes/macros with `params:` (1.8), tunnels
  `call`/`return` (1.9), storylet pools (1.10), plot threads (1.11)

## Markers (design 1.6, full table in README `## Markers`)

Families: voice/style (`/pov` `/colour` `/pace` `/focus` `/effect`
`/pause` and the combinable `/bounce` `/blink` `/glow` `/wave`), scene
(`/background` `/weather` `/sfx` `/ambience` `/voice`), stage (`/show`
`/expr` `/hide` `/move` `/flip`), juice (`/shake` `/flash`
`/atmosphere` `/accent` `/bars` `/after`), paper (`/letter`
`/handwriting` `/note` `/aside` `/journal`), meta (`/set` `/clear`
`/roll` `/input` `/anchor` `/message-title`), choices
(`/choices`...`/endchoices`), messaging (4.39, **in progress**):
`/message` `/message-unsent` `/edit` `/delete` `/react` `/reply`
`/target` `/message-deleted` `/recap` `/day` `/time` `/read`, inline
`/image` `/edited`. Most markers own their whole line; spans (`/colour`,
`/pov`, `/pace`, line animations, `/image`, `/edited`) ride a line's
text.

## Artifact and runtime (design 2.x)

- `story.json` v2: conditions as ASTs, text as token streams, markers
  as `mk` records, effects as ordered lists; JSON Schema (2.5)
- State blob v2: unified `vars`, visits, inline-choice replay, thread
  beats; old versions refused (purity rule: render never mutates state,
  replay reproduces every step)
- Transition sequence (2.3) and runtime responsibilities (2.4)

## Compiler (design 3.x)

Pipeline parse -> expand (includes/macros) -> IR -> checks -> emit;
diagnostics carry `story/file.md:line:` (3.3); `docs/ir.md` documents
the artifact shapes.

## Checks and analysis (design 4.1-4.2)

- **76 checks** in the registry (errors and warnings), including
  `message_events` for the message lifecycle; suppress with
  `// lint: ignore <check>: <reason>`; the repo story's accepted
  baseline is exactly four warnings (`contrast`, `invalid_links`,
  `escapable_looping_nodes`, `line_effect_divergence`)
- Tooling: `--report` (HTML), `--diff`, `--dot`/`--graph`, `--github`,
  `--diagnostics`, `--watch`, `--preview`, `--sim`, `--strict`

## Reader runtime (design 4.3-4.39 waves)

- **Meta** (4.3): endings gallery, achievements, NG+ unlocks, autosave,
  share-the-exact-run permalink, return to title
- **Reading surface** (4.4, 4.31, 4.33, 4.34): history panel with
  search/formatting, jump-to-step (snapshots), line-precise jumps,
  skip-read, save slots with metadata and previews, rollback (P12)
- **Pacing and HUD** (4.5, 4.30): timed choices, auto reading, route
  recap, chapter label, HUD caption and stat bars, keyboard shortcuts
  (4.35)
- **Input** (4.6): `/input` text entry, font-size setting
- **Stage and juice** (4.7, 4.13-4.16): sprites, entry styles, mirror,
  shake/flash, atmosphere/accent dials, delayed effects, expressions
- **Sound and type** (4.8, 4.24): typewriter reveal with `/voice`,
  node transitions (4.29), ambience bed
- **Translations** (4.9): extract, `messages.pot`/`.po`, runtime
  lookup, `?lang=`, Settings language row, `--check-translations`
- **Author styling** (4.18-4.19, 4.25): theme chrome colours, `custom`
  theme, grouped choice headings, defaults and reset controls
- **Presentation** (4.21, 4.23, 4.26-4.27): book vs textbox modes,
  letters and handwriting sheets, notes/asides/journal, chapter cards
- **Reader polish** (4.22, 4.28, 4.32, 4.36): toolbar relevance,
  choice browsing, previously-picked choices, settings bench
- **Panels** (4.17): plot-thread tracker
- **Messaging** (4.39, **in progress**): typing indicators resolved by
  name, edits/deletes/replies/reactions, `/target` retargeting, images
  in bubbles, day/time dividers, read receipts, `/recap` continuity,
  new-messages pill

## CLI (`tools/generate_story.py`)

`--story-dir`, `--check-translations`, `--diagnostics`, `--diff`,
`--dot`, `--github`, `--graph`, `--preview`, `--report`, `--sim`,
`--strict`, `--translations`, `--watch`; render drivers live in
`run_drivers.py` and CI runs the matrix per mode.

## Tests and CI (design 4.12, 7)

- `tests/`: checks, conditions, effects, baseline and registry-size
  locks, sandboxed CLI flags, terminal player, gallery helper, mirror
  parity (`node:vm` sandbox over the same `script.js`)
- Render battery: `setup_build.py`, `static_test.py`, every
  `run_drivers.py` mode; `deno check site/script.js`
- CI: Lint + Render + Deploy; screenshots for new demo effects

## Writing a new wave (checklist)

1. Number it (next `4.x`); new syntax or semantics gets design rows
   first, CLI flags get a design record
2. Line markers: add the design 1.6 row and the README `## Markers`
   row; new checks: design 4.1 row and the registry count in all three
   places (4.1, README Checks line, `tests/test_cli.py`)
3. Ship a `story/` demo plus a README section under 20 non-empty lines
   (principle 6); regenerate the README TOC
4. Keep the four-warning baseline and the purity rule; no state
   writes from rendering
5. Verify per design 7: ruff, pytest, generator, `static_test`,
   affected drivers, `deno check`, then commit (one sentence) and push
