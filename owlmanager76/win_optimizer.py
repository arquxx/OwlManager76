"""Thin Python IPC bridge and hardware-risk analyzer for OwlManager76.WindowsOptimizer.ps1.

All Windows probing, registry backup/restore, disk TRIM, and space reclaim logic stays
centralized in assets/tools/OwlManager76.WindowsOptimizer.ps1. This module provides
pure-Python diagnostic analyzers (BIOS age risks, RAM XMP mismatch, Resizable BAR
caveats, outdated drivers, prioritized findings), strict JSON envelope parsing, and
an async-safe subprocess / elevated COM ShellExecute wrapper.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from .crash_guard import find_powershell
from .logger import emit
from .paths import get_win_optimizer_rollback_file, safe_temp_dir

EXPECTED_SCHEMA_VERSION = "1.0.0"
SCRIPT_REL_PATH = Path("assets") / "tools" / "OwlManager76.WindowsOptimizer.ps1"

_JEDEC_FALLBACK_SPEEDS = frozenset({2133, 2400, 2666, 4800})
_VENDOR_SUPPORT_URLS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("asustek", "asus"), "https://www.asus.com/support/download-center/"),
    (("micro-star", "msi"), "https://www.msi.com/support"),
    (("gigabyte",), "https://www.gigabyte.com/Support"),
    (("asrock",), "https://www.asrock.com/support/"),
    (("hp", "hewlett-packard", "victus", "omen"), "https://support.hp.com/drivers"),
    (("lenovo",), "https://pcsupport.lenovo.com/"),
    (("dell", "alienware"), "https://www.dell.com/support/home/"),
    (("acer",), "https://www.acer.com/support"),
)


class OptimizerError(RuntimeError):
    """Raised when the Windows Optimizer engine fails or returns an error envelope."""


class OptimizerSchemaError(OptimizerError):
    """Raised when the JSON output is malformed or has an unexpected schemaVersion."""


@dataclass
class OsInfo:
    caption: str = ""
    version: str = ""
    build_number: str = ""


@dataclass
class PowerPlanInfo:
    guid: str = ""
    name: str = ""
    process_lasso_running: bool = False
    is_bitsum_plan: bool = False


@dataclass
class BiosAudit:
    bios_manufacturer: str = ""
    bios_version: str = ""
    smbios_version: str = ""
    release_date: str = ""
    age_days: int = -1
    board_vendor: str = ""
    board_model: str = ""
    board_version: str = ""
    system_vendor: str = ""
    system_model: str = ""
    severity: str = "INFO"  # OK | WARN | HIGH | CRITICAL
    headline: str = ""
    missing_items: list[str] = field(default_factory=list)
    support_url: str = ""
    checklist: list[str] = field(default_factory=list)

    @property
    def age_years(self) -> float:
        return round(self.age_days / 365.25, 1) if self.age_days >= 0 else -1.0


@dataclass
class RamStickInfo:
    slot: str = ""
    manufacturer: str = ""
    part_number: str = ""
    capacity_gb: float = 0.0
    speed_mhz: int = 0
    configured_clock_mhz: int = 0
    smbios_memory_type: int = 0


@dataclass
class RamAudit:
    sticks: list[RamStickInfo] = field(default_factory=list)
    total_gb: float = 0.0
    stick_count: int = 0
    xmp_likely_off: bool = False
    single_channel_warning: bool = False
    rated_mhz: int = 0
    running_mhz: int = 0
    severity: str = "OK"
    headline: str = ""
    detail: str = ""
    fix_steps: list[str] = field(default_factory=list)


@dataclass
class RebarAudit:
    status: str = "Unknown"  # Enabled | Disabled | Unknown
    bar_mb: int = 0
    gpus: list[str] = field(default_factory=list)
    detail: str = ""
    severity: str = "INFO"
    caveat: str = ""
    fix_steps: list[str] = field(default_factory=list)


@dataclass
class GpuSensorInfo:
    name: str = ""
    temp_c: int = 0
    clock_current_mhz: int = 0
    clock_max_mhz: int = 0
    power_watts: float = 0.0
    throttle_hex: str = ""
    throttle_reasons: list[str] = field(default_factory=list)


@dataclass
class DiskSensorInfo:
    friendly_name: str = ""
    media_type: str = ""
    health_status: str = ""
    temperature_c: int | None = None
    wear_percent: int | None = None
    read_errors_total: int | None = None


@dataclass
class ThermalAudit:
    cpu_name: str = ""
    cpu_current_mhz: int = 0
    cpu_max_mhz: int = 0
    cpu_load_percent: int = 0
    gpus: list[GpuSensorInfo] = field(default_factory=list)
    thermal_zones: list[tuple[str, float]] = field(default_factory=list)
    cpu_throttle_events_7d: int = 0
    cpu_throttle_latest_utc: str = ""
    disks: list[DiskSensorInfo] = field(default_factory=list)


@dataclass
class DriverWarning:
    device_name: str = ""
    device_class: str = ""
    provider: str = ""
    version: str = ""
    driver_date: str = ""
    age_days: int = 0
    severity: str = "WARN"  # WARN | HIGH
    impact: str = ""
    remediation: str = ""

    @property
    def age_years(self) -> float:
        return round(self.age_days / 365.25, 1)


@dataclass
class DeviceError:
    name: str = ""
    pnp_class: str = ""
    status: str = ""
    error_code: int = 0
    hint: str = ""


@dataclass
class DiskVolumeInfo:
    drive_letter: str = ""
    label: str = ""
    file_system: str = ""
    drive_type: str = ""
    size_gb: float = 0.0
    free_gb: float = 0.0
    health_status: str = ""
    trim_safe: bool = False
    protected_reason: str = ""


@dataclass
class DirSizeEntry:
    name: str = ""
    path: str = ""
    size_bytes: int = 0
    size_gb: float = 0.0
    percent_of_parent: float = 0.0


@dataclass
class ReclaimEstimates:
    user_temp_gb: float = 0.0
    windows_temp_gb: float = 0.0
    windows_update_cache_gb: float = 0.0
    hiberfil_gb: float = 0.0


@dataclass
class DnsAdapterStatus:
    interface_index: int = 0
    name: str = ""
    description: str = ""
    is_primary: bool = False
    ipv4_servers: list[str] = field(default_factory=list)
    ipv6_servers: list[str] = field(default_factory=list)
    doh_enabled: bool = False
    doh_registered: bool = False
    doh_template: str = ""
    auto_doh_policy: bool = False


DNS_PROVIDERS: dict[str, dict[str, Any]] = {
    "Cloudflare": {
        "label": "Cloudflare (1.1.1.1 — Fast & Private)",
        "ipv4": ["1.1.1.1", "1.0.0.1"],
        "ipv6": ["2606:4700:4700::1111", "2606:4700:4700::1001"],
        "doh": "https://cloudflare-dns.com/dns-query",
    },
    "AdGuard": {
        "label": "AdGuard DNS (94.140.14.14 — Blocks Ads/Trackers)",
        "ipv4": ["94.140.14.14", "94.140.15.15"],
        "ipv6": ["2a10:50c0::ad1:ff", "2a10:50c0::ad2:ff"],
        "doh": "https://dns.adguard-dns.com/dns-query",
    },
    "Quad9": {
        "label": "Quad9 (9.9.9.9 — Malware Blocking)",
        "ipv4": ["9.9.9.9", "149.112.112.112"],
        "ipv6": ["2620:fe::fe", "2620:fe::9"],
        "doh": "https://dns.quad9.net/dns-query",
    },
    "Google": {
        "label": "Google Public DNS (8.8.8.8 — Global Reliability)",
        "ipv4": ["8.8.8.8", "8.8.4.4"],
        "ipv6": ["2001:4860:4860::8888", "2001:4860:4860::8844"],
        "doh": "https://dns.google/dns-query",
    },
    "DHCP": {
        "label": "Automatic (ISP / Router DHCP)",
        "ipv4": [],
        "ipv6": [],
        "doh": "",
    },
}


@dataclass
class TweakStatus:
    id: str = ""
    group: str = ""
    label: str = ""
    applied: bool = False
    current: str = ""
    risk: str = "safe"
    requires_admin: bool = False
    needs_reboot: bool = False
    needs_explorer_restart: bool = False
    revert: str = ""
    description: str = ""


@dataclass
class FindingCard:
    severity: str  # CRITICAL | HIGH | WARN | OK
    category: str
    headline: str
    detail: str


@dataclass
class OptimizerSnapshot:
    is_admin: bool = False
    timestamp_utc: str = ""
    os_info: OsInfo = field(default_factory=OsInfo)
    power_plan: PowerPlanInfo = field(default_factory=PowerPlanInfo)
    bios: BiosAudit = field(default_factory=BiosAudit)
    ram: RamAudit = field(default_factory=RamAudit)
    rebar: RebarAudit = field(default_factory=RebarAudit)
    thermals: ThermalAudit = field(default_factory=ThermalAudit)
    outdated_drivers: list[DriverWarning] = field(default_factory=list)
    old_2yr_driver_count: int = 0
    old_4yr_driver_count: int = 0
    device_errors: list[DeviceError] = field(default_factory=list)
    volumes: list[DiskVolumeInfo] = field(default_factory=list)
    dns_adapters: list[DnsAdapterStatus] = field(default_factory=list)
    trim_enabled: bool | None = None
    reclaim_estimates: ReclaimEstimates = field(default_factory=ReclaimEstimates)
    tweaks: list[TweakStatus] = field(default_factory=list)
    pending_rollback_count: int = 0
    audit_trace: list[dict[str, Any]] = field(default_factory=list)
    findings: list[FindingCard] = field(default_factory=list)


@dataclass
class OptimizerActionPlan:
    id: str = ""
    label: str = ""
    current: str = ""
    apply: str = ""
    revert: str = ""
    risk: str = "safe"
    requires_admin: bool = False
    needs_reboot: bool = False
    needs_explorer_restart: bool = False


@dataclass
class OptimizerActionResult:
    ok: bool = True
    action: str = ""
    dry_run: bool = False
    is_admin: bool = False
    planned_actions: list[OptimizerActionPlan] = field(default_factory=list)
    applied: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    audit_trace: list[dict[str, Any]] = field(default_factory=list)


# ── Path helpers ────────────────────────────────────────────────────────────


def resolve_optimizer_script_path() -> Path:
    """Locate the bundled OwlManager76.WindowsOptimizer.ps1 independent of CWD."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / SCRIPT_REL_PATH)
    candidates.append(Path(__file__).resolve().parent.parent / SCRIPT_REL_PATH)
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "_internal" / SCRIPT_REL_PATH)
        candidates.append(exe_dir / SCRIPT_REL_PATH)
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    searched = ", ".join(str(c) for c in candidates)
    raise OptimizerError(f"Bundled Windows Optimizer script not found. Searched: {searched}")


