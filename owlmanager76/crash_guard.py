"""Thin Python IPC bridge for assets/tools/OwlManager76.D3D11CrashGuard.ps1.

All Windows diagnostic, Event Log, PE header, overlay, and remediation logic stays
centralized in the bundled PowerShell engine. This module handles safe script path
resolution, shell selection (pwsh preferred, powershell.exe fallback), UTF-8 strict
JSON / NDJSON parsing, schema validation, logging, UAC elevation via JSON output file,
timeout/cancellation handling, and orphan-free WatchStream lifecycle management.
"""

from __future__ import annotations

import atexit
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Any, Callable

from .i18n import tr
from .logger import emit, emit_exception
from .paths import get_crash_guard_rollback_file, safe_temp_dir

EXPECTED_SCHEMA_VERSION = "1.0.0"
SCRIPT_REL_PATH = Path("assets") / "tools" / "OwlManager76.D3D11CrashGuard.ps1"

SUPPORTED_MUTATION_ACTIONS: frozenset[str] = frozenset({
    "KillOverlays",
    "SuppressAmdOverlay",
    "QuarantineProxies",
    "QuarantinePlugins",
    "DisableXScalPriority",
    "EnableWerDumps",
    "RestoreAll",
})
FILE_MUTATING_ACTIONS: frozenset[str] = frozenset({
    "QuarantineProxies",
    "QuarantinePlugins",
    "DisableXScalPriority",
    "RestoreAll",
})
VALID_PLUGIN_MODES: frozenset[str] = frozenset({
    "FaultingOnly",
    "All",
    "BisectHalf",
    "KeepSingle",
})
WATCH_EVENT_TYPES: frozenset[str] = frozenset({
    "watch_started",
    "process_detected",
    "hooks_snapshot",
    "injected_modules",
    "process_exited",
    "crash_captured",
    "silent_d3d11_crash",
    "process_exited_clean",
    "heartbeat",
    "watch_stopped",
})

_CREATE_NO_WINDOW = 0x08000000
_CREATE_NEW_CONSOLE = 0x00000010

_ACTIVE_WATCH_LOCK = threading.Lock()
_ACTIVE_WATCH_PROCS: set[subprocess.Popen[str]] = set()


def _terminate_proc(proc: subprocess.Popen[str], grace_sec: float = 1.5) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
    except OSError:
        return
    deadline = time.monotonic() + grace_sec
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            return
        time.sleep(0.05)
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=1.0)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _cleanup_active_watches() -> None:
    with _ACTIVE_WATCH_LOCK:
        procs = list(_ACTIVE_WATCH_PROCS)
        _ACTIVE_WATCH_PROCS.clear()
    for proc in procs:
        _terminate_proc(proc, grace_sec=0.5)


atexit.register(_cleanup_active_watches)


# ── Exceptions ──────────────────────────────────────────────────────────────


class CrashGuardError(RuntimeError):
    """Raised when the Crash Guard PowerShell backend fails or returns ok=false."""

    def __init__(self, message: str, *, audit_trace: list[AuditTraceEntry] | None = None) -> None:
        super().__init__(message)
        self.audit_trace: list[AuditTraceEntry] = list(audit_trace or [])


class CrashGuardSchemaError(CrashGuardError):
    """Raised when JSON/NDJSON output is malformed or has an unsupported schemaVersion."""


class CrashGuardTimeoutError(CrashGuardError):
    """Raised when a Crash Guard command exceeds its timeout or is cancelled."""


# ── Path & shell helpers ────────────────────────────────────────────────────


def resolve_script_path() -> Path:
    """Locate the bundled OwlManager76.D3D11CrashGuard.ps1 independent of CWD."""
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
    raise CrashGuardError(f"Bundled Crash Guard script not found. Searched: {searched}")


