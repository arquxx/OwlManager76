"""Unit and offscreen render tests for Fallout76LivePreviewWidget, metrics, diff, QSS, and Pip-Boy rules."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from owlmanager76.ini_knowledge import evaluate_ini_status
from owlmanager76.live_preview import (
    Fallout76LivePreviewWidget,
    VisualPreviewState,
    compute_pending_diff,
    compute_visual_metrics,
)
from owlmanager76.qt_theme import build_qss


class LivePreviewTests(unittest.TestCase):
    def test_pipboy_rgb_rules_in_knowledge_base(self) -> None:
        for key in ("fpipboyeffectcolorr", "fpipboyeffectcolorg", "fpipboyeffectcolorb"):
            st, rec, desc = evaluate_ini_status("Pipboy", key, "0.75")
            self.assertEqual(st, "OPTIMAL")
            self.assertEqual(rec, "0.0–1.0")
            self.assertTrue(desc)
        st_warn, _r, _d = evaluate_ini_status("Pipboy", "fpipboyeffectcolorr", "1.5")
        self.assertEqual(st_warn, "WARN")

    def test_state_parsing_metrics_and_diff(self) -> None:
        custom = {
            "Display": {"bVolumetricLightingEnable": "0"},
            "Weather": {"bFogEnabled": "0"},
            "Grass": {"bAllowCreateGrass": "0"},
            "ImageSpace": {"bDoDepthOfField": "0", "bMBEnable": "0", "bLensFlare": "0"},
            "ScreenSplatter": {"bBloodSplatterEnabled": "0"},
            "Controls": {"bMouseAcceleration": "0"},
            "MAIN": {"bEnablePowerArmorHUD": "0"},
            "Pipboy": {"bQuickboyMode": "1", "bEnableFlickerPipboy": "0"},
            "InterfaceFX": {"bEnableScanlinesPipboy": "0"},
            "Camera": {"DefaultWorldFOV": "100"},
        }
        prefs = {
            "Display": {
                "iSize W": "2560",
                "iSize H": "1440",
                "bFull Screen": "0",
                "bBorderless": "1",
                "iMaxAnisotropy": "16",
                "iShadowMapResolution": "1024",
                "fShadowDistance": "20000",
                "iPresentInterval": "0",
            },
            "Pipboy": {
                "fPipboyEffectColorR": "1.00",
                "fPipboyEffectColorG": "0.71",
                "fPipboyEffectColorB": "0.20",
            },
        }
        st = VisualPreviewState.from_ini_sections(custom, prefs)
        self.assertEqual((st.res_w, st.res_h), (2560, 1440))
        self.assertEqual(st.window_mode, "borderless")
        self.assertEqual(st.shadow_quality, "low")
        self.assertEqual(st.fov, 100)
        self.assertTrue(st.quickboy)
        self.assertFalse(st.pa_hud)
        self.assertFalse(st.grass_enabled)
        self.assertAlmostEqual(st.pipboy_rgb[0], 1.0, places=2)

        van_m = compute_visual_metrics(VisualPreviewState.vanilla_default())
        tun_m = compute_visual_metrics(st)
        self.assertGreater(tun_m["fps_headroom"], van_m["fps_headroom"])
        self.assertGreater(tun_m["clarity"], van_m["clarity"])
        self.assertEqual(tun_m["fov_band"], "Optimal")
        self.assertIn("Quick-Boy", tun_m["chips"])

        diffs = compute_pending_diff(
            {"Camera": {"DefaultWorldFOV": "70"}},
            {},
            {"Camera": {"DefaultWorldFOV": "100"}},
            {"Pipboy": {"fPipboyEffectColorR": "1.00"}},
        )
        self.assertEqual(len(diffs), 2)
        self.assertEqual(diffs[0], ("Custom", "Camera", "DefaultWorldFOV", "70", "100"))

    def test_all_five_themes_compile_qss(self) -> None:
        for mode in ("system", "light", "dark", "mojave", "amoled"):
            qss, _pal = build_qss(mode)
            self.assertIn("#livePreviewFrame", qss)
            self.assertIn("#dirtyBadge", qss)
            self.assertIn("#pipboySwatchBtnActive", qss)

    def test_offscreen_render_distinct_and_saved(self) -> None:
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)

        env_out = os.environ.get("OWLMANAGER_TEST_OUT", "").strip()
        tmp_ctx = None if env_out else tempfile.TemporaryDirectory(prefix="owlmanager76_preview_")
        out_dir = Path(env_out) if env_out else Path(tmp_ctx.name)  # type: ignore[union-attr]
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            w = Fallout76LivePreviewWidget()
            w.resize(900, 290)

            vanilla = VisualPreviewState.vanilla_default()
            tuned = VisualPreviewState(
                res_w=1920,
                res_h=1080,
                window_mode="borderless",
                aniso=16,
                shadow_quality="low",
                vsync_off=True,
                fov=100,
                volumetric_lighting=False,
                world_fog=False,
                grass_enabled=False,
                dof_enabled=False,
                motion_blur=False,
                lens_flare=False,
                blood_splatter=False,
                quickboy=True,
                pa_hud=False,
                pipboy_scanlines=False,
                pipboy_flicker=False,
                pipboy_rgb=(1.00, 0.71, 0.20),
                raw_mouse=True,
            )

            w.set_scene("day")
            w.set_compare_split(False)
            w.set_state(vanilla)
            pm_van = w.grab()
            self.assertTrue(pm_van.save(str(out_dir / "preview_vanilla.png")))

            w.set_state(tuned)
            w.set_hover_label("PREVIEWING PRESET: Featured")
            pm_tun = w.grab()
            self.assertTrue(pm_tun.save(str(out_dir / "preview_tuned.png")))

            w.set_hover_label("")
            w.set_compare_split(True)
            pm_split = w.grab()
            self.assertTrue(pm_split.save(str(out_dir / "preview_split_compare.png")))

            w.set_compare_split(False)
            w.set_scene("nuke")
            w.set_state(VisualPreviewState(
                res_w=2560, res_h=1440, window_mode="windowed",
                aniso=8, shadow_quality="ultra", fov=85,
                volumetric_lighting=True, world_fog=True, grass_enabled=True,
                dof_enabled=False, motion_blur=False, lens_flare=True, blood_splatter=True,
                quickboy=False, pa_hud=True, pipboy_scanlines=True, pipboy_flicker=True,
                pipboy_rgb=(0.22, 0.85, 0.98),
            ))
            pm_nuke = w.grab()
            self.assertTrue(pm_nuke.save(str(out_dir / "preview_nuke_pa.png")))

            img_van = pm_van.toImage()
            img_tun = pm_tun.toImage()
            self.assertNotEqual(
                img_van.constBits().asstring(img_van.sizeInBytes()),
                img_tun.constBits().asstring(img_tun.sizeInBytes()),
            )
        finally:
            if tmp_ctx is not None:
                tmp_ctx.cleanup()


if __name__ == "__main__":
    unittest.main()