def vendor_bios_support_url(board_vendor: str, board_model: str, system_vendor: str = "", system_model: str = "") -> str:
    """Return the official vendor support page or a targeted BIOS download search URL."""
    hay = f"{board_vendor} {system_vendor} {system_model}".lower()
    for needles, url in _VENDOR_SUPPORT_URLS:
        if any(n in hay for n in needles):
            return url
    query = " ".join(p for p in (board_vendor, board_model, "BIOS update download") if p).strip()
    return f"https://www.google.com/search?q={quote_plus(query or 'motherboard BIOS update')}"


# ── Pure-Python diagnostic intelligence ─────────────────────────────────────


def analyze_bios_risks(
    bios_version: str,
    release_date: str,
    board_vendor: str,
    board_model: str,
    age_days: int,
    *,
    bios_manufacturer: str = "",
    smbios_version: str = "",
    board_version: str = "",
    system_vendor: str = "",
    system_model: str = "",
) -> BiosAudit:
    """Build an age-tiered BIOS risk analysis with vivid missing-fixes list and update guide."""
    years = age_days / 365.25 if age_days >= 0 else -1.0
    support_url = vendor_bios_support_url(board_vendor, board_model, system_vendor, system_model)
    checklist = [
        "1. Verify exact motherboard / laptop model and PCB revision before downloading.",
        "2. Check BitLocker status (`manage-bde -status`) and back up your 48-digit recovery key.",
        "3. Format a small USB flash drive as FAT32 (or use the vendor's official Windows flash tool for laptops).",
        "4. Connect AC power (mandatory on laptops) and close all background apps and games.",
        "5. Enter BIOS flash utility (EZ Flash / M-Flash / Q-Flash / Instant Flash) — never unplug or power off.",
        "6. After flashing, BIOS resets to defaults: re-enable XMP/DOCP/EXPO and Resizable BAR + Above 4G Decoding.",
    ]

    if age_days < 0:
        severity = "INFO"
        headline = "BIOS release date could not be determined."
        missing = ["Verify your BIOS date manually in `msinfo32` or the vendor support page."]
    elif years >= 4.0:
        severity = "CRITICAL"
        headline = f"CRITICAL: BIOS is {years:.1f} years old ({release_date}) — major security, stability & performance fixes are missing."
        missing = [
            "CPU microcode & firmware security patches: missing mitigations for critical vulnerabilities such as Sinkclose (AMD SMM), Zenbleed, Inception, Downfall, and Intel/AMD branch-prediction flaws.",
            "fTPM / AGESA / Intel ME stutter fixes: older firmware causes periodic 1–2 second micro-stutters and frame-time spikes directly noticeable in Fallout 76.",
            "DDR4 / DDR5 memory training & XMP/EXPO stability improvements (fixes cold-boot failures and unstable rated MHz).",
            "Resizable BAR (ReBAR) / Smart Access Memory support or updated BAR allocation fixes for modern GPUs.",
            "Windows 11 24H2+, Secure Boot DB/KEK certificate updates (2023 UEFI CA rollout), and Modern Standby / S3 sleep bug fixes.",
            "Updated thermal fan curves, voltage/power-limit tables, and newer CPU/NVMe/Wi-Fi compatibility tables.",
        ]
    elif years >= 2.0:
        severity = "HIGH"
        headline = f"HIGH: BIOS is {years:.1f} years old ({release_date}) — likely missing security, AGESA/ME, and XMP/ReBAR updates."
        missing = [
            "Recent CPU microcode & UEFI Secure Boot certificate updates.",
            "AGESA / Intel ME stability, fTPM stutter, and USB dropout fixes.",
            "Improved RAM compatibility (XMP/DOCP/EXPO) and newer GPU/NVMe compatibility.",
            "Updated power management, sleep/wake stability, and thermal fan profiles.",
        ]
    elif years >= 1.0:
        severity = "WARN"
        headline = f"BIOS is {years:.1f} years old ({release_date}) — check vendor page for newer microcode or stability releases."
        missing = [
            "Check vendor release notes for newer security patches or game/stability fixes.",
        ]
    else:
        severity = "OK"
        headline = f"BIOS is up to date ({age_days} days old, released {release_date})."
        missing = []

    return BiosAudit(
        bios_manufacturer=bios_manufacturer,
        bios_version=bios_version,
        smbios_version=smbios_version,
        release_date=release_date,
        age_days=age_days,
        board_vendor=board_vendor,
        board_model=board_model,
        board_version=board_version,
        system_vendor=system_vendor,
        system_model=system_model,
        severity=severity,
        headline=headline,
        missing_items=missing,
        support_url=support_url,
        checklist=checklist,
    )