def find_powershell() -> Path:
    """Prefer PowerShell 7 (pwsh.exe), falling back to Windows PowerShell (powershell.exe)."""
    for name in ("pwsh", "pwsh.exe"):
        found = shutil.which(name)
        if found:
            return Path(found)
    for name in ("powershell.exe", "powershell"):
        found = shutil.which(name)
        if found:
            return Path(found)
    sys_root = os.environ.get("SystemRoot", r"C:\Windows")
    legacy = Path(sys_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if legacy.is_file():
        return legacy
    raise CrashGuardError("Neither pwsh.exe nor powershell.exe was found on this system.")


def game_root_from_data_dir(game_data_dir: str) -> str:
    """Convert OwlManager76's Data directory path to the Fallout 76 root directory."""
    raw = (game_data_dir or "").strip().strip('"')
    if not raw:
        return ""
    if "\\" in raw or (len(raw) >= 2 and raw[1] == ":" and raw[0].isalpha()):
        wp = PureWindowsPath(raw)
        if wp.name.lower() == "data":
            return str(wp.parent)
        return str(wp)
    p = Path(raw)
    if p.name.lower() == "data":
        return str(p.parent)
    return str(p)


def process_name_for_edition(edition: str) -> str:
    """Return the target Fallout 76 executable name for the active profile edition."""
    return "Project76_GamePass.exe" if (edition or "").strip().lower() == "gamepass" else "Fallout76.exe"


# ── Defensive coercion helpers (handles PS 5.1 single-item / null quirks) ───


def _as_dict(val: Any) -> dict[str, Any]:
    return val if isinstance(val, dict) else {}


def _as_list(val: Any) -> list[Any]:
    if val is None:
        return []
    if isinstance(val, list):
        return val
    return [val]


def _as_str(val: Any, default: str = "") -> str:
    if val is None:
        return default
    return str(val)


def _as_bool(val: Any, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("true", "1", "yes"):
            return True
        if low in ("false", "0", "no", ""):
            return False
    return default


def _as_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _as_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


# ── Data models (matching PS1 schemaVersion 1.0.0) ──────────────────────────


@dataclass(frozen=True)
class AuditTraceEntry:
    time: str = ""
    level: str = "INFO"
    component: str = ""
    message: str = ""


@dataclass(frozen=True)
class OverlayHook:
    name: str = ""
    process_name: str = ""
    pids: str = ""
    risk: str = "LOW"
    hook_note: str = ""
    path: str = ""
    is_service: bool = False
    is_task: bool = False
    protected: bool = False


@dataclass(frozen=True)
class RegistryHooks:
    app_init_x64_active: bool = False
    app_init_x64_dlls: str = ""
    app_init_x86_active: bool = False
    app_init_x86_dlls: str = ""
    game_bar_enabled: bool = False
    game_dvr_enabled: bool = False
    wer_local_dumps_on: bool = False
    wer_dump_folder: str = ""
    amd_start_cn_task_enabled: bool = False
    amd_start_dvr_task_enabled: bool = False
    amd_dvr_reg_active: bool = False
    hybrid_amd_nvidia_detected: bool = False


@dataclass(frozen=True)
class ProxyDllInfo:
    file_name: str = ""
    full_path: str = ""
    size_kb: float = 0.0
    bitness: str = ""
    is_xscal_owner: bool = False
    category: str = ""
    risk: str = "LOW"
    version_info: str = ""


@dataclass(frozen=True)
class PluginFileInfo:
    name: str = ""
    base_name: str = ""
    bitness: str = ""
    size_kb: float = 0.0
    last_write_time: str = ""
    full_name: str = ""


@dataclass(frozen=True)
class QuarantinedItem:
    file_name: str = ""
    category: str = ""
    original_path: str = ""
    quarantined_path: str = ""
    reason: str = ""
    timestamp: str = ""


@dataclass(frozen=True)
class DirectoryAudit:
    directory_found: bool = False
    directory_path: str = ""
    proxy_dlls: tuple[ProxyDllInfo, ...] = ()
    plugin_dir: str = ""
    plugin_files: tuple[PluginFileInfo, ...] = ()
    quarantined_items: tuple[QuarantinedItem, ...] = ()
    xscal_log_path: str = ""
    xscal_log_last_write: str = ""
    xscal_version: str = ""
    addr_lib_version: str = ""
    runtime_version: str = ""
    platform: str = ""
    d3d11_intercept_count: int = -1
    chained_plugin_hook: bool = False
    version_skew: bool = False
    d3d11_hook_boundary: bool = False
    last_log_lines: tuple[str, ...] = ()
    loaded_plugins: tuple[str, ...] = ()
    priority_enabled: bool = False
    affinity_changed: str = ""
    xscal_ini_path: str = ""


@dataclass(frozen=True)
class CrashEvent:
    time_created_iso: str = ""
    app_name: str = ""
    app_version: str = ""
    module_name: str = ""
    module_version: str = ""
    exception_code: str = ""
    exception_name: str = ""
    exception_meaning: str = ""
    fault_offset: str = ""
    app_path: str = ""
    module_path: str = ""


@dataclass(frozen=True)
class WerReport:
    time_created_iso: str = ""
    bucket_id: str = ""
    event_name: str = ""
    summary: str = ""


@dataclass(frozen=True)
class GpuTdrEvent:
    time_created_iso: str = ""
    message: str = ""


@dataclass(frozen=True)
class CrashDumpInfo:
    name: str = ""
    full_path: str = ""
    size_mb: float = 0.0
    last_write_time: str = ""


@dataclass(frozen=True)
class CrashEventsBundle:
    app_crashes: tuple[CrashEvent, ...] = ()
    wer_reports: tuple[WerReport, ...] = ()
    gpu_tdrs: tuple[GpuTdrEvent, ...] = ()
    crash_dumps: tuple[CrashDumpInfo, ...] = ()


@dataclass(frozen=True)
class SuspiciousModule:
    module_name: str = ""
    file_name: str = ""
    reason: str = ""


@dataclass(frozen=True)
class LiveModulesInfo:
    is_running: bool = False
    process_id: int = 0
    access_denied: bool = False
    total_modules: int = 0
    suspicious_mods: tuple[SuspiciousModule, ...] = ()


@dataclass(frozen=True)
class RecommendedAction:
    action_id: str = ""
    label: str = ""
    reason: str = ""
    requires_admin: bool = False
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CrashVerdict:
    severity: str = "INFO"
    headline: str = ""
    mechanism: str = ""
    stale_log_warning: str = ""
    latest_crash: CrashEvent | None = None
    faulting_plugin_name: str = ""
    plugin_crash_suspected: bool = False
    evidence: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()
    recommended_actions: tuple[RecommendedAction, ...] = ()


@dataclass(frozen=True)
class RollbackServiceEntry:
    name: str = ""
    original_start_type: str = "Manual"
    was_running: bool = False


@dataclass(frozen=True)
class RollbackRegistryEntry:
    path: str = ""
    name: str = ""
    original_value: Any = 0
    label: str = ""
    value_type: str = "DWord"


@dataclass(frozen=True)
class RollbackTaskEntry:
    task_name: str = ""
    task_path: str = "\\"
    original_state: str = "Ready"


@dataclass(frozen=True)
class RollbackStateInfo:
    quarantined_count: int = 0
    services_count: int = 0
    registry_count: int = 0
    scheduled_tasks_count: int = 0
    has_xscal_ini_bak: bool = False
    services: tuple[RollbackServiceEntry, ...] = ()
    registry: tuple[RollbackRegistryEntry, ...] = ()
    scheduled_tasks: tuple[RollbackTaskEntry, ...] = ()

    @property
    def total_pending(self) -> int:
        return (
            self.quarantined_count
            + self.services_count
            + self.registry_count
            + self.scheduled_tasks_count
            + (1 if self.has_xscal_ini_bak else 0)
        )

    @property
    def requires_admin_for_restore(self) -> bool:
        if self.services_count > 0 or self.scheduled_tasks_count > 0:
            return True
        return any(r.path.upper().startswith("HKLM:") for r in self.registry)


@dataclass(frozen=True)
class ScanSnapshot:
    last_scan_iso: str = ""
    process_name: str = "Fallout76.exe"
    game_dir: str = ""
    is_admin: bool = False
    overlays: tuple[OverlayHook, ...] = ()
    reg_hooks: RegistryHooks = field(default_factory=RegistryHooks)
    dir_audit: DirectoryAudit = field(default_factory=DirectoryAudit)
    events: CrashEventsBundle = field(default_factory=CrashEventsBundle)
    live_modules: LiveModulesInfo = field(default_factory=LiveModulesInfo)
    verdict: CrashVerdict = field(default_factory=CrashVerdict)
    rollback_state: RollbackStateInfo = field(default_factory=RollbackStateInfo)


@dataclass(frozen=True)
class PlannedChange:
    kind: str = ""
    target: str = ""
    requires_admin: bool = False
    status: str = ""
    mode: str = ""


@dataclass(frozen=True)
class ActionRequest:
    action_id: str
    disable_services: bool = False
    disable_reg_hooks: bool = False
    disable_scheduled_tasks: bool = False
    plugin_mode: str = "FaultingOnly"
    target_plugin: str = ""
    label: str = ""


@dataclass(frozen=True)
class ActionResult:
    action: str
    dry_run: bool
    is_admin: bool
    messages: tuple[str, ...] = ()
    changes: tuple[PlannedChange, ...] = ()
    active_after: tuple[str, ...] = ()
    audit_trace: tuple[AuditTraceEntry, ...] = ()

    @property
    def needs_admin(self) -> bool:
        return any(c.requires_admin for c in self.changes)

    @property
    def has_non_admin_changes(self) -> bool:
        return any(not c.requires_admin for c in self.changes)


@dataclass(frozen=True)
class ExportResult:
    output_path: str
    audit_trace: tuple[AuditTraceEntry, ...] = ()


@dataclass(frozen=True)
class CrashGuardEnvelope:
    schema_version: str
    tool_version: str
    action: str
    timestamp: str
    is_admin: bool
    ok: bool
    error: str | None
    data: Any
    audit_trace: tuple[AuditTraceEntry, ...] = ()


@dataclass(frozen=True)
class WatchEvent:
    schema_version: str
    event_type: str
    timestamp: str
    data: dict[str, Any] = field(default_factory=dict)


# ── Parsers ─────────────────────────────────────────────────────────────────


def _parse_audit_trace(raw: Any) -> tuple[AuditTraceEntry, ...]:
    out: list[AuditTraceEntry] = []
    for item in _as_list(raw):
        d = _as_dict(item)
        if not d:
            continue
        out.append(
            AuditTraceEntry(
                time=_as_str(d.get("Time")),
                level=_as_str(d.get("Level"), "INFO").upper(),
                component=_as_str(d.get("Component")),
                message=_as_str(d.get("Message")),
            )
        )
    return tuple(out)


def _parse_overlay_hooks(raw: Any) -> tuple[OverlayHook, ...]:
    out: list[OverlayHook] = []
    for item in _as_list(raw):
        d = _as_dict(item)
        if not d:
            continue
        out.append(
            OverlayHook(
                name=_as_str(d.get("Name")),
                process_name=_as_str(d.get("ProcessName")),
                pids=_as_str(d.get("PIDs")),
                risk=_as_str(d.get("Risk"), "LOW").upper(),
                hook_note=_as_str(d.get("HookNote")),
                path=_as_str(d.get("Path")),
                is_service=_as_bool(d.get("IsService")),
                is_task=_as_bool(d.get("IsTask")),
                protected=_as_bool(d.get("Protected")),
            )
        )
    return tuple(out)


def _parse_crash_event(raw: Any) -> CrashEvent | None:
    d = _as_dict(raw)
    if not d:
        return None
    return CrashEvent(
        time_created_iso=_as_str(d.get("TimeCreatedIso")),
        app_name=_as_str(d.get("AppName")),
        app_version=_as_str(d.get("AppVersion")),
        module_name=_as_str(d.get("ModuleName"), "unknown"),
        module_version=_as_str(d.get("ModuleVersion")),
        exception_code=_as_str(d.get("ExceptionCode")),
        exception_name=_as_str(d.get("ExceptionName")),
        exception_meaning=_as_str(d.get("ExceptionMeaning")),
        fault_offset=_as_str(d.get("FaultOffset")),
        app_path=_as_str(d.get("AppPath")),
        module_path=_as_str(d.get("ModulePath")),
    )


def parse_dir_audit(raw: Any) -> DirectoryAudit:
    d = _as_dict(raw)
    proxies = tuple(
        ProxyDllInfo(
            file_name=_as_str(x.get("FileName")),
            full_path=_as_str(x.get("FullPath")),
            size_kb=_as_float(x.get("SizeKB")),
            bitness=_as_str(x.get("Bitness")),
            is_xscal_owner=_as_bool(x.get("IsXScalOwner")),
            category=_as_str(x.get("Category")),
            risk=_as_str(x.get("Risk"), "LOW").upper(),
            version_info=_as_str(x.get("VersionInfo")),
        )
        for item in _as_list(d.get("ProxyDlls"))
        if (x := _as_dict(item))
    )
    plugins = tuple(
        PluginFileInfo(
            name=_as_str(x.get("Name")),
            base_name=_as_str(x.get("BaseName")),
            bitness=_as_str(x.get("Bitness")),
            size_kb=_as_float(x.get("SizeKB")),
            last_write_time=_as_str(x.get("LastWriteTime")),
            full_name=_as_str(x.get("FullName")),
        )
        for item in _as_list(d.get("PluginFiles"))
        if (x := _as_dict(item))
    )
    quarantined = tuple(
        QuarantinedItem(
            file_name=_as_str(x.get("FileName")),
            category=_as_str(x.get("Category")),
            original_path=_as_str(x.get("OriginalPath")),
            quarantined_path=_as_str(x.get("QuarantinedPath")),
            reason=_as_str(x.get("Reason")),
            timestamp=_as_str(x.get("Timestamp")),
        )
        for item in _as_list(d.get("QuarantinedItems"))
        if (x := _as_dict(item))
    )
    return DirectoryAudit(
        directory_found=_as_bool(d.get("DirectoryFound")),
        directory_path=_as_str(d.get("DirectoryPath")),
        proxy_dlls=proxies,
        plugin_dir=_as_str(d.get("PluginDir")),
        plugin_files=plugins,
        quarantined_items=quarantined,
        xscal_log_path=_as_str(d.get("XScalLogPath")),
        xscal_log_last_write=_as_str(d.get("XScalLogLastWrite")),
        xscal_version=_as_str(d.get("XScalVersion")),
        addr_lib_version=_as_str(d.get("AddrLibVersion")),
        runtime_version=_as_str(d.get("RuntimeVersion")),
        platform=_as_str(d.get("Platform")),
        d3d11_intercept_count=_as_int(d.get("D3D11InterceptCount"), -1),
        chained_plugin_hook=_as_bool(d.get("ChainedPluginHook")),
        version_skew=_as_bool(d.get("VersionSkew")),
        d3d11_hook_boundary=_as_bool(d.get("D3D11HookBoundary")),
        last_log_lines=tuple(_as_str(ln) for ln in _as_list(d.get("LastLogLines"))),
        loaded_plugins=tuple(_as_str(p) for p in _as_list(d.get("LoadedPlugins")) if _as_str(p)),
        priority_enabled=_as_bool(d.get("PriorityEnabled")),
        affinity_changed=_as_str(d.get("AffinityChanged")),
        xscal_ini_path=_as_str(d.get("XScalIniPath")),
    )


def parse_live_modules(raw: Any) -> LiveModulesInfo:
    d = _as_dict(raw)
    sus = tuple(
        SuspiciousModule(
            module_name=_as_str(x.get("ModuleName")),
            file_name=_as_str(x.get("FileName")),
            reason=_as_str(x.get("Reason")),
        )
        for item in _as_list(d.get("SuspiciousMods"))
        if (x := _as_dict(item))
    )
    return LiveModulesInfo(
        is_running=_as_bool(d.get("IsRunning")),
        process_id=_as_int(d.get("ProcessId")),
        access_denied=_as_bool(d.get("AccessDenied")),
        total_modules=_as_int(d.get("TotalModules")),
        suspicious_mods=sus,
    )


def parse_verdict(raw: Any) -> CrashVerdict:
    d = _as_dict(raw)
    recommended: list[RecommendedAction] = []
    for item in _as_list(d.get("RecommendedActions")):
        rd = _as_dict(item)
        aid = _as_str(rd.get("ActionId"))
        if not aid:
            continue
        recommended.append(
            RecommendedAction(
                action_id=aid,
                label=_as_str(rd.get("Label"), aid),
                reason=_as_str(rd.get("Reason")),
                requires_admin=_as_bool(rd.get("RequiresAdmin")),
                params=dict(_as_dict(rd.get("Params"))),
            )
        )
    return CrashVerdict(
        severity=_as_str(d.get("Severity"), "INFO").upper(),
        headline=_as_str(d.get("Headline")),
        mechanism=_as_str(d.get("Mechanism")),
        stale_log_warning=_as_str(d.get("StaleLogWarning")),
        latest_crash=_parse_crash_event(d.get("LatestCrash")),
        faulting_plugin_name=_as_str(d.get("FaultingPluginName")),
        plugin_crash_suspected=_as_bool(d.get("PluginCrashSuspected")),
        evidence=tuple(_as_str(e) for e in _as_list(d.get("Evidence")) if _as_str(e)),
        actions=tuple(_as_str(a) for a in _as_list(d.get("Actions")) if _as_str(a)),
        recommended_actions=tuple(recommended),
    )


def parse_envelope(raw_stdout: str) -> CrashGuardEnvelope:
    """Parse a strict JSON envelope emitted by the PS1 backend and validate schemaVersion."""
    text = (raw_stdout or "").lstrip("\ufeff").strip()
    if not text:
        raise CrashGuardSchemaError("Crash Guard produced empty stdout (expected JSON envelope).")

    parsed: Any = None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        # Defensive fallback: scan from the bottom for the JSON envelope line if a host banner leaked.
        for line in reversed(text.splitlines()):
            cand = line.lstrip("\ufeff").strip()
            if not (cand.startswith("{") and cand.endswith("}")):
                continue
            try:
                obj = json.loads(cand)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and "schemaVersion" in obj:
                parsed = obj
                break
        if parsed is None:
            snippet = text[:240]
            raise CrashGuardSchemaError(f"Invalid JSON from Crash Guard: {exc}. Output: {snippet!r}") from exc

    if not isinstance(parsed, dict):
        raise CrashGuardSchemaError(f"Expected JSON object envelope, got {type(parsed).__name__}.")

    schema_ver = _as_str(parsed.get("schemaVersion"))
    if schema_ver != EXPECTED_SCHEMA_VERSION:
        raise CrashGuardSchemaError(
            f"Unsupported Crash Guard schemaVersion {schema_ver!r} (expected {EXPECTED_SCHEMA_VERSION!r})."
        )

    err_raw = parsed.get("error")
    err_str = None if err_raw is None else (_as_str(err_raw) or None)
    return CrashGuardEnvelope(
        schema_version=schema_ver,
        tool_version=_as_str(parsed.get("toolVersion")),
        action=_as_str(parsed.get("action")),
        timestamp=_as_str(parsed.get("timestamp")),
        is_admin=_as_bool(parsed.get("isAdmin")),
        ok=_as_bool(parsed.get("ok")),
        error=err_str,
        data=parsed.get("data"),
        audit_trace=_parse_audit_trace(parsed.get("auditTrace")),
    )


def parse_scan_snapshot(data: Any) -> ScanSnapshot:
    d = _as_dict(data)
    rh = _as_dict(d.get("RegHooks"))
    ev = _as_dict(d.get("Events"))
    rb = _as_dict(d.get("RollbackState"))

    crashes = tuple(ce for item in _as_list(ev.get("AppCrashes")) if (ce := _parse_crash_event(item)) is not None)
    wer_reports = tuple(
        WerReport(
            time_created_iso=_as_str(x.get("TimeCreatedIso")),
            bucket_id=_as_str(x.get("BucketId")),
            event_name=_as_str(x.get("EventName")),
            summary=_as_str(x.get("Summary")),
        )
        for item in _as_list(ev.get("WerReports"))
        if (x := _as_dict(item))
    )
    gpu_tdrs = tuple(
        GpuTdrEvent(
            time_created_iso=_as_str(x.get("TimeCreatedIso")),
            message=_as_str(x.get("Message")),
        )
        for item in _as_list(ev.get("GpuTdrs"))
        if (x := _as_dict(item))
    )
    dumps = tuple(
        CrashDumpInfo(
            name=_as_str(x.get("Name")),
            full_path=_as_str(x.get("FullPath")),
            size_mb=_as_float(x.get("SizeMB")),
            last_write_time=_as_str(x.get("LastWriteTime")),
        )
        for item in _as_list(ev.get("CrashDumps"))
        if (x := _as_dict(item))
    )
    rb_svcs = tuple(
        RollbackServiceEntry(
            name=_as_str(x.get("Name")),
            original_start_type=_as_str(x.get("OriginalStartType"), "Manual"),
            was_running=_as_bool(x.get("WasRunning")),
        )
        for item in _as_list(rb.get("Services"))
        if (x := _as_dict(item))
    )
    rb_regs = tuple(
        RollbackRegistryEntry(
            path=_as_str(x.get("Path")),
            name=_as_str(x.get("Name")),
            original_value=(
                _as_str(x.get("OriginalValue"))
                if _as_str(x.get("ValueType"), "DWord").lower() == "string"
                else _as_int(x.get("OriginalValue"))
            ),
            label=_as_str(x.get("Label")),
            value_type=_as_str(x.get("ValueType"), "DWord"),
        )
        for item in _as_list(rb.get("Registry"))
        if (x := _as_dict(item))
    )
    rb_tasks = tuple(
        RollbackTaskEntry(
            task_name=_as_str(x.get("TaskName")),
            task_path=_as_str(x.get("TaskPath"), "\\"),
            original_state=_as_str(x.get("OriginalState"), "Ready"),
        )
        for item in _as_list(rb.get("ScheduledTasks"))
        if (x := _as_dict(item))
    )

    return ScanSnapshot(
        last_scan_iso=_as_str(d.get("LastScanIso")),
        process_name=_as_str(d.get("ProcessName"), "Fallout76.exe"),
        game_dir=_as_str(d.get("GameDir")),
        is_admin=_as_bool(d.get("IsAdmin")),
        overlays=_parse_overlay_hooks(d.get("Overlays")),
        reg_hooks=RegistryHooks(
            app_init_x64_active=_as_bool(rh.get("AppInitX64Active")),
            app_init_x64_dlls=_as_str(rh.get("AppInitX64Dlls")),
            app_init_x86_active=_as_bool(rh.get("AppInitX86Active")),
            app_init_x86_dlls=_as_str(rh.get("AppInitX86Dlls")),
            game_bar_enabled=_as_bool(rh.get("GameBarEnabled")),
            game_dvr_enabled=_as_bool(rh.get("GameDvrEnabled")),
            wer_local_dumps_on=_as_bool(rh.get("WerLocalDumpsOn")),
            wer_dump_folder=_as_str(rh.get("WerDumpFolder")),
            amd_start_cn_task_enabled=_as_bool(rh.get("AmdStartCnTaskEnabled")),
            amd_start_dvr_task_enabled=_as_bool(rh.get("AmdStartDvrTaskEnabled")),
            amd_dvr_reg_active=_as_bool(rh.get("AmdDvrRegActive")),
            hybrid_amd_nvidia_detected=_as_bool(rh.get("HybridAmdNvidiaDetected")),
        ),
        dir_audit=parse_dir_audit(d.get("DirAudit")),
        events=CrashEventsBundle(
            app_crashes=crashes,
            wer_reports=wer_reports,
            gpu_tdrs=gpu_tdrs,
            crash_dumps=dumps,
        ),
        live_modules=parse_live_modules(d.get("LiveModules")),
        verdict=parse_verdict(d.get("Verdict")),
        rollback_state=RollbackStateInfo(
            quarantined_count=_as_int(rb.get("QuarantinedCount")),
            services_count=_as_int(rb.get("ServicesCount")),
            registry_count=_as_int(rb.get("RegistryCount")),
            scheduled_tasks_count=_as_int(rb.get("ScheduledTasksCount")),
            has_xscal_ini_bak=_as_bool(rb.get("HasXScalIniBak")),
            services=rb_svcs,
            registry=rb_regs,
            scheduled_tasks=rb_tasks,
        ),
    )


def parse_action_result(
    action: str,
    data: Any,
    *,
    is_admin: bool,
    audit_trace: tuple[AuditTraceEntry, ...] = (),
) -> ActionResult:
    d = _as_dict(data)
    changes = tuple(
        PlannedChange(
            kind=_as_str(x.get("Kind")),
            target=_as_str(x.get("Target")),
            requires_admin=_as_bool(x.get("RequiresAdmin")),
            status=_as_str(x.get("Status")),
            mode=_as_str(x.get("Mode")),
        )
        for item in _as_list(d.get("Changes"))
        if (x := _as_dict(item))
    )
    return ActionResult(
        action=action,
        dry_run=_as_bool(d.get("DryRun")),
        is_admin=is_admin,
        messages=tuple(_as_str(m) for m in _as_list(d.get("Messages")) if _as_str(m)),
        changes=changes,
        active_after=tuple(_as_str(p) for p in _as_list(d.get("ActiveAfter")) if _as_str(p)),
        audit_trace=audit_trace,
    )


def parse_ndjson_line(line: str) -> WatchEvent | None:
    """Parse one line from WatchStream NDJSON output; returns None for blank lines."""
    clean = (line or "").lstrip("\ufeff").strip()
    if not clean:
        return None
    try:
        parsed = json.loads(clean)
    except json.JSONDecodeError as exc:
        raise CrashGuardSchemaError(f"Invalid NDJSON event from WatchStream: {exc}. Line: {clean[:200]!r}") from exc
    if not isinstance(parsed, dict):
        raise CrashGuardSchemaError(f"Expected NDJSON object, got {type(parsed).__name__}.")
    schema_ver = _as_str(parsed.get("schemaVersion"))
    if schema_ver != EXPECTED_SCHEMA_VERSION:
        raise CrashGuardSchemaError(
            f"Unsupported WatchStream schemaVersion {schema_ver!r} (expected {EXPECTED_SCHEMA_VERSION!r})."
        )
    ev_type = _as_str(parsed.get("type"))
    if not ev_type:
        raise CrashGuardSchemaError("WatchStream NDJSON event missing 'type'.")
    return WatchEvent(
        schema_version=schema_ver,
        event_type=ev_type,
        timestamp=_as_str(parsed.get("timestamp")),
        data=dict(_as_dict(parsed.get("data"))),
    )


def action_request_from_recommendation(rec: RecommendedAction) -> ActionRequest:
    """Map a Verdict.RecommendedActions entry to a validated ActionRequest."""
    aid = (rec.action_id or "").strip()
    if aid not in SUPPORTED_MUTATION_ACTIONS:
        raise CrashGuardError(f"Unsupported recommended actionId: {aid!r}")
    params = rec.params or {}
    plugin_mode = _as_str(params.get("PluginMode"), "FaultingOnly")
    if plugin_mode not in VALID_PLUGIN_MODES:
        plugin_mode = "FaultingOnly"
    return ActionRequest(
        action_id=aid,
        disable_services=_as_bool(params.get("DisableServices")),
        disable_reg_hooks=_as_bool(params.get("DisableRegHooks")),
        disable_scheduled_tasks=_as_bool(params.get("DisableScheduledTasks")),
        plugin_mode=plugin_mode,
        target_plugin=_as_str(params.get("TargetPlugin")),
        label=rec.label or aid,
    )


# ── Command builder & logger sink ───────────────────────────────────────────


def build_command(
    ps_exe: Path,
    script_path: Path,
    action: str,
    *,
    game_path: str = "",
    process_name: str = "Fallout76.exe",
    rollback_state_path: Path | None = None,
    lookback_days: int = 7,
    disable_services: bool = False,
    disable_reg_hooks: bool = False,
    disable_scheduled_tasks: bool = False,
    plugin_mode: str = "",
    target_plugin: str = "",
    dry_run: bool = False,
    output_path: str = "",
    watch_timeout_seconds: int = 0,
    json_output_path: Path | None = None,
    json_mode: bool = True,
) -> list[str]:
    """Construct the PowerShell command line for invoking OwlManager76.D3D11CrashGuard.ps1."""
    is_tui = action == "TUI"
    cmd = [str(ps_exe), "-NoProfile"]
    if not is_tui:
        cmd.append("-NonInteractive")
    cmd.extend([
        "-ExecutionPolicy", "Bypass",
        "-File", str(script_path),
        "-Action", action,
    ])
    if json_mode and not is_tui:
        cmd.append("-Json")
    if game_path:
        cmd.extend(["-GamePath", game_path])
    if process_name:
        cmd.extend(["-ProcessName", process_name])
    if rollback_state_path is not None:
        cmd.extend(["-RollbackStatePath", str(rollback_state_path)])
    if lookback_days != 7 and not is_tui and action != "WatchStream":
        cmd.extend(["-LookbackDays", str(int(lookback_days))])
    if action == "KillOverlays":
        if disable_services:
            cmd.append("-DisableServices")
        if disable_reg_hooks:
            cmd.append("-DisableRegHooks")
        if disable_scheduled_tasks:
            cmd.append("-DisableScheduledTasks")
    if action == "QuarantinePlugins":
        mode = plugin_mode or "FaultingOnly"
        if mode not in VALID_PLUGIN_MODES:
            raise CrashGuardError(f"Unsupported PluginMode: {mode!r}")
        cmd.extend(["-PluginMode", mode])
        if target_plugin:
            cmd.extend(["-TargetPlugin", target_plugin])
    if dry_run and action in SUPPORTED_MUTATION_ACTIONS:
        cmd.append("-DryRun")
    if action == "ExportReport" and output_path:
        cmd.extend(["-OutputPath", output_path])
    if action == "WatchStream" and watch_timeout_seconds > 0:
        cmd.extend(["-WatchTimeoutSeconds", str(int(watch_timeout_seconds))])
    if json_output_path is not None and not is_tui:
        cmd.extend(["-JsonOutputPath", str(json_output_path)])
    return cmd


def log_envelope(env: CrashGuardEnvelope, stderr_text: str = "") -> None:
    """Forward PS1 auditTrace, error, and stderr diagnostics to OwlManager76's logger."""
    for entry in env.audit_trace:
        lvl = entry.level if entry.level in ("DEBUG", "INFO", "WARN", "ERROR") else "INFO"
        comp = f"/{entry.component}" if entry.component else ""
        emit(lvl, f"[CrashGuard{comp}] {entry.message}")
    if stderr_text and stderr_text.strip():
        emit("DEBUG", f"[CrashGuard/stderr] {stderr_text.strip()[:1200]}")
    if not env.ok and env.error:
        emit("ERROR", f"[CrashGuard/{env.action}] {env.error}")


# ── WatchStream session ─────────────────────────────────────────────────────


class CrashWatchSession:
    """Manages an active asynchronous WatchStream NDJSON child PowerShell process."""

    def __init__(
        self,
        proc: subprocess.Popen[str],
        *,
        on_event: Callable[[WatchEvent], None],
        on_error: Callable[[Exception], None] | None = None,
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        self._proc = proc
        self._on_event = on_event
        self._on_error = on_error
        self._on_finished = on_finished
        self._stopped = threading.Event()
        with _ACTIVE_WATCH_LOCK:
            _ACTIVE_WATCH_PROCS.add(proc)
        self._stderr_thread = threading.Thread(target=self._drain_stderr, name="crash-watch-err", daemon=True)
        self._stdout_thread = threading.Thread(target=self._read_stdout, name="crash-watch-out", daemon=True)
        self._stderr_thread.start()
        self._stdout_thread.start()

    @property
    def running(self) -> bool:
        return not self._stopped.is_set() and self._proc.poll() is None

    def stop(self) -> None:
        """Cancel WatchStream and terminate the child PowerShell process cleanly."""
        if self._stopped.is_set():
            return
        self._stopped.set()
        _terminate_proc(self._proc)
        with _ACTIVE_WATCH_LOCK:
            _ACTIVE_WATCH_PROCS.discard(self._proc)

    def _drain_stderr(self) -> None:
        stream = self._proc.stderr
        if stream is None:
            return
        try:
            for line in stream:
                txt = line.strip()
                if txt:
                    emit("DEBUG", f"[CrashGuard/watch-stderr] {txt[:500]}")
        except Exception:
            pass

    def _read_stdout(self) -> None:
        stream = self._proc.stdout
        try:
            if stream is not None:
                for raw_line in stream:
                    if self._stopped.is_set():
                        break
                    try:
                        event = parse_ndjson_line(raw_line)
                    except CrashGuardSchemaError as exc:
                        emit("WARN", f"[CrashGuard/watch] {exc}")
                        if self._on_error is not None and not self._stopped.is_set():
                            self._on_error(exc)
                        continue
                    if event is None:
                        continue
                    self._on_event(event)
        except Exception as exc:
            if not self._stopped.is_set():
                emit_exception("Crash Guard WatchStream reader failed", exc)
                if self._on_error is not None:
                    self._on_error(exc)
        finally:
            self._stopped.set()
            _terminate_proc(self._proc, grace_sec=0.2)
            with _ACTIVE_WATCH_LOCK:
                _ACTIVE_WATCH_PROCS.discard(self._proc)
            if self._on_finished is not None:
                try:
                    self._on_finished()
                except Exception as exc:
                    emit_exception("Crash Guard WatchStream finish callback failed", exc)


# ── Service wrapper ─────────────────────────────────────────────────────────


class CrashGuardService:
    """Executes D3D11 Crash Guard actions via the bundled PowerShell engine."""

    def __init__(
        self,
        *,
        script_path: Path | None = None,
        ps_exe: Path | None = None,
        rollback_state_path: Path | None = None,
    ) -> None:
        self._script_path = script_path
        self._ps_exe = ps_exe
        self._rollback_state_path = rollback_state_path

    def script_path(self) -> Path:
        return self._script_path or resolve_script_path()

    def ps_exe(self) -> Path:
        return self._ps_exe or find_powershell()

    def rollback_state_path(self) -> Path:
        return self._rollback_state_path or get_crash_guard_rollback_file()

    def _run_json_command(
        self,
        cmd: list[str],
        *,
        timeout: float = 60.0,
        cancel: threading.Event | None = None,
    ) -> CrashGuardEnvelope:
        kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = _CREATE_NO_WINDOW

        proc = subprocess.Popen(cmd, **kwargs)
        stdout_buf: list[str] = []
        stderr_buf: list[str] = []

        def _pump(pipe: Any, target: list[str]) -> None:
            try:
                if pipe is not None:
                    target.append(pipe.read())
            except Exception:
                pass

        t_out = threading.Thread(target=_pump, args=(proc.stdout, stdout_buf), daemon=True)
        t_err = threading.Thread(target=_pump, args=(proc.stderr, stderr_buf), daemon=True)
        t_out.start()
        t_err.start()

        deadline = time.monotonic() + max(1.0, timeout)
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                _terminate_proc(proc)
                raise CrashGuardTimeoutError(tr("Crash Guard action was cancelled."))
            if time.monotonic() >= deadline:
                _terminate_proc(proc)
                raise CrashGuardTimeoutError(
                    tr("Crash Guard did not finish within {sec} seconds.", sec=int(timeout))
                )
            time.sleep(0.05)

        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
        raw_out = "".join(stdout_buf)
        raw_err = "".join(stderr_buf)

        env = parse_envelope(raw_out)
        log_envelope(env, raw_err)
        if not env.ok:
            raise CrashGuardError(
                env.error or f"Crash Guard action {env.action!r} failed (exit={proc.returncode}).",
                audit_trace=list(env.audit_trace),
            )
        return env

    def _run_elevated_json(
        self,
        ps_exe: Path,
        args: list[str],
        *,
        result_path: Path,
        timeout: float = 120.0,
    ) -> CrashGuardEnvelope:
        from .win_elevate import run_elevated

        exit_code = run_elevated(ps_exe, args, show=False, timeout=timeout)
        if not result_path.is_file():
            raise CrashGuardError(
                f"Elevated Crash Guard exited with code {exit_code} without writing a result envelope."
            )
        raw_out = result_path.read_text(encoding="utf-8", errors="replace")
        env = parse_envelope(raw_out)
        log_envelope(env)
        if not env.ok:
            raise CrashGuardError(
                env.error or f"Elevated Crash Guard action {env.action!r} failed (exit={exit_code}).",
                audit_trace=list(env.audit_trace),
            )
        return env

    def scan(
        self,
        *,
        game_data_dir: str = "",
        edition: str = "steam",
        lookback_days: int = 7,
        timeout: float = 60.0,
        cancel: threading.Event | None = None,
    ) -> tuple[ScanSnapshot, tuple[AuditTraceEntry, ...]]:
        cmd = build_command(
            self.ps_exe(),
            self.script_path(),
            "Scan",
            game_path=game_root_from_data_dir(game_data_dir),
            process_name=process_name_for_edition(edition),
            rollback_state_path=self.rollback_state_path(),
            lookback_days=lookback_days,
        )
        env = self._run_json_command(cmd, timeout=timeout, cancel=cancel)
        return parse_scan_snapshot(env.data), env.audit_trace

    def run_action(
        self,
        req: ActionRequest,
        *,
        game_data_dir: str = "",
        edition: str = "steam",
        dry_run: bool = False,
        elevate: bool = False,
        timeout: float = 90.0,
        cancel: threading.Event | None = None,
    ) -> ActionResult:
        if req.action_id not in SUPPORTED_MUTATION_ACTIONS:
            raise CrashGuardError(f"Unsupported Crash Guard action: {req.action_id!r}")
        ps_exe = self.ps_exe()
        script = self.script_path()
        game_path = game_root_from_data_dir(game_data_dir)
        proc_name = process_name_for_edition(edition)
        rb_path = self.rollback_state_path()

        if elevate and not dry_run:
            with safe_temp_dir("crash_guard_elev_") as tmp_dir:
                out_file = tmp_dir / "result.json"
                full_cmd = build_command(
                    ps_exe,
                    script,
                    req.action_id,
                    game_path=game_path,
                    process_name=proc_name,
                    rollback_state_path=rb_path,
                    disable_services=req.disable_services,
                    disable_reg_hooks=req.disable_reg_hooks,
                    disable_scheduled_tasks=req.disable_scheduled_tasks,
                    plugin_mode=req.plugin_mode,
                    target_plugin=req.target_plugin,
                    dry_run=False,
                    json_output_path=out_file,
                )
                env = self._run_elevated_json(ps_exe, full_cmd[1:], result_path=out_file, timeout=timeout)
        else:
            cmd = build_command(
                ps_exe,
                script,
                req.action_id,
                game_path=game_path,
                process_name=proc_name,
                rollback_state_path=rb_path,
                disable_services=req.disable_services,
                disable_reg_hooks=req.disable_reg_hooks,
                disable_scheduled_tasks=req.disable_scheduled_tasks,
                plugin_mode=req.plugin_mode,
                target_plugin=req.target_plugin,
                dry_run=dry_run,
            )
            env = self._run_json_command(cmd, timeout=timeout, cancel=cancel)

        return parse_action_result(
            req.action_id,
            env.data,
            is_admin=env.is_admin,
            audit_trace=env.audit_trace,
        )

    def export_report(
        self,
        *,
        output_path: str = "",
        game_data_dir: str = "",
        edition: str = "steam",
        lookback_days: int = 7,
        timeout: float = 60.0,
    ) -> ExportResult:
        cmd = build_command(
            self.ps_exe(),
            self.script_path(),
            "ExportReport",
            game_path=game_root_from_data_dir(game_data_dir),
            process_name=process_name_for_edition(edition),
            rollback_state_path=self.rollback_state_path(),
            lookback_days=lookback_days,
            output_path=output_path,
        )
        env = self._run_json_command(cmd, timeout=timeout)
        out_path = _as_str(_as_dict(env.data).get("outputPath"))
        return ExportResult(output_path=out_path, audit_trace=env.audit_trace)

    def open_standalone_tui(
        self,
        *,
        game_data_dir: str = "",
        edition: str = "steam",
        lookback_days: int = 7,
    ) -> subprocess.Popen[Any]:
        cmd = build_command(
            self.ps_exe(),
            self.script_path(),
            "TUI",
            game_path=game_root_from_data_dir(game_data_dir),
            process_name=process_name_for_edition(edition),
            rollback_state_path=self.rollback_state_path(),
            lookback_days=lookback_days,
            json_mode=False,
        )
        kwargs: dict[str, Any] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = _CREATE_NEW_CONSOLE
        emit("INFO", "[CrashGuard] Launching standalone interactive TUI window.")
        return subprocess.Popen(cmd, **kwargs)

    def start_watch(
        self,
        *,
        game_data_dir: str = "",
        edition: str = "steam",
        watch_timeout_seconds: int = 0,
        on_event: Callable[[WatchEvent], None],
        on_error: Callable[[Exception], None] | None = None,
        on_finished: Callable[[], None] | None = None,
    ) -> CrashWatchSession:
        cmd = build_command(
            self.ps_exe(),
            self.script_path(),
            "WatchStream",
            game_path=game_root_from_data_dir(game_data_dir),
            process_name=process_name_for_edition(edition),
            rollback_state_path=self.rollback_state_path(),
            watch_timeout_seconds=watch_timeout_seconds,
        )
        kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = _CREATE_NO_WINDOW
        proc = subprocess.Popen(cmd, **kwargs)
        emit("INFO", f"[CrashGuard] WatchStream started (PID={proc.pid}, timeout={watch_timeout_seconds}s).")
        return CrashWatchSession(proc, on_event=on_event, on_error=on_error, on_finished=on_finished)
