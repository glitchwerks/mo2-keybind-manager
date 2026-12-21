# Design docs

- Technical plan (MO2 integration, parsers, conflict engine, UI, milestones):
  https://claude.ai/artifact/N3opAJyzh4aBkobNEf4vAd
- Research, how Skyrim mods store keybinds:
  https://claude.ai/artifact/EcPLwRpcWcsgb1gsJHYdkE
- [Context sidebar](context-sidebar.md): replaces the Contexts button and tab strip with a
  context/mod tree (issue #17).
- [Key filtering](key-filtering.md): field and boolean queries in the filter box, a Keys popup
  for bare keys and modifiers, and removal of the table header filters (issue #23).
- [Context overrides](context-overrides.md): user-set context per bind or per mod, applied before
  the conflict check and saved in MO2's plugin store (issue #34).
- [In-game viewer](in-game-keybind-viewer.md) covers Magelight installation, controls, launch-time export and testing (#36).