def analyze_ram_xmp(raw_sticks: list[dict[str, Any]]) -> RamAudit:
    """Detect RAM XMP/DOCP/EXPO off (rated > configured speed or JEDEC fallback) and single-channel mode."""
    sticks: list[RamStickInfo] = []
    for s in raw_sticks:
        if not isinstance(s, dict):
            continue
        sticks.append(
            RamStickInfo(
                slot=str(s.get("slot") or ""),
                manufacturer=str(s.get("manufacturer") or ""),
                part_number=str(s.get("partNumber") or ""),
                capacity_gb=float(s.get("capacityGb") or 0.0),
                speed_mhz=int(s.get("speedMhz") or 0),
                configured_clock_mhz=int(s.get("configuredClockMhz") or 0),
                smbios_memory_type=int(s.get("smbiosMemoryType") or 0),
            )
        )
    count = len(sticks)
    total_gb = round(sum(st.capacity_gb for st in sticks), 1)
    rated = max((st.speed_mhz for st in sticks), default=0)
    running_vals = [st.configured_clock_mhz for st in sticks if st.configured_clock_mhz > 0]
    running = min(running_vals) if running_vals else rated

    xmp_off = any(
        (st.configured_clock_mhz > 0 and st.speed_mhz > st.configured_clock_mhz)
        or (st.configured_clock_mhz in _JEDEC_FALLBACK_SPEEDS and st.speed_mhz > st.configured_clock_mhz)
        for st in sticks
    )
    single_channel = count == 1 and total_gb > 0

    fix_steps: list[str] = []
    if xmp_off:
        severity = "HIGH"
        lost = rated - running
        headline = f"XMP / DOCP / EXPO appears OFF: RAM rated at {rated} MHz but running at {running} MHz (-{lost} MHz)."
        detail = (
            "Your memory is likely running at safe JEDEC fallback speed, leaving significant CPU frame-time "
            "and 1% low performance on the table in Fallout 76."
        )
        fix_steps = [
            "1. Reboot and enter BIOS/UEFI (Del / F2 / F10).",
            "2. Locate 'XMP' (Intel), 'DOCP' / 'EXPO' (AMD) under Memory / AI Tweaker / OC.",
            "3. Enable Profile 1, save & exit (F10).",
            "4. Note: Some locked OEM laptops do not expose XMP — check vendor BIOS release notes.",
        ]
    elif single_channel:
        severity = "WARN"
        headline = f"Single-channel RAM detected (1 x {total_gb:g} GB stick) — half the memory bandwidth."
        detail = "Adding a matching second stick enables dual-channel mode and strongly boosts 1% lows."
        fix_steps = ["Install a second matching DDR stick (same capacity, speed, and timings) in the dual-channel slot."]
    elif count == 0:
        severity = "INFO"
        headline = "RAM module details unavailable."
        detail = "WMI did not return Win32_PhysicalMemory records."
    else:
        severity = "OK"
        headline = f"RAM running at {running} MHz across {count} stick(s) ({total_gb:g} GB total)."
        detail = "Configured speed matches reported module speed."

    return RamAudit(
        sticks=sticks,
        total_gb=total_gb,
        stick_count=count,
        xmp_likely_off=xmp_off,
        single_channel_warning=single_channel,
        rated_mhz=rated,
        running_mhz=running,
        severity=severity,
        headline=headline,
        detail=detail,
        fix_steps=fix_steps,
    )


