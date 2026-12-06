"""Open a bind's real file in an editor at its line, without Qt.

VS Code is the default: ``Code.exe -g path:line`` (the same arguments its
``code`` command takes), found on PATH or in the default install folders.
A user template such as ``notepad++.exe -n{line} "{path}"`` replaces it.
The template is split before ``{path}`` and ``{line}`` are filled in, so a
path with spaces or quotes stays one argument, and nothing runs through a
shell. When no editor can be started the caller opens the file in the OS
default app instead.

The real file is opened, never a VFS path, and never through MO2's run
path, which would start the editor inside the VFS.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from typing import Callable

VSCODE = "VS Code"


@dataclass(frozen=True)
class Opened:
    ok: bool        # an editor was started
    editor: str     # "VS Code", the template's program, or "" when none was found
    error: str = ""  # why a custom template failed to start


def _vscode_candidates(which: Callable[[str], str | None], env) -> list[str]:
    """Code.exe paths to try: beside the ``code`` command on PATH, then the installers'."""
    out = []
    cmd = which("code")
    if cmd:
        # PATH holds <install>\bin\code.cmd; Code.exe sits one folder up.
        out.append(os.path.join(os.path.dirname(os.path.dirname(cmd)), "Code.exe"))
    for var in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        root = env.get(var)
        if root:
            sub = "Programs" if var == "LOCALAPPDATA" else ""
            out.append(os.path.join(root, sub, "Microsoft VS Code", "Code.exe"))
    return out


def find_vscode(which: Callable[[str], str | None] = shutil.which,
                isfile: Callable[[str], bool] = os.path.isfile, env=None) -> str | None:
    for path in _vscode_candidates(which, os.environ if env is None else env):
        if isfile(path):
            return path
    return None


def _split(template: str) -> list[str]:
    """Split like a Windows command line; one pair of quotes per token is dropped."""
    out = []
    for token in shlex.split(template, posix=False):
        if len(token) >= 2 and token[0] == token[-1] == '"':
            token = token[1:-1]
        out.append(token)
    return out


def command(path: str, line: int | None, template: str = "",
            vscode: str | None = None) -> list[str] | None:
    """The argv that opens ``path`` at ``line``; None when there is no editor."""
    path = os.path.normpath(path)
    if template.strip():
        line_text = str(line or 1)
        return [t.replace("{path}", path).replace("{line}", line_text)
                for t in _split(template)]
    if not vscode:
        return None
    return [vscode, "-g", f"{path}:{line}"] if line else [vscode, path]


def open_at(path: str, line: int | None, template: str = "", *,
            which=shutil.which, isfile=os.path.isfile, popen=subprocess.Popen,
            env=None) -> Opened:
    vscode = None if template.strip() else find_vscode(which, isfile, env)
    try:
        argv = command(path, line, template, vscode)
    except ValueError as exc:   # an unmatched quote in the user's template
        return Opened(False, "editor_command", str(exc))
    if argv is None:
        return Opened(False, "")
    editor = VSCODE if vscode else os.path.basename(argv[0])
    try:
        popen(argv, close_fds=True)  # noqa: S603 - argv list, no shell
    except OSError as exc:
        return Opened(False, editor, exc.strerror or str(exc))
    return Opened(True, editor)
