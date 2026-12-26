<#
.SYNOPSIS
    OwlManager76 D3D11 Crash Guard - All-in-One TUI Dashboard, Plugin Crash Handler,
    Overlay Conflict Remediator, and Headless JSON/NDJSON Backend Module.

.DESCRIPTION
    Single self-contained PowerShell 5.1 & 7+ engine that runs in three modes:
      1. Interactive 7-Tab TUI Dashboard (default -Action TUI)
      2. Headless JSON / NDJSON IPC Backend for OwlManager76 (-Action Scan|KillOverlays|... -Json)
      3. Dot-Sourceable PowerShell Library (. .\OwlManager76.D3D11CrashGuard.ps1 or -AsLibrary)

    Capabilities:
      - Correlates Windows Event ID 1000 (Application Error), Event ID 1001 (WER),
        Event ID 4101 (GPU TDR), local .dmp dumps, xscal.log, and active D3D11 hooks.
      - Distinguishes local game-root d3d11.dll/dxgi.dll proxies from System32 D3D11
        and identifies xScal's own proxy via version metadata so it is never misflagged.
      - Validates PE architecture (x64/x86/ARM64/corrupt) on proxies and plugin DLLs.
      - Detects active overlays, persistent audio OSD services (Nahimic/Sonic Studio),
        registry hooks (GameDVR/AppInit_DLLs), and live injected DLLs in memory.
      - Provides fully reversible conflict remediation with -DryRun preview and rollback:
        overlay/watchdog kill, service/registry mitigation, proxy quarantine, plugin
        isolation (FaultingOnly / All / BisectHalf / KeepSingle), xScalPriority toggle,
        WER LocalDumps setup, and RestoreAll.

.EXAMPLE
    .\OwlManager76.D3D11CrashGuard.ps1
    Launches the interactive 7-tab TUI dashboard.

.EXAMPLE
    .\OwlManager76.D3D11CrashGuard.ps1 -Action Scan -Json -GamePath "C:\Games\Fallout76"
    Returns a strict UTF-8 JSON diagnostic envelope (schemaVersion 1.0.0) for OwlManager76.

.EXAMPLE
    .\OwlManager76.D3D11CrashGuard.ps1 -Action KillOverlays -DisableServices -DisableRegHooks -DryRun -Json
    Previews overlay/service/registry remediation changes without mutating system state.
#>

[CmdletBinding()]
param(
    [ValidateSet(
        "TUI",
        "Scan",
        "KillOverlays",
        "SuppressAmdOverlay",
        "QuarantineProxies",
        "QuarantinePlugins",
        "DisableXScalPriority",
        "EnableWerDumps",
        "RestoreAll",
        "WatchStream",
        "ExportReport"
    )]
    [string]$Action = "TUI",

    [string]$GamePath = "",

    [string]$ProcessName = "Fallout76.exe",

    [ValidateRange(1, 365)]
    [int]$LookbackDays = 7,

    [ValidateSet("FaultingOnly", "All", "BisectHalf", "KeepSingle")]
    [string]$PluginMode = "FaultingOnly",

    [string]$TargetPlugin = "",

    [switch]$DisableServices,

    [switch]$DisableRegHooks,

    [switch]$DisableScheduledTasks,

    [switch]$DryRun,

    [switch]$Json,

    [switch]$NoTui,

    [switch]$AsLibrary,

    [string]$RollbackStatePath = "",

    [string]$OutputPath = "",

    [ValidateRange(0, 86400)]
    [int]$WatchTimeoutSeconds = 0,

    [string]$JsonOutputPath = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# ==============================================================================
# 1. CONSTANTS, CONFIGURATION & STRUCTURED AUDIT TRACE
# ==============================================================================

$script:SchemaVersion   = "1.0.0"
$script:ToolVersion     = "2.0.0"
$script:JsonModeActive  = [bool]$Json
$script:ShowDebugTrace  = ($PSBoundParameters.ContainsKey("Verbose") -or ($VerbosePreference -ne "SilentlyContinue"))
$script:AuditTrace      = New-Object System.Collections.Generic.List[PSCustomObject]

# Normalize target executable name
$ProcessName = $ProcessName.Trim()
if ([string]::IsNullOrWhiteSpace($ProcessName)) { $ProcessName = "Fallout76.exe" }
if (-not $ProcessName.EndsWith(".exe", [System.StringComparison]::OrdinalIgnoreCase)) {
    $ProcessName = "$ProcessName.exe"
}
$script:ProcessBaseName = [System.IO.Path]::GetFileNameWithoutExtension($ProcessName)

# Safe UTF-8 console encoding setup (important for JSON IPC & TUI box-drawing)
try {
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
} catch {
    # Non-fatal in redirected/headless hosts without console handle
}

# ANSI escape helper (disabled automatically in -Json or -NoTui mode)
$script:Esc = [char]27
function Get-Ansi {
    param([string]$Code)
    if ($script:JsonModeActive -or $NoTui) { return "" }
    return "$($script:Esc)[$Code"
}

$script:C_RESET   = Get-Ansi "0m"
$script:C_BOLD    = Get-Ansi "1m"
$script:C_RED     = Get-Ansi "91m"
$script:C_GREEN   = Get-Ansi "92m"
$script:C_YELLOW  = Get-Ansi "93m"
$script:C_CYAN    = Get-Ansi "96m"
$script:C_MAGENTA = Get-Ansi "95m"
$script:C_WHITE   = Get-Ansi "97m"
$script:C_GRAY    = Get-Ansi "90m"
$script:C_BG_TAB  = Get-Ansi "48;5;236m"
$script:C_BG_ACT  = Get-Ansi "48;5;31m"

# Known D3D11/DXGI overlay / hook injector process signatures
$script:KnownOverlaySignatures = @(
    @{ Proc = "RTSS";                  Name = "RivaTuner Statistics Server (RTSS)"; Risk = "HIGH";   Hook = "Direct D3D11/DXGI Present & CreateDevice hook; #1 cause of post-D3D11 crashes with custom loaders." }
    @{ Proc = "RTSSHooksLoader64";     Name = "RTSS 64-bit Hook Loader";            Risk = "HIGH";   Hook = "Injects RTSSHooks64.dll into D3D11 swapchains." }
    @{ Proc = "MSIAfterburner";        Name = "MSI Afterburner";                    Risk = "HIGH";   Hook = "Auto-respawns RTSS OSD hooker if running." }
    @{ Proc = "NVIDIA Overlay";        Name = "NVIDIA App Overlay";                 Risk = "HIGH";   Hook = "Hooks DXGI/D3D11 swapchain creation and Present." }
    @{ Proc = "NVIDIA Share";          Name = "NVIDIA GeForce Share / ShadowPlay";  Risk = "HIGH";   Hook = "Injects nvspcap64.dll into D3D11/DXGI pipeline." }
    @{ Proc = "nvsphelper64";          Name = "NVIDIA Share Helper";                Risk = "MEDIUM"; Hook = "Companion helper for NVIDIA Overlay capture." }
    @{ Proc = "RadeonSoftware";        Name = "AMD Software: Adrenalin Overlay";    Risk = "HIGH";   Hook = "AMD in-game metrics/ReLive hooks DXGI/D3D11." }
    @{ Proc = "AMDRSServ";             Name = "AMD Radeon Settings Service";        Risk = "MEDIUM"; Hook = "Provides AMD overlay/recording hook infrastructure." }
    @{ Proc = "AMDRSSrcExt";           Name = "AMD Radeon Software Source Extension"; Risk = "HIGH"; Hook = "Captures/hooks DXGI frames for AMD ReLive/overlay; respawns with Adrenalin." }
    @{ Proc = "amdow";                 Name = "AMD Overlay Window";                 Risk = "HIGH";   Hook = "AMD in-game overlay renderer process." }
    @{ Proc = "cncmd";                 Name = "AMD Adrenalin Command Launcher";     Risk = "MEDIUM"; Hook = "Launches and respawns RadeonSoftware.exe via StartCN scheduled task." }
    @{ Proc = "RSServCmd";             Name = "AMD Radeon Settings Service Launcher"; Risk = "MEDIUM"; Hook = "Launches AMDRSServ.exe via StartDVR scheduled task." }
    @{ Proc = "GameOverlayUI";         Name = "Steam In-Game Overlay UI";           Risk = "HIGH";   Hook = "Injects GameOverlayRenderer64.dll into D3D11CreateDeviceAndSwapChain." }
    @{ Proc = "steam";                 Name = "Steam Client (Overlay Injector)";    Risk = "MEDIUM"; Hook = "Injects GameOverlayRenderer64.dll unless Steam Overlay is disabled per-game. Protected launcher." }
    @{ Proc = "Discord";               Name = "Discord Overlay";                    Risk = "HIGH";   Hook = "Injects DiscordHook64.dll into D3D11 Present." }
    @{ Proc = "DiscordPTB";            Name = "Discord PTB Overlay";                Risk = "HIGH";   Hook = "Injects DiscordHook64.dll into D3D11 Present." }
    @{ Proc = "DiscordCanary";         Name = "Discord Canary Overlay";             Risk = "HIGH";   Hook = "Injects DiscordHook64.dll into D3D11 Present." }
    @{ Proc = "GameBar";               Name = "Xbox Game Bar";                      Risk = "MEDIUM"; Hook = "Windows GameDVR DXGI hook." }
    @{ Proc = "GameBarFTServer";       Name = "Xbox Game Bar Capture Server";       Risk = "MEDIUM"; Hook = "DXGI frame capture hook." }
    @{ Proc = "Overwolf";              Name = "Overwolf Overlay";                   Risk = "HIGH";   Hook = "Injects ow-graphics-vulkan/d3d11 hooks; frequent proxy conflict." }
    @{ Proc = "OverwolfBrowser";       Name = "Overwolf Browser Helper";            Risk = "MEDIUM"; Hook = "Overwolf overlay UI companion." }
    @{ Proc = "SKIF";                  Name = "Special K Injection Frontend";       Risk = "HIGH";   Hook = "Global DXGI/D3D11 wrapper/injector; directly collides with xScal D3D11 hook." }
    @{ Proc = "NahimicSvc64";          Name = "Nahimic Audio OSD Service";          Risk = "HIGH";   Hook = "Notorious global D3D11/DXGI injector causing instant crashes in modded games." }
    @{ Proc = "NahimicSvc32";          Name = "Nahimic 32-bit Service";             Risk = "HIGH";   Hook = "Companion Nahimic injector." }
    @{ Proc = "Nahimic3";              Name = "Nahimic 3 UI";                       Risk = "MEDIUM"; Hook = "Audio OSD overlay controller." }
    @{ Proc = "SS3Svc64";              Name = "ASUS Sonic Studio 3 OSD";            Risk = "HIGH";   Hook = "A-Volute/Nahimic-based global D3D11 hooker." }
    @{ Proc = "obs64";                 Name = "OBS Studio (Game Capture)";          Risk = "MEDIUM"; Hook = "graphics-hook64.dll hooks D3D11/DXGI when Game Capture is active." }
    @{ Proc = "Streamlabs OBS";        Name = "Streamlabs Desktop";                 Risk = "MEDIUM"; Hook = "Game Capture D3D11/DXGI hook." }
    @{ Proc = "Medal";                 Name = "Medal.tv Clipper";                   Risk = "HIGH";   Hook = "Injects D3D11 capture hook at device creation." }
    @{ Proc = "MedalEncoder";          Name = "Medal.tv Encoder";                   Risk = "MEDIUM"; Hook = "Companion Medal capture process." }
    @{ Proc = "Fraps";                 Name = "FRAPS";                              Risk = "HIGH";   Hook = "Legacy D3D11 hooker incompatible with modern loaders." }
    @{ Proc = "bdcam";                 Name = "Bandicam";                           Risk = "HIGH";   Hook = "Injects bdcap64.dll into D3D11." }
    @{ Proc = "Dxtory";                Name = "Dxtory";                             Risk = "HIGH";   Hook = "Direct D3D11 frame hooker." }
    @{ Proc = "FPSMonitor";            Name = "FPS Monitor";                        Risk = "HIGH";   Hook = "Injects D3D11/DXGI OSD hook." }
    @{ Proc = "PlayClaw6";             Name = "PlayClaw Overlay";                   Risk = "HIGH";   Hook = "Injects D3D11 OSD hook." }
    @{ Proc = "EADesktop";             Name = "EA App (In-Game Overlay)";           Risk = "LOW";    Hook = "IGO64.dll overlay if enabled. Protected launcher." }
    @{ Proc = "EpicGamesLauncher";     Name = "Epic Games Launcher (EOS Overlay)";  Risk = "LOW";    Hook = "EOSOVH-Win64-Shipping.dll if active. Protected launcher." }
)

$script:OverlayDllRegex               = "gameoverlayrenderer|rtsshooks|discordhook|nvspcap|nahimic|reshade|specialk|owclient|ow-graphics|graphics-hook|amdhk|amdihk|amddvr|ss3devprops|devprops2|productinfo|a-volute|k_fps|fpsmon|medal|igo64|eosovh|fraps|bdcap|dxtory"
$script:ProtectedLauncherProcesses    = @("steam", "eadesktop", "epicgameslauncher", "bethesdanetlauncher", "explorer", "svchost", "dwm", "csrss")
$script:PersistentOverlayServiceRegex = "Nahimic|A-Volute|SonicStudio|SS3Svc"
$script:AmdOverlayProcesses           = @("RadeonSoftware", "AMDRSServ", "AMDRSSrcExt", "amdow", "cncmd", "RSServCmd")
$script:AmdOverlayScheduledTasks      = @("StartCN", "StartDVR")
$script:OverlayCompanionWatchdogs     = @{
    "rtss"           = @("RTSSHooksLoader64", "RTSSHooksLoader", "MSIAfterburner", "EncoderServer", "EncoderServer64")
    "msiafterburner" = @("RTSS", "RTSSHooksLoader64", "RTSSHooksLoader")
    "nvidia overlay" = @("NVIDIA Share", "nvsphelper64")
    "nvidia share"   = @("NVIDIA Overlay", "nvsphelper64")
    "radeonsoftware" = @("AMDRSServ", "AMDRSSrcExt", "cncmd", "amdow", "RSServCmd")
    "amdrsserv"      = @("RadeonSoftware", "AMDRSSrcExt", "cncmd", "amdow", "RSServCmd")
    "amdrssrcext"    = @("RadeonSoftware", "AMDRSServ", "cncmd", "amdow", "RSServCmd")
    "cncmd"          = @("RadeonSoftware", "AMDRSServ", "AMDRSSrcExt", "amdow", "RSServCmd")
    "amdow"          = @("RadeonSoftware", "AMDRSServ", "AMDRSSrcExt", "cncmd", "RSServCmd")
    "overwolf"       = @("OverwolfBrowser", "OverwolfHelper", "OverwolfHelper64")
    "gamebar"        = @("GameBarFTServer", "GameBarPresenceWriter")
    "nahimicsvc64"   = @("NahimicSvc32", "Nahimic3", "SS3Svc64", "SS3Svc32")
    "medal"          = @("MedalEncoder")
}

function Add-AuditTrace {
    <#
    .SYNOPSIS
        Records structured diagnostic trace entries for Tab [6], -Verbose, and JSON output.
    #>
    param(
        [ValidateSet("DEBUG", "INFO", "WARN", "ERROR")]
        [string]$Level,
        [string]$Component,
        [string]$Message
    )
    $entry = [PSCustomObject]@{
        Time      = (Get-Date).ToString("HH:mm:ss.fff")
        Level     = $Level
        Component = $Component
        Message   = $Message
    }
    $script:AuditTrace.Add($entry)
    if ($script:AuditTrace.Count -gt 300) {
        $script:AuditTrace.RemoveAt(0)
    }
    if (-not $script:JsonModeActive -and $script:ShowDebugTrace) {
        Write-Verbose ("[{0}] [{1}] {2}" -f $Level, $Component, $Message)
    }
}

function Test-IsAdministrator {
    try {
        return ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
            [Security.Principal.WindowsBuiltInRole]::Administrator
        )
    } catch {
        Add-AuditTrace -Level "WARN" -Component "Security" -Message "Failed to check Administrator role: $($_.Exception.Message)"
        return $false
    }
}

function Get-ExceptionCodeInfo {
    param([string]$HexCode)
    if ([string]::IsNullOrWhiteSpace($HexCode)) {
        return [PSCustomObject]@{ Code = "0x00000000"; Name = "Unknown"; Meaning = "No exception code reported." }
    }
    $clean = $HexCode.Trim().ToLower()
    if (-not $clean.StartsWith("0x")) { $clean = "0x$clean" }
    $map = @{
        "0xc0000005" = @{ Name = "STATUS_ACCESS_VIOLATION";     Meaning = "Invalid memory read/write/execute (corrupted D3D11 vtable hook, null pointer, or ABI/RVA mismatch)." }
        "0xc0000409" = @{ Name = "STATUS_STACK_BUFFER_OVERRUN"; Meaning = "Fast-fail / security check failure (stack corruption, ABI mismatch, or fatal C++ exception/abort)." }
        "0xc000001d" = @{ Name = "STATUS_ILLEGAL_INSTRUCTION";  Meaning = "Corrupted hook trampoline jump or incompatible CPU instruction." }
        "0xc00000fd" = @{ Name = "STATUS_STACK_OVERFLOW";       Meaning = "Infinite recursion (frequently caused by two D3D11/DXGI hooks calling each other in a loop)." }
        "0xc0000374" = @{ Name = "STATUS_HEAP_CORRUPTION";      Meaning = "Heap corruption across mismatched CRT/plugin boundaries." }
        "0xe06d7363" = @{ Name = "MSVC_CPP_EXCEPTION";          Meaning = "Unhandled C++ exception thrown inside a plugin or host DLL." }
        "0x80000003" = @{ Name = "STATUS_BREAKPOINT";           Meaning = "Debug breakpoint / assertion trap hit inside module." }
        "0xc0000135" = @{ Name = "STATUS_DLL_NOT_FOUND";        Meaning = "Missing dependent DLL (e.g., VC++ runtime or Address Library dependency)." }
        "0xc000007b" = @{ Name = "STATUS_INVALID_IMAGE_FORMAT"; Meaning = "x86/x64 architecture mismatch (32-bit proxy or plugin DLL loaded into 64-bit game)." }
    }
    if ($map.ContainsKey($clean)) {
        return [PSCustomObject]@{ Code = $clean; Name = $map[$clean].Name; Meaning = $map[$clean].Meaning }
    }
    return [PSCustomObject]@{ Code = $clean; Name = "WIN32_NTSTATUS"; Meaning = "Windows native exception ($clean)." }
}