def analyze_rebar(rebar_raw: dict[str, Any]) -> RebarAudit:
    """Analyze Resizable BAR / Smart Access Memory status and provide BIOS enable steps."""
    status = str(rebar_raw.get("status") or "Unknown")
    bar_mb = int(rebar_raw.get("barMb") or 0)
    gpus = [str(g) for g in (rebar_raw.get("gpus") or []) if g]
    detail = str(rebar_raw.get("detail") or "")

    if status == "Disabled":
        return RebarAudit(
            status="Disabled",
            bar_mb=bar_mb,
            gpus=gpus,
            detail=detail,
            severity="HIGH",
            caveat=(
                "Resizable BAR is OFF: the CPU can only address your GPU VRAM in legacy 256 MB chunks instead "
                "of the full framebuffer, which can hurt texture streaming and 1% low frame times."
            ),
            fix_steps=[
                "1. Confirm your OS drive uses GPT / UEFI boot (not Legacy CSM).",
                "2. Enter BIOS/UEFI -> Advanced / PCI Subsystem Settings.",
                "3. Disable CSM (Compatibility Support Module).",
                "4. Enable 'Above 4G Decoding', then set 'Resize BAR Support' (or SAM) to Enabled / Auto.",
                "5. Verify in NVIDIA Control Panel -> System Information ('Resizable BAR: Yes').",
            ],
        )
    if status == "Enabled":
        return RebarAudit(
            status="Enabled",
            bar_mb=bar_mb,
            gpus=gpus,
            detail=detail,
            severity="OK",
            caveat="Full GPU VRAM BAR window is active.",
            fix_steps=[],
        )
    return RebarAudit(
        status="Unknown",
        bar_mb=bar_mb,
        gpus=gpus,
        detail=detail or "Could not confirm Resizable BAR status automatically.",
        severity="INFO",
        caveat="Check NVIDIA Control Panel -> System Information or AMD Adrenalin -> Performance -> Tuning.",
        fix_steps=[],
    )


def _driver_impact_hint(device_class: str, age_years: float) -> tuple[str, str]:
    cls = device_class.lower()
    if cls == "net":
        return (
            f"Network/Wi-Fi driver is {age_years:.1f}y old — risks packet drops, high ping spikes, WPA3 bugs, and sleep disconnects.",
            "Update Wi-Fi/LAN driver from Intel, Realtek, MediaTek, or your motherboard/laptop vendor.",
        )
    if cls == "display":
        return (
            f"GPU display driver is {age_years:.1f}y old — missing shader optimizations, bug fixes, and DX11/DX12 stability patches.",
            "Install the latest WHQL driver from NVIDIA, AMD, or Intel (clean install recommended).",
        )
    if cls == "media":
        return (
            f"Audio driver is {age_years:.1f}y old — can trigger crackles, DPC latency spikes, or disconnect crashes.",
            "Update audio driver from Realtek / vendor support page.",
        )
    if cls == "bluetooth":
        return (
            f"Bluetooth driver is {age_years:.1f}y old — risks controller/headset dropouts and wake issues.",
            "Update Bluetooth driver alongside your Wi-Fi card driver.",
        )
    if cls in ("scsiadapter", "diskdrive"):
        return (
            f"Storage driver is {age_years:.1f}y old — may miss NVMe latency or power-state fixes.",
            "Check vendor NVMe/chipset storage driver updates (keep standard Microsoft nvme driver if no vendor update).",
        )
    return (
        f"{device_class} driver is {age_years:.1f}y old — review chipset/vendor updates if you see instability.",
        "Check motherboard/laptop chipset package or Windows Update -> Optional Updates.",
    )


def _pnp_error_hint(code: int) -> str:
    hints = {
        1: "Device not configured correctly — reinstall driver.",
        10: "Device cannot start — driver conflict or power failure.",
        14: "Restart required to finish driver setup.",
        22: "Device is disabled in Device Manager.",
        28: "Drivers are not installed — run Windows Update or vendor installer.",
        31: "Device not working properly — reinstall or roll back driver.",
        43: "Hardware/driver reported failure (Code 43) — reinstall GPU/chipset driver or inspect hardware.",
    }
    return hints.get(code, f"Windows Device Manager error code {code} — inspect in devmgmt.msc.")


def analyze_drivers_and_devices(
    raw_drivers: list[dict[str, Any]],
    raw_errors: list[dict[str, Any]],
) -> tuple[list[DriverWarning], list[DeviceError]]:
    """Classify outdated drivers (>= 2y WARN, >= 4y HIGH) and unresolved PnP error devices."""
    warnings: list[DriverWarning] = []
    for d in raw_drivers:
        if not isinstance(d, dict):
            continue
        age_days = int(d.get("ageDays") or 0)
        if age_days < 730:
            continue
        dev_cls = str(d.get("deviceClass") or "")
        age_years = age_days / 365.25
        severity = "HIGH" if age_days >= 1460 else "WARN"
        impact, remediation = _driver_impact_hint(dev_cls, age_years)
        warnings.append(
            DriverWarning(
                device_name=str(d.get("deviceName") or ""),
                device_class=dev_cls,
                provider=str(d.get("provider") or ""),
                version=str(d.get("version") or ""),
                driver_date=str(d.get("driverDate") or ""),
                age_days=age_days,
                severity=severity,
                impact=impact,
                remediation=remediation,
            )
        )
    warnings.sort(key=lambda w: w.age_days, reverse=True)

    errors: list[DeviceError] = []
    for e in raw_errors:
        if not isinstance(e, dict):
            continue
        code = int(e.get("errorCode") or 0)
        errors.append(
            DeviceError(
                name=str(e.get("name") or ""),
                pnp_class=str(e.get("pnpClass") or ""),
                status=str(e.get("status") or ""),
                error_code=code,
                hint=_pnp_error_hint(code),
            )
        )
    return warnings, errors


