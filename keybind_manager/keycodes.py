"""Key code tables and conversions.

Every source is normalized to the Papyrus / SKSE integer scheme:

    keyboard  1-237    DirectInput DIK scan codes
    mouse     256-265  (controlmap.txt 0x0-0x9 + 256)
    gamepad   266-281  (controlmap.txt uses an XInput bitmask)

controlmap.txt columns and ImGui-style Windows VK codes are translated here.
Labels default to a US table; on Windows, printable keys follow the user's
keyboard layout.
"""

from __future__ import annotations

import functools
import sys

UNBOUND_VALUES = frozenset({-1, 0, 0xFF})  # 0xff only matters for controlmap

MOUSE_BASE = 256
MOUSE_LAST = 265
GAMEPAD_BASE = 266
GAMEPAD_LAST = 281

# --- Keyboard (DIK) ---------------------------------------------------------

DIK_NAMES: dict[int, str] = {
    0x01: "Esc",
    0x02: "1",
    0x03: "2",
    0x04: "3",
    0x05: "4",
    0x06: "5",
    0x07: "6",
    0x08: "7",
    0x09: "8",
    0x0A: "9",
    0x0B: "0",
    0x0C: "-",
    0x0D: "=",
    0x0E: "Backspace",
    0x0F: "Tab",
    0x10: "Q",
    0x11: "W",
    0x12: "E",
    0x13: "R",
    0x14: "T",
    0x15: "Y",
    0x16: "U",
    0x17: "I",
    0x18: "O",
    0x19: "P",
    0x1A: "[",
    0x1B: "]",
    0x1C: "Enter",
    0x1D: "LCtrl",
    0x1E: "A",
    0x1F: "S",
    0x20: "D",
    0x21: "F",
    0x22: "G",
    0x23: "H",
    0x24: "J",
    0x25: "K",
    0x26: "L",
    0x27: ";",
    0x28: "'",
    0x29: "`",
    0x2A: "LShift",
    0x2B: "\\",
    0x2C: "Z",
    0x2D: "X",
    0x2E: "C",
    0x2F: "V",
    0x30: "B",
    0x31: "N",
    0x32: "M",
    0x33: ",",
    0x34: ".",
    0x35: "/",
    0x36: "RShift",
    0x37: "Num *",
    0x38: "LAlt",
    0x39: "Space",
    0x3A: "Caps Lock",
    0x3B: "F1",
    0x3C: "F2",
    0x3D: "F3",
    0x3E: "F4",
    0x3F: "F5",
    0x40: "F6",
    0x41: "F7",
    0x42: "F8",
    0x43: "F9",
    0x44: "F10",
    0x45: "Num Lock",
    0x46: "Scroll Lock",
    0x47: "Num 7",
    0x48: "Num 8",
    0x49: "Num 9",
    0x4A: "Num -",
    0x4B: "Num 4",
    0x4C: "Num 5",
    0x4D: "Num 6",
    0x4E: "Num +",
    0x4F: "Num 1",
    0x50: "Num 2",
    0x51: "Num 3",
    0x52: "Num 0",
    0x53: "Num .",
    0x56: "OEM 102",
    0x57: "F11",
    0x58: "F12",
    0x64: "F13",
    0x65: "F14",
    0x66: "F15",
    0x70: "Kana",
    0x73: "ABNT C1",
    0x79: "Convert",
    0x7B: "No Convert",
    0x7D: "Yen",
    0x7E: "ABNT C2",
    0x8D: "Num =",
    0x90: "Prev Track",
    0x91: "@",
    0x92: ":",
    0x93: "_",
    0x94: "Kanji",
    0x95: "Stop",
    0x96: "AX",
    0x97: "Unlabeled",
    0x99: "Next Track",
    0x9C: "Num Enter",
    0x9D: "RCtrl",
    0xA0: "Mute",
    0xA1: "Calculator",
    0xA2: "Play/Pause",
    0xA4: "Media Stop",
    0xAE: "Volume -",
    0xB0: "Volume +",
    0xB2: "Web Home",
    0xB3: "Num ,",
    0xB5: "Num /",
    0xB7: "Print Screen",
    0xB8: "RAlt",
    0xC5: "Pause",
    0xC7: "Home",
    0xC8: "Up",
    0xC9: "Page Up",
    0xCB: "Left",
    0xCD: "Right",
    0xCF: "End",
    0xD0: "Down",
    0xD1: "Page Down",
    0xD2: "Insert",
    0xD3: "Delete",
    0xDB: "LWin",
    0xDC: "RWin",
    0xDD: "Apps",
    0xDE: "Power",
    0xDF: "Sleep",
    0xE3: "Wake",
    0xE5: "Web Search",
    0xE6: "Web Favorites",
    0xE7: "Web Refresh",
    0xE8: "Web Stop",
    0xE9: "Web Forward",
    0xEA: "Web Back",
    0xEB: "My Computer",
    0xEC: "Mail",
    0xED: "Media Select",
}

