"""Linux Proton / Vulkan (DXVK) playthrough helpers for Fallout 76.

Patterns aligned with QuickConfiguration2 (game_config.rs) and local Proton guide:
- AppID 1151340 (Steam live), 1836200 (Steam PTS)
- dxvk.conf generator for Creation Engine frame pacing
- Steam Launch Options & Steam Deck presets
- Read-only split-lock mitigation sysctl snippet
- Linux QoL INI override dict
"""

from __future__ import annotations

from pathlib import Path

from .game_guard import ensure_game_closed
from .i18n import tr

STEAM_APP_ID = "1151340"
STEAM_PTS_APP_ID = "1836200"

PROTON_LAUNCH_DESKTOP = "game-performance gamemoderun mangohud %command%"
PROTON_LAUNCH_DECK = "MANGOHUD=1 gamemoderun %command%"
# OPTIONAL ONLY — never executed automatically.
# Warning: kernel.split_lock_mitigate=0 disables a CPU kernel mitigation system-wide
# (not only for Fallout 76). Skip on security-sensitive systems or shared hosts.
SPLIT_LOCK_CMD = (
    "echo 'kernel.split_lock_mitigate=0' | sudo tee /etc/sysctl.d/99-f76-splitlockmitigate.conf "
    "&& sudo sysctl --system"
)
SPLIT_LOCK_REVERT = (
    "sudo rm -f /etc/sysctl.d/99-f76-splitlockmitigate.conf && sudo sysctl -w kernel.split_lock_mitigate=1"
)

LINUX_QOL_INI_OVERRIDES: dict[str, dict[str, str]] = {
    "Archive": {
        "bInvalidateOlderFiles": "1",
        "sResourceDataDirsFinal": "",
    },
    "Display": {
        "iPresentInterval": "0",
    },
    "General": {
        "sIntroSequence": "",
        "bSkipSplash": "1",
        "uMainMenuDelayBeforeAllowSkip": "0",
        "bUseThreadedBlood": "1",
        "bUseThreadedMorpher": "1",
        "bUseThreadedParticleSystem": "1",
        "bUseMultiThreadedTrees": "1",
        "bUseThreadedAI": "1",
    },
    "ImageSpace": {
        "bDoDepthOfField": "0",
        "bMBEnable": "0",
        "bLensFlare": "0",
    },
}


def proton_ini_path_from_game_dir(game_data_dir: Path, is_pts: bool = False) -> Path | None:
    """Resolve Steam Proton compatdata INI path from .../steamapps/common/Fallout76/Data."""
    try:
        # .../steamapps/common/Fallout76/Data -> parents[2] == .../steamapps
        steamapps = game_data_dir.parents[2]
    except IndexError:
        return None
    app_id = STEAM_PTS_APP_ID if is_pts else STEAM_APP_ID
    candidate = (
        steamapps
        / "compatdata"
        / app_id
        / "pfx"
        / "drive_c"
        / "users"
        / "steamuser"
        / "Documents"
        / "My Games"
        / "Fallout 76"
        / "Fallout76Custom.ini"
    )
    return candidate


def generate_dxvk_conf(max_fps: int = 120, max_frame_latency: int = 1) -> str:
    """Generate clean dxvk.conf content tuned for Fallout 76 / Creation Engine under Vulkan."""
    fps = max(0, int(max_fps))
    latency = max(1, min(4, int(max_frame_latency)))
    return (
        "# OwlManager76 — DXVK / Vulkan config for Fallout 76 (Creation Engine)\n"
        "# Place next to Fallout76.exe (steamapps/common/Fallout76/dxvk.conf)\n"
        "\n"
        "dxgi.syncInterval = 0\n"
        "d3d11.presentInterval = 0\n"
        f"dxgi.maxFrameRate = {fps}\n"
        f"d3d11.maxFrameRate = {fps}\n"
        f"d3d11.maxFrameLatency = {latency}\n"
    )


def write_dxvk_conf(game_data_dir: Path, max_fps: int = 120, max_frame_latency: int = 1) -> Path:
    """Write dxvk.conf next to Fallout76.exe (parent of Data/)."""
    game_root = game_data_dir.parent
    if not game_root.is_dir():
        raise FileNotFoundError(tr("Game directory not found: {game_root}", game_root=game_root))
    ensure_game_closed()
    target = game_root / "dxvk.conf"
    content = generate_dxvk_conf(max_fps=max_fps, max_frame_latency=max_frame_latency)
    target.write_text(content, encoding="utf-8")
    return target
