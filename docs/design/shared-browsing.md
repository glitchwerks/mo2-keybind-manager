# Shared browsing implementation and verification

Phase [#141](https://github.com/glitchwerks/mo2-keybind-manager/issues/141)
implements the reusable browsing UI on top of the schema 3 projection.
The `browse-model.js` domain layer consumes the published authoritative rows,
findings, counts, scopes and option catalogs. Browsing state holds a query,
facets, grouping, sorting and selection separately. `unified.html`,
`unified.css` and `unified.js` implement the shared display and controls.
See the [projection contract](shared-ui-projection.md) for the identity and
redaction rules, and the [migration sequence](unified-ui-v2.md) for the
subsequent host integrations in #142 and #143.

## Shared automated verification

Run these commands from the checkout with Node.js 22+ and Chrome/Chromium.
If the browser is outside the default locations, set `KEYBIND_CHROME` to its
executable path.

```text
node --test tests/browse-model.test.cjs tests/shared-browse-dom.test.cjs
```

The domain suite uses the committed v1.8 parity corpus in
`tests/fixtures/shared_projection.json`. The browser suite runs the same
scenario script, `tests/shared-browse-dom.cjs`, against the shared DOM in
different simulated host modes and viewports. Host commands have synthetic
callbacks during these tests. The legacy viewer suite continues to cover
existing schema 1/2 compatibility until cutover.

## Actual-host review

Create local, self-contained review documents from the exact shared assets,
committed synthetic projection and common scenario script. The documents
include local fonts and do not require network access. They are development
artifacts and contain no personal profile or saved-game data.

```text
python -m tools.build_shared_viewer_review --mode mo2 --checks --output dist/shared-review-mo2.html
python -m tools.build_shared_viewer_review --mode game --checks --output dist/shared-review-game.html
```

Omit `--checks` for an interactive synthetic review. The checked documents
run the shared DOM checks inside their actual rendering engine and display
the report. Capture the report, viewport and screenshot locally.

| Host | Qualification checks |
| --- | --- |
| MO2 Qt WebEngine | Use the isolated release installations qualified in [#139](mo2-webview-prototype.md). Load the review in an actual QWebEngineView, execute the shared suite at 1280×860 and 720×860, check layout, focus with Qt key events, console and renderer stability, close and reopen. |
| Magelight | Stage the game review as an isolated test viewer through MO2. Run at native game resolution. Check the common report, scaled layout, consistent dark selection controls and visible focus. Manually exercise mouse, keyboard and controller, including launcher open/close and return to gameplay. Restore the temporary viewer and verify save files and settings. |
| Development browser preview | Test the same read-only browsing and responsive components in Chromium with synthetic data; #143 verifies package parity and #149 retires user-facing browser export actions. |

Record actual device-input checks separately from DOM-generated events. A
passing shared scenario report confirms renderer and component behavior.
Real host actions, lifecycle and input capture are additional acceptance
checks for #142 and #143. Preserve local reports without publishing private
instance paths, screenshots or save details.
