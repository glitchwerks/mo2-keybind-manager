"""Tests for the content-addressed native WebEngine renderer cache."""

import hashlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


class RendererCacheTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cache = self.root / "cache"
        self.source = self.root / "source.dll"
        self.source.write_bytes(b"native runtime")
        self.locale = self.root / "en-US.pak"
        self.locale.write_bytes(b"locale data")
        self.sources = {
            "Qt6Core.dll": self.source,
            "translations/qtwebengine_locales/en-US.pak": self.locale,
        }

    def test_copies_native_files_and_reuses_matching_cache(self):
        try:
            from keybind_manager.webview_renderer_cache import prepare_renderer_cache
        except ImportError:
            self.fail("Renderer cache preparation is not implemented")

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.dll"
            source.write_bytes(b"native runtime")
            sources = {"Qt6Core.dll": source}
            cache = root / "cache"
            folder, manifest, reused = prepare_renderer_cache(cache, sources)
            self.assertFalse(reused)
            self.assertEqual(folder.parent, cache)
            self.assertEqual((folder / "Qt6Core.dll").read_bytes(), source.read_bytes())
            self.assertEqual(
                manifest, {"Qt6Core.dll": hashlib.sha256(b"native runtime").hexdigest()}
            )
            self.assertEqual(prepare_renderer_cache(cache, sources), (folder, manifest, True))

    def test_changed_source_creates_new_entry_without_overwriting_old_entry(self):
        from keybind_manager.webview_renderer_cache import prepare_renderer_cache

        first, manifest, _ = prepare_renderer_cache(self.cache, self.sources)
        self.assertEqual(
            prepare_renderer_cache(self.cache, dict(reversed(self.sources.items()))),
            (first, manifest, True),
        )
        self.source.write_bytes(b"updated runtime")
        second, updated, reused = prepare_renderer_cache(self.cache, self.sources)
        self.assertFalse(reused)
        self.assertNotEqual(first, second)
        self.assertNotEqual(manifest, updated)
        self.assertEqual((first / "Qt6Core.dll").read_bytes(), b"native runtime")
        self.assertEqual((second / "Qt6Core.dll").read_bytes(), b"updated runtime")
        self.assertEqual(
            (second / "translations/qtwebengine_locales/en-US.pak").read_bytes(), b"locale data"
        )

    def test_corrupt_cache_is_rejected_without_rewriting_files(self):
        from keybind_manager.webview_renderer_cache import (
            RendererCacheError,
            prepare_renderer_cache,
        )

        folder, _, _ = prepare_renderer_cache(self.cache, self.sources)
        damaged = folder / "Qt6Core.dll"
        damaged.write_bytes(b"damaged")
        with self.assertRaises(RendererCacheError):
            prepare_renderer_cache(self.cache, self.sources)
        self.assertEqual(damaged.read_bytes(), b"damaged")
        self.assertEqual(self.source.read_bytes(), b"native runtime")

    def test_cache_missing_files_and_extra_entries_are_rejected(self):
        from keybind_manager.webview_renderer_cache import (
            RendererCacheError,
            prepare_renderer_cache,
        )

        folder, _, _ = prepare_renderer_cache(self.cache, self.sources)
        extra = folder / "extra.dll"
        extra.write_bytes(b"unexpected")
        with self.assertRaises(RendererCacheError):
            prepare_renderer_cache(self.cache, self.sources)
        extra.unlink()
        (folder / "empty").mkdir()
        with self.assertRaises(RendererCacheError):
            prepare_renderer_cache(self.cache, self.sources)
        (folder / "empty").rmdir()
        (folder / "Qt6Core.dll").unlink()
        with self.assertRaises(RendererCacheError):
            prepare_renderer_cache(self.cache, self.sources)

    def test_unsafe_relative_paths_are_rejected_before_creating_cache(self):
        from keybind_manager.webview_renderer_cache import (
            RendererCacheError,
            prepare_renderer_cache,
        )

        for path in (
            "",
            "../outside.dll",
            "/absolute.dll",
            "C:drive.dll",
            "a\\b.dll",
            "a//b.dll",
            "a/./b.dll",
            "NUL.dll",
            "name.",
            "name ",
        ):
            with self.subTest(path=path), self.assertRaises(RendererCacheError):
                prepare_renderer_cache(self.cache, {path: self.source})
        self.assertFalse(self.cache.exists())

    def test_case_insensitive_collisions_and_file_directory_conflicts_are_rejected(self):
        from keybind_manager.webview_renderer_cache import (
            RendererCacheError,
            prepare_renderer_cache,
        )

        for conflicting in (
            {"Qt.dll": self.source, "qt.dll": self.locale},
            {"data": self.source, "data/file.pak": self.locale},
            {"Data/file.pak": self.source, "data/other.pak": self.locale},
        ):
            with self.subTest(conflicting=conflicting), self.assertRaises(RendererCacheError):
                prepare_renderer_cache(self.cache, conflicting)
        self.assertFalse(self.cache.exists())

    def test_hardlinked_source_and_cached_file_are_rejected(self):
        from keybind_manager.webview_renderer_cache import (
            RendererCacheError,
            prepare_renderer_cache,
        )

        linked = self.root / "source-copy.dll"
        real_lstat = Path.lstat

        def assert_hardlink_rejected(path):
            try:
                os.link(path, linked)
            except PermissionError:
                # Some Windows sandboxes prohibit creating hard links. Exercise
                # the same file-metadata guard without making one in that case.
                def hardlink_stat(candidate, *args, **kwargs):
                    info = real_lstat(candidate, *args, **kwargs)
                    if candidate == path:
                        return SimpleNamespace(
                            st_mode=info.st_mode,
                            st_file_attributes=getattr(info, "st_file_attributes", 0),
                            st_nlink=2,
                        )
                    return info

                with (
                    patch.object(Path, "lstat", hardlink_stat),
                    self.assertRaises(RendererCacheError),
                ):
                    prepare_renderer_cache(self.cache, self.sources)
            else:
                with self.assertRaises(RendererCacheError):
                    prepare_renderer_cache(self.cache, self.sources)
                linked.unlink()

        assert_hardlink_rejected(self.source)
        folder, _, _ = prepare_renderer_cache(self.cache, self.sources)
        assert_hardlink_rejected(folder / "Qt6Core.dll")

    def test_symlinked_source_and_cache_directory_are_rejected(self):
        from keybind_manager.webview_renderer_cache import (
            RendererCacheError,
            prepare_renderer_cache,
        )

        linked = self.root / "linked.dll"
        try:
            linked.symlink_to(self.source)
        except (OSError, NotImplementedError):
            self.skipTest("Filesystem does not permit symbolic links")
        with self.assertRaises(RendererCacheError):
            prepare_renderer_cache(self.cache, {"Qt6Core.dll": linked})
        actual = self.root / "actual-cache"
        actual.mkdir()
        self.cache.symlink_to(actual, target_is_directory=True)
        with self.assertRaises(RendererCacheError):
            prepare_renderer_cache(self.cache, self.sources)
        self.assertEqual(list(actual.iterdir()), [])

    def test_source_drift_during_copy_prevents_cache_publication(self):
        from keybind_manager.webview_renderer_cache import (
            RendererCacheError,
            prepare_renderer_cache,
        )

        copyfile = shutil.copyfile

        def change_source(source, target):
            result = copyfile(source, target)
            Path(source).write_bytes(b"updated while staging")
            return result

        with patch(
            "keybind_manager.webview_renderer_cache.shutil.copyfile", side_effect=change_source
        ):
            with self.assertRaises(RendererCacheError):
                prepare_renderer_cache(self.cache, self.sources)
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_source_drift_during_cache_validation_prevents_reuse(self):
        from keybind_manager import webview_renderer_cache

        original, _, _ = webview_renderer_cache.prepare_renderer_cache(self.cache, self.sources)
        verify = webview_renderer_cache._verify_layout

        def change_source(folder, manifest):
            verify(folder, manifest)
            self.source.write_bytes(b"updated during validation")

        with patch.object(webview_renderer_cache, "_verify_layout", side_effect=change_source):
            with self.assertRaises(webview_renderer_cache.RendererCacheError):
                webview_renderer_cache.prepare_renderer_cache(self.cache, self.sources)
        self.assertEqual((original / "Qt6Core.dll").read_bytes(), b"native runtime")

    def test_concurrent_matching_publication_is_reused(self):
        from keybind_manager.webview_renderer_cache import prepare_renderer_cache

        def publish_first(stage, target):
            shutil.copytree(stage, target)
            raise FileExistsError(target)

        with patch.object(Path, "rename", publish_first):
            folder, manifest, reused = prepare_renderer_cache(self.cache, self.sources)
        self.assertTrue(reused)
        self.assertEqual(prepare_renderer_cache(self.cache, self.sources), (folder, manifest, True))
        self.assertEqual(list(self.cache.iterdir()), [folder])


if __name__ == "__main__":
    unittest.main()
