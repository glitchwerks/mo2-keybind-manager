"""Deploy the Keybind Manager plugin into a local MO2 install.

Reads MO2_DIR from .env in the repo root and replaces
<MO2_DIR>/plugins/keybind_manager with a fresh copy of keybind_manager/ plus
the repo LICENSE, skipping caches. Nothing outside that folder is touched.
Use --dry-run to preview.
"""
import argparse
import os
import shutil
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


def load_env(path):
    """Parse KEY=value lines from a .env file into a dict."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        raise DeployError(
            f"No .env file at {path}; copy .env.example to .env and set "
            "MO2_DIR.") from None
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


def _check_mo2_dir(mo2_dir):
    """Raise DeployError unless mo2_dir is a directory with plugins/."""
    if not os.path.isdir(mo2_dir):
        raise DeployError(f"MO2_DIR is not an existing directory: {mo2_dir}")
    if not os.path.isdir(os.path.join(mo2_dir, "plugins")):
        raise DeployError(
            f"MO2_DIR has no plugins folder: {mo2_dir}; point it at the MO2 "
            "install folder.")


def get_mo2_dir(env_path=DEFAULT_ENV_PATH):
    """Return the validated MO2_DIR from the .env file."""
    mo2_dir = load_env(env_path).get("MO2_DIR", "")
    if not mo2_dir:
        raise DeployError(f"MO2_DIR is missing or empty in {env_path}")
    _check_mo2_dir(mo2_dir)
    return mo2_dir


def _plugin_files(plugin_dir):
    """Relative paths of the files to deploy, caches excluded."""
    found = []
    for root, dirs, files in os.walk(plugin_dir):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if not fn.endswith((".pyc", ".pyo")):
                found.append(os.path.relpath(os.path.join(root, fn),
                                             plugin_dir))
    return found


def deploy(mo2_dir, plugin_dir=PLUGIN_DIR, dry_run=False,
           license_path=os.path.join(REPO_ROOT, "LICENSE")):
    """Replace <mo2_dir>/plugins/keybind_manager with a copy of the plugin."""
    _check_mo2_dir(mo2_dir)
    destination = os.path.join(mo2_dir, "plugins", PLUGIN_NAME)
    files = _plugin_files(plugin_dir)
    result = DeployResult(destination, len(files) + 1)  # +1 for LICENSE
    if dry_run:
        return result
    if os.path.isdir(destination):
        shutil.rmtree(destination)
    for rel in files:
        target = os.path.join(destination, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(os.path.join(plugin_dir, rel), target)
    shutil.copyfile(license_path, os.path.join(destination, "LICENSE"))
    return result


def main(argv=None, env_path=DEFAULT_ENV_PATH):
    """CLI entry point; returns the process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true",
                        help="show what would be deployed; change nothing")
    args = parser.parse_args(argv)
    try:
        result = deploy(get_mo2_dir(env_path), dry_run=args.dry_run)
    except DeployError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    verb = "Would deploy" if args.dry_run else "Deployed"
    print(f"{verb} {result.file_count} files to {result.destination}")
    if not args.dry_run:
        print("Restart MO2 to load the updated plugin.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
