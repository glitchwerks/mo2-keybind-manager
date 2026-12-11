"""Tests for tools/deploy.py (copy the plugin into a local MO2 install).

Public API contract the implementation must satisfy (module `deploy`,
imported the same way test_tools.py imports package_plugin, via
sys.path.insert of tools/ -- tools/ has no __init__.py):

    deploy.DeployError(RuntimeError)
        Raised for every user-facing failure; message names the problem.
    deploy.REPO_ROOT, deploy.PLUGIN_DIR, deploy.DEFAULT_ENV_PATH
        Module constants like package_plugin.py (DEFAULT_ENV_PATH is
        REPO_ROOT/.env).
    deploy.load_env(path) -> dict[str, str]
        Parse KEY=value lines. Blank lines and '#' comment lines ignored,
        surrounding whitespace and one pair of single/double quotes
        stripped, last duplicate wins, no variable expansion. Missing file
        raises DeployError mentioning ".env".
    deploy.get_mo2_dir(env_path) -> str
        load_env + validation. Raises DeployError when MO2_DIR is missing or
        empty (message contains "MO2_DIR"), is not an existing directory, or
        has no plugins/ subfolder (message contains "plugins").
    deploy.deploy(mo2_dir, plugin_dir=PLUGIN_DIR, dry_run=False,
                  license_path=<REPO_ROOT>/LICENSE) -> result
        Replace <mo2_dir>/plugins/keybind_manager with a copy of plugin_dir
        (skipping __pycache__ and *.pyc/*.pyo), plus license_path written as
        keybind_manager/LICENSE. Validates mo2_dir like get_mo2_dir (raises
        DeployError). The result has attributes `.destination` (str path of
        the plugin folder in MO2) and `.file_count` (int, files in the
        deployed tree including LICENSE; the same number is reported by a
        dry run). dry_run=True changes nothing on disk.
    deploy.main(argv=None, env_path=DEFAULT_ENV_PATH) -> int
        CLI entry; supports --dry-run. Returns 0 on success, nonzero after
        printing the message to stderr on DeployError.
"""

import contextlib
import io
import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))

import deploy  # noqa: E402