# --- Mouse and gamepad -------------------------------------------------------

MOUSE_NAMES: dict[int, str] = {
    256: "Left Mouse",
    257: "Right Mouse",
    258: "Middle Mouse",
    259: "Mouse 4",
    260: "Mouse 5",
    261: "Mouse 6",
    262: "Mouse 7",
    263: "Mouse 8",
    264: "Wheel Up",
    265: "Wheel Down",
}

GAMEPAD_NAMES: dict[int, str] = {
    266: "DPad Up",
    267: "DPad Down",
    268: "DPad Left",
    269: "DPad Right",
    270: "Start",
    271: "Back",
    272: "LS Click",
    273: "RS Click",
    274: "LB",
    275: "RB",
    276: "A",
    277: "B",
    278: "X",
    279: "Y",
    280: "LT",
    281: "RT",
}

# controlmap.txt gamepad column (XInput button bitmask, plus 0x9-0xc for the
# triggers and sticks) -> Papyrus code. Sticks (0xb, 0xc) are axes with no
# Papyrus code and are skipped.
CONTROLMAP_GAMEPAD: dict[int, int] = {
    0x0001: 266,
    0x0002: 267,
    0x0004: 268,
    0x0008: 269,
    0x0010: 270,
    0x0020: 271,
    0x0040: 272,
    0x0080: 273,
    0x0100: 274,
    0x0200: 275,
    0x1000: 276,
    0x2000: 277,
    0x4000: 278,
    0x8000: 279,
    0x0009: 280,
    0x000A: 281,
}

# --- Windows virtual-key codes (ImGui tools, ENB) -> DIK -------------------

VK_TO_DIK: dict[int, int] = {
    0x01: 256,
    0x02: 257,
    0x04: 258,
    0x05: 259,
    0x06: 260,  # mouse buttons
    0x08: 0x0E,
    0x09: 0x0F,
    0x0D: 0x1C,
    0x10: 0x2A,
    0x11: 0x1D,
    0x12: 0x38,
    0x13: 0xC5,
    0x14: 0x3A,
    0x1B: 0x01,
    0x20: 0x39,
    0x21: 0xC9,
    0x22: 0xD1,
    0x23: 0xCF,
    0x24: 0xC7,
    0x25: 0xCB,
    0x26: 0xC8,
    0x27: 0xCD,
    0x28: 0xD0,
    0x2C: 0xB7,
    0x2D: 0xD2,
    0x2E: 0xD3,
    0x30: 0x0B,
    0x31: 0x02,
    0x32: 0x03,
    0x33: 0x04,
    0x34: 0x05,
    0x35: 0x06,
    0x36: 0x07,
    0x37: 0x08,
    0x38: 0x09,
    0x39: 0x0A,
    0x5B: 0xDB,
    0x5C: 0xDC,
    0x5D: 0xDD,
    0x60: 0x52,
    0x61: 0x4F,
    0x62: 0x50,
    0x63: 0x51,
    0x64: 0x4B,
    0x65: 0x4C,
    0x66: 0x4D,
    0x67: 0x47,
    0x68: 0x48,
    0x69: 0x49,
    0x6A: 0x37,
    0x6B: 0x4E,
    0x6D: 0x4A,
    0x6E: 0x53,
    0x6F: 0xB5,
    0x70: 0x3B,
    0x71: 0x3C,
    0x72: 0x3D,
    0x73: 0x3E,
    0x74: 0x3F,
    0x75: 0x40,
    0x76: 0x41,
    0x77: 0x42,
    0x78: 0x43,
    0x79: 0x44,
    0x7A: 0x57,
    0x7B: 0x58,
    0x7C: 0x64,
    0x7D: 0x65,
    0x7E: 0x66,
    0x90: 0x45,
    0x91: 0x46,
    0xA0: 0x2A,
    0xA1: 0x36,
    0xA2: 0x1D,
    0xA3: 0x9D,
    0xA4: 0x38,
    0xA5: 0xB8,
    0xAD: 0xA0,
    0xAE: 0xAE,
    0xAF: 0xB0,
    0xB0: 0x99,
    0xB1: 0x90,
    0xB2: 0xA4,
    0xB3: 0xA2,
    0xBA: 0x27,
    0xBB: 0x0D,
    0xBC: 0x33,
    0xBD: 0x0C,
    0xBE: 0x34,
    0xBF: 0x35,
    0xC0: 0x29,
    0xDB: 0x1A,
    0xDC: 0x2B,
    0xDD: 0x1B,
    0xDE: 0x28,
    0xE2: 0x56,
}
# Letters: VK 'A'..'Z' share their ASCII code; map through the DIK names.
VK_TO_DIK.update(
    {ord(name): dik for dik, name in DIK_NAMES.items() if len(name) == 1 and "A" <= name <= "Z"}
)


