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
    deploy.get_mo2_dirs(env_path) -> list[str]
        load_env + validation. MO2_DIR is a ';'-separated list of MO2
        installs (a single path is just a list of one). Entries are
        whitespace-trimmed, empty entries ignored, duplicates dropped (same
        os.path.realpath + os.path.normcase; the first is kept), order kept.
        Missing/empty MO2_DIR (or only separators/whitespace) raises
        DeployError containing "MO2_DIR". EVERY target is validated (existing
        directory with a plugins/ subfolder) before returning; if any fail,
        one DeployError is raised whose message names every bad path.
    deploy.get_mo2_dir(env_path) -> str
        Back-compat single-target form: the sole target for a one-path
        MO2_DIR, with the same validation errors as get_mo2_dirs.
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
        CLI entry; supports --dry-run. Deploys to every target of
        get_mo2_dirs. If validation fails nothing is deployed anywhere, the
        message goes to stderr and the return is nonzero. If deploy() raises
        DeployError for one target, that message goes to stderr, the
        remaining targets are still deployed, and the return is 1. Returns 0
        only if every target succeeded. stdout has one "Deployed N files to
        <dest>" (dry run: "Would deploy ...") line per target; the "Restart
        MO2" hint prints once, only on a non-dry-run full success.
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


import builtins  # noqa: E402
from unittest import mock  # noqa: E402


def _raise_for(real, bad, exc):
    """Wrap a path-taking os function to fail for one directory."""
    bad = os.path.normcase(os.path.abspath(bad))

    def wrapper(path=".", *a, **kw):
        try:
            p = os.path.normcase(os.path.abspath(os.fspath(path)))
        except TypeError:
            return real(path, *a, **kw)
        if p == bad:
            raise exc
        return real(path, *a, **kw)

    return wrapper


class _SafetyCase(_MO2Case):
    """Adds an installed copy with a marker file to protect."""

    def setUp(self):
        super().setUp()
        self.marker = os.path.join(self.dest, "marker.py")
        _write(self.marker, "installed")

    def assert_installed_intact(self):
        self.assertTrue(os.path.isfile(self.marker))
        with open(self.marker, encoding="utf-8") as f:
            self.assertEqual(f.read(), "installed")

    def assert_fails_safely(self, **deploy_kw):
        for dry in (False, True):
            with self.subTest(dry_run=dry):
                with self.assertRaises(deploy.DeployError):
                    deploy.deploy(**dict(deploy_kw, dry_run=dry))
                self.assert_installed_intact()

    def kwargs(self, **over):
        kw = dict(mo2_dir=self.mo2, plugin_dir=self.plugin,
                  license_path=self.license)
        kw.update(over)
        return kw


class TestSourceValidatedBeforeRemoval(_SafetyCase):
    def test_missing_plugin_dir_raises_and_keeps_installed_copy(self):
        missing = os.path.join(self.tmp, "no_such_src")
        self.assert_fails_safely(**self.kwargs(plugin_dir=missing))

    def test_plugin_dir_that_is_a_file_raises_and_keeps_installed_copy(self):
        afile = os.path.join(self.tmp, "src", "afile")
        _write(afile)
        self.assert_fails_safely(**self.kwargs(plugin_dir=afile))

    def test_missing_license_raises_and_keeps_installed_copy(self):
        missing = os.path.join(self.tmp, "src", "NO_LICENSE")
        self.assert_fails_safely(**self.kwargs(license_path=missing))

    def test_traversal_error_in_source_raises_and_keeps_installed_copy(self):
        bad = os.path.join(self.plugin, "sub")
        exc = PermissionError(13, "Permission denied", bad)
        patches = [
            mock.patch("os.scandir", _raise_for(os.scandir, bad, exc)),
            mock.patch("os.listdir", _raise_for(os.listdir, bad, exc)),
        ]
        with patches[0], patches[1]:
            self.assert_fails_safely(**self.kwargs())