function Read-TextFileShared {
    <#
    .SYNOPSIS
        Reads a file using FileShare.ReadWrite so active logs locked by the game do not fail.
    #>
    param(
        [string]$LiteralPath,
        [switch]$AsLines
    )
    $fs = $null
    $sr = $null
    try {
        $fs = [System.IO.File]::Open(
            $LiteralPath,
            [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::Read,
            [System.IO.FileShare]::ReadWrite
        )
        $sr = New-Object System.IO.StreamReader($fs, [System.Text.Encoding]::UTF8, $true)
        if ($AsLines) {
            $lines = New-Object System.Collections.Generic.List[string]
            while ($null -ne ($line = $sr.ReadLine())) {
                $lines.Add($line)
            }
            return ,($lines.ToArray())
        } else {
            return $sr.ReadToEnd()
        }
    } finally {
        if ($null -ne $sr) { $sr.Dispose() }
        if ($null -ne $fs) { $fs.Dispose() }
    }
}

function Write-TextFileUtf8NoBom {
    param(
        [string]$LiteralPath,
        [string]$Content
    )
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($LiteralPath, $Content, $utf8NoBom)
}

function Get-PeBitnessInfo {
    <#
    .SYNOPSIS
        Inspects the PE COFF header of a DLL/EXE to determine x64, x86, ARM64, or Invalid/Corrupt.
    #>
    param([string]$LiteralPath)
    $fs = $null
    $br = $null
    try {
        $fs = [System.IO.File]::Open(
            $LiteralPath,
            [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::Read,
            [System.IO.FileShare]::ReadWrite
        )
        if ($fs.Length -lt 64) { return "Corrupt(<64B)" }
        $br = New-Object System.IO.BinaryReader($fs)
        $mz = $br.ReadUInt16()
        if ($mz -ne 0x5A4D) { return "NotPE" }
        [void]$fs.Seek(0x3C, [System.IO.SeekOrigin]::Begin)
        $peOffset = $br.ReadInt32()
        if ($peOffset -lt 0 -or ($peOffset + 6) -gt $fs.Length) { return "CorruptPE" }
        [void]$fs.Seek($peOffset, [System.IO.SeekOrigin]::Begin)
        $peSig = $br.ReadUInt32()
        if ($peSig -ne 0x00004550) { return "InvalidPESig" }
        $machine = $br.ReadUInt16()
        switch ($machine) {
            0x8664 { return "x64" }
            0x014C { return "x86" }
            0xAA64 { return "ARM64" }
            default { return ("Unknown(0x{0:X4})" -f $machine) }
        }
    } catch {
        Add-AuditTrace -Level "WARN" -Component "PECheck" -Message "Failed reading PE header for '$LiteralPath': $($_.Exception.Message)"
        return "Unreadable"
    } finally {
        if ($null -ne $br) { $br.Dispose() }
        if ($null -ne $fs) { $fs.Dispose() }
    }
}

# ==============================================================================
# 2. GAME DIRECTORY AUTO-DETECTION
# ==============================================================================

function Find-GameDirectory {
    param([string]$ExplicitPath)

    if (-not [string]::IsNullOrWhiteSpace($ExplicitPath)) {
        $cleaned = $ExplicitPath.Trim('"').Trim()
        if (Test-Path -LiteralPath $cleaned -PathType Leaf) {
            $cleaned = Split-Path -Path $cleaned -Parent
        }
        if (Test-Path -LiteralPath $cleaned -PathType Container) {
            Add-AuditTrace -Level "INFO" -Component "PathFinder" -Message "Using explicit game directory: $cleaned"
            return $cleaned
        }
        Add-AuditTrace -Level "WARN" -Component "PathFinder" -Message "Explicit path not found: '$cleaned'. Falling back to auto-detection."
    }

    $candidates = New-Object System.Collections.Generic.List[string]

    # 1. Steam Registry + libraryfolders.vdf
    $steamPaths = New-Object System.Collections.Generic.List[string]
    foreach ($regPath in @(
        "HKCU:\Software\Valve\Steam",
        "HKLM:\SOFTWARE\WOW6432Node\Valve\Steam",
        "HKLM:\SOFTWARE\Valve\Steam"
    )) {
        try {
            if (Test-Path -Path $regPath) {
                $p = Get-ItemProperty -Path $regPath -ErrorAction Stop
                foreach ($propName in @("SteamPath", "InstallPath")) {
                    if ($p.PSObject.Properties[$propName] -and -not [string]::IsNullOrWhiteSpace($p.$propName)) {
                        $sp = $p.$propName.Replace("/", "\")
                        if (-not ($steamPaths -contains $sp)) { $steamPaths.Add($sp) }
                    }
                }
            }
        } catch {
            Add-AuditTrace -Level "DEBUG" -Component "PathFinder" -Message "Steam registry read skipped ($regPath): $($_.Exception.Message)"
        }
    }

    foreach ($sp in $steamPaths) {
        $candidates.Add((Join-Path $sp "steamapps\common\Fallout76"))
        $vdf = Join-Path $sp "steamapps\libraryfolders.vdf"
        if (Test-Path -LiteralPath $vdf -PathType Leaf) {
            try {
                $vdfContent = Read-TextFileShared -LiteralPath $vdf
                if (-not [string]::IsNullOrEmpty($vdfContent)) {
                    $regexMatches = [regex]::Matches($vdfContent, '"path"\s+"([^"]+)"')
                    foreach ($m in $regexMatches) {
                        $libPath = $m.Groups[1].Value -replace '\\\\', '\'
                        $candidates.Add((Join-Path $libPath "steamapps\common\Fallout76"))
                    }
                }
            } catch {
                Add-AuditTrace -Level "WARN" -Component "PathFinder" -Message "Failed parsing libraryfolders.vdf '$vdf': $($_.Exception.Message)"
            }
        }
    }

    # 2. Windows Uninstall Registry (Steam App 1151340 or Fallout 76)
    foreach ($uninst in @(
        "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 1151340",
        "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 1151340"
    )) {
        try {
            if (Test-Path -Path $uninst) {
                $u = Get-ItemProperty -Path $uninst -ErrorAction Stop
                if ($u.PSObject.Properties["InstallLocation"] -and -not [string]::IsNullOrWhiteSpace($u.InstallLocation)) {
                    $candidates.Add($u.InstallLocation)
                }
            }
        } catch {
            Add-AuditTrace -Level "DEBUG" -Component "PathFinder" -Message "Uninstall key check failed ($uninst): $($_.Exception.Message)"
        }
    }

    # 3. Common fallback locations across drives
    foreach ($drive in @("C:", "D:", "E:", "F:", "G:")) {
        $candidates.Add("$drive\SteamLibrary\steamapps\common\Fallout76")
        $candidates.Add("$drive\Program Files (x86)\Steam\steamapps\common\Fallout76")
        $candidates.Add("$drive\XboxGames\Fallout 76\Content")
    }

    foreach ($cand in ($candidates | Select-Object -Unique)) {
        if (-not [string]::IsNullOrWhiteSpace($cand) -and (Test-Path -LiteralPath $cand -PathType Container)) {
            $exeCheck = Join-Path $cand $ProcessName
            if (Test-Path -LiteralPath $exeCheck -PathType Leaf) {
                Add-AuditTrace -Level "INFO" -Component "PathFinder" -Message "Auto-detected game directory: $cand"
                return $cand
            }
        }
    }

    Add-AuditTrace -Level "WARN" -Component "PathFinder" -Message "Could not auto-detect directory containing $ProcessName."
    return ""
}

# ==============================================================================
# 3. DIAGNOSTIC SCANNERS (OVERLAYS, REGISTRY, LIVE MODULES, DIR/XSCAL, EVENTS)
# ==============================================================================

function Get-OverlayHooks {
    <#
    .SYNOPSIS
        Enumerates running D3D11/DXGI overlay injectors and persistent audio OSD services.
        Uses unary comma return to avoid StrictMode array-unrolling bugs.
    #>
    $found = New-Object System.Collections.Generic.List[PSCustomObject]
    $runningProcs = @()
    try {
        $runningProcs = @(Get-Process -ErrorAction Stop)
    } catch {
        Add-AuditTrace -Level "ERROR" -Component "Overlays" -Message "Failed enumerating running processes: $($_.Exception.Message)"
    }

    $procByName = @{}
    foreach ($p in $runningProcs) {
        $key = $p.ProcessName.ToLower()
        if (-not $procByName.ContainsKey($key)) {
            $procByName[$key] = New-Object System.Collections.Generic.List[object]
        }
        $procByName[$key].Add($p)
    }

    foreach ($sig in $script:KnownOverlaySignatures) {
        $key = $sig.Proc.ToLower()
        if ($procByName.ContainsKey($key)) {
            $matchesForSig = $procByName[$key]
            $pids = ($matchesForSig | ForEach-Object { $_.Id }) -join ","
            $exePath = ""
            try {
                if ($matchesForSig[0].Path) { $exePath = $matchesForSig[0].Path }
            } catch {
                $exePath = "(Access Denied - Elevate for path)"
            }
            $isProtected = ($script:ProtectedLauncherProcesses -contains $key)
            $found.Add([PSCustomObject]@{
                Name        = $sig.Name
                ProcessName = $sig.Proc
                PIDs        = $pids
                Risk        = $sig.Risk
                HookNote    = $sig.Hook
                Path        = $exePath
                IsService   = $false
                IsTask      = $false
                Protected   = $isProtected
            })
        }
    }

    # Check persistent audio OSD services (Nahimic, A-Volute, Sonic Studio)
    try {
        $svcs = @(Get-Service -ErrorAction Stop | Where-Object {
            $_.Status -eq "Running" -and $_.Name -match $script:PersistentOverlayServiceRegex
        })
        foreach ($svc in $svcs) {
            $found.Add([PSCustomObject]@{
                Name        = "Audio OSD Service ($($svc.DisplayName))"
                ProcessName = $svc.Name
                PIDs        = "Service"
                Risk        = "HIGH"
                HookNote    = "Persistent Windows service injecting global D3D11/DXGI hooks into games."
                Path        = "Service:$($svc.Name)"
                IsService   = $true
                IsTask      = $false
                Protected   = $false
            })
        }
    } catch {
        Add-AuditTrace -Level "WARN" -Component "Overlays" -Message "Service scan failed: $($_.Exception.Message)"
    }

    # Check AMD Adrenalin/DVR auto-respawn scheduled tasks (StartCN, StartDVR)
    if (Get-Command Get-ScheduledTask -ErrorAction SilentlyContinue) {
        foreach ($taskName in $script:AmdOverlayScheduledTasks) {
            try {
                $tObj = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue | Select-Object -First 1
                if ($null -ne $tObj -and [string]$tObj.State -ne "Disabled") {
                    $tPath = if ($tObj.TaskPath) { "$($tObj.TaskPath)$($tObj.TaskName)" } else { "\$taskName" }
                    $found.Add([PSCustomObject]@{
                        Name        = "AMD Auto-Respawn Task ($taskName)"
                        ProcessName = $taskName
                        PIDs        = "Task"
                        Risk        = "HIGH"
                        HookNote    = "Scheduled logon task that respawns AMD Adrenalin/DVR overlay even when disabled in UI."
                        Path        = "Task:$tPath"
                        IsService   = $false
                        IsTask      = $true
                        Protected   = $false
                    })
                }
            } catch {
                Add-AuditTrace -Level "DEBUG" -Component "Overlays" -Message "Scheduled task check failed for '$taskName': $($_.Exception.Message)"
            }
        }
    }

    $riskOrder = @{ "HIGH" = 1; "MEDIUM" = 2; "LOW" = 3 }
    $sorted = @($found | Sort-Object @{ Expression = { $riskOrder[$_.Risk] } }, Name)
    Add-AuditTrace -Level "DEBUG" -Component "Overlays" -Message "Detected $($sorted.Count) active overlay/hook entries."
    return [object[]]$sorted
}

function Get-SystemHookRegistryAudit {
    <#
    .SYNOPSIS
        Audits Windows Registry for persistent injection hooks (AppInit_DLLs, GameDVR,
        Steam global overlay preference) and WER LocalDumps status.
    #>
    $res = [PSCustomObject]@{
        AppInitX64Active        = $false
        AppInitX64Dlls          = ""
        AppInitX86Active        = $false
        AppInitX86Dlls          = ""
        GameBarEnabled          = $false
        GameDvrEnabled          = $false
        WerLocalDumpsOn         = $false
        WerDumpFolder           = ""
        AmdStartCnTaskEnabled   = $false
        AmdStartDvrTaskEnabled  = $false
        AmdDvrRegActive         = $false
        HybridAmdNvidiaDetected = $false
    }

    foreach ($cfg in @(
        @{ Path = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Windows"; Flag = "AppInitX64Active"; DllProp = "AppInitX64Dlls" },
        @{ Path = "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows NT\CurrentVersion\Windows"; Flag = "AppInitX86Active"; DllProp = "AppInitX86Dlls" }
    )) {
        try {
            if (Test-Path -Path $cfg.Path) {
                $p = Get-ItemProperty -Path $cfg.Path -ErrorAction Stop
                $loadVal = if ($p.PSObject.Properties["LoadAppInit_DLLs"]) { [int]$p.LoadAppInit_DLLs } else { 0 }
                $dllVal  = if ($p.PSObject.Properties["AppInit_DLLs"]) { [string]$p.AppInit_DLLs } else { "" }
                if ($loadVal -eq 1 -and -not [string]::IsNullOrWhiteSpace($dllVal)) {
                    $res.($cfg.Flag)    = $true
                    $res.($cfg.DllProp) = $dllVal.Trim()
                }
            }
        } catch {
            Add-AuditTrace -Level "DEBUG" -Component "RegAudit" -Message "Skipped $($cfg.Path): $($_.Exception.Message)"
        }
    }

    try {
        if (Test-Path -Path "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\GameDVR") {
            $p = Get-ItemProperty -Path "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\GameDVR" -ErrorAction Stop
            if ($p.PSObject.Properties["AppCaptureEnabled"] -and [int]$p.AppCaptureEnabled -eq 1) {
                $res.GameBarEnabled = $true
            }
        }
    } catch {
        Add-AuditTrace -Level "DEBUG" -Component "RegAudit" -Message "GameDVR key read failed: $($_.Exception.Message)"
    }

    try {
        if (Test-Path -Path "HKCU:\System\GameConfigStore") {
            $p = Get-ItemProperty -Path "HKCU:\System\GameConfigStore" -ErrorAction Stop
            if ($p.PSObject.Properties["GameDVR_Enabled"] -and [int]$p.GameDVR_Enabled -eq 1) {
                $res.GameDvrEnabled = $true
            }
        }
    } catch {
        Add-AuditTrace -Level "DEBUG" -Component "RegAudit" -Message "GameConfigStore key read failed: $($_.Exception.Message)"
    }

    try {
        $werKey = "HKLM:\SOFTWARE\Microsoft\Windows\Windows Error Reporting\LocalDumps\$ProcessName"
        if (Test-Path -Path $werKey) {
            $wp = Get-ItemProperty -Path $werKey -ErrorAction Stop
            $res.WerLocalDumpsOn = $true
            if ($wp.PSObject.Properties["DumpFolder"]) {
                $res.WerDumpFolder = [string]$wp.DumpFolder
            }
        }
    } catch {
        Add-AuditTrace -Level "DEBUG" -Component "RegAudit" -Message "WER LocalDumps read failed: $($_.Exception.Message)"
    }

    # AMD Adrenalin/DVR auto-respawn scheduled tasks
    if (Get-Command Get-ScheduledTask -ErrorAction SilentlyContinue) {
        foreach ($pair in @(
            @{ Name = "StartCN";  Flag = "AmdStartCnTaskEnabled" },
            @{ Name = "StartDVR"; Flag = "AmdStartDvrTaskEnabled" }
        )) {
            try {
                $tObj = Get-ScheduledTask -TaskName $pair.Name -ErrorAction SilentlyContinue | Select-Object -First 1
                if ($null -ne $tObj -and [string]$tObj.State -ne "Disabled") {
                    $res.($pair.Flag) = $true
                }
            } catch {
                Add-AuditTrace -Level "DEBUG" -Component "RegAudit" -Message "Scheduled task read failed ($($pair.Name)): $($_.Exception.Message)"
            }
        }
    }

    # AMD DVR / Overlay registry flags
    $amdDvrFlagNames = @("DvrEnabled", "InstantReplayEnabled", "DesktopRecordingEnabled", "InGameReplayEnabled", "CustomOverlayEnabled", "RigInfoOverlayEnabled", "RecordPerfUI")
    foreach ($amdPath in @("HKCU:\Software\AMD\DVR", "HKLM:\SOFTWARE\AMD\DVR")) {
        try {
            if (-not (Test-Path -Path $amdPath)) { continue }
            $ap = Get-ItemProperty -Path $amdPath -ErrorAction Stop
            foreach ($fn in $amdDvrFlagNames) {
                if ($ap.PSObject.Properties[$fn] -and [int]$ap.$fn -eq 1) {
                    $res.AmdDvrRegActive = $true
                }
            }
            if ($amdPath -eq "HKCU:\Software\AMD\DVR" -and $ap.PSObject.Properties["HotkeysDisabled"] -and [int]$ap.HotkeysDisabled -eq 0) {
                $res.AmdDvrRegActive = $true
            }
        } catch {
            Add-AuditTrace -Level "DEBUG" -Component "RegAudit" -Message "AMD DVR read failed ($amdPath): $($_.Exception.Message)"
        }
    }
    try {
        if (Test-Path -Path "HKCU:\Software\AMD\CN") {
            $cp = Get-ItemProperty -Path "HKCU:\Software\AMD\CN" -ErrorAction Stop
            if ($cp.PSObject.Properties["CN_Hide_Toast_Notification"] -and [string]$cp.CN_Hide_Toast_Notification -ne "true") {
                $res.AmdDvrRegActive = $true
            }
        }
    } catch {
        Add-AuditTrace -Level "DEBUG" -Component "RegAudit" -Message "AMD CN read failed: $($_.Exception.Message)"
    }

    # Hybrid laptop GPU topology (AMD iGPU + NVIDIA dGPU)
    try {
        $gpus = @(Get-CimInstance -ClassName Win32_VideoController -ErrorAction Stop)
        $hasAmd = $false
        $hasNv  = $false
        foreach ($g in $gpus) {
            $label = "$($g.Name) $($g.AdapterCompatibility)"
            if ($label -match "AMD|Advanced Micro Devices|Radeon") { $hasAmd = $true }
            if ($label -match "NVIDIA|GeForce|RTX|GTX") { $hasNv = $true }
        }
        $res.HybridAmdNvidiaDetected = ($hasAmd -and $hasNv)
    } catch {
        Add-AuditTrace -Level "DEBUG" -Component "RegAudit" -Message "Video controller check failed: $($_.Exception.Message)"
    }

    return $res
}

function Get-ProcessLoadedHooks {
    <#
    .SYNOPSIS
        If the target game process is currently running, inspects loaded DLL modules in memory
        to find injected overlay DLLs and non-System32 d3d11/dxgi proxies.
    #>
    param([string]$TargetBaseName = $script:ProcessBaseName)

    $result = [PSCustomObject]@{
        IsRunning      = $false
        ProcessId      = 0
        AccessDenied   = $false
        TotalModules   = 0
        SuspiciousMods = @()
    }

    $procs = @(Get-Process -Name $TargetBaseName -ErrorAction SilentlyContinue)
    if ($procs.Count -eq 0) { return $result }

    $proc = $procs[0]
    $result.IsRunning = $true
    $result.ProcessId = $proc.Id

    try {
        $mods = @($proc.Modules)
        $result.TotalModules = $mods.Count
        $sus = New-Object System.Collections.Generic.List[PSCustomObject]
        $sysRoot = [Environment]::GetFolderPath("System").ToLower()

        foreach ($m in $mods) {
            $mName = if ($m.ModuleName) { $m.ModuleName } else { "" }
            $mPath = if ($m.FileName) { $m.FileName } else { "" }
            $mLow  = $mName.ToLower()
            $pLow  = $mPath.ToLower()

            $reason = ""
            if ($mLow -match $script:OverlayDllRegex) {
                $reason = "Known overlay/hook injector DLL"
            } elseif (($mLow -in @("d3d11.dll", "dxgi.dll", "d3d12.dll")) -and (-not $pLow.StartsWith($sysRoot))) {
                $reason = "Non-System32 D3D11/DXGI proxy loaded"
            }

            if (-not [string]::IsNullOrWhiteSpace($reason)) {
                $sus.Add([PSCustomObject]@{
                    ModuleName = $mName
                    FileName   = $mPath
                    Reason     = $reason
                })
            }
        }
        $result.SuspiciousMods = $sus.ToArray()
    } catch {
        $result.AccessDenied = $true
        Add-AuditTrace -Level "WARN" -Component "LiveModules" -Message "Cannot read modules of PID $($proc.Id) (elevate as Admin): $($_.Exception.Message)"
    }

    return $result
}

function Get-QuarantinePaths {
    param([string]$GameDir)
    $root = Join-Path $GameDir "_D3D11Verifier_Quarantine"
    return [PSCustomObject]@{
        RootDir      = $root
        PluginsDir   = Join-Path $root "Plugins"
        ProxiesDir   = Join-Path $root "Proxies"
        ManifestPath = Join-Path $root "manifest.json"
    }
}

function Get-QuarantinedItems {
    param([string]$GameDir)
    if ([string]::IsNullOrWhiteSpace($GameDir) -or -not (Test-Path -LiteralPath $GameDir -PathType Container)) {
        return @()
    }
    $qp = Get-QuarantinePaths -GameDir $GameDir
    if (-not (Test-Path -LiteralPath $qp.ManifestPath -PathType Leaf)) {
        return @()
    }
    try {
        $raw = Read-TextFileShared -LiteralPath $qp.ManifestPath
        if ([string]::IsNullOrWhiteSpace($raw)) { return @() }
        $items = @($raw | ConvertFrom-Json)
        $valid = @($items | Where-Object {
            $null -ne $_ -and
            $_.PSObject.Properties["QuarantinedPath"] -and
            (Test-Path -LiteralPath $_.QuarantinedPath -PathType Leaf)
        })
        return [object[]]$valid
    } catch {
        Add-AuditTrace -Level "WARN" -Component "Quarantine" -Message "Failed reading quarantine manifest: $($_.Exception.Message)"
        return @()
    }
}

function Get-GameDirectoryAudit {
    <#
    .SYNOPSIS
        Audits game root for competing local proxy DLLs (identifying xScal's own proxy and
        checking PE bitness), scans plugin DLLs, reads quarantined items, and parses the
        most recently modified xscal.log safely even when locked.
    #>
    param([string]$TargetDir)

    $result = [PSCustomObject]@{
        DirectoryFound      = $false
        DirectoryPath       = $TargetDir
        ProxyDlls           = @()
        PluginDir           = ""
        PluginFiles         = @()
        QuarantinedItems    = @()
        XScalLogPath        = ""
        XScalLogLastWrite   = $null
        XScalVersion        = ""
        AddrLibVersion      = ""
        RuntimeVersion      = ""
        Platform            = ""
        D3D11InterceptCount = -1
        ChainedPluginHook   = $false
        VersionSkew         = $false
        D3D11HookBoundary   = $false
        LastLogLines        = @()
        LoadedPlugins       = @()
        PriorityEnabled     = $false
        AffinityChanged     = ""
        XScalIniPath        = ""
    }

    if ([string]::IsNullOrWhiteSpace($TargetDir) -or -not (Test-Path -LiteralPath $TargetDir -PathType Container)) {
        return $result
    }
    $result.DirectoryFound = $true

    # 1. Inspect local proxy DLLs in game root
    $proxyCandidates = @(
        "d3d11.dll", "dxgi.dll", "d3d10.dll", "d3d12.dll", "d3d9.dll", "opengl32.dll",
        "dinput8.dll", "xinput1_3.dll", "xinput1_4.dll", "xinput9_1_0.dll",
        "version.dll", "winmm.dll", "winhttp.dll", "bink2w64.dll",
        "ReShade64.dll", "ReShade.dll", "SpecialK64.dll", "SpecialK.dll"
    )
    $proxies = New-Object System.Collections.Generic.List[PSCustomObject]
    foreach ($fileName in $proxyCandidates) {
        $full = Join-Path $TargetDir $fileName
        if (Test-Path -LiteralPath $full -PathType Leaf) {
            try {
                $fi      = Get-Item -LiteralPath $full -ErrorAction Stop
                $vi      = $fi.VersionInfo
                $desc    = if ($vi.FileDescription) { $vi.FileDescription.Trim() } else { "" }
                $prod    = if ($vi.ProductName) { $vi.ProductName.Trim() } else { "" }
                $comp    = if ($vi.CompanyName) { $vi.CompanyName.Trim() } else { "" }
                $metaStr = "$desc $prod $comp"
                $bitness = Get-PeBitnessInfo -LiteralPath $full

                $isXScal = ($metaStr -match "xScal|DCHoaxer")
                $cat     = "Local Proxy DLL"
                $risk    = "MEDIUM"

                if ($isXScal) {
                    $cat  = "xScal Core Loader Proxy"
                    $risk = if ($bitness -ne "x64") { "HIGH" } else { "LOW" }
                } elseif ($fileName -match "^(ReShade|SpecialK)" -or $metaStr -match "ReShade|Special K") {
                    $cat  = "Graphics Wrapper ($($fileName))"
                    $risk = "HIGH"
                } elseif ($fileName -in @("d3d11.dll", "dxgi.dll", "d3d12.dll")) {
                    $cat  = "Competing D3D11/DXGI Proxy"
                    $risk = "HIGH"
                } elseif ($bitness -ne "x64") {
                    $cat  = "Wrong Architecture Proxy ($bitness)"
                    $risk = "HIGH"
                }

                $proxies.Add([PSCustomObject]@{
                    FileName     = $fileName
                    FullPath     = $full
                    SizeKB       = [Math]::Round($fi.Length / 1KB, 1)
                    Bitness      = $bitness
                    IsXScalOwner = $isXScal
                    Category     = $cat
                    Risk         = $risk
                    VersionInfo  = if (-not [string]::IsNullOrWhiteSpace($metaStr.Trim())) { $metaStr.Trim() } else { "(No metadata)" }
                })
            } catch {
                Add-AuditTrace -Level "WARN" -Component "DirAudit" -Message "Failed auditing proxy '$full': $($_.Exception.Message)"
            }
        }
    }
    $result.ProxyDlls = $proxies.ToArray()

    # 2. Audit plugin DLLs on disk
    $pluginList = New-Object System.Collections.Generic.List[PSCustomObject]
    foreach ($plugDir in @(
        (Join-Path $TargetDir "xScal\Plugins"),
        (Join-Path $TargetDir "Plugins"),
        (Join-Path $TargetDir "Data\xScal\Plugins")
    )) {
        if (Test-Path -LiteralPath $plugDir -PathType Container) {
            if ([string]::IsNullOrWhiteSpace($result.PluginDir)) {
                $result.PluginDir = $plugDir
            }
            try {
                $dlls = @(Get-ChildItem -LiteralPath $plugDir -Filter "*.dll" -File -ErrorAction Stop)
                foreach ($pd in $dlls) {
                    $pBit = Get-PeBitnessInfo -LiteralPath $pd.FullName
                    $pluginList.Add([PSCustomObject]@{
                        Name          = $pd.Name
                        BaseName      = [System.IO.Path]::GetFileNameWithoutExtension($pd.Name)
                        Bitness       = $pBit
                        SizeKB        = [Math]::Round($pd.Length / 1KB, 1)
                        LastWriteTime = $pd.LastWriteTime.ToString("yyyy-MM-dd HH:mm:ss")
                        FullName      = $pd.FullName
                    })
                }
            } catch {
                Add-AuditTrace -Level "WARN" -Component "DirAudit" -Message "Could not scan plugin folder '$plugDir': $($_.Exception.Message)"
            }
        }
    }
    $result.PluginFiles = $pluginList.ToArray()
    $result.QuarantinedItems = @(Get-QuarantinedItems -GameDir $TargetDir)

    # 3. Locate xscal.ini
    foreach ($iniCand in @(
        (Join-Path $TargetDir "xscal.ini"),
        (Join-Path $TargetDir "xScal\xscal.ini")
    )) {
        if (Test-Path -LiteralPath $iniCand -PathType Leaf) {
            $result.XScalIniPath = $iniCand
            break
        }
    }

    # 4. Locate most recently modified xscal.log
    $docs = [Environment]::GetFolderPath("MyDocuments")
    $logCandidates = @(
        (Join-Path $TargetDir "xscal.log"),
        (Join-Path $TargetDir "xScal\xscal.log"),
        (Join-Path $TargetDir "Logs\xscal.log"),
        (Join-Path $docs "My Games\Fallout 76\xscal.log"),
        (Join-Path $docs "My Games\Fallout 76\xScal\xscal.log")
    ) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) -and (Test-Path -LiteralPath $_ -PathType Leaf) }

    $newestLog = $null
    foreach ($lc in $logCandidates) {
        try {
            $item = Get-Item -LiteralPath $lc -ErrorAction Stop
            if ($null -eq $newestLog -or $item.LastWriteTime -gt $newestLog.LastWriteTime) {
                $newestLog = $item
            }
        } catch {
            Add-AuditTrace -Level "DEBUG" -Component "DirAudit" -Message "Could not stat log '$lc': $($_.Exception.Message)"
        }
    }

    if ($null -ne $newestLog) {
        $result.XScalLogPath      = $newestLog.FullName
        $result.XScalLogLastWrite = $newestLog.LastWriteTime
        try {
            $lines = @(Read-TextFileShared -LiteralPath $newestLog.FullName -AsLines)
            $loadedPlugs = New-Object System.Collections.Generic.List[string]

            foreach ($ln in $lines) {
                if ($ln -match "version:\s*([0-9\.]+)\s+platform:\s*(\S+)") {
                    $result.XScalVersion = $Matches[1]
                    $result.Platform     = $Matches[2]
                }
                if ($ln -match "runtime\s*=\s*([0-9\.]+)") {
                    $result.RuntimeVersion = $Matches[1]
                }
                if ($ln -match "Address Library:\s*loaded\s*\(release\s*([0-9\.]+)") {
                    $result.AddrLibVersion = $Matches[1]
                }
                if ($ln -match "intercepted\s+(\d+)\s+D3D11 creation imports") {
                    $result.D3D11InterceptCount = [int]$Matches[1]
                }
                if ($ln -match "chained to a plugin's hook") {
                    $result.ChainedPluginHook = $true
                }
                if ($ln -match "xScalPriority:\s*Enabled") {
                    $result.PriorityEnabled = $true
                }
                if ($ln -match "xScalPriority affinity:\s*(0x[0-9A-Fa-f]+\s*->\s*0x[0-9A-Fa-f]+)") {
                    $result.AffinityChanged = $Matches[1]
                }
                if ($ln -match "xScal module\s+'([^']+)'") {
                    if (-not ($loadedPlugs -contains $Matches[1])) {
                        $loadedPlugs.Add($Matches[1])
                    }
                }
            }

            $result.LoadedPlugins = $loadedPlugs.ToArray()

            if (-not [string]::IsNullOrWhiteSpace($result.XScalVersion) -and
                -not [string]::IsNullOrWhiteSpace($result.AddrLibVersion) -and
                $result.XScalVersion -ne $result.AddrLibVersion) {
                $result.VersionSkew = $true
            }

            $tail = @($lines | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | Select-Object -Last 12)
            $result.LastLogLines = $tail
            if ($tail.Count -gt 0) {
                $lastNonEmpty = $tail[$tail.Count - 1]
                if ($lastNonEmpty -match "D3D11CreateDeviceAndSwapChain hook:\s*(entered|dispatching|device created)") {
                    $result.D3D11HookBoundary = $true
                }
            }
        } catch {
            Add-AuditTrace -Level "ERROR" -Component "DirAudit" -Message "Failed reading xscal.log '$($newestLog.FullName)': $($_.Exception.Message)"
        }
    }

    return $result
}

function Get-WindowsCrashEvents {
    <#
    .SYNOPSIS
        Queries Windows Application Event IDs 1000 & 1001, System Event ID 4101 (GPU TDR),
        and scans local .dmp crash dump locations using locale-independent XML parsing.
    #>
    param(
        [string]$TargetExe = $ProcessName,
        [datetime]$AfterTime = (Get-Date).AddDays(-$LookbackDays),
        [int]$MaxEvents = 25
    )

    $appCrashes = New-Object System.Collections.Generic.List[PSCustomObject]
    $werReports = New-Object System.Collections.Generic.List[PSCustomObject]
    $gpuTdrs    = New-Object System.Collections.Generic.List[PSCustomObject]
    $dumps      = New-Object System.Collections.Generic.List[PSCustomObject]
    $baseLow    = [System.IO.Path]::GetFileNameWithoutExtension($TargetExe).ToLower()
    $exeLow     = $TargetExe.ToLower()

    # 1. Application Event ID 1000 (Application Error)
    try {
        $ev1000 = @(Get-WinEvent -FilterHashtable @{
            LogName   = "Application"
            Id        = 1000
            StartTime = $AfterTime
        } -MaxEvents 150 -ErrorAction Stop)

        foreach ($ev in $ev1000) {
            try {
                [xml]$xml = $ev.ToXml()
                $ns = New-Object System.Xml.XmlNamespaceManager($xml.NameTable)
                $ns.AddNamespace("e", "http://schemas.microsoft.com/win/2004/08/events/event")
                $dataNodes = @($xml.SelectNodes("//e:EventData/e:Data", $ns))

                # Build both named dictionary (Win11) and positional array (Win10)
                $byName = @{}
                $byPos  = New-Object System.Collections.Generic.List[string]
                foreach ($dn in $dataNodes) {
                    $val = if ($null -ne $dn.InnerText) { $dn.InnerText.Trim() } else { "" }
                    $byPos.Add($val)
                    $nameAttr = $dn.GetAttribute("Name")
                    if (-not [string]::IsNullOrWhiteSpace($nameAttr)) {
                        $byName[$nameAttr] = $val
                    }
                }

                $appName = if ($byName.ContainsKey("AppName")) { $byName["AppName"] } elseif ($byPos.Count -gt 0) { $byPos[0] } else { "" }
                if ([string]::IsNullOrWhiteSpace($appName)) { continue }
                if (($appName.ToLower() -ne $exeLow) -and ($appName.ToLower() -notlike "*$baseLow*")) { continue }

                $appVer  = if ($byName.ContainsKey("AppVersion"))    { $byName["AppVersion"] }    elseif ($byPos.Count -gt 1)  { $byPos[1] }  else { "" }
                $modName = if ($byName.ContainsKey("ModuleName"))    { $byName["ModuleName"] }    elseif ($byPos.Count -gt 3)  { $byPos[3] }  else { "unknown" }
                $modVer  = if ($byName.ContainsKey("ModuleVersion")) { $byName["ModuleVersion"] } elseif ($byPos.Count -gt 4)  { $byPos[4] }  else { "" }
                $excRaw  = if ($byName.ContainsKey("ExceptionCode")) { $byName["ExceptionCode"] } elseif ($byPos.Count -gt 6)  { $byPos[6] }  else { "" }
                $offset  = if ($byName.ContainsKey("FaultingOffset")){ $byName["FaultingOffset"]} elseif ($byPos.Count -gt 7)  { $byPos[7] }  else { "" }
                $appPath = if ($byName.ContainsKey("AppPath"))       { $byName["AppPath"] }       elseif ($byPos.Count -gt 10) { $byPos[10] } else { "" }
                $modPath = if ($byName.ContainsKey("ModulePath"))    { $byName["ModulePath"] }    elseif ($byPos.Count -gt 11) { $byPos[11] } else { "" }

                $excInfo = Get-ExceptionCodeInfo -HexCode $excRaw
                $appCrashes.Add([PSCustomObject]@{
                    TimeCreated      = $ev.TimeCreated
                    TimeCreatedIso   = $ev.TimeCreated.ToString("yyyy-MM-dd HH:mm:ss")
                    AppName          = $appName
                    AppVersion       = $appVer
                    ModuleName       = $modName
                    ModuleVersion    = $modVer
                    ExceptionCode    = $excInfo.Code
                    ExceptionName    = $excInfo.Name
                    ExceptionMeaning = $excInfo.Meaning
                    FaultOffset      = if (-not [string]::IsNullOrWhiteSpace($offset) -and -not $offset.StartsWith("0x")) { "0x$offset" } else { $offset }
                    AppPath          = $appPath
                    ModulePath       = $modPath
                })
                if ($appCrashes.Count -ge $MaxEvents) { break }
            } catch {
                Add-AuditTrace -Level "WARN" -Component "Events" -Message "Failed parsing Event 1000 XML record: $($_.Exception.Message)"
            }
        }
    } catch {
        if ($_.Exception.Message -notmatch "No events were found") {
            Add-AuditTrace -Level "WARN" -Component "Events" -Message "Event ID 1000 query issue: $($_.Exception.Message)"
        }
    }

    # 2. Application Event ID 1001 (Windows Error Reporting - locale-independent XML)
    try {
        $ev1001 = @(Get-WinEvent -FilterHashtable @{
            LogName   = "Application"
            Id        = 1001
            StartTime = $AfterTime
        } -MaxEvents 100 -ErrorAction Stop)

        foreach ($ev in $ev1001) {
            try {
                [xml]$xml = $ev.ToXml()
                $ns = New-Object System.Xml.XmlNamespaceManager($xml.NameTable)
                $ns.AddNamespace("e", "http://schemas.microsoft.com/win/2004/08/events/event")
                $vals = @($xml.SelectNodes("//e:EventData/e:Data", $ns) | ForEach-Object { $_.InnerText })
                $joined = ($vals -join " | ")
                if ($joined.ToLower() -like "*$baseLow*") {
                    $bucket = if ($vals.Count -gt 0) { $vals[0] } else { "" }
                    $evtType = if ($vals.Count -gt 2) { $vals[2] } else { "APPCRASH" }
                    $werReports.Add([PSCustomObject]@{
                        TimeCreated    = $ev.TimeCreated
                        TimeCreatedIso = $ev.TimeCreated.ToString("yyyy-MM-dd HH:mm:ss")
                        BucketId       = $bucket
                        EventName      = $evtType
                        Summary        = if ($joined.Length -gt 140) { $joined.Substring(0, 140) + "..." } else { $joined }
                    })
                    if ($werReports.Count -ge 15) { break }
                }
            } catch {
                Add-AuditTrace -Level "DEBUG" -Component "Events" -Message "Failed parsing Event 1001 XML: $($_.Exception.Message)"
            }
        }
    } catch {
        if ($_.Exception.Message -notmatch "No events were found") {
            Add-AuditTrace -Level "DEBUG" -Component "Events" -Message "Event ID 1001 query issue: $($_.Exception.Message)"
        }
    }

    # 3. System Event ID 4101 (Display Driver TDR Reset)
    try {
        $ev4101 = @(Get-WinEvent -FilterHashtable @{
            LogName      = "System"
            ProviderName = "Display"
            Id           = 4101
            StartTime    = $AfterTime
        } -MaxEvents 20 -ErrorAction Stop)

        foreach ($ev in $ev4101) {
            $gpuTdrs.Add([PSCustomObject]@{
                TimeCreated    = $ev.TimeCreated
                TimeCreatedIso = $ev.TimeCreated.ToString("yyyy-MM-dd HH:mm:ss")
                Message        = if ($ev.Message) { ($ev.Message -split "`r?`n")[0] } else { "Display driver stopped responding and recovered." }
            })
        }
    } catch {
        if ($_.Exception.Message -notmatch "No events were found") {
            Add-AuditTrace -Level "DEBUG" -Component "Events" -Message "Event ID 4101 query issue: $($_.Exception.Message)"
        }
    }

    # 4. Local Crash Dumps (.dmp)
    $dumpDirs = @(
        (Join-Path $env:LOCALAPPDATA "CrashDumps"),
        (Join-Path $env:LOCALAPPDATA "Microsoft\Windows\WER\ReportArchive")
    )
    foreach ($dd in $dumpDirs) {
        if (Test-Path -LiteralPath $dd -PathType Container) {
            try {
                $foundDumps = @(Get-ChildItem -LiteralPath $dd -Filter "*$baseLow*.dmp" -File -Recurse -Depth 2 -ErrorAction SilentlyContinue |
                    Where-Object { $_.LastWriteTime -ge $AfterTime } |
                    Sort-Object LastWriteTime -Descending |
                    Select-Object -First 10)
                foreach ($d in $foundDumps) {
                    $dumps.Add([PSCustomObject]@{
                        Name          = $d.Name
                        FullPath      = $d.FullName
                        SizeMB        = [Math]::Round($d.Length / 1MB, 2)
                        LastWriteTime = $d.LastWriteTime.ToString("yyyy-MM-dd HH:mm:ss")
                    })
                }
            } catch {
                Add-AuditTrace -Level "DEBUG" -Component "Events" -Message "Crash dump scan error in '$dd': $($_.Exception.Message)"
            }
        }
    }

    return [PSCustomObject]@{
        AppCrashes = $appCrashes.ToArray()
        WerReports = $werReports.ToArray()
        GpuTdrs    = $gpuTdrs.ToArray()
        CrashDumps = $dumps.ToArray()
    }
}

# ==============================================================================
# 4. ROOT-CAUSE VERDICT CORRELATION ENGINE
# ==============================================================================

function Invoke-CrashVerdictAnalysis {
    param(
        [object[]]$Overlays,
        [PSCustomObject]$RegHooks,
        [PSCustomObject]$DirAudit,
        [PSCustomObject]$Events,
        [PSCustomObject]$LiveModules
    )

    $Overlays    = @($Overlays)
    $latestCrash = if (@($Events.AppCrashes).Count -gt 0) { $Events.AppCrashes[0] } else { $null }
    $highOv      = @($Overlays | Where-Object { $_.Risk -eq "HIGH" })
    $compProxies = @($DirAudit.ProxyDlls | Where-Object { -not $_.IsXScalOwner -and $_.Risk -eq "HIGH" })
    $badPlugins  = @($DirAudit.PluginFiles | Where-Object { $_.Bitness -ne "x64" })
    $sysRootLow  = [Environment]::GetFolderPath("System").ToLower()

    $severity             = "INFO"
    $headline             = "No Recent Event ID 1000 Crash Found - Ready to Monitor"
    $mechanism            = "No Event ID 1000 Application Error for $ProcessName was recorded in the last $LookbackDays days."
    $staleLogWarning      = ""
    $faultingPluginName   = ""
    $pluginCrashSuspected = $false
    $evidence             = New-Object System.Collections.Generic.List[string]
    $actions              = New-Object System.Collections.Generic.List[string]
    $recommended          = New-Object System.Collections.Generic.List[PSCustomObject]

    # Check if xscal.log timestamp is stale compared to latest Event 1000 crash
    if ($null -ne $latestCrash -and $null -ne $DirAudit.XScalLogLastWrite) {
        $deltaSec = [Math]::Abs(($latestCrash.TimeCreated - $DirAudit.XScalLogLastWrite).TotalSeconds)
        if ($deltaSec -gt 120) {
            $staleLogWarning = "xscal.log timestamp ($($DirAudit.XScalLogLastWrite.ToString('yyyy-MM-dd HH:mm:ss'))) differs from latest Event 1000 ($($latestCrash.TimeCreatedIso)) by $([Math]::Round($deltaSec / 60, 1)) min - log may be from a different launch."
            $evidence.Add("STALE LOG NOTICE: $staleLogWarning")
        }
    }

    if ($null -ne $latestCrash) {
        $mod     = if ($latestCrash.ModuleName) { $latestCrash.ModuleName.ToLower() } else { "unknown" }
        $modBase = [System.IO.Path]::GetFileNameWithoutExtension($mod)
        $modPath = if ($latestCrash.ModulePath) { $latestCrash.ModulePath.ToLower() } else { "" }
        $exc     = $latestCrash.ExceptionCode

        $matchedDiskPlugin = $DirAudit.PluginFiles | Where-Object {
            $_.Name.ToLower() -eq $mod -or $_.BaseName.ToLower() -eq $modBase
        } | Select-Object -First 1
        $matchedLogPlugin = $DirAudit.LoadedPlugins | Where-Object {
            $_.ToLower() -eq $modBase
        } | Select-Object -First 1

        $evidence.Add("Event ID 1000 ($($latestCrash.TimeCreatedIso)): '$($latestCrash.ModuleName)' @ $($latestCrash.FaultOffset) [$exc - $($latestCrash.ExceptionName)]")
        if (-not [string]::IsNullOrWhiteSpace($latestCrash.ModulePath)) {
            $evidence.Add("Faulting Module Path: $($latestCrash.ModulePath)")
        }

        $isLocalProxyFault = ($mod -in @("d3d11.dll", "dxgi.dll", "d3d12.dll")) -and
                             (-not [string]::IsNullOrWhiteSpace($modPath)) -and
                             (-not $modPath.StartsWith($sysRootLow))

        # Case A: Competing local proxy DLL in game directory faulted
        if ($isLocalProxyFault -or $mod -match "reshade|specialk") {
            $severity  = "CRITICAL"
            $headline  = "COMPETING LOCAL PROXY DLL COLLISION ($($latestCrash.ModuleName))"
            $mechanism = "The crash occurred inside a non-System32 graphics wrapper ($($latestCrash.ModulePath)). It intercepted D3D11CreateDeviceAndSwapChain ahead of or underneath xScal, corrupting the device/swapchain interface."
            $actions.Add("Quarantine competing local proxy DLLs (ReShade/Special K/non-xScal d3d11.dll or dxgi.dll).")
            $recommended.Add([PSCustomObject]@{
                ActionId      = "QuarantineProxies"
                Label         = "Quarantine Competing Proxy DLLs"
                Reason        = "Removes local non-xScal graphics wrapper colliding with D3D11 hook."
                RequiresAdmin = $false
                Params        = @{}
            })
        }
        # Case B: Known Overlay DLL directly faulted
        elseif ($mod -match $script:OverlayDllRegex) {
            $severity  = "CRITICAL"
            $headline  = "CONFIRMED OVERLAY HOOK INTERCEPTION ($($latestCrash.ModuleName))"
            $mechanism = "Third-party overlay DLL '$($latestCrash.ModuleName)' crashed with $exc while hooking the D3D11/DXGI swapchain concurrently with xScal."
            $actions.Add("Force-disable conflicting overlay processes, watchdogs, and persistent OSD services.")
            $recommended.Add([PSCustomObject]@{
                ActionId      = "KillOverlays"
                Label         = "Force-Disable Conflicting Overlays & OSD Services"
                Reason        = "Terminates active overlay hookers and disables persistent OSD services."
                RequiresAdmin = $true
                Params        = @{ DisableServices = $true; DisableRegHooks = $true }
            })
        }
        # Case C: System32 d3d11.dll / dxgi.dll or GPU driver faulted
        elseif ($mod -in @("d3d11.dll", "dxgi.dll", "d3d12.dll") -or $mod -match "^(nvwgf2umx|nvldumdx|aticfx64|amdxc64|igd10)") {
            $severity  = "CRITICAL"
            $headline  = "POST-D3D11 DEVICE / SWAPCHAIN HOOK CHAIN CRASH ($($latestCrash.ModuleName))"
            $mechanism = "System D3D11/DXGI or the GPU driver faulted with $exc ($($latestCrash.ExceptionName)). When xscal.log stops right after 'device created (S_OK)', a secondary hooker (overlay/proxy) or plugin D3D11 callback corrupted the swapchain/device vtable."
            if ($highOv.Count -gt 0) {
                $evidence.Add("Active HIGH-risk D3D11 overlays running: $(($highOv | ForEach-Object { $_.Name }) -join ', ')")
                $actions.Add("Force-disable all active overlays/OSD services and re-test.")
                $recommended.Add([PSCustomObject]@{
                    ActionId      = "KillOverlays"
                    Label         = "Force-Disable Active Overlays & Services"
                    Reason        = "Eliminates competing DXGI/D3D11 Present/CreateDevice hooks."
                    RequiresAdmin = $true
                    Params        = @{ DisableServices = $true; DisableRegHooks = $true }
                })
            }
            if ($compProxies.Count -gt 0) {
                $recommended.Add([PSCustomObject]@{
                    ActionId      = "QuarantineProxies"
                    Label         = "Quarantine Competing Proxy DLLs"
                    Reason        = "Isolates non-xScal wrappers in the game root."
                    RequiresAdmin = $false
                    Params        = @{}
                })
            }
            if (@($DirAudit.PluginFiles).Count -gt 0) {
                $pluginCrashSuspected = $true
                $actions.Add("Test a 0-plugin baseline or bisect plugins to confirm if a plugin's D3D11 callback triggers the fault.")
                $recommended.Add([PSCustomObject]@{
                    ActionId      = "QuarantinePlugins"
                    Label         = "Bisect Plugins (Disable Half)"
                    Reason        = "Isolates whether a specific plugin's post-D3D11 callback triggers the crash."
                    RequiresAdmin = $false
                    Params        = @{ PluginMode = "BisectHalf" }
                })
            }
        }
        # Case D: xScal core or any installed/loaded plugin DLL directly faulted
        elseif (($null -ne $matchedDiskPlugin) -or ($null -ne $matchedLogPlugin) -or ($mod -match "xscal|buffkeeper|bettercontainers|fastload|smartdoc|uecp|autocritical|browserhistory")) {
            $severity             = "CRITICAL"
            $pluginCrashSuspected = $true
            $faultingPluginName   = if ($null -ne $matchedDiskPlugin) { $matchedDiskPlugin.Name } else { $latestCrash.ModuleName }
            $headline             = "PLUGIN / HOST ABI FAULT INSIDE $($latestCrash.ModuleName)"
            $mechanism            = "The exception ($exc - $($latestCrash.ExceptionName)) originated directly inside $($latestCrash.ModuleName). This points to a crashing plugin, an ABI/RVA mismatch between xScal core and Address Library, or a broken D3D11 post-init callback."
            $actions.Add("Quarantine '$faultingPluginName' or run binary-search plugin isolation.")
            $recommended.Add([PSCustomObject]@{
                ActionId      = "QuarantinePlugins"
                Label         = "Quarantine Faulting Plugin ($faultingPluginName)"
                Reason        = "Reversibly disables the faulting plugin DLL."
                RequiresAdmin = $false
                Params        = @{ PluginMode = "FaultingOnly"; TargetPlugin = $faultingPluginName }
            })
            if ($DirAudit.PriorityEnabled) {
                $recommended.Add([PSCustomObject]@{
                    ActionId      = "DisableXScalPriority"
                    Label         = "Disable xScalPriority in xscal.ini"
                    Reason        = "Rules out early static-init / thread-affinity race conditions."
                    RequiresAdmin = $false
                    Params        = @{}
                })
            }
        }
        # Case E: Target EXE or 'unknown' module (classic corrupted hook trampoline / vtable jump)
        elseif ($mod -eq "unknown" -or $mod -like "*$($script:ProcessBaseName.ToLower())*") {
            $severity             = "HIGH"
            $pluginCrashSuspected = ($DirAudit.D3D11HookBoundary -or @($DirAudit.LoadedPlugins).Count -gt 0)
            $headline             = "HOOK TRAMPOLINE / VTABLE JUMP FAULT IN $($latestCrash.ModuleName) ($exc)"
            $mechanism            = "A crash inside $($latestCrash.ModuleName) or 'unknown' with $exc right after D3D11 init usually indicates a bad hook address (version skew), corrupted detour trampoline, or an overlay colliding with a plugin hook."
            if ($highOv.Count -gt 0) {
                $recommended.Add([PSCustomObject]@{
                    ActionId      = "KillOverlays"
                    Label         = "Force-Disable Active Overlays"
                    Reason        = "Removes competing overlay detours."
                    RequiresAdmin = $true
                    Params        = @{ DisableServices = $true; DisableRegHooks = $true }
                })
            }
            if (@($DirAudit.PluginFiles).Count -gt 0) {
                $recommended.Add([PSCustomObject]@{
                    ActionId      = "QuarantinePlugins"
                    Label         = "Bisect Plugins (Disable Half)"
                    Reason        = "Binary-searches active plugins to isolate the offending hook."
                    RequiresAdmin = $false
                    Params        = @{ PluginMode = "BisectHalf" }
                })
            }
        }
        # Case F: Other module
        else {
            $severity  = "HIGH"
            $headline  = "EXCEPTION IN EXTERNAL MODULE $($latestCrash.ModuleName) ($exc)"
            $mechanism = "$($latestCrash.ModuleName) threw $exc ($($latestCrash.ExceptionName)) during startup."
            $actions.Add("Inspect $($latestCrash.ModulePath) and enable WER LocalDumps to capture a call stack.")
        }
    }

    # Supplemental cross-cutting evidence (applies even if no Event 1000 was logged yet)
    if ($DirAudit.D3D11HookBoundary) {
        $evidence.Add("xscal.log terminated immediately at D3D11CreateDeviceAndSwapChain (imports intercepted: $($DirAudit.D3D11InterceptCount)).")
        if ($severity -eq "INFO") {
            $severity             = "HIGH"
            $pluginCrashSuspected = (@($DirAudit.LoadedPlugins).Count -gt 0)
            $headline             = "POST-D3D11 HOOK BOUNDARY TERMINATION DETECTED IN xscal.log"
            $mechanism            = "xscal.log stopped immediately after 'D3D11CreateDeviceAndSwapChain hook: device created (S_OK)'. This signature strongly indicates a crash inside the post-D3D11 plugin/overlay hook chain."
        }
    }

    if ($DirAudit.VersionSkew) {
        $evidence.Add("VERSION SKEW: xScal ($($DirAudit.XScalVersion)) != Address Library ($($DirAudit.AddrLibVersion)) on runtime $($DirAudit.RuntimeVersion).")
        $actions.Add("Update xScal core and Address Library so both match the exact same release for runtime $($DirAudit.RuntimeVersion).")
    }

    if ($badPlugins.Count -gt 0) {
        $badNames = ($badPlugins | ForEach-Object { "$($_.Name) [$($_.Bitness)]" }) -join ", "
        $evidence.Add("NON-x64 OR CORRUPT PLUGIN DLL(S): $badNames")
        $actions.Add("Quarantine non-x64/corrupt plugin DLLs immediately.")
        if (-not ($recommended | Where-Object { $_.ActionId -eq "QuarantinePlugins" })) {
            $recommended.Add([PSCustomObject]@{
                ActionId      = "QuarantinePlugins"
                Label         = "Quarantine Corrupt/Non-x64 Plugins"
                Reason        = "Removes invalid architecture plugin binaries."
                RequiresAdmin = $false
                Params        = @{ PluginMode = "FaultingOnly" }
            })
        }
    }

    if ($compProxies.Count -gt 0) {
        $pNames = ($compProxies | ForEach-Object { "$($_.FileName) ($($_.Category))" }) -join ", "
        $evidence.Add("COMPETING LOCAL PROXY DLL(S) IN GAME ROOT: $pNames")
        if (-not ($recommended | Where-Object { $_.ActionId -eq "QuarantineProxies" })) {
            $recommended.Add([PSCustomObject]@{
                ActionId      = "QuarantineProxies"
                Label         = "Quarantine Competing Proxy DLLs"
                Reason        = "Moves competing wrappers out of game root."
                RequiresAdmin = $false
                Params        = @{}
            })
        }
    }

    if ($highOv.Count -gt 0 -and -not ($recommended | Where-Object { $_.ActionId -eq "KillOverlays" })) {
        $evidence.Add("Active HIGH-risk overlay hookers running: $(($highOv | ForEach-Object { $_.Name }) -join ', ')")
        $actions.Add("Disable or force-close active D3D11 overlays before launching $ProcessName.")
        $recommended.Add([PSCustomObject]@{
            ActionId      = "KillOverlays"
            Label         = "Force-Disable Conflicting Overlays & Services"
            Reason        = "Prevents D3D11/DXGI swapchain interception conflicts."
            RequiresAdmin = $true
            Params        = @{ DisableServices = $true; DisableRegHooks = $true; DisableScheduledTasks = $true }
        })
    }

    $amdOverlayRunning = @($Overlays | Where-Object { -not $_.IsTask -and $_.ProcessName -in $script:AmdOverlayProcesses })
    $amdTasksOn = ($RegHooks.AmdStartCnTaskEnabled -or $RegHooks.AmdStartDvrTaskEnabled)
    if (($amdOverlayRunning.Count -gt 0) -or $amdTasksOn) {
        if ($RegHooks.HybridAmdNvidiaDetected) {
            $evidence.Add("Hybrid AMD iGPU + NVIDIA GPU laptop detected with active AMD Adrenalin/DVR overlay or auto-respawn tasks (StartCN=$($RegHooks.AmdStartCnTaskEnabled), StartDVR=$($RegHooks.AmdStartDvrTaskEnabled)).")
            $actions.Add("Use 'Suppress Laptop AMD Overlay' to stop Adrenalin/DVR processes and disable StartCN/StartDVR respawn tasks while keeping the AMD iGPU display driver intact.")
        } elseif ($amdTasksOn) {
            $evidence.Add("AMD auto-respawn scheduled tasks enabled: StartCN=$($RegHooks.AmdStartCnTaskEnabled), StartDVR=$($RegHooks.AmdStartDvrTaskEnabled).")
        }
        if (-not ($recommended | Where-Object { $_.ActionId -eq "SuppressAmdOverlay" })) {
            $recommended.Add([PSCustomObject]@{
                ActionId      = "SuppressAmdOverlay"
                Label         = "Suppress Laptop AMD Overlay & Auto-Respawn Tasks"
                Reason        = "Kills Adrenalin/DVR overlay processes, disables StartCN/StartDVR logon tasks and AMD DVR flags without touching the AMD iGPU display driver."
                RequiresAdmin = [bool]$amdTasksOn
                Params        = @{}
            })
        }
    }

    if ($RegHooks.AppInitX64Active -or $RegHooks.AppInitX86Active) {
        $evidence.Add("AppInit_DLLs GLOBAL INJECTION ENABLED: x64='$($RegHooks.AppInitX64Dlls)' x86='$($RegHooks.AppInitX86Dlls)'")
        $actions.Add("Disable AppInit_DLLs via remediation (Admin required).")
    }

    if (@($LiveModules.SuspiciousMods).Count -gt 0) {
        $lm = ($LiveModules.SuspiciousMods | ForEach-Object { $_.ModuleName }) -join ", "
        $evidence.Add("LIVE INJECTED HOOK DLL(S) IN MEMORY: $lm")
    }

    if (@($Events.GpuTdrs).Count -gt 0) {
        $evidence.Add("Windows System Log recorded $(@($Events.GpuTdrs).Count) GPU Display Driver TDR reset(s) (Event ID 4101).")
        $actions.Add("Check GPU overclock/undervolt stability and update or clean-install GPU drivers.")
    }

    if (-not $RegHooks.WerLocalDumpsOn) {
        $recommended.Add([PSCustomObject]@{
            ActionId      = "EnableWerDumps"
            Label         = "Enable WER Crash Dumps (.dmp)"
            Reason        = "Captures automatic minidumps on future crashes for exact stack traces."
            RequiresAdmin = $true
            Params        = @{}
        })
    }

    if ($DirAudit.PriorityEnabled -and -not ($recommended | Where-Object { $_.ActionId -eq "DisableXScalPriority" })) {
        $evidence.Add("xScalPriority is rewriting process affinity ($($DirAudit.AffinityChanged)).")
        $recommended.Add([PSCustomObject]@{
            ActionId      = "DisableXScalPriority"
            Label         = "Disable xScalPriority in xscal.ini"
            Reason        = "Tests whether affinity/priority patching races with plugin initialization."
            RequiresAdmin = $false
            Params        = @{}
        })
    }

    if ($actions.Count -eq 0) {
        $actions.Add("Run Live Watch Mode (Tab [5] / WatchStream) and launch $ProcessName to capture a fresh crash.")
        $actions.Add("Use Tab [7] Fix / Remediation to proactively force-disable overlays or bisect plugins.")
    }

    return [PSCustomObject]@{
        Severity             = $severity
        Headline             = $headline
        Mechanism            = $mechanism
        StaleLogWarning      = $staleLogWarning
        LatestCrash          = $latestCrash
        FaultingPluginName   = $faultingPluginName
        PluginCrashSuspected = $pluginCrashSuspected
        Evidence             = $evidence.ToArray()
        Actions              = $actions.ToArray()
        RecommendedActions   = $recommended.ToArray()
    }
}

# ==============================================================================
# 5. REVERSIBLE PLUGIN CRASH HANDLER & CONFLICT REMEDIATION ENGINE
# ==============================================================================

function Get-ResolvedRollbackStatePath {
    if (-not [string]::IsNullOrWhiteSpace($RollbackStatePath)) {
        $parent = Split-Path -Path $RollbackStatePath -Parent
        if (-not [string]::IsNullOrWhiteSpace($parent) -and -not (Test-Path -LiteralPath $parent -PathType Container)) {
            try { [void](New-Item -Path $parent -ItemType Directory -Force -ErrorAction Stop) } catch {
                Add-AuditTrace -Level "WARN" -Component "Rollback" -Message "Failed creating rollback directory '$parent': $($_.Exception.Message)"
            }
        }
        return $RollbackStatePath
    }
    $base = Join-Path $env:LOCALAPPDATA "OwlManager76\D3D11CrashGuard"
    if (-not (Test-Path -LiteralPath $base -PathType Container)) {
        try { [void](New-Item -Path $base -ItemType Directory -Force -ErrorAction Stop) } catch {
            Add-AuditTrace -Level "WARN" -Component "Rollback" -Message "Failed creating default rollback directory '$base': $($_.Exception.Message)"
        }
    }
    return (Join-Path $base "rollback_state.json")
}

function Get-RollbackState {
    $path  = Get-ResolvedRollbackStatePath
    $empty = [PSCustomObject]@{ Services = @(); Registry = @(); ScheduledTasks = @() }
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $empty }
    try {
        $raw = Read-TextFileShared -LiteralPath $path
        if ([string]::IsNullOrWhiteSpace($raw)) { return $empty }
        $parsed = $raw | ConvertFrom-Json
        $svcs  = if ($parsed.PSObject.Properties["Services"] -and $null -ne $parsed.Services) { @($parsed.Services) } else { @() }
        $regs  = if ($parsed.PSObject.Properties["Registry"] -and $null -ne $parsed.Registry) { @($parsed.Registry) } else { @() }
        $tasks = if ($parsed.PSObject.Properties["ScheduledTasks"] -and $null -ne $parsed.ScheduledTasks) { @($parsed.ScheduledTasks) } else { @() }
        return [PSCustomObject]@{ Services = $svcs; Registry = $regs; ScheduledTasks = $tasks }
    } catch {
        Add-AuditTrace -Level "WARN" -Component "Rollback" -Message "Failed reading rollback state '$path': $($_.Exception.Message)"
        return $empty
    }
}

function Save-RollbackState {
    param([PSCustomObject]$StateObj)
    try {
        $path = Get-ResolvedRollbackStatePath
        $json = $StateObj | ConvertTo-Json -Depth 6
        Write-TextFileUtf8NoBom -LiteralPath $path -Content $json
    } catch {
        Add-AuditTrace -Level "ERROR" -Component "Rollback" -Message "Failed saving rollback state: $($_.Exception.Message)"
    }
}

function Save-QuarantineManifest {
    param(
        [string]$GameDir,
        [object[]]$Items
    )
    $qp = Get-QuarantinePaths -GameDir $GameDir
    if (-not (Test-Path -LiteralPath $qp.RootDir -PathType Container)) {
        [void](New-Item -Path $qp.RootDir -ItemType Directory -Force -ErrorAction Stop)
    }
    $json = ConvertTo-Json -InputObject @($Items) -Depth 5
    Write-TextFileUtf8NoBom -LiteralPath $qp.ManifestPath -Content $json
}

function Move-FileToQuarantine {
    param(
        [string]$GameDir,
        [string]$SourcePath,
        [ValidateSet("Plugin", "ProxyDll")]
        [string]$Category,
        [string]$Reason
    )
    $qp = Get-QuarantinePaths -GameDir $GameDir
    $destFolder = if ($Category -eq "Plugin") { $qp.PluginsDir } else { $qp.ProxiesDir }
    if (-not (Test-Path -LiteralPath $destFolder -PathType Container)) {
        [void](New-Item -Path $destFolder -ItemType Directory -Force -ErrorAction Stop)
    }

    $fileName = Split-Path -Path $SourcePath -Leaf
    $destPath = Join-Path $destFolder $fileName
    if (Test-Path -LiteralPath $destPath -PathType Leaf) {
        $stamp    = Get-Date -Format "yyyyMMddHHmmss"
        $destPath = Join-Path $destFolder ("{0}_{1}" -f $stamp, $fileName)
    }

    Move-Item -LiteralPath $SourcePath -Destination $destPath -Force -ErrorAction Stop

    $existing = New-Object System.Collections.Generic.List[object]
    foreach ($it in @(Get-QuarantinedItems -GameDir $GameDir)) { $existing.Add($it) }
    $existing.Add([PSCustomObject]@{
        FileName        = $fileName
        Category        = $Category
        OriginalPath    = $SourcePath
        QuarantinedPath = $destPath
        Reason          = $Reason
        Timestamp       = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
    })
    Save-QuarantineManifest -GameDir $GameDir -Items $existing.ToArray()
    Add-AuditTrace -Level "INFO" -Component "Quarantine" -Message "Quarantined [$Category] '$fileName' -> '$destPath' ($Reason)."
}

function Disable-AmdOverlayTasksAndRegistry {
    <#
    .SYNOPSIS
        Disables AMD Adrenalin/DVR auto-respawn scheduled tasks (StartCN, StartDVR) and
        overlay/DVR registry flags without touching AMD External Events Utility or display drivers.
    #>
    param(
        [System.Collections.Generic.List[string]]$Log,
        [System.Collections.Generic.List[PSCustomObject]]$Planned,
        [System.Collections.Generic.List[object]]$RbRegs,
        [System.Collections.Generic.List[object]]$RbTasks,
        [bool]$IsAdmin,
        [switch]$PreviewOnly
    )

    # 1. Scheduled logon tasks (StartCN, StartDVR) — requires Administrator
    if (Get-Command Get-ScheduledTask -ErrorAction SilentlyContinue) {
        foreach ($taskName in $script:AmdOverlayScheduledTasks) {
            try {
                $tObj = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue | Select-Object -First 1
                if ($null -eq $tObj) { continue }
                $curState = [string]$tObj.State
                if ($curState -eq "Disabled") { continue }
                $tPath = if ($tObj.TaskPath) { [string]$tObj.TaskPath } else { "\" }

                if ($PreviewOnly) {
                    $Log.Add("[DRY-RUN] Would disable AMD auto-respawn scheduled task '$tPath$taskName' (currently $curState) [Admin required]")
                    $Planned.Add([PSCustomObject]@{ Kind = "DisableScheduledTask"; Target = "$tPath$taskName"; RequiresAdmin = $true })
                    continue
                }
                if (-not $IsAdmin) {
                    $msg = "[ADMIN REQUIRED] Cannot disable scheduled task '$tPath$taskName'. Re-run as Administrator."
                    $Log.Add($msg)
                    Add-AuditTrace -Level "WARN" -Component "Remediate" -Message $msg
                    continue
                }
                if (-not ($RbTasks | Where-Object { $_.TaskName -eq $taskName -and $_.TaskPath -eq $tPath })) {
                    $RbTasks.Add([PSCustomObject]@{
                        TaskName      = $taskName
                        TaskPath      = $tPath
                        OriginalState = $curState
                    })
                }
                [void](Disable-ScheduledTask -TaskName $taskName -TaskPath $tPath -ErrorAction Stop)
                $msg = "[TASK DISABLED] Disabled AMD scheduled task '$tPath$taskName' (rollback saved: $curState)."
                $Log.Add($msg)
                $Planned.Add([PSCustomObject]@{ Kind = "DisableScheduledTask"; Target = "$tPath$taskName"; Status = "Applied" })
                Add-AuditTrace -Level "INFO" -Component "Remediate" -Message $msg
            } catch {
                $errMsg = "[FAILED] Scheduled task '$taskName': $($_.Exception.Message)"
                $Log.Add($errMsg)
                Add-AuditTrace -Level "ERROR" -Component "Remediate" -Message $errMsg
            }
        }
    }

    # 2. AMD DVR / Overlay registry flags (HKCU user-level + HKLM admin-level)
    $amdRegTargets = @(
        @{ Path = "HKCU:\Software\AMD\DVR"; Name = "DvrEnabled";                  NewValue = 0;      ValueType = "DWord";  NeedsAdmin = $false; Label = "AMD DVR (HKCU)" },
        @{ Path = "HKCU:\Software\AMD\DVR"; Name = "HotkeysDisabled";             NewValue = 1;      ValueType = "DWord";  NeedsAdmin = $false; Label = "AMD Overlay Hotkeys Disabled (HKCU)" },
        @{ Path = "HKCU:\Software\AMD\DVR"; Name = "PerformanceMonitorOpacityWA"; NewValue = 0;      ValueType = "DWord";  NeedsAdmin = $false; Label = "AMD Perf Monitor Opacity (HKCU)" },
        @{ Path = "HKCU:\Software\AMD\CN";  Name = "CN_Hide_Toast_Notification";  NewValue = "true"; ValueType = "String"; NeedsAdmin = $false; Label = "AMD Adrenalin Toast Suppression (HKCU)" },
        @{ Path = "HKLM:\SOFTWARE\AMD\DVR"; Name = "DvrEnabled";                  NewValue = 0;      ValueType = "DWord";  NeedsAdmin = $true;  Label = "AMD DVR (HKLM)" },
        @{ Path = "HKLM:\SOFTWARE\AMD\DVR"; Name = "InstantReplayEnabled";        NewValue = 0;      ValueType = "DWord";  NeedsAdmin = $true;  Label = "AMD Instant Replay (HKLM)" },
        @{ Path = "HKLM:\SOFTWARE\AMD\DVR"; Name = "DesktopRecordingEnabled";     NewValue = 0;      ValueType = "DWord";  NeedsAdmin = $true;  Label = "AMD Desktop Recording (HKLM)" },
        @{ Path = "HKLM:\SOFTWARE\AMD\DVR"; Name = "InGameReplayEnabled";         NewValue = 0;      ValueType = "DWord";  NeedsAdmin = $true;  Label = "AMD In-Game Replay (HKLM)" },
        @{ Path = "HKLM:\SOFTWARE\AMD\DVR"; Name = "CustomOverlayEnabled";        NewValue = 0;      ValueType = "DWord";  NeedsAdmin = $true;  Label = "AMD Custom Overlay (HKLM)" },
        @{ Path = "HKLM:\SOFTWARE\AMD\DVR"; Name = "RigInfoOverlayEnabled";       NewValue = 0;      ValueType = "DWord";  NeedsAdmin = $true;  Label = "AMD Rig Info Overlay (HKLM)" },
        @{ Path = "HKLM:\SOFTWARE\AMD\DVR"; Name = "RecordPerfUI";                NewValue = 0;      ValueType = "DWord";  NeedsAdmin = $true;  Label = "AMD Record Perf UI (HKLM)" }
    )

    foreach ($rt in $amdRegTargets) {
        try {
            if (-not (Test-Path -Path $rt.Path)) { continue }
            $props = Get-ItemProperty -Path $rt.Path -ErrorAction Stop
            if (-not $props.PSObject.Properties[$rt.Name]) { continue }
            if ($rt.ValueType -eq "String") {
                $curVal = [string]$props.($rt.Name)
                if ($curVal -eq [string]$rt.NewValue) { continue }
            } else {
                $curVal = [int]$props.($rt.Name)
                if ($curVal -eq [int]$rt.NewValue) { continue }
            }

            if ($PreviewOnly) {
                $admTag = if ($rt.NeedsAdmin) { " [Admin required]" } else { "" }
                $Log.Add("[DRY-RUN] Would set $($rt.Label) ($($rt.Name)) '$curVal' -> '$($rt.NewValue)'$admTag")
                $Planned.Add([PSCustomObject]@{ Kind = "DisableRegistryHook"; Target = "$($rt.Label) ($($rt.Name))"; RequiresAdmin = $rt.NeedsAdmin })
                continue
            }
            if ($rt.NeedsAdmin -and -not $IsAdmin) {
                $msg = "[ADMIN REQUIRED] Cannot change $($rt.Label) ($($rt.Name)='$curVal'). Re-run as Administrator."
                $Log.Add($msg)
                Add-AuditTrace -Level "WARN" -Component "Remediate" -Message $msg
                continue
            }
            if (-not ($RbRegs | Where-Object { $_.Path -eq $rt.Path -and $_.Name -eq $rt.Name })) {
                $RbRegs.Add([PSCustomObject]@{
                    Path          = $rt.Path
                    Name          = $rt.Name
                    OriginalValue = $curVal
                    ValueType     = $rt.ValueType
                    Label         = $rt.Label
                })
            }
            Set-ItemProperty -Path $rt.Path -Name $rt.Name -Value $rt.NewValue -Type $rt.ValueType -ErrorAction Stop
            $msg = "[REG DISABLED] $($rt.Label): $($rt.Name) changed '$curVal' -> '$($rt.NewValue)'."
            $Log.Add($msg)
            $Planned.Add([PSCustomObject]@{ Kind = "DisableRegistryHook"; Target = $rt.Label; Status = "Applied" })
            Add-AuditTrace -Level "INFO" -Component "Remediate" -Message $msg
        } catch {
            $errMsg = "[FAILED] Registry $($rt.Label): $($_.Exception.Message)"
            $Log.Add($errMsg)
            Add-AuditTrace -Level "WARN" -Component "Remediate" -Message $errMsg
        }
    }
}

function Invoke-SuppressAmdOverlay {
    <#
    .SYNOPSIS
        Stops AMD Adrenalin/DVR overlay processes (keeping display drivers and AMD External
        Events Utility intact), disables StartCN/StartDVR scheduled respawn tasks, and sets
        AMD DVR/overlay registry flags off with full rollback support.
    #>
    param([switch]$PreviewOnly)

    $isAdmin = Test-IsAdministrator
    $log     = New-Object System.Collections.Generic.List[string]
    $planned = New-Object System.Collections.Generic.List[PSCustomObject]
    $rbState = Get-RollbackState
    $rbSvcs  = New-Object System.Collections.Generic.List[object]
    $rbRegs  = New-Object System.Collections.Generic.List[object]
    $rbTasks = New-Object System.Collections.Generic.List[object]
    foreach ($s in @($rbState.Services)) { $rbSvcs.Add($s) }
    foreach ($r in @($rbState.Registry)) { $rbRegs.Add($r) }
    foreach ($t in @($rbState.ScheduledTasks)) { $rbTasks.Add($t) }

    # 1. Disable StartCN/StartDVR tasks & AMD DVR registry flags first (reduces respawn races)
    Disable-AmdOverlayTasksAndRegistry -Log $log -Planned $planned -RbRegs $rbRegs -RbTasks $rbTasks -IsAdmin $isAdmin -PreviewOnly:$PreviewOnly

    # 2. Terminate AMD overlay/DVR user-mode processes (2 passes to defeat watchdog respawn)
    if ($PreviewOnly) {
        foreach ($pName in $script:AmdOverlayProcesses) {
            $running = @(Get-Process -Name $pName -ErrorAction SilentlyContinue)
            foreach ($proc in $running) {
                $msg = "[DRY-RUN] Would terminate AMD overlay process '$($proc.ProcessName)' (PID $($proc.Id))"
                $log.Add($msg)
                $planned.Add([PSCustomObject]@{ Kind = "KillProcess"; Target = "$($proc.ProcessName) (PID $($proc.Id))"; RequiresAdmin = $false })
            }
        }
    } else {
        for ($pass = 1; $pass -le 2; $pass++) {
            foreach ($pName in $script:AmdOverlayProcesses) {
                $running = @(Get-Process -Name $pName -ErrorAction SilentlyContinue)
                foreach ($proc in $running) {
                    try {
                        Stop-Process -Id $proc.Id -Force -ErrorAction Stop
                        $msg = "[KILLED] Terminated AMD overlay process '$($proc.ProcessName)' (PID $($proc.Id))"
                        $log.Add($msg)
                        $planned.Add([PSCustomObject]@{ Kind = "KillProcess"; Target = "$($proc.ProcessName) (PID $($proc.Id))"; Status = "Applied" })
                        Add-AuditTrace -Level "INFO" -Component "Remediate" -Message $msg
                    } catch {
                        $errMsg = "[FAILED] Could not terminate '$($proc.ProcessName)' (PID $($proc.Id)): $($_.Exception.Message)"
                        $log.Add($errMsg)
                        Add-AuditTrace -Level "WARN" -Component "Remediate" -Message $errMsg
                    }
                }
            }
            if ($pass -eq 1) {
                Start-Sleep -Milliseconds 350
            }
        }
        Save-RollbackState -StateObj ([PSCustomObject]@{
            Services       = $rbSvcs.ToArray()
            Registry       = $rbRegs.ToArray()
            ScheduledTasks = $rbTasks.ToArray()
        })
    }

    if ($log.Count -eq 0) {
        $log.Add("[OK] No active AMD overlay processes, auto-respawn tasks, or enabled DVR flags were found.")
    } else {
        $log.Add("[INFO] AMD iGPU display driver, AMD External Events Utility, and AMD Crash Defender Service are untouched.")
    }

    return [PSCustomObject]@{
        DryRun   = [bool]$PreviewOnly
        Messages = $log.ToArray()
        Changes  = $planned.ToArray()
    }
}

function Invoke-ForceDisableOverlays {
    param(
        [object[]]$Overlays,
        [switch]$DisablePersistentServices,
        [switch]$DisablePersistentRegHooks,
        [switch]$DisablePersistentScheduledTasks,
        [switch]$PreviewOnly
    )

    $Overlays = @($Overlays)
    $isAdmin  = Test-IsAdministrator
    $log      = New-Object System.Collections.Generic.List[string]
    $planned  = New-Object System.Collections.Generic.List[PSCustomObject]
    $rbState  = Get-RollbackState
    $rbSvcs   = New-Object System.Collections.Generic.List[object]
    $rbRegs   = New-Object System.Collections.Generic.List[object]
    $rbTasks  = New-Object System.Collections.Generic.List[object]
    foreach ($s in @($rbState.Services)) { $rbSvcs.Add($s) }
    foreach ($r in @($rbState.Registry)) { $rbRegs.Add($r) }
    foreach ($t in @($rbState.ScheduledTasks)) { $rbTasks.Add($t) }

    # 1. Target overlay processes + companion auto-respawn watchdogs
    $targetProcNames = New-Object System.Collections.Generic.List[string]
    foreach ($ov in $Overlays) {
        $ovIsTask = ($ov.PSObject.Properties["IsTask"] -and [bool]$ov.IsTask)
        if ($ov.IsService -or $ovIsTask -or $ov.PIDs -eq "Service" -or $ov.PIDs -eq "Task") { continue }
        $pLow = $ov.ProcessName.ToLower()
        if ($script:ProtectedLauncherProcesses -contains $pLow) {
            $log.Add("[SKIPPED] $($ov.Name) ($($ov.ProcessName)) preserved as protected launcher. Disable its in-game overlay in launcher settings.")
            continue
        }
        if (-not ($targetProcNames -contains $ov.ProcessName)) {
            $targetProcNames.Add($ov.ProcessName)
        }
        if ($script:OverlayCompanionWatchdogs.ContainsKey($pLow)) {
            foreach ($comp in $script:OverlayCompanionWatchdogs[$pLow]) {
                if (-not ($targetProcNames -contains $comp)) {
                    $targetProcNames.Add($comp)
                }
            }
        }
    }

    if ($PreviewOnly) {
        foreach ($pName in $targetProcNames) {
            $running = @(Get-Process -Name $pName -ErrorAction SilentlyContinue)
            foreach ($proc in $running) {
                $msg = "[DRY-RUN] Would terminate process '$($proc.ProcessName)' (PID $($proc.Id))"
                $log.Add($msg)
                $planned.Add([PSCustomObject]@{ Kind = "KillProcess"; Target = "$($proc.ProcessName) (PID $($proc.Id))"; RequiresAdmin = $false })
            }
        }
    } else {
        for ($pass = 1; $pass -le 2; $pass++) {
            foreach ($pName in $targetProcNames) {
                $running = @(Get-Process -Name $pName -ErrorAction SilentlyContinue)
                foreach ($proc in $running) {
                    try {
                        Stop-Process -Id $proc.Id -Force -ErrorAction Stop
                        $msg = "[KILLED] Terminated '$($proc.ProcessName)' (PID $($proc.Id))"
                        $log.Add($msg)
                        $planned.Add([PSCustomObject]@{ Kind = "KillProcess"; Target = "$($proc.ProcessName) (PID $($proc.Id))"; Status = "Applied" })
                        Add-AuditTrace -Level "INFO" -Component "Remediate" -Message $msg
                    } catch {
                        $errMsg = "[FAILED] Could not terminate '$($proc.ProcessName)' (PID $($proc.Id)): $($_.Exception.Message)"
                        $log.Add($errMsg)
                        Add-AuditTrace -Level "WARN" -Component "Remediate" -Message $errMsg
                    }
                }
            }
            if ($pass -eq 1 -and $targetProcNames.Count -gt 0) {
                Start-Sleep -Milliseconds 350
            }
        }
    }

    # 2. Persistent audio OSD services (Nahimic, A-Volute, Sonic Studio)
    if ($DisablePersistentServices) {
        try {
            $svcs = @(Get-Service -ErrorAction Stop | Where-Object {
                $_.Name -match $script:PersistentOverlayServiceRegex
            })
            foreach ($svc in $svcs) {
                if ($PreviewOnly) {
                    $log.Add("[DRY-RUN] Would stop & disable service '$($svc.Name)' (currently $($svc.Status)) [Admin required]")
                    $planned.Add([PSCustomObject]@{ Kind = "DisableService"; Target = $svc.Name; RequiresAdmin = $true })
                    continue
                }
                if (-not $isAdmin) {
                    $msg = "[ADMIN REQUIRED] Cannot stop/disable service '$($svc.Name)'. Re-run as Administrator."
                    $log.Add($msg)
                    Add-AuditTrace -Level "WARN" -Component "Remediate" -Message $msg
                    continue
                }
                try {
                    $cimSvc   = Get-CimInstance -ClassName Win32_Service -Filter ("Name='{0}'" -f ($svc.Name -replace "'", "''")) -ErrorAction SilentlyContinue
                    $origMode = if ($null -ne $cimSvc) { $cimSvc.StartMode } else { "Manual" }
                    if ($origMode -eq "Auto") { $origMode = "Automatic" }

                    if (-not ($rbSvcs | Where-Object { $_.Name -eq $svc.Name })) {
                        $rbSvcs.Add([PSCustomObject]@{
                            Name              = $svc.Name
                            OriginalStartType = $origMode
                            WasRunning        = ($svc.Status -eq "Running")
                        })
                    }
                    if ($svc.Status -eq "Running") {
                        Stop-Service -Name $svc.Name -Force -ErrorAction Stop
                    }
                    Set-Service -Name $svc.Name -StartupType Disabled -ErrorAction Stop
                    $msg = "[SERVICE DISABLED] Stopped & disabled '$($svc.Name)' (rollback saved: $origMode)."
                    $log.Add($msg)
                    $planned.Add([PSCustomObject]@{ Kind = "DisableService"; Target = $svc.Name; Status = "Applied" })
                    Add-AuditTrace -Level "INFO" -Component "Remediate" -Message $msg
                } catch {
                    $errMsg = "[FAILED] Service '$($svc.Name)': $($_.Exception.Message)"
                    $log.Add($errMsg)
                    Add-AuditTrace -Level "ERROR" -Component "Remediate" -Message $errMsg
                }
            }
        } catch {
            Add-AuditTrace -Level "WARN" -Component "Remediate" -Message "Service enumeration failed: $($_.Exception.Message)"
        }
    }

    # 3. Persistent Windows Registry hooks (GameDVR / AppInit_DLLs)
    if ($DisablePersistentRegHooks) {
        $regTargets = @(
            @{ Path = "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\GameDVR"; Name = "AppCaptureEnabled"; NewValue = 0; NeedsAdmin = $false; Label = "Xbox Game Bar Capture" },
            @{ Path = "HKCU:\System\GameConfigStore"; Name = "GameDVR_Enabled"; NewValue = 0; NeedsAdmin = $false; Label = "Windows GameDVR" },
            @{ Path = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Windows"; Name = "LoadAppInit_DLLs"; NewValue = 0; NeedsAdmin = $true; Label = "AppInit_DLLs (x64)" },
            @{ Path = "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows NT\CurrentVersion\Windows"; Name = "LoadAppInit_DLLs"; NewValue = 0; NeedsAdmin = $true; Label = "AppInit_DLLs (x86)" }
        )

        foreach ($rt in $regTargets) {
            try {
                if (-not (Test-Path -Path $rt.Path)) { continue }
                $props = Get-ItemProperty -Path $rt.Path -ErrorAction Stop
                if (-not $props.PSObject.Properties[$rt.Name]) { continue }
                $curVal = [int]$props.($rt.Name)
                if ($curVal -eq $rt.NewValue) { continue }

                if ($PreviewOnly) {
                    $admTag = if ($rt.NeedsAdmin) { " [Admin required]" } else { "" }
                    $log.Add("[DRY-RUN] Would set $($rt.Label) ($($rt.Name)) $curVal -> $($rt.NewValue)$admTag")
                    $planned.Add([PSCustomObject]@{ Kind = "DisableRegistryHook"; Target = "$($rt.Label) ($($rt.Name))"; RequiresAdmin = $rt.NeedsAdmin })
                    continue
                }
                if ($rt.NeedsAdmin -and -not $isAdmin) {
                    $msg = "[ADMIN REQUIRED] Cannot disable $($rt.Label) ($($rt.Name)=$curVal). Run as Administrator."
                    $log.Add($msg)
                    Add-AuditTrace -Level "WARN" -Component "Remediate" -Message $msg
                    continue
                }
                if (-not ($rbRegs | Where-Object { $_.Path -eq $rt.Path -and $_.Name -eq $rt.Name })) {
                    $rbRegs.Add([PSCustomObject]@{
                        Path          = $rt.Path
                        Name          = $rt.Name
                        OriginalValue = $curVal
                        ValueType     = "DWord"
                        Label         = $rt.Label
                    })
                }
                Set-ItemProperty -Path $rt.Path -Name $rt.Name -Value $rt.NewValue -Type DWord -ErrorAction Stop
                $msg = "[REG DISABLED] $($rt.Label): $($rt.Name) changed $curVal -> $($rt.NewValue)."
                $log.Add($msg)
                $planned.Add([PSCustomObject]@{ Kind = "DisableRegistryHook"; Target = $rt.Label; Status = "Applied" })
                Add-AuditTrace -Level "INFO" -Component "Remediate" -Message $msg
            } catch {
                $errMsg = "[FAILED] Registry $($rt.Label): $($_.Exception.Message)"
                $log.Add($errMsg)
                Add-AuditTrace -Level "WARN" -Component "Remediate" -Message $errMsg
            }
        }
    }

    # 4. Persistent AMD auto-respawn scheduled tasks (StartCN, StartDVR) & AMD DVR registry flags
    if ($DisablePersistentScheduledTasks) {
        Disable-AmdOverlayTasksAndRegistry -Log $log -Planned $planned -RbRegs $rbRegs -RbTasks $rbTasks -IsAdmin $isAdmin -PreviewOnly:$PreviewOnly
    }

    if (-not $PreviewOnly) {
        Save-RollbackState -StateObj ([PSCustomObject]@{
            Services       = $rbSvcs.ToArray()
            Registry       = $rbRegs.ToArray()
            ScheduledTasks = $rbTasks.ToArray()
        })
    }

    if ($log.Count -eq 0) {
        $log.Add("[OK] No killable overlay processes, persistent OSD services, or active registry hooks needed changes.")
    }

    return [PSCustomObject]@{
        DryRun   = [bool]$PreviewOnly
        Messages = $log.ToArray()
        Changes  = $planned.ToArray()
    }
}

function Invoke-QuarantineProxyDlls {
    param(
        [string]$GameDir,
        [object[]]$ProxyDlls,
        [switch]$PreviewOnly
    )
    $log     = New-Object System.Collections.Generic.List[string]
    $planned = New-Object System.Collections.Generic.List[PSCustomObject]

    if ([string]::IsNullOrWhiteSpace($GameDir) -or -not (Test-Path -LiteralPath $GameDir -PathType Container)) {
        $log.Add("[ERROR] Game directory is not set.")
        return [PSCustomObject]@{ DryRun = [bool]$PreviewOnly; Messages = $log.ToArray(); Changes = @() }
    }

    $targets = @($ProxyDlls | Where-Object { -not $_.IsXScalOwner -and ($_.Risk -eq "HIGH" -or $_.FileName -match "^(ReShade|SpecialK)") })
    if ($targets.Count -eq 0) {
        $log.Add("[OK] No competing non-xScal D3D11/DXGI proxy DLLs found to quarantine.")
        return [PSCustomObject]@{ DryRun = [bool]$PreviewOnly; Messages = $log.ToArray(); Changes = @() }
    }

    foreach ($px in $targets) {
        $fullPath = Join-Path $GameDir $px.FileName
        if (-not (Test-Path -LiteralPath $fullPath -PathType Leaf)) { continue }
        if ($PreviewOnly) {
            $log.Add("[DRY-RUN] Would move competing proxy '$($px.FileName)' ($($px.Category)) to _D3D11Verifier_Quarantine\Proxies.")
            $planned.Add([PSCustomObject]@{ Kind = "QuarantineProxy"; Target = $px.FileName; RequiresAdmin = $false })
            continue
        }
        try {
            Move-FileToQuarantine -GameDir $GameDir -SourcePath $fullPath -Category "ProxyDll" -Reason "Competing D3D11/DXGI proxy ($($px.Category))"
            $log.Add("[QUARANTINED] Moved '$($px.FileName)' to _D3D11Verifier_Quarantine\Proxies.")
            $planned.Add([PSCustomObject]@{ Kind = "QuarantineProxy"; Target = $px.FileName; Status = "Applied" })
        } catch {
            $errMsg = "[FAILED] Could not move '$($px.FileName)': $($_.Exception.Message)"
            $log.Add($errMsg)
            Add-AuditTrace -Level "ERROR" -Component "Quarantine" -Message $errMsg
        }
    }

    return [PSCustomObject]@{
        DryRun   = [bool]$PreviewOnly
        Messages = $log.ToArray()
        Changes  = $planned.ToArray()
    }
}

function Invoke-PluginQuarantine {
    param(
        [string]$GameDir,
        [object[]]$PluginFiles,
        [ValidateSet("FaultingOnly", "All", "BisectHalf", "KeepSingle")]
        [string]$Mode,
        [string]$TargetPluginName = "",
        [switch]$PreviewOnly
    )

    $log         = New-Object System.Collections.Generic.List[string]
    $planned     = New-Object System.Collections.Generic.List[PSCustomObject]
    $PluginFiles = @($PluginFiles)

    if ([string]::IsNullOrWhiteSpace($GameDir) -or -not (Test-Path -LiteralPath $GameDir -PathType Container)) {
        $log.Add("[ERROR] Game directory is not set.")
        return [PSCustomObject]@{ DryRun = [bool]$PreviewOnly; Messages = $log.ToArray(); Changes = @(); ActiveAfter = @() }
    }
    if ($PluginFiles.Count -eq 0) {
        $log.Add("[INFO] No active plugin DLLs found in xScal plugin directory.")
        return [PSCustomObject]@{ DryRun = [bool]$PreviewOnly; Messages = $log.ToArray(); Changes = @(); ActiveAfter = @() }
    }

    $toQuarantine = @()
    switch ($Mode) {
        "All" {
            $toQuarantine = $PluginFiles
        }
        "FaultingOnly" {
            $targetBase = if (-not [string]::IsNullOrWhiteSpace($TargetPluginName)) {
                [System.IO.Path]::GetFileNameWithoutExtension($TargetPluginName)
            } else { "" }
            $toQuarantine = @($PluginFiles | Where-Object {
                ($_.Bitness -ne "x64") -or
                (-not [string]::IsNullOrWhiteSpace($TargetPluginName) -and (
                    $_.Name -ieq $TargetPluginName -or $_.BaseName -ieq $targetBase
                ))
            })
            if ($toQuarantine.Count -eq 0) {
                $log.Add("[INFO] No specific single plugin DLL was flagged as faulting or corrupt. Use All, BisectHalf, or KeepSingle.")
                return [PSCustomObject]@{
                    DryRun      = [bool]$PreviewOnly
                    Messages    = $log.ToArray()
                    Changes     = @()
                    ActiveAfter = @($PluginFiles | ForEach-Object { $_.Name })
                }
            }
        }
        "BisectHalf" {
            if ($PluginFiles.Count -lt 2) {
                $log.Add("[INFO] Only 1 plugin is active ($($PluginFiles[0].Name)). Use Mode=All for a 0-plugin baseline.")
                return [PSCustomObject]@{
                    DryRun      = [bool]$PreviewOnly
                    Messages    = $log.ToArray()
                    Changes     = @()
                    ActiveAfter = @($PluginFiles | ForEach-Object { $_.Name })
                }
            }
            $halfCount    = [int][Math]::Ceiling($PluginFiles.Count / 2.0)
            $toQuarantine = @($PluginFiles | Sort-Object Name | Select-Object -Last $halfCount)
        }
        "KeepSingle" {
            if ([string]::IsNullOrWhiteSpace($TargetPluginName)) {
                $log.Add("[ERROR] Mode KeepSingle requires -TargetPlugin.")
                return [PSCustomObject]@{ DryRun = [bool]$PreviewOnly; Messages = $log.ToArray(); Changes = @(); ActiveAfter = @($PluginFiles | ForEach-Object { $_.Name }) }
            }
            $targetBase = [System.IO.Path]::GetFileNameWithoutExtension($TargetPluginName)
            $matchedKeep = @($PluginFiles | Where-Object { $_.Name -ieq $TargetPluginName -or $_.BaseName -ieq $targetBase })
            if ($matchedKeep.Count -eq 0) {
                $log.Add("[ERROR] Target plugin '$TargetPluginName' was not found among active plugins.")
                return [PSCustomObject]@{ DryRun = [bool]$PreviewOnly; Messages = $log.ToArray(); Changes = @(); ActiveAfter = @($PluginFiles | ForEach-Object { $_.Name }) }
            }
            $toQuarantine = @($PluginFiles | Where-Object { $_.Name -ine $matchedKeep[0].Name })
        }
    }

    $quarNames = @($toQuarantine | ForEach-Object { $_.Name })
    foreach ($pf in $toQuarantine) {
        if (-not (Test-Path -LiteralPath $pf.FullName -PathType Leaf)) { continue }
        if ($PreviewOnly) {
            $log.Add("[DRY-RUN] Would quarantine plugin '$($pf.Name)' ($Mode).")
            $planned.Add([PSCustomObject]@{ Kind = "QuarantinePlugin"; Target = $pf.Name; Mode = $Mode; RequiresAdmin = $false })
            continue
        }
        try {
            Move-FileToQuarantine -GameDir $GameDir -SourcePath $pf.FullName -Category "Plugin" -Reason "Plugin crash isolation ($Mode)"
            $log.Add("[QUARANTINED] Disabled plugin '$($pf.Name)' ($Mode).")
            $planned.Add([PSCustomObject]@{ Kind = "QuarantinePlugin"; Target = $pf.Name; Mode = $Mode; Status = "Applied" })
        } catch {
            $errMsg = "[FAILED] Could not quarantine '$($pf.Name)': $($_.Exception.Message)"
            $log.Add($errMsg)
            Add-AuditTrace -Level "ERROR" -Component "Quarantine" -Message $errMsg
        }
    }

    $activeAfter = if ($PreviewOnly) {
        @($PluginFiles | Where-Object { $quarNames -notcontains $_.Name } | ForEach-Object { $_.Name })
    } else {
        @($PluginFiles | Where-Object { Test-Path -LiteralPath $_.FullName -PathType Leaf } | ForEach-Object { $_.Name })
    }
    $remLabel = if ($activeAfter.Count -gt 0) { $activeAfter -join ", " } else { "None (0-plugin clean baseline)" }
    $log.Add("[ACTIVE PLUGINS AFTER ($($activeAfter.Count))]: $remLabel")

    return [PSCustomObject]@{
        DryRun      = [bool]$PreviewOnly
        Messages    = $log.ToArray()
        Changes     = $planned.ToArray()
        ActiveAfter = $activeAfter
    }
}

function Disable-XScalPriorityConfig {
    param(
        [string]$XScalIniPath,
        [switch]$PreviewOnly
    )

    $log     = New-Object System.Collections.Generic.List[string]
    $planned = New-Object System.Collections.Generic.List[PSCustomObject]

    if ([string]::IsNullOrWhiteSpace($XScalIniPath) -or -not (Test-Path -LiteralPath $XScalIniPath -PathType Leaf)) {
        $log.Add("[WARN] xscal.ini was not found in the game directory.")
        return [PSCustomObject]@{ DryRun = [bool]$PreviewOnly; Messages = $log.ToArray(); Changes = @() }
    }

    try {
        $lines             = @(Read-TextFileShared -LiteralPath $XScalIniPath -AsLines)
        $outLines          = New-Object System.Collections.Generic.List[string]
        $inPrioritySection = $false
        $modified          = $false

        foreach ($line in $lines) {
            if ($line -match "^\s*\[([^\]]+)\]") {
                $secName           = $Matches[1].Trim()
                $inPrioritySection = ($secName -match "xScalPriority|Priority")
                $outLines.Add($line)
                continue
            }

            if ($line -match "^\s*(xScalPriority)\s*=\s*(true|1|enabled|yes)") {
                $outLines.Add(($line -replace "=\s*(true|1|enabled|yes)", "= false"))
                $modified = $true
            } elseif ($inPrioritySection -and $line -match "^\s*(Enabled|bEnabled|Enable)\s*=\s*(true|1|yes)") {
                $outLines.Add(($line -replace "=\s*(true|1|yes)", "= false"))
                $modified = $true
            } else {
                $outLines.Add($line)
            }
        }

        if (-not $modified) {
            $log.Add("[INFO] xScalPriority already appears disabled or uses a custom key in '$XScalIniPath'.")
            return [PSCustomObject]@{ DryRun = [bool]$PreviewOnly; Messages = $log.ToArray(); Changes = @() }
        }

        if ($PreviewOnly) {
            $log.Add("[DRY-RUN] Would back up '$XScalIniPath' to '$XScalIniPath.bak' and disable xScalPriority.")
            $planned.Add([PSCustomObject]@{ Kind = "EditConfig"; Target = $XScalIniPath; RequiresAdmin = $false })
            return [PSCustomObject]@{ DryRun = $true; Messages = $log.ToArray(); Changes = $planned.ToArray() }
        }

        $bakPath = "$XScalIniPath.bak"
        if (-not (Test-Path -LiteralPath $bakPath -PathType Leaf)) {
            Copy-Item -LiteralPath $XScalIniPath -Destination $bakPath -Force -ErrorAction Stop
            $log.Add("[BACKUP] Saved original xscal.ini to '$bakPath'.")
        }
        $joined = ($outLines.ToArray() -join [Environment]::NewLine) + [Environment]::NewLine
        Write-TextFileUtf8NoBom -LiteralPath $XScalIniPath -Content $joined
        $log.Add("[UPDATED] Disabled xScalPriority in '$XScalIniPath' (UTF-8 without BOM).")
        $planned.Add([PSCustomObject]@{ Kind = "EditConfig"; Target = $XScalIniPath; Status = "Applied" })
        Add-AuditTrace -Level "INFO" -Component "ConfigFix" -Message "Disabled xScalPriority in '$XScalIniPath'."
    } catch {
        $errMsg = "[FAILED] Could not update xscal.ini: $($_.Exception.Message)"
        $log.Add($errMsg)
        Add-AuditTrace -Level "ERROR" -Component "ConfigFix" -Message $errMsg
    }

    return [PSCustomObject]@{
        DryRun   = [bool]$PreviewOnly
        Messages = $log.ToArray()
        Changes  = $planned.ToArray()
    }
}

function Enable-WerLocalDumpsForProcess {
    param(
        [string]$TargetExe = $ProcessName,
        [switch]$PreviewOnly
    )

    $log     = New-Object System.Collections.Generic.List[string]
    $planned = New-Object System.Collections.Generic.List[PSCustomObject]
    $keyPath = "HKLM:\SOFTWARE\Microsoft\Windows\Windows Error Reporting\LocalDumps\$TargetExe"
    $dumpDir = Join-Path $env:LOCALAPPDATA "CrashDumps"

    if ($PreviewOnly) {
        $log.Add("[DRY-RUN] Would create '$keyPath' (DumpFolder='$dumpDir', DumpCount=5, DumpType=1) [Admin required].")
        $planned.Add([PSCustomObject]@{ Kind = "EnableWerDumps"; Target = $TargetExe; RequiresAdmin = $true })
        return [PSCustomObject]@{ DryRun = $true; Messages = $log.ToArray(); Changes = $planned.ToArray() }
    }

    if (-not (Test-IsAdministrator)) {
        $log.Add("[ADMIN REQUIRED] Configuring HKLM WER LocalDumps requires Administrator privileges.")
        return [PSCustomObject]@{ DryRun = $false; Messages = $log.ToArray(); Changes = @() }
    }

    try {
        if (-not (Test-Path -Path $keyPath)) {
            [void](New-Item -Path $keyPath -Force -ErrorAction Stop)
        }
        Set-ItemProperty -Path $keyPath -Name "DumpFolder" -Value $dumpDir -Type ExpandString -ErrorAction Stop
        Set-ItemProperty -Path $keyPath -Name "DumpCount"  -Value 5 -Type DWord -ErrorAction Stop
        Set-ItemProperty -Path $keyPath -Name "DumpType"   -Value 1 -Type DWord -ErrorAction Stop
        $log.Add("[ENABLED] WER LocalDumps configured for '$TargetExe' -> $dumpDir (MiniDump, max 5 files).")
        $planned.Add([PSCustomObject]@{ Kind = "EnableWerDumps"; Target = $TargetExe; Status = "Applied" })
        Add-AuditTrace -Level "INFO" -Component "WerConfig" -Message "Enabled WER LocalDumps for '$TargetExe'."
    } catch {
        $errMsg = "[FAILED] Could not configure WER LocalDumps: $($_.Exception.Message)"
        $log.Add($errMsg)
        Add-AuditTrace -Level "ERROR" -Component "WerConfig" -Message $errMsg
    }

    return [PSCustomObject]@{
        DryRun   = $false
        Messages = $log.ToArray()
        Changes  = $planned.ToArray()
    }
}

function Invoke-RestoreAllRemediation {
    param(
        [string]$GameDir,
        [string]$XScalIniPath,
        [switch]$PreviewOnly
    )

    $log     = New-Object System.Collections.Generic.List[string]
    $planned = New-Object System.Collections.Generic.List[PSCustomObject]
    $isAdmin = Test-IsAdministrator

    # 1. Quarantined plugins & proxy DLLs
    if (-not [string]::IsNullOrWhiteSpace($GameDir) -and (Test-Path -LiteralPath $GameDir -PathType Container)) {
        $items     = @(Get-QuarantinedItems -GameDir $GameDir)
        $remaining = New-Object System.Collections.Generic.List[object]
        foreach ($it in $items) {
            if ($PreviewOnly) {
                $log.Add("[DRY-RUN] Would restore $($it.Category) '$($it.FileName)' -> $($it.OriginalPath)")
                $planned.Add([PSCustomObject]@{ Kind = "RestoreFile"; Target = $it.FileName; RequiresAdmin = $false })
                continue
            }
            try {
                $destParent = Split-Path -Path $it.OriginalPath -Parent
                if (-not (Test-Path -LiteralPath $destParent -PathType Container)) {
                    [void](New-Item -Path $destParent -ItemType Directory -Force -ErrorAction Stop)
                }
                Move-Item -LiteralPath $it.QuarantinedPath -Destination $it.OriginalPath -Force -ErrorAction Stop
                $log.Add("[RESTORED] $($it.Category) '$($it.FileName)' -> $($it.OriginalPath)")
                $planned.Add([PSCustomObject]@{ Kind = "RestoreFile"; Target = $it.FileName; Status = "Applied" })
                Add-AuditTrace -Level "INFO" -Component "Restore" -Message "Restored '$($it.FileName)' to '$($it.OriginalPath)'."
            } catch {
                $remaining.Add($it)
                $log.Add("[FAILED] Could not restore '$($it.FileName)': $($_.Exception.Message)")
            }
        }
        if (-not $PreviewOnly -and $items.Count -gt 0) {
            try { Save-QuarantineManifest -GameDir $GameDir -Items $remaining.ToArray() } catch {
                Add-AuditTrace -Level "WARN" -Component "Restore" -Message "Could not update quarantine manifest: $($_.Exception.Message)"
            }
        }
    }

    # 2. xscal.ini.bak
    if (-not [string]::IsNullOrWhiteSpace($XScalIniPath)) {
        $bakPath = "$XScalIniPath.bak"
        if (Test-Path -LiteralPath $bakPath -PathType Leaf) {
            if ($PreviewOnly) {
                $log.Add("[DRY-RUN] Would restore '$XScalIniPath' from '$bakPath'.")
                $planned.Add([PSCustomObject]@{ Kind = "RestoreConfig"; Target = $XScalIniPath; RequiresAdmin = $false })
            } else {
                try {
                    Copy-Item -LiteralPath $bakPath -Destination $XScalIniPath -Force -ErrorAction Stop
                    Remove-Item -LiteralPath $bakPath -Force -ErrorAction SilentlyContinue
                    $log.Add("[RESTORED] Reverted xscal.ini from backup.")
                    $planned.Add([PSCustomObject]@{ Kind = "RestoreConfig"; Target = $XScalIniPath; Status = "Applied" })
                } catch {
                    $log.Add("[FAILED] Could not restore xscal.ini.bak: $($_.Exception.Message)")
                }
            }
        }
    }

    # 3. Services, registry settings & scheduled tasks
    $rb       = Get-RollbackState
    $remSvcs  = New-Object System.Collections.Generic.List[object]
    $remRegs  = New-Object System.Collections.Generic.List[object]
    $remTasks = New-Object System.Collections.Generic.List[object]

    foreach ($svc in @($rb.Services)) {
        if ($PreviewOnly) {
            $log.Add("[DRY-RUN] Would restore service '$($svc.Name)' StartupType=$($svc.OriginalStartType) [Admin required].")
            $planned.Add([PSCustomObject]@{ Kind = "RestoreService"; Target = $svc.Name; RequiresAdmin = $true })
            continue
        }
        if (-not $isAdmin) {
            $remSvcs.Add($svc)
            $log.Add("[ADMIN REQUIRED] Run as Administrator to restore service '$($svc.Name)'.")
            continue
        }
        try {
            $stType = if ($svc.OriginalStartType -in @("Automatic", "Manual", "Disabled")) { $svc.OriginalStartType } else { "Manual" }
            Set-Service -Name $svc.Name -StartupType $stType -ErrorAction Stop
            if ($svc.WasRunning) {
                Start-Service -Name $svc.Name -ErrorAction SilentlyContinue
            }
            $log.Add("[RESTORED] Service '$($svc.Name)' StartupType=$stType.")
            $planned.Add([PSCustomObject]@{ Kind = "RestoreService"; Target = $svc.Name; Status = "Applied" })
        } catch {
            $remSvcs.Add($svc)
            $log.Add("[FAILED] Could not restore service '$($svc.Name)': $($_.Exception.Message)")
        }
    }

    foreach ($reg in @($rb.Registry)) {
        $needsAdmin = $reg.Path.StartsWith("HKLM:", [System.StringComparison]::OrdinalIgnoreCase)
        if ($PreviewOnly) {
            $admTag = if ($needsAdmin) { " [Admin required]" } else { "" }
            $log.Add("[DRY-RUN] Would restore registry '$($reg.Label)': $($reg.Name)=$($reg.OriginalValue)$admTag.")
            $planned.Add([PSCustomObject]@{ Kind = "RestoreRegistry"; Target = $reg.Label; RequiresAdmin = $needsAdmin })
            continue
        }
        if ($needsAdmin -and -not $isAdmin) {
            $remRegs.Add($reg)
            $log.Add("[ADMIN REQUIRED] Run as Administrator to restore registry '$($reg.Label)'.")
            continue
        }
        try {
            if (Test-Path -Path $reg.Path) {
                $vType = if ($reg.PSObject.Properties["ValueType"] -and -not [string]::IsNullOrWhiteSpace([string]$reg.ValueType)) { [string]$reg.ValueType } else { "DWord" }
                $restoreVal = if ($vType -eq "String") { [string]$reg.OriginalValue } else { [int]$reg.OriginalValue }
                Set-ItemProperty -Path $reg.Path -Name $reg.Name -Value $restoreVal -Type $vType -ErrorAction Stop
                $log.Add("[RESTORED] Registry '$($reg.Label)': $($reg.Name)='$restoreVal'.")
                $planned.Add([PSCustomObject]@{ Kind = "RestoreRegistry"; Target = $reg.Label; Status = "Applied" })
            }
        } catch {
            $remRegs.Add($reg)
            $log.Add("[FAILED] Could not restore registry '$($reg.Label)': $($_.Exception.Message)")
        }
    }

    foreach ($task in @($rb.ScheduledTasks)) {
        $tName = [string]$task.TaskName
        $tPath = if ($task.PSObject.Properties["TaskPath"] -and -not [string]::IsNullOrWhiteSpace([string]$task.TaskPath)) { [string]$task.TaskPath } else { "\" }
        if ($PreviewOnly) {
            $log.Add("[DRY-RUN] Would re-enable scheduled task '$tPath$tName' [Admin required].")
            $planned.Add([PSCustomObject]@{ Kind = "RestoreScheduledTask"; Target = "$tPath$tName"; RequiresAdmin = $true })
            continue
        }
        if (-not $isAdmin) {
            $remTasks.Add($task)
            $log.Add("[ADMIN REQUIRED] Run as Administrator to re-enable scheduled task '$tPath$tName'.")
            continue
        }
        try {
            if (Get-Command Enable-ScheduledTask -ErrorAction SilentlyContinue) {
                [void](Enable-ScheduledTask -TaskName $tName -TaskPath $tPath -ErrorAction Stop)
                $log.Add("[RESTORED] Re-enabled scheduled task '$tPath$tName'.")
                $planned.Add([PSCustomObject]@{ Kind = "RestoreScheduledTask"; Target = "$tPath$tName"; Status = "Applied" })
            } else {
                $remTasks.Add($task)
                $log.Add("[FAILED] Enable-ScheduledTask cmdlet is unavailable for '$tPath$tName'.")
            }
        } catch {
            $remTasks.Add($task)
            $log.Add("[FAILED] Could not re-enable scheduled task '$tPath$tName': $($_.Exception.Message)")
        }
    }

    if (-not $PreviewOnly) {
        Save-RollbackState -StateObj ([PSCustomObject]@{
            Services       = $remSvcs.ToArray()
            Registry       = $remRegs.ToArray()
            ScheduledTasks = $remTasks.ToArray()
        })
    }

    if ($log.Count -eq 0) {
        $log.Add("[INFO] Nothing is currently quarantined or pending rollback.")
    }

    return [PSCustomObject]@{
        DryRun   = [bool]$PreviewOnly
        Messages = $log.ToArray()
        Changes  = $planned.ToArray()
    }
}

# ==============================================================================
# 6. FULL SCAN ORCHESTRATOR, JSON/NDJSON IPC & REPORT EXPORTER
# ==============================================================================

function Invoke-FullScan {
    param([string]$TargetDir)

    $resolvedDir = Find-GameDirectory -ExplicitPath $TargetDir
    $overlays    = @(Get-OverlayHooks)
    $regHooks    = Get-SystemHookRegistryAudit
    $dirAudit    = Get-GameDirectoryAudit -TargetDir $resolvedDir
    $events      = Get-WindowsCrashEvents -TargetExe $ProcessName -AfterTime (Get-Date).AddDays(-$LookbackDays)
    $liveMods    = Get-ProcessLoadedHooks -TargetBaseName $script:ProcessBaseName
    $verdict     = Invoke-CrashVerdictAnalysis -Overlays $overlays -RegHooks $regHooks -DirAudit $dirAudit -Events $events -LiveModules $liveMods
    $rbState     = Get-RollbackState

    return [PSCustomObject]@{
        LastScan      = Get-Date
        LastScanIso   = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ssK")
        ProcessName   = $ProcessName
        GameDir       = $resolvedDir
        IsAdmin       = (Test-IsAdministrator)
        Overlays      = $overlays
        RegHooks      = $regHooks
        DirAudit      = $dirAudit
        Events        = $events
        LiveModules   = $liveMods
        Verdict       = $verdict
        RollbackState = [PSCustomObject]@{
            QuarantinedCount    = @($dirAudit.QuarantinedItems).Count
            ServicesCount       = @($rbState.Services).Count
            RegistryCount       = @($rbState.Registry).Count
            ScheduledTasksCount = @($rbState.ScheduledTasks).Count
            HasXScalIniBak      = (-not [string]::IsNullOrWhiteSpace($dirAudit.XScalIniPath) -and (Test-Path -LiteralPath "$($dirAudit.XScalIniPath).bak" -PathType Leaf))
            Services            = @($rbState.Services)
            Registry            = @($rbState.Registry)
            ScheduledTasks      = @($rbState.ScheduledTasks)
        }
    }
}

function Write-JsonEnvelope {
    param(
        [string]$ActionName,
        [bool]$Ok,
        [object]$Data = $null,
        [string]$ErrorMessage = ""
    )
    $envelope = [PSCustomObject]@{
        schemaVersion = $script:SchemaVersion
        toolVersion   = $script:ToolVersion
        action        = $ActionName
        timestamp     = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ss.fffK")
        isAdmin       = (Test-IsAdministrator)
        ok            = $Ok
        error         = if ([string]::IsNullOrWhiteSpace($ErrorMessage)) { $null } else { $ErrorMessage }
        data          = $Data
        auditTrace    = @($script:AuditTrace.ToArray())
    }
    $jsonOut = $envelope | ConvertTo-Json -Depth 10 -Compress
    if (-not [string]::IsNullOrWhiteSpace($JsonOutputPath)) {
        $outParent = Split-Path -Path $JsonOutputPath -Parent
        if (-not [string]::IsNullOrWhiteSpace($outParent) -and -not (Test-Path -LiteralPath $outParent -PathType Container)) {
            [void](New-Item -Path $outParent -ItemType Directory -Force -ErrorAction Stop)
        }
        Write-TextFileUtf8NoBom -LiteralPath $JsonOutputPath -Content ($jsonOut + [Environment]::NewLine)
    } else {
        [Console]::Out.WriteLine($jsonOut)
    }
}

function Write-NdjsonEvent {
    param(
        [string]$EventType,
        [object]$Payload = $null
    )
    $evt = [PSCustomObject]@{
        schemaVersion = $script:SchemaVersion
        type          = $EventType
        timestamp     = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ss.fffK")
        data          = $Payload
    }
    [Console]::Out.WriteLine(($evt | ConvertTo-Json -Depth 8 -Compress))
    [Console]::Out.Flush()
}

function Export-DiagnosticReport {
    param(
        [PSCustomObject]$State,
        [string]$TargetOutputPath = ""
    )
    if ([string]::IsNullOrWhiteSpace($TargetOutputPath)) {
        $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
        $base  = if ($State.GameDir -and (Test-Path -LiteralPath $State.GameDir -PathType Container)) { $State.GameDir } else { $env:TEMP }
        $TargetOutputPath = Join-Path $base "OwlManager76_D3D11CrashReport_$stamp.txt"
    }

    $sb = New-Object System.Text.StringBuilder
    [void]$sb.AppendLine("======================================================================")
    [void]$sb.AppendLine("OWLMANAGER76 D3D11 CRASH GUARD - DIAGNOSTIC REPORT")
    [void]$sb.AppendLine("Generated    : $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')")
    [void]$sb.AppendLine("Target       : $($State.ProcessName) | Admin: $($State.IsAdmin)")
    [void]$sb.AppendLine("Game Dir     : $($State.GameDir)")
    [void]$sb.AppendLine("======================================================================")
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("[1] EXECUTIVE VERDICT [$($State.Verdict.Severity)]")
    [void]$sb.AppendLine("  Headline   : $($State.Verdict.Headline)")
    [void]$sb.AppendLine("  Mechanism  : $($State.Verdict.Mechanism)")
    if ($State.Verdict.StaleLogWarning) {
        [void]$sb.AppendLine("  Stale Log  : $($State.Verdict.StaleLogWarning)")
    }
    [void]$sb.AppendLine("  Evidence   :")
    foreach ($e in @($State.Verdict.Evidence)) { [void]$sb.AppendLine("    - $e") }
    [void]$sb.AppendLine("  Actions    :")
    foreach ($a in @($State.Verdict.Actions))  { [void]$sb.AppendLine("    - $a") }
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("[2] ACTIVE OVERLAYS & SERVICES ($(@($State.Overlays).Count))")
    foreach ($ov in @($State.Overlays)) {
        [void]$sb.AppendLine("  [$($ov.Risk)] $($ov.Name) ($($ov.ProcessName), PID=$($ov.PIDs)) - $($ov.HookNote)")
    }
    [void]$sb.AppendLine("  Registry   : GameBar=$($State.RegHooks.GameBarEnabled) | GameDVR=$($State.RegHooks.GameDvrEnabled) | AppInitX64=$($State.RegHooks.AppInitX64Active) | WERLocalDumps=$($State.RegHooks.WerLocalDumpsOn)")
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("[3] DIRECTORY & XSCAL AUDIT")
    [void]$sb.AppendLine("  xScal Ver  : $($State.DirAudit.XScalVersion) | AddressLib: $($State.DirAudit.AddrLibVersion) | Skew: $($State.DirAudit.VersionSkew)")
    [void]$sb.AppendLine("  D3D11 Hook : BoundaryStop=$($State.DirAudit.D3D11HookBoundary) | InterceptedImports=$($State.DirAudit.D3D11InterceptCount)")
    [void]$sb.AppendLine("  Plugins    : $(@($State.DirAudit.PluginFiles).Count) active | $(@($State.DirAudit.QuarantinedItems).Count) quarantined")
    foreach ($px in @($State.DirAudit.ProxyDlls)) {
        [void]$sb.AppendLine("  Proxy DLL  : [$($px.Risk)] $($px.FileName) ($($px.Bitness), $($px.SizeKB) KB) - $($px.Category) | $($px.VersionInfo)")
    }
    foreach ($pf in @($State.DirAudit.PluginFiles)) {
        [void]$sb.AppendLine("  Plugin DLL : $($pf.Name) ($($pf.Bitness), $($pf.SizeKB) KB)")
    }
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("[4] WINDOWS EVENT LOGS (LAST $LookbackDays DAYS)")
    [void]$sb.AppendLine("  Event 1000 : $(@($State.Events.AppCrashes).Count) | Event 1001 WER: $(@($State.Events.WerReports).Count) | Event 4101 TDR: $(@($State.Events.GpuTdrs).Count) | Dumps: $(@($State.Events.CrashDumps).Count)")
    foreach ($ev in @($State.Events.AppCrashes | Select-Object -First 10)) {
        [void]$sb.AppendLine("  [$($ev.TimeCreatedIso)] $($ev.ModuleName) @ $($ev.FaultOffset) | $($ev.ExceptionCode) ($($ev.ExceptionName)) | $($ev.ModulePath)")
    }
    [void]$sb.AppendLine("")
    [void]$sb.AppendLine("[5] AUDIT TRACE ($(@($script:AuditTrace).Count) entries)")
    foreach ($tr in $script:AuditTrace) {
        [void]$sb.AppendLine("  [$($tr.Time)] [$($tr.Level)] [$($tr.Component)] $($tr.Message)")
    }

    Write-TextFileUtf8NoBom -LiteralPath $TargetOutputPath -Content $sb.ToString()
    return $TargetOutputPath
}

function Invoke-WatchStream {
    <#
    .SYNOPSIS
        Headless NDJSON live crash monitor for OwlManager76 integration.
    #>
    param(
        [string]$GameDir,
        [int]$TimeoutSeconds = 0
    )

    $watchStart     = Get-Date
    $seenRunning    = $false
    $procStartedAt  = $null
    $lastEventCheck = Get-Date
    $lastHeartbeat  = Get-Date
    $procShort      = $script:ProcessBaseName

    Write-NdjsonEvent -EventType "watch_started" -Payload ([PSCustomObject]@{
        processName    = $ProcessName
        gameDir        = $GameDir
        timeoutSeconds = $TimeoutSeconds
    })

    while ($true) {
        if ($TimeoutSeconds -gt 0 -and ((Get-Date) - $watchStart).TotalSeconds -ge $TimeoutSeconds) {
            Write-NdjsonEvent -EventType "watch_stopped" -Payload ([PSCustomObject]@{ reason = "timeout" })
            return
        }

        if (((Get-Date) - $lastHeartbeat).TotalSeconds -ge 10) {
            $lastHeartbeat = Get-Date
            Write-NdjsonEvent -EventType "heartbeat" -Payload ([PSCustomObject]@{
                processRunning = $seenRunning
                elapsedSeconds = [Math]::Round(((Get-Date) - $watchStart).TotalSeconds, 1)
            })
        }

        $procs = @(Get-Process -Name $procShort -ErrorAction SilentlyContinue)
        if ($procs.Count -gt 0) {
            $pidNow = $procs[0].Id
            if (-not $seenRunning) {
                $seenRunning   = $true
                $procStartedAt = Get-Date
                Write-NdjsonEvent -EventType "process_detected" -Payload ([PSCustomObject]@{
                    processName = $ProcessName
                    pid         = $pidNow
                })

                $ovNow = @(Get-OverlayHooks)
                Write-NdjsonEvent -EventType "hooks_snapshot" -Payload ([PSCustomObject]@{
                    overlays = $ovNow
                })

                $liveNow = Get-ProcessLoadedHooks -TargetBaseName $procShort
                Write-NdjsonEvent -EventType "injected_modules" -Payload $liveNow
            }
        } else {
            $triggerEventScan = $false
            if ($seenRunning) {
                $elapsedSec = if ($null -ne $procStartedAt) { [Math]::Round(((Get-Date) - $procStartedAt).TotalSeconds, 2) } else { 0 }
                Write-NdjsonEvent -EventType "process_exited" -Payload ([PSCustomObject]@{
                    elapsedSeconds = $elapsedSec
                })
                Start-Sleep -Seconds 3
                $triggerEventScan = $true
            } elseif (((Get-Date) - $lastEventCheck).TotalSeconds -ge 2.5) {
                $lastEventCheck   = Get-Date
                $triggerEventScan = $true
            }

            if ($triggerEventScan) {
                $freshEvents = Get-WindowsCrashEvents -TargetExe $ProcessName -AfterTime $watchStart.AddSeconds(-2)
                if (@($freshEvents.AppCrashes).Count -gt 0) {
                    $fullSnap = Invoke-FullScan -TargetDir $GameDir
                    Write-NdjsonEvent -EventType "crash_captured" -Payload ([PSCustomObject]@{
                        crash   = $freshEvents.AppCrashes[0]
                        verdict = $fullSnap.Verdict
                    })
                    Write-NdjsonEvent -EventType "watch_stopped" -Payload ([PSCustomObject]@{ reason = "crash_captured" })
                    return
                } elseif ($seenRunning) {
                    $elapsedSec = if ($null -ne $procStartedAt) { ((Get-Date) - $procStartedAt).TotalSeconds } else { 99 }
                    $freshAudit = Get-GameDirectoryAudit -TargetDir $GameDir
                    if ($elapsedSec -lt 20 -and $freshAudit.D3D11HookBoundary) {
                        $fullSnap = Invoke-FullScan -TargetDir $GameDir
                        Write-NdjsonEvent -EventType "silent_d3d11_crash" -Payload ([PSCustomObject]@{
                            elapsedSeconds = [Math]::Round($elapsedSec, 2)
                            dirAudit       = $freshAudit
                            verdict        = $fullSnap.Verdict
                        })
                        Write-NdjsonEvent -EventType "watch_stopped" -Payload ([PSCustomObject]@{ reason = "silent_d3d11_crash" })
                        return
                    }
                    Write-NdjsonEvent -EventType "process_exited_clean" -Payload ([PSCustomObject]@{
                        elapsedSeconds = [Math]::Round($elapsedSec, 2)
                    })
                    $seenRunning = $false
                }
            }
        }

        Start-Sleep -Milliseconds 150
    }
}

# ==============================================================================
# 7. TUI RENDERING HELPERS & 7-TAB INTERACTIVE DASHBOARD
# ==============================================================================

function Test-InteractiveConsole {
    try {
        if ($NoTui -or $script:JsonModeActive) { return $false }
        if ([Console]::IsOutputRedirected -or [Console]::IsInputRedirected) { return $false }
        $null = [Console]::WindowWidth
        return $true
    } catch {
        return $false
    }
}

function Get-TuiWidth {
    try {
        $w = [Console]::WindowWidth
        if ($w -lt 82) { return 82 }
        if ($w -gt 136) { return 136 }
        return ($w - 2)
    } catch {
        return 104
    }
}

function Remove-AnsiCodes {
    param([string]$Text)
    if ([string]::IsNullOrEmpty($Text)) { return "" }
    return ([regex]::Replace($Text, "\x1B\[[0-9;]*m", ""))
}

function Format-ClippedText {
    param(
        [string]$Text,
        [int]$MaxLength
    )
    if ([string]::IsNullOrEmpty($Text)) { return "" }
    $clean = ($Text -replace "[\r\n\t]+", " ")
    if ($MaxLength -lt 4) { return $clean.Substring(0, [Math]::Min($clean.Length, [Math]::Max(0, $MaxLength))) }
    if ($clean.Length -le $MaxLength) { return $clean }
    return ($clean.Substring(0, $MaxLength - 3) + "...")
}

function Format-WrappedLines {
    param(
        [string]$Text,
        [int]$MaxWidth
    )
    $out = New-Object System.Collections.Generic.List[string]
    if ([string]::IsNullOrWhiteSpace($Text)) { return ,@("") }
    if ($MaxWidth -lt 10) { $MaxWidth = 10 }

    $clean = ($Text -replace "[\r\n\t]+", " ").Trim()
    $words = $clean -split "\s+"
    $line  = ""
    foreach ($word in $words) {
        if ($word.Length -gt $MaxWidth) {
            if ($line.Length -gt 0) { $out.Add($line); $line = "" }
            for ($idx = 0; $idx -lt $word.Length; $idx += $MaxWidth) {
                $len = [Math]::Min($MaxWidth, $word.Length - $idx)
                $out.Add($word.Substring($idx, $len))
            }
            continue
        }
        if ($line.Length -eq 0) {
            $line = $word
        } elseif (($line.Length + 1 + $word.Length) -le $MaxWidth) {
            $line = "$line $word"
        } else {
            $out.Add($line)
            $line = $word
        }
    }
    if ($line.Length -gt 0) { $out.Add($line) }
    return ,($out.ToArray())
}

function Write-BoxTop {
    param([string]$Title = "", [int]$Width = 100, [string]$BorderColor = $script:C_CYAN)
    $inner = $Width - 2
    if ([string]::IsNullOrWhiteSpace($Title)) {
        Write-Host ("${BorderColor}+" + ("-" * $inner) + "+$($script:C_RESET)")
    } else {
        $lbl   = " $Title "
        $rem   = [Math]::Max(0, $inner - $lbl.Length - 2)
        Write-Host ("${BorderColor}+--$($script:C_BOLD)$($script:C_WHITE)$lbl$($script:C_RESET)${BorderColor}" + ("-" * $rem) + "+$($script:C_RESET)")
    }
}

function Write-BoxDivider {
    param([int]$Width = 100, [string]$BorderColor = $script:C_CYAN)
    Write-Host ("${BorderColor}+" + ("-" * ($Width - 2)) + "+$($script:C_RESET)")
}

function Write-BoxBottom {
    param([int]$Width = 100, [string]$BorderColor = $script:C_CYAN)
    Write-Host ("${BorderColor}+" + ("-" * ($Width - 2)) + "+$($script:C_RESET)")
}

function Write-BoxLine {
    param([string]$Content = "", [int]$Width = 100, [string]$BorderColor = $script:C_CYAN)
    $sanitized = $Content -replace "[\r\n\t]", " "
    $visible   = Remove-AnsiCodes -Text $sanitized
    $maxInner  = $Width - 4
    if ($visible.Length -gt $maxInner) {
        $sanitized = Format-ClippedText -Text $visible -MaxLength $maxInner
        $visible   = $sanitized
    }
    $pad = [Math]::Max(0, $maxInner - $visible.Length)
    Write-Host ("${BorderColor}|$($script:C_RESET) " + $sanitized + (" " * $pad) + " ${BorderColor}|$($script:C_RESET)")
}

function Render-HeaderAndTabs {
    param([int]$ActiveTab, [string]$GameDir, [datetime]$LastScan)
    Clear-Host
    $w          = Get-TuiWidth
    $isAdmin    = Test-IsAdministrator
    $adminBadge = if ($isAdmin) { "$($script:C_GREEN)ADMIN$($script:C_RESET)" } else { "$($script:C_YELLOW)STANDARD USER$($script:C_RESET)" }
    $verbBadge  = if ($script:ShowDebugTrace) { "$($script:C_MAGENTA)VERBOSE$($script:C_RESET)" } else { "$($script:C_GRAY)NORMAL$($script:C_RESET)" }
    $pathDisp   = if ($GameDir) { Format-ClippedText -Text $GameDir -MaxLength ($w - 22) } else { "$($script:C_YELLOW)(Not Set - Press [P] to locate)$($script:C_RESET)" }

    Write-BoxTop -Title "OWLMANAGER76 D3D11 CRASH GUARD & HOOK VERIFIER (v$($script:ToolVersion))" -Width $w -BorderColor $script:C_CYAN
    Write-BoxLine -Content ("$($script:C_BOLD)Target:$($script:C_RESET) $($script:C_WHITE)$ProcessName$($script:C_RESET)   $($script:C_BOLD)Privs:$($script:C_RESET) $adminBadge   $($script:C_BOLD)Log:$($script:C_RESET) $verbBadge   $($script:C_BOLD)Scan:$($script:C_RESET) $($script:C_GRAY)$($LastScan.ToString('HH:mm:ss'))$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
    Write-BoxLine -Content ("$($script:C_BOLD)Game Dir:$($script:C_RESET) $pathDisp") -Width $w -BorderColor $script:C_CYAN
    Write-BoxDivider -Width $w -BorderColor $script:C_CYAN

    $errCount = @($script:AuditTrace | Where-Object { $_.Level -in @("WARN", "ERROR") }).Count
    $auditLbl = if ($errCount -gt 0) { "6:Audit($errCount)" } else { "6:Audit" }
    $tabs = @(
        @{ Id = 1; Label = "1:Verdict" },
        @{ Id = 2; Label = "2:Overlays" },
        @{ Id = 3; Label = "3:Dir/xScal" },
        @{ Id = 4; Label = "4:Events" },
        @{ Id = 5; Label = "5:Watch" },
        @{ Id = 6; Label = $auditLbl },
        @{ Id = 7; Label = "7:Fix" }
    )
    $tabStr = ""
    foreach ($t in $tabs) {
        if ($t.Id -eq $ActiveTab) {
            $tabStr += "$($script:C_BG_ACT)$($script:C_WHITE)$($script:C_BOLD) $($t.Label) $($script:C_RESET) "
        } else {
            $tabStr += "$($script:C_BG_TAB)$($script:C_GRAY) $($t.Label) $($script:C_RESET) "
        }
    }
    Write-BoxLine -Content $tabStr -Width $w -BorderColor $script:C_CYAN
    Write-BoxBottom -Width $w -BorderColor $script:C_CYAN
}

function Render-Footer {
    $w = Get-TuiWidth
    Write-BoxTop -Width $w -BorderColor $script:C_GRAY
    Write-BoxLine -Content ("$($script:C_CYAN)[1-7]$($script:C_RESET) Tabs  $($script:C_YELLOW)[F]$($script:C_RESET) Fix/Remediate  $($script:C_CYAN)[R]$($script:C_RESET) Rescan  $($script:C_CYAN)[P]$($script:C_RESET) Path  $($script:C_CYAN)[V]$($script:C_RESET) Verbose  $($script:C_CYAN)[E]$($script:C_RESET) Export  $($script:C_CYAN)[Q]$($script:C_RESET) Quit") -Width $w -BorderColor $script:C_GRAY
    Write-BoxBottom -Width $w -BorderColor $script:C_GRAY
}

function Render-TabVerdict {
    param([PSCustomObject]$State)
    $w = Get-TuiWidth
    $v = $State.Verdict
    $sevColor = switch ($v.Severity) {
        "CRITICAL" { $script:C_RED }
        "HIGH"     { $script:C_YELLOW }
        default    { $script:C_GREEN }
    }

    Write-BoxTop -Title "ROOT-CAUSE CORRELATION VERDICT [$($v.Severity)]" -Width $w -BorderColor $sevColor
    Write-BoxLine -Content ("${sevColor}$($script:C_BOLD)$($v.Headline)$($script:C_RESET)") -Width $w -BorderColor $sevColor
    foreach ($ml in @(Format-WrappedLines -Text $v.Mechanism -MaxWidth ($w - 6))) {
        Write-BoxLine -Content ("$($script:C_WHITE)$ml$($script:C_RESET)") -Width $w -BorderColor $sevColor
    }
    if ($v.StaleLogWarning) {
        Write-BoxLine -Content ("$($script:C_YELLOW)NOTE: $(Format-ClippedText -Text $v.StaleLogWarning -MaxLength ($w - 12))$($script:C_RESET)") -Width $w -BorderColor $sevColor
    }

    Write-BoxDivider -Width $w -BorderColor $sevColor
    Write-BoxLine -Content ("$($script:C_BOLD)$($script:C_CYAN)Correlated Evidence:$($script:C_RESET)") -Width $w -BorderColor $sevColor
    if (@($v.Evidence).Count -eq 0) {
        Write-BoxLine -Content ("  $($script:C_GRAY)(No crash evidence collected yet.)$($script:C_RESET)") -Width $w -BorderColor $sevColor
    } else {
        foreach ($ev in @($v.Evidence | Select-Object -First 8)) {
            foreach ($wl in @(Format-WrappedLines -Text "- $ev" -MaxWidth ($w - 8))) {
                Write-BoxLine -Content ("  $wl") -Width $w -BorderColor $sevColor
            }
        }
    }

    Write-BoxDivider -Width $w -BorderColor $sevColor
    Write-BoxLine -Content ("$($script:C_BOLD)$($script:C_GREEN)Recommended Remediation Steps (Press [F] for Tab 7):$($script:C_RESET)") -Width $w -BorderColor $sevColor
    foreach ($act in @($v.Actions | Select-Object -First 5)) {
        foreach ($wl in @(Format-WrappedLines -Text "-> $act" -MaxWidth ($w - 8))) {
            Write-BoxLine -Content ("  $($script:C_YELLOW)$wl$($script:C_RESET)") -Width $w -BorderColor $sevColor
        }
    }
    Write-BoxBottom -Width $w -BorderColor $sevColor
}

function Render-TabOverlays {
    param([PSCustomObject]$State)
    $w = Get-TuiWidth
    Write-BoxTop -Title "ACTIVE D3D11/DXGI OVERLAYS, SERVICES & REGISTRY HOOKS" -Width $w -BorderColor $script:C_CYAN

    $ovs = @($State.Overlays)
    if ($ovs.Count -eq 0) {
        Write-BoxLine -Content ("$($script:C_GREEN)No known D3D11/DXGI overlay processes or audio OSD services detected.$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
    } else {
        foreach ($ov in @($ovs | Select-Object -First 12)) {
            $rc = switch ($ov.Risk) { "HIGH" { $script:C_RED } "MEDIUM" { $script:C_YELLOW } default { $script:C_GRAY } }
            $prot = if ($ov.Protected) { " [Protected Launcher]" } else { "" }
            Write-BoxLine -Content ("${rc}[$($ov.Risk)]$($script:C_RESET) $($script:C_BOLD)$($ov.Name)$($script:C_RESET) ($($ov.ProcessName), PID=$($ov.PIDs))$prot") -Width $w -BorderColor $script:C_CYAN
            Write-BoxLine -Content ("       $($script:C_GRAY)$(Format-ClippedText -Text $ov.HookNote -MaxLength ($w - 12))$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
        }
    }

    Write-BoxDivider -Width $w -BorderColor $script:C_CYAN
    $rh = $State.RegHooks
    Write-BoxLine -Content ("$($script:C_BOLD)Registry Hooks:$($script:C_RESET) GameBar=$($rh.GameBarEnabled) | GameDVR=$($rh.GameDvrEnabled) | AppInitX64=$($rh.AppInitX64Active) | AppInitX86=$($rh.AppInitX86Active) | WERLocalDumps=$($rh.WerLocalDumpsOn)") -Width $w -BorderColor $script:C_CYAN

    $lm = $State.LiveModules
    if ($lm.IsRunning) {
        $lmTxt = if ($lm.AccessDenied) { "Running PID $($lm.ProcessId) (Run as Admin to inspect DLLs)" } else { "Running PID $($lm.ProcessId) - $($lm.TotalModules) modules, $(@($lm.SuspiciousMods).Count) suspicious" }
        Write-BoxLine -Content ("$($script:C_BOLD)Live Process  :$($script:C_RESET) $lmTxt") -Width $w -BorderColor $script:C_CYAN
        foreach ($sm in @($lm.SuspiciousMods | Select-Object -First 4)) {
            Write-BoxLine -Content ("  $($script:C_RED)[INJECTED]$($script:C_RESET) $($sm.ModuleName) - $($sm.Reason)") -Width $w -BorderColor $script:C_CYAN
        }
    } else {
        Write-BoxLine -Content ("$($script:C_BOLD)Live Process  :$($script:C_RESET) $($script:C_GRAY)$ProcessName is not currently running.$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
    }
    Write-BoxBottom -Width $w -BorderColor $script:C_CYAN
}

function Render-TabDirectoryAndXScal {
    param([PSCustomObject]$State)
    $w = Get-TuiWidth
    $d = $State.DirAudit
    Write-BoxTop -Title "GAME DIRECTORY, PROXY DLLS, PLUGINS & XSCAL LOG AUDIT" -Width $w -BorderColor $script:C_CYAN

    if (-not $d.DirectoryFound) {
        Write-BoxLine -Content ("$($script:C_YELLOW)Game directory not found. Press [P] to set the Fallout 76 installation folder.$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
        Write-BoxBottom -Width $w -BorderColor $script:C_CYAN
        return
    }

    $skewTxt = if ($d.VersionSkew) { "$($script:C_RED)YES (MISMATCH!)$($script:C_RESET)" } else { "$($script:C_GREEN)No$($script:C_RESET)" }
    $bndTxt  = if ($d.D3D11HookBoundary) { "$($script:C_RED)YES (Stopped at D3D11CreateDeviceAndSwapChain)$($script:C_RESET)" } else { "$($script:C_GREEN)No$($script:C_RESET)" }
    Write-BoxLine -Content ("$($script:C_BOLD)xScal Core:$($script:C_RESET) $($d.XScalVersion)  $($script:C_BOLD)AddrLib:$($script:C_RESET) $($d.AddrLibVersion)  $($script:C_BOLD)Runtime:$($script:C_RESET) $($d.RuntimeVersion)  $($script:C_BOLD)Skew:$($script:C_RESET) $skewTxt") -Width $w -BorderColor $script:C_CYAN
    Write-BoxLine -Content ("$($script:C_BOLD)D3D11 Stop:$($script:C_RESET) $bndTxt  $($script:C_BOLD)Priority:$($script:C_RESET) $($d.PriorityEnabled) ($($d.AffinityChanged))") -Width $w -BorderColor $script:C_CYAN
    Write-BoxLine -Content ("$($script:C_BOLD)Plugins   :$($script:C_RESET) $(@($d.PluginFiles).Count) active on disk | $(@($d.QuarantinedItems).Count) quarantined | $(@($d.LoadedPlugins).Count) logged in xscal.log") -Width $w -BorderColor $script:C_CYAN

    Write-BoxDivider -Width $w -BorderColor $script:C_CYAN
    Write-BoxLine -Content ("$($script:C_BOLD)$($script:C_WHITE)Root Proxy DLLs ($(@($d.ProxyDlls).Count)):$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
    foreach ($px in @($d.ProxyDlls | Select-Object -First 6)) {
        $rc = switch ($px.Risk) { "HIGH" { $script:C_RED } "MEDIUM" { $script:C_YELLOW } default { $script:C_GREEN } }
        Write-BoxLine -Content ("  ${rc}[$($px.Risk)]$($script:C_RESET) $($px.FileName) ($($px.Bitness), $($px.SizeKB)KB) - $($px.Category)") -Width $w -BorderColor $script:C_CYAN
    }

    Write-BoxDivider -Width $w -BorderColor $script:C_CYAN
    Write-BoxLine -Content ("$($script:C_BOLD)$($script:C_WHITE)xscal.log Tail ($($d.XScalLogPath)):$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
    if (@($d.LastLogLines).Count -eq 0) {
        Write-BoxLine -Content ("  $($script:C_GRAY)(xscal.log not found or empty)$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
    } else {
        foreach ($ln in @($d.LastLogLines | Select-Object -Last 6)) {
            Write-BoxLine -Content ("  $($script:C_GRAY)$(Format-ClippedText -Text $ln -MaxLength ($w - 8))$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
        }
    }
    Write-BoxBottom -Width $w -BorderColor $script:C_CYAN
}

function Render-TabEventLogs {
    param([PSCustomObject]$State)
    $w  = Get-TuiWidth
    $ev = $State.Events
    Write-BoxTop -Title "WINDOWS EVENT LOGGERS (LAST $LookbackDays DAYS)" -Width $w -BorderColor $script:C_CYAN
    Write-BoxLine -Content ("$($script:C_BOLD)Event 1000 Crashes:$($script:C_RESET) $(@($ev.AppCrashes).Count)   $($script:C_BOLD)Event 1001 WER:$($script:C_RESET) $(@($ev.WerReports).Count)   $($script:C_BOLD)GPU TDR 4101:$($script:C_RESET) $(@($ev.GpuTdrs).Count)   $($script:C_BOLD).dmp Dumps:$($script:C_RESET) $(@($ev.CrashDumps).Count)") -Width $w -BorderColor $script:C_CYAN
    Write-BoxDivider -Width $w -BorderColor $script:C_CYAN

    if (@($ev.AppCrashes).Count -eq 0) {
        Write-BoxLine -Content ("$($script:C_GRAY)No Event ID 1000 crashes found for $ProcessName in the last $LookbackDays days.$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
    } else {
        foreach ($c in @($ev.AppCrashes | Select-Object -First 6)) {
            Write-BoxLine -Content ("$($script:C_RED)[$($c.TimeCreatedIso)]$($script:C_RESET) $($script:C_BOLD)$($c.ModuleName)$($script:C_RESET) @ $($c.FaultOffset) | $($script:C_YELLOW)$($c.ExceptionCode) ($($c.ExceptionName))$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
            if ($c.ModulePath) {
                Write-BoxLine -Content ("   $($script:C_GRAY)Path: $(Format-ClippedText -Text $c.ModulePath -MaxLength ($w - 14))$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
            }
        }
    }

    if (@($ev.CrashDumps).Count -gt 0) {
        Write-BoxDivider -Width $w -BorderColor $script:C_CYAN
        Write-BoxLine -Content ("$($script:C_BOLD)Recent Local .dmp Files:$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
        foreach ($d in @($ev.CrashDumps | Select-Object -First 3)) {
            Write-BoxLine -Content ("  $($d.LastWriteTime) | $($d.Name) ($($d.SizeMB) MB)") -Width $w -BorderColor $script:C_CYAN
        }
    }
    Write-BoxBottom -Width $w -BorderColor $script:C_CYAN
}

function Render-TabAuditLog {
    $w = Get-TuiWidth
    Write-BoxTop -Title "INTERNAL DIAGNOSTIC AUDIT TRACE (Press [V] to toggle DEBUG)" -Width $w -BorderColor $script:C_CYAN
    $entries = @($script:AuditTrace | Where-Object { $script:ShowDebugTrace -or $_.Level -ne "DEBUG" } | Select-Object -Last 16)
    if ($entries.Count -eq 0) {
        Write-BoxLine -Content ("$($script:C_GRAY)(No audit entries recorded yet)$($script:C_RESET)") -Width $w -BorderColor $script:C_CYAN
    } else {
        foreach ($tr in $entries) {
            $lc = switch ($tr.Level) { "ERROR" { $script:C_RED } "WARN" { $script:C_YELLOW } "INFO" { $script:C_GREEN } default { $script:C_GRAY } }
            Write-BoxLine -Content ("$($script:C_GRAY)$($tr.Time)$($script:C_RESET) ${lc}[$($tr.Level)]$($script:C_RESET) [$($tr.Component)] $(Format-ClippedText -Text $tr.Message -MaxLength ($w - 34))") -Width $w -BorderColor $script:C_CYAN
        }
    }
    Write-BoxBottom -Width $w -BorderColor $script:C_CYAN
}

function Render-TabRemediate {
    param(
        [PSCustomObject]$State,
        [string[]]$LastActionLog = @()
    )

    $w          = Get-TuiWidth
    $killableOv = @($State.Overlays | Where-Object { (-not $_.IsService) -and (-not $_.Protected) })
    $svcOv      = @($State.Overlays | Where-Object { $_.IsService })
    $compProxy  = @($State.DirAudit.ProxyDlls | Where-Object { -not $_.IsXScalOwner -and ($_.Risk -eq "HIGH" -or $_.FileName -match "^(ReShade|SpecialK)") })
    $activePlug = @($State.DirAudit.PluginFiles)
    $rbCount    = $State.RollbackState.QuarantinedCount + $State.RollbackState.ServicesCount + $State.RollbackState.RegistryCount

    Write-BoxTop -Title "PLUGIN CRASH HANDLER & CONFLICT REMEDIATION (REVERSIBLE)" -Width $w -BorderColor $script:C_YELLOW
    Write-BoxLine -Content ("$($script:C_BOLD)Conflicts:$($script:C_RESET) Killable Overlays: $($script:C_RED)$($killableOv.Count)$($script:C_RESET) | OSD Services: $($script:C_RED)$($svcOv.Count)$($script:C_RESET) | Competing Proxies: $($script:C_YELLOW)$($compProxy.Count)$($script:C_RESET)") -Width $w -BorderColor $script:C_YELLOW
    Write-BoxLine -Content ("$($script:C_BOLD)Plugins  :$($script:C_RESET) Active Disk Plugins: $($script:C_CYAN)$($activePlug.Count)$($script:C_RESET) | Pending Rollback Items: $($script:C_GREEN)$rbCount$($script:C_RESET)") -Width $w -BorderColor $script:C_YELLOW
    if ($State.Verdict.FaultingPluginName) {
        Write-BoxLine -Content ("$($script:C_BOLD)Suspect  :$($script:C_RESET) $($script:C_RED)$($State.Verdict.FaultingPluginName)$($script:C_RESET) (from Event ID 1000)") -Width $w -BorderColor $script:C_YELLOW
    }
    Write-BoxDivider -Width $w -BorderColor $script:C_YELLOW
    Write-BoxLine -Content ("  $($script:C_RED)[A]$($script:C_RESET) Force-Disable Conflicting Overlays + Watchdogs + OSD Services + GameDVR/AppInit") -Width $w -BorderColor $script:C_YELLOW
    Write-BoxLine -Content ("  $($script:C_YELLOW)[B]$($script:C_RESET) Quarantine Competing Local Proxy DLLs (non-xScal d3d11/dxgi/ReShade/Special K)") -Width $w -BorderColor $script:C_YELLOW
    Write-BoxLine -Content ("  $($script:C_MAGENTA)[C]$($script:C_RESET) Quarantine Faulting/Corrupt Plugin(s) OR All Plugins (0-plugin clean baseline)") -Width $w -BorderColor $script:C_YELLOW
    Write-BoxLine -Content ("  $($script:C_MAGENTA)[D]$($script:C_RESET) Binary-Search Plugin Isolation (Bisect Half) or Keep Only 1 Plugin") -Width $w -BorderColor $script:C_YELLOW
    Write-BoxLine -Content ("  $($script:C_CYAN)[X]$($script:C_RESET) Disable xScalPriority in xscal.ini (creates xscal.ini.bak)") -Width $w -BorderColor $script:C_YELLOW
    Write-BoxLine -Content ("  $($script:C_CYAN)[W]$($script:C_RESET) Enable Windows WER Crash Dumps (.dmp) for $ProcessName (Admin required)") -Width $w -BorderColor $script:C_YELLOW
    Write-BoxLine -Content ("  $($script:C_GREEN)[U]$($script:C_RESET) Undo / Restore ALL Quarantined Plugins, Proxies, xscal.ini, Services & Registry") -Width $w -BorderColor $script:C_YELLOW

    if (@($LastActionLog).Count -gt 0) {
        Write-BoxDivider -Width $w -BorderColor $script:C_YELLOW
        Write-BoxLine -Content ("$($script:C_BOLD)$($script:C_CYAN)Last Action Result:$($script:C_RESET)") -Width $w -BorderColor $script:C_YELLOW
        foreach ($line in @($LastActionLog | Select-Object -Last 6)) {
            Write-BoxLine -Content ("  $(Format-ClippedText -Text $line -MaxLength ($w - 8))") -Width $w -BorderColor $script:C_YELLOW
        }
    }
    Write-BoxBottom -Width $w -BorderColor $script:C_YELLOW
}

function Confirm-TuiAction {
    param([string]$PromptText)
    Write-Host ""
    Write-Host ("  $($script:C_YELLOW)CONFIRM:$($script:C_RESET) $PromptText $($script:C_BOLD)[Y/N]$($script:C_RESET) ") -NoNewline
    $k = [Console]::ReadKey($true)
    Write-Host $k.KeyChar
    return ($k.KeyChar.ToString().ToLower() -eq "y")
}

function Invoke-RemediationMenuAction {
    param([string]$ActionKey, [PSCustomObject]$State)
    switch ($ActionKey) {
        "a" {
            if (Confirm-TuiAction "Forcibly kill active D3D11 overlays/watchdogs, disable Nahimic/SonicStudio services, and disable GameDVR/AppInit?") {
                return ,@(Invoke-ForceDisableOverlays -Overlays $State.Overlays -DisablePersistentServices -DisablePersistentRegHooks).Messages
            }
            return ,@("[CANCELLED] Overlay/service force-disable aborted.")
        }
        "b" {
            if (Confirm-TuiAction "Move competing non-xScal proxy DLLs into _D3D11Verifier_Quarantine\Proxies?") {
                return ,@(Invoke-QuarantineProxyDlls -GameDir $State.GameDir -ProxyDlls $State.DirAudit.ProxyDlls).Messages
            }
            return ,@("[CANCELLED] Proxy quarantine aborted.")
        }
        "c" {
            $hasFaulting = (-not [string]::IsNullOrWhiteSpace($State.Verdict.FaultingPluginName)) -or (@($State.DirAudit.PluginFiles | Where-Object { $_.Bitness -ne "x64" }).Count -gt 0)
            Write-Host ""
            if ($hasFaulting) {
                Write-Host "  Scope: $($script:C_YELLOW)[1]$($script:C_RESET) Faulting/Corrupt Only  $($script:C_RED)[2]$($script:C_RESET) ALL Plugins (0-plugin baseline)  [ESC] Cancel"
                $sk = [Console]::ReadKey($true).KeyChar.ToString()
                if ($sk -eq "1") {
                    return ,@(Invoke-PluginQuarantine -GameDir $State.GameDir -PluginFiles $State.DirAudit.PluginFiles -Mode "FaultingOnly" -TargetPluginName $State.Verdict.FaultingPluginName).Messages
                } elseif ($sk -eq "2") {
                    return ,@(Invoke-PluginQuarantine -GameDir $State.GameDir -PluginFiles $State.DirAudit.PluginFiles -Mode "All").Messages
                }
                return ,@("[CANCELLED] Plugin quarantine aborted.")
            }
            if (Confirm-TuiAction "Quarantine ALL $(@($State.DirAudit.PluginFiles).Count) active plugin DLLs for a 0-plugin baseline test?") {
                return ,@(Invoke-PluginQuarantine -GameDir $State.GameDir -PluginFiles $State.DirAudit.PluginFiles -Mode "All").Messages
            }
            return ,@("[CANCELLED] Plugin quarantine aborted.")
        }
        "d" {
            $plugs = @($State.DirAudit.PluginFiles | Sort-Object Name)
            if ($plugs.Count -eq 0) { return ,@("[INFO] No active plugin DLLs found on disk.") }
            Write-Host ""
            Write-Host "  Mode: $($script:C_MAGENTA)[1]$($script:C_RESET) Bisect Half  $($script:C_CYAN)[2]$($script:C_RESET) Keep Only 1 Plugin  [ESC] Cancel"
            $sk = [Console]::ReadKey($true).KeyChar.ToString()
            if ($sk -eq "1") {
                if (Confirm-TuiAction "Quarantine half of the $($plugs.Count) active plugins?") {
                    return ,@(Invoke-PluginQuarantine -GameDir $State.GameDir -PluginFiles $plugs -Mode "BisectHalf").Messages
                }
                return ,@("[CANCELLED] Bisect aborted.")
            } elseif ($sk -eq "2") {
                try { [Console]::CursorVisible = $true } catch {}
                Write-Host ""
                for ($i = 0; $i -lt $plugs.Count; $i++) {
                    Write-Host ("    [{0}] {1} ({2})" -f ($i + 1), $plugs[$i].Name, $plugs[$i].Bitness)
                }
                $pickRaw = Read-Host "  Enter plugin number to KEEP active (blank to cancel)"
                try { [Console]::CursorVisible = $false } catch {}
                $pickNum = 0
                if ([int]::TryParse($pickRaw, [ref]$pickNum) -and $pickNum -ge 1 -and $pickNum -le $plugs.Count) {
                    return ,@(Invoke-PluginQuarantine -GameDir $State.GameDir -PluginFiles $plugs -Mode "KeepSingle" -TargetPluginName $plugs[$pickNum - 1].Name).Messages
                }
                return ,@("[CANCELLED] Single-plugin isolation aborted.")
            }
            return ,@("[CANCELLED] Plugin isolation aborted.")
        }
        "x" {
            if (Confirm-TuiAction "Backup xscal.ini and disable xScalPriority?") {
                return ,@(Disable-XScalPriorityConfig -XScalIniPath $State.DirAudit.XScalIniPath).Messages
            }
            return ,@("[CANCELLED] xscal.ini edit aborted.")
        }
        "w" {
            if (Confirm-TuiAction "Enable Windows WER LocalDumps (.dmp) for $ProcessName?") {
                return ,@(Enable-WerLocalDumpsForProcess -TargetExe $ProcessName).Messages
            }
            return ,@("[CANCELLED] WER LocalDumps aborted.")
        }
        "u" {
            if (Confirm-TuiAction "Restore ALL quarantined plugins/proxies, xscal.ini.bak, services, and registry settings?") {
                return ,@(Invoke-RestoreAllRemediation -GameDir $State.GameDir -XScalIniPath $State.DirAudit.XScalIniPath).Messages
            }
            return ,@("[CANCELLED] Restore aborted.")
        }
    }
    return ,@()
}

function Invoke-LiveWatchMode {
    param([PSCustomObject]$State)

    $w              = Get-TuiWidth
    $watchStart     = Get-Date
    $seenRunning    = $false
    $procStartedAt  = $null
    $lastEventCheck = Get-Date
    $procShort      = $script:ProcessBaseName
    $spinner        = @("|", "/", "-", "\")
    $spinIdx        = 0

    Clear-Host
    Write-BoxTop -Title "LIVE LAUNCH & D3D11 CRASH WATCH MODE" -Width $w -BorderColor $script:C_MAGENTA
    Write-BoxLine -Content ("Monitoring $($script:C_WHITE)$ProcessName$($script:C_RESET) since $($script:C_CYAN)$($watchStart.ToString('HH:mm:ss'))$($script:C_RESET). Launch the game now.") -Width $w -BorderColor $script:C_MAGENTA
    Write-BoxLine -Content ("Press $($script:C_YELLOW)[ESC]$($script:C_RESET) or $($script:C_YELLOW)[Q]$($script:C_RESET) at any time to return to the dashboard.") -Width $w -BorderColor $script:C_MAGENTA
    Write-BoxBottom -Width $w -BorderColor $script:C_MAGENTA
    Write-Host ""

    while ($true) {
        if ([Console]::KeyAvailable) {
            $k = [Console]::ReadKey($true)
            if ($k.Key -eq "Escape" -or $k.KeyChar -eq "q" -or $k.KeyChar -eq "Q") {
                return "Cancelled"
            }
        }

        $procs    = @(Get-Process -Name $procShort -ErrorAction SilentlyContinue)
        $spinChar = $spinner[$spinIdx % $spinner.Length]
        $spinIdx++

        if ($procs.Count -gt 0) {
            $pidNow = $procs[0].Id
            if (-not $seenRunning) {
                $seenRunning   = $true
                $procStartedAt = Get-Date
                Write-Host ("  $($script:C_GREEN)[$((Get-Date).ToString('HH:mm:ss'))] DETECTED:$($script:C_RESET) $ProcessName started (PID: $pidNow).")
                $highNow = @(Get-OverlayHooks | Where-Object { $_.Risk -eq "HIGH" })
                if ($highNow.Count -gt 0) {
                    Write-Host ("  $($script:C_YELLOW)[$((Get-Date).ToString('HH:mm:ss'))] ACTIVE HOOKS:$($script:C_RESET) $(($highNow | ForEach-Object { $_.Name }) -join ', ')")
                }
                $liveSnap = Get-ProcessLoadedHooks -TargetBaseName $procShort
                if (@($liveSnap.SuspiciousMods).Count -gt 0) {
                    Write-Host ("  $($script:C_RED)[$((Get-Date).ToString('HH:mm:ss'))] INJECTED DLLS:$($script:C_RESET) $(($liveSnap.SuspiciousMods | ForEach-Object { $_.ModuleName }) -join ', ')")
                }
            } else {
                Write-Host -NoNewline ("`r  $($script:C_CYAN)[$spinChar] $ProcessName running (PID: $pidNow)...$($script:C_RESET)   ")
            }
        } else {
            $triggerEventScan = $false
            if ($seenRunning) {
                Write-Host ""
                Write-Host ("  $($script:C_RED)[$((Get-Date).ToString('HH:mm:ss'))] EXITED:$($script:C_RESET) Waiting 3s for Event ID 1000 flush...")
                Start-Sleep -Seconds 3
                $triggerEventScan = $true
            } elseif (((Get-Date) - $lastEventCheck).TotalSeconds -ge 2.5) {
                $lastEventCheck   = Get-Date
                $triggerEventScan = $true
            }

            if ($triggerEventScan) {
                $freshEvents = Get-WindowsCrashEvents -TargetExe $ProcessName -AfterTime $watchStart.AddSeconds(-2)
                if (@($freshEvents.AppCrashes).Count -gt 0) {
                    $ev = $freshEvents.AppCrashes[0]
                    Write-Host ""
                    Write-BoxTop -Title "IMMEDIATE CRASH CAPTURED!" -Width $w -BorderColor $script:C_RED
                    Write-BoxLine -Content ("$($script:C_BOLD)Faulting Module:$($script:C_RESET) $($script:C_RED)$($ev.ModuleName)$($script:C_RESET) @ $($ev.FaultOffset)") -Width $w -BorderColor $script:C_RED
                    Write-BoxLine -Content ("$($script:C_BOLD)Exception Code :$($script:C_RESET) $($script:C_YELLOW)$($ev.ExceptionCode) - $($ev.ExceptionName)$($script:C_RESET)") -Width $w -BorderColor $script:C_RED
                    Write-BoxLine -Content ("$($script:C_BOLD)Module Path    :$($script:C_RESET) $($ev.ModulePath)") -Width $w -BorderColor $script:C_RED
                    Write-BoxDivider -Width $w -BorderColor $script:C_RED
                    Write-BoxLine -Content ("$($script:C_YELLOW)[F]$($script:C_RESET) Open Fix / Remediation   $($script:C_GREEN)[Enter]$($script:C_RESET) View Verdict") -Width $w -BorderColor $script:C_RED
                    Write-BoxBottom -Width $w -BorderColor $script:C_RED
                    $choice = [Console]::ReadKey($true).KeyChar.ToString().ToLower()
                    if ($choice -eq "f") { return "Remediate" }
                    return "Verdict"
                } elseif ($seenRunning) {
                    $elapsedSec = if ($null -ne $procStartedAt) { ((Get-Date) - $procStartedAt).TotalSeconds } else { 99 }
                    $freshAudit = Get-GameDirectoryAudit -TargetDir $State.GameDir
                    if ($elapsedSec -lt 20 -and $freshAudit.D3D11HookBoundary) {
                        Write-Host ""
                        Write-BoxTop -Title "SILENT POST-D3D11 PLUGIN CRASH DETECTED!" -Width $w -BorderColor $script:C_YELLOW
                        Write-BoxLine -Content ("Exited in $([Math]::Round($elapsedSec, 1))s without Event 1000; xscal.log stopped at D3D11CreateDeviceAndSwapChain.") -Width $w -BorderColor $script:C_YELLOW
                        Write-BoxLine -Content ("$($script:C_YELLOW)[F]$($script:C_RESET) Open Fix / Remediation   $($script:C_GREEN)[Enter]$($script:C_RESET) View Verdict") -Width $w -BorderColor $script:C_YELLOW
                        Write-BoxBottom -Width $w -BorderColor $script:C_YELLOW
                        $choice = [Console]::ReadKey($true).KeyChar.ToString().ToLower()
                        if ($choice -eq "f") { return "Remediate" }
                        return "Verdict"
                    }
                    Write-Host ("  $($script:C_YELLOW)[$((Get-Date).ToString('HH:mm:ss'))] No Event ID 1000 recorded.$($script:C_RESET)")
                    $seenRunning = $false
                }
            }

            if (-not $seenRunning) {
                Write-Host -NoNewline ("`r  $($script:C_GRAY)[$spinChar] Waiting for $ProcessName to launch... (ESC/Q to cancel)$($script:C_RESET)   ")
            }
        }
        Start-Sleep -Milliseconds 150
    }
}

function Write-PlainScanSummary {
    param([PSCustomObject]$State)
    Write-Output "=== OwlManager76 D3D11 Crash Guard (Non-Interactive Summary) ==="
    Write-Output ("Target     : {0} | Admin: {1}" -f $State.ProcessName, $State.IsAdmin)
    Write-Output ("Game Dir   : {0}" -f $State.GameDir)
    Write-Output ("Verdict    : [{0}] {1}" -f $State.Verdict.Severity, $State.Verdict.Headline)
    Write-Output ("Mechanism  : {0}" -f $State.Verdict.Mechanism)
    Write-Output ("Overlays   : {0} | Proxies: {1} | Active Plugins: {2} | Event 1000: {3}" -f @($State.Overlays).Count, @($State.DirAudit.ProxyDlls).Count, @($State.DirAudit.PluginFiles).Count, @($State.Events.AppCrashes).Count)
    foreach ($e in @($State.Verdict.Evidence)) { Write-Output ("  - {0}" -f $e) }
    foreach ($a in @($State.Verdict.Actions))  { Write-Output ("  -> {0}" -f $a) }
}

function Start-InteractiveTui {
    param([PSCustomObject]$InitialState)

    $state            = $InitialState
    $activeTab        = 1
    $statusNote       = ""
    $lastRemediateLog = @()
    $running          = $true

    try { [Console]::CursorVisible = $false } catch {}
    try {
        while ($running) {
            Render-HeaderAndTabs -ActiveTab $activeTab -GameDir $state.GameDir -LastScan $state.LastScan

            switch ($activeTab) {
                1 { Render-TabVerdict -State $state }
                2 { Render-TabOverlays -State $state }
                3 { Render-TabDirectoryAndXScal -State $state }
                4 { Render-TabEventLogs -State $state }
                6 { Render-TabAuditLog }
                7 { Render-TabRemediate -State $state -LastActionLog $lastRemediateLog }
            }

            if (-not [string]::IsNullOrWhiteSpace($statusNote)) {
                Write-Host ("  $($script:C_GREEN)>> $statusNote$($script:C_RESET)")
                $statusNote = ""
            }

            Render-Footer

            $key = [Console]::ReadKey($true)
            $ch  = $key.KeyChar.ToString().ToLower()

            if ($activeTab -eq 7 -and $ch -in @("a", "b", "c", "d", "x", "w", "u")) {
                $lastRemediateLog = @(Invoke-RemediationMenuAction -ActionKey $ch -State $state)
                $state = Invoke-FullScan -TargetDir $state.GameDir
                $statusNote = "Remediation [$($ch.ToUpper())] completed and environment rescanned."
                continue
            }

            switch ($ch) {
                "1" { $activeTab = 1 }
                "2" { $activeTab = 2 }
                "3" { $activeTab = 3 }
                "4" { $activeTab = 4 }
                "5" {
                    $watchResult = Invoke-LiveWatchMode -State $state
                    $state = Invoke-FullScan -TargetDir $state.GameDir
                    if ($watchResult -eq "Remediate") {
                        $activeTab  = 7
                        $statusNote = "Crash captured! Select a remediation action below."
                    } elseif ($watchResult -eq "Verdict") {
                        $activeTab  = 1
                        $statusNote = "Live crash captured and correlated."
                    } else {
                        $activeTab  = 1
                        $statusNote = "Returned from Live Watch Mode."
                    }
                }
                "6" { $activeTab = 6 }
                "7" { $activeTab = 7 }
                "f" { $activeTab = 7 }
                "v" {
                    $script:ShowDebugTrace = -not $script:ShowDebugTrace
                    $statusNote = "Verbose DEBUG trace: $(if ($script:ShowDebugTrace) { 'ENABLED' } else { 'DISABLED' })."
                }
                "r" {
                    $state = Invoke-FullScan -TargetDir $state.GameDir
                    $statusNote = "Rescan complete at $(Get-Date -Format 'HH:mm:ss')."
                }
                "p" {
                    try { [Console]::CursorVisible = $true } catch {}
                    Write-Host ""
                    $newPath = Read-Host "  Enter game installation folder path (blank to cancel)"
                    try { [Console]::CursorVisible = $false } catch {}
                    if (-not [string]::IsNullOrWhiteSpace($newPath)) {
                        $trimmed = $newPath.Trim('"').Trim()
                        if (Test-Path -LiteralPath $trimmed -PathType Leaf) { $trimmed = Split-Path -Path $trimmed -Parent }
                        if (Test-Path -LiteralPath $trimmed -PathType Container) {
                            $state = Invoke-FullScan -TargetDir $trimmed
                            $statusNote = "Updated game directory and rescanned."
                        } else {
                            $statusNote = "Path not found: $trimmed"
                        }
                    }
                }
                "e" {
                    try {
                        $outPath = Export-DiagnosticReport -State $state
                        $statusNote = "Report exported to: $outPath"
                    } catch {
                        Add-AuditTrace -Level "ERROR" -Component "Exporter" -Message "Export failed: $($_.Exception.Message)"
                        $statusNote = "Export failed: $($_.Exception.Message)"
                    }
                }
                "q" { $running = $false }
                default {
                    if ($key.Key -eq "RightArrow") {
                        $activeTab = switch ($activeTab) { 1 { 2 } 2 { 3 } 3 { 4 } 4 { 6 } 6 { 7 } default { 1 } }
                    } elseif ($key.Key -eq "LeftArrow") {
                        $activeTab = switch ($activeTab) { 1 { 7 } 7 { 6 } 6 { 4 } 4 { 3 } 3 { 2 } default { 1 } }
                    } elseif ($key.Key -eq "Escape") {
                        $running = $false
                    }
                }
            }
        }
    } finally {
        try { [Console]::CursorVisible = $true } catch {}
    }
}

# ==============================================================================
# 8. MAIN ENTRYPOINT DISPATCHER
# ==============================================================================

function Invoke-MainDispatcher {
    try {
        $effectiveAction = $Action
        if ($effectiveAction -eq "TUI" -and (-not (Test-InteractiveConsole))) {
            $effectiveAction = "Scan"
        }

        if ($effectiveAction -eq "WatchStream") {
            $dir = Find-GameDirectory -ExplicitPath $GamePath
            Invoke-WatchStream -GameDir $dir -TimeoutSeconds $WatchTimeoutSeconds
            return
        }

        $state = Invoke-FullScan -TargetDir $GamePath

        switch ($effectiveAction) {
            "TUI" {
                Start-InteractiveTui -InitialState $state
                return
            }
            "Scan" {
                if ($script:JsonModeActive) {
                    Write-JsonEnvelope -ActionName "Scan" -Ok $true -Data $state
                } else {
                    Write-PlainScanSummary -State $state
                }
                return
            }
            "KillOverlays" {
                $res = Invoke-ForceDisableOverlays -Overlays $state.Overlays -DisablePersistentServices:$DisableServices -DisablePersistentRegHooks:$DisableRegHooks -DisablePersistentScheduledTasks:$DisableScheduledTasks -PreviewOnly:$DryRun
                if ($script:JsonModeActive) {
                    Write-JsonEnvelope -ActionName "KillOverlays" -Ok $true -Data $res
                } else {
                    $res.Messages | ForEach-Object { Write-Output $_ }
                }
                return
            }
            "SuppressAmdOverlay" {
                $res = Invoke-SuppressAmdOverlay -PreviewOnly:$DryRun
                if ($script:JsonModeActive) {
                    Write-JsonEnvelope -ActionName "SuppressAmdOverlay" -Ok $true -Data $res
                } else {
                    $res.Messages | ForEach-Object { Write-Output $_ }
                }
                return
            }
            "QuarantineProxies" {
                $res = Invoke-QuarantineProxyDlls -GameDir $state.GameDir -ProxyDlls $state.DirAudit.ProxyDlls -PreviewOnly:$DryRun
                if ($script:JsonModeActive) {
                    Write-JsonEnvelope -ActionName "QuarantineProxies" -Ok $true -Data $res
                } else {
                    $res.Messages | ForEach-Object { Write-Output $_ }
                }
                return
            }
            "QuarantinePlugins" {
                $tPlug = if (-not [string]::IsNullOrWhiteSpace($TargetPlugin)) { $TargetPlugin } else { $state.Verdict.FaultingPluginName }
                $res = Invoke-PluginQuarantine -GameDir $state.GameDir -PluginFiles $state.DirAudit.PluginFiles -Mode $PluginMode -TargetPluginName $tPlug -PreviewOnly:$DryRun
                if ($script:JsonModeActive) {
                    Write-JsonEnvelope -ActionName "QuarantinePlugins" -Ok $true -Data $res
                } else {
                    $res.Messages | ForEach-Object { Write-Output $_ }
                }
                return
            }
            "DisableXScalPriority" {
                $res = Disable-XScalPriorityConfig -XScalIniPath $state.DirAudit.XScalIniPath -PreviewOnly:$DryRun
                if ($script:JsonModeActive) {
                    Write-JsonEnvelope -ActionName "DisableXScalPriority" -Ok $true -Data $res
                } else {
                    $res.Messages | ForEach-Object { Write-Output $_ }
                }
                return
            }
            "EnableWerDumps" {
                $res = Enable-WerLocalDumpsForProcess -TargetExe $ProcessName -PreviewOnly:$DryRun
                if ($script:JsonModeActive) {
                    Write-JsonEnvelope -ActionName "EnableWerDumps" -Ok $true -Data $res
                } else {
                    $res.Messages | ForEach-Object { Write-Output $_ }
                }
                return
            }
            "RestoreAll" {
                $res = Invoke-RestoreAllRemediation -GameDir $state.GameDir -XScalIniPath $state.DirAudit.XScalIniPath -PreviewOnly:$DryRun
                if ($script:JsonModeActive) {
                    Write-JsonEnvelope -ActionName "RestoreAll" -Ok $true -Data $res
                } else {
                    $res.Messages | ForEach-Object { Write-Output $_ }
                }
                return
            }
            "ExportReport" {
                $path = Export-DiagnosticReport -State $state -TargetOutputPath $OutputPath
                if ($script:JsonModeActive) {
                    Write-JsonEnvelope -ActionName "ExportReport" -Ok $true -Data ([PSCustomObject]@{ outputPath = $path })
                } else {
                    Write-Output "Report exported to: $path"
                }
                return
            }
        }
    } catch {
        Add-AuditTrace -Level "ERROR" -Component "Main" -Message $_.Exception.Message
        if ($script:JsonModeActive) {
            Write-JsonEnvelope -ActionName $Action -Ok $false -ErrorMessage $_.Exception.Message
            exit 1
        }
        throw
    }
}

# Auto-run only when executed directly (never when dot-sourced or when -AsLibrary is passed)
if (-not $AsLibrary -and $MyInvocation.InvocationName -ne ".") {
    Invoke-MainDispatcher
}
