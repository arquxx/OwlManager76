"""Multi-distro Linux system & gaming optimization engine (read-only + copy-first).

Provides pure-Python detection, auditing, and distro-aware recommendations across
Arch / CachyOS, Bazzite / Fedora Atomic, SteamOS / Steam Deck, Fedora / Nobara,
Ubuntu / Debian / Pop!_OS / Linux Mint, openSUSE, and generic Linux systems:
- Distro & immutability detection with safe native package commands (never dnf on Bazzite)
- Kernel version, variant, NTSYNC, sched_ext (scx_lavd / scx_bpfland), and cmdline audits
- Sysctl drop-in generator (/etc/sysctl.d/99-owlmanager76-gaming.conf) with ZRAM awareness
- Power daemon conflict check & block-device I/O scheduler audit
- Steam library / compatibilitytools.d Proton discovery & best-version ranking
- Gamescope + Steam Launch Options builder (deduplicates --mangoapp under Gamescope)
- Optional user-space launch wrapper writer (~/.local/bin/f76-steam-launch, no sudo)

Never invokes sudo automatically. Every privileged command is presented with exact
apply, verify, and revert steps for explicit user review.
"""

from __future__ import annotations

import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .linux_vulkan import SPLIT_LOCK_CMD, SPLIT_LOCK_REVERT

_SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "WARN": 2, "INFO": 3, "OK": 4}
SYSCTL_DROPIN_PATH = "/etc/sysctl.d/99-owlmanager76-gaming.conf"

_POWER_DAEMONS: tuple[str, ...] = (
    "power-profiles-daemon",
    "tuned",
    "auto-cpufreq",
    "tlp",
)


def _safe_exists(path: Path) -> bool:
    try:
        return path.exists()
    except OSError:
        return False


def _safe_is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _safe_is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


@dataclass(frozen=True)
class DistroProfile:
    id: str
    name: str
    family: str  # arch | atomic_fedora | steamos | fedora | debian | opensuse | generic
    is_immutable: bool
    package_manager: str
    install_prefix: str
    kernel_param_tool: str
    kernel_param_template: str
    kernel_param_revert_template: str
    notes: str
    recommended_packages: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PackageStatus:
    key: str
    label: str
    binary: str
    installed: bool
    path: str
    version: str
    package_name: str
    required_for: str
    install_hint: str


@dataclass(frozen=True)
class SysctlCheck:
    key: str
    current: str
    recommended: str
    status: str  # OK | WARN | INFO
    risk: str  # SAFE | REBOOT
    reason: str


@dataclass(frozen=True)
class KernelParamCheck:
    param: str
    present: bool
    current_value: str
    recommended: str
    status: str  # OK | WARN | INFO | HIGH
    risk: str  # SAFE | REBOOT | CAUTION
    reason: str


@dataclass(frozen=True)
class ProtonInstall:
    name: str
    kind: str  # experimental | ge | cachyos | official | hotfix | custom
    path: str
    version_tuple: tuple[int, ...] = ()
    is_recommended: bool = False


@dataclass(frozen=True)
class ProtonRecommendation:
    best_installed: str
    recommended_target: str
    severity: str  # OK | WARN | INFO
    headline: str
    rationale: str
    alternatives: list[str] = field(default_factory=list)
    install_steps: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class LaunchOptionsConfig:
    preset: str = "desktop_balanced"
    use_gamescope: bool = False
    width: int = 1920
    height: int = 1080
    refresh_hz: int = 120
    fullscreen: bool = True
    adaptive_sync: bool = False
    hdr: bool = False
    force_grab_cursor: bool = True
    use_gamemode: bool = True
    use_mangohud: bool = True
    use_game_performance: bool = False
    use_ntsync: bool = True
    max_fps: int = 120
    hybrid_gpu: str = "none"  # none | nvidia | amd
    shader_cache_10gb: bool = True
    extra_env: str = ""


@dataclass(frozen=True)
class LinuxRecommendation:
    id: str
    category: str
    severity: str  # HIGH | WARN | INFO | OK
    risk: str  # SAFE | REBOOT | CAUTION
    title: str
    current: str
    recommended: str
    reason: str
    apply_cmd: str
    verify_cmd: str
    revert_cmd: str


@dataclass
class LinuxSnapshot:
    is_linux: bool
    distro: DistroProfile
    pretty_name: str = ""
    kernel_release: str = ""
    kernel_variant: str = "generic"
    kernel_supports_scx: bool = False
    has_ntsync: bool = False
    cmdline_raw: str = ""
    cmdline_tokens: dict[str, str | None] = field(default_factory=dict)
    session_type: str = ""
    desktop_env: str = ""
    cpu_model: str = ""
    cpu_vendor: str = "other"  # amd | intel | other
    cpu_driver: str = ""
    cpu_governor: str = ""
    gpu_vendors: list[str] = field(default_factory=list)
    vulkan_icds: list[str] = field(default_factory=list)
    ram_gb: float = 0.0
    zram_active: bool = False
    disk_swap_active: bool = False
    sched_ext_state: str = ""
    sched_ext_ops: str = ""
    active_power_daemons: list[str] = field(default_factory=list)
    io_schedulers: list[tuple[str, str, bool]] = field(default_factory=list)
    packages: list[PackageStatus] = field(default_factory=list)
    sysctls: list[SysctlCheck] = field(default_factory=list)
    kernel_params: list[KernelParamCheck] = field(default_factory=list)
    proton_installs: list[ProtonInstall] = field(default_factory=list)
    proton_recommendation: ProtonRecommendation = field(
        default_factory=lambda: ProtonRecommendation("", "Proton Experimental", "INFO", "", "")
    )
    recommendations: list[LinuxRecommendation] = field(default_factory=list)


# ── Distro Catalog ──────────────────────────────────────────────────────────