def build_findings(snap: OptimizerSnapshot) -> list[FindingCard]:
    """Synthesize prioritized actionable caveats across BIOS, RAM, ReBAR, thermals, drivers, and storage."""
    findings: list[FindingCard] = []

    if snap.bios.severity in ("CRITICAL", "HIGH", "WARN"):
        findings.append(
            FindingCard(
                severity=snap.bios.severity,
                category="BIOS",
                headline=snap.bios.headline,
                detail=f"{snap.bios.board_vendor} {snap.bios.board_model} — BIOS {snap.bios.bios_version} ({snap.bios.release_date}).",
            )
        )

    if snap.ram.xmp_likely_off or snap.ram.single_channel_warning:
        findings.append(
            FindingCard(
                severity=snap.ram.severity,
                category="RAM / XMP",
                headline=snap.ram.headline,
                detail=snap.ram.detail,
            )
        )

    if snap.rebar.status == "Disabled":
        findings.append(
            FindingCard(
                severity="HIGH",
                category="Resizable BAR",
                headline="Resizable BAR is OFF (256 MB legacy BAR window detected).",
                detail=snap.rebar.caveat,
            )
        )

    for g in snap.thermals.gpus:
        if g.temp_c >= 87 or any("Thermal" in r for r in g.throttle_reasons):
            findings.append(
                FindingCard(
                    severity="HIGH",
                    category="Thermal",
                    headline=f"GPU {g.name} running hot or throttling ({g.temp_c} °C).",
                    detail="Active throttle flags: " + (", ".join(g.throttle_reasons) or "high temp >= 87 °C"),
                )
            )

    if snap.thermals.cpu_throttle_events_7d > 0:
        findings.append(
            FindingCard(
                severity="WARN",
                category="Throttling",
                headline=f"Windows logged {snap.thermals.cpu_throttle_events_7d} CPU power/thermal limit event(s) in the last 7 days (Event ID 37).",
                detail="Check laptop cooling pad, fan curves, dust buildup, or thermal paste.",
            )
        )

    if snap.device_errors:
        findings.append(
            FindingCard(
                severity="HIGH",
                category="Device Error",
                headline=f"{len(snap.device_errors)} unresolved Device Manager error(s) detected.",
                detail=", ".join(e.name for e in snap.device_errors[:3]),
            )
        )

    old_4yr = [d for d in snap.outdated_drivers if d.age_days >= 1460]
    if old_4yr:
        sample = old_4yr[0]
        findings.append(
            FindingCard(
                severity="HIGH",
                category="Drivers",
                headline=f"{len(old_4yr)} driver(s) are 4+ years old (oldest: {sample.device_name}, {sample.age_years:.1f}y).",
                detail=sample.impact,
            )
        )
    elif snap.outdated_drivers:
        findings.append(
            FindingCard(
                severity="WARN",
                category="Drivers",
                headline=f"{len(snap.outdated_drivers)} driver(s) are 2–4 years old.",
                detail="Review the Drivers tab for Wi-Fi, GPU, Audio, or Chipset updates.",
            )
        )

    for v in snap.volumes:
        if v.size_gb > 0 and (v.drive_letter or "").upper() != "K":
            used_pct = ((v.size_gb - v.free_gb) / v.size_gb) * 100.0
            if used_pct >= 80.0:
                sev = "CRITICAL" if used_pct >= 90.0 else "HIGH"
                findings.append(
                    FindingCard(
                        severity=sev,
                        category="Disk Space",
                        headline=f"Drive {v.drive_letter}: is {used_pct:.0f}% full ({v.free_gb:.1f} GB free of {v.size_gb:.1f} GB).",
                        detail="Run Temp cleanup, SSD TRIM, and loosen up disk space (Disks & Space Reclaim tab) to prevent slowdown and SSD wear.",
                    )
                )

    if snap.dns_adapters and not any(a.doh_enabled for a in snap.dns_adapters if a.is_primary or len(snap.dns_adapters) == 1):
        findings.append(
            FindingCard(
                severity="INFO",
                category="Encrypted DNS",
                headline="Active network DNS is not using SSL/TLS encryption (DoH).",
                detail="Switch to Cloudflare, AdGuard, Quad9, or Google DNS-over-HTTPS in the Performance & Shell tab.",
            )
        )

    if snap.trim_enabled is False:
        findings.append(
            FindingCard(
                severity="WARN",
                category="Storage",
                headline="OS SSD TRIM (DisableDeleteNotify) appears disabled.",
                detail="Re-enabling TRIM preserves SSD write speeds and longevity.",
            )
        )

    if snap.power_plan.process_lasso_running or snap.power_plan.is_bitsum_plan:
        findings.append(
            FindingCard(
                severity="WARN",
                category="Power Plan",
                headline=f"Process Lasso / Bitsum plan detected ({snap.power_plan.name}).",
                detail="Check Process Lasso power-switching rules before changing Windows power plans.",
            )
        )

    if not findings:
        findings.append(
            FindingCard(
                severity="OK",
                category="System Health",
                headline="No critical hardware, BIOS, XMP, ReBAR, thermal, or driver caveats detected.",
                detail="Review the Performance & Shell tab for optional reversible optimizations.",
            )
        )

    order = {"CRITICAL": 0, "HIGH": 1, "WARN": 2, "INFO": 3, "OK": 4}
    findings.sort(key=lambda f: order.get(f.severity, 9))
    return findings


# ── Envelope & snapshot parsers ─────────────────────────────────────────────


def parse_envelope(raw_json: str) -> dict[str, Any]:
    """Validate strict JSON envelope and schemaVersion."""
    text = (raw_json or "").strip()
    if not text:
        raise OptimizerSchemaError("Windows Optimizer returned empty output.")
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        raise OptimizerSchemaError(f"Malformed JSON from Windows Optimizer: {exc}") from exc
    if not isinstance(obj, dict):
        raise OptimizerSchemaError("Windows Optimizer envelope must be a JSON object.")
    ver = str(obj.get("schemaVersion") or "")
    if ver != EXPECTED_SCHEMA_VERSION:
        raise OptimizerSchemaError(
            f"Unsupported Windows Optimizer schemaVersion {ver!r} (expected {EXPECTED_SCHEMA_VERSION!r})."
        )
    return obj


