"""Deploy the Keybind Manager plugin into a local MO2 install.

Reads MO2_DIR from .env in the repo root (one MO2 install, or several
separated by ";") and replaces <MO2_DIR>/plugins/keybind_manager in each with
a fresh copy of keybind_manager/ plus the repo LICENSE, skipping caches.
Nothing outside those folders is touched. Every target is validated before
any is changed. Use --dry-run to preview.
"""
import argparse
import os
import shutil
import subprocess
import sys
from typing import NamedTuple

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TOOLS_DIR)
PLUGIN_DIR = os.path.join(REPO_ROOT, "keybind_manager")
DEFAULT_ENV_PATH = os.path.join(REPO_ROOT, ".env")
PLUGIN_NAME = "keybind_manager"


class DeployError(RuntimeError):
    """A user-facing deploy failure (bad configuration or path)."""


class DeployResult(NamedTuple):
    """Where the plugin went and how many files it holds."""

    destination: str
    file_count: int
    build: str | None = None


def get_build_id(repo_root):
    """Git short SHA of HEAD, plus "-dirty" if tracked files have changes.

    Returns None on any failure (no git, not a repo, ...); never raises.
    """
    def git(*args):
        return subprocess.run(
            ["git", "-C", repo_root, *args], check=True,
            capture_output=True, text=True, encoding="utf-8").stdout.strip()

    try:
        sha = git("rev-parse", "--short", "HEAD")
        dirty = git("status", "--porcelain", "--untracked-files=no")
    except (OSError, subprocess.SubprocessError):
        return None
    if not sha:
        return None
    return sha + "-dirty" if dirty else sha


def load_env(path):
    """Parse KEY=value lines from a .env file into a dict."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        raise DeployError(
            f"No .env file at {path}; copy .env.example to .env and set "
            "MO2_DIR.") from None
    except OSError as exc:
        raise DeployError(f"Cannot read {path}: {exc.strerror or exc}")             from exc
    env = {}
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        env[key.strip()] = value
    return env


def _mo2_dir_problem(mo2_dir):
    """Describe what is wrong with mo2_dir, or return None if it is fine."""
    if not os.path.isdir(mo2_dir):
        return f"MO2_DIR is not an existing directory: {mo2_dir}"
    if not os.path.isdir(os.path.join(mo2_dir, "plugins")):
        return (f"MO2_DIR has no plugins folder: {mo2_dir}; point it at the "
                "MO2 install folder.")
    return None


def _check_mo2_dir(mo2_dir):
    """Raise DeployError unless mo2_dir is a directory with plugins/."""
    problem = _mo2_dir_problem(mo2_dir)
    if problem:
        raise DeployError(problem)


def get_mo2_dirs(env_path=DEFAULT_ENV_PATH):
    """Return the validated, de-duplicated MO2_DIR targets from the .env file.

    MO2_DIR is a ";"-separated list; entries are trimmed, empty ones ignored.
    Every target is checked; one DeployError names all the bad ones.
    """
    raw = load_env(env_path).get("MO2_DIR", "")
    targets = {}  # normalized path -> first spelling, in order
    for entry in raw.split(";"):
        entry = entry.strip()
        if entry:
            targets.setdefault(
                os.path.normcase(os.path.realpath(entry)), entry)
    if not targets:
        raise DeployError(f"MO2_DIR is missing or empty in {env_path}")
    dirs = list(targets.values())
    problems = [p for p in map(_mo2_dir_problem, dirs) if p]
    if problems:
        raise DeployError("\n".join(problems))
    return dirs


def get_mo2_dir(env_path=DEFAULT_ENV_PATH):
    """Return the first validated MO2_DIR target (single-target form)."""
    return get_mo2_dirs(env_path)[0]


def _plugin_files(plugin_dir):
    """Relative paths of the files to deploy, caches excluded."""
    def fail(exc):
        raise DeployError(f"Cannot read source folder {exc.filename}: "
                          f"{exc.strerror or exc}") from exc

    found = []
    for root, dirs, files in os.walk(plugin_dir, onerror=fail):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if not fn.endswith((".pyc", ".pyo")):
                found.append(os.path.relpath(os.path.join(root, fn),
                                             plugin_dir))
    return found


def _is_inside(path, folder):
    """True if path equals or lies within folder (resolved, case-folded)."""
    path = os.path.normcase(os.path.realpath(path))
    folder = os.path.normcase(os.path.realpath(folder))
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # different drives
        return False


def deploy(mo2_dir, plugin_dir=PLUGIN_DIR, dry_run=False,
           license_path=os.path.join(REPO_ROOT, "LICENSE"), build_id=None):
    """Replace <mo2_dir>/plugins/keybind_manager with a copy of the plugin.

    A truthy build_id is written to a BUILD file in the destination (not
    counted in file_count).

    The source is fully validated before anything is removed. A failure
    during the replace step can leave a partial install; there is no
    rollback.
    """
    _check_mo2_dir(mo2_dir)
    destination = os.path.join(mo2_dir, "plugins", PLUGIN_NAME)
    if not os.path.isdir(plugin_dir):
        raise DeployError(f"Plugin source is not a directory: {plugin_dir}")
    if not os.path.isfile(license_path):
        raise DeployError(f"LICENSE file not found: {license_path}")
    for src in (plugin_dir, license_path):
        if _is_inside(src, destination):
            raise DeployError(
                f"Refusing to deploy: {src} is inside the destination "
                f"{destination}, which would be deleted first.")
    files = _plugin_files(plugin_dir)
    result = DeployResult(destination, len(files) + 1,  # +1 for LICENSE
                          build_id or None)
    if dry_run:
        return result
    try:
        if os.path.isdir(destination):
            shutil.rmtree(destination)
        for rel in files:
            target = os.path.join(destination, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(plugin_dir, rel), target)
        shutil.copyfile(license_path, os.path.join(destination, "LICENSE"))
        if build_id:
            with open(os.path.join(destination, "BUILD"), "w",
                      encoding="utf-8", newline="\n") as f:
                f.write(build_id + "\n")
    except OSError as exc:
        raise DeployError(
            f"Deploy to {destination} failed: {exc.strerror or exc}. "
            "The installed copy may be missing or partial; fix the "
            "problem and re-run.") from exc
    return result


def main(argv=None, env_path=DEFAULT_ENV_PATH):
    """CLI entry point; returns the process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true",
                        help="show what would be deployed; change nothing")
    args = parser.parse_args(argv)
    try:
        targets = get_mo2_dirs(env_path)
    except DeployError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    build_id = get_build_id(REPO_ROOT)
    verb = "Would deploy" if args.dry_run else "Deployed"
    failed = False
    for mo2_dir in targets:
        try:
            result = deploy(mo2_dir, dry_run=args.dry_run, build_id=build_id)
        except DeployError as exc:
            print(f"error: {exc}", file=sys.stderr)
            failed = True
            continue
        print(f"{verb} {result.file_count} files to {result.destination}"
              + (f" (build {result.build})" if result.build else ""))
    if failed:
        return 1
    if not args.dry_run:
        print("Restart MO2 to load the updated plugin.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
