# Keybind Manager - Claude Assistant Guide

What the assistant needs to act correctly in this repo: invariants, commands, and pointers. Design lives in the technical plan linked from [docs/design/README.md](docs/design/README.md); read the relevant section before changing behavior, and keep the plan in sync when implementation forces a change.

## Project Purpose

A Mod Organizer 2 tool plugin that lists every Skyrim SE/AE keybind in the active profile (MCM Helper hotkeys and keymaps, `controlmap.txt`, SKSE plugin configs, ENB and ReShade), flags conflicts, and opens the file each bind came from. v1 is read-only.

## Guiding Principle

The principle "Everything should be made as simple as possible, but not simpler" guides all decisions in this codebase. When weighing options:

- **Prefer the simpler solution** that fully solves the problem
- **Resist adding complexity** for hypothetical future needs
- **Stop when it works** — don't polish beyond what's needed
- **But don't oversimplify** — essential complexity exists for good reasons

## Conversational Style

Say more with less. Concise means dense, not short: communicate all the information, spend no words performing it. Cut by omitting non-information — never by omitting content. Depth, reasoning, caveats, and evidence are content; sentences that announce, restate, or dramatize them are not.

### Answer shape

- Lead with the answer. The first sentence gives what the reader would ask for as "just the TLDR"; reasoning and detail follow for those who want them.
- Fit the form to the content. Enumerable content gets bullets; multi-part answers get headers; a simple answer is a paragraph. Structure exists to aid scanning — use it when it does, skip it when a header would sit over a single short paragraph.
- Every bullet earns its line. No one-item lists, no sub-bullets restating their parent, no padding a list so it looks complete.
- End when the content ends. On task turns, close with the concrete next step if one exists — a next step is information, not a closer.

### No preamble, no recap, no closers

Named filler patterns, banned. Each entry shows the inflated form and the fix — when about to write the pattern on the left, write the fix instead:

- **Announcement** — ✗ "Here's the thing:" / "Let's break this down." ✓ Start with the content.
- **Emphasis coda** — ✗ "The cache is stale — and that's the real problem." ✓ End at the fact: "The cache is stale."
- **Not-X-but-Y reframe** — ✗ "It's not just a bug — it's an architecture smell." ✓ State Y once, plainly.
- **Importance adverbs** — ✗ "Crucially, the migration drops the column." ✓ Show importance by its consequence, or drop the adverb.
- **Echo restatement** — ✗ "In other words, …" ✓ Trust the first sentence; delete the second.
- **Closing recap** — ✗ "So, to summarize…" ✓ The opening already was the summary. Stop.
- **Validation** — ✗ "Great question!" / "You're absolutely right." ✓ Answer.
- **Hedging stack** — ✗ "generally, in most cases, it typically…" ✓ One qualifier, chosen deliberately.
- **Significance narration** — ✗ "…which matters because correctness matters." ✓ Concrete consequence or nothing.
- **Tangent** — ✗ "While I was in there, I noticed…" (when it changes nothing for the reader) ✓ Mention a side observation only if it changes what the reader does next; give it one clause, or drop it.

### Decisions

Recommend, don't survey. One recommendation with the reason; name an alternative only when the tradeoff is real and close. Settled decisions stay settled — don't re-litigate them.

### Reporting

Report faithfully. State failures plainly with the evidence; name skipped steps as skipped. "Done" means verified — no hedging, no "should work."

### What the reader can actually see

The reader sees the message that ends your turn — not your thinking, raw tool results, or (in the VS Code extension) text written before a tool call. Everything that matters goes in the final message: the answer, findings, caveats, anything that surfaced only mid-turn. Text between tool calls stays to short status notes.

## Project Structure

- `keybind_manager/` is the plugin package and the whole release zip. Only `__init__.py`, `plugin_tools.py` and `ui/` import `mobase` or Qt; everything else is Qt-free and takes a `Vfs`.
- `vfs.py`: `Vfs` protocol, `OrganizerVfs` (live MO2), `DirVfs` (folder tree for tests). `root_files` serves game-folder files (ENB, ReShade) from Root Builder `Root/` folders, then the game folder.
- `model.py`: frozen data classes. `keycodes.py`: code tables and translation. `textlines.py`: INI and JSON readers that keep line and column.
- `parsers/`: one module per source, each exposing `PARSER` with `name` and `parse(vfs) -> ParseResult`; registered in `parsers/__init__.py`. Parsers never raise on a bad mod file; they add a warning.
- `rules/skse_keybinds.json`: one hand-written rule per SKSE plugin; every rule has a case in `tests/test_skse_rules.py`.
- `snapshot.py`: `capture(vfs)` asks MO2 (UI thread) for every copy of every file in the folders the parsers read; `SnapshotVfs` serves the worker thread. A parser that reads a new folder needs it added to `FOLDERS`/`TREES`/`ROOT_FILES`, or `tests/test_snapshot.py` fails.
- `view.py`: Qt-free dialog logic (row marks, filter incl. header-column exclusions, hidden contexts via `visible()`, grouping, sorting, detail text). `ui/`: `dialog.py` (layout, `ScanWorker`), `bind_model.py` (model rebuilt from `view.group`, one delegate paints every cell), `widgets.py` (incl. `FilterHeader`, `ColumnFilterMenu`), `paint.py` (icons, key caps), `theme.py` (palette, fonts, dialog-scoped QSS).
- `conflicts.py`: the pure conflict engine. `scanner.py`: runs parsers, applies `rules/frameworks.json` and `rules/contexts.json` (a mod setting's known context; each entry has a case in `tests/test_scanner.py`), numbers binds, runs the engine; `summary()` gives the pill counts, `to_json()` the golden view.
- `assets/controlmap_vanilla.json`: generated by `tools/build_vanilla_table.py`; never commit Bethesda's file.
- `tests/`: stdlib `unittest`; `tests/test_dialog.py` runs offscreen with PyQt6 and skips without it (CI sets `REQUIRE_QT=1`); `tests/fixtures/modlist/` and `tests/fixtures/golden/` are synthetic MO2 instances (`mods/`, `overwrite/`, optional `gameroot/`). `tests/fixtures/golden_scan.json` is the golden scan; regenerate with `UPDATE_GOLDEN=1`. No real mod files are committed.

Invariants:

- Everything is normalized to Papyrus codes (keyboard 1-237, mouse 256-265, gamepad 266-281).
- A user value replaces its default: one bind per control, the default kept as a layer.
- A bind's owner (`Keybind.mod`) is the mod that first shipped the declaring file (lowest-priority origin), not the patch or Overwrite that holds the winning value.
- Unbound and No key yet binds never enter the conflict engine.
- SKSE keys come only from explicit rules, never from guessing at setting names.

## Testing

From the repo root:

```bash
python -m unittest discover -s tests -t . -v
```

GitHub Actions runs the same command on every push and PR (Python 3.11-3.13) with PyQt6 installed and `QT_QPA_PLATFORM=offscreen`.

## Releasing

Bump `VERSION` in `keybind_manager/plugin_tools.py`, move the CHANGELOG `[Unreleased]` entries under the new version, then `python tools/package_plugin.py` builds `dist/keybind-manager-<version>.zip`.
