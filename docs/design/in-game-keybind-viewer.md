# In-game keybind viewer

Press **F11** by default to look up an action or key combination in Skyrim. The viewer shows the effective bindings MO2 found at launch. It cannot edit keys, see changes stored only in a save, or tell whether an action fired. [Issue #36](https://github.com/glitchwerks/mo2-keybind-manager/issues/36) covers browsing. Live input monitoring is tracked in [#37](https://github.com/glitchwerks/mo2-keybind-manager/issues/37).

## Released plugin and optional viewer

The [1.3.0 release](https://github.com/glitchwerks/mo2-keybind-manager/releases/tag/v1.3.0)
includes the exporter in the regular MO2 plugin. The viewer mod has its own
version. See [installation](../../README.md#install) and PR #52.

1. Install **Magelight UI 1.12.0 or newer** with its runtime requirements for your game. For Skyrim SE 1.5.97, use SKSE64 and the SE Address Library. See [host requirements](https://github.com/Severause/MagelightUI#requirements) and [file reads](https://github.com/Severause/MagelightUI/blob/main/docs/MANIFEST.md#reading-files) (fetched 2026-12-20).
2. Close MO2 and extract **keybind-manager-1.3.0.zip** into its plugins directory. Restart MO2 and confirm the plugin version in the dialog. The plugin serves the profiles in that instance (PR #52, `keybind_manager/plugin_tools.py:L81-L96`).
3. Install **keybind-viewer-magelight-0.2.0.zip** as a mod. Keep the top-level Magelight folder directly under virtual Data, even if MO2 warns about the folder. Enable the companion in the desired profile. It has no ESP (`tools/package_viewer.py:L22-L31`, [manifest layout](https://github.com/Severause/MagelightUI/blob/main/docs/MANIFEST.md), fetched 2026-12-20).
4. Open **Tools → Keybind Manager → Viewer key…** to check F11 or choose another key. The picker looks for the key in eligible bindings across the full dialog scan, including hidden contexts, modifiers and supported saved assignments. **Save anyway** accepts a potential overlap. The launcher key and other explicit Magelight assignments are reserved. Choose **Launcher only** to disable the direct shortcut. If the launcher key is disabled, this requires enabled gamepad input and a valid launcher chord (`keybind_manager/ui/dialog.py:L501-L510`, `keybind_manager/viewer_key.py:L31-L71`).
5. Launch SKSE or Nolvus Launcher from MO2. The launch scan has no selected character. It omits save-only keys, quest defaults and conditional Favorites slots (`keybind_manager/viewer.py:L18-L34` and `L48-L52`, `tests/test_hotkey_handlers.py:L69-L93`). Check the profile name in the viewer and hover over it for the UTC export time. Refresh rereads the export. Relaunch to rescan (`keybind_manager/plugin_tools.py:L24-L48`, `Magelight/KeybindManager/viewer.js:L191-L213` and `L252-L290`).

**Shortcut scope.** Saving updates the viewer entry in `SKSE/Magelight.json` under the game's Documents folder. The picker shows the full path and rejects a save if the settings changed while it was open. This affects every profile sharing that file on the next launch. When only a packaged settings file exists, the picker copies its settings into Documents before applying the change. To roll back, restore the old shortcut, disable the companion and restore the previous plugin with MO2 closed. See `keybind_manager/plugin_tools.py:L98-L110`, `keybind_manager/viewer_key.py:L74-L93` and [Magelight settings](https://github.com/Severause/MagelightUI/blob/main/docs/TROUBLESHOOTING.md#magelightjson) (fetched 2026-12-20).

### Shortcut picker in the 1.4.0 development build

Search by key name or choose **Capture key** and press one key. **Esc** cancels capture. A modifier combination leaves the previous choice intact. Select an **In use** key to preview the mods, actions and contexts before saving. **Reserved** keys cannot be saved (#45, PR #57).

## Local builds

Run `python tools/package_viewer.py` from the repository root. The build
creates three files in `dist/` (`tools/package_viewer.py:L16-L68`,
`tests/test_viewer.py:L70-L103`).

| File | Purpose |
| --- | --- |
| `keybind-viewer-magelight-0.2.0.zip` | The viewer mod, versioned by its manifest. |
| `keybind-manager-exporter-0.2.0.zip` | A copy of the plugin stamped `magelight-0.2.0` for testing. If testing this build, back up the regular plugin outside MO2's plugins directory and replace it with this copy while MO2 is closed. |
| `keybind-viewer-preview.html` | Standalone browser preview with synthetic golden-profile data. It can exercise browsing without a game or live profile. |

## Controls

Viewer search uses words and chords such as `ctrl+k`. It matches all terms
against mod, action, context or key labels. The MO2 [query grammar](key-filtering.md#query-examples)
is specific to the desktop dialog (`Magelight/KeybindManager/viewer.js:L22-L53`).

| To | Keyboard | Controller |
| --- | --- | --- |
| Search mods, actions, contexts or chords such as `ctrl+k` | / or Ctrl+F, then Enter to return to mods | Use the filters for text-free browsing |
| Move between mods, bindings, context, device and Reset | Left / Right | D-pad left / right |
| Select a mod, scroll the bindings or change a filter | Up / Down | D-pad up / down |
| Open or close the context list, or activate Reset | Enter | A |
| Close the viewer | Esc | B |

The viewer remembers search text, mod, context and device per profile name if local storage is available. **Reset** clears them. The controller column describes Magelight’s key mapping. Physical input and return to gameplay still need in-game verification (`Magelight/KeybindManager/viewer.js:L191-L213` and `L252-L290`, [Magelight manifest](https://github.com/Severause/MagelightUI/blob/main/docs/MANIFEST.md), fetched 2026-12-20).

## Design and validation

- **UI choice.** Magelight provides a searchable HTML panel with host-managed input and file access. The earlier UIExtensions design used nested lists. The Prisma UI option required a custom bridge. The viewer ships without a custom DLL or Papyrus scripts (#36, `Magelight/KeybindManager/manifest.json:L1-L21`).
- **Launch scan.** The [MO2 launch callback](https://www.modorganizer.org/python-plugins-doc/autoapi/mobase/index.html#mobase.IOrganizer.onAboutToRun) (fetched 2026-12-20) checks the executable and active companion before scanning. This adds startup time and keeps profile switches independent of opening the dialog. MO2 applies saved overrides, omits hidden contexts and writes **Overwrite → SKSE → Plugins → KeybindManager → viewer.json**. Scan failure produces an unavailable marker. Write failure can leave stale data. Both allow launch (`keybind_manager/plugin_tools.py:L24-L48`).
- **Data.** Schema 1 includes profile, UTC time and effective rows containing mod, action, context, device and ordered key labels. Source paths, unbound rows, overridden copies and conflict details stay in MO2. The manifest requests read access only to the export folder (`keybind_manager/viewer.py:L13-L52`, `Magelight/KeybindManager/manifest.json:L1-L8`).
- **In-game check.** The original NAC test confirmed opening and browsing (#36). For this build, verify shortcut reassignment, compare a modified chord with MO2, hide an overridden context, reopen with filters set and switch profiles without opening the dialog. Check controller navigation, closing with other overlays present and startup time. If the panel stays closed, check Magelight.log for a rejected manifest or duplicate shortcut (#36, [host troubleshooting](https://github.com/Severause/MagelightUI/blob/main/docs/TROUBLESHOOTING.md), fetched 2026-12-20).