def device_of(code: int) -> str:
    if MOUSE_BASE <= code <= MOUSE_LAST:
        return "Mouse"
    if GAMEPAD_BASE <= code <= GAMEPAD_LAST:
        return "Gamepad"
    return "Keyboard"


def is_valid_code(code: int) -> bool:
    """A Papyrus code: keyboard 1-237, mouse 256-265, gamepad 266-281."""
    return 1 <= code <= 237 or MOUSE_BASE <= code <= GAMEPAD_LAST


def is_unbound(code: int | None) -> bool:
    """MCM unbound values are -1 and 0; anything negative counts too."""
    return code is None or code <= 0


def parse_int(text: str) -> int | None:
    """Decimal or 0x-hex integer; None if it is neither."""
    text = text.strip()
    try:
        if text.lower().startswith(("0x", "-0x")):
            return int(text, 16)
        return int(text, 10)
    except ValueError:
        return None


def parse_chord(text: str) -> tuple[int, frozenset[int]] | None:
    """Split a combo value such as ``42,29``, ``[56, 50]`` or ``0x2A+0x1D``.

    The last code is the key, the rest are modifiers. Unbound parts are
    dropped. Returns None when no part is a bound key.
    """
    text = text.strip().strip("[]()")
    parts = [p for p in text.replace("+", ",").split(",") if p.strip()]
    codes = []
    for part in parts:
        value = parse_int(part)
        if value is None:
            return None
        if not is_unbound(value):
            codes.append(value)
    if not codes:
        return None
    return codes[-1], frozenset(codes[:-1])


def vk_to_dik(vk: int) -> int | None:
    return VK_TO_DIK.get(vk)


# Key names as plugins write them (SKSE Menu Framework "F10", "LB") -> code.
NAME_ALIASES = {
    "escape": 0x01,
    "return": 0x1C,
    "lshift": 0x2A,
    "rshift": 0x36,
    "lctrl": 0x1D,
    "rctrl": 0x9D,
    "lalt": 0x38,
    "ralt": 0xB8,
    "leftshift": 0x2A,
    "rightshift": 0x36,
    "leftctrl": 0x1D,
    "rightctrl": 0x9D,
    "leftalt": 0x38,
    "rightalt": 0xB8,
    "pageup": 0xC9,
    "pagedown": 0xD1,
    "pgup": 0xC9,
    "pgdn": 0xD1,
    "del": 0xD3,
    "ins": 0xD2,
    "tilde": 0x29,
    "grave": 0x29,
    "printscreen": 0xB7,
    "lb": 274,
    "rb": 275,
    "lt": 280,
    "rt": 281,
    "start": 270,
    "back": 271,
    "select": 271,
    "ctrl": 0x1D,
    "shift": 0x2A,
    "alt": 0x38,  # the generic names mean the left key
    "numpad0": 0x52,
    "numpad1": 0x4F,
    "numpad2": 0x50,
    "numpad3": 0x51,
    "numpad4": 0x4B,
    "numpad5": 0x4C,
    "numpad6": 0x4D,
    "numpad7": 0x47,
    "numpad8": 0x48,
    "numpad9": 0x49,
    "numpadadd": 0x4E,
    "numpadsubtract": 0x4A,
    "numpadmultiply": 0x37,
    "numpaddivide": 0xB5,
    "numpaddecimal": 0x53,
    "numpadenter": 0x9C,
}
UNBOUND_NAMES = frozenset({"", "none", "off", "disabled", "-1"})  # "0" is the 0 key