DISTRO_PROFILES: dict[str, DistroProfile] = {
    "cachyos": DistroProfile(
        id="cachyos",
        name="CachyOS",
        family="arch",
        is_immutable=False,
        package_manager="pacman",
        install_prefix="sudo pacman -S --needed",
        kernel_param_tool="bootloader (sdboot-manage / limine / grub)",
        kernel_param_template="# Add '{param}' to /etc/sdboot-manage.conf (LINUX_OPTIONS), /etc/default/limine, or /etc/default/grub then regenerate bootloader entries",
        kernel_param_revert_template="# Remove '{param}' from your bootloader options file and regenerate bootloader entries",
        notes="Keep linux-cachyos-lts installed as fallback. Check /usr/lib/sysctl.d/70-cachyos-settings.conf before overriding sysctls. Use paru/pacman — never apt or dnf.",
        recommended_packages={
            "gamescope": "gamescope",
            "gamemode": "gamemode lib32-gamemode",
            "mangohud": "mangohud lib32-mangohud",
            "vulkan_tools": "vulkan-tools",
            "protontricks": "protontricks",
            "scx_tools": "scx-scheds scx-tools",
            "steam": "steam",
            "zram_generator": "zram-generator",
            "proton_ge": "proton-cachyos-slr (or paru -S proton-ge-custom-bin)",
        },
    ),
    "arch": DistroProfile(
        id="arch",
        name="Arch Linux",
        family="arch",
        is_immutable=False,
        package_manager="pacman",
        install_prefix="sudo pacman -S --needed",
        kernel_param_tool="bootloader (systemd-boot / grub / limine)",
        kernel_param_template="# Add '{param}' to /etc/default/grub GRUB_CMDLINE_LINUX_DEFAULT (then sudo grub-mkconfig -o /boot/grub/grub.cfg) or systemd-boot entry options",
        kernel_param_revert_template="# Remove '{param}' from bootloader config and regenerate entries",
        notes="Keep linux-lts installed as a safe fallback kernel. Use pacman/paru/yay — never apt or dnf. Avoid swapping core/extra libs for -git AUR builds.",
        recommended_packages={
            "gamescope": "gamescope",
            "gamemode": "gamemode lib32-gamemode",
            "mangohud": "mangohud lib32-mangohud",
            "vulkan_tools": "vulkan-tools",
            "protontricks": "protontricks",
            "scx_tools": "scx-scheds scx-tools",
            "steam": "steam",
            "zram_generator": "zram-generator",
            "proton_ge": "paru -S proton-ge-custom-bin",
        },
    ),
    "bazzite": DistroProfile(
        id="bazzite",
        name="Bazzite (Immutable Fedora Atomic)",
        family="atomic_fedora",
        is_immutable=True,
        package_manager="ujust / flatpak / rpm-ostree",
        install_prefix="ujust",
        kernel_param_tool="rpm-ostree kargs",
        kernel_param_template="rpm-ostree kargs --append-if-missing='{param}'",
        kernel_param_revert_template="rpm-ostree kargs --delete-if-present='{param}'",
        notes="Immutable Kinoite/Silverblue image: NEVER run 'sudo dnf install'. Most gaming tools (gamescope, gamemode, mangohud, zram) ship pre-installed; install ProtonUp-Qt via Flatpak or use ujust.",
        recommended_packages={
            "gamescope": "pre-installed (bazzite image)",
            "gamemode": "pre-installed (bazzite image)",
            "mangohud": "pre-installed (bazzite image)",
            "vulkan_tools": "flatpak run org.freedesktop.Platform.VulkanInfo (or toolbox)",
            "protontricks": "flatpak install flathub com.github.Matoking.protontricks",
            "scx_tools": "ujust configure-sched-ext (if available in image)",
            "steam": "pre-installed (bazzite image)",
            "zram_generator": "pre-installed (bazzite image)",
            "proton_ge": "flatpak install flathub net.davidotek.pupgui2 (ProtonUp-Qt)",
        },
    ),
    "fedora_atomic": DistroProfile(
        id="fedora_atomic",
        name="Fedora Atomic (Silverblue / Kinoite)",
        family="atomic_fedora",
        is_immutable=True,
        package_manager="flatpak / rpm-ostree",
        install_prefix="rpm-ostree install --apply-live",
        kernel_param_tool="rpm-ostree kargs",
        kernel_param_template="rpm-ostree kargs --append-if-missing='{param}'",
        kernel_param_revert_template="rpm-ostree kargs --delete-if-present='{param}'",
        notes="Immutable OSTree desktop: prefer Flatpak/Distrobox over layering packages with rpm-ostree. Never use 'sudo dnf install' on the host root.",
        recommended_packages={
            "gamescope": "rpm-ostree install gamescope",
            "gamemode": "rpm-ostree install gamemode",
            "mangohud": "rpm-ostree install mangohud",
            "vulkan_tools": "rpm-ostree install vulkan-tools",
            "protontricks": "flatpak install flathub com.github.Matoking.protontricks",
            "scx_tools": "use Distrobox or COPR only if required",
            "steam": "flatpak install flathub com.valvesoftware.Steam",
            "zram_generator": "pre-installed (zram-generator-defaults)",
            "proton_ge": "flatpak install flathub net.davidotek.pupgui2",
        },
    ),
    "steamos": DistroProfile(
        id="steamos",
        name="SteamOS / Steam Deck",
        family="steamos",
        is_immutable=True,
        package_manager="flatpak (read-only rootfs)",
        install_prefix="flatpak install flathub",
        kernel_param_tool="read-only A/B rootfs (no direct host edits)",
        kernel_param_template="# SteamOS uses an immutable A/B rootfs; avoid editing kernel args directly (resets on OS update). Prefer SteamOS Game Mode & Launch Options.",
        kernel_param_revert_template="# Reboot or switch OS slot if experimental changes were applied.",
        notes="Do NOT disable steamos-readonly for routine gaming tweaks — OS updates overwrite /usr. Gamescope, MangoApp, and Steam are built in; use Flatpak (ProtonUp-Qt, Protontricks) for extras.",
        recommended_packages={
            "gamescope": "pre-installed (SteamOS)",
            "gamemode": "pre-installed (SteamOS)",
            "mangohud": "pre-installed (mangoapp in Game Mode)",
            "vulkan_tools": "pre-installed (SteamOS)",
            "protontricks": "flatpak install flathub com.github.Matoking.protontricks",
            "scx_tools": "managed by SteamOS kernel",
            "steam": "pre-installed (SteamOS)",
            "zram_generator": "pre-installed (SteamOS)",
            "proton_ge": "flatpak install flathub net.davidotek.pupgui2 (ProtonUp-Qt)",
        },
    ),
    "nobara": DistroProfile(
        id="nobara",
        name="Nobara Linux",
        family="fedora",
        is_immutable=False,
        package_manager="dnf",
        install_prefix="sudo dnf install -y",
        kernel_param_tool="grubby",
        kernel_param_template="sudo grubby --update-kernel=ALL --args=\"{param}\"",
        kernel_param_revert_template="sudo grubby --update-kernel=ALL --remove-args=\"{param_key}\"",
        notes="Nobara ships pre-tuned kernels, Proton-GE/ProtonPlus, and gaming codecs. Use dnf/Nobara Package Manager.",
        recommended_packages={
            "gamescope": "gamescope",
            "gamemode": "gamemode",
            "mangohud": "mangohud",
            "vulkan_tools": "vulkan-tools",
            "protontricks": "protontricks",
            "scx_tools": "scx-scheds scx-tools",
            "steam": "steam",
            "zram_generator": "zram-generator-defaults",
            "proton_ge": "protonplus (or Flatpak ProtonUp-Qt)",
        },
    ),
    "fedora": DistroProfile(
        id="fedora",
        name="Fedora Linux",
        family="fedora",
        is_immutable=False,
        package_manager="dnf",
        install_prefix="sudo dnf install -y",
        kernel_param_tool="grubby",
        kernel_param_template="sudo grubby --update-kernel=ALL --args=\"{param}\"",
        kernel_param_revert_template="sudo grubby --update-kernel=ALL --remove-args=\"{param_key}\"",
        notes="Fedora enables zram-generator-defaults and tuned by default. Enable RPM Fusion for Steam and non-free NVIDIA drivers.",
        recommended_packages={
            "gamescope": "gamescope",
            "gamemode": "gamemode",
            "mangohud": "mangohud",
            "vulkan_tools": "vulkan-tools",
            "protontricks": "protontricks",
            "scx_tools": "sudo dnf copr enable bieszczaders/kernel-cachyos-addons && sudo dnf install scx-scheds",
            "steam": "steam",
            "zram_generator": "zram-generator-defaults",
            "proton_ge": "flatpak install flathub net.davidotek.pupgui2",
        },
    ),
    "ubuntu": DistroProfile(
        id="ubuntu",
        name="Ubuntu",
        family="debian",
        is_immutable=False,
        package_manager="apt",
        install_prefix="sudo apt install -y",
        kernel_param_tool="GRUB (/etc/default/grub)",
        kernel_param_template="# Add '{param}' to GRUB_CMDLINE_LINUX_DEFAULT in /etc/default/grub, then run: sudo update-grub",
        kernel_param_revert_template="# Remove '{param}' from /etc/default/grub, then run: sudo update-grub",
        notes="Prefer systemd-zram-generator over legacy zram-config. Keep a recent Mesa/NVIDIA driver PPA or mainline kernel only if your GPU needs it.",
        recommended_packages={
            "gamescope": "gamescope",
            "gamemode": "gamemode",
            "mangohud": "mangohud",
            "vulkan_tools": "vulkan-tools",
            "protontricks": "flatpak install flathub com.github.Matoking.protontricks",
            "scx_tools": "check distro/PPA availability (requires kernel >= 6.12)",
            "steam": "steam-installer",
            "zram_generator": "systemd-zram-generator",
            "proton_ge": "flatpak install flathub net.davidotek.pupgui2",
        },
    ),
    "pop": DistroProfile(
        id="pop",
        name="Pop!_OS",
        family="debian",
        is_immutable=False,
        package_manager="apt",
        install_prefix="sudo apt install -y",
        kernel_param_tool="kernelstub",
        kernel_param_template="sudo kernelstub -a \"{param}\"",
        kernel_param_revert_template="sudo kernelstub -d \"{param}\"",
        notes="Pop!_OS uses systemd-boot via kernelstub (not update-grub). Use System76 NVIDIA ISO/drivers on NVIDIA laptops.",
        recommended_packages={
            "gamescope": "gamescope",
            "gamemode": "gamemode",
            "mangohud": "mangohud",
            "vulkan_tools": "vulkan-tools",
            "protontricks": "flatpak install flathub com.github.Matoking.protontricks",
            "scx_tools": "requires kernel >= 6.12 with CONFIG_SCHED_CLASS_EXT",
            "steam": "steam",
            "zram_generator": "systemd-zram-generator",
            "proton_ge": "flatpak install flathub net.davidotek.pupgui2",
        },
    ),
    "linuxmint": DistroProfile(
        id="linuxmint",
        name="Linux Mint",
        family="debian",
        is_immutable=False,
        package_manager="apt",
        install_prefix="sudo apt install -y",
        kernel_param_tool="GRUB (/etc/default/grub)",
        kernel_param_template="# Add '{param}' to GRUB_CMDLINE_LINUX_DEFAULT in /etc/default/grub, then run: sudo update-grub",
        kernel_param_revert_template="# Remove '{param}' from /etc/default/grub, then run: sudo update-grub",
        notes="Prefer the HWE kernel in Update Manager for newer GPUs. Install ProtonUp-Qt via Flatpak.",
        recommended_packages={
            "gamescope": "gamescope",
            "gamemode": "gamemode",
            "mangohud": "mangohud",
            "vulkan_tools": "vulkan-tools",
            "protontricks": "flatpak install flathub com.github.Matoking.protontricks",
            "scx_tools": "requires kernel >= 6.12 with CONFIG_SCHED_CLASS_EXT",
            "steam": "steam-installer",
            "zram_generator": "systemd-zram-generator",
            "proton_ge": "flatpak install flathub net.davidotek.pupgui2",
        },
    ),
    "debian": DistroProfile(
        id="debian",
        name="Debian",
        family="debian",
        is_immutable=False,
        package_manager="apt",
        install_prefix="sudo apt install -y",
        kernel_param_tool="GRUB (/etc/default/grub)",
        kernel_param_template="# Add '{param}' to GRUB_CMDLINE_LINUX_DEFAULT in /etc/default/grub, then run: sudo update-grub",
        kernel_param_revert_template="# Remove '{param}' from /etc/default/grub, then run: sudo update-grub",
        notes="Enable i386 multiarch plus contrib/non-free for Steam and Vulkan drivers. Consider backports kernel for newer AMD/NVIDIA GPUs.",
        recommended_packages={
            "gamescope": "gamescope",
            "gamemode": "gamemode",
            "mangohud": "mangohud",
            "vulkan_tools": "vulkan-tools",
            "protontricks": "flatpak install flathub com.github.Matoking.protontricks",
            "scx_tools": "requires kernel >= 6.12 with CONFIG_SCHED_CLASS_EXT",
            "steam": "steam-installer",
            "zram_generator": "systemd-zram-generator",
            "proton_ge": "flatpak install flathub net.davidotek.pupgui2",
        },
    ),
    "opensuse": DistroProfile(
        id="opensuse",
        name="openSUSE",
        family="opensuse",
        is_immutable=False,
        package_manager="zypper",
        install_prefix="sudo zypper install -y",
        kernel_param_tool="GRUB2 (/etc/default/grub)",
        kernel_param_template="# Add '{param}' to GRUB_CMDLINE_LINUX_DEFAULT in /etc/default/grub, then run: sudo grub2-mkconfig -o /boot/grub2/grub.cfg",
        kernel_param_revert_template="# Remove '{param}' from /etc/default/grub, then run: sudo grub2-mkconfig -o /boot/grub2/grub.cfg",
        notes="Tumbleweed keeps Mesa, kernels, and Proton dependencies current. Snapshot with snapper before major kernel/driver changes.",
        recommended_packages={
            "gamescope": "gamescope",
            "gamemode": "gamemode",
            "mangohud": "mangohud",
            "vulkan_tools": "vulkan-tools",
            "protontricks": "flatpak install flathub com.github.Matoking.protontricks",
            "scx_tools": "scx",
            "steam": "steam",
            "zram_generator": "systemd-zram-generator",
            "proton_ge": "flatpak install flathub net.davidotek.pupgui2",
        },
    ),
    "generic": DistroProfile(
        id="generic",
        name="Generic Linux",
        family="generic",
        is_immutable=False,
        package_manager="distro package manager / flatpak",
        install_prefix="# Install with your distro package manager:",
        kernel_param_tool="bootloader configuration",
        kernel_param_template="# Add '{param}' to your bootloader kernel cmdline and regenerate its config",
        kernel_param_revert_template="# Remove '{param}' from your bootloader kernel cmdline and regenerate its config",
        notes="Consult your distribution docs before editing bootloader parameters or installing system packages.",
        recommended_packages={
            "gamescope": "gamescope",
            "gamemode": "gamemode",
            "mangohud": "mangohud",
            "vulkan_tools": "vulkan-tools",
            "protontricks": "flatpak install flathub com.github.Matoking.protontricks",
            "scx_tools": "scx-scheds / scx-tools",
            "steam": "steam",
            "zram_generator": "systemd-zram-generator",
            "proton_ge": "flatpak install flathub net.davidotek.pupgui2",
        },
    ),
}

