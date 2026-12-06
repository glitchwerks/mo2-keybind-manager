# Key labels in tests use the US names on every platform: on Windows, label()
# would otherwise name layout keys after the host keyboard layout.
from keybind_manager import keycodes

keycodes._windows_name = lambda code: None
