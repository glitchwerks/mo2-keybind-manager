"""Exercise the interactive Magelight qualification's local safety and evidence."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from tests.helpers import FIXTURES
from tools.kbm_magelight_live import check_pair
from tools.live_magelight import (
    CHOICE,
    PREFIX,
    Overlay,
    archive_files,
    check_launch,
    preferences,
    restored_preferences,
)


class TestMagelightLive(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name).resolve()

    def archive(self, names):
        target = self.folder / "viewer.zip"
        with ZipFile(target, "w") as archive:
            for name in names:
                archive.writestr(name, name)
        return target

    def test_archive_rejects_outside_duplicate_and_noncanonical_members(self):
        names = [PREFIX + "manifest.json", PREFIX + "index.html"]
        self.assertEqual(set(archive_files(self.archive(names))), set(names))
        for invalid in (
            "Other/file",
            PREFIX + "../other.html",
            PREFIX + "./other.html",
            PREFIX + "INDEX.HTML",
            PREFIX + "..\\other.html",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                archive_files(self.archive([*names, invalid]))

    def test_overlay_restores_only_owned_files_and_directories(self):
        unrelated = self.folder / "Magelight" / "unrelated.txt"
        unrelated.parent.mkdir()
        unrelated.write_bytes(b"keep")
        files = {PREFIX + "manifest.json": b"manifest", PREFIX + "fonts/font.ttf": b"font"}
        overlay = Overlay(self.folder, files)
        overlay.stage()
        for name, value in files.items():
            self.assertEqual((self.folder / name).read_bytes(), value)
        overlay.restore()
        self.assertEqual(unrelated.read_bytes(), b"keep")
        self.assertFalse((self.folder / PREFIX).exists())

    def test_overlay_refuses_existing_file_before_any_write(self):
        path = self.folder / (PREFIX + "manifest.json")
        path.parent.mkdir(parents=True)
        path.write_bytes(b"original")
        overlay = Overlay(
            self.folder, {PREFIX + "index.html": b"view", PREFIX + "manifest.json": b"new"}
        )
        with self.assertRaisesRegex(RuntimeError, "Existing"):
            overlay.stage()
        self.assertEqual(path.read_bytes(), b"original")
        self.assertFalse((self.folder / (PREFIX + "index.html")).exists())

    def test_overlay_preserves_changed_file(self):
        overlay = Overlay(self.folder, {PREFIX + "manifest.json": b"owned"})
        overlay.stage()
        path = self.folder / (PREFIX + "manifest.json")
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, "retained"):
            overlay.restore()
        self.assertEqual(path.read_bytes(), b"changed")

    def test_preference_restoration_preserves_other_settings(self):
        other = b"Keybind%20Manager\\setting=yes\r\n"
        choice = CHOICE + b"selected.ess revision\r\n"
        prior = CHOICE + b"older.ess old-revision\r\n"
        before = b"[old]\r\n" + other + prior
        current = b"[new]\r\n" + other + choice
        result = restored_preferences(before, current, "selected.ess", "revision")
        self.assertEqual(result, b"[new]\r\n" + other + prior)
        self.assertEqual(preferences(result), preferences(before))
        self.assertEqual(
            restored_preferences(other, other + choice, "selected.ess", "revision"), other
        )
        with self.assertRaises(RuntimeError):
            restored_preferences(
                before, current.replace(b"setting=yes", b"setting=no"), "selected.ess", "revision"
            )
        with self.assertRaises(RuntimeError):
            restored_preferences(before, current, "wrong.ess", "revision")

    def pair(self):
        fixture = json.loads((Path(FIXTURES) / "shared_projection.json").read_bytes())
        return fixture["legacy"], fixture["projection"]

    def test_pair_requires_marker_and_matching_coverage(self):
        legacy, current = self.pair()
        check_pair(legacy, current)
        changed = deepcopy(current)
        changed["publicationId"] = "different"
        with self.assertRaisesRegex(RuntimeError, "Unpaired"):
            check_pair(legacy, changed)
        changed = deepcopy(current)
        changed["rows"].pop()
        with self.assertRaisesRegex(RuntimeError, "row coverage"):
            check_pair(legacy, changed)

    def test_launch_must_refresh_both_coherent_publications(self):
        legacy, current = self.pair()
        (self.folder / "ready.json").write_text(json.dumps({"passed": True}), encoding="utf-8")
        paths = []
        for name, first in (("legacy", legacy), ("projection", current)):
            (self.folder / f"published-{name}.json").write_text(json.dumps(first), encoding="utf-8")
            path = self.folder / f"current-{name}.json"
            path.write_text(json.dumps(first), encoding="utf-8")
            paths.append(path)
        with self.assertRaisesRegex(RuntimeError, "did not refresh"):
            check_launch(self.folder, paths)
        for path, first in zip(paths, (legacy, current), strict=True):
            stale = {**first, "publicationId": "fresh", "generatedUtc": "2000-01-01T00:00:00Z"}
            path.write_text(json.dumps(stale), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "did not refresh"):
            check_launch(self.folder, paths)
        for path, first in zip(paths, (legacy, current), strict=True):
            fresh = {**first, "publicationId": "fresh", "generatedUtc": "2027-12-31T00:00:00Z"}
            path.write_text(json.dumps(fresh), encoding="utf-8")
        self.assertTrue(check_launch(self.folder, paths)["passed"])

    def test_launch_accepts_coherent_publication_refreshed_in_same_second(self):
        legacy, current = self.pair()
        (self.folder / "ready.json").write_text(json.dumps({"passed": True}), encoding="utf-8")
        paths = []
        for name, first in (("legacy", legacy), ("projection", current)):
            (self.folder / f"published-{name}.json").write_text(json.dumps(first), encoding="utf-8")
            path = self.folder / f"current-{name}.json"
            path.write_text(json.dumps({**first, "publicationId": "fresh"}), encoding="utf-8")
            paths.append(path)
        self.assertTrue(check_launch(self.folder, paths)["passed"])
