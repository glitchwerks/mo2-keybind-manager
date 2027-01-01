# In-game keybind viewer

Press **F11** by default to look up an action or key combination in Skyrim. The viewer shows effective bindings found by MO2. With the save-aware viewer (#107), this may include supported assignments from an explicitly selected save. The snapshot identifies its source independently of Skyrim's current loaded save. The viewer is read-only. [Issue #36](https://github.com/glitchwerks/mo2-keybind-manager/issues/36) covers browsing. Live input monitoring is tracked in [#37](https://github.com/glitchwerks/mo2-keybind-manager/issues/37).

## Released plugin and optional viewer

The 1.8.0 MO2 plugin includes the schema 2 save-aware exporter for viewer 0.3.0.
The earlier 1.7.0 plugin and viewer 0.2.0 supported profile-only exports.
See [installation](../../README.md#install) and #53.
The 2.0.0 plugin and viewer 0.4.0 use the shared production browsing assets
and paired schema 3 and schema 2 publications. A legacy exporter remains
readable with reduced capabilities and an explicit notice (#143).

1. Install **Magelight UI 1.12.0 or newer** with its runtime requirements for your game. For Skyrim SE 1.5.97, use SKSE64 and the SE Address Library. See [host requirements](https://github.com/Severause/MagelightUI#requirements) and [file reads](https://github.com/Severause/MagelightUI/blob/main/docs/MANIFEST.md#reading-files) (fetched 2026-12-20).
2. Close MO2. Extract **keybind-manager-support-2.0.0.zip** outside the installation and follow the [local WebEngine support setup guide](../webview-support-setup.md) for MO2 2.5.0 or 2.5.2. Extract **keybind-manager-2.0.0.zip** into MO2's plugins directory, configure `webview_support` as described in that guide, and restart MO2. Confirm the plugin version in the dialog. The plugin serves the profiles in that instance (#69, `keybind_manager/plugin_tools.py:L183-L245`).
3. Install **keybind-viewer-magelight-0.4.0.zip** as a mod. Keep the top-level Magelight folder directly under virtual Data, even if MO2 warns about the folder. Enable the companion in the desired profile. It has no ESP (`tools/package_viewer.py:L22-L31`, [manifest layout](https://github.com/Severause/MagelightUI/blob/main/docs/MANIFEST.md), fetched 2026-12-20).
4. Open **Tools → Keybind Manager → Viewer key…** to check F11 or choose another key. The picker checks the full dialog scan, including hidden contexts, hidden mods, modifiers and supported saved assignments. **Save anyway** accepts a potential overlap. The launcher key and other explicit Magelight assignments are reserved. Choose **Launcher only** to disable the direct shortcut. If the launcher key is disabled, this requires enabled gamepad input and a valid launcher chord (#77, `keybind_manager/ui/native_host.py`, `keybind_manager/viewer_key.py:L31-L71`).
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
| `keybind-viewer-magelight-0.4.0.zip` | The viewer mod, versioned by its manifest. |
| `keybind-manager-exporter-0.4.0.zip` | A copy of the matching plugin stamped `magelight-0.4.0` for testing. If testing this build, back up the regular plugin outside MO2's plugins directory and replace it with this copy while MO2 is closed. |
| `keybind-viewer-preview.html` | Standalone browser preview with synthetic golden-profile data. It can exercise browsing without a game or live profile. |

### Publish a save snapshot

1. Browse saves in Keybind Manager and use the selected save. Wait for the scan to finish.
2. Choose **Tools → Publish selected save to viewer**. The dialog publishes the successful scan and remembers the selection for this profile. The viewer displays the save caption, profile, UTC publication time and coverage. The current loaded save remains unknown.
3. Launch through MO2. The callback checks the published filename uniquely against the active profile's save inventory and verifies the file/co-save revision before rescanning and before replacing the export. Missing, structurally unreadable, ambiguous or changed saves fall back to profile-only data with a notice. A valid save with no recovered controls remains a selected save snapshot.
4. Changing or clearing the desktop selection invalidates the prior save publication for that dialog's profile. With no save selected, choose **Tools → Publish profile-only snapshot to viewer** to publish immediately. The save browser's transient selection is separate from the remembered publication choice.

## Controls

The shared viewer uses the same [query grammar](key-filtering.md#query-examples),
filters, grouping and inspector as the desktop application. Native desktop
operations are unavailable in game. The shared projection exposes visible
bindings, including inactive entries, with published findings and safe source
descriptions.

| To | Keyboard | Controller |
| --- | --- | --- |
| Search mods, actions, contexts or chords | / or Ctrl+F, then Down to return to bindings | Use the filters for text-free browsing |
| Move between filters, bindings and inspector | Left / Right | D-pad left / right |
| Navigate rows, group headings and inspector details | Up / Down | D-pad up / down |
| Activate a focused control or open the inspector | Enter | A |
| Close the viewer | Esc | B |

The viewer remembers search, grouping, sorting and filter choices per profile
when local storage is available. **Reset** clears search and filters. The
controller column describes Magelight's key mapping. Physical input and
return to gameplay are part of installed-host qualification.

## Synthetic developer preview

The companion build copies the shared assets from
[assets/viewer](../../keybind_manager/assets/viewer/). The development preview
embeds those resources and a synthetic projection, with a local-only content
security policy. It exercises the shared browsing interface without network
access or game files. Phase #149 retires the MO2 actions that create external
browser documents from live scans. The browser preview remains a development
and verification artifact.

## Design and validation

- **UI choice.** Magelight provides a searchable HTML panel with host-managed input and file access. The earlier UIExtensions design used nested lists. The Prisma UI option required a custom bridge. The viewer ships without a custom DLL or Papyrus scripts (#36, `Magelight/KeybindManager/manifest.json:L1-L21`).
- **Launch scan.** The [MO2 launch callback](https://www.modorganizer.org/python-plugins-doc/autoapi/mobase/index.html#mobase.IOrganizer.onAboutToRun) (fetched 2026-12-20) checks the executable and active companion before scanning. MO2 applies saved overrides, omits hidden contexts and mods and writes paired `projection.json` and `viewer.json` publications. The schema 2 file is the commit marker. A scan failure or selection change writes an unavailable marker when the profile and companion are still active. See the [projection contract](shared-ui-projection.md).
- **Data.** The portable schema 3 projection carries visible rows, findings, coverage, profile/save identity and safe source details. Physical paths and native actions remain in MO2. Schema 1/2 remains readable with reduced capabilities. The manifest requests file reads only from the export folder (`keybind_manager/projection.py`, `Magelight/KeybindManager/manifest.json`).
- **In-game check.** For this build, compare published supported save bindings and profile-only bindings against MO2, hide an overridden context and mod, reopen with filters set and switch profiles without opening the dialog. Verify clear/change invalidation and fallback for unavailable saves. Check shortcut reassignment, controller navigation, closing with other overlays present and startup time. If the panel stays closed, check Magelight.log for a rejected manifest or duplicate shortcut (#36, [host troubleshooting](https://github.com/Severause/MagelightUI/blob/main/docs/TROUBLESHOOTING.md), fetched 2026-12-20).