def parse_snapshot(envelope: dict[str, Any]) -> OptimizerSnapshot:
    """Convert a validated Scan JSON envelope into an OptimizerSnapshot."""
    if not envelope.get("ok"):
        raise OptimizerError(str(envelope.get("error") or "Scan failed."))
    data = envelope.get("data") or {}
    if not isinstance(data, dict):
        raise OptimizerSchemaError("Scan data must be a JSON object.")

    os_raw = data.get("os") or {}
    pp_raw = data.get("powerPlan") or {}
    bios_raw = data.get("bios") or {}
    th_raw = data.get("thermals") or {}
    drv_raw = data.get("drivers") or {}
    st_raw = data.get("storage") or {}
    rc_raw = data.get("reclaimEstimates") or {}

    bios = analyze_bios_risks(
        bios_version=str(bios_raw.get("biosVersion") or ""),
        release_date=str(bios_raw.get("releaseDate") or ""),
        board_vendor=str(bios_raw.get("boardVendor") or ""),
        board_model=str(bios_raw.get("boardModel") or ""),
        age_days=int(bios_raw.get("ageDays") if bios_raw.get("ageDays") is not None else -1),
        bios_manufacturer=str(bios_raw.get("biosManufacturer") or ""),
        smbios_version=str(bios_raw.get("smbiosVersion") or ""),
        board_version=str(bios_raw.get("boardVersion") or ""),
        system_vendor=str(bios_raw.get("systemVendor") or ""),
        system_model=str(bios_raw.get("systemModel") or ""),
    )
    ram = analyze_ram_xmp(list(data.get("ramSticks") or []))
    rebar = analyze_rebar(dict(data.get("rebar") or {}))

    gpus = [
        GpuSensorInfo(
            name=str(g.get("name") or ""),
            temp_c=int(g.get("tempC") or 0),
            clock_current_mhz=int(g.get("clockCurrentMhz") or 0),
            clock_max_mhz=int(g.get("clockMaxMhz") or 0),
            power_watts=float(g.get("powerWatts") or 0.0),
            throttle_hex=str(g.get("throttleHex") or ""),
            throttle_reasons=[str(r) for r in (g.get("throttleReasons") or []) if r],
        )
        for g in (th_raw.get("gpus") or [])
        if isinstance(g, dict)
    ]
    zones = [
        (str(z.get("name") or ""), float(z.get("tempC") or 0.0))
        for z in (th_raw.get("thermalZones") or [])
        if isinstance(z, dict)
    ]
    disk_sensors = [
        DiskSensorInfo(
            friendly_name=str(d.get("friendlyName") or ""),
            media_type=str(d.get("mediaType") or ""),
            health_status=str(d.get("healthStatus") or ""),
            temperature_c=int(d["temperatureC"]) if d.get("temperatureC") is not None else None,
            wear_percent=int(d["wearPercent"]) if d.get("wearPercent") is not None else None,
            read_errors_total=int(d["readErrorsTotal"]) if d.get("readErrorsTotal") is not None else None,
        )
        for d in (th_raw.get("disks") or [])
        if isinstance(d, dict)
    ]
    thermals = ThermalAudit(
        cpu_name=str(th_raw.get("cpuName") or ""),
        cpu_current_mhz=int(th_raw.get("cpuCurrentMhz") or 0),
        cpu_max_mhz=int(th_raw.get("cpuMaxMhz") or 0),
        cpu_load_percent=int(th_raw.get("cpuLoadPercent") or 0),
        gpus=gpus,
        thermal_zones=zones,
        cpu_throttle_events_7d=int(th_raw.get("cpuThrottleEvents7d") or 0),
        cpu_throttle_latest_utc=str(th_raw.get("cpuThrottleLatestUtc") or ""),
        disks=disk_sensors,
    )

    outdated_drivers, device_errors = analyze_drivers_and_devices(
        list(drv_raw.get("outdatedDrivers") or []),
        list(drv_raw.get("deviceErrors") or []),
    )

    volumes = [
        DiskVolumeInfo(
            drive_letter=str(v.get("driveLetter") or ""),
            label=str(v.get("label") or ""),
            file_system=str(v.get("fileSystem") or ""),
            drive_type=str(v.get("driveType") or ""),
            size_gb=float(v.get("sizeGb") or 0.0),
            free_gb=float(v.get("freeGb") or 0.0),
            health_status=str(v.get("healthStatus") or ""),
            trim_safe=bool(v.get("trimSafe")),
            protected_reason=str(v.get("protectedReason") or ""),
        )
        for v in (st_raw.get("volumes") or [])
        if isinstance(v, dict)
    ]

    dns_adapters = [
        DnsAdapterStatus(
            interface_index=int(a.get("interfaceIndex") or 0),
            name=str(a.get("name") or ""),
            description=str(a.get("description") or ""),
            is_primary=bool(a.get("isPrimary")),
            ipv4_servers=[str(s) for s in (a.get("ipv4Servers") or []) if s],
            ipv6_servers=[str(s) for s in (a.get("ipv6Servers") or []) if s],
            doh_enabled=bool(a.get("dohEnabled")),
            doh_registered=bool(a.get("dohRegistered")),
            doh_template=str(a.get("dohTemplate") or ""),
            auto_doh_policy=bool(a.get("autoDohPolicy")),
        )
        for a in (data.get("dnsStatus") or [])
        if isinstance(a, dict)
    ]

    tweaks = [
        TweakStatus(
            id=str(t.get("id") or ""),
            group=str(t.get("group") or ""),
            label=str(t.get("label") or ""),
            applied=bool(t.get("applied")),
            current=str(t.get("current") or ""),
            risk=str(t.get("risk") or "safe"),
            requires_admin=bool(t.get("requiresAdmin")),
            needs_reboot=bool(t.get("needsReboot")),
            needs_explorer_restart=bool(t.get("needsExplorerRestart")),
            revert=str(t.get("revert") or ""),
            description=str(t.get("description") or ""),
        )
        for t in (data.get("tweaks") or [])
        if isinstance(t, dict)
    ]

    snap = OptimizerSnapshot(
        is_admin=bool(envelope.get("isAdmin")),
        timestamp_utc=str(envelope.get("timestampUtc") or ""),
        os_info=OsInfo(
            caption=str(os_raw.get("caption") or ""),
            version=str(os_raw.get("version") or ""),
            build_number=str(os_raw.get("buildNumber") or ""),
        ),
        power_plan=PowerPlanInfo(
            guid=str(pp_raw.get("guid") or ""),
            name=str(pp_raw.get("name") or ""),
            process_lasso_running=bool(pp_raw.get("processLassoRunning")),
            is_bitsum_plan=bool(pp_raw.get("isBitsumPlan")),
        ),
        bios=bios,
        ram=ram,
        rebar=rebar,
        thermals=thermals,
        outdated_drivers=outdated_drivers,
        old_2yr_driver_count=int(drv_raw.get("old2YrCount") or len(outdated_drivers)),
        old_4yr_driver_count=int(drv_raw.get("old4YrCount") or sum(1 for d in outdated_drivers if d.age_days >= 1460)),
        device_errors=device_errors,
        volumes=volumes,
        dns_adapters=dns_adapters,
        trim_enabled=st_raw.get("trimEnabled") if isinstance(st_raw.get("trimEnabled"), bool) else None,
        reclaim_estimates=ReclaimEstimates(
            user_temp_gb=float(rc_raw.get("userTempGb") or 0.0),
            windows_temp_gb=float(rc_raw.get("windowsTempGb") or 0.0),
            windows_update_cache_gb=float(rc_raw.get("windowsUpdateCacheGb") or 0.0),
            hiberfil_gb=float(rc_raw.get("hiberfilGb") or 0.0),
        ),
        tweaks=tweaks,
        pending_rollback_count=int(data.get("pendingRollbackCnt") or 0),
        audit_trace=list(envelope.get("auditTrace") or []),
    )
    snap.findings = build_findings(snap)
    return snap


