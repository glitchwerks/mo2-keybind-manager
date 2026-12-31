# In-game keybind viewer

Press **F11** by default to look up an action or key combination in Skyrim. The viewer shows effective bindings found by MO2. With the save-aware viewer (#107), this may include supported assignments from an explicitly selected save. The snapshot identifies its source independently of Skyrim's current loaded save. The viewer is read-only. [Issue #36](https://github.com/glitchwerks/mo2-keybind-manager/issues/36) covers browsing. Live input monitoring is tracked in [#37](https://github.com/glitchwerks/mo2-keybind-manager/issues/37).

## Released plugin and optional viewer

The 1.8.0 MO2 plugin includes the schema 2 save-aware exporter for viewer 0.3.0.
The earlier 1.7.0 plugin and viewer 0.2.0 supported profile-only exports.
See [installation](../../README.md#install) and #53.

1. Install **Magelight UI 1.12.0 or newer** with its runtime requirements for your game. For Skyrim SE 1.5.97, use SKSE64 and the SE Address Library. See [host requirements](https://github.com/Severause/MagelightUI#requirements) and [file reads](https://github.com/Severause/MagelightUI/blob/main/docs/MANIFEST.md#reading-files) (fetched 2026-12-20).
2. Close MO2 and extract **keybind-manager-1.8.0.zip** into its plugins directory. Restart MO2 and confirm the plugin version in the dialog. The plugin serves the profiles in that instance (#69, `keybind_manager/plugin_tools.py:L183-L245`).
3. Install **keybind-viewer-magelight-0.3.0.zip** as a mod. Keep the top-level Magelight folder directly under virtual Data, even if MO2 warns about the folder. Enable the companion in the desired profile. It has no ESP (`tools/package_viewer.py:L22-L31`, [manifest layout](https://github.com/Severause/MagelightUI/blob/main/docs/MANIFEST.md), fetched 2026-12-20).
4. Open **Tools → Keybind Manager → Viewer key…** to check F11 or choose another key. The picker checks the full dialog scan, including hidden contexts, hidden mods, modifiers and supported saved assignments. **Save anyway** accepts a potential overlap. The launcher key and other explicit Magelight assignments are reserved. Choose **Launcher only** to disable the direct shortcut. If the launcher key is disabled, this requires enabled gamepad input and a valid launcher chord (#77, `keybind_manager/ui/dialog.py:L526-L535`, `keybind_manager/viewer_key.py:L31-L71`).
5. Launch SKSE or Nolvus Launcher from MO2. Check the profile and UTC export time in the viewer. Refresh rereads the export. Relaunch through MO2 to rescan. An explicitly published save is refreshed when it remains valid; otherwise the launch uses profile-only data.

**Shortcut scope.** Saving updates the viewer entry in `SKSE/Magelight.json` under the game's Documents folder. The picker shows the full path and rejects a save if the settings changed while it was open. This affects every profile sharing that file on the next launch. When only a packaged settings file exists, the picker copies its settings into Documents before applying the change. To roll back, restore the old shortcut, disable the companion and restore the previous plugin with MO2 closed. See `keybind_manager/plugin_tools.py:L247-L260`, `keybind_manager/viewer_key.py:L74-L93` and [Magelight settings](https://github.com/Severause/MagelightUI/blob/main/docs/TROUBLESHOOTING.md#magelightjson) (fetched 2026-12-20).

### Shortcut picker

Search by key name or choose **Capture key** and press one key. **Esc** cancels capture. A modifier combination leaves the previous choice intact. Select an **In use** key to preview the mods, actions and contexts before saving. **Reserved** keys cannot be saved (#45, PR #57).

## Local builds

Run `python tools/package_viewer.py` from the repository root. The build
creates three files in `dist/` (`tools/package_viewer.py:L16-L68`,
`tests/test_viewer.py:L70-L103`).

| File | Purpose |
| --- | --- |
| `keybind-viewer-magelight-0.3.0.zip` | The viewer mod, versioned by its manifest. |
| `keybind-manager-exporter-0.3.0.zip` | A copy of the matching plugin stamped `magelight-0.3.0` for testing. If testing this build, back up the regular plugin outside MO2's plugins directory and replace it with this copy while MO2 is closed. |
| `keybind-viewer-preview.html` | Standalone browser preview with synthetic golden-profile data. It can exercise browsing without a game or live profile. |

### Publish a save snapshot

1. Browse saves in Keybind Manager and use the selected save. Wait for the scan to finish.
2. Choose **Tools → Publish selected save to viewer**. The dialog publishes the successful scan and remembers the selection for this profile. The viewer displays the save caption, profile, UTC publication time and coverage. The current loaded save remains unknown.
3. Launch through MO2. The callback checks the published filename uniquely against the active profile's save inventory and verifies the file/co-save revision before rescanning and before replacing the export. Missing, structurally unreadable, ambiguous or changed saves fall back to profile-only data with a notice. A valid save with no recovered controls remains a selected save snapshot.
4. Changing or clearing the desktop selection invalidates the prior save publication for that dialog's profile. With no save selected, choose **Tools → Publish profile-only snapshot to viewer** to publish immediately. The save browser's transient selection is separate from the remembered publication choice.

## Controls

Viewer search uses words and chords such as `ctrl+k`. It matches all terms
against mod, action, context or key labels. The MO2 [query grammar](key-filtering.md#query-examples)
is specific to the desktop dialog (`keybind_manager/assets/viewer/viewer.js:L22-L53`).

| To | Keyboard | Controller |
| --- | --- | --- |
| Search mods, actions, contexts or chords such as `ctrl+k` | / or Ctrl+F, then Enter to return to mods | Use the filters for text-free browsing |
| Move between mods, bindings, context, device and Reset | Left / Right | D-pad left / right |
| Select a mod, scroll the bindings or change a filter | Up / Down | D-pad up / down |
| Open or close the context list, or activate Reset | Enter | A |
| Close the viewer | Esc | B |

The viewer remembers search text, mod, context and device per profile name if local storage is available. **Reset** clears them. The controller column describes Magelight’s key mapping. Physical input and return to gameplay still need in-game verification (`keybind_manager/assets/viewer/viewer.js`, [Magelight manifest](https://github.com/Severause/MagelightUI/blob/main/docs/MANIFEST.md), fetched 2026-12-20).

## Offline browser viewer

The standalone viewer (#108) uses the same HTML, CSS, JavaScript, fonts and
snapshot schema as the Magelight viewer. The canonical assets are packaged
with the MO2 plugin from [assets/viewer](../../keybind_manager/assets/viewer/);
the companion build copies them to the manifest's Magelight resource paths.
The preview uses the standalone export with synthetic data.

Tools actions **Open in browser** and **Export browser viewer…** use the
latest successful dialog scan, applying its current visibility settings and
selected save. They validate the profile and save revision before writing.
Open creates a temporary document available during the MO2 session; Export
creates an HTML file at the chosen location. The browser receives embedded
JSON and inline resources with a local-only content security policy. The
document can also read a selected local JSON file through **Import JSON…**.
Invalid imports clear the displayed bindings and display an error. The
snapshot is read-only and can be refreshed from the current embedded or
imported data.

For verification, open the profile-only and selected-save scans with the
Magelight companion disabled. Compare representative active assignments,
coverage, visibility and filters with MO2, close the dialog, and confirm a
saved HTML file still works without network access. Import valid, malformed
and unsupported snapshots. Confirm invalid files show a clear message.

## Design and validation

- **UI choice.** Magelight provides a searchable HTML panel with host-managed input and file access. The earlier UIExtensions design used nested lists. The Prisma UI option required a custom bridge. The viewer ships without a custom DLL or Papyrus scripts (#36, `Magelight/KeybindManager/manifest.json:L1-L21`).
- **Launch scan.** The [MO2 launch callback](https://www.modorganizer.org/python-plugins-doc/autoapi/mobase/index.html#mobase.IOrganizer.onAboutToRun) (fetched 2026-12-20) checks the executable and active companion before scanning. This adds startup time and keeps profile switches independent of opening the dialog. MO2 applies saved overrides, omits hidden contexts and mods and writes **Overwrite → SKSE → Plugins → KeybindManager → viewer.json**. Scan failure produces an unavailable marker when the launch profile and companion are still active. A selection change clears the dialog profile's published save choice. It writes an unavailable marker only when that profile remains active and the companion is enabled. Output write failure can leave stale data. Both launch and publication use the production scanner's results (`keybind_manager/plugin_tools.py`, `keybind_manager/viewer.py`).
- **Data.** Schema 2 includes profile, UTC time, snapshot mode/caption/notice, aggregate coverage and confirmed active rows containing mod, action, context, device, ordered key labels, source kind and winning provenance. Coverage counts active, unbound and other visible rows, recovered save-backed rows (including clears), hidden rows, unread and partial sources, skipped items and warnings. Source paths, unconfirmed assignments and conflict details remain in MO2. Schema 1 remains readable as a legacy profile-only snapshot. The manifest requests read access only to the export folder (`keybind_manager/viewer.py`, `Magelight/KeybindManager/manifest.json`).
- **In-game check.** For this build, compare published supported save bindings and profile-only bindings against MO2, hide an overridden context and mod, reopen with filters set and switch profiles without opening the dialog. Verify clear/change invalidation and fallback for unavailable saves. Check shortcut reassignment, controller navigation, closing with other overlays present and startup time. If the panel stays closed, check Magelight.log for a rejected manifest or duplicate shortcut (#36, [host troubleshooting](https://github.com/Severause/MagelightUI/blob/main/docs/TROUBLESHOOTING.md), fetched 2026-12-20).
