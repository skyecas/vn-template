# Handoff: write the test branching story

You are writing a complete branching visual-novel story for the repo at
`/home/skiy/GitHub/vn-template`. The story lives in `test-story/`, beside
this brief, and is built with:

```
python3 tools/generate_story.py --story-dir test-story
```

This brief is `_brief.md` because the loader treats every plain `.md` under
the story dir as a story node; `_`-prefixed files are skipped. Leave it
where it is and do not rename it.

**Purpose**: a real narrative that stress-tests the vn-template compiler from
an author's perspective. It must feel like a story a person would actually
read, while quietly exercising the engine's hard corners so the compiler
cracks. You are an author first, a tester second.

## Read before writing

- `README.md` - the syntax reference; its Contents list has 49 sections.
  Read the section for every feature you use.
- `docs/design.md` - semantics. Sections 1-2 are the language, 4.x the checks.
- `story/*.md` - the demo story: a working example of every feature. Grep it
  for any marker you need (`grep -rn "/fairmath" story/` etc).
- `site/named_colours` - the colour names `/colour` and frontmatter accept.
- `config.yaml` - shared engine config. Do not edit it.

## The story itself

- A coherent short VN: one premise, a hub or two, choices that matter later,
  4-6 endings at minimum, at least two of them gated (stat, flag/unlock,
  thread completion, or a secret).
- Scale: roughly 40-70 parts. Dense interactions beat wide coverage.
- Every ending reachable; no accidental dead ends.
- This is NOT a feature catalogue. If a feature does not serve the plot,
  leave it out; the checklist below says what must appear somewhere, not
  on every page.

## Feature coverage (weave into the plot)

Story-level features that must appear at least once:

- **Frontmatter**: `start`/`end`/`revisit`, `title`, `chapter`, `next` with a
  condition, `image`/`music`/`sfx` using ONLY files that exist under `site/`
  (missing assets fail the build; `ls site/images site/audio site/sprites`).
- **Choices**: `if` (all grammar spellings), `lock` with a reader-facing
  reason, `once`, `chance`, `fallback`, `timeout`/`timeoutTo`, `heading`
  groups, `call`/`return`, `then` threads, `at` anchors.
- **Inline** `/choices` blocks (with an `at` anchor), choice browsing,
  previously-picked choices.
- **Weave**: thread open/beat/done, a gather node, thread tracker.
- **Storylets**: a pool with weights.
- **Tunnels**: call and pop back.
- **Shared content**: `push:` frontmatter, `choices_from` menu, `_`-files,
  `{{include}}`, `{{macro}}` with parameters.
- **Conditional text**: `/if` blocks including level-3 nesting, `{var}`
  interpolation, alternate lines (a node with several variants), and a
  revisit-friendly node.
- **Line effects**: `/set`, `/give`/`/take`, `/roll`, `/unlock`, `/clear`,
  `/thread_*`, and `/after` delayed effects.
- **Stats**: HUD bars, fairmath, count lists, expressions in conditions.
- **Gating**: flags/vars gating choices and prose, `unlocked()` reads.
  Check how the demo declares achievements before using them.
- **Presentation** (each at least once): `/colour`, `/effect`, `/pace`,
  `/pov`, `/message`, `/weather`, `/background`, `/sprite`, `/letters`,
  `/note`, `/aside`, `/journal`, `/chapter`, `/transition`, `/sfx`,
  `/voice`, `/typewriter`, `/ambience`, `/scene`.
- **Translations**: skip (they need `.po` maintenance; the demo covers them).

## Hard rules

- No em-dashes anywhere in prose; use `;` or `-`.
- Only create files under `test-story/` plus one README section. Do NOT edit
  `tools/`, `site/`, `docs/`, `story/`, `tests/`, `.github/` or `config.yaml`.
- Node ids unique, kebab-case, like the demo's.
- Aim for **zero warnings** (`--strict` clean). The demo's four accepted
  warnings are demo-specific. If a warning is structurally unavoidable
  (a hub menu can trip `escapable_looping_nodes`), restructure first; if that
  fails, silence exactly that hit with `// lint: ignore <check>: <honest
  reason>` on its line or the line above. Never blanket-suppress.

## Verification (from the repo root, all must pass)

1. `python3 tools/generate_story.py --story-dir test-story` - exit 0, zero
   failures; list any warnings.
2. `python3 tools/generate_story.py --story-dir test-story --strict` - exit 0
   is the goal.
3. `python3 tools/generate_story.py --story-dir test-story --report` - then
   read `site/report.html`: every ending reachable, no unintended dead-end
   funnels, the reachability table sane, ending difficulty spread out. The
   report is your balance editor; iterate until it reads well.
4. `python3 tools/generate_story.py` last, to restore the demo's
   `site/story.json` (step 3 overwrote it; it is gitignored either way).

## If the compiler cracks

You will likely hit some. Then:

- Do NOT edit compiler code. Record: the exact command, expected vs actual
  behaviour, the file/line involved, and a minimal repro.
- Work around a crack only when the story-side fix is honest (rewording,
  restructuring). Never disable a check to hide a real bug.
- Your final report must list every crack found, worked around or not.

## Deliverables

1. `test-story/*.md` - the story (this brief stays where it is).
2. A new top-level `# Test story` section appended to the END of `README.md`,
   under 20 non-empty lines: what it is, the build command, what it covers.
3. A final report: part and ending counts, full check results, each warning
   with its justification, a coverage map (feature -> the part exercising
   it), and the crack list.