DISTRO_CHOICE_ORDER: tuple[tuple[str, str], ...] = (
    ("auto", "Auto-Detect"),
    ("cachyos", "CachyOS"),
    ("arch", "Arch Linux"),
    ("bazzite", "Bazzite (Immutable)"),
    ("fedora_atomic", "Fedora Atomic"),
    ("steamos", "SteamOS / Steam Deck"),
    ("nobara", "Nobara Linux"),
    ("fedora", "Fedora Linux"),
    ("ubuntu", "Ubuntu"),
    ("pop", "Pop!_OS"),
    ("linuxmint", "Linux Mint"),
    ("debian", "Debian"),
    ("opensuse", "openSUSE"),
    ("generic", "Generic Linux"),
)

# (key, label, binary, required_for)
_PACKAGE_SPECS: tuple[tuple[str, str, str, str], ...] = (
    ("gamescope", "Gamescope", "gamescope", "Micro-compositor for VRR, HDR, predictable frame pacing & mouse grab"),
    ("gamemode", "GameMode", "gamemoderun", "Automatic CPU governor & I/O priority boost while playing"),
    ("mangohud", "MangoHud", "mangohud", "Frame-time graph, FPS, GPU/CPU temp & throttling overlay"),
    ("vulkan_tools", "Vulkan Tools", "vulkaninfo", "Verify ICD drivers, GPU selection & Vulkan extensions"),
    ("protontricks", "Protontricks", "protontricks", "Run winetricks / .NET / VC++ fixes inside AppID 1151340 prefix"),
    ("scx_tools", "sched_ext Tools", "scxctl", "Switch BPF schedulers (scx_lavd / scx_bpfland) on kernels >= 6.12"),
    ("steam", "Steam", "steam", "Launches Fallout 76 (AppID 1151340) via Proton"),
    ("zram_generator", "ZRAM Generator", "zram-generator", "Compressed RAM swap preventing OOM & stutter during cell loads"),
)

LAUNCH_PRESETS: dict[str, LaunchOptionsConfig] = {
    "desktop_balanced": LaunchOptionsConfig(
        preset="desktop_balanced",
        use_gamescope=False,
        width=1920,
        height=1080,
        refresh_hz=120,
        fullscreen=True,
        adaptive_sync=False,
        hdr=False,
        force_grab_cursor=True,
        use_gamemode=True,
        use_mangohud=True,
        use_game_performance=False,
        use_ntsync=True,
        max_fps=120,
        hybrid_gpu="none",
        shader_cache_10gb=True,
    ),
    "gamescope_vrr": LaunchOptionsConfig(
        preset="gamescope_vrr",
        use_gamescope=True,
        width=1920,
        height=1080,
        refresh_hz=120,
        fullscreen=True,
        adaptive_sync=True,
        hdr=False,
        force_grab_cursor=True,
        use_gamemode=True,
        use_mangohud=True,
        use_game_performance=False,
        use_ntsync=True,
        max_fps=120,
        hybrid_gpu="none",
        shader_cache_10gb=True,
    ),
    "steam_deck": LaunchOptionsConfig(
        preset="steam_deck",
        use_gamescope=False,
        width=1280,
        height=800,
        refresh_hz=60,
        fullscreen=True,
        adaptive_sync=False,
        hdr=False,
        force_grab_cursor=False,
        use_gamemode=True,
        use_mangohud=True,
        use_game_performance=False,
        use_ntsync=True,
        max_fps=45,
        hybrid_gpu="none",
        shader_cache_10gb=True,
    ),
    "cachyos_gaming": LaunchOptionsConfig(
        preset="cachyos_gaming",
        use_gamescope=True,
        width=1920,
        height=1080,
        refresh_hz=144,
        fullscreen=True,
        adaptive_sync=True,
        hdr=False,
        force_grab_cursor=True,
        use_gamemode=True,
        use_mangohud=True,
        use_game_performance=True,
        use_ntsync=True,
        max_fps=144,
        hybrid_gpu="none",
        shader_cache_10gb=True,
    ),
    "hybrid_nvidia": LaunchOptionsConfig(
        preset="hybrid_nvidia",
        use_gamescope=False,
        width=1920,
        height=1080,
        refresh_hz=120,
        fullscreen=True,
        adaptive_sync=False,
        hdr=False,
        force_grab_cursor=True,
        use_gamemode=True,
        use_mangohud=True,
        use_game_performance=False,
        use_ntsync=True,
        max_fps=120,
        hybrid_gpu="nvidia",
        shader_cache_10gb=True,
    ),
    "hybrid_amd": LaunchOptionsConfig(
        preset="hybrid_amd",
        use_gamescope=False,
        width=1920,
        height=1080,
        refresh_hz=120,
        fullscreen=True,
        adaptive_sync=False,
        hdr=False,
        force_grab_cursor=True,
        use_gamemode=True,
        use_mangohud=True,
        use_game_performance=False,
        use_ntsync=True,
        max_fps=120,
        hybrid_gpu="amd",
        shader_cache_10gb=True,
    ),
}


# ── Pure-Python Parsers ─────────────────────────────────────────────────────

def parse_os_release(text: str) -> dict[str, str]:
    """Parse /etc/os-release key=value pairs."""
    data: dict[str, str] = {}
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
            v = v[1:-1]
        data[k.strip().upper()] = v
    return data


def detect_distro(os_release_text: str, is_ostree: bool = False, is_steamos: bool = False) -> DistroProfile:
    """Detect the closest DistroProfile from /etc/os-release and immutability markers."""
    info = parse_os_release(os_release_text)
    distro_id = info.get("ID", "").lower()
    id_like = info.get("ID_LIKE", "").lower()
    name = info.get("NAME", "").lower()
    pretty = info.get("PRETTY_NAME", "").lower()
    variant_id = info.get("VARIANT_ID", "").lower()
    hay = f"{distro_id} {id_like} {name} {pretty} {variant_id}"

    if "cachyos" in hay:
        return DISTRO_PROFILES["cachyos"]
    if "bazzite" in hay:
        return DISTRO_PROFILES["bazzite"]
    if is_steamos or "steamos" in hay:
        return DISTRO_PROFILES["steamos"]
    if "nobara" in hay:
        return DISTRO_PROFILES["nobara"]
    if distro_id in ("arch", "endeavouros", "manjaro", "garuda", "arcolinux") or "arch" in id_like:
        return DISTRO_PROFILES["arch"]
    if is_ostree or any(tok in hay for tok in ("kinoite", "silverblue", "aurora", "bluefin", "sericea")):
        return DISTRO_PROFILES["fedora_atomic"]
    if distro_id == "fedora" or "fedora" in id_like:
        return DISTRO_PROFILES["fedora"]
    if distro_id == "pop" or "pop!_os" in pretty:
        return DISTRO_PROFILES["pop"]
    if distro_id == "linuxmint" or "linux mint" in pretty:
        return DISTRO_PROFILES["linuxmint"]
    if distro_id == "ubuntu" or "ubuntu" in id_like:
        return DISTRO_PROFILES["ubuntu"]
    if distro_id == "debian" or "debian" in id_like:
        return DISTRO_PROFILES["debian"]
    if "opensuse" in hay or "suse" in id_like:
        return DISTRO_PROFILES["opensuse"]
    return DISTRO_PROFILES["generic"]


