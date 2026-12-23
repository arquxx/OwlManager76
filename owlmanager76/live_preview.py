"""Real-time interactive QPainter Fallout 76 viewport preview for OwlManager76.

Reflects Custom + Prefs INI visual tweaks instantaneously (<16ms) before saving to disk:
- Aspect ratio & window mode chrome (Borderless / Fullscreen / Windowed)
- Camera FOV projection & safe-range compass arc (70°-120°)
- Shadow quality (Low / Balanced / High / Ultra), volumetric godrays & world fog
- Anisotropic filtering distance clarity & grass density (loot-bag visibility)
- Depth of field haze, motion blur streaks, lens flare & blood splatter
- Clean HUD vs Power Armor dashboard, Quick-Boy vs framed Pip-Boy, CRT scanlines/flicker
- Pip-Boy RGB color tint (fPipboyEffectColorR/G/B)
- Draggable Before/After Vanilla split wipe & hover-preset preview banner
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PyQt6.QtWidgets import QSizePolicy, QWidget

from .i18n import N_, tr
from .ini_manager import get_ini_value

PIPBOY_COLOR_PRESETS: tuple[tuple[str, tuple[float, float, float]], ...] = (
    (N_("Vault Green"), (0.10, 1.00, 0.09)),
    (N_("Mojave Amber"), (1.00, 0.71, 0.20)),
    (N_("Vault Gold"), (0.92, 0.75, 0.29)),
    (N_("Ice Cyan"), (0.22, 0.85, 0.98)),
    (N_("Crisp White"), (0.94, 0.96, 0.98)),
)

SCENE_CHOICES: tuple[tuple[str, str], ...] = (
    ("day", N_("Appalachia Day")),
    ("skyline", N_("Skyline Dusk")),
    ("nuke", N_("Nuke Event")),
)


def _as_bool(val: str, default: bool) -> bool:
    s = (val or "").strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return default


def _as_float(val: str, default: float) -> float:
    try:
        return float((val or "").strip().rstrip("fF"))
    except ValueError:
        return default


def _as_int(val: str, default: int) -> int:
    return int(round(_as_float(val, float(default))))


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


@dataclass
class VisualPreviewState:
    res_w: int = 1920
    res_h: int = 1080
    window_mode: str = "borderless"  # "borderless" | "fullscreen" | "windowed"
    aniso: int = 16
    shadow_quality: str = "balanced"  # "low" | "balanced" | "high" | "ultra"
    vsync_off: bool = False
    fov: int = 70
    volumetric_lighting: bool = True
    world_fog: bool = True
    grass_enabled: bool = True
    dof_enabled: bool = True
    motion_blur: bool = True
    lens_flare: bool = True
    blood_splatter: bool = True
    quickboy: bool = False
    pa_hud: bool = True
    pipboy_scanlines: bool = True
    pipboy_flicker: bool = True
    pipboy_rgb: tuple[float, float, float] = (0.10, 1.00, 0.09)
    raw_mouse: bool = False
    skip_intro: bool = False
    freecam: bool = False

    @classmethod
    def vanilla_default(cls) -> "VisualPreviewState":
        return cls()

    @classmethod
    def from_ini_sections(
        cls,
        custom_secs: dict[str, dict[str, str]],
        prefs_secs: dict[str, dict[str, str]],
    ) -> "VisualPreviewState":
        def pick(sec: str, key: str, prefer_prefs: bool = False, default: str = "") -> str:
            first, second = (prefs_secs, custom_secs) if prefer_prefs else (custom_secs, prefs_secs)
            v = get_ini_value(first, sec, key, "__MISS__")
            if v != "__MISS__":
                return v
            v = get_ini_value(second, sec, key, "__MISS__")
            return v if v != "__MISS__" else default

        res_w = int(_clamp(_as_int(pick("Display", "iSize W", True, "1920"), 1920), 640, 7680))
        res_h = int(_clamp(_as_int(pick("Display", "iSize H", True, "1080"), 1080), 480, 4320))
        fs = _as_bool(pick("Display", "bFull Screen", True, "0"), False)
        bl = _as_bool(pick("Display", "bBorderless", True, "1"), True)
        if fs:
            win_mode = "fullscreen"
        elif bl:
            win_mode = "borderless"
        else:
            win_mode = "windowed"

        aniso = int(_clamp(_as_int(pick("Display", "iMaxAnisotropy", True, "16"), 16), 1, 16))
        sh_res = _as_int(pick("Display", "iShadowMapResolution", True, "2048"), 2048)
        sh_dist = _as_float(pick("Display", "fShadowDistance", True, "60000"), 60000.0)
        if sh_res >= 4096 or sh_dist >= 110000:
            shadow_q = "ultra"
        elif sh_dist >= 80000:
            shadow_q = "high"
        elif sh_res <= 1024 or sh_dist <= 30000:
            shadow_q = "low"
        else:
            shadow_q = "balanced"

        fov_raw = (
            pick("Display", "fDefaultWorldFOV", False, "")
            or pick("Camera", "DefaultWorldFOV", False, "")
            or pick("Display", "fDefaultWorldFOV", True, "70")
        )
        fov = int(_clamp(_as_int(fov_raw, 70), 70, 120))

        pb_r = _clamp(_as_float(pick("Pipboy", "fPipboyEffectColorR", True, "0.10"), 0.10), 0.0, 1.0)
        pb_g = _clamp(_as_float(pick("Pipboy", "fPipboyEffectColorG", True, "1.00"), 1.00), 0.0, 1.0)
        pb_b = _clamp(_as_float(pick("Pipboy", "fPipboyEffectColorB", True, "0.09"), 0.09), 0.0, 1.0)

        return cls(
            res_w=res_w,
            res_h=res_h,
            window_mode=win_mode,
            aniso=aniso,
            shadow_quality=shadow_q,
            vsync_off=not _as_bool(pick("Display", "iPresentInterval", True, "1"), True),
            fov=fov,
            volumetric_lighting=_as_bool(pick("Display", "bVolumetricLightingEnable", False, "1"), True),
            world_fog=_as_bool(pick("Weather", "bFogEnabled", False, "1"), True),
            grass_enabled=_as_bool(pick("Grass", "bAllowCreateGrass", False, "1"), True),
            dof_enabled=_as_bool(pick("ImageSpace", "bDoDepthOfField", False, "1"), True),
            motion_blur=_as_bool(pick("ImageSpace", "bMBEnable", False, "1"), True),
            lens_flare=_as_bool(pick("ImageSpace", "bLensFlare", False, "1"), True),
            blood_splatter=_as_bool(pick("ScreenSplatter", "bBloodSplatterEnabled", False, "1"), True),
            quickboy=_as_bool(pick("Pipboy", "bQuickboyMode", False, "0"), False),
            pa_hud=_as_bool(pick("MAIN", "bEnablePowerArmorHUD", False, "1"), True),
            pipboy_scanlines=_as_bool(pick("InterfaceFX", "bEnableScanlinesPipboy", False, "1"), True),
            pipboy_flicker=_as_bool(pick("Pipboy", "bEnableFlickerPipboy", False, "1"), True),
            pipboy_rgb=(pb_r, pb_g, pb_b),
            raw_mouse=not _as_bool(pick("Controls", "bMouseAcceleration", False, "1"), True),
            skip_intro=pick("General", "sIntroSequence", False, "BGSLogo.bik").strip() == "",
            freecam=_as_bool(pick("Workshop", "bWorkshopStartInFreeCamera", False, "0"), False),
        )


def compute_visual_metrics(state: VisualPreviewState) -> dict[str, object]:
    """Compute estimated relative FPS headroom & clarity indices (0–100, never fake FPS claims)."""
    fps_score = 52
    shadow_adj = {"low": 16, "balanced": 7, "high": -5, "ultra": -16}
    fps_score += shadow_adj.get(state.shadow_quality, 0)
    if not state.volumetric_lighting:
        fps_score += 12
    if not state.world_fog:
        fps_score += 6
    if not state.grass_enabled:
        fps_score += 10
    if not state.dof_enabled:
        fps_score += 4
    if state.vsync_off:
        fps_score += 5
    if state.aniso <= 4:
        fps_score += 2
    if state.res_w * state.res_h >= 3840 * 2160:
        fps_score -= 18
    elif state.res_w * state.res_h >= 2560 * 1440:
        fps_score -= 8
    fps_score = int(_clamp(fps_score, 10, 100))

    clarity = 42
    if not state.dof_enabled:
        clarity += 14
    if not state.motion_blur:
        clarity += 12
    if not state.lens_flare:
        clarity += 7
    if not state.blood_splatter:
        clarity += 7
    if not state.world_fog:
        clarity += 8
    if not state.pipboy_scanlines:
        clarity += 4
    if not state.pipboy_flicker:
        clarity += 3
    if not state.grass_enabled:
        clarity += 5
    if state.aniso >= 16:
        clarity += 4
    elif state.aniso <= 4:
        clarity -= 6
    clarity = int(_clamp(clarity, 10, 100))

    if state.fov < 85:
        fov_band = tr("Narrow")
    elif state.fov <= 105:
        fov_band = tr("Optimal")
    else:
        fov_band = tr("Wide (HUD risk)")

    chips: list[str] = []
    if not state.grass_enabled:
        chips.append(tr("Clean Ground"))
    if not state.volumetric_lighting:
        chips.append(tr("No Godrays"))
    if not state.dof_enabled:
        chips.append(tr("Sharp Focus"))
    if state.quickboy:
        chips.append(tr("Quick-Boy"))
    if not state.pa_hud:
        chips.append(tr("Clean PA HUD"))
    if state.raw_mouse:
        chips.append(tr("Raw Aim"))
    if state.vsync_off:
        chips.append(tr("Uncapped FPS"))

    return {
        "fps_headroom": fps_score,
        "clarity": clarity,
        "fov_band": fov_band,
        "chips": chips,
    }


def compute_pending_diff(
    disk_custom: dict[str, dict[str, str]],
    disk_prefs: dict[str, dict[str, str]],
    staged_custom: dict[str, dict[str, str]],
    staged_prefs: dict[str, dict[str, str]],
    custom_label: str = "Custom",
    prefs_label: str = "Prefs",
) -> list[tuple[str, str, str, str, str]]:
    """Return sorted (file_label, section, key, old_val, new_val) entries that differ from disk."""
    diffs: list[tuple[str, str, str, str, str]] = []
    for tag, disk, staged in ((custom_label, disk_custom, staged_custom), (prefs_label, disk_prefs, staged_prefs)):
        for sec, kv in sorted(staged.items(), key=lambda item: item[0].lower()):
            for k, new_val in sorted(kv.items(), key=lambda item: item[0].lower()):
                old_val = get_ini_value(disk, sec, k, "(unset)")
                new_s = str(new_val)
                if old_val == "(unset)" and new_s == "":
                    diffs.append((tag, sec, k, "(unset)", "(empty)"))
                elif old_val.strip().lower() != new_s.strip().lower():
                    diffs.append((tag, sec, k, old_val if old_val != "" else "(empty)", new_s if new_s != "" else "(empty)"))
    return diffs


class Fallout76LivePreviewWidget(QWidget):
    """Interactive QPainter preview showing live Appalachia visuals, HUD, Pip-Boy, and Vanilla split."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = VisualPreviewState.vanilla_default()
        self._vanilla = VisualPreviewState.vanilla_default()
        self._scene = "day"
        self._compare_split = False
        self._split_ratio = 0.50
        self._dragging_split = False
        self._hover_label = ""
        self._backdrop = QColor("#07080A")
        self._backdrop_grid = QColor("#1A2028")
        self.setMinimumHeight(238)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setToolTip(tr("Live Fallout 76 look & feel preview — enable Compare Vanilla to drag the split bar"))

    def set_backdrop(self, fill: str, grid: str) -> None:
        """Color the area beside the game picture to match the window theme."""
        self._backdrop = QColor(fill)
        self._backdrop_grid = QColor(grid)
        self.update()

    def set_state(self, state: VisualPreviewState) -> None:
        self._state = state
        self.update()

    def set_scene(self, scene: str) -> None:
        self._scene = scene if scene in ("day", "skyline", "nuke") else "day"
        self.update()

    def set_compare_split(self, enabled: bool) -> None:
        self._compare_split = bool(enabled)
        self.setCursor(Qt.CursorShape.SplitHCursor if enabled else Qt.CursorShape.ArrowCursor)
        self.update()

    def set_hover_label(self, text: str) -> None:
        self._hover_label = text.strip()
        self.update()

    def mousePressEvent(self, event: QMouseEvent | None) -> None:
        if event and self._compare_split and event.button() == Qt.MouseButton.LeftButton:
            self._dragging_split = True
            self._update_split_from_x(event.position().x())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent | None) -> None:
        if event and self._compare_split and self._dragging_split:
            self._update_split_from_x(event.position().x())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent | None) -> None:
        self._dragging_split = False
        super().mouseReleaseEvent(event)

    def _update_split_from_x(self, x: float) -> None:
        frame = self._viewport_rect()
        if frame.width() > 2:
            self._split_ratio = _clamp((x - frame.left()) / frame.width(), 0.08, 0.92)
            self.update()

    def _viewport_rect(self) -> QRectF:
        outer = QRectF(self.rect()).adjusted(6, 6, -6, -6)
        target_ar = _clamp(self._state.res_w / max(1.0, float(self._state.res_h)), 1.25, 2.55)
        avail_ar = outer.width() / max(1.0, outer.height())
        if avail_ar > target_ar:
            h = outer.height()
            w = h * target_ar
        else:
            w = outer.width()
            h = w / target_ar
        return QRectF(outer.center().x() - w / 2.0, outer.center().y() - h / 2.0, w, h)

    def _scene_palette(self) -> tuple[QColor, QColor, QColor, QColor, QColor, QColor, QColor]:
        if self._scene == "skyline":
            return (
                QColor("#1B1026"),  # sky top
                QColor("#5C2D45"),  # sky mid
                QColor("#C2673E"),  # horizon
                QColor("#FFD28E"),  # sun
                QColor("#221521"),  # far ridge
                QColor("#18121A"),  # mid ridge
                QColor("#2A2220"),  # ground
            )
        if self._scene == "nuke":
            return (
                QColor("#2D180C"),
                QColor("#783214"),
                QColor("#D96B27"),
                QColor("#FFE099"),
                QColor("#3E1F12"),
                QColor("#2B160D"),
                QColor("#352218"),
            )
        return (
            QColor("#14344B"),
            QColor("#2F647E"),
            QColor("#8EB0B3"),
            QColor("#FFF3C4"),
            QColor("#264352"),
            QColor("#1D3338"),
            QColor("#2D3B2C"),
        )

    def _pip_color(self, st: VisualPreviewState, alpha: int = 255) -> QColor:
        r, g, b = st.pipboy_rgb
        return QColor(int(_clamp(r, 0, 1) * 255), int(_clamp(g, 0, 1) * 255), int(_clamp(b, 0, 1) * 255), alpha)

    def _pip_hex(self, st: VisualPreviewState) -> str:
        c = self._pip_color(st, 255)
        return f"#{c.red():02X}{c.green():02X}{c.blue():02X}"

    def _paint_letterbox_grid(self, p: QPainter, vp: QRectF) -> None:
        outer = QRectF(self.rect())
        p.fillRect(outer, self._backdrop)
        grid_pen = QPen(self._backdrop_grid, 1.0)
        p.setPen(grid_pen)
        step = 18.0
        gx = outer.left()
        while gx <= outer.right():
            p.drawLine(QPointF(gx, outer.top()), QPointF(gx, outer.bottom()))
            gx += step
        gy = outer.top()
        while gy <= outer.bottom():
            p.drawLine(QPointF(outer.left(), gy), QPointF(outer.right(), gy))
            gy += step
        # Subtle corner aspect tick marks framing the active viewport
        tick_pen = QPen(QColor(235, 192, 75, 130), 1.4)
        p.setPen(tick_pen)
        tl, tr_, bl, br = vp.topLeft(), vp.topRight(), vp.bottomLeft(), vp.bottomRight()
        tk = 8.0
        for pt, dx, dy in (
            (tl + QPointF(-4, -4), tk, tk),
            (tr_ + QPointF(4, -4), -tk, tk),
            (bl + QPointF(-4, 4), tk, -tk),
            (br + QPointF(4, 4), -tk, -tk),
        ):
            p.drawLine(pt, pt + QPointF(dx, 0))
            p.drawLine(pt, pt + QPointF(0, dy))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        vp = self._viewport_rect()
        # Obsidian blueprint grid behind aspect-ratio viewport so 16:9 vs 21:9 shifts pop
        self._paint_letterbox_grid(p, vp)

        if self._compare_split:
            split_x = vp.left() + vp.width() * self._split_ratio
            # Left side: Vanilla baseline
            p.save()
            p.setClipRect(QRectF(vp.left(), vp.top(), split_x - vp.left(), vp.height()))
            self._paint_scene(p, vp, self._vanilla)
            p.restore()

            # Right side: Current live staged state
            p.save()
            p.setClipRect(QRectF(split_x, vp.top(), vp.right() - split_x, vp.height()))
            self._paint_scene(p, vp, self._state)
            p.restore()

            # Split divider bar + handle
            p.setPen(QPen(QColor("#EBC04B"), 2.0))
            p.drawLine(QPointF(split_x, vp.top()), QPointF(split_x, vp.bottom()))
            cy = vp.center().y()
            handle = QRectF(split_x - 11, cy - 16, 22, 32)
            p.setBrush(QColor("#0B0D10"))
            p.setPen(QPen(QColor("#FEFA8B"), 1.6))
            p.drawRoundedRect(handle, 4, 4)
            p.setPen(QPen(QColor("#FEFA8B"), 1.4))
            p.drawLine(QPointF(split_x - 3, cy - 7), QPointF(split_x - 3, cy + 7))
            p.drawLine(QPointF(split_x + 3, cy - 7), QPointF(split_x + 3, cy + 7))

            tag_y = vp.top() + (30 if self._state.window_mode == "windowed" else 10)
            self._draw_tag(p, QPointF(vp.left() + 10, tag_y), tr("VANILLA"), QColor("#161A1F"), QColor("#E2E8F0"))
            self._draw_tag(p, QPointF(vp.right() - 88, tag_y), tr("YOUR SETUP"), QColor("#EBC04B"), QColor("#0B0D10"))
            if not self._hover_label:
                hint = tr("Drag gold divider to compare")
                p.setFont(QFont("Consolas", 7, QFont.Weight.DemiBold))
                hw = min(vp.width() - 24, p.fontMetrics().horizontalAdvance(hint) + 18)
                hy = vp.top() + (52 if self._state.window_mode == "windowed" else 34)
                hr = QRectF(vp.center().x() - hw / 2.0, hy, hw, 18)
                p.setBrush(QColor(11, 13, 16, 195))
                p.setPen(QPen(QColor(235, 192, 75, 110), 1.0))
                p.drawRoundedRect(hr, 3, 3)
                p.setPen(QColor("#FDE68A"))
                p.drawText(hr, Qt.AlignmentFlag.AlignCenter, hint)
        else:
            p.save()
            p.setClipRect(vp)
            self._paint_scene(p, vp, self._state)
            p.restore()

        # Window chrome frame
        if self._state.window_mode == "windowed":
            p.setPen(QPen(QColor("#64748B"), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(vp)
            tb = QRectF(vp.left(), vp.top(), vp.width(), 20)
            p.fillRect(tb, QColor(15, 19, 25, 225))
            p.setPen(QColor("#CBD5E1"))
            p.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            p.drawText(tb.adjusted(8, 0, -48, 0), Qt.AlignmentFlag.AlignVCenter, tr("Fallout 76  [Windowed]"))
            for idx, col in enumerate(("#475569", "#475569", "#B91C1C")):
                p.fillRect(QRectF(tb.right() - 16 - idx * 14, tb.top() + 5, 10, 10), QColor(col))
        elif self._state.window_mode == "borderless":
            p.setPen(QPen(QColor("#EBC04B"), 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(vp)
        else:
            p.setPen(QPen(QColor("#38BDF8"), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(vp)

        # Hover preset banner (positioned cleanly below the top compass bar)
        if self._hover_label:
            p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
            fm = p.fontMetrics()
            bw = min(vp.width() - 24, fm.horizontalAdvance(self._hover_label) + 26)
            by = vp.top() + (52 if self._state.window_mode == "windowed" else 34)
            br = QRectF(vp.center().x() - bw / 2.0, by, bw, 22)
            p.setBrush(QColor(11, 13, 16, 236))
            p.setPen(QPen(QColor("#EBC04B"), 1.2))
            p.drawRoundedRect(br, 4, 4)
            p.setPen(QColor("#FEFA8B"))
            p.drawText(br, Qt.AlignmentFlag.AlignCenter, self._hover_label)

        # Aspect / resolution badge (bottom-right, measured accurately via QFontMetrics)
        mode_lbl = {"borderless": tr("Borderless"), "fullscreen": tr("Fullscreen"), "windowed": tr("Windowed")}.get(self._state.window_mode, "")
        res_txt = tr("{res_w}×{res_h} • {mode_lbl} • {aniso}× AF • {fov}° FOV", res_w=self._state.res_w, res_h=self._state.res_h, mode_lbl=mode_lbl, aniso=self._state.aniso, fov=self._state.fov)
        p.setFont(QFont("Consolas", 7, QFont.Weight.DemiBold))
        rw = min(vp.width() - 16, p.fontMetrics().horizontalAdvance(res_txt) + 18)
        rr = QRectF(vp.right() - rw - 8, vp.bottom() - 24, rw, 18)
        p.setBrush(QColor(7, 8, 10, 215))
        p.setPen(QPen(QColor(235, 192, 75, 130), 0.9))
        p.drawRoundedRect(rr, 3, 3)
        p.setPen(QColor("#FEFECA"))
        p.drawText(rr, Qt.AlignmentFlag.AlignCenter, res_txt)

    def _draw_tag(self, p: QPainter, pos: QPointF, text: str, bg: QColor, fg: QColor) -> None:
        p.setFont(QFont("Consolas", 7, QFont.Weight.Bold))
        w = p.fontMetrics().horizontalAdvance(text) + 16
        r = QRectF(pos.x(), pos.y(), w, 19)
        p.setBrush(bg)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(r, 3, 3)
        p.setPen(fg)
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    def _paint_scene(self, p: QPainter, vp: QRectF, st: VisualPreviewState) -> None:
        sky_top, sky_mid, sky_hor, sun_col, ridge_far, ridge_mid, ground_col = self._scene_palette()
        w, h = vp.width(), vp.height()
        x0, y0 = vp.left(), vp.top()
        horizon_y = y0 + h * 0.56
        fov_scale = 95.0 / _clamp(float(st.fov), 70.0, 120.0)
        cx = x0 + w * 0.5

        # 1. Sky gradient
        sky_grad = QLinearGradient(x0, y0, x0, horizon_y)
        sky_grad.setColorAt(0.0, sky_top)
        sky_grad.setColorAt(0.58, sky_mid)
        sky_grad.setColorAt(1.0, sky_hor)
        p.fillRect(QRectF(x0, y0, w, horizon_y - y0 + 2), sky_grad)

        # 2. Sun disc & glow
        sun_x = x0 + w * 0.24
        sun_y = y0 + h * 0.24
        sun_glow = QRadialGradient(QPointF(sun_x, sun_y), w * 0.26)
        sun_glow.setColorAt(0.0, QColor(sun_col.red(), sun_col.green(), sun_col.blue(), 190 if st.volumetric_lighting else 105))
        sun_glow.setColorAt(0.32, QColor(sun_col.red(), sun_col.green(), sun_col.blue(), 75 if st.volumetric_lighting else 25))
        sun_glow.setColorAt(1.0, QColor(sun_col.red(), sun_col.green(), sun_col.blue(), 0))
        p.fillRect(vp, QBrush(sun_glow))
        p.setBrush(sun_col)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(sun_x, sun_y), 13 * fov_scale, 13 * fov_scale)

        # 3. Volumetric godrays
        if st.volumetric_lighting:
            for i in range(4):
                sx = sun_x - 16 + i * 24
                ray = QPolygonF([
                    QPointF(sx, sun_y + 8),
                    QPointF(sx + 26, sun_y + 4),
                    QPointF(sx + 150 + i * 26, horizon_y + h * 0.28),
                    QPointF(sx + 82 + i * 22, horizon_y + h * 0.28),
                ])
                rg = QLinearGradient(sx, sun_y, sx + 110, horizon_y + 50)
                rg.setColorAt(0.0, QColor(sun_col.red(), sun_col.green(), sun_col.blue(), 42))
                rg.setColorAt(1.0, QColor(sun_col.red(), sun_col.green(), sun_col.blue(), 0))
                p.setBrush(rg)
                p.drawPolygon(ray)

        # 3.5. Distinct 2026 Appalachia sky landmarks per scene
        if self._scene == "skyline":
            # Crimson-violet storm clouds + distant lightning accent
            p.setPen(Qt.PenStyle.NoPen)
            for cx_n, cy_n, cw_n, ch_n, alpha in (
                (0.32, 0.16, 0.30, 0.11, 130),
                (0.56, 0.13, 0.34, 0.13, 145),
                (0.76, 0.22, 0.28, 0.10, 120),
            ):
                p.setBrush(QColor(46, 18, 42, alpha))
                p.drawEllipse(QRectF(x0 + w * cx_n, y0 + h * cy_n, w * cw_n, h * ch_n))
            bolt_x = cx + w * 0.20 * fov_scale
            bolt = QPolygonF([
                QPointF(bolt_x, y0 + h * 0.18),
                QPointF(bolt_x - 8, y0 + h * 0.30),
                QPointF(bolt_x + 1, y0 + h * 0.30),
                QPointF(bolt_x - 6, y0 + h * 0.44),
            ])
            p.setPen(QPen(QColor(255, 226, 255, 190), 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolyline(bolt)
        elif self._scene == "nuke":
            # Glowing amber mushroom cloud plume + drifting ember flecks
            plume_x = cx + w * 0.22 * fov_scale
            stem_w = max(14.0, w * 0.042 * fov_scale)
            stem_top = horizon_y - h * 0.32 * fov_scale
            p.setPen(Qt.PenStyle.NoPen)
            stem_g = QLinearGradient(plume_x, stem_top, plume_x, horizon_y)
            stem_g.setColorAt(0.0, QColor(255, 200, 110, 195))
            stem_g.setColorAt(1.0, QColor(120, 46, 20, 165))
            p.setBrush(stem_g)
            p.drawPolygon(QPolygonF([
                QPointF(plume_x - stem_w * 0.55, stem_top),
                QPointF(plume_x + stem_w * 0.55, stem_top),
                QPointF(plume_x + stem_w * 1.15, horizon_y),
                QPointF(plume_x - stem_w * 1.15, horizon_y),
            ]))
            cap_w = max(56.0, w * 0.18 * fov_scale)
            cap_h = max(24.0, h * 0.16 * fov_scale)
            cap_g = QRadialGradient(QPointF(plume_x, stem_top + cap_h * 0.15), cap_w * 0.62)
            cap_g.setColorAt(0.0, QColor(255, 232, 160, 235))
            cap_g.setColorAt(0.55, QColor(235, 110, 32, 205))
            cap_g.setColorAt(1.0, QColor(90, 28, 12, 0))
            p.setBrush(cap_g)
            p.drawEllipse(QRectF(plume_x - cap_w / 2.0, stem_top - cap_h * 0.55, cap_w, cap_h))
            for ei in range(16):
                ex = x0 + ((ei * 73 + 29) % 97) / 97.0 * w
                ey = y0 + h * (0.14 + ((ei * 41) % 39) / 100.0)
                p.setBrush(QColor(255, 196, 86, 150 if ei % 2 == 0 else 95))
                p.drawEllipse(QPointF(ex, ey), 1.6 if ei % 3 else 2.4, 1.6 if ei % 3 else 2.4)

        # 4. Distant Appalachian mountain ridges (scaled dynamically by FOV!)
        def ridge(pts_norm: list[tuple[float, float]], col: QColor) -> None:
            poly = QPolygonF([QPointF(x0, horizon_y + 2)])
            for nx, ny in pts_norm:
                px = cx + (nx - 0.5) * w * fov_scale * 1.18
                py = horizon_y - (ny * h * 0.30 * fov_scale)
                poly.append(QPointF(px, py))
            poly.append(QPointF(x0 + w, horizon_y + 2))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawPolygon(poly)

        ridge([
            (-0.18, 0.28), (0.04, 0.56), (0.18, 0.36), (0.34, 0.72),
            (0.51, 0.44), (0.68, 0.80), (0.85, 0.48), (1.02, 0.62), (1.20, 0.26),
        ], ridge_far)

        # Distant world atmospheric fog band between ridges
        if st.world_fog:
            fg = QLinearGradient(x0, horizon_y - h * 0.24, x0, horizon_y + h * 0.08)
            fg.setColorAt(0.0, QColor(sky_hor.red(), sky_hor.green(), sky_hor.blue(), 0))
            fg.setColorAt(0.6, QColor(sky_hor.red(), sky_hor.green(), sky_hor.blue(), 115))
            fg.setColorAt(1.0, QColor(sky_hor.red(), sky_hor.green(), sky_hor.blue(), 55))
            p.fillRect(QRectF(x0, horizon_y - h * 0.24, w, h * 0.32), fg)

        # Midground ridge + stylized fire lookout tower silhouette (day scene landmark)
        ridge([
            (-0.16, 0.16), (0.08, 0.34), (0.26, 0.22), (0.44, 0.42),
            (0.60, 0.26), (0.76, 0.38), (0.94, 0.24), (1.16, 0.18),
        ], ridge_mid)
        if self._scene == "day":
            lx = cx + (0.44 - 0.5) * w * fov_scale * 1.18
            ly = horizon_y - (0.42 * h * 0.30 * fov_scale)
            th = max(14.0, h * 0.11 * fov_scale)
            tw = max(7.0, 9.0 * fov_scale)
            p.setPen(QPen(QColor("#142426"), 1.5))
            p.drawLine(QPointF(lx - tw * 0.55, ly + 2), QPointF(lx - tw * 0.32, ly - th * 0.68))
            p.drawLine(QPointF(lx + tw * 0.55, ly + 2), QPointF(lx + tw * 0.32, ly - th * 0.68))
            p.drawLine(QPointF(lx - tw * 0.46, ly - th * 0.30), QPointF(lx + tw * 0.46, ly - th * 0.30))
            p.setBrush(QColor("#142426"))
            p.drawRect(QRectF(lx - tw * 0.65, ly - th * 0.90, tw * 1.3, th * 0.26))
            p.drawPolygon(QPolygonF([
                QPointF(lx - tw * 0.88, ly - th * 0.90),
                QPointF(lx + tw * 0.88, ly - th * 0.90),
                QPointF(lx, ly - th * 1.14),
            ]))
            # Tiny warm beacon light inside lookout cab
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#FDE68A"))
            p.drawRect(QRectF(lx - 1.5, ly - th * 0.80, 3.0, 2.2))

        # 5. Ground plane with perspective road lines sharpening with Anisotropic Filtering
        g_grad = QLinearGradient(x0, horizon_y, x0, y0 + h)
        g_grad.setColorAt(0.0, ridge_mid.lighter(115))
        g_grad.setColorAt(1.0, ground_col.darker(130))
        p.fillRect(QRectF(x0, horizon_y, w, y0 + h - horizon_y), g_grad)

        af_alpha = int(42 + (st.aniso / 16.0) * 140)
        af_pen = QPen(QColor(220, 224, 210, af_alpha), 1.0 if st.aniso >= 8 else 1.5)
        p.setPen(af_pen)
        for lane in (-0.42, -0.18, 0.18, 0.42):
            bx = cx + lane * w * 1.15
            tx = cx + lane * w * 0.16 * fov_scale
            p.drawLine(QPointF(tx, horizon_y + 4), QPointF(bx, y0 + h))
        for step in (0.14, 0.28, 0.48, 0.72):
            ly = horizon_y + (y0 + h - horizon_y) * step
            p.setPen(QPen(QColor(220, 224, 210, int(af_alpha * (0.45 + 0.55 * step))), 1.0))
            p.drawLine(QPointF(x0, ly), QPointF(x0 + w, ly))

        # 6. Cast shadows (respond visibly to Low / Balanced / High / Ultra!)
        sh_specs = {
            "low": (0.45, 70, 0.35),
            "balanced": (0.85, 115, 0.65),
            "high": (1.15, 150, 0.85),
            "ultra": (1.45, 185, 1.00),
        }
        sh_len, sh_alpha, sh_reach = sh_specs.get(st.shadow_quality, (0.85, 115, 0.65))
        tree_positions = [0.14, 0.28, 0.41, 0.63]
        for tx_n in tree_positions:
            tx = cx + (tx_n - 0.5) * w * fov_scale * 1.05
            base_y = horizon_y + h * 0.12
            tree_h = h * 0.22 * fov_scale
            # Cast shadow ellipse angled away from sun
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, sh_alpha))
            sh_w = tree_h * 0.88 * sh_len
            sh_h = max(6.0, 12.0 * sh_reach)
            sh_poly = QPolygonF([
                QPointF(tx - 4, base_y - 1),
                QPointF(tx + 5, base_y + 2),
                QPointF(tx + sh_w, base_y + sh_h + 10),
                QPointF(tx + sh_w * 0.72, base_y + sh_h + 18),
            ])
            p.drawPolygon(sh_poly)
            # Pine silhouette
            p.setBrush(QColor("#111F1B") if self._scene == "day" else QColor("#171215"))
            p.drawRect(QRectF(tx - 2.5, base_y - tree_h * 0.3, 5, tree_h * 0.32))
            for tier in range(3):
                ty = base_y - tree_h * (0.28 + tier * 0.24)
                tw = (19 - tier * 4) * fov_scale
                p.drawPolygon(QPolygonF([
                    QPointF(tx, ty - tree_h * 0.34),
                    QPointF(tx + tw, ty),
                    QPointF(tx - tw, ty),
                ]))

        # Glowing loot bag on the ground — clearly revealed when grass_enabled=False!
        bag_x = cx - w * 0.08
        bag_y = horizon_y + h * 0.26
        p.setBrush(QColor("#EBC04B"))
        p.setPen(QPen(QColor("#0B0D10"), 1.2))
        p.drawRoundedRect(QRectF(bag_x - 8, bag_y - 11, 16, 13), 4, 4)
        p.setBrush(QColor("#78350F"))
        p.drawEllipse(QPointF(bag_x, bag_y - 12), 4.5, 2.5)

        # 7. Procedural grass tufts (cover lower field & partially obscure loot bag when ON!)
        if st.grass_enabled:
            p.setPen(QPen(QColor("#3E5B33") if self._scene == "day" else QColor("#4A3A28"), 2.0))
            for gx_i in range(60):
                gx = x0 + (gx_i / 59.0) * w
                gy = horizon_y + h * (0.19 + 0.22 * ((gx_i * 37) % 11) / 11.0)
                gh = 14 + (gx_i * 13) % 13
                lean = math.sin(gx_i * 1.1) * 5.0
                p.drawLine(QPointF(gx, gy), QPointF(gx + lean, gy - gh))
                p.drawLine(QPointF(gx + 3, gy), QPointF(gx + 3 - lean * 0.7, gy - gh * 0.85))

        # 8. Depth of Field distant haze blur
        if st.dof_enabled:
            dof_g = QLinearGradient(x0, y0, x0, horizon_y + h * 0.05)
            dof_g.setColorAt(0.0, QColor(200, 215, 225, 36))
            dof_g.setColorAt(0.7, QColor(210, 220, 228, 72))
            dof_g.setColorAt(1.0, QColor(210, 220, 228, 0))
            p.fillRect(QRectF(x0, y0, w, horizon_y + h * 0.05 - y0), dof_g)

        # 9. Motion Blur edge streaks
        if st.motion_blur:
            p.setPen(QPen(QColor(255, 255, 255, 42), 2.0))
            for bi in range(7):
                by = y0 + h * (0.18 + bi * 0.10)
                p.drawLine(QPointF(x0, by), QPointF(x0 + w * 0.13, by))
                p.drawLine(QPointF(x0 + w * 0.87, by), QPointF(x0 + w, by))

        # 10. Lens flare rings
        if st.lens_flare:
            dx = cx - sun_x
            dy = (y0 + h * 0.50) - sun_y
            for mult, rad, alpha in ((0.45, 9, 75), (0.85, 16, 48), (1.35, 7, 65), (1.75, 24, 34)):
                fx = sun_x + dx * mult
                fy = sun_y + dy * mult
                p.setBrush(QColor(sun_col.red(), sun_col.green(), sun_col.blue(), alpha))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QPointF(fx, fy), rad, rad)

        # 11. Blood splatter droplets
        if st.blood_splatter:
            for bx_n, by_n, br in ((0.06, 0.18, 9), (0.12, 0.12, 5), (0.91, 0.22, 11), (0.86, 0.31, 6), (0.16, 0.78, 8)):
                p.setBrush(QColor(185, 22, 22, 130))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QPointF(x0 + w * bx_n, y0 + h * by_n), br, br * 1.15)

        # 12. Power Armor Dashboard vs Clean Minimalist HUD
        pip_fg = self._pip_color(st, 235)
        pip_dim = self._pip_color(st, 115)
        hud_y_top = y0 + (26 if st.window_mode == "windowed" else 10)

        # Compass bar (top center) with Fallout-style POI ticks tinted pipboy_rgb
        p.setFont(QFont("Consolas", 7, QFont.Weight.Bold))
        comp_txt = tr("W  •  NW  •  N  •  NE  •  E")
        comp_w = max(210.0, p.fontMetrics().horizontalAdvance(comp_txt) + 38)
        comp_r = QRectF(cx - comp_w / 2.0, hud_y_top, comp_w, 20)
        p.setBrush(QColor(0, 0, 0, 125))
        p.setPen(QPen(pip_dim, 1.0))
        p.drawRoundedRect(comp_r, 2, 2)
        p.setPen(pip_fg)
        p.drawText(comp_r.adjusted(0, 0, 0, -5), Qt.AlignmentFlag.AlignCenter, comp_txt)
        # Tiny POI markers along the lower edge below the compass labels
        p.setBrush(pip_fg)
        p.setPen(Qt.PenStyle.NoPen)
        for frac, shape in ((0.16, "sq"), (0.37, "dia"), (0.64, "tri"), (0.85, "sq")):
            mx = comp_r.left() + comp_r.width() * frac
            my = comp_r.bottom() - 3.5
            if shape == "dia":
                p.drawPolygon(QPolygonF([QPointF(mx, my - 2.3), QPointF(mx + 2.3, my), QPointF(mx, my + 2.3), QPointF(mx - 2.3, my)]))
            elif shape == "tri":
                p.drawPolygon(QPolygonF([QPointF(mx, my - 2.3), QPointF(mx + 2.3, my + 1.6), QPointF(mx - 2.3, my + 1.6)]))
            else:
                p.drawRect(QRectF(mx - 1.8, my - 1.8, 3.6, 3.6))

        # Reticle (center): crisp RAW dot/crosshair vs soft double-ring ACCEL reticle
        ret_y = y0 + h * 0.50
        if st.raw_mouse:
            p.setPen(QPen(QColor(255, 255, 255, 225), 1.3))
            p.drawLine(QPointF(cx - 7, ret_y), QPointF(cx - 2.5, ret_y))
            p.drawLine(QPointF(cx + 2.5, ret_y), QPointF(cx + 7, ret_y))
            p.drawLine(QPointF(cx, ret_y - 7), QPointF(cx, ret_y - 2.5))
            p.drawLine(QPointF(cx, ret_y + 2.5), QPointF(cx, ret_y + 7))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 240))
            p.drawEllipse(QPointF(cx, ret_y), 1.2, 1.2)
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255, 90), 2.4))
            p.drawEllipse(QPointF(cx, ret_y), 11.5, 11.5)
            p.setPen(QPen(QColor(255, 255, 255, 160), 1.1))
            p.drawEllipse(QPointF(cx, ret_y), 7.5, 7.5)
            p.drawLine(QPointF(cx - 10, ret_y), QPointF(cx - 4.5, ret_y))
            p.drawLine(QPointF(cx + 4.5, ret_y), QPointF(cx + 10, ret_y))
            p.drawLine(QPointF(cx, ret_y - 10), QPointF(cx, ret_y - 4.5))
            p.drawLine(QPointF(cx, ret_y + 4.5), QPointF(cx, ret_y + 10))

        # Bottom-left HP bar & bottom-right AP bar (cleanly above resolution pill!)
        if st.pa_hud:
            pa_path = QPainterPath()
            pa_path.moveTo(x0, y0 + h)
            pa_path.lineTo(x0, y0 + h * 0.72)
            pa_path.quadTo(cx, y0 + h * 0.90, x0 + w, y0 + h * 0.72)
            pa_path.lineTo(x0 + w, y0 + h)
            pa_path.closeSubpath()
            p.fillPath(pa_path, QColor(42, 32, 16, 172))
            p.setPen(QPen(QColor("#F59E0B"), 2.0))
            p.drawArc(QRectF(x0 - 20, y0 + h * 0.72, w + 40, h * 0.34), 195 * 16, 150 * 16)
            p.setPen(QColor("#FDE68A"))
            p.setFont(QFont("Consolas", 7, QFont.Weight.Bold))
            p.drawText(QRectF(x0 + 18, y0 + h - 32, 86, 14), Qt.AlignmentFlag.AlignLeft, tr("PA HP 100%"))
            p.fillRect(QRectF(x0 + 18, y0 + h - 18, 92, 6), QColor(0, 0, 0, 160))
            p.fillRect(QRectF(x0 + 19, y0 + h - 17, 90, 4), QColor("#F59E0B"))
            p.drawText(QRectF(x0 + w - 156, y0 + h - 39, 44, 14), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, tr("AP"))
            p.fillRect(QRectF(x0 + w - 106, y0 + h - 35, 92, 6), QColor(0, 0, 0, 160))
            p.fillRect(QRectF(x0 + w - 105, y0 + h - 34, 74, 4), QColor("#F59E0B"))
        else:
            # Clean standard HP (bottom-left) & AP (bottom-right above resolution pill)
            p.fillRect(QRectF(x0 + 14, y0 + h - 22, 92, 6), QColor(0, 0, 0, 150))
            p.fillRect(QRectF(x0 + 15, y0 + h - 21, 78, 4), pip_fg)
            p.setPen(pip_fg)
            p.setFont(QFont("Consolas", 7, QFont.Weight.Bold))
            p.drawText(QPointF(x0 + 14, y0 + h - 26), tr("HP"))
            p.drawText(QRectF(x0 + w - 134, y0 + h - 39, 24, 14), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, tr("AP"))
            p.fillRect(QRectF(x0 + w - 106, y0 + h - 35, 92, 6), QColor(0, 0, 0, 150))
            p.fillRect(QRectF(x0 + w - 105, y0 + h - 34, 72, 4), pip_fg)

        # 13. Live Pip-Boy / Quick-Boy overlay (reflects RGB + hex, Quick-Boy, Scanlines & Flicker!)
        p.setFont(QFont("Consolas", 7, QFont.Weight.Bold))
        pb_header = tr("STAT  INV  DATA  MAP  PETS")
        pb_hex = self._pip_hex(st)
        min_row_w = p.fontMetrics().horizontalAdvance(tr("TINT  {pb_hex}", pb_hex=pb_hex)) + 28
        pw = min(max(210.0, p.fontMetrics().horizontalAdvance(pb_header) + 26, min_row_w), w * 0.44)
        ph = min(110.0, h * 0.44)
        pr = QRectF(x0 + w - pw - 14, y0 + h - ph - 52, pw, ph)
        if st.quickboy:
            p.setBrush(QColor(8, 12, 10, 145))
            p.setPen(QPen(pip_fg, 1.3))
            p.drawRoundedRect(pr, 4, 4)
        else:
            # Classic chunky wrist bezel
            bezel = pr.adjusted(-6, -10, 6, 8)
            p.setBrush(QColor("#1F242B"))
            p.setPen(QPen(QColor("#475569"), 1.8))
            p.drawRoundedRect(bezel, 9, 9)
            p.setBrush(QColor(6, 12, 8, 232))
            p.setPen(QPen(pip_dim, 1.2))
            p.drawRoundedRect(pr, 4, 4)

        p.setPen(pip_fg)
        p.setFont(QFont("Consolas", 7, QFont.Weight.Bold))
        p.drawText(QRectF(pr.left() + 6, pr.top() + 3, pr.width() - 12, 16), Qt.AlignmentFlag.AlignCenter, pb_header)
        p.setPen(QPen(pip_dim, 1.0))
        p.drawLine(QPointF(pr.left() + 6, pr.top() + 20), QPointF(pr.right() - 6, pr.top() + 20))
        p.setPen(pip_fg)
        p.setFont(QFont("Consolas", 7))
        rows = [
            tr("MODE  ") + (tr("QUICK-BOY") if st.quickboy else tr("WRIST PIP")),
            tr("FOV   {fov}°", fov=st.fov),
            tr("SHDW  {upper}", upper=tr(st.shadow_quality.title()).upper()),
            tr("AIM   ") + (tr("RAW") if st.raw_mouse else tr("ACCEL")),
            tr("TINT  {pb_hex}", pb_hex=pb_hex),
        ]
        row_step = max(13.0, min(16.0, (pr.height() - 32.0) / max(1, len(rows))))
        for idx, line in enumerate(rows):
            p.drawText(QPointF(pr.left() + 10, pr.top() + 35 + idx * row_step), line)

        if st.pipboy_scanlines:
            p.setPen(QPen(QColor(0, 0, 0, 95), 1.0))
            sy = pr.top() + 2
            while sy < pr.bottom() - 2:
                p.drawLine(QPointF(pr.left() + 2, sy), QPointF(pr.right() - 2, sy))
                sy += 3.0

        if st.pipboy_flicker:
            p.fillRect(QRectF(pr.left() + 2, pr.top() + pr.height() * 0.42, pr.width() - 4, 4), self._pip_color(st, 55))
            p.fillRect(QRectF(pr.left() + 2, pr.top() + pr.height() * 0.74, pr.width() - 4, 2), QColor(255, 255, 255, 42))
