"""Keybind Manager: MO2 plugin that lists Skyrim keybinds and their conflicts.

The plugin class registers only inside MO2 (mobase importable); importing this
package outside MO2 (unit tests) exposes just the Qt-free core.
"""

try:
    import mobase  # noqa: F401

    _HAVE_MOBASE = True
except ImportError:
    _HAVE_MOBASE = False

if _HAVE_MOBASE:
    # Outside the try on purpose: a PyQt6 ImportError here (MO2 < 2.5) must
    # fail loudly rather than silently skip plugin registration.
    from .plugin_tools import KeybindManagerTool

    def createPlugins():
        return [KeybindManagerTool()]