def _squash(name: str) -> str:
    return "".join(ch for ch in name.casefold() if ch not in " _-")


@functools.lru_cache(maxsize=None)
def _names(gamepad_first: bool) -> dict[str, int]:
    tables = (
        (GAMEPAD_NAMES, DIK_NAMES, MOUSE_NAMES)
        if gamepad_first
        else (DIK_NAMES, MOUSE_NAMES, GAMEPAD_NAMES)
    )
    table = {}
    for names in tables:
        for code, name in names.items():
            table.setdefault(_squash(name), code)
    for alias, code in NAME_ALIASES.items():
        table.setdefault(alias, code)
    return table


def name_to_code(name: str, device: str = "") -> int | None:
    """Papyrus code for a key name; 0 for "None"/"OFF"/"-1"; None if unknown.

    ``device="gamepad"`` reads A, B, X, Y, Start and Back as gamepad buttons.
    """
    text = name.strip()
    if text.casefold() in UNBOUND_NAMES:
        return 0
    if len(text) == 1:  # "-", "=", "A": no separators to drop
        for code, label in GAMEPAD_NAMES.items() if device == "gamepad" else ():
            if label == text.upper():
                return code
        for code, label in DIK_NAMES.items():
            if label == text.upper():
                return code
        return None
    return _names(device == "gamepad").get(_squash(text))


def controlmap_to_code(device: str, value: int) -> int | None:
    """Translate one controlmap.txt column value to a Papyrus code.

    ``device`` is "keyboard", "mouse" or "gamepad". Returns None for 0xff
    (unbound) and for inputs with no Papyrus code (mouse move, sticks).
    """
    if value == 0xFF:
        return None
    if device == "keyboard":
        return value if 1 <= value <= 0xED else None
    if device == "mouse":
        return MOUSE_BASE + value if 0 <= value <= 9 else None
    if device == "gamepad":
        return CONTROLMAP_GAMEPAD.get(value)
    raise ValueError(f"unknown controlmap device {device!r}")


# --- Labels -------------------------------------------------------------------

_LAYOUT_KEYS = frozenset(
    list(range(0x02, 0x0E))
    + list(range(0x10, 0x1C))
    + list(range(0x1E, 0x2A))
    + list(range(0x2B, 0x36))
    + [0x56]
)


@functools.lru_cache(maxsize=None)
def _windows_name(code: int) -> str | None:
    """Name of a printable key on the user's layout (Windows only)."""
    if sys.platform != "win32" or code not in _LAYOUT_KEYS:
        return None
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(32)
        n = ctypes.windll.user32.GetKeyNameTextW(code << 16, buf, 32)
        name = buf.value[:n].strip()
        return name.upper() if len(name) == 1 else (name or None)
    except Exception:  # noqa: BLE001 - any failure falls back to the US table
        return None


def label(code: int) -> str:
    """Display name for one Papyrus code."""
    if code in MOUSE_NAMES:
        return MOUSE_NAMES[code]
    if code in GAMEPAD_NAMES:
        return GAMEPAD_NAMES[code]
    return _windows_name(code) or DIK_NAMES.get(code) or f"Key {code}"


def chord_label(code: int, modifiers=frozenset()) -> str:
    """``LShift + G``; modifiers in ascending code order."""
    return " + ".join([label(m) for m in sorted(modifiers)] + [label(code)])
