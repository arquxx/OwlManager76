"""Clearing shader caches touches nothing outside the known cache folders."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from owlmanager76 import game_guard, shader_cache
from owlmanager76.game_guard import GameRunningError
from owlmanager76.shader_cache import clear_caches, find_caches


class ShaderCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app_data = Path(tmp.name) / "AppData"
        self.outside = Path(tmp.name) / "outside"
        self.running: set[str] = set()
        patch = mock.patch.object(game_guard, "process_names", lambda: self.running)
        patch.start()
        self.addCleanup(patch.stop)

    def _file(self, rel: str, size: int) -> Path:
        path = self.app_data / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        return path

    def test_finds_and_clears_only_the_chosen_cache(self) -> None:
        self._file("Local/D3DSCache/abc/data.bin", 10)
        self._file("Local/NVIDIA/DXCache/1.nvph", 20)
        self._file("LocalLow/NVIDIA/PerDriverVersion/DXCache/2.nvph", 30)
        amd = self._file("Local/AMD/DxCache/3.parc", 40)
        other = self._file("Local/NVIDIA/settings.json", 5)

        caches = {c.name: c for c in find_caches(self.app_data)}
        self.assertEqual({n: (c.files, c.size) for n, c in caches.items()}, {"DirectX": (1, 10), "NVIDIA": (2, 50), "AMD": (1, 40)})
        result = clear_caches([caches["DirectX"], caches["NVIDIA"]])
        self.assertEqual((result.files, result.size, result.in_use), (3, 60, 0))
        self.assertTrue(amd.is_file())
        self.assertTrue(other.is_file())
        self.assertEqual(list((self.app_data / "Local/D3DSCache").iterdir()), [])
        self.assertEqual([c.name for c in find_caches(self.app_data)], ["AMD"])

    def test_leaves_links_alone(self) -> None:
        self._file("Local/D3DSCache/data.bin", 10)
        self.outside.mkdir()
        keep = self.outside / "keep.txt"
        keep.write_text("mine")
        links = [self.app_data / "Local/D3DSCache/link", self.app_data / "Local/AMD/DxCache"]
        links[1].parent.mkdir(parents=True)
        for link in links:
            if sys.platform == "win32":
                import _winapi

                _winapi.CreateJunction(str(self.outside), str(link))
            else:
                link.symlink_to(self.outside, target_is_directory=True)
        caches = find_caches(self.app_data)
        self.assertEqual([(c.name, c.files) for c in caches], [("DirectX", 1)])
        clear_caches(caches)
        self.assertEqual(keep.read_text(), "mine")

    def test_counts_files_another_program_holds(self) -> None:
        held = self._file("Local/D3DSCache/held.bin", 10)
        self._file("Local/D3DSCache/free.bin", 10)
        caches = find_caches(self.app_data)
        if sys.platform == "win32":
            with held.open("rb"):
                result = clear_caches(caches)
        else:
            unlink = Path.unlink

            def refuse(path: Path, *args, **kwargs) -> None:
                if path == held:
                    raise PermissionError(path)
                unlink(path, *args, **kwargs)

            with mock.patch.object(Path, "unlink", refuse):
                result = clear_caches(caches)
        self.assertEqual((result.files, result.in_use), (1, 1))
        self.assertTrue(held.is_file())

    def test_refuses_while_the_game_runs(self) -> None:
        kept = self._file("Local/D3DSCache/data.bin", 10)
        self.running = {"fallout76.exe"}
        with self.assertRaises(GameRunningError):
            clear_caches(find_caches(self.app_data))
        self.assertTrue(kept.is_file())

    def test_uses_this_computers_folder(self) -> None:
        self._file("Local/D3DSCache/data.bin", 10)
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.app_data / "Local")}):
            self.assertEqual([c.name for c in find_caches()], ["DirectX"] if sys.platform == "win32" else [])
        self.assertTrue(shader_cache.SOURCE_URL.startswith("https://"))


if __name__ == "__main__":
    unittest.main()
