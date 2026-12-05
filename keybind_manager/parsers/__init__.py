"""Source parsers. Each exposes ``PARSER`` with ``name`` and ``parse(vfs)``.

Adding a source is adding a module and listing it here.
"""
from . import controlmap, mcm_hotkeys, mcm_keymaps, save_bound

PARSERS = [
    mcm_hotkeys.PARSER,
    mcm_keymaps.PARSER,
    controlmap.PARSER,
    save_bound.PARSER,
]