def parse_kernel_version(release: str) -> tuple[int, int]:
    """Extract (major, minor) from uname -r strings like '6.14.2-cachyos'."""
    m = re.match(r"^\s*(\d+)\.(\d+)", release or "")
    if not m:
        return (0, 0)
    return (int(m.group(1)), int(m.group(2)))


def classify_kernel_variant(release: str) -> str:
    """Classify kernel flavor for recommendations."""
    low = (release or "").lower()
    if "cachyos" in low:
        return "cachyos"
    if "xanmod" in low:
        return "xanmod"
    if "zen" in low:
        return "zen"
    if "liquorix" in low:
        return "liquorix"
    if "valve" in low or "neptune" in low:
        return "steamos"
    if "bazzite" in low or "fsync" in low or "nobara" in low:
        return "gaming-patched"
    if "lts" in low:
        return "lts"
    return "generic"


def parse_cmdline(raw: str) -> dict[str, str | None]:
    """Parse /proc/cmdline tokens into {param: value_or_None}."""
    tokens: dict[str, str | None] = {}
    try:
        parts = shlex.split(raw or "")
    except ValueError:
        parts = (raw or "").split()
    for part in parts:
        if "=" in part:
            k, v = part.split("=", 1)
            tokens[k.strip()] = v.strip()
        elif part.strip():
            tokens[part.strip()] = None
    return tokens


def _parse_proton_name(name: str) -> tuple[str, tuple[int, ...]]:
    low = name.lower()
    if "experimental" in low:
        kind = "experimental"
    elif "hotfix" in low:
        kind = "hotfix"
    elif "cachyos" in low:
        kind = "cachyos"
    elif "ge-proton" in low or "proton-ge" in low:
        kind = "ge"
    elif low.startswith("proton "):
        kind = "official"
    else:
        kind = "custom"
    nums = tuple(int(n) for n in re.findall(r"\d+", name)[:4])
    return kind, nums


def _read_steam_libraries(steam_root: Path) -> list[Path]:
    libs: list[Path] = [steam_root]
    vdf = steam_root / "steamapps" / "libraryfolders.vdf"
    if vdf.is_file():
        try:
            text = vdf.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                p = Path(m.group(1).replace("\\\\", "\\"))
                if p not in libs:
                    libs.append(p)
        except OSError:
            pass
    return libs