def parse_action_result(envelope: dict[str, Any]) -> OptimizerActionResult:
    if not envelope.get("ok"):
        raise OptimizerError(str(envelope.get("error") or "Optimizer action failed."))
    data = envelope.get("data") or {}
    planned = [
        OptimizerActionPlan(
            id=str(p.get("id") or ""),
            label=str(p.get("label") or ""),
            current=str(p.get("current") or ""),
            apply=str(p.get("apply") or ""),
            revert=str(p.get("revert") or ""),
            risk=str(p.get("risk") or "safe"),
            requires_admin=bool(p.get("requiresAdmin")),
            needs_reboot=bool(p.get("needsReboot")),
            needs_explorer_restart=bool(p.get("needsExplorerRestart")),
        )
        for p in (data.get("plannedActions") or [])
        if isinstance(p, dict)
    ]
    return OptimizerActionResult(
        ok=True,
        action=str(envelope.get("action") or ""),
        dry_run=bool(envelope.get("dryRun")),
        is_admin=bool(envelope.get("isAdmin")),
        planned_actions=planned,
        applied=[str(x) for x in (data.get("applied") or [])],
        skipped=[str(x) for x in (data.get("skipped") or [])],
        audit_trace=list(envelope.get("auditTrace") or []),
    )


def format_text_report(snap: OptimizerSnapshot) -> str:
    """Build a human-readable diagnostic report for export."""
    lines = [
        "OwlManager76 — Windows Optimizer Report",
        f"Timestamp (UTC): {snap.timestamp_utc}",
        f"OS: {snap.os_info.caption} (Build {snap.os_info.build_number}, {snap.os_info.version})",
        f"Admin: {snap.is_admin}",
        f"Power Plan: {snap.power_plan.name} ({snap.power_plan.guid})",
        "",
        "== Prioritized Caveats & Findings ==",
    ]
    for f in snap.findings:
        lines.append(f"[{f.severity}] ({f.category}) {f.headline} — {f.detail}")
    lines += [
        "",
        "== BIOS & Motherboard ==",
        f"Board: {snap.bios.board_vendor} {snap.bios.board_model} (rev {snap.bios.board_version})",
        f"BIOS: {snap.bios.bios_version} ({snap.bios.release_date}, {snap.bios.age_years:.1f}y old) [{snap.bios.severity}]",
        f"Support URL: {snap.bios.support_url}",
    ]
    for item in snap.bios.missing_items:
        lines.append(f"  - {item}")
    lines += [
        "",
        "== RAM & XMP ==",
        snap.ram.headline,
        f"Sticks: {snap.ram.stick_count}, Total: {snap.ram.total_gb:g} GB, Rated: {snap.ram.rated_mhz} MHz, Running: {snap.ram.running_mhz} MHz",
        "",
        "== Resizable BAR ==",
        f"Status: {snap.rebar.status} (BAR: {snap.rebar.bar_mb} MiB) — {snap.rebar.detail}",
        "",
        "== Temperatures & Throttling ==",
        f"CPU: {snap.thermals.cpu_name} ({snap.thermals.cpu_current_mhz}/{snap.thermals.cpu_max_mhz} MHz, {snap.thermals.cpu_load_percent}% load, Event37 7d={snap.thermals.cpu_throttle_events_7d})",
    ]
    for g in snap.thermals.gpus:
        lines.append(
            f"GPU: {g.name} — {g.temp_c} C, {g.clock_current_mhz}/{g.clock_max_mhz} MHz, {g.power_watts:.1f} W, throttle={', '.join(g.throttle_reasons) or 'none'}"
        )
    lines += ["", "== Outdated Drivers (>= 2 years) =="]
    for d in snap.outdated_drivers:
        lines.append(f"[{d.severity}] {d.device_class} | {d.device_name} | {d.version} | {d.driver_date} ({d.age_years:.1f}y)")
    lines += ["", "== Unresolved Device Errors =="]
    for e in snap.device_errors:
        lines.append(f"Code {e.error_code} | {e.name} ({e.pnp_class}) — {e.hint}")
    lines += ["", "== Storage Volumes =="]
    for v in snap.volumes:
        tag = "TRIM-SAFE" if v.trim_safe else f"PROTECTED ({v.protected_reason})"
        lines.append(f"{v.drive_letter or '-'}: {v.file_system} {v.free_gb:.1f}/{v.size_gb:.1f} GB — {tag}")
    return "\n".join(lines) + "\n"


# ── Service wrapper ─────────────────────────────────────────────────────────


