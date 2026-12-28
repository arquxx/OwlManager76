"""Cute floating, translucent, always-on-top, resizable E2E encrypted Owl Chat in-game overlay."""

from __future__ import annotations

import ctypes
import html
import sys
import time
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizeGrip,
    QSlider,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import chat_client as cc
from .i18n import tr
from .system_tools import run_async, safe_open_url
from .theme import ThemePalette

# Win32 constants for click-through ghost overlay and edge-triggered hotkeys
_GWL_EXSTYLE = -20
_WS_EX_LAYERED = 0x00080000
_WS_EX_TRANSPARENT = 0x00000020
_VK_CONTROL = 0x11
_VK_SHIFT = 0x10
_VK_T = 0x54
_VK_O = 0x4F
_POLL_IDLE_MS = 4500
_POLL_INGAME_MS = 2000
_AUTO_FADE_DELAY_SEC = 12.0


def _win32_set_click_through(hwnd: int, enabled: bool) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        get_style = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_style = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        style = get_style(hwnd, _GWL_EXSTYLE)
        if enabled:
            new_style = style | _WS_EX_LAYERED | _WS_EX_TRANSPARENT
        else:
            new_style = style & ~_WS_EX_TRANSPARENT
        set_style(hwnd, _GWL_EXSTYLE, new_style)
    except Exception:
        pass