def _default_steam_roots() -> list[Path]:
    home = Path.home()
    cands = [
        home / ".local" / "share" / "Steam",
        home / ".steam" / "steam",
        home / ".steam" / "root",
        home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
    ]
    seen: set[str] = set()
    out: list[Path] = []
    for c in cands:
        try:
            key = str(c.resolve()) if c.exists() else str(c)
        except OSError:
            key = str(c)
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def discover_proton_installations(steam_roots: list[Path] | None = None) -> list[ProtonInstall]:
    """Discover official Steam Proton builds and compatibilitytools.d runners."""
    roots = steam_roots if steam_roots is not None else _default_steam_roots()
    seen_paths: set[str] = set()
    found: list[ProtonInstall] = []

    compat_dirs: list[Path] = [Path("/usr/share/steam/compatibilitytools.d")]
    common_dirs: list[Path] = []

    for root in roots:
        compat_dirs.append(root / "compatibilitytools.d")
        for lib in _read_steam_libraries(root):
            common_dirs.append(lib / "steamapps" / "common")

    for cdir in common_dirs:
        if not _safe_is_dir(cdir):
            continue
        try:
            entries = sorted(cdir.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for ent in entries:
            try:
                if not ent.is_dir() or not ent.name.lower().startswith("proton"):
                    continue
                key = str(ent.resolve()) if ent.exists() else str(ent)
            except OSError:
                continue
            if key in seen_paths:
                continue
            seen_paths.add(key)
            kind, ver = _parse_proton_name(ent.name)
            found.append(ProtonInstall(name=ent.name, kind=kind, path=str(ent), version_tuple=ver))

    for cdir in compat_dirs:
        if not _safe_is_dir(cdir):
            continue
        try:
            entries = sorted(cdir.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for ent in entries:
            try:
                if not ent.is_dir():
                    continue
                if "proton" not in ent.name.lower():
                    continue
                key = str(ent.resolve()) if ent.exists() else str(ent)
            except OSError:
                continue
            if key in seen_paths:
                continue
            seen_paths.add(key)
            kind, ver = _parse_proton_name(ent.name)
            found.append(ProtonInstall(name=ent.name, kind=kind, path=str(ent), version_tuple=ver))

    kind_rank = {"experimental": 0, "cachyos": 1, "ge": 2, "hotfix": 3, "official": 4, "custom": 5}
    found.sort(key=lambda p: (kind_rank.get(p.kind, 9), tuple(-n for n in p.version_tuple), p.name.lower()))
    # Mark the single top match as recommended when experimental/cachyos/ge>=9/official>=9
    if found:
        top = found[0]
        if top.kind in ("experimental", "cachyos", "ge") or (top.kind == "official" and (top.version_tuple[:1] or (0,)) >= (9,)):
            found[0] = ProtonInstall(
                name=top.name, kind=top.kind, path=top.path, version_tuple=top.version_tuple, is_recommended=True
            )
    return found


def recommend_proton_version(
    installs: list[ProtonInstall],
    distro_id: str,
    has_ntsync: bool,
) -> ProtonRecommendation:
    """Rank installed Proton builds and recommend the best choice for Fallout 76."""
    distro = DISTRO_PROFILES.get(distro_id, DISTRO_PROFILES["generic"])
    ntsync_note = (
        " Your kernel exposes /dev/ntsync — set PROTON_USE_NTSYNC=1 for lower CPU overhead and smoother frame pacing."
        if has_ntsync
        else " Enable a kernel with /dev/ntsync (6.14+ / CachyOS / Bazzite) when available for tighter sync latency."
    )
    install_steps = [
        "Steam > Library > search 'Proton Experimental' > Install.",
        f"Optional GE/CachyOS runner: {distro.recommended_packages.get('proton_ge', 'flatpak install flathub net.davidotek.pupgui2')}",
        "Steam > Fallout 76 > Properties > Compatibility > check 'Force the use of a specific Steam Play compatibility tool' > choose Proton Experimental (or GE-Proton).",
    ]
    alts = [
        "GE-Proton (latest 9.x / 10.x) — extra media codecs & upstream gaming patches",
        "proton-cachyos — tuned for CachyOS/Arch with NTSYNC & Wayland tweaks",
        "Proton 9.0 — predictable fallback if an Experimental update regresses",
    ]

    if not installs:
        return ProtonRecommendation(
            best_installed="None detected",
            recommended_target="Proton Experimental",
            severity="INFO",
            headline="Install Proton Experimental (primary) plus GE-Proton as a fallback.",
            rationale=(
                "No Proton installation was discovered in standard Steam paths. Proton Experimental ships the latest "
                "DXVK GPL shader pipeline, vkd3d fixes, and rapid Fallout 76 compatibility updates." + ntsync_note
            ),
            alternatives=alts,
            install_steps=install_steps,
        )

    exp = [p for p in installs if p.kind == "experimental"]
    cachy = [p for p in installs if p.kind == "cachyos"]
    ge_modern = [p for p in installs if p.kind == "ge" and (p.version_tuple[:1] or (0,)) >= (9,)]
    official_modern = [p for p in installs if p.kind == "official" and (p.version_tuple[:1] or (0,)) >= (9,)]
    best = installs[0].name

    if exp:
        return ProtonRecommendation(
            best_installed=exp[0].name,
            recommended_target="Proton Experimental",
            severity="OK",
            headline=f"Ready: {exp[0].name} is installed (recommended primary for Fallout 76).",
            rationale=(
                "Proton Experimental receives the fastest DXVK GPL, input, and Fallout 76 stability fixes while "
                "staying tightly integrated with Steam's shader pre-caching." + ntsync_note
            ),
            alternatives=alts,
            install_steps=install_steps,
        )

    if distro_id == "cachyos" and cachy:
        return ProtonRecommendation(
            best_installed=cachy[0].name,
            recommended_target=cachy[0].name,
            severity="OK",
            headline=f"Ready: {cachy[0].name} is installed (great CachyOS choice for Fallout 76).",
            rationale="proton-cachyos bundles gaming, Wayland, and sync patches tuned for Arch/CachyOS. Keep Proton Experimental or Proton 9.0 handy as a fallback." + ntsync_note,
            alternatives=alts,
            install_steps=install_steps,
        )

    if ge_modern:
        return ProtonRecommendation(
            best_installed=ge_modern[0].name,
            recommended_target="Proton Experimental (or keep " + ge_modern[0].name + ")",
            severity="OK",
            headline=f"Good: {ge_modern[0].name} is installed. Add Proton Experimental for Steam shader pre-caching.",
            rationale="Modern GE-Proton runs Fallout 76 smoothly with extra codecs/patches; Proton Experimental remains the easiest baseline for predictability." + ntsync_note,
            alternatives=alts,
            install_steps=install_steps,
        )

    if official_modern:
        return ProtonRecommendation(
            best_installed=official_modern[0].name,
            recommended_target="Proton Experimental",
            severity="WARN",
            headline=f"Usable: {official_modern[0].name} is installed, but Proton Experimental is recommended.",
            rationale="Proton 9.0+ is a stable fallback, while Proton Experimental includes newer DXVK GPL and frame-pacing improvements for Fallout 76." + ntsync_note,
            alternatives=alts,
            install_steps=install_steps,
        )

    return ProtonRecommendation(
        best_installed=best,
        recommended_target="Proton Experimental",
        severity="WARN",
        headline=f"Outdated Proton detected ({best}) — upgrade to Proton Experimental or GE-Proton 9/10.",
        rationale="Older Proton branches (< 9.0) miss key DXVK Graphics Pipeline Library improvements, causing shader stutter and older Wine sync bugs in Fallout 76." + ntsync_note,
        alternatives=alts,
        install_steps=install_steps,
    )


def build_steam_launch_options(cfg: LaunchOptionsConfig) -> str:
    """Build a clean Steam Launch Options string.

    Uses '--mangoapp' inside Gamescope when both Gamescope and MangoHud are enabled
    so MangoHud is never wrapped twice.
    """
    env_parts: list[str] = []
    if cfg.use_ntsync:
        env_parts.append("PROTON_USE_NTSYNC=1")
    if cfg.max_fps > 0:
        env_parts.append(f"DXVK_FRAME_RATE={int(cfg.max_fps)}")
    if cfg.shader_cache_10gb:
        env_parts.append("MESA_SHADER_CACHE_MAX_SIZE=10G")
        env_parts.append("__GL_SHADER_DISK_CACHE=1")
        env_parts.append("__GL_SHADER_DISK_CACHE_SKIP_CLEANUP=1")
        env_parts.append("__GL_SHADER_DISK_CACHE_SIZE=10737418240")
    if cfg.hybrid_gpu == "nvidia":
        env_parts.extend([
            "__NV_PRIME_RENDER_OFFLOAD=1",
            "__GLX_VENDOR_LIBRARY_NAME=nvidia",
            "__VK_LAYER_NV_optimus=NVIDIA_only",
        ])
    elif cfg.hybrid_gpu == "amd":
        env_parts.append("DRI_PRIME=1")
    if cfg.extra_env.strip():
        env_parts.append(cfg.extra_env.strip())

    cmd_parts: list[str] = []
    if cfg.use_gamescope:
        gs = ["gamescope", "-W", str(max(640, int(cfg.width))), "-H", str(max(480, int(cfg.height))), "-r", str(max(30, int(cfg.refresh_hz)))]
        if cfg.fullscreen:
            gs.append("-f")
        if cfg.adaptive_sync:
            gs.append("--adaptive-sync")
        if cfg.hdr:
            gs.append("--hdr-enabled")
        if cfg.force_grab_cursor:
            gs.append("--force-grab-cursor")
        if cfg.use_mangohud:
            gs.append("--mangoapp")
        gs.append("--")
        cmd_parts.extend(gs)
    elif cfg.use_mangohud:
        cmd_parts.append("mangohud")

    if cfg.use_game_performance:
        cmd_parts.append("game-performance")
    if cfg.use_gamemode:
        cmd_parts.append("gamemoderun")

    cmd_parts.append("%command%")
    return " ".join([*env_parts, *cmd_parts])


def write_steam_launch_wrapper(cfg: LaunchOptionsConfig, dest: Path | None = None) -> Path:
    """Write an executable user-space Steam launch wrapper (no sudo required)."""
    target = dest if dest is not None else (Path.home() / ".local" / "bin" / "f76-steam-launch")
    launch_line = build_steam_launch_options(cfg).replace("%command%", '"$@"')
    script = (
        "#!/usr/bin/env bash\n"
        "# Generated by OwlManager76 — Fallout 76 Steam Proton launch wrapper\n"
        "# Steam Launch Options: \"" + str(target) + "\" %command%\n"
        "set -euo pipefail\n\n"
        f"exec {launch_line}\n"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(script, encoding="utf-8", newline="\n")
    try:
        os.chmod(target, 0o755)
    except OSError:
        pass
    return target


def generate_sysctl_dropin(snap: LinuxSnapshot) -> tuple[str, str, str]:
    """Return (dropin_content, apply_cmd, revert_cmd) for gaming sysctl tuning."""
    swappiness = 150 if snap.zram_active else 10
    page_cluster_line = "vm.page-cluster = 0\n" if snap.zram_active else "# vm.page-cluster = 0  # recommended only with zram\n"
    content = (
        f"# OwlManager76 — Linux Gaming & Predictability sysctl tuning ({snap.distro.name})\n"
        f"# File: {SYSCTL_DROPIN_PATH}\n"
        "# Review existing distro settings first (e.g. /usr/lib/sysctl.d/70-cachyos-settings.conf).\n\n"
        f"vm.swappiness = {swappiness}\n"
        f"{page_cluster_line}"
        "vm.vfs_cache_pressure = 50\n"
        "vm.dirty_bytes = 268435456\n"
        "vm.dirty_background_bytes = 67108864\n"
        "vm.max_map_count = 2147483642\n"
        "net.core.default_qdisc = fq\n"
        "net.ipv4.tcp_congestion_control = bbr\n\n"
        "# OPTIONAL (security trade-off: disables CPU split-lock mitigation system-wide):\n"
        "# kernel.split_lock_mitigate = 0\n"
    )
    apply_cmd = (
        f"sudo tee {SYSCTL_DROPIN_PATH} >/dev/null <<'EOF'\n"
        f"{content}"
        "EOF\n"
        "sudo sysctl --system"
    )
    revert_cmd = f"sudo rm -f {SYSCTL_DROPIN_PATH} && sudo sysctl --system"
    return content, apply_cmd, revert_cmd


def build_missing_packages_command(distro: DistroProfile, packages: list[PackageStatus]) -> str:
    """Build a distro-safe install command for missing gaming packages."""
    missing = [p for p in packages if not p.installed and p.key not in ("zram_generator",)]
    if not missing:
        return "# All tracked gaming packages appear to be installed."
    if distro.id == "bazzite":
        hints = [p.package_name for p in missing if "flatpak" in p.package_name or "ujust" in p.package_name]
        if hints:
            return " && ".join(hints)
        return "# Bazzite ships core gaming tools pre-installed; never run 'sudo dnf install'."
    if distro.id == "steamos":
        hints = [p.package_name for p in missing if "flatpak" in p.package_name]
        if hints:
            return " && ".join(hints)
        return "# SteamOS uses a read-only A/B rootfs; prefer Flatpak apps (ProtonUp-Qt / Protontricks)."

    direct_pkgs: list[str] = []
    extra_cmds: list[str] = []
    for p in missing:
        spec = p.package_name.strip()
        if not spec or spec.startswith(("pre-installed", "managed", "check ", "requires ", "use ")):
            continue
        if spec.startswith(("flatpak ", "sudo ", "paru ", "ujust ")):
            extra_cmds.append(spec)
        else:
            for tok in spec.split():
                if tok not in direct_pkgs:
                    direct_pkgs.append(tok)

    cmds: list[str] = []
    if direct_pkgs:
        cmds.append(f"{distro.install_prefix} {' '.join(direct_pkgs)}")
    cmds.extend(extra_cmds)
    return " && ".join(cmds) if cmds else "# Review per-package install notes above."


def _karg_apply_revert(distro: DistroProfile, param: str) -> tuple[str, str]:
    param_key = param.split("=", 1)[0]
    apply_cmd = distro.kernel_param_template.format(param=param, param_key=param_key)
    revert_cmd = distro.kernel_param_revert_template.format(param=param, param_key=param_key)
    return apply_cmd, revert_cmd


def analyze_kernel_params(
    cmdline_tokens: dict[str, str | None],
    cpu_vendor: str,
    gpu_vendors: list[str],
    session_type: str,
    zram_active: bool,
) -> list[KernelParamCheck]:
    """Audit /proc/cmdline for gaming, power, and security invariants."""
    checks: list[KernelParamCheck] = []

    if cpu_vendor == "amd":
        val = cmdline_tokens.get("amd_pstate")
        ok = val in ("active", "guided")
        checks.append(KernelParamCheck(
            param="amd_pstate=active",
            present="amd_pstate" in cmdline_tokens,
            current_value=val or "(unset)",
            recommended="active (Zen 2+)",
            status="OK" if ok else "INFO",
            risk="REBOOT",
            reason="Enables fast hardware CPPC frequency scaling on AMD Zen 2+ CPUs (Zen+ T495 uses acpi-cpufreq / passive).",
        ))

    if zram_active:
        val = cmdline_tokens.get("zswap.enabled")
        ok = val == "0"
        checks.append(KernelParamCheck(
            param="zswap.enabled=0",
            present="zswap.enabled" in cmdline_tokens,
            current_value=val or "(default enabled)",
            recommended="0",
            status="OK" if ok else "WARN",
            risk="REBOOT",
            reason="Avoids double-compressing pages in both zswap and zram for lower CPU overhead and predictable latency.",
        ))

    if any("nvidia" in g.lower() for g in gpu_vendors) and "wayland" in (session_type or "").lower():
        val = cmdline_tokens.get("nvidia-drm.modeset")
        ok = val == "1"
        checks.append(KernelParamCheck(
            param="nvidia-drm.modeset=1",
            present="nvidia-drm.modeset" in cmdline_tokens,
            current_value=val or "(unset)",
            recommended="1",
            status="OK" if ok else "WARN",
            risk="REBOOT",
            reason="Required for reliable Wayland, Gamescope, and explicit sync frame pacing on NVIDIA GPUs.",
        ))

    nw_present = "nowatchdog" in cmdline_tokens
    checks.append(KernelParamCheck(
        param="nowatchdog",
        present=nw_present,
        current_value="set" if nw_present else "(unset)",
        recommended="nowatchdog",
        status="OK" if nw_present else "INFO",
        risk="SAFE",
        reason="Disables hardware watchdog timers to trim minor wakeups and boot delay.",
    ))

    if cmdline_tokens.get("mitigations") == "off":
        checks.append(KernelParamCheck(
            param="mitigations=off",
            present=True,
            current_value="off",
            recommended="(remove for security)",
            status="HIGH",
            risk="CAUTION",
            reason="Disables ALL CPU speculative-execution security mitigations system-wide. Avoid on networked/daily-driver machines.",
        ))

    return checks


def build_linux_recommendations(snap: LinuxSnapshot) -> list[LinuxRecommendation]:
    """Produce prioritized, copy-first Linux recommendations with exact apply/verify/revert commands."""
    recs: list[LinuxRecommendation] = []
    distro = snap.distro

    # 1. Power daemon conflicts
    if len(snap.active_power_daemons) > 1:
        keep = "power-profiles-daemon" if "power-profiles-daemon" in snap.active_power_daemons else snap.active_power_daemons[0]
        extras = [d for d in snap.active_power_daemons if d != keep]
        disable_cmd = f"sudo systemctl disable --now {' '.join(extras)}"
        revert_cmd = f"sudo systemctl enable --now {' '.join(extras)}"
        recs.append(LinuxRecommendation(
            id="power_daemon_conflict",
            category="Power",
            severity="HIGH",
            risk="SAFE",
            title="Multiple competing power daemons active",
            current=", ".join(snap.active_power_daemons),
            recommended=f"Run only one ({keep})",
            reason="Competing CPU governor daemons (ppd/tuned/auto-cpufreq/tlp) fight over EPP & power limits, causing stutter.",
            apply_cmd=disable_cmd,
            verify_cmd="systemctl is-active power-profiles-daemon tuned auto-cpufreq tlp",
            revert_cmd=revert_cmd,
        ))

    # 2. Missing gaming packages
    missing_core = [p for p in snap.packages if not p.installed and p.key in ("gamescope", "gamemode", "mangohud", "vulkan_tools", "protontricks")]
    if missing_core:
        pkg_cmd = build_missing_packages_command(distro, missing_core)
        recs.append(LinuxRecommendation(
            id="missing_packages",
            category="Packages",
            severity="WARN" if snap.is_linux else "INFO",
            risk="SAFE",
            title="Recommended gaming & diagnostic packages missing",
            current=", ".join(p.label for p in missing_core),
            recommended="Install native packages / Flatpak tools",
            reason="Gamescope, GameMode, MangoHud, vulkan-tools, and Protontricks give predictable frame pacing and fast diagnostics.",
            apply_cmd=pkg_cmd,
            verify_cmd="which gamescope gamemoderun mangohud vulkaninfo protontricks",
            revert_cmd=f"# Remove installed packages via {distro.package_manager} if desired",
        ))

    # 3. Proton recommendation
    pr = snap.proton_recommendation
    recs.append(LinuxRecommendation(
        id="proton_version",
        category="Proton",
        severity=pr.severity,
        risk="SAFE",
        title="Proton version selection for Fallout 76",
        current=pr.best_installed or "Unknown",
        recommended=pr.recommended_target,
        reason=pr.rationale,
        apply_cmd=pr.install_steps[1] if len(pr.install_steps) > 1 else pr.install_steps[0],
        verify_cmd="ls ~/.local/share/Steam/compatibilitytools.d/ 2>/dev/null || echo 'Check Steam > Library > Proton Experimental'",
        revert_cmd="# Switch back to Proton 9.0 in Steam > Fallout 76 > Properties > Compatibility",
    ))

    # 4. Kernel boot parameter findings
    for kp in snap.kernel_params:
        if kp.status == "OK":
            continue
        if kp.param == "mitigations=off":
            apply_cmd, revert_cmd = _karg_apply_revert(distro, "mitigations=off")
            recs.append(LinuxRecommendation(
                id="karg_mitigations",
                category="Kernel",
                severity="HIGH",
                risk="CAUTION",
                title="CPU security mitigations disabled (mitigations=off)",
                current="mitigations=off",
                recommended="Remove mitigations=off",
                reason=kp.reason,
                apply_cmd=revert_cmd,
                verify_cmd="cat /proc/cmdline",
                revert_cmd=apply_cmd,
            ))
        else:
            apply_cmd, revert_cmd = _karg_apply_revert(distro, kp.param)
            recs.append(LinuxRecommendation(
                id=f"karg_{kp.param.split('=', 1)[0]}",
                category="Kernel",
                severity=kp.status,
                risk=kp.risk,
                title=f"Kernel parameter: {kp.param}",
                current=kp.current_value,
                recommended=kp.recommended,
                reason=kp.reason,
                apply_cmd=apply_cmd,
                verify_cmd="cat /proc/cmdline",
                revert_cmd=revert_cmd,
            ))

    # 5. Sysctl tuning
    sysctl_warns = [s for s in snap.sysctls if s.status == "WARN"]
    _dropin, sc_apply, sc_revert = generate_sysctl_dropin(snap)
    if sysctl_warns or not snap.is_linux:
        recs.append(LinuxRecommendation(
            id="sysctl_dropin",
            category="Sysctl",
            severity="WARN" if sysctl_warns else "INFO",
            risk="SAFE",
            title="Gaming sysctl drop-in tuning",
            current="; ".join(f"{s.key}={s.current}" for s in sysctl_warns[:3]) or "Preview profile",
            recommended="vm.max_map_count=2147483642, fq/bbr, ZRAM-tuned swappiness",
            reason="Prevents Proton virtual-memory crashes, write stalls during cell streaming, and improves network pacing.",
            apply_cmd=sc_apply,
            verify_cmd="sysctl vm.max_map_count vm.swappiness vm.dirty_bytes net.ipv4.tcp_congestion_control",
            revert_cmd=sc_revert,
        ))

    # 6. sched_ext BPF scheduler
    if snap.kernel_supports_scx or distro.id in ("cachyos", "arch", "bazzite", "nobara"):
        scx_active = snap.sched_ext_state == "enabled"
        recs.append(LinuxRecommendation(
            id="sched_ext",
            category="Scheduler",
            severity="OK" if scx_active else "INFO",
            risk="SAFE",
            title="sched_ext gaming BPF scheduler (scx_lavd / scx_bpfland)",
            current=f"{snap.sched_ext_state or 'inactive'} ({snap.sched_ext_ops or 'none'})",
            recommended="scx_lavd -m gaming (or scx_bpfland for mixed desktop load)",
            reason="Reduces frame-time spikes on Linux 6.12+ kernels with CONFIG_SCHED_CLASS_EXT while staying live-reversible.",
            apply_cmd="scxctl start -s lavd -m gaming",
            verify_cmd="scxctl get; cat /sys/kernel/sched_ext/state /sys/kernel/sched_ext/root/ops",
            revert_cmd="scxctl stop",
        ))

    # 7. ZRAM swap
    if snap.is_linux and not snap.zram_active:
        zpkg = distro.recommended_packages.get("zram_generator", "zram-generator")
        recs.append(LinuxRecommendation(
            id="zram_missing",
            category="Memory",
            severity="WARN",
            risk="REBOOT",
            title="ZRAM compressed swap is not active",
            current="Inactive" + (" (disk swap active)" if snap.disk_swap_active else " (no swap)"),
            recommended="systemd-zram-generator with zstd (min(ram, 8192))",
            reason="Compressed RAM swap cushions memory spikes during modded Fallout 76 cell loads without disk thrashing.",
            apply_cmd=f"# Install {zpkg}, configure /etc/systemd/zram-generator.conf, then:\nsudo systemctl daemon-reload && sudo systemctl restart systemd-zram-setup@zram0",
            verify_cmd="zramctl; swapon --show",
            revert_cmd="sudo rm -f /etc/systemd/zram-generator.conf && sudo systemctl daemon-reload",
        ))

    # 8. Block I/O schedulers
    for dev, sched, is_rot in snap.io_schedulers:
        if dev.startswith("nvme") and sched != "none":
            recs.append(LinuxRecommendation(
                id=f"iosched_{dev}",
                category="Storage",
                severity="INFO",
                risk="SAFE",
                title=f"NVMe I/O scheduler on {dev}",
                current=sched,
                recommended="none",
                reason="NVMe SSDs handle queueing in hardware; 'none' reduces CPU scheduler overhead during texture streaming.",
                apply_cmd=f"echo none | sudo tee /sys/block/{dev}/queue/scheduler",
                verify_cmd=f"cat /sys/block/{dev}/queue/scheduler",
                revert_cmd=f"echo {sched} | sudo tee /sys/block/{dev}/queue/scheduler",
            ))
        elif is_rot and sched != "bfq":
            recs.append(LinuxRecommendation(
                id=f"iosched_{dev}",
                category="Storage",
                severity="INFO",
                risk="SAFE",
                title=f"HDD I/O scheduler on {dev}",
                current=sched,
                recommended="bfq",
                reason="BFQ improves interactivity and fairness on spinning disks compared to mq-deadline/none.",
                apply_cmd=f"echo bfq | sudo tee /sys/block/{dev}/queue/scheduler",
                verify_cmd=f"cat /sys/block/{dev}/queue/scheduler",
                revert_cmd=f"echo {sched} | sudo tee /sys/block/{dev}/queue/scheduler",
            ))

    # 9. Gamescope predictability
    recs.append(LinuxRecommendation(
        id="gamescope_pacing",
        category="Gamescope",
        severity="INFO",
        risk="SAFE",
        title="Gamescope VRR & mouse-grab predictability",
        current="Optional wrapper",
        recommended="gamescope -W 1920 -H 1080 -r 120 -f --adaptive-sync --force-grab-cursor --mangoapp -- ...",
        reason="Isolates Fallout 76 resolution/aspect, enables VRR/HDR, fixes multi-monitor cursor escape, and deduplicates MangoHud.",
        apply_cmd=build_steam_launch_options(LAUNCH_PRESETS["gamescope_vrr"]),
        verify_cmd="gamescope --version",
        revert_cmd="# Clear Steam > Fallout 76 > Properties > Launch Options",
    ))

    # 10. Optional encrypted DNS-over-TLS via systemd-resolved (copy-first)
    recs.append(LinuxRecommendation(
        id="encrypted_dns_dot",
        category="Network",
        severity="INFO",
        risk="SAFE",
        title="Encrypted DNS (DNS-over-TLS: Cloudflare / AdGuard / Quad9 / Google)",
        current="System resolver",
        recommended="DNSOverTLS=yes via systemd-resolved drop-in",
        reason="Encrypts DNS lookups with TLS. Replace DNS= with Cloudflare (1.1.1.1#cloudflare-dns.com), AdGuard (94.140.14.14#dns.adguard-dns.com), Quad9 (9.9.9.9#dns.quad9.net), or Google (8.8.8.8#dns.google).",
        apply_cmd="sudo mkdir -p /etc/systemd/resolved.conf.d && printf '[Resolve]\\nDNS=1.1.1.1#cloudflare-dns.com 1.0.0.1#cloudflare-dns.com\\nDNSOverTLS=yes\\n' | sudo tee /etc/systemd/resolved.conf.d/owl-dot.conf && sudo systemctl restart systemd-resolved",
        verify_cmd="resolvectl status",
        revert_cmd="sudo rm -f /etc/systemd/resolved.conf.d/owl-dot.conf && sudo systemctl restart systemd-resolved",
    ))

    # 11. Optional split-lock mitigation note
    recs.append(LinuxRecommendation(
        id="split_lock_optional",
        category="Kernel",
        severity="INFO",
        risk="CAUTION",
        title="Optional: Intel split-lock mitigation tuning (trade-off)",
        current="Default (mitigated)",
        recommended="Leave ON unless experiencing severe stutter",
        reason="Setting kernel.split_lock_mitigate=0 fixes stutter in some Windows games under Proton but weakens a system-wide CPU mitigation.",
        apply_cmd=SPLIT_LOCK_CMD,
        verify_cmd="sysctl kernel.split_lock_mitigate",
        revert_cmd=SPLIT_LOCK_REVERT,
    ))

    recs.sort(key=lambda r: (_SEVERITY_ORDER.get(r.severity, 9), r.category, r.title))
    return recs


# ── Read-Only Linux Probes ──────────────────────────────────────────────────

def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _read_sysctl(key: str) -> str:
    rel = key.replace(".", "/")
    return _read_text(Path("/proc/sys") / rel)


def _audit_sysctls(zram_active: bool) -> list[SysctlCheck]:
    want_swap = "150" if zram_active else "10"
    specs = [
        ("vm.max_map_count", "2147483642", "SAFE", "Prevents virtual-memory allocation crashes in Proton/Wine games."),
        ("vm.swappiness", want_swap, "SAFE", "High (100-180) with ZRAM prefers compressed RAM; low (10) without ZRAM keeps cache warm."),
        ("vm.vfs_cache_pressure", "50", "SAFE", "Retains dentry/inode caches longer for smoother modded asset lookups."),
        ("vm.dirty_bytes", "268435456", "SAFE", "Caps dirty page writeback burst at 256 MiB to avoid SSD/USB stalls."),
        ("vm.dirty_background_bytes", "67108864", "SAFE", "Starts background writeback at 64 MiB for steadier frame pacing."),
        ("net.core.default_qdisc", "fq", "SAFE", "Fair queueing pairs with BBR for lower bufferbloat and steadier latency."),
        ("net.ipv4.tcp_congestion_control", "bbr", "SAFE", "Improves WAN throughput and reduces packet-loss tail latency."),
        ("kernel.split_lock_mitigate", "1 (default)", "REBOOT", "Optional: 0 fixes rare Proton stutter on Intel, with a small security trade-off."),
    ]
    out: list[SysctlCheck] = []
    for key, rec, risk, reason in specs:
        cur = _read_sysctl(key) or "(unavailable)"
        if key == "vm.max_map_count":
            try:
                status = "OK" if int(cur) >= 1048576 else "WARN"
            except ValueError:
                status = "INFO"
        elif key == "vm.swappiness":
            try:
                val = int(cur)
                ok = (val >= 100) if zram_active else (val <= 20)
                status = "OK" if ok else "WARN"
            except ValueError:
                status = "INFO"
        elif key == "kernel.split_lock_mitigate":
            status = "INFO"
        else:
            status = "OK" if cur == rec else "WARN"
        out.append(SysctlCheck(key=key, current=cur, recommended=rec, status=status, risk=risk, reason=reason))
    return out


def _detect_io_schedulers() -> list[tuple[str, str, bool]]:
    block_dir = Path("/sys/block")
    if not _safe_is_dir(block_dir):
        return []
    rows: list[tuple[str, str, bool]] = []
    try:
        devs = sorted(block_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        return []
    for dev in devs:
        name = dev.name
        if name.startswith(("loop", "ram", "zram", "dm-", "sr")):
            continue
        sched_raw = _read_text(dev / "queue" / "scheduler")
        if not sched_raw:
            continue
        m = re.search(r"\[([^\]]+)\]", sched_raw)
        parts = sched_raw.split()
        active = m.group(1) if m else (parts[0] if parts else "")
        if not active:
            continue
        is_rot = _read_text(dev / "queue" / "rotational") == "1"
        rows.append((name, active, is_rot))
    return rows


def _detect_active_power_daemons() -> list[str]:
    if shutil.which("systemctl") is None:
        return []
    active: list[str] = []
    for unit in _POWER_DAEMONS:
        try:
            proc = subprocess.run(
                ["systemctl", "is-active", unit],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if proc.returncode == 0 and proc.stdout.strip() == "active":
                active.append(unit)
        except Exception:
            pass
    return active


def _probe_packages(distro: DistroProfile) -> list[PackageStatus]:
    out: list[PackageStatus] = []
    for key, label, binary, required_for in _PACKAGE_SPECS:
        if key == "zram_generator":
            gen_paths = (
                Path("/usr/lib/systemd/system-generators/zram-generator"),
                Path("/lib/systemd/system-generators/zram-generator"),
            )
            found_p = next((str(p) for p in gen_paths if _safe_is_file(p)), "")
            installed = bool(found_p)
        else:
            found_p = shutil.which(binary) or ""
            installed = bool(found_p)
        pkg_name = distro.recommended_packages.get(key, binary)
        hint = pkg_name if distro.is_immutable or pkg_name.startswith(("flatpak ", "paru ", "sudo ", "pre-installed", "ujust", "managed", "check ", "requires ", "use ")) else f"{distro.install_prefix} {pkg_name}"
        out.append(PackageStatus(
            key=key,
            label=label,
            binary=binary,
            installed=installed,
            path=found_p,
            version="",
            package_name=pkg_name,
            required_for=required_for,
            install_hint=hint,
        ))
    return out


def _probe_gpu_vendors() -> list[str]:
    vendors: list[str] = []
    drm = Path("/sys/class/drm")
    if not _safe_is_dir(drm):
        return vendors
    vendor_map = {"0x10de": "NVIDIA", "0x1002": "AMD", "0x8086": "Intel"}
    try:
        cards = sorted(drm.glob("card[0-9]*"))
    except OSError:
        return vendors
    for card in cards:
        if "-" in card.name:
            continue
        vid = _read_text(card / "device" / "vendor").lower()
        label = vendor_map.get(vid, vid)
        if label and label not in vendors:
            vendors.append(label)
    return vendors


def _probe_vulkan_icds() -> list[str]:
    icds: list[str] = []
    for d in (Path("/usr/share/vulkan/icd.d"), Path("/etc/vulkan/icd.d")):
        if not _safe_is_dir(d):
            continue
        try:
            files = sorted(d.glob("*.json"))
        except OSError:
            continue
        for f in files:
            if f.name not in icds:
                icds.append(f.name)
    return icds


def probe_linux_system(distro_override: str | None = None) -> LinuxSnapshot:
    """Safely probe the local Linux system read-only (never calls sudo).

    On non-Linux systems (e.g. Windows), returns a preview snapshot populated with
    the chosen (or default 'cachyos') DistroProfile so commands can still be inspected.
    """
    override_id = (distro_override or "").strip().lower()
    if override_id == "auto":
        override_id = ""

    if not sys.platform.startswith("linux"):
        distro = DISTRO_PROFILES.get(override_id, DISTRO_PROFILES["cachyos"])
        pkgs = [
            PackageStatus(
                key=k,
                label=lbl,
                binary=bin_name,
                installed=False,
                path="",
                version="",
                package_name=distro.recommended_packages.get(k, bin_name),
                required_for=req,
                install_hint=(
                    distro.recommended_packages.get(k, bin_name)
                    if distro.is_immutable or distro.recommended_packages.get(k, bin_name).startswith(("flatpak ", "paru ", "sudo ", "pre-installed", "ujust", "managed", "check ", "requires ", "use "))
                    else f"{distro.install_prefix} {distro.recommended_packages.get(k, bin_name)}"
                ),
            )
            for k, lbl, bin_name, req in _PACKAGE_SPECS
        ]
        snap = LinuxSnapshot(
            is_linux=False,
            distro=distro,
            pretty_name=f"Preview Mode ({distro.name})",
            kernel_release="Not running on Linux",
            kernel_variant="generic",
            session_type="preview",
            desktop_env="N/A",
            packages=pkgs,
            proton_recommendation=recommend_proton_version([], distro.id, False),
        )
        snap.recommendations = build_linux_recommendations(snap)
        return snap

    os_release_text = _read_text(Path("/etc/os-release")) or _read_text(Path("/usr/lib/os-release"))
    os_info = parse_os_release(os_release_text)
    is_ostree = _safe_exists(Path("/run/ostree-booted"))
    is_steamos = _safe_exists(Path("/etc/steamos-release")) or _safe_exists(Path("/usr/bin/steamos-readonly"))
    distro = DISTRO_PROFILES[override_id] if override_id in DISTRO_PROFILES else detect_distro(os_release_text, is_ostree=is_ostree, is_steamos=is_steamos)

    try:
        kernel_release = os.uname().release
    except (AttributeError, OSError):
        kernel_release = platform.release()
    k_maj, k_min = parse_kernel_version(kernel_release)
    kernel_variant = classify_kernel_variant(kernel_release)
    kernel_supports_scx = (k_maj, k_min) >= (6, 12) or _safe_is_dir(Path("/sys/kernel/sched_ext"))
    has_ntsync = _safe_exists(Path("/dev/ntsync"))

    cmdline_raw = _read_text(Path("/proc/cmdline"))
    cmdline_tokens = parse_cmdline(cmdline_raw)

    cpuinfo = _read_text(Path("/proc/cpuinfo"))
    cpu_model_m = re.search(r"^model name\s*:\s*(.+)$", cpuinfo, flags=re.MULTILINE)
    cpu_model = cpu_model_m.group(1).strip() if cpu_model_m else ""
    vendor_m = re.search(r"^vendor_id\s*:\s*(.+)$", cpuinfo, flags=re.MULTILINE)
    raw_vendor = (vendor_m.group(1) if vendor_m else cpu_model).lower()
    if "amd" in raw_vendor or "ryzen" in raw_vendor:
        cpu_vendor = "amd"
    elif "intel" in raw_vendor or "core" in raw_vendor:
        cpu_vendor = "intel"
    else:
        cpu_vendor = "other"

    cpu_driver = _read_text(Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_driver"))
    cpu_governor = _read_text(Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"))

    meminfo = _read_text(Path("/proc/meminfo"))
    mem_m = re.search(r"^MemTotal:\s*(\d+)\s*kB", meminfo, flags=re.MULTILINE)
    ram_gb = round(int(mem_m.group(1)) / (1024 * 1024), 1) if mem_m else 0.0

    swaps = _read_text(Path("/proc/swaps"))
    zram_active = "zram" in swaps
    disk_swap_active = any(
        line.startswith("/dev/") and "zram" not in line
        for line in swaps.splitlines()[1:]
    )

    try:
        gpu_vendors = _probe_gpu_vendors()
    except Exception:
        gpu_vendors = []
    session_type = os.getenv("XDG_SESSION_TYPE", "").strip()
    desktop_env = os.getenv("XDG_CURRENT_DESKTOP", "").strip()

    try:
        packages = _probe_packages(distro)
    except Exception:
        packages = []
    try:
        sysctls = _audit_sysctls(zram_active)
    except Exception:
        sysctls = []
    kernel_params = analyze_kernel_params(cmdline_tokens, cpu_vendor, gpu_vendors, session_type, zram_active)
    try:
        proton_installs = discover_proton_installations()
    except Exception:
        proton_installs = []
    proton_rec = recommend_proton_version(proton_installs, distro.id, has_ntsync)
    try:
        vulkan_icds = _probe_vulkan_icds()
    except Exception:
        vulkan_icds = []
    try:
        active_power_daemons = _detect_active_power_daemons()
    except Exception:
        active_power_daemons = []
    try:
        io_schedulers = _detect_io_schedulers()
    except Exception:
        io_schedulers = []

    snap = LinuxSnapshot(
        is_linux=True,
        distro=distro,
        pretty_name=os_info.get("PRETTY_NAME") or distro.name,
        kernel_release=kernel_release,
        kernel_variant=kernel_variant,
        kernel_supports_scx=kernel_supports_scx,
        has_ntsync=has_ntsync,
        cmdline_raw=cmdline_raw,
        cmdline_tokens=cmdline_tokens,
        session_type=session_type,
        desktop_env=desktop_env,
        cpu_model=cpu_model,
        cpu_vendor=cpu_vendor,
        cpu_driver=cpu_driver,
        cpu_governor=cpu_governor,
        gpu_vendors=gpu_vendors,
        vulkan_icds=vulkan_icds,
        ram_gb=ram_gb,
        zram_active=zram_active,
        disk_swap_active=disk_swap_active,
        sched_ext_state=_read_text(Path("/sys/kernel/sched_ext/state")),
        sched_ext_ops=_read_text(Path("/sys/kernel/sched_ext/root/ops")),
        active_power_daemons=active_power_daemons,
        io_schedulers=io_schedulers,
        packages=packages,
        sysctls=sysctls,
        kernel_params=kernel_params,
        proton_installs=proton_installs,
        proton_recommendation=proton_rec,
    )
    snap.recommendations = build_linux_recommendations(snap)
    return snap


def format_linux_report(snap: LinuxSnapshot) -> str:
    """Format a concise human-readable diagnostic & recommendation report."""
    lines = [
        "OwlManager76 — Linux Multi-Distro Optimizer Report",
        "==================================================",
        f"Distro: {snap.pretty_name or snap.distro.name} (profile: {snap.distro.id}, immutable: {snap.distro.is_immutable})",
        f"Package Manager: {snap.distro.package_manager}",
        f"Kernel: {snap.kernel_release} (variant: {snap.kernel_variant}, sched_ext capable: {snap.kernel_supports_scx}, ntsync: {snap.has_ntsync})",
        f"Session: {snap.session_type or 'unknown'} / {snap.desktop_env or 'unknown'}",
        f"CPU: {snap.cpu_model or 'unknown'} ({snap.cpu_vendor}, driver: {snap.cpu_driver or 'n/a'}, governor: {snap.cpu_governor or 'n/a'})",
        f"GPUs: {', '.join(snap.gpu_vendors) or 'n/a'} | Vulkan ICDs: {', '.join(snap.vulkan_icds) or 'n/a'}",
        f"Memory: {snap.ram_gb} GiB | ZRAM: {snap.zram_active} | Disk Swap: {snap.disk_swap_active}",
        f"sched_ext: {snap.sched_ext_state or 'inactive'} ({snap.sched_ext_ops or 'none'})",
        f"Active Power Daemons: {', '.join(snap.active_power_daemons) or 'none'}",
        "",
        f"Distro Note: {snap.distro.notes}",
        "",
        "Proton Recommendation:",
        f"  Target: {snap.proton_recommendation.recommended_target}",
        f"  Best Installed: {snap.proton_recommendation.best_installed}",
        f"  Summary: {snap.proton_recommendation.headline}",
        "",
        "Packages:",
    ]
    for p in snap.packages:
        status = "INSTALLED" if p.installed else "MISSING"
        lines.append(f"  [{status}] {p.label} -> {p.install_hint}")

    if snap.cmdline_raw:
        lines.extend(["", f"Kernel cmdline: {snap.cmdline_raw}"])

    if snap.sysctls:
        lines.extend(["", "Sysctls:"])
        for s in snap.sysctls:
            lines.append(f"  [{s.status}] {s.key} = {s.current} (recommended: {s.recommended})")

    lines.extend(["", "Recommendations:"])
    for r in snap.recommendations:
        lines.extend([
            f"  [{r.severity} | {r.risk}] {r.category}: {r.title}",
            f"    Current: {r.current} -> Recommended: {r.recommended}",
            f"    Apply:   {(r.apply_cmd.splitlines() or [''])[0]}",
            f"    Revert:  {r.revert_cmd}",
        ])
    return "\n".join(lines) + "\n"