class WindowsOptimizerService:
    """Runs OwlManager76.WindowsOptimizer.ps1 asynchronously with JSON validation & optional UAC elevation."""

    def __init__(
        self,
        *,
        script_path: Path | None = None,
        rollback_state_path: Path | None = None,
    ) -> None:
        self._script_path = script_path
        self._rollback_state_path = rollback_state_path

    def script_path(self) -> Path:
        return self._script_path if self._script_path is not None else resolve_optimizer_script_path()

    def rollback_state_path(self) -> Path:
        return self._rollback_state_path if self._rollback_state_path is not None else get_win_optimizer_rollback_file()

    def ps_exe(self) -> Path:
        return find_powershell()

    def _build_args(
        self,
        action: str,
        *,
        tweak_ids: list[str] | None = None,
        scan_path: str = "",
        top_dirs: int = 15,
        reclaim_ids: list[str] | None = None,
        drive_letters: list[str] | None = None,
        dns_provider: str = "",
        dns_scope: str = "",
        dry_run: bool = False,
        json_output_path: Path | None = None,
    ) -> list[str]:
        args = [
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(self.script_path()),
            "-Action",
            action,
            "-RollbackStatePath",
            str(self.rollback_state_path()),
            "-Json",
        ]
        if tweak_ids:
            args.extend(["-TweakIds", ",".join(tweak_ids)])
        if scan_path:
            args.extend(["-ScanPath", scan_path])
        if top_dirs != 15:
            args.extend(["-TopDirs", str(int(top_dirs))])
        if reclaim_ids:
            args.extend(["-ReclaimIds", ",".join(reclaim_ids)])
        if drive_letters:
            args.extend(["-DriveLetters", ",".join(drive_letters)])
        if dns_provider:
            args.extend(["-DnsProvider", dns_provider])
        if dns_scope:
            args.extend(["-DnsScope", dns_scope])
        if dry_run:
            args.append("-DryRun")
        if json_output_path is not None:
            args.extend(["-JsonOutputPath", str(json_output_path)])
        return args

    def _run_json(
        self,
        args: list[str],
        *,
        timeout: float = 90.0,
        cancel: threading.Event | None = None,
    ) -> dict[str, Any]:
        cmd = [str(self.ps_exe()), *args]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
        try:
            if cancel is None:
                stdout, stderr = proc.communicate(timeout=timeout)
            else:
                stdout_buf: list[str] = []
                stderr_buf: list[str] = []

                def _comm() -> None:
                    o, e = proc.communicate()
                    stdout_buf.append(o or "")
                    stderr_buf.append(e or "")

                t = threading.Thread(target=_comm, daemon=True)
                t.start()
                elapsed = 0.0
                while t.is_alive():
                    if cancel.is_set():
                        proc.kill()
                        raise OptimizerError("Windows Optimizer operation cancelled.")
                    if elapsed >= timeout:
                        proc.kill()
                        raise OptimizerError(f"Windows Optimizer timed out after {timeout:.0f}s.")
                    t.join(0.15)
                    elapsed += 0.15
                stdout = stdout_buf[0] if stdout_buf else ""
                stderr = stderr_buf[0] if stderr_buf else ""
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            raise OptimizerError(f"Windows Optimizer timed out after {timeout:.0f}s.") from exc

        if stderr and stderr.strip():
            emit("DEBUG", f"WindowsOptimizer stderr: {stderr.strip()[:400]}")
        # Pick the last non-empty JSON line in case PowerShell emitted a preamble.
        lines = [ln.strip() for ln in (stdout or "").splitlines() if ln.strip()]
        raw = lines[-1] if lines else ""
        env = parse_envelope(raw)
        return env

    def _run_elevated_json(
        self,
        args: list[str],
        *,
        result_path: Path,
        timeout: float = 180.0,
    ) -> dict[str, Any]:
        from .win_elevate import run_elevated

        exit_code = run_elevated(self.ps_exe(), args, show=False, timeout=timeout)
        if not result_path.is_file():
            raise OptimizerError(
                f"Elevated Windows Optimizer exited with code {exit_code} without writing a result envelope."
            )
        return parse_envelope(result_path.read_text(encoding="utf-8", errors="replace"))

    def scan(self, *, timeout: float = 90.0) -> OptimizerSnapshot:
        args = self._build_args("Scan")
        return parse_snapshot(self._run_json(args, timeout=timeout))

    def scan_dirs(self, scan_path: str, *, top_dirs: int = 15, timeout: float = 120.0) -> tuple[str, float, list[DirSizeEntry]]:
        args = self._build_args("ScanDirs", scan_path=scan_path, top_dirs=top_dirs)
        env = self._run_json(args, timeout=timeout)
        if not env.get("ok"):
            raise OptimizerError(str(env.get("error") or "Directory scan failed."))
        data = env.get("data") or {}
        entries = [
            DirSizeEntry(
                name=str(e.get("name") or ""),
                path=str(e.get("path") or ""),
                size_bytes=int(e.get("sizeBytes") or 0),
                size_gb=float(e.get("sizeGb") or 0.0),
                percent_of_parent=float(e.get("percentOfParent") or 0.0),
            )
            for e in (data.get("entries") or [])
            if isinstance(e, dict)
        ]
        return str(data.get("scanPath") or scan_path), float(data.get("totalGb") or 0.0), entries

    def _run_mutation(
        self,
        action: str,
        *,
        dry_run: bool = True,
        elevate: bool = False,
        timeout: float = 180.0,
        **kwargs: Any,
    ) -> OptimizerActionResult:
        if elevate and not dry_run:
            with safe_temp_dir("win_opt_elev_") as tmp_dir:
                out_file = tmp_dir / "result.json"
                args = self._build_args(action, dry_run=False, json_output_path=out_file, **kwargs)
                return parse_action_result(self._run_elevated_json(args, result_path=out_file, timeout=timeout))
        args = self._build_args(action, dry_run=dry_run, **kwargs)
        return parse_action_result(self._run_json(args, timeout=timeout))

    def apply_tweaks(self, tweak_ids: list[str], *, dry_run: bool = True, elevate: bool = False) -> OptimizerActionResult:
        return self._run_mutation("ApplyTweaks", tweak_ids=tweak_ids, dry_run=dry_run, elevate=elevate)

    def trim_disks(self, drive_letters: list[str] | None = None, *, dry_run: bool = True, elevate: bool = False) -> OptimizerActionResult:
        return self._run_mutation("TrimDisks", drive_letters=drive_letters, dry_run=dry_run, elevate=elevate)

    def reclaim_space(self, reclaim_ids: list[str], *, dry_run: bool = True, elevate: bool = False) -> OptimizerActionResult:
        return self._run_mutation("ReclaimSpace", reclaim_ids=reclaim_ids, dry_run=dry_run, elevate=elevate, timeout=300.0)

    def set_encrypted_dns(
        self,
        provider: str,
        scope: str = "Current",
        *,
        dry_run: bool = True,
        elevate: bool = False,
    ) -> OptimizerActionResult:
        clean_provider = provider if provider in DNS_PROVIDERS else "Cloudflare"
        clean_scope = "All" if scope == "All" else "Current"
        return self._run_mutation(
            "SetEncryptedDns",
            dns_provider=clean_provider,
            dns_scope=clean_scope,
            dry_run=dry_run,
            elevate=elevate,
        )

    def restore_all(self, *, dry_run: bool = True, elevate: bool = False) -> OptimizerActionResult:
        return self._run_mutation("RestoreAll", dry_run=dry_run, elevate=elevate)

    def restart_explorer(self) -> OptimizerActionResult:
        return self._run_mutation("RestartExplorer", dry_run=False, elevate=False)