class TestSourceInsideDestination(_SafetyCase):
    def setUp(self):
        super().setUp()
        # A checkout that lives inside the installed plugin folder.
        self.inner = os.path.join(self.dest, "checkout")
        _write(os.path.join(self.inner, "__init__.py"), "inner")
        _write(os.path.join(self.inner, ".git", "HEAD"), "ref")
        self.inner_lic = os.path.join(self.dest, "LICENSE_SRC")
        _write(self.inner_lic, "lic")

    def assert_refused(self, **kw):
        before = _snapshot(self.dest)
        for dry in (False, True):
            with self.subTest(dry_run=dry):
                with self.assertRaises(deploy.DeployError) as cm:
                    deploy.deploy(**self.kwargs(dry_run=dry, **kw))
                msg = str(cm.exception).lower()
                self.assertTrue("refus" in msg or "inside" in msg, msg)
                self.assertEqual(_snapshot(self.dest), before)
                self.assertTrue(os.path.isfile(
                    os.path.join(self.inner, ".git", "HEAD")))

    def test_plugin_dir_inside_destination_is_refused(self):
        self.assert_refused(plugin_dir=self.inner)

    def test_plugin_dir_equal_to_destination_is_refused(self):
        self.assert_refused(plugin_dir=self.dest)

    def test_license_inside_destination_is_refused(self):
        self.assert_refused(license_path=self.inner_lic)

    def test_comparison_uses_resolved_paths(self):
        dotted = os.path.join(self.dest, "..", "keybind_manager")
        self.assert_refused(plugin_dir=dotted)
        self.assert_refused(
            mo2_dir=os.path.join(self.mo2, "plugins", ".."),
            plugin_dir=self.inner)

    @unittest.skipUnless(os.name == "nt", "case-insensitive file system")
    def test_comparison_ignores_case_on_windows(self):
        self.assert_refused(plugin_dir=self.inner.upper())


class TestFilesystemErrors(_MO2Case):
    def _main(self, env_path):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = deploy.main([], env_path=env_path)
        return code, err.getvalue()

    def _env(self, text=None):
        path = os.path.join(self.tmp, ".env")
        _write(path, text if text is not None else f"MO2_DIR={self.mo2}\n")
        return path

    def _deploy_main(self, patch_target, installed=False):
        """Run main() with a patched fs call that raises PermissionError."""
        env = self._env()
        if installed:
            _write(os.path.join(self.dest, "old.py"), "old")
        exc = PermissionError(13, "Permission denied", self.dest)
        with mock.patch(patch_target, side_effect=exc):
            code, err = self._main(env)
        return code, err

    def _assert_reports(self, code, err, name):
        self.assertNotEqual(code, 0)
        self.assertIn(name, err)
        for word in ("rolled back", "rollback", "restored"):
            self.assertNotIn(word, err.lower())

    def test_load_env_unreadable_raises_deploy_error(self):
        env = self._env("MO2_DIR=/x\n")
        real_open = builtins.open
        exc = PermissionError(13, "Permission denied", env)

        def fake_open(file, *a, **kw):
            if os.path.abspath(os.fspath(file)) == os.path.abspath(env):
                raise exc
            return real_open(file, *a, **kw)

        with mock.patch("builtins.open", fake_open):
            with self.assertRaises(deploy.DeployError) as cm:
                deploy.load_env(env)
        self.assertIn(".env", str(cm.exception))

    def test_load_env_on_a_directory_raises_deploy_error(self):
        path = os.path.join(self.tmp, ".env")
        os.makedirs(path)
        with self.assertRaises(deploy.DeployError):
            deploy.load_env(path)

    def test_main_env_unreadable_returns_nonzero_naming_path(self):
        path = os.path.join(self.tmp, ".env")
        os.makedirs(path)
        code, err = self._main(path)
        self.assertNotEqual(code, 0)
        self.assertIn(path, err)

    def test_main_env_open_permission_error_is_reported(self):
        env = self._env()
        real_open = builtins.open
        exc = PermissionError(13, "Permission denied", env)

        def fake_open(file, *a, **kw):
            if os.path.abspath(os.fspath(file)) == os.path.abspath(env):
                raise exc
            return real_open(file, *a, **kw)

        with mock.patch("builtins.open", fake_open):
            code, err = self._main(env)
        self.assertNotEqual(code, 0)
        self.assertIn(env, err)

    def test_deploy_copy_failure_raises_deploy_error(self):
        exc = PermissionError(13, "Permission denied", self.dest)
        with mock.patch("shutil.copyfile", side_effect=exc):
            with self.assertRaises(deploy.DeployError) as cm:
                self.run_deploy()
        self.assertIn(self.dest, str(cm.exception))

    def test_main_copy_failure_reports_path_without_rollback_claim(self):
        code, err = self._deploy_main("shutil.copyfile", installed=True)
        self._assert_reports(code, err, self.dest)

    def test_deploy_makedirs_failure_raises_deploy_error(self):
        exc = PermissionError(13, "Permission denied", self.dest)
        with mock.patch("os.makedirs", side_effect=exc):
            with self.assertRaises(deploy.DeployError) as cm:
                self.run_deploy()
        self.assertIn(self.dest, str(cm.exception))

    def test_main_makedirs_failure_reports_path(self):
        code, err = self._deploy_main("os.makedirs")
        self._assert_reports(code, err, self.dest)

    def test_deploy_rmtree_failure_raises_deploy_error(self):
        _write(os.path.join(self.dest, "old.py"), "old")
        exc = PermissionError(13, "Permission denied", self.dest)
        with mock.patch("shutil.rmtree", side_effect=exc):
            with self.assertRaises(deploy.DeployError) as cm:
                self.run_deploy()
        self.assertIn(self.dest, str(cm.exception))

    def test_main_rmtree_failure_reports_path(self):
        code, err = self._deploy_main("shutil.rmtree", installed=True)
        self._assert_reports(code, err, self.dest)


