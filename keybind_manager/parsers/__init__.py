"""Source parsers. Each exposes ``PARSER`` with ``name`` and ``parse(vfs)``.

Adding a source is adding a module and listing it here.
"""

from . import (
    controlmap,
    enb,
    mcm_hotkeys,
    mcm_keymaps,
    plugin_defaults,
    reshade,
    save_bound,
    skse_rules,
)

PARSERS = [
    mcm_hotkeys.PARSER,
    mcm_keymaps.PARSER,
    controlmap.PARSER,
    skse_rules.PARSER,
    enb.PARSER,
    reshade.PARSER,
    save_bound.PARSER,
    plugin_defaults.PARSER,
]
