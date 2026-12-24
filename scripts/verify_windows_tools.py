"""Check the performance tools against real Windows and the real NVIDIA Profile Inspector.

Runs on a throwaway GitHub Actions computer, because it changes a Windows setting. That computer has
no NVIDIA card, so Profile Inspector runs with its built-in stand-in for the driver (-mock).
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from owlmanager76 import nvidia_profile as nv  # noqa: E402
from owlmanager76 import system_timer  # noqa: E402
from owlmanager76.win_elevate import run_elevated  # noqa: E402

# Imports the files the way the command line does and writes the resulting profile after each one.
# PowerShell keeps -mock on its command line, where Profile Inspector looks for it.
_DRIVE = r"""
param([string]$Exe, [string]$Folder, [switch]$mock)
$ErrorActionPreference = 'Stop'
trap {
    Write-Output "Line $($_.InvocationInfo.ScriptLineNumber): $($_.Exception)"
    exit 1
}
[Reflection.Assembly]::LoadFrom($Exe) | Out-Null
$app = New-Object nvidiaProfileInspector.AppBootstrapper
# The program keeps this in a private field, and its services look there
[nvidiaProfileInspector.App].GetField('_bootstrapper', [Reflection.BindingFlags]'Static,NonPublic').SetValue($null, $app)
$app.Initialize()
$service = $app.Resolve([nvidiaProfileInspector.Common.DrsImportService])
foreach ($step in @('1-old-Merge', '2-apply-Merge', '3-undo-Replace')) {
    $mode = [nvidiaProfileInspector.Common.ProfileImportMode]($step.Split('-')[2])
    $problem = $service.ImportProfiles([string[]]@("$Folder\$step.nip"), $mode)
    if ($problem) { throw "${step}: $problem" }
    $names = New-Object 'System.Collections.Generic.List[string]'
    $names.Add('Fallout 76')
    $service.ExportProfiles($names, "$Folder\$step.out.nip", $false)
}
"""


def exported(path: Path) -> tuple[dict[int, str], list[str]]:
    # Profile Inspector declares UTF-16 here but writes UTF-8, so the text is decoded first
    root = ET.fromstring(path.read_text(encoding="utf-8-sig"))
    settings = {int(row.findtext("SettingID")): row.findtext("SettingValue") for row in root.iter("ProfileSetting")}
    return settings, [node.text for node in root.iter("string")]


def check_profile_inspector(work: Path) -> None:
    archive = nv.fetch_inspector()
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        zf.extractall(work / "inspector")
    exe = work / "inspector" / "nvidiaProfileInspector.exe"

    other = 0x1057EB71  # power management mode, set by the user before
    old = {other: nv.SettingValue("Power management mode", "1"), nv.VSYNC: nv.SettingValue("Vertical Sync", "138504007")}
    wanted = nv.wanted_settings(True, True, 122)
    changed = {key: nv.SettingValue(nv._SETTING_NAMES[key], str(value)) for key, value in wanted.items()}
    apps = [("Fallout76.exe", ""), ("Project76_GamePass.exe", "")]
    for name, data in {
        "1-old-Merge": nv.build_nip("Fallout 76", apps, old),
        "2-apply-Merge": nv.build_nip("Fallout 76", apps[:1], changed),
        "3-undo-Replace": nv.build_nip("Fallout 76", apps, old),
    }.items():
        (work / f"{name}.nip").write_bytes(data)

    script = work / "drive.ps1"
    script.write_text(_DRIVE, encoding="utf-8-sig")
    run = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Exe", str(exe), "-Folder", str(work), "-mock"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        timeout=180,
    )
    print(run.stdout.strip())
    assert run.returncode == 0, "PowerShell could not drive Profile Inspector"
    names = sorted(name for name, _file in apps)
    before = {key: value.value for key, value in old.items()}
    for step, expected in {
        "1-old-Merge": before,
        "2-apply-Merge": before | {key: str(value) for key, value in wanted.items()},
        "3-undo-Replace": before,
    }.items():
        settings, programs = exported(work / f"{step}.out.nip")
        assert settings == expected, f"{step}: {settings} instead of {expected}"
        assert sorted(programs) == names, f"{step}: {programs}"
        print(f"  {step}: {len(settings)} settings, as expected")

    started = time.monotonic()
    code = run_elevated(exe, [str(work / "2-apply-Merge.nip"), "-silentImport", "-mergeImport", "-mock"], show=True, timeout=90)
    assert code == 0, f"the program ended with code {code}"
    print(f"  silent import as administrator ended by itself after {time.monotonic() - started:.1f} s")


def check_timer() -> None:
    print(f"  reach on this Windows version: {system_timer.reach()}, step now: {system_timer.current_ms()} ms")
    request = system_timer.TimerRequest()
    request.set(True)
    print(f"  with the request: {system_timer.current_ms()} ms")
    assert system_timer.current_ms() <= 1.0
    request.set(False)
    before = system_timer.shared_requests_on()  # GitHub's Windows image has it on already
    key = rf"HKLM\{system_timer._KEY}"
    print(subprocess.run(["reg", "query", key, "/v", system_timer._VALUE], capture_output=True, text=True).stdout.strip())
    for on in (not before, before):
        system_timer.set_shared_requests(on)
        assert system_timer.shared_requests_on() is on
        print(f"  the Windows setting was turned {'on' if on else 'off'}")


def main() -> int:
    if sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true":
        print("This check changes a Windows setting, so it only runs on GitHub Actions.")
        return 1
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        os.environ["OWLMANAGER_HOME"] = str(Path(tmp) / "home")
        print("NVIDIA Profile Inspector")
        check_profile_inspector(Path(tmp))
        print("System timer")
        check_timer()
    print("All checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