import shutil  # noqa: E402
import subprocess  # noqa: E402


def _git(repo, *args):
    subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com",
         "-C", repo, *args],
        check=True, capture_output=True, text=True, encoding="utf-8")


@unittest.skipUnless(shutil.which("git"), "git not available")
class TestGetBuildId(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        _git(self.repo, "init", "-q")
        _write(os.path.join(self.repo, "a.txt"), "one")
        _git(self.repo, "add", "a.txt")
        _git(self.repo, "commit", "-q", "-m", "first")

    def _head(self):
        out = subprocess.run(
            ["git", "-C", self.repo, "rev-parse", "--short", "HEAD"],
            check=True, capture_output=True, text=True, encoding="utf-8")
        return out.stdout.strip()

    def test_clean_repo_returns_short_sha(self):
        self.assertEqual(deploy.get_build_id(self.repo), self._head())

    def test_modified_tracked_file_appends_dirty(self):
        _write(os.path.join(self.repo, "a.txt"), "two")
        self.assertEqual(deploy.get_build_id(self.repo),
                         self._head() + "-dirty")

    def test_untracked_file_does_not_make_it_dirty(self):
        _write(os.path.join(self.repo, "new.txt"), "x")
        self.assertEqual(deploy.get_build_id(self.repo), self._head())


class TestGetBuildIdFailures(unittest.TestCase):
    def test_non_repo_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Keep git from discovering a parent repository.
            with mock.patch.dict(os.environ,
                                 {"GIT_CEILING_DIRECTORIES": tmp}):
                self.assertIsNone(deploy.get_build_id(tmp))

    def test_git_missing_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("subprocess.run",
                            side_effect=FileNotFoundError("git")):
                self.assertIsNone(deploy.get_build_id(tmp))

    def test_git_oserror_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("subprocess.run", side_effect=OSError("boom")):
                self.assertIsNone(deploy.get_build_id(tmp))

    def test_git_failure_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            err = subprocess.CalledProcessError(128, ["git"])
            with mock.patch("subprocess.run", side_effect=err):
                self.assertIsNone(deploy.get_build_id(tmp))

    def test_nonexistent_directory_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(
                deploy.get_build_id(os.path.join(tmp, "missing")))


class TestBuildStamp(_MO2Case):
    def test_writes_build_file_with_trailing_newline(self):
        self.run_deploy(build_id="abc1234")
        self.assertEqual(_snapshot(self.dest)["BUILD"], b"abc1234\n")

    def test_dirty_id_written_verbatim(self):
        self.run_deploy(build_id="abc1234-dirty")
        self.assertEqual(_snapshot(self.dest)["BUILD"],
                         b"abc1234-dirty\n")

    def test_file_count_excludes_build(self):
        result = self.run_deploy(build_id="abc1234")
        self.assertEqual(result.file_count, 4)
        self.assertEqual(len(_snapshot(self.dest)), 5)

    def test_result_reports_build(self):
        self.assertEqual(self.run_deploy(build_id="abc1234").build,
                         "abc1234")

    def test_no_build_id_writes_no_build_file(self):
        result = self.run_deploy()
        self.assertNotIn("BUILD", _snapshot(self.dest))
        self.assertIsNone(result.build)

    def test_empty_build_id_writes_no_build_file(self):
        self.run_deploy(build_id="")
        self.assertNotIn("BUILD", _snapshot(self.dest))

    def test_stale_build_removed_when_no_build_id(self):
        _write(os.path.join(self.dest, "BUILD"), "old\n")
        self.run_deploy()
        self.assertNotIn("BUILD", _snapshot(self.dest))

    def test_stale_build_replaced_by_new_id(self):
        _write(os.path.join(self.dest, "BUILD"), "old\n")
        self.run_deploy(build_id="new1234")
        self.assertEqual(_snapshot(self.dest)["BUILD"], b"new1234\n")

    def test_dry_run_writes_nothing_but_reports_build(self):
        before = _snapshot(self.mo2)
        result = self.run_deploy(dry_run=True, build_id="abc1234")
        self.assertEqual(_snapshot(self.mo2), before)
        self.assertEqual(result.build, "abc1234")
        self.assertEqual(result.file_count, 4)

    def test_source_plugin_dir_gets_no_build_file(self):
        self.run_deploy(build_id="abc1234")
        self.assertFalse(os.path.exists(os.path.join(self.plugin, "BUILD")))


class TestMainBuildStamp(_MO2Case):
    def _run(self, argv):
        env_path = os.path.join(self.tmp, ".env")
        _write(env_path, f"MO2_DIR={self.mo2}\n")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = deploy.main(argv, env_path=env_path)
        return code, out.getvalue()

    def test_main_passes_repo_build_id_and_reports_it(self):
        expected = deploy.get_build_id(deploy.REPO_ROOT)
        code, out = self._run([])
        self.assertEqual(code, 0)
        build = os.path.join(self.dest, "BUILD")
        if expected is None:
            self.assertFalse(os.path.exists(build))
        else:
            with open(build, encoding="utf-8") as f:
                self.assertEqual(f.read(), expected + "\n")
            self.assertIn(expected, out)

    def test_main_uses_get_build_id_result(self):
        with mock.patch.object(deploy, "get_build_id",
                               return_value="fake123") as gb:
            code, out = self._run([])
        self.assertEqual(code, 0)
        gb.assert_called_once()
        self.assertEqual(_snapshot(self.dest)["BUILD"], b"fake123\n")
        self.assertIn("build fake123", out)

    def test_main_without_build_id_writes_no_build(self):
        with mock.patch.object(deploy, "get_build_id", return_value=None):
            code, out = self._run([])
        self.assertEqual(code, 0)
        self.assertNotIn("BUILD", _snapshot(self.dest))
        self.assertNotIn("build None", out)

    def test_main_dry_run_reports_build_and_writes_nothing(self):
        before = _snapshot(self.mo2)
        with mock.patch.object(deploy, "get_build_id",
                               return_value="fake123"):
            code, out = self._run(["--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(_snapshot(self.mo2), before)
        self.assertIn("fake123", out)


class _MultiCase(_MO2Case):
    """Adds a second MO2 install (self.mo2b) next to the first."""

    def setUp(self):
        super().setUp()
        self.mo2b = os.path.join(self.tmp, "MO2b")
        os.makedirs(os.path.join(self.mo2b, "plugins"))
        self.destb = os.path.join(self.mo2b, "plugins", "keybind_manager")

    def env(self, value):
        path = os.path.join(self.tmp, ".env")
        _write(path, f"MO2_DIR={value}\n")
        return path

    def run_main(self, value, argv=()):
        env_path = self.env(value)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = deploy.main(list(argv), env_path=env_path)
        return code, out.getvalue(), err.getvalue()


class TestGetMo2Dirs(_MultiCase):
    def _norm(self, paths):
        return [os.path.normpath(p) for p in paths]

    def test_single_path_returns_list_of_one(self):
        got = deploy.get_mo2_dirs(self.env(self.mo2))
        self.assertEqual(self._norm(got), self._norm([self.mo2]))

    def test_semicolon_list_returns_targets_in_order(self):
        got = deploy.get_mo2_dirs(self.env(f"{self.mo2b};{self.mo2}"))
        self.assertEqual(self._norm(got), self._norm([self.mo2b, self.mo2]))

    def test_whitespace_around_entries_is_trimmed(self):
        got = deploy.get_mo2_dirs(
            self.env(f"  {self.mo2}  ;\t{self.mo2b} "))
        self.assertEqual(self._norm(got), self._norm([self.mo2, self.mo2b]))

    def test_empty_entries_are_ignored(self):
        got = deploy.get_mo2_dirs(
            self.env(f";{self.mo2};; ;{self.mo2b};"))
        self.assertEqual(self._norm(got), self._norm([self.mo2, self.mo2b]))

    def test_duplicate_paths_are_dropped_keeping_first(self):
        spellings = [
            self.mo2,
            self.mo2 + os.sep,
            os.path.join(self.mo2, "plugins", ".."),
            self.mo2b,
            self.mo2b,
        ]
        got = deploy.get_mo2_dirs(self.env(";".join(spellings)))
        self.assertEqual(len(got), 2)
        self.assertEqual(os.path.realpath(got[0]), os.path.realpath(self.mo2))
        self.assertEqual(os.path.realpath(got[1]),
                         os.path.realpath(self.mo2b))

    @unittest.skipUnless(os.name == "nt", "case-insensitive file system")
    def test_duplicate_detection_ignores_case_on_windows(self):
        got = deploy.get_mo2_dirs(
            self.env(f"{self.mo2};{self.mo2.upper()}"))
        self.assertEqual(len(got), 1)

    def test_only_separators_and_whitespace_is_an_error(self):
        for value in (";", " ; ;; ", ";;;"):
            with self.subTest(value=value):
                with self.assertRaises(deploy.DeployError) as cm:
                    deploy.get_mo2_dirs(self.env(value))
                self.assertIn("MO2_DIR", str(cm.exception))

    def test_missing_mo2_dir_key_is_an_error(self):
        path = os.path.join(self.tmp, ".env")
        _write(path, "OTHER=1\n")
        with self.assertRaises(deploy.DeployError) as cm:
            deploy.get_mo2_dirs(path)
        self.assertIn("MO2_DIR", str(cm.exception))

    def test_every_bad_target_is_named_in_one_error(self):
        missing = os.path.join(self.tmp, "nope")
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(bare)
        afile = os.path.join(self.tmp, "afile")
        _write(afile)
        value = ";".join([self.mo2, missing, bare, afile])
        with self.assertRaises(deploy.DeployError) as cm:
            deploy.get_mo2_dirs(self.env(value))
        msg = str(cm.exception)
        for bad in (missing, bare, afile):
            self.assertIn(bad, msg)

    def test_good_targets_are_not_blamed(self):
        missing = os.path.join(self.tmp, "nope")
        with self.assertRaises(deploy.DeployError) as cm:
            deploy.get_mo2_dirs(self.env(f"{self.mo2};{missing}"))
        self.assertNotIn(self.mo2, str(cm.exception))
        self.assertIn(missing, str(cm.exception))

    def test_bad_target_without_plugins_mentions_plugins(self):
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(bare)
        with self.assertRaises(deploy.DeployError) as cm:
            deploy.get_mo2_dirs(self.env(f"{self.mo2};{bare}"))
        self.assertIn("plugins", str(cm.exception))


class TestMainMultiTarget(_MultiCase):
    def _installed(self, dest):
        return os.path.isfile(os.path.join(dest, "__init__.py"))

    def _flaky(self, bad_dir, message):
        real = deploy.deploy
        bad = os.path.realpath(bad_dir)

        def flaky(mo2_dir=None, *a, **kw):
            if os.path.realpath(mo2_dir) == bad:
                raise deploy.DeployError(f"{message} {mo2_dir}")
            return real(mo2_dir, *a, **kw)

        return mock.patch.object(deploy, "deploy", side_effect=flaky)

    def test_two_targets_are_both_deployed(self):
        code, _out, err = self.run_main(f"{self.mo2};{self.mo2b}")
        self.assertEqual(code, 0, err)
        self.assertTrue(self._installed(self.dest))
        self.assertTrue(self._installed(self.destb))
        self.assertEqual(_snapshot(self.dest), _snapshot(self.destb))

    def test_one_deployed_line_per_target(self):
        _code, out, _err = self.run_main(f"{self.mo2};{self.mo2b}")
        lines = [ln for ln in out.splitlines() if "Deployed" in ln]
        self.assertEqual(len(lines), 2, out)
        self.assertIn(os.path.normpath(self.dest), os.path.normpath(lines[0]))
        self.assertIn(os.path.normpath(self.destb),
                      os.path.normpath(lines[1]))

    def test_restart_hint_printed_once(self):
        _code, out, _err = self.run_main(f"{self.mo2};{self.mo2b}")
        self.assertEqual(out.lower().count("restart mo2"), 1, out)

    def test_single_target_back_compat(self):
        code, out, _err = self.run_main(self.mo2)
        self.assertEqual(code, 0)
        self.assertEqual(out.lower().count("restart mo2"), 1, out)
        self.assertEqual(len([ln for ln in out.splitlines()
                              if "Deployed" in ln]), 1, out)
        self.assertFalse(os.path.exists(self.destb))

    def test_whitespace_and_empty_entries_still_deploy_both(self):
        code, _out, err = self.run_main(f" ;{self.mo2} ;; {self.mo2b};")
        self.assertEqual(code, 0, err)
        self.assertTrue(self._installed(self.dest))
        self.assertTrue(self._installed(self.destb))

    def test_duplicate_target_is_deployed_once(self):
        code, out, err = self.run_main(
            f"{self.mo2};{self.mo2 + os.sep};{self.mo2b}")
        self.assertEqual(code, 0, err)
        lines = [ln for ln in out.splitlines() if "Deployed" in ln]
        self.assertEqual(len(lines), 2, out)

    def test_invalid_target_deploys_nothing_anywhere(self):
        missing = os.path.join(self.tmp, "nope")
        before = _snapshot(self.tmp)
        code, out, err = self.run_main(
            f"{self.mo2};{missing};{self.mo2b}")
        self.assertNotEqual(code, 0)
        self.assertIn(missing, err)
        self.assertFalse(os.path.exists(self.dest))
        self.assertFalse(os.path.exists(self.destb))
        self.assertNotIn("Deployed", out)
        # Only the .env written by run_main may differ.
        after = _snapshot(self.tmp)
        after.pop(".env", None)
        before.pop(".env", None)
        self.assertEqual(after, before)

    def test_invalid_targets_are_all_named(self):
        bad1 = os.path.join(self.tmp, "nope1")
        bad2 = os.path.join(self.tmp, "nope2")
        code, _out, err = self.run_main(f"{bad1};{self.mo2};{bad2}")
        self.assertNotEqual(code, 0)
        self.assertIn(bad1, err)
        self.assertIn(bad2, err)
        self.assertFalse(os.path.exists(self.dest))

    def test_copy_failure_on_first_target_still_deploys_second(self):
        with self._flaky(self.mo2, "boom copying to"):
            code, out, err = self.run_main(f"{self.mo2};{self.mo2b}")
        self.assertEqual(code, 1)
        self.assertIn("boom copying to", err)
        self.assertTrue(self._installed(self.destb))
        self.assertFalse(self._installed(self.dest))
        self.assertEqual(len([ln for ln in out.splitlines()
                              if "Deployed" in ln]), 1, out)

    def test_copy_failure_on_last_target_returns_one(self):
        with self._flaky(self.mo2b, "boom on second"):
            code, _out, err = self.run_main(f"{self.mo2};{self.mo2b}")
        self.assertEqual(code, 1)
        self.assertIn("boom on second", err)
        self.assertTrue(self._installed(self.dest))

    def test_restart_hint_not_printed_after_a_failure(self):
        with self._flaky(self.mo2, "boom"):
            _code, out, _err = self.run_main(f"{self.mo2};{self.mo2b}")
        self.assertNotIn("restart mo2", out.lower())

    def test_dry_run_across_two_targets_changes_nothing(self):
        _write(os.path.join(self.dest, "stale.py"), "old")
        before = _snapshot(self.tmp)
        code, out, err = self.run_main(
            f"{self.mo2};{self.mo2b}", ["--dry-run"])
        self.assertEqual(code, 0, err)
        before.pop(".env", None)
        after = _snapshot(self.tmp)
        after.pop(".env", None)
        self.assertEqual(after, before)
        self.assertEqual(
            len([ln for ln in out.splitlines() if "Would deploy" in ln]),
            2, out)
        self.assertNotIn("Deployed", out)
        self.assertNotIn("restart mo2", out.lower())

    def test_dry_run_with_invalid_target_fails_without_changes(self):
        missing = os.path.join(self.tmp, "nope")
        code, _out, err = self.run_main(
            f"{self.mo2};{missing}", ["--dry-run"])
        self.assertNotEqual(code, 0)
        self.assertIn(missing, err)


if __name__ == "__main__":
    unittest.main()