def _write(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _snapshot(root):
    """Map every relative file path under root to its content."""
    out = {}
    for base, _dirs, files in os.walk(root):
        for fn in files:
            full = os.path.join(base, fn)
            with open(full, "rb") as f:
                out[os.path.relpath(full, root).replace(os.sep, "/")] = f.read()
    return out


class TestLoadEnv(unittest.TestCase):
    def _load(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, ".env")
            _write(path, text)
            return deploy.load_env(path)

    def test_reads_key_value_pairs(self):
        self.assertEqual(self._load("MO2_DIR=C:/MO2\nOTHER=1\n"),
                         {"MO2_DIR": "C:/MO2", "OTHER": "1"})

    def test_ignores_blank_lines_and_comments(self):
        env = self._load("# comment\n\n   \nMO2_DIR=/mo2\n  # indented\n")
        self.assertEqual(env, {"MO2_DIR": "/mo2"})

    def test_strips_whitespace_and_quotes(self):
        self.assertEqual(self._load('A = "C:/My Games/MO2" \n')["A"],
                         "C:/My Games/MO2")
        self.assertEqual(self._load("B='/x y'\n")["B"], "/x y")
        self.assertEqual(self._load("C=  plain  \n")["C"], "plain")

    def test_last_value_wins(self):
        self.assertEqual(self._load("MO2_DIR=/a\nMO2_DIR=/b\n")["MO2_DIR"],
                         "/b")

    def test_no_variable_expansion(self):
        env = self._load("A=/base\nB=$A/sub\nC=${A}/sub\n")
        self.assertEqual(env["B"], "$A/sub")
        self.assertEqual(env["C"], "${A}/sub")

    def test_value_may_contain_equals(self):
        self.assertEqual(self._load("A=b=c\n")["A"], "b=c")

    def test_missing_file_raises_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(deploy.DeployError) as cm:
                deploy.load_env(os.path.join(tmp, ".env"))
        self.assertIsInstance(cm.exception, RuntimeError)
        self.assertIn(".env", str(cm.exception))


class _MO2Case(unittest.TestCase):
    """Builds a fake plugin dir, LICENSE and MO2 install in a temp dir."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.plugin = os.path.join(self.tmp, "src", "keybind_manager")
        _write(os.path.join(self.plugin, "__init__.py"), "init")
        _write(os.path.join(self.plugin, "sub", "mod.py"), "mod")
        _write(os.path.join(self.plugin, "rules", "r.json"), "{}")
        _write(os.path.join(self.plugin, "__pycache__", "a.pyc"), "c")
        _write(os.path.join(self.plugin, "sub", "__pycache__", "b.pyc"), "c")
        _write(os.path.join(self.plugin, "stray.pyc"), "c")
        _write(os.path.join(self.plugin, "stray.pyo"), "o")
        self.license = os.path.join(self.tmp, "src", "LICENSE")
        _write(self.license, "GPL text")
        self.mo2 = os.path.join(self.tmp, "MO2")
        os.makedirs(os.path.join(self.mo2, "plugins"))
        self.dest = os.path.join(self.mo2, "plugins", "keybind_manager")

    def run_deploy(self, **kw):
        return deploy.deploy(self.mo2, plugin_dir=self.plugin,
                             license_path=self.license, **kw)


class TestDeploy(_MO2Case):
    def test_copies_plugin_files_to_plugins_folder(self):
        self.run_deploy()
        files = _snapshot(self.dest)
        self.assertEqual(files["__init__.py"], b"init")
        self.assertEqual(files["sub/mod.py"], b"mod")
        self.assertEqual(files["rules/r.json"], b"{}")

    def test_skips_caches(self):
        self.run_deploy()
        for rel in _snapshot(self.dest):
            self.assertNotIn("__pycache__", rel)
            self.assertFalse(rel.endswith((".pyc", ".pyo")), rel)
        self.assertFalse(
            os.path.exists(os.path.join(self.dest, "__pycache__")))

    def test_writes_repo_license_into_destination(self):
        self.run_deploy()
        self.assertEqual(_snapshot(self.dest)["LICENSE"], b"GPL text")

    def test_replaces_previous_copy_removing_stale_files(self):
        _write(os.path.join(self.dest, "stale.py"), "old")
        _write(os.path.join(self.dest, "gone_dir", "old.py"), "old")
        _write(os.path.join(self.dest, "__init__.py"), "OLD CONTENT")
        self.run_deploy()
        files = _snapshot(self.dest)
        self.assertNotIn("stale.py", files)
        self.assertNotIn("gone_dir/old.py", files)
        self.assertEqual(files["__init__.py"], b"init")

    def test_works_when_no_previous_copy_exists(self):
        self.assertFalse(os.path.exists(self.dest))
        self.run_deploy()
        self.assertTrue(os.path.isdir(self.dest))

    def test_reports_destination_and_file_count(self):
        result = self.run_deploy()
        self.assertEqual(os.path.normpath(result.destination),
                         os.path.normpath(self.dest))
        # __init__.py, sub/mod.py, rules/r.json, LICENSE
        self.assertEqual(result.file_count, 4)
        self.assertEqual(result.file_count, len(_snapshot(self.dest)))

    def test_does_not_touch_anything_else_in_mo2_dir(self):
        _write(os.path.join(self.mo2, "ModOrganizer.exe"), "exe")
        _write(os.path.join(self.mo2, "plugins", "other", "p.py"), "other")
        _write(os.path.join(self.mo2, "plugins", "loose.py"), "loose")
        _write(os.path.join(self.mo2, "mods", "m", "f.esp"), "esp")
        _write(os.path.join(self.dest, "stale.py"), "old")
        before = _snapshot(self.mo2)
        self.run_deploy()
        after = _snapshot(self.mo2)
        prefix = "plugins/keybind_manager/"
        self.assertEqual(
            {k: v for k, v in before.items() if not k.startswith(prefix)},
            {k: v for k, v in after.items() if not k.startswith(prefix)})

    def test_does_not_modify_the_source_plugin_dir(self):
        before = _snapshot(self.plugin)
        self.run_deploy()
        self.assertEqual(_snapshot(self.plugin), before)


class TestDryRun(_MO2Case):
    def test_dry_run_creates_nothing(self):
        before = _snapshot(self.mo2)
        self.run_deploy(dry_run=True)
        self.assertEqual(_snapshot(self.mo2), before)
        self.assertFalse(os.path.exists(self.dest))

    def test_dry_run_leaves_existing_copy_intact(self):
        _write(os.path.join(self.dest, "stale.py"), "old")
        before = _snapshot(self.mo2)
        self.run_deploy(dry_run=True)
        self.assertEqual(_snapshot(self.mo2), before)

    def test_dry_run_still_reports_what_it_would_do(self):
        result = self.run_deploy(dry_run=True)
        self.assertEqual(os.path.normpath(result.destination),
                         os.path.normpath(self.dest))
        self.assertEqual(result.file_count, 4)


class TestDeployValidation(_MO2Case):
    def test_mo2_dir_not_a_directory(self):
        missing = os.path.join(self.tmp, "nope")
        with self.assertRaises(deploy.DeployError):
            deploy.deploy(missing, plugin_dir=self.plugin,
                          license_path=self.license)
        self.assertFalse(os.path.exists(missing))

    def test_mo2_dir_is_a_file(self):
        f = os.path.join(self.tmp, "afile")
        _write(f)
        with self.assertRaises(deploy.DeployError):
            deploy.deploy(f, plugin_dir=self.plugin,
                          license_path=self.license)

    def test_mo2_dir_without_plugins_subfolder(self):
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(bare)
        with self.assertRaises(deploy.DeployError) as cm:
            deploy.deploy(bare, plugin_dir=self.plugin,
                          license_path=self.license)
        self.assertIn("plugins", str(cm.exception))
        self.assertEqual(os.listdir(bare), [])


class TestGetMo2Dir(_MO2Case):
    def _env(self, text):
        path = os.path.join(self.tmp, ".env")
        if text is not None:
            _write(path, text)
        return path

    def test_returns_configured_directory(self):
        path = self._env(f"MO2_DIR={self.mo2}\n")
        self.assertEqual(os.path.normpath(deploy.get_mo2_dir(path)),
                         os.path.normpath(self.mo2))

    def test_accepts_quoted_value(self):
        path = self._env(f'MO2_DIR="{self.mo2}"\n')
        self.assertEqual(os.path.normpath(deploy.get_mo2_dir(path)),
                         os.path.normpath(self.mo2))

    def test_missing_env_file(self):
        with self.assertRaises(deploy.DeployError) as cm:
            deploy.get_mo2_dir(self._env(None))
        self.assertIn(".env", str(cm.exception))

    def test_mo2_dir_key_missing(self):
        with self.assertRaises(deploy.DeployError) as cm:
            deploy.get_mo2_dir(self._env("OTHER=1\n"))
        self.assertIn("MO2_DIR", str(cm.exception))

    def test_mo2_dir_empty(self):
        for text in ("MO2_DIR=\n", 'MO2_DIR=""\n', "MO2_DIR=   \n"):
            with self.subTest(text=text):
                with self.assertRaises(deploy.DeployError) as cm:
                    deploy.get_mo2_dir(self._env(text))
                self.assertIn("MO2_DIR", str(cm.exception))

    def test_mo2_dir_not_existing_directory(self):
        path = self._env(f"MO2_DIR={os.path.join(self.tmp, 'nope')}\n")
        with self.assertRaises(deploy.DeployError):
            deploy.get_mo2_dir(path)

    def test_mo2_dir_without_plugins_subfolder(self):
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(bare)
        with self.assertRaises(deploy.DeployError) as cm:
            deploy.get_mo2_dir(self._env(f"MO2_DIR={bare}\n"))
        self.assertIn("plugins", str(cm.exception))


class TestMain(_MO2Case):
    def _run(self, argv, env_text):
        env_path = os.path.join(self.tmp, ".env")
        if env_text is not None:
            _write(env_path, env_text)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = deploy.main(argv, env_path=env_path)
        return code, out.getvalue(), err.getvalue()

    def test_dry_run_flag_changes_nothing_and_reports(self):
        before = _snapshot(self.mo2)
        code, out, _err = self._run(["--dry-run"], f"MO2_DIR={self.mo2}\n")
        self.assertEqual(code, 0)
        self.assertEqual(_snapshot(self.mo2), before)
        self.assertIn("keybind_manager", out)

    def test_real_run_deploys_into_configured_mo2(self):
        code, _out, _err = self._run([], f"MO2_DIR={self.mo2}\n")
        self.assertEqual(code, 0)
        self.assertTrue(
            os.path.isfile(os.path.join(self.dest, "__init__.py")))

    def test_configuration_error_returns_nonzero_with_message(self):
        code, _out, err = self._run([], None)
        self.assertNotEqual(code, 0)
        self.assertIn(".env", err)


class TestRepoFiles(unittest.TestCase):
    def _lines(self, name):
        with open(os.path.join(REPO_ROOT, name), encoding="utf-8") as f:
            return [ln.strip() for ln in f.read().splitlines()]

    def test_env_is_gitignored(self):
        self.assertTrue(
            any(ln in (".env", "/.env") for ln in self._lines(".gitignore")))

    def test_env_example_has_mo2_dir_placeholder(self):
        path = os.path.join(REPO_ROOT, ".env.example")
        self.assertTrue(os.path.isfile(path), ".env.example missing")
        self.assertTrue(
            any(ln.startswith("MO2_DIR=") for ln in self._lines(".env.example")))

    def test_env_example_is_not_gitignored(self):
        # A blanket `.env*` pattern would silently drop .env.example.
        for ln in self._lines(".gitignore"):
            self.assertNotIn(ln, (".env*", "*.env*", ".env.*"))


if __name__ == "__main__":
    unittest.main()