class FloatingChatWidget(QWidget):
    """Frameless rounded floating overlay for encrypted Fallout 76 in-game chat."""

    def __init__(
        self,
        *,
        endpoint: str = "https://f76.online",
        room: str = "appalachia",
        passphrase: str = "",
        nickname: str = "",
        opacity: int = 92,
        auto_show_in_game: bool = True,
        auto_fade: bool = False,
        ini_path: Path | None = None,
        on_settings_changed: Callable[[str, str, str, str, int], None] | None = None,
        on_in_game_changed: Callable[[bool, bool], None] | None = None,
    ) -> None:
        super().__init__(None)
        self._on_settings_changed = on_settings_changed
        self._on_in_game_changed = on_in_game_changed
        self._ini_path = ini_path
        self.client = cc.ChatClient(endpoint=endpoint, room=room, passphrase=passphrase, nickname=nickname)
        self._auth_cfg = cc.Auth0Config()
        self._messages: list[cc.ChatMessage] = []
        self._seen_ids: set[int] = set()
        self._last_id = 0
        self._polling = False
        self._collapsed = False
        self._click_through = False
        self._in_game = False
        self._auto_show_in_game = bool(auto_show_in_game)
        self._auto_fade = bool(auto_fade)
        self._last_activity = time.monotonic()
        self._hk_toggle_down = False
        self._hk_vis_down = False
        self._drag_offset: QPoint | None = None
        self._opacity = max(45, min(100, int(opacity)))
        self._accent = "#6EE7B7"
        self._bg_rgb = "22, 27, 34"
        self._fg = "#F3F4F6"
        self._border_rgb = "110, 231, 183"

        self.setWindowTitle(tr("Owl Chat"))
        self.setWindowFlags(
            Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(380, 500)
        self.setMinimumSize(280, 62)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        self.card = QFrame()
        self.card.setObjectName("owlChatCard")
        outer.addWidget(self.card)

        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        # Cute draggable header pill
        self.hdr = QWidget()
        hl = QHBoxLayout(self.hdr)
        hl.setContentsMargins(2, 0, 2, 0)
        hl.setSpacing(5)

        self.lbl_dot = QLabel("●")
        self.lbl_dot.setToolTip(tr("Connection status"))
        hl.addWidget(self.lbl_dot)

        self.lbl_title = QLabel(f"🦉 {tr('Owl Chat')}")
        self.lbl_title.setStyleSheet("font-weight: 700; font-size: 10.5pt;")
        hl.addWidget(self.lbl_title)

        self.lbl_room = QLabel(f"#{self.client.room}")
        self.lbl_room.setStyleSheet(
            "font-size: 8.5pt; padding: 1px 6px; border-radius: 8px; background: rgba(255,255,255,0.12);"
        )
        hl.addWidget(self.lbl_room)

        self.lbl_lock = QLabel("🔒 E2E")
        self.lbl_lock.setToolTip(tr("End-to-end encrypted with PBKDF2 + SHA256-CTR + HMAC-SHA256"))
        self.lbl_lock.setStyleSheet("font-size: 8pt; opacity: 0.85;")
        hl.addWidget(self.lbl_lock)
        hl.addStretch(1)

        self.btn_ghost = QPushButton("👻")
        self.btn_ghost.setCheckable(True)
        self.btn_ghost.setFixedSize(24, 24)
        self.btn_ghost.setToolTip(tr("Click-through ghost mode for in-game overlay (Ctrl+Shift+T)"))
        self.btn_ghost.clicked.connect(lambda chk: self.set_click_through(chk))
        hl.addWidget(self.btn_ghost)

        self.btn_gear = QPushButton("⚙")
        self.btn_gear.setFixedSize(24, 24)
        self.btn_gear.setToolTip(tr("Chat settings (nickname, room, passphrase, in-game, Auth0)"))
        self.btn_gear.clicked.connect(self._toggle_drawer)
        hl.addWidget(self.btn_gear)

        self.btn_fold = QPushButton("—")
        self.btn_fold.setFixedSize(24, 24)
        self.btn_fold.setToolTip(tr("Collapse / expand"))
        self.btn_fold.clicked.connect(self._toggle_collapse)
        hl.addWidget(self.btn_fold)

        self.btn_hide = QPushButton("✕")
        self.btn_hide.setFixedSize(24, 24)
        self.btn_hide.setToolTip(tr("Hide chat widget (Ctrl+Shift+O)"))
        self.btn_hide.clicked.connect(self.hide)
        hl.addWidget(self.btn_hide)
        lay.addWidget(self.hdr)

        # Collapsible body
        self.body_widget = QWidget()
        bl = QVBoxLayout(self.body_widget)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(6)

        # Opacity slider row
        op_row = QHBoxLayout()
        op_row.setContentsMargins(2, 0, 2, 0)
        op_row.addWidget(QLabel(tr("Opacity")))
        self.sld_opacity = QSlider(Qt.Orientation.Horizontal)
        self.sld_opacity.setRange(45, 100)
        self.sld_opacity.setValue(self._opacity)
        self.sld_opacity.valueChanged.connect(self._on_opacity_changed)
        op_row.addWidget(self.sld_opacity, 1)
        self.lbl_nick_badge = QLabel(self.client.nickname)
        self.lbl_nick_badge.setStyleSheet("font-size: 8.5pt; opacity: 0.8;")
        op_row.addWidget(self.lbl_nick_badge)
        bl.addLayout(op_row)

        # Settings drawer (hidden by default)
        self.drawer = QFrame()
        self.drawer.setVisible(False)
        dl = QVBoxLayout(self.drawer)
        dl.setContentsMargins(8, 6, 8, 6)
        dl.setSpacing(5)
        self.ed_nick = QLineEdit(self.client.nickname)
        self.ed_nick.setPlaceholderText(tr("F76 nickname"))
        self.ed_room = QLineEdit(self.client.room)
        self.ed_room.setPlaceholderText(tr("Room (e.g. appalachia)"))
        self.ed_pass = QLineEdit(passphrase)
        self.ed_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_pass.setPlaceholderText(tr("Room passphrase (blank = public lobby)"))
        self.ed_ep = QLineEdit(self.client.endpoint)
        self.ed_ep.setPlaceholderText("https://f76.online")
        for lbl_txt, widget in (
            (tr("Nick:"), self.ed_nick),
            (tr("Room:"), self.ed_room),
            (tr("Key:"), self.ed_pass),
            (tr("Server:"), self.ed_ep),
        ):
            rw = QHBoxLayout()
            lb = QLabel(lbl_txt)
            lb.setFixedWidth(48)
            rw.addWidget(lb)
            rw.addWidget(widget, 1)
            dl.addLayout(rw)

        self.chk_auto_show = QCheckBox(tr("Auto-show when Fallout 76 starts"))
        self.chk_auto_show.setChecked(self._auto_show_in_game)
        self.chk_auto_show.toggled.connect(self._on_ingame_toggles_changed)
        dl.addWidget(self.chk_auto_show)

        self.chk_auto_fade = QCheckBox(tr("Auto-fade when idle in ghost mode"))
        self.chk_auto_fade.setChecked(self._auto_fade)
        self.chk_auto_fade.toggled.connect(self._on_ingame_toggles_changed)
        dl.addWidget(self.chk_auto_fade)

        self.btn_borderless = QPushButton(tr("Switch F76 to Borderless Windowed"))
        self.btn_borderless.setVisible(False)
        self.btn_borderless.clicked.connect(self._switch_borderless)
        dl.addWidget(self.btn_borderless)

        self.btn_auth = QPushButton(tr("Sign in with Auth0"))
        self.btn_auth.setVisible(False)
        self.btn_auth.clicked.connect(self._handle_auth_click)
        dl.addWidget(self.btn_auth)

        b_save_cfg = QPushButton(tr("Apply Chat Settings"))
        b_save_cfg.clicked.connect(self._apply_drawer_settings)
        dl.addWidget(b_save_cfg)
        bl.addWidget(self.drawer)

        # Message feed
        self.feed = QTextBrowser()
        self.feed.setOpenExternalLinks(False)
        self.feed.setOpenLinks(False)
        self.feed.anchorClicked.connect(lambda url: safe_open_url(url.toString()))
        self.feed.setStyleSheet(
            "background: rgba(0,0,0,0.22); border: 1px solid rgba(255,255,255,0.10); border-radius: 10px; padding: 6px;"
        )
        bl.addWidget(self.feed, 1)

        self.lbl_chat_status = QLabel(tr("Ready — encrypted lobby #{room} • Ctrl+Shift+T ghost", room=self.client.room))
        self.lbl_chat_status.setStyleSheet("font-size: 8pt; opacity: 0.78;")
        bl.addWidget(self.lbl_chat_status)

        # Input row + emoji button + resize grip
        inp_row = QHBoxLayout()
        inp_row.setSpacing(5)
        self.btn_emoji = QPushButton("😊")
        self.btn_emoji.setFixedSize(30, 30)
        self.btn_emoji.setToolTip(tr("Insert emoji"))
        self.btn_emoji.clicked.connect(self._open_emoji_menu)
        inp_row.addWidget(self.btn_emoji)

        self.txt_msg = QLineEdit()
        self.txt_msg.setPlaceholderText(tr("Message #{room} (**bold**, :owl:)...", room=self.client.room))
        self.txt_msg.returnPressed.connect(self._send)
        inp_row.addWidget(self.txt_msg, 1)

        self.btn_send = QPushButton(tr("Send"))
        self.btn_send.clicked.connect(self._send)
        inp_row.addWidget(self.btn_send)
        inp_row.addWidget(QSizeGrip(self), 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        bl.addLayout(inp_row)

        lay.addWidget(self.body_widget, 1)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(_POLL_IDLE_MS)
        self._poll_timer.timeout.connect(self._poll_messages)

        self._hotkey_timer = QTimer(self)
        self._hotkey_timer.setInterval(80)
        self._hotkey_timer.timeout.connect(self._check_hotkeys)
        if sys.platform == "win32":
            self._hotkey_timer.start()

        self._fade_timer = QTimer(self)
        self._fade_timer.setInterval(1000)
        self._fade_timer.timeout.connect(self._tick_auto_fade)
        self._fade_timer.start()

        self._apply_card_style()
        self._set_dot("#9CA3AF")
        self._refresh_borderless_button()
        self._render_messages()
        self._load_auth_config()

    def set_ini_path(self, ini_path: Path | None) -> None:
        self._ini_path = ini_path
        self._refresh_borderless_button()

    def is_click_through(self) -> bool:
        return self._click_through

    def set_in_game_mode(self, active: bool) -> None:
        self._in_game = bool(active)
        self._poll_timer.setInterval(_POLL_INGAME_MS if self._in_game else _POLL_IDLE_MS)
        if self._in_game:
            self._refresh_borderless_button()
            self.lbl_chat_status.setText(tr("In-game overlay active • Ctrl+Shift+T ghost"))

    def set_click_through(self, enabled: bool) -> None:
        self._click_through = bool(enabled)
        self.btn_ghost.setChecked(self._click_through)
        self._last_activity = time.monotonic()
        self.setWindowOpacity(1.0)
        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowTransparentForInput, self._click_through)
        if was_visible:
            self.show()
            if not self._click_through:
                self.raise_()
                self.activateWindow()
                self.txt_msg.setFocus()
        _win32_set_click_through(int(self.winId()), self._click_through)
        if self._click_through:
            self.lbl_chat_status.setText(tr("Ghost mode ON — clicks pass to game (Ctrl+Shift+T)"))
        else:
            self.lbl_chat_status.setText(tr("Interactive • #{room} (Ctrl+Shift+T ghost)", room=self.client.room))

    def _tick_auto_fade(self) -> None:
        if not self.isVisible():
            return
        if self._auto_fade and self._click_through and (time.monotonic() - self._last_activity) >= _AUTO_FADE_DELAY_SEC:
            self.setWindowOpacity(0.35)
        else:
            self.setWindowOpacity(1.0)

    def _check_hotkeys(self) -> None:
        if sys.platform != "win32":
            return
        try:
            u32 = ctypes.windll.user32
            ctrl = bool(u32.GetAsyncKeyState(_VK_CONTROL) & 0x8000)
            shift = bool(u32.GetAsyncKeyState(_VK_SHIFT) & 0x8000)
            t_down = bool(u32.GetAsyncKeyState(_VK_T) & 0x8000)
            o_down = bool(u32.GetAsyncKeyState(_VK_O) & 0x8000)
        except Exception:
            return
        t_combo = ctrl and shift and t_down
        o_combo = ctrl and shift and o_down
        if t_combo and not self._hk_toggle_down:
            if not self.isVisible():
                self.show()
            self.set_click_through(not self._click_through)
        if o_combo and not self._hk_vis_down:
            if self.isVisible():
                self.hide()
            else:
                self.show()
                self.raise_()
        self._hk_toggle_down = t_combo
        self._hk_vis_down = o_combo

    def _on_ingame_toggles_changed(self) -> None:
        self._auto_show_in_game = self.chk_auto_show.isChecked()
        self._auto_fade = self.chk_auto_fade.isChecked()
        if not self._auto_fade:
            self.setWindowOpacity(1.0)
        if self._on_in_game_changed is not None:
            self._on_in_game_changed(self._auto_show_in_game, self._auto_fade)

    def _refresh_borderless_button(self) -> None:
        ok, prefs = cc.check_game_borderless_windowed(self._ini_path)
        self.btn_borderless.setVisible((not ok) and (prefs is not None))

    def _switch_borderless(self) -> None:
        if self._ini_path is None:
            return
        try:
            backup = cc.enable_game_borderless_windowed(self._ini_path)
            self.btn_borderless.setVisible(False)
            QMessageBox.information(
                self,
                tr("Borderless Windowed Enabled"),
                tr("Updated Fallout76Prefs.ini to Borderless Windowed.\nBackup saved to:\n{path}", path=str(backup)),
            )
        except cc.ChatError as exc:
            QMessageBox.warning(self, tr("Borderless Windowed"), str(exc))

    def _load_auth_config(self) -> None:
        client = self.client

        def _done(cfg: cc.Auth0Config) -> None:
            self._auth_cfg = cfg
            self.btn_auth.setVisible(cfg.enabled)
            self._update_auth_button_text()

        run_async(client.fetch_auth_config, _done, on_err=lambda _e: None)

    def _update_auth_button_text(self) -> None:
        if self.client.access_token:
            self.btn_auth.setText(tr("Sign out (Auth0 ✓)"))
        else:
            self.btn_auth.setText(tr("Sign in with Auth0"))

    def _handle_auth_click(self) -> None:
        if self.client.access_token:
            self.client.set_access_token("")
            self._update_auth_button_text()
            self.lbl_chat_status.setText(tr("Signed out of Auth0."))
            return
        cfg = self._auth_cfg
        if not cfg.enabled:
            return
        self.btn_auth.setEnabled(False)
        self.lbl_chat_status.setText(tr("Waiting for Auth0 sign-in in browser..."))

        def _ok(token: str) -> None:
            self.btn_auth.setEnabled(True)
            self.client.set_access_token(token)
            self._update_auth_button_text()
            self.lbl_chat_status.setText(tr("Signed in with Auth0 — messages show ✓ Verified."))

        def _err(exc: Exception) -> None:
            self.btn_auth.setEnabled(True)
            self.lbl_chat_status.setText(str(exc)[:90])

        run_async(lambda: cc.login_auth0_pkce_loopback(cfg), _ok, on_err=_err)

    def set_palette(self, pal: ThemePalette) -> None:
        self._accent = pal.accent
        self._fg = pal.fg
        if pal.is_dark:
            self._bg_rgb = "20, 24, 32"
            self._border_rgb = "110, 231, 183"
        else:
            self._bg_rgb = "248, 250, 252"
            self._border_rgb = "16, 185, 129"
        self._apply_card_style()
        self._render_messages()

    def _apply_card_style(self) -> None:
        alpha = round(self._opacity / 100.0, 2)
        self.card.setStyleSheet(
            f"#owlChatCard {{ background-color: rgba({self._bg_rgb}, {alpha}); "
            f"border: 1px solid rgba({self._border_rgb}, 0.55); border-radius: 16px; color: {self._fg}; }}"
            f"QLabel {{ color: {self._fg}; background: transparent; }}"
            f"QCheckBox {{ color: {self._fg}; font-size: 8.5pt; }}"
            f"QPushButton {{ border-radius: 8px; padding: 3px 7px; background: rgba(255,255,255,0.10); color: {self._fg}; border: 1px solid rgba(255,255,255,0.14); }}"
            f"QPushButton:hover {{ background: rgba(255,255,255,0.20); }}"
            f"QPushButton:checked {{ background: rgba(110,231,183,0.35); border-color: rgba(110,231,183,0.8); }}"
            f"QLineEdit {{ border-radius: 8px; padding: 5px 8px; background: rgba(0,0,0,0.28); color: {self._fg}; border: 1px solid rgba(255,255,255,0.18); }}"
        )

    def _set_dot(self, color: str) -> None:
        self.lbl_dot.setStyleSheet(f"color: {color}; font-size: 10pt;")

    def _on_opacity_changed(self, value: int) -> None:
        self._opacity = max(45, min(100, int(value)))
        self._apply_card_style()
        if self._on_settings_changed:
            self._on_settings_changed(
                self.client.nickname, self.client.room, self.ed_pass.text().strip(), self.client.endpoint, self._opacity
            )

    def _toggle_drawer(self) -> None:
        self.drawer.setVisible(not self.drawer.isVisible())
        if self.drawer.isVisible():
            self._refresh_borderless_button()

    def _toggle_collapse(self) -> None:
        self._collapsed = not self._collapsed
        self.body_widget.setVisible(not self._collapsed)
        if self._collapsed:
            self._saved_height = self.height()
            self.resize(self.width(), 58)
            self.btn_fold.setText("▢")
        else:
            self.resize(self.width(), getattr(self, "_saved_height", 500))
            self.btn_fold.setText("—")

    def _open_emoji_menu(self) -> None:
        menu = QMenu(self)
        for code, glyph in list(cc.EMOJI_MAP.items())[:24]:
            act = menu.addAction(f"{glyph}  {code}")
            act.triggered.connect(lambda _c=False, s=code: self.txt_msg.insert(f" {s} "))
        menu.exec(self.btn_emoji.mapToGlobal(QPoint(0, -menu.sizeHint().height())))

    def _apply_drawer_settings(self) -> None:
        nick = self.ed_nick.text().strip()
        room = self.ed_room.text().strip()
        pw = self.ed_pass.text().strip()
        ep = self.ed_ep.text().strip() or "https://f76.online"
        self.client.update_settings(ep, room, pw, nick)
        self.ed_nick.setText(self.client.nickname)
        self.ed_room.setText(self.client.room)
        self.lbl_room.setText(f"#{self.client.room}")
        self.lbl_nick_badge.setText(self.client.nickname)
        self.txt_msg.setPlaceholderText(tr("Message #{room} (**bold**, :owl:)...", room=self.client.room))
        self._messages.clear()
        self._seen_ids.clear()
        self._last_id = 0
        self.drawer.setVisible(False)
        self._render_messages()
        self._load_auth_config()
        if self._on_settings_changed:
            self._on_settings_changed(self.client.nickname, self.client.room, pw, self.client.endpoint, self._opacity)
        self._poll_messages()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._last_activity = time.monotonic()
        self._poll_timer.start()
        self._poll_messages()
        if self._click_through:
            _win32_set_click_through(int(self.winId()), True)

    def hideEvent(self, event) -> None:
        self._poll_timer.stop()
        super().hideEvent(event)

    def shutdown(self) -> None:
        self._poll_timer.stop()
        self._hotkey_timer.stop()
        self._fade_timer.stop()
        self.hide()

    # Dragging the frameless window via header area
    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._last_activity = time.monotonic()
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 46:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    # Async network ops
    def _poll_messages(self) -> None:
        if self._polling or not self.isVisible():
            return
        self._polling = True
        after = self._last_id
        client = self.client

        def _work() -> list[cc.ChatMessage]:
            return client.fetch_messages(after_id=after, limit=50)

        def _done(msgs: list[cc.ChatMessage]) -> None:
            self._polling = False
            self._set_dot("#34D399")
            added = False
            for m in msgs:
                if m.id not in self._seen_ids:
                    self._seen_ids.add(m.id)
                    self._messages.append(m)
                    self._last_id = max(self._last_id, m.id)
                    added = True
            if len(self._messages) > 200:
                self._messages = self._messages[-200:]
            if added:
                self._last_activity = time.monotonic()
                self.setWindowOpacity(1.0)
            if added or not self._messages:
                self._render_messages()
            if not self._click_through:
                self.lbl_chat_status.setText(
                    tr("Connected • #{room} • {count} msgs", room=self.client.room, count=len(self._messages))
                )

        def _err(exc: Exception) -> None:
            self._polling = False
            self._set_dot("#F87171")
            self.lbl_chat_status.setText(str(exc)[:80])

        run_async(_work, _done, on_err=_err)

    def _send(self) -> None:
        text = self.txt_msg.text().strip()
        if not text:
            return
        self._last_activity = time.monotonic()
        self.txt_msg.clear()
        self.btn_send.setEnabled(False)
        client = self.client

        def _work() -> cc.ChatMessage:
            return client.send_message(text)

        def _done(msg: cc.ChatMessage) -> None:
            self.btn_send.setEnabled(True)
            if msg.id not in self._seen_ids:
                self._seen_ids.add(msg.id)
                self._messages.append(msg)
                self._last_id = max(self._last_id, msg.id)
            self._render_messages()
            self._set_dot("#34D399")

        def _err(exc: Exception) -> None:
            self.btn_send.setEnabled(True)
            self.lbl_chat_status.setText(str(exc)[:90])
            self._set_dot("#FBBF24")

        run_async(_work, _done, on_err=_err)

    def _render_messages(self) -> None:
        if not self._messages:
            self.feed.setHtml(
                f'<div style="color:#9CA3AF;padding:8px;">{html.escape(tr("No messages yet. Say hi with :owl: or **bold** markdown!"))}</div>'
            )
            return
        blocks: list[str] = []
        for m in self._messages:
            nc = cc.nick_color(m.nick)
            safe_nick = html.escape(m.nick)
            badge = ' <span style="color:#93C5FD;font-size:8pt;" title="Verified">✓</span>' if m.verified else ""
            body = cc.render_discord_markdown(m.text, accent_color=self._accent)
            if not m.decrypted:
                body = f'<i style="color:#9CA3AF;">{body}</i>'
            blocks.append(
                f'<div style="margin-bottom:6px;">'
                f'<b style="color:{nc};">{safe_nick}</b>{badge} '
                f'<span style="color:#9CA3AF;font-size:8pt;">{m.time_label}</span><br>'
                f'<span>{body}</span></div>'
            )
        self.feed.setHtml("".join(blocks))
        sb = self.feed.verticalScrollBar()
        sb.setValue(sb.maximum())
