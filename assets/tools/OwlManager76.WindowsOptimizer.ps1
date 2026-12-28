#Requires -Version 5.1
<#
.SYNOPSIS
    OwlManager76 Windows Optimizer diagnostic & safe remediation engine.
.DESCRIPTION
    Single self-contained PowerShell 5.1/7 engine providing read-only hardware, BIOS,
    RAM/XMP, Resizable BAR, thermal/throttling, outdated driver, PnP error, disk/TRIM,
    and biggest-directory audits, plus preview-first reversible performance and
    StartAllBack-like shell tweaks, safe NTFS TRIM, and safe space reclaim.
#>
[CmdletBinding()]
param(
    [ValidateSet('Scan','ScanDirs','ApplyTweaks','TrimDisks','ReclaimSpace','SetEncryptedDns','RestoreAll','RestartExplorer')]
    [string]$Action = 'Scan',
    [string[]]$TweakIds = @(),
    [string]$ScanPath = '',
    [int]$TopDirs = 15,
    [string[]]$ReclaimIds = @(),
    [string[]]$DriveLetters = @(),
    [ValidateSet('Cloudflare','AdGuard','Quad9','Google','DHCP')]
    [string]$DnsProvider = 'Cloudflare',
    [ValidateSet('Current','All')]
    [string]$DnsScope = 'Current',
    [string]$RollbackStatePath = '',
    [switch]$DryRun,
    [switch]$Json,
    [string]$JsonOutputPath = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$WarningPreference = 'SilentlyContinue'
$InformationPreference = 'SilentlyContinue'

$script:SchemaVersion = '1.0.0'
$script:AuditTrace = New-Object System.Collections.Generic.List[object]

function Add-Audit {
    param([string]$Level, [string]$Step, [string]$Detail)
    $script:AuditTrace.Add([ordered]@{
        tsUtc  = (Get-Date).ToUniversalTime().ToString('o')
        level  = $Level
        step   = $Step
        detail = $Detail
    }) | Out-Null
}

function Test-IsAdmin {
    try {
        $id = [Security.Principal.WindowsIdentity]::GetCurrent()
        $p = New-Object Security.Principal.WindowsPrincipal($id)
        return [bool]$p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    } catch {
        return $false
    }
}

$script:IsAdmin = Test-IsAdmin

function Resolve-RollbackPath {
    if ($RollbackStatePath -and $RollbackStatePath.Trim()) {
        return $RollbackStatePath.Trim()
    }
    $localApp = $env:LOCALAPPDATA
    if (-not $localApp) { $localApp = [Environment]::GetFolderPath('LocalApplicationData') }
    return (Join-Path (Join-Path $localApp 'OwlManager76') 'win_optimizer_rollback.json')
}

function Read-RollbackEntries {
    $path = Resolve-RollbackPath
    if (-not (Test-Path -LiteralPath $path)) {
        return @()
    }
    try {
        $raw = Get-Content -LiteralPath $path -Raw -Encoding UTF8 -ErrorAction Stop
        if (-not $raw -or -not $raw.Trim()) { return @() }
        $parsed = $raw | ConvertFrom-Json
        if ($parsed -is [System.Array]) { return @($parsed) }
        return @($parsed)
    } catch {
        Add-Audit 'WARN' 'rollback_read' $_.Exception.Message
        return @()
    }
}

function Write-RollbackEntries {
    param([object[]]$Entries)
    $path = Resolve-RollbackPath
    $dir = Split-Path -Parent $path
    if ($dir -and -not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
    $jsonText = ConvertTo-Json -InputObject @($Entries) -Depth 8
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($path, $jsonText, $utf8NoBom)
}

function Emit-Envelope {
    param(
        [bool]$Ok,
        $Data,
        [string]$ErrMsg = ''
    )
    $env = [ordered]@{
        schemaVersion = $script:SchemaVersion
        ok            = $Ok
        error         = $ErrMsg
        isAdmin       = $script:IsAdmin
        action        = $Action
        dryRun        = [bool]$DryRun
        timestampUtc  = (Get-Date).ToUniversalTime().ToString('o')
        data          = $Data
        auditTrace    = @($script:AuditTrace.ToArray())
    }
    $payload = ConvertTo-Json -InputObject $env -Depth 10 -Compress
    if ($JsonOutputPath -and $JsonOutputPath.Trim()) {
        $outDir = Split-Path -Parent $JsonOutputPath
        if ($outDir -and -not (Test-Path -LiteralPath $outDir)) {
            New-Item -ItemType Directory -Path $outDir -Force | Out-Null
        }
        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllText($JsonOutputPath, $payload, $utf8NoBom)
    }
    if ($Json) {
        [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
        [Console]::Out.WriteLine($payload)
    } else {
        Write-Output $payload
    }
}

function Get-RegValueState {
    param([string]$Path, [string]$Name)
    $existsKey = Test-Path -LiteralPath $Path
    if (-not $existsKey) {
        return [ordered]@{ keyExists = $false; valueExists = $false; value = $null; kind = '' }
    }
    try {
        $item = Get-ItemProperty -LiteralPath $Path -Name $Name -ErrorAction Stop
        $prop = $item.PSObject.Properties[$Name]
        if ($null -eq $prop) {
            return [ordered]@{ keyExists = $true; valueExists = $false; value = $null; kind = '' }
        }
        $regKey = Get-Item -LiteralPath $Path -ErrorAction Stop
        $kind = ''
        try { $kind = [string]$regKey.GetValueKind($Name) } catch { $kind = '' }
        return [ordered]@{ keyExists = $true; valueExists = $true; value = $prop.Value; kind = $kind }
    } catch {
        return [ordered]@{ keyExists = $true; valueExists = $false; value = $null; kind = '' }
    }
}

function Set-RegValueSafe {
    param([string]$Path, [string]$Name, $Value, [string]$Type = 'DWord')
    if (-not (Test-Path -LiteralPath $Path)) {
        New-Item -Path $Path -Force | Out-Null
    }
    if ($Name -eq '(Default)') {
        Set-Item -LiteralPath $Path -Value $Value | Out-Null
    } else {
        New-ItemProperty -LiteralPath $Path -Name $Name -Value $Value -PropertyType $Type -Force | Out-Null
    }
}

function Get-DefaultKeyState {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        return [ordered]@{ keyExists = $false; valueExists = $false; value = $null; kind = 'String' }
    }
    try {
        $k = Get-Item -LiteralPath $Path -ErrorAction Stop
        $val = $k.GetValue('')
        return [ordered]@{ keyExists = $true; valueExists = ($null -ne $val); value = $val; kind = 'String' }
    } catch {
        return [ordered]@{ keyExists = $true; valueExists = $false; value = $null; kind = 'String' }
    }
}

function Get-ActivePowerPlan {
    $guid = ''
    $name = ''
    try {
        $line = (powercfg.exe /getactivescheme 2>$null | Out-String).Trim()
        if ($line -match '([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\s*\((.+)\)') {
            $guid = $Matches[1].ToLowerInvariant()
            $name = $Matches[2].Trim()
        }
    } catch {
        Add-Audit 'WARN' 'power_plan' $_.Exception.Message
    }
    $plRunning = $false
    try {
        $plRunning = [bool](Get-Process -Name 'ProcessLasso' -ErrorAction SilentlyContinue)
    } catch {}
    $hasBitsum = ($name -match 'Bitsum')
    return [ordered]@{
        guid                = $guid
        name                = $name
        processLassoRunning = $plRunning
        isBitsumPlan        = [bool]$hasBitsum
    }
}

function Get-OsInfo {
    try {
        $os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop
        return [ordered]@{
            caption     = [string]$os.Caption
            version     = [string]$os.Version
            buildNumber = [string]$os.BuildNumber
        }
    } catch {
        Add-Audit 'WARN' 'os_info' $_.Exception.Message
        return [ordered]@{ caption = ''; version = ''; buildNumber = '' }
    }
}

function Get-BiosAndBoard {
    $biosVer = ''
    $biosMfr = ''
    $biosDateIso = ''
    $ageDays = -1
    $smbiosVer = ''
    try {
        $bios = Get-CimInstance -ClassName Win32_BIOS -ErrorAction Stop
        $biosMfr = [string]$bios.Manufacturer
        $biosVer = [string]$bios.SMBIOSBIOSVersion
        $smbiosVer = [string]$bios.Version
        if ($bios.ReleaseDate) {
            $dt = [datetime]$bios.ReleaseDate
            $biosDateIso = $dt.ToString('yyyy-MM-dd')
            $ageDays = [int][Math]::Max(0, ((Get-Date) - $dt).TotalDays)
        }
    } catch {
        Add-Audit 'WARN' 'bios' $_.Exception.Message
    }

    $boardVendor = ''
    $boardModel = ''
    $boardVer = ''
    try {
        $bb = Get-CimInstance -ClassName Win32_BaseBoard -ErrorAction Stop
        $boardVendor = [string]$bb.Manufacturer
        $boardModel = [string]$bb.Product
        $boardVer = [string]$bb.Version
    } catch {
        Add-Audit 'WARN' 'baseboard' $_.Exception.Message
    }

    $sysVendor = ''
    $sysModel = ''
    try {
        $cs = Get-CimInstance -ClassName Win32_ComputerSystem -ErrorAction Stop
        $sysVendor = [string]$cs.Manufacturer
        $sysModel = [string]$cs.Model
    } catch {}

    return [ordered]@{
        biosManufacturer = $biosMfr
        biosVersion      = $biosVer
        smbiosVersion    = $smbiosVer
        releaseDate      = $biosDateIso
        ageDays          = $ageDays
        boardVendor      = $boardVendor
        boardModel       = $boardModel
        boardVersion     = $boardVer
        systemVendor     = $sysVendor
        systemModel      = $sysModel
    }
}

function Get-RamInfo {
    $sticks = New-Object System.Collections.Generic.List[object]
    try {
        $raw = @(Get-CimInstance -ClassName Win32_PhysicalMemory -ErrorAction Stop)
        foreach ($m in $raw) {
            $capBytes = [int64]0
            if ($m.Capacity) { $capBytes = [int64]$m.Capacity }
            $speed = 0
            if ($m.Speed) { $speed = [int]$m.Speed }
            $cfgSpeed = 0
            if ($m.ConfiguredClockSpeed) { $cfgSpeed = [int]$m.ConfiguredClockSpeed }
            $memType = 0
            if ($m.SMBIOSMemoryType) { $memType = [int]$m.SMBIOSMemoryType }
            $sticks.Add([ordered]@{
                slot                 = ([string]$m.DeviceLocator).Trim()
                manufacturer         = ([string]$m.Manufacturer).Trim()
                partNumber           = ([string]$m.PartNumber).Trim()
                capacityGb           = [Math]::Round($capBytes / 1GB, 2)
                speedMhz             = $speed
                configuredClockMhz   = $cfgSpeed
                smbiosMemoryType     = $memType
            }) | Out-Null
        }
    } catch {
        Add-Audit 'WARN' 'ram' $_.Exception.Message
    }
    return @($sticks.ToArray())
}

function Get-RebarInfo {
    $gpus = New-Object System.Collections.Generic.List[string]
    try {
        $vcs = @(Get-CimInstance -ClassName Win32_VideoController -ErrorAction SilentlyContinue)
        foreach ($v in $vcs) {
            if ($v.Name) { $gpus.Add([string]$v.Name) | Out-Null }
        }
    } catch {}

    $status = 'Unknown'
    $detail = 'Could not determine BAR1/VRAM window size without GPU tool support.'
    $barMb = 0

    # Method 1: nvidia-smi -q BAR1 Memory Usage (Total >= 1024 MiB indicates ReBAR Enabled)
    $smi = Get-Command 'nvidia-smi.exe' -ErrorAction SilentlyContinue
    if ($null -eq $smi) { $smi = Get-Command 'nvidia-smi' -ErrorAction SilentlyContinue }
    if ($null -ne $smi) {
        try {
            $qOut = (& $smi.Source -q 2>$null | Out-String)
            if ($qOut -match 'BAR1 Memory Usage[\s\S]{0,160}?Total\s*:\s*(\d+)\s*MiB') {
                $barMb = [int]$Matches[1]
                if ($barMb -ge 1024) {
                    $status = 'Enabled'
                    $detail = "NVIDIA BAR1 total is $barMb MiB (>= 1024 MiB confirms Resizable BAR is active)."
                } elseif ($barMb -gt 0) {
                    $status = 'Disabled'
                    $detail = "NVIDIA BAR1 total is $barMb MiB (capped at 256 MiB window — Resizable BAR appears OFF)."
                }
            }
        } catch {
            Add-Audit 'WARN' 'rebar_nvidia' $_.Exception.Message
        }
    }

    # Method 2: Check PCI allocated memory resources (non-NVIDIA fallback)
    if ($status -eq 'Unknown') {
        try {
            $allocs = @(Get-CimInstance -ClassName Win32_PnPAllocatedResource -ErrorAction SilentlyContinue |
                Where-Object { $_.Dependent -match 'VEN_10DE|VEN_1002|VEN_8086' -and $_.Antecedent -match 'Win32_DeviceMemoryAddress' })
            $maxRangeMb = 0
            foreach ($a in $allocs) {
                $ant = [string]$a.Antecedent
                if ($ant -match 'StartingAddress\s*=\s*"?(\d+)"?') {
                    $startAddr = [int64]$Matches[1]
                    $memObj = Get-CimInstance -ClassName Win32_DeviceMemoryAddress -Filter "StartingAddress=$startAddr" -ErrorAction SilentlyContinue | Select-Object -First 1
                    if ($memObj -and $memObj.EndingAddress -gt $memObj.StartingAddress) {
                        $sizeMb = [int][Math]::Round((($memObj.EndingAddress - $memObj.StartingAddress) + 1) / 1MB)
                        if ($sizeMb -gt $maxRangeMb) { $maxRangeMb = $sizeMb }
                    }
                }
            }
            if ($maxRangeMb -ge 1024) {
                $status = 'Enabled'
                $barMb = $maxRangeMb
                $detail = "Largest GPU PCI memory range is $maxRangeMb MiB (Resizable BAR / SAM active)."
            } elseif ($maxRangeMb -ge 256) {
                $status = 'Disabled'
                $barMb = $maxRangeMb
                $detail = "Largest GPU PCI memory range is $maxRangeMb MiB (classic 256 MiB BAR window)."
            }
        } catch {
            Add-Audit 'WARN' 'rebar_pci' $_.Exception.Message
        }
    }

    return [ordered]@{
        status = $status
        barMb  = $barMb
        gpus   = @($gpus.ToArray())
        detail = $detail
    }
}

function Get-ThermalAndThrottleInfo {
    $cpuName = ''
    $cpuCurMhz = 0
    $cpuMaxMhz = 0
    $cpuLoad = 0
    try {
        $cpu = Get-CimInstance -ClassName Win32_Processor -ErrorAction Stop | Select-Object -First 1
        if ($cpu) {
            $cpuName = ([string]$cpu.Name).Trim()
            if ($cpu.CurrentClockSpeed) { $cpuCurMhz = [int]$cpu.CurrentClockSpeed }
            if ($cpu.MaxClockSpeed) { $cpuMaxMhz = [int]$cpu.MaxClockSpeed }
            if ($null -ne $cpu.LoadPercentage) { $cpuLoad = [int]$cpu.LoadPercentage }
        }
    } catch {
        Add-Audit 'WARN' 'cpu' $_.Exception.Message
    }

    $gpus = New-Object System.Collections.Generic.List[object]
    $smi = Get-Command 'nvidia-smi.exe' -ErrorAction SilentlyContinue
    if ($null -eq $smi) { $smi = Get-Command 'nvidia-smi' -ErrorAction SilentlyContinue }
    if ($null -ne $smi) {
        try {
            $lines = @(& $smi.Source --query-gpu=name,temperature.gpu,clocks.current.graphics,clocks.max.graphics,power.draw,clocks_throttle_reasons.active --format=csv,noheader,nounits 2>$null)
            foreach ($ln in $lines) {
                $txt = ([string]$ln).Trim()
                if (-not $txt) { continue }
                $parts = $txt -split ','
                if ($parts.Count -ge 6) {
                    $tempVal = 0
                    [int]::TryParse($parts[1].Trim(), [ref]$tempVal) | Out-Null
                    $clkCur = 0
                    [int]::TryParse($parts[2].Trim(), [ref]$clkCur) | Out-Null
                    $clkMax = 0
                    [int]::TryParse($parts[3].Trim(), [ref]$clkMax) | Out-Null
                    $pwr = 0.0
                    [double]::TryParse($parts[4].Trim(), [System.Globalization.NumberStyles]::Float, [System.Globalization.CultureInfo]::InvariantCulture, [ref]$pwr) | Out-Null
                    $reasonHex = $parts[5].Trim()
                    $throttleFlags = New-Object System.Collections.Generic.List[string]
                    try {
                        $mask = [Convert]::ToInt64($reasonHex, 16)
                        if ($mask -band 0x004) { $throttleFlags.Add('SW Power Cap') | Out-Null }
                        if ($mask -band 0x008) { $throttleFlags.Add('HW Slowdown') | Out-Null }
                        if ($mask -band 0x020) { $throttleFlags.Add('SW Thermal Slowdown') | Out-Null }
                        if ($mask -band 0x040) { $throttleFlags.Add('HW Thermal Slowdown') | Out-Null }
                        if ($mask -band 0x080) { $throttleFlags.Add('HW Power Brake') | Out-Null }
                    } catch {}
                    $gpus.Add([ordered]@{
                        name            = $parts[0].Trim()
                        tempC           = $tempVal
                        clockCurrentMhz = $clkCur
                        clockMaxMhz     = $clkMax
                        powerWatts      = [Math]::Round($pwr, 1)
                        throttleHex     = $reasonHex
                        throttleReasons = @($throttleFlags.ToArray())
                    }) | Out-Null
                }
            }
        } catch {
            Add-Audit 'WARN' 'gpu_sensors' $_.Exception.Message
        }
    }

    $zones = New-Object System.Collections.Generic.List[object]
    try {
        $tzs = @(Get-CimInstance -ClassName Win32_PerfFormattedData_Counters_ThermalZoneInformation -ErrorAction Stop)
        foreach ($z in $tzs) {
            if ($z.Temperature -and [int]$z.Temperature -gt 200) {
                $c = [Math]::Round(([double]$z.Temperature) - 273.15, 1)
                $zones.Add([ordered]@{ name = [string]$z.Name; tempC = $c }) | Out-Null
            }
        }
    } catch {
        try {
            $mtz = @(Get-CimInstance -Namespace 'root/WMI' -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop)
            foreach ($z in $mtz) {
                if ($z.CurrentTemperature -and [double]$z.CurrentTemperature -gt 2000) {
                    $c = [Math]::Round(([double]$z.CurrentTemperature / 10.0) - 273.15, 1)
                    $zones.Add([ordered]@{ name = [string]$z.InstanceName; tempC = $c }) | Out-Null
                }
            }
        } catch {}
    }

    $ev37Count = 0
    $ev37Latest = ''
    try {
        $since = (Get-Date).AddDays(-7)
        $evs = @(Get-WinEvent -FilterHashtable @{
            LogName      = 'System'
            ProviderName = 'Microsoft-Windows-Kernel-Processor-Power'
            Id           = 37
            StartTime    = $since
        } -MaxEvents 50 -ErrorAction Stop)
        $ev37Count = $evs.Count
        if ($evs.Count -gt 0) {
            $ev37Latest = $evs[0].TimeCreated.ToUniversalTime().ToString('o')
        }
    } catch {}

    $disks = New-Object System.Collections.Generic.List[object]
    try {
        $pds = @(Get-PhysicalDisk -ErrorAction Stop)
        foreach ($pd in $pds) {
            $tempC = $null
            $wear = $null
            $readErr = $null
            try {
                $rel = Get-StorageReliabilityCounter -PhysicalDisk $pd -ErrorAction Stop
                if ($null -ne $rel.Temperature -and [int]$rel.Temperature -gt 0) { $tempC = [int]$rel.Temperature }
                if ($null -ne $rel.Wear) { $wear = [int]$rel.Wear }
                if ($null -ne $rel.ReadErrorsTotal) { $readErr = [int64]$rel.ReadErrorsTotal }
            } catch {}
            $disks.Add([ordered]@{
                friendlyName    = [string]$pd.FriendlyName
                mediaType       = [string]$pd.MediaType
                healthStatus    = [string]$pd.HealthStatus
                temperatureC    = $tempC
                wearPercent     = $wear
                readErrorsTotal = $readErr
            }) | Out-Null
        }
    } catch {
        Add-Audit 'WARN' 'disk_temps' $_.Exception.Message
    }

    return [ordered]@{
        cpuName                 = $cpuName
        cpuCurrentMhz           = $cpuCurMhz
        cpuMaxMhz               = $cpuMaxMhz
        cpuLoadPercent          = $cpuLoad
        gpus                    = @($gpus.ToArray())
        thermalZones            = @($zones.ToArray())
        cpuThrottleEvents7d     = $ev37Count
        cpuThrottleLatestUtc    = $ev37Latest
        disks                   = @($disks.ToArray())
    }
}

function Get-DriversAndDeviceErrors {
    $wantedClasses = @('Display', 'Net', 'MEDIA', 'SCSIAdapter', 'DiskDrive', 'System', 'Bluetooth', 'USB')
    $oldDrivers = New-Object System.Collections.Generic.List[object]
    $old2 = 0
    $old4 = 0
    $now = Get-Date
    try {
        $drvs = @(Get-CimInstance -ClassName Win32_PnPSignedDriver -ErrorAction Stop |
            Where-Object { $_.DeviceName -and $_.DriverDate -and ($wantedClasses -contains [string]$_.DeviceClass) })
        foreach ($d in $drvs) {
            try {
                $dt = [datetime]$d.DriverDate
                $ageDays = [int][Math]::Max(0, ($now - $dt).TotalDays)
                if ($ageDays -ge 730) {
                    $old2++
                    if ($ageDays -ge 1460) { $old4++ }
                    $oldDrivers.Add([ordered]@{
                        deviceName   = [string]$d.DeviceName
                        deviceClass  = [string]$d.DeviceClass
                        provider     = [string]$d.DriverProviderName
                        version      = [string]$d.DriverVersion
                        driverDate   = $dt.ToString('yyyy-MM-dd')
                        ageDays      = $ageDays
                    }) | Out-Null
                }
            } catch {}
        }
    } catch {
        Add-Audit 'WARN' 'drivers' $_.Exception.Message
    }
    $sortedOld = @($oldDrivers.ToArray() | Sort-Object -Property @{ Expression = { $_.ageDays }; Descending = $true } | Select-Object -First 30)

    $devErrors = New-Object System.Collections.Generic.List[object]
    try {
        $ents = @(Get-CimInstance -ClassName Win32_PnPEntity -Filter 'ConfigManagerErrorCode <> 0' -ErrorAction Stop)
        foreach ($e in $ents) {
            $devErrors.Add([ordered]@{
                name      = [string]$e.Name
                pnpClass  = [string]$e.PNPClass
                status    = [string]$e.Status
                errorCode = [int]$e.ConfigManagerErrorCode
            }) | Out-Null
        }
    } catch {
        Add-Audit 'WARN' 'pnp_errors' $_.Exception.Message
    }

    return [ordered]@{
        outdatedDrivers = $sortedOld
        old2YrCount     = $old2
        old4YrCount     = $old4
        deviceErrors    = @($devErrors.ToArray())
    }
}

function Get-ActiveEspDriveLetter {
    # Detect active Windows ESP via mountvol (e.g. K:\ on VICTUS) so TrimDisks never touches it.
    $letters = New-Object System.Collections.Generic.HashSet[string]([StringComparer]::OrdinalIgnoreCase)
    try {
        $out = (& mountvol.exe 2>$null | Out-String)
        $blocks = $out -split "(\r?\n){2,}"
        foreach ($b in $blocks) {
            if ($b -match 'EFI System Partition' -or $b -match 'The EFI System Partition') {
                if ($b -match '([A-Z]):\\') {
                    [void]$letters.Add($Matches[1].ToUpperInvariant())
                }
            }
        }
    } catch {}
    return $letters
}

function Get-DiskVolumesInfo {
    $espGpt = '{c12a7328-f81f-11d2-ba4b-00a0c93ec93b}'
    $espLetters = Get-ActiveEspDriveLetter
    $partMap = @{}
    try {
        $parts = @(Get-Partition -ErrorAction SilentlyContinue)
        foreach ($p in $parts) {
            if ($p.DriveLetter) {
                $dl = ([string]$p.DriveLetter).Trim().ToUpperInvariant()
                $partMap[$dl] = $p
            }
        }
    } catch {}

    $vols = New-Object System.Collections.Generic.List[object]
    try {
        $rawVols = @(Get-Volume -ErrorAction Stop | Sort-Object -Property DriveLetter)
        foreach ($v in $rawVols) {
            $dl = ''
            if ($v.DriveLetter) { $dl = ([string]$v.DriveLetter).Trim().ToUpperInvariant() }
            $fs = [string]$v.FileSystem
            $dt = [string]$v.DriveType
            $label = [string]$v.FileSystemLabel
            $sizeGb = 0.0
            $freeGb = 0.0
            if ($v.Size) { $sizeGb = [Math]::Round([double]$v.Size / 1GB, 1) }
            if ($v.SizeRemaining) { $freeGb = [Math]::Round([double]$v.SizeRemaining / 1GB, 1) }

            $trimSafe = $true
            $protectReason = ''
            if (-not $dl) {
                $trimSafe = $false
                $protectReason = 'No drive letter (system/hidden/Linux partition)'
            } elseif ($espLetters.Contains($dl)) {
                $trimSafe = $false
                $protectReason = 'Protected: Active Windows EFI System Partition (mountvol)'
            } elseif ($partMap.ContainsKey($dl)) {
                $p = $partMap[$dl]
                $gpt = ([string]$p.GptType).ToLowerInvariant()
                $ptype = [string]$p.Type
                if ($gpt -eq $espGpt -or $ptype -eq 'System') {
                    $trimSafe = $false
                    $protectReason = 'Protected: EFI / System partition'
                } elseif ($ptype -eq 'Recovery') {
                    $trimSafe = $false
                    $protectReason = 'Protected: Recovery partition'
                } elseif ($ptype -eq 'Unknown' -or $gpt -eq '{0fc63daf-8483-4772-8e79-3d69d8477de4}') {
                    $trimSafe = $false
                    $protectReason = 'Protected: Unknown / Linux filesystem partition'
                }
            }
            if ($trimSafe -and $dt -ne 'Fixed') {
                $trimSafe = $false
                $protectReason = "Skipped: DriveType is $dt (not Fixed)"
            }
            if ($trimSafe -and $fs -ne 'NTFS') {
                $trimSafe = $false
                $protectReason = "Skipped: FileSystem is '$fs' (only NTFS volumes are trimmed)"
            }
            if (-not $dl -and $fs -eq '' -and $sizeGb -lt 0.1) {
                continue
            }
            $vols.Add([ordered]@{
                driveLetter     = $dl
                label           = $label
                fileSystem      = $fs
                driveType       = $dt
                sizeGb          = $sizeGb
                freeGb          = $freeGb
                healthStatus    = [string]$v.HealthStatus
                trimSafe        = $trimSafe
                protectedReason = $protectReason
            }) | Out-Null
        }
    } catch {
        Add-Audit 'WARN' 'volumes' $_.Exception.Message
    }

    $trimEnabled = $null
    try {
        $q = (& fsutil.exe behavior query DisableDeleteNotify 2>$null | Out-String)
        if ($q -match 'DisableDeleteNotify\s*=\s*(\d)') {
            $trimEnabled = ($Matches[1] -eq '0')
        }
    } catch {}

    return [ordered]@{
        volumes     = @($vols.ToArray())
        trimEnabled = $trimEnabled
    }
}

function Get-FolderSizeBytes {
    param([string]$Path, [int]$MaxDepth = 6)
    if (-not (Test-Path -LiteralPath $Path)) { return [int64]0 }
    $total = [int64]0
    $stack = New-Object System.Collections.Generic.Stack[object]
    $stack.Push(@{ path = $Path; depth = 0 })
    while ($stack.Count -gt 0) {
        $cur = $stack.Pop()
        $cp = [string]$cur.path
        $cd = [int]$cur.depth
        try {
            $items = [System.IO.Directory]::EnumerateFileSystemEntries($cp)
            foreach ($entry in $items) {
                try {
                    $attr = [System.IO.File]::GetAttributes($entry)
                    if (($attr -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { continue }
                    if (($attr -band [System.IO.FileAttributes]::Directory) -ne 0) {
                        if ($cd -lt $MaxDepth) {
                            $stack.Push(@{ path = $entry; depth = $cd + 1 })
                        }
                    } else {
                        $fi = New-Object System.IO.FileInfo($entry)
                        $total += $fi.Length
                    }
                } catch {}
            }
        } catch {}
    }
    return $total
}

function Get-ReclaimEstimates {
    $tempBytes = Get-FolderSizeBytes -Path $env:TEMP -MaxDepth 5
    $winTempPath = 'C:\Windows\Temp'
    $winTempBytes = [int64]0
    if (Test-Path -LiteralPath $winTempPath) {
        $winTempBytes = Get-FolderSizeBytes -Path $winTempPath -MaxDepth 4
    }
    $wuPath = 'C:\Windows\SoftwareDistribution\Download'
    $wuBytes = [int64]0
    if (Test-Path -LiteralPath $wuPath) {
        $wuBytes = Get-FolderSizeBytes -Path $wuPath -MaxDepth 4
    }
    $hiberBytes = [int64]0
    try {
        $hib = Get-Item -LiteralPath 'C:\hiberfil.sys' -Force -ErrorAction SilentlyContinue
        if ($hib) { $hiberBytes = [int64]$hib.Length }
    } catch {}
    return [ordered]@{
        userTempGb           = [Math]::Round($tempBytes / 1GB, 2)
        windowsTempGb        = [Math]::Round($winTempBytes / 1GB, 2)
        windowsUpdateCacheGb = [Math]::Round($wuBytes / 1GB, 2)
        hiberfilGb           = [Math]::Round($hiberBytes / 1GB, 2)
    }
}

function Get-DnsProviderSpec {
    param([string]$Provider)
    switch ($Provider) {
        'Cloudflare' {
            return [ordered]@{
                name     = 'Cloudflare'
                ipv4     = @('1.1.1.1', '1.0.0.1')
                ipv6     = @('2606:4700:4700::1111', '2606:4700:4700::1001')
                template = 'https://cloudflare-dns.com/dns-query'
            }
        }
        'AdGuard' {
            return [ordered]@{
                name     = 'AdGuard'
                ipv4     = @('94.140.14.14', '94.140.15.15')
                ipv6     = @('2a10:50c0::ad1:ff', '2a10:50c0::ad2:ff')
                template = 'https://dns.adguard-dns.com/dns-query'
            }
        }
        'Quad9' {
            return [ordered]@{
                name     = 'Quad9'
                ipv4     = @('9.9.9.9', '149.112.112.112')
                ipv6     = @('2620:fe::fe', '2620:fe::9')
                template = 'https://dns.quad9.net/dns-query'
            }
        }
        'Google' {
            return [ordered]@{
                name     = 'Google'
                ipv4     = @('8.8.8.8', '8.8.4.4')
                ipv6     = @('2001:4860:4860::8888', '2001:4860:4860::8844')
                template = 'https://dns.google/dns-query'
            }
        }
        default {
            return [ordered]@{
                name     = 'DHCP'
                ipv4     = @()
                ipv6     = @()
                template = ''
            }
        }
    }
}

function Get-DnsEncryptionStatus {
    $adapters = New-Object System.Collections.Generic.List[object]
    $dohMap = @{}
    try {
        $dohList = @(Get-DnsClientDohServerAddress -ErrorAction SilentlyContinue)
        foreach ($d in $dohList) {
            if ($d.ServerAddress) {
                $dohMap[[string]$d.ServerAddress] = [string]$d.DohTemplate
            }
        }
    } catch {}

    $autoDoh = Get-RegValueState -Path 'HKLM:\SYSTEM\CurrentControlSet\Services\Dnscache\Parameters' -Name 'EnableAutoDoh'
    $autoDohEnabled = ($autoDoh.valueExists -and [int]$autoDoh.value -eq 2)

    $primaryIdx = -1
    try {
        $route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
            Sort-Object RouteMetric, InterfaceMetric | Select-Object -First 1
        if ($route) { $primaryIdx = [int]$route.InterfaceIndex }
    } catch {}

    try {
        $up = @(Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Up' -and -not $_.Virtual })
        foreach ($nic in $up) {
            $idx = [int]$nic.ifIndex
            $v4 = @()
            $v6 = @()
            try {
                $s4 = Get-DnsClientServerAddress -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction SilentlyContinue
                if ($s4 -and $s4.ServerAddresses) { $v4 = @($s4.ServerAddresses | ForEach-Object { [string]$_ }) }
            } catch {}
            try {
                $s6 = Get-DnsClientServerAddress -InterfaceIndex $idx -AddressFamily IPv6 -ErrorAction SilentlyContinue
                if ($s6 -and $s6.ServerAddresses) { $v6 = @($s6.ServerAddresses | ForEach-Object { [string]$_ }) }
            } catch {}
            $matchedTemplate = ''
            $dohActive = $false
            foreach ($addr in (@($v4) + @($v6))) {
                if ($dohMap.ContainsKey($addr)) {
                    $dohActive = $true
                    $matchedTemplate = $dohMap[$addr]
                    break
                }
            }
            $adapters.Add([ordered]@{
                interfaceIndex = $idx
                name           = [string]$nic.Name
                description    = [string]$nic.InterfaceDescription
                isPrimary      = ($idx -eq $primaryIdx)
                ipv4Servers    = @($v4)
                ipv6Servers    = @($v6)
                dohEnabled     = ($dohActive -and $autoDohEnabled)
                dohRegistered  = $dohActive
                dohTemplate    = $matchedTemplate
                autoDohPolicy  = $autoDohEnabled
            }) | Out-Null
        }
    } catch {}
    return @($adapters.ToArray())
}

function Invoke-SetEncryptedDnsAction {
    param([string]$Provider, [string]$Scope, [bool]$IsDryRun)
    $spec = Get-DnsProviderSpec -Provider $Provider
    $status = @(Get-DnsEncryptionStatus)
    $targets = @()
    if ($Scope -eq 'Current') {
        $targets = @($status | Where-Object { $_.isPrimary })
        if ($targets.Count -eq 0 -and $status.Count -gt 0) {
            $targets = @($status[0])
        }
    } else {
        $targets = @($status)
    }

    $planned = New-Object System.Collections.Generic.List[object]
    $applied = New-Object System.Collections.Generic.List[string]
    $skipped = New-Object System.Collections.Generic.List[string]

    if ($targets.Count -eq 0) {
        $skipped.Add('No active non-virtual network adapter found.') | Out-Null
        return [ordered]@{
            plannedActions = @()
            applied        = @()
            skipped        = @($skipped.ToArray())
        }
    }

    foreach ($t in $targets) {
        $cur = (@($t.ipv4Servers) + @($t.ipv6Servers)) -join ', '
        if (-not $cur) { $cur = 'Automatic (DHCP)' }
        if ($Provider -eq 'DHCP') {
            $planned.Add([ordered]@{
                id="dns_$($t.interfaceIndex)"; label="Reset DNS to DHCP on $($t.name)"
                current=$cur; apply='Set-DnsClientServerAddress -ResetServerAddresses'
                revert='Re-select an encrypted DNS provider'; risk='safe'; requiresAdmin=$true; needsReboot=$false; needsExplorerRestart=$false
            }) | Out-Null
        } else {
            $want = ((@($spec.ipv4) + @($spec.ipv6)) -join ', ') + " (DoH: $($spec.template))"
            $planned.Add([ordered]@{
                id="dns_$($t.interfaceIndex)"; label="Set $($spec.name) Encrypted DNS (DoH) on $($t.name)"
                current=$cur; apply=$want
                revert='Restore previous DNS servers from rollback state'; risk='safe'; requiresAdmin=$true; needsReboot=$false; needsExplorerRestart=$false
            }) | Out-Null
        }
    }

    if ($IsDryRun) {
        return [ordered]@{
            plannedActions = @($planned.ToArray())
            applied        = @()
            skipped        = @($skipped.ToArray())
        }
    }

    if (-not $script:IsAdmin) {
        $skipped.Add('Encrypted DNS changes require Administrator privileges.') | Out-Null
        return [ordered]@{
            plannedActions = @($planned.ToArray())
            applied        = @()
            skipped        = @($skipped.ToArray())
        }
    }

    $rb = New-Object System.Collections.Generic.List[object]
    foreach ($entry in @(Read-RollbackEntries)) { $rb.Add($entry) | Out-Null }

    if ($Provider -ne 'DHCP') {
        $autoPath = 'HKLM:\SYSTEM\CurrentControlSet\Services\Dnscache\Parameters'
        $prevAuto = Get-RegValueState -Path $autoPath -Name 'EnableAutoDoh'
        $rb.Add([ordered]@{
            type='reg'; path=$autoPath; name='EnableAutoDoh'
            valueExists=$prevAuto.valueExists; value=$prevAuto.value; kind=$prevAuto.kind; keyExists=$true
        }) | Out-Null
        Set-RegValueSafe $autoPath 'EnableAutoDoh' 2 'DWord'

        $hasDohCmd = [bool](Get-Command 'Add-DnsClientDohServerAddress' -ErrorAction SilentlyContinue)
        if ($hasDohCmd) {
            foreach ($addr in (@($spec.ipv4) + @($spec.ipv6))) {
                try {
                    $existing = Get-DnsClientDohServerAddress -ServerAddress $addr -ErrorAction SilentlyContinue
                    if ($existing) {
                        Set-DnsClientDohServerAddress -ServerAddress $addr -DohTemplate $spec.template -AllowFallbackToUdp $false -AutoUpgrade $true -ErrorAction Stop | Out-Null
                    } else {
                        Add-DnsClientDohServerAddress -ServerAddress $addr -DohTemplate $spec.template -AllowFallbackToUdp $false -AutoUpgrade $true -ErrorAction Stop | Out-Null
                    }
                } catch {
                    $skipped.Add("DoH template skipped for $addr ($($_.Exception.Message))") | Out-Null
                }
            }
        } else {
            $skipped.Add('Native Windows DoH cmdlets unavailable (OS build < 22000); applied encrypted provider IPs only.') | Out-Null
        }
    }

    foreach ($t in $targets) {
        $idx = [int]$t.interfaceIndex
        $rb.Add([ordered]@{
            type='dns'; interfaceIndex=$idx; name=[string]$t.name
            ipv4Servers=@($t.ipv4Servers); ipv6Servers=@($t.ipv6Servers)
        }) | Out-Null
        try {
            if ($Provider -eq 'DHCP') {
                Set-DnsClientServerAddress -InterfaceIndex $idx -ResetServerAddresses -ErrorAction Stop
                $applied.Add("$($t.name): reset DNS to DHCP") | Out-Null
            } else {
                $allAddrs = @($spec.ipv4) + @($spec.ipv6)
                Set-DnsClientServerAddress -InterfaceIndex $idx -ServerAddresses $allAddrs -ErrorAction Stop
                $applied.Add("$($t.name): set $($spec.name) Encrypted DNS (DoH)") | Out-Null
            }
        } catch {
            $skipped.Add("$($t.name): $($_.Exception.Message)") | Out-Null
        }
    }

    Write-RollbackEntries @($rb.ToArray())
    try { Clear-DnsClientCache -ErrorAction SilentlyContinue } catch {}
    Add-Audit 'OK' 'set_dns' "Provider=$Provider Scope=$Scope Applied=$($applied.Count)"
    return [ordered]@{
        plannedActions = @($planned.ToArray())
        applied        = @($applied.ToArray())
        skipped        = @($skipped.ToArray())
    }
}

function Get-TweakCatalog {
    # All reversible tweaks with risk tags matching /windows-optimization
    $power = Get-ActivePowerPlan
    $hags = Get-RegValueState -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\GraphicsDrivers' -Name 'HwSchMode'
    $gm = Get-RegValueState -Path 'HKCU:\Software\Microsoft\GameBar' -Name 'AutoGameModeEnabled'
    $dx = Get-RegValueState -Path 'HKCU:\Software\Microsoft\DirectX\UserGpuPreferences' -Name 'DirectXUserGlobalSettings'
    $gdvr1 = Get-RegValueState -Path 'HKCU:\System\GameConfigStore' -Name 'GameDVR_Enabled'
    $gdvr2 = Get-RegValueState -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\GameDVR' -Name 'AppCaptureEnabled'
    $nt = Get-RegValueState -Path 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile' -Name 'NetworkThrottlingIndex'
    $dtSvc = Get-Service -Name 'DiagTrack' -ErrorAction SilentlyContinue
    $tel = Get-RegValueState -Path 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\DataCollection' -Name 'AllowTelemetry'

    # StartAllBack-like Shell
    $ctxKey = 'HKCU:\Software\Classes\CLSID\{86ca1aa0-34aa-4e8b-a509-50c905bae2a2}\InprocServer32'
    $ctx = Get-DefaultKeyState -Path $ctxKey
    $tbAl = Get-RegValueState -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced' -Name 'TaskbarAl'
    $tbDa = Get-RegValueState -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced' -Name 'TaskbarDa'
    $tbMn = Get-RegValueState -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced' -Name 'TaskbarMn'
    $tbTv = Get-RegValueState -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced' -Name 'ShowTaskViewButton'
    $bing = Get-RegValueState -Path 'HKCU:\Software\Policies\Microsoft\Windows\Explorer' -Name 'DisableSearchBoxSuggestions'
    $trans = Get-RegValueState -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize' -Name 'EnableTransparency'
    $menu = Get-RegValueState -Path 'HKCU:\Control Panel\Desktop' -Name 'MenuShowDelay'
    $vfx = Get-RegValueState -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects' -Name 'VisualFXSetting'
    $tips = Get-RegValueState -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager' -Name 'SystemPaneSuggestionsEnabled'

    $dxStr = ''
    if ($dx.valueExists -and $dx.value) { $dxStr = [string]$dx.value }
    $clutterHidden = ($tbDa.valueExists -and [int]$tbDa.value -eq 0) -and ($tbMn.valueExists -and [int]$tbMn.value -eq 0) -and ($tbTv.valueExists -and [int]$tbTv.value -eq 0)
    $gamedvrOff = ($gdvr1.valueExists -and [int]$gdvr1.value -eq 0) -and ($gdvr2.valueExists -and [int]$gdvr2.value -eq 0)
    $ntVal = ''
    if ($nt.valueExists -and $null -ne $nt.value) { $ntVal = [string]$nt.value }
    $ntOff = ($nt.valueExists -and (([uint32]([int64]$nt.value -band 0xFFFFFFFF)) -eq 0xFFFFFFFF))

    $items = @(
        [ordered]@{
            id='hags_on'; group='Performance'; label='Hardware-Accelerated GPU Scheduling (HAGS)'
            applied=($hags.valueExists -and [int]$hags.value -eq 2); current=$(if($hags.valueExists){"HwSchMode=$($hags.value)"}else{'Default/Unset'})
            risk='low'; requiresAdmin=$true; needsReboot=$true; needsExplorerRestart=$false
            revert='Set HwSchMode=1 (or delete value)'
            description='Reduces CPU scheduling overhead on modern GPUs; required for DLSS Frame Generation.'
        },
        [ordered]@{
            id='game_mode_on'; group='Performance'; label='Windows Game Mode ON'
            applied=($gm.valueExists -and [int]$gm.value -eq 1); current=$(if($gm.valueExists){"AutoGameModeEnabled=$($gm.value)"}else{'Default'})
            risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$false
            revert='Set AutoGameModeEnabled=0'
            description='Prevents background Windows Update installs and notifications while playing.'
        },
        [ordered]@{
            id='windowed_opt_on'; group='Performance'; label='Optimizations for Windowed Games (Flip Model)'
            applied=($dxStr -match 'SwapEffectUpgradeEnable=1'); current=$(if($dxStr){$dxStr}else{'Unset'})
            risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$false
            revert='Set SwapEffectUpgradeEnable=0;'
            description='Enables low-latency DX11 borderless flip-model presentation (preserves AutoHDR/VRR flags).'
        },
        [ordered]@{
            id='gamedvr_off'; group='Performance'; label='Disable Background GameDVR Capture'
            applied=$gamedvrOff; current="GameDVR_Enabled=$($gdvr1.value), AppCapture=$($gdvr2.value)"
            risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$false
            revert='Restore GameDVR_Enabled=1 & AppCaptureEnabled=1'
            description='Stops Xbox background recording hooks that lower 1% lows and conflict with overlays.'
        },
        [ordered]@{
            id='net_throttling_off'; group='Performance'; label='Disable Multimedia Network Throttling'
            applied=$ntOff; current=$(if($ntVal){"NetworkThrottlingIndex=$ntVal"}else{'Default (10)'})
            risk='low'; requiresAdmin=$true; needsReboot=$true; needsExplorerRestart=$false
            revert='Restore NetworkThrottlingIndex=10'
            description='Sets NetworkThrottlingIndex to 0xFFFFFFFF to prevent packet pacing during audio/media playback.'
        },
        [ordered]@{
            id='power_ultimate'; group='Performance'; label='Ultimate Performance Power Plan'
            applied=($power.name -match 'Ultimate Performance'); current=$power.name
            risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$false
            revert='Restore previous active power plan GUID'
            description=$(if($power.processLassoRunning -or $power.isBitsumPlan){'CAUTION: Process Lasso / Bitsum plan detected — check Process Lasso rules before switching.'}else{'Unhides and activates Microsoft Ultimate Performance (desktop AC recommended; causes laptop heat on battery).'})
        },
        [ordered]@{
            id='diagtrack_off'; group='Performance'; label='Disable DiagTrack Telemetry Service'
            applied=($null -ne $dtSvc -and [string]$dtSvc.StartType -eq 'Disabled'); current=$(if($dtSvc){"$($dtSvc.Status) / $($dtSvc.StartType)"}else{'Missing'})
            risk='low'; requiresAdmin=$true; needsReboot=$false; needsExplorerRestart=$false
            revert='Set DiagTrack StartType back to Automatic & Start'
            description='Stops Connected User Experiences and Telemetry background service.'
        },
        [ordered]@{
            id='telemetry_min'; group='Performance'; label='Minimum Diagnostic Telemetry Policy'
            applied=($tel.valueExists -and [int]$tel.value -eq 1); current=$(if($tel.valueExists){"AllowTelemetry=$($tel.value)"}else{'Default'})
            risk='low'; requiresAdmin=$true; needsReboot=$false; needsExplorerRestart=$false
            revert='Delete AllowTelemetry policy value'
            description='Restricts Windows diagnostic data policy to Required (1).'
        },
        # StartAllBack-like Shell
        [ordered]@{
            id='classic_context_menu'; group='Shell'; label='Classic Full Context Menu (Win10 style)'
            applied=($ctx.keyExists -and $ctx.valueExists -and [string]$ctx.value -eq ''); current=$(if($ctx.keyExists){'Classic enabled'}else{'Windows 11 compact menu'})
            risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$true
            revert='Remove HKCU CLSID {86ca1aa0-34aa-4e8b-a509-50c905bae2a2} key'
            description='StartAllBack-like instant full right-click menu without clicking "Show more options".'
        },
        [ordered]@{
            id='taskbar_left'; group='Shell'; label='Left-Aligned Classic Taskbar'
            applied=($tbAl.valueExists -and [int]$tbAl.value -eq 0); current=$(if($tbAl.valueExists -and [int]$tbAl.value -eq 0){'Left (0)'}else{'Center (1)'})
            risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$false
            revert='Set TaskbarAl=1 (Center)'
            description='Moves Start button and taskbar icons to the classic bottom-left position.'
        },
        [ordered]@{
            id='hide_taskbar_clutter'; group='Shell'; label='Hide Taskbar Clutter (Widgets / Chat / Task View)'
            applied=$clutterHidden; current="Widgets=$($tbDa.value), Chat=$($tbMn.value), TaskView=$($tbTv.value)"
            risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$true
            revert='Restore TaskbarDa/TaskbarMn/ShowTaskViewButton=1'
            description='Removes background WebView widgets, Teams Chat icon, and Task View button.'
        },
        [ordered]@{
            id='bing_search_off'; group='Shell'; label='Disable Start Menu Bing Web Search'
            applied=($bing.valueExists -and [int]$bing.value -eq 1); current=$(if($bing.valueExists){"DisableSearchBoxSuggestions=$($bing.value)"}else{'Enabled'})
            risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$true
            revert='Delete DisableSearchBoxSuggestions'
            description='Makes Start menu search instant and local-only (no web queries on keystroke).'
        },
        [ordered]@{
            id='transparency_off'; group='Shell'; label='Disable Acrylic Transparency Effects'
            applied=($trans.valueExists -and [int]$trans.value -eq 0); current=$(if($trans.valueExists -and [int]$trans.value -eq 0){'Off'}else{'On'})
            risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$false
            revert='Set EnableTransparency=1'
            description='Reduces DWM GPU composition overhead and makes taskbar/menus snappier.'
        },
        [ordered]@{
            id='instant_menus'; group='Shell'; label='Zero-Delay Menus (MenuShowDelay=0)'
            applied=($menu.valueExists -and [string]$menu.value -eq '0'); current=$(if($menu.valueExists){"$($menu.value) ms"}else{'400 ms'})
            risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$true
            revert='Restore MenuShowDelay=400'
            description='Opens cascading menus instantaneously instead of waiting 400 ms.'
        },
        [ordered]@{
            id='visualfx_perf'; group='Shell'; label='Best Performance Visual Effects Preset'
            applied=($vfx.valueExists -and [int]$vfx.value -eq 2); current=$(if($vfx.valueExists){"VisualFXSetting=$($vfx.value)"}else{'Auto (0)'})
            risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$true
            revert='Set VisualFXSetting=0 (Let Windows choose)'
            description='Disables sluggish window animations while keeping font smoothing.'
        },
        [ordered]@{
            id='start_tips_off'; group='Shell'; label='Disable Start Menu Tips & Suggestions'
            applied=($tips.valueExists -and [int]$tips.value -eq 0); current=$(if($tips.valueExists){"SystemPaneSuggestionsEnabled=$($tips.value)"}else{'On'})
            risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$false
            revert='Set SystemPaneSuggestionsEnabled=1'
            description='Removes promotional app suggestions from Start.'
        }
    )
    return @($items)
}

function Invoke-ScanAction {
    Add-Audit 'INFO' 'scan_start' 'Beginning read-only system audit'
    $rb = @(Read-RollbackEntries)
    $data = [ordered]@{
        os                 = Get-OsInfo
        powerPlan          = Get-ActivePowerPlan
        bios               = Get-BiosAndBoard
        ramSticks          = Get-RamInfo
        rebar              = Get-RebarInfo
        thermals           = Get-ThermalAndThrottleInfo
        drivers            = Get-DriversAndDeviceErrors
        storage            = Get-DiskVolumesInfo
        dnsStatus          = Get-DnsEncryptionStatus
        reclaimEstimates   = Get-ReclaimEstimates
        tweaks             = Get-TweakCatalog
        pendingRollbackCnt = $rb.Count
    }
    Add-Audit 'INFO' 'scan_done' "Audit complete (rollback entries=$($rb.Count))"
    return $data
}

function Invoke-ScanDirsAction {
    $root = $ScanPath
    if (-not $root -or -not $root.Trim()) {
        $root = $env:USERPROFILE
    }
    if (-not (Test-Path -LiteralPath $root -PathType Container)) {
        throw "ScanPath does not exist or is not a directory: $root"
    }
    $limit = [Math]::Max(1, [Math]::Min(50, $TopDirs))
    Add-Audit 'INFO' 'scan_dirs' "Scanning top $limit child dirs of $root"
    $entries = New-Object System.Collections.Generic.List[object]
    $totalBytes = [int64]0
    $children = @(Get-ChildItem -LiteralPath $root -Directory -Force -ErrorAction SilentlyContinue)
    foreach ($c in $children) {
        if (($c.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) { continue }
        $sz = Get-FolderSizeBytes -Path $c.FullName -MaxDepth 6
        $totalBytes += $sz
        $entries.Add([ordered]@{
            name      = $c.Name
            path      = $c.FullName
            sizeBytes = $sz
            sizeGb    = [Math]::Round($sz / 1GB, 2)
        }) | Out-Null
    }
    $top = @($entries.ToArray() | Sort-Object -Property @{ Expression = { $_.sizeBytes }; Descending = $true } | Select-Object -First $limit)
    foreach ($t in $top) {
        if ($totalBytes -gt 0) {
            $t['percentOfParent'] = [Math]::Round(([double]$t.sizeBytes / [double]$totalBytes) * 100.0, 1)
        } else {
            $t['percentOfParent'] = 0.0
        }
    }
    return [ordered]@{
        scanPath   = $root
        totalGb    = [Math]::Round($totalBytes / 1GB, 2)
        entries    = $top
    }
}

function Save-RegRollback {
    param([System.Collections.Generic.List[object]]$List, [string]$Path, [string]$Name, [bool]$IsDefault = $false)
    $st = $(if ($IsDefault) { Get-DefaultKeyState -Path $Path } else { Get-RegValueState -Path $Path -Name $Name })
    $List.Add([ordered]@{
        type        = 'reg'
        path        = $Path
        name        = $(if ($IsDefault) { '(Default)' } else { $Name })
        keyExists   = [bool]$st.keyExists
        valueExists = [bool]$st.valueExists
        value       = $st.value
        kind        = [string]$st.kind
    }) | Out-Null
}

function Invoke-ApplyTweaksAction {
    param([string[]]$Ids, [bool]$IsDryRun)
    $catalog = @{}
    foreach ($t in (Get-TweakCatalog)) { $catalog[$t.id] = $t }
    $planned = New-Object System.Collections.Generic.List[object]
    $applied = New-Object System.Collections.Generic.List[string]
    $skipped = New-Object System.Collections.Generic.List[string]

    $uniqueIds = @($Ids | Where-Object { $_ -and $_.Trim() } | Select-Object -Unique)
    foreach ($id in $uniqueIds) {
        if (-not $catalog.ContainsKey($id)) {
            $skipped.Add("Unknown tweak ID: $id") | Out-Null
            continue
        }
        $t = $catalog[$id]
        $planned.Add([ordered]@{
            id                   = $t.id
            label                = $t.label
            current              = $t.current
            apply                = $t.description
            revert               = $t.revert
            risk                 = $t.risk
            requiresAdmin        = [bool]$t.requiresAdmin
            needsReboot          = [bool]$t.needsReboot
            needsExplorerRestart = [bool]$t.needsExplorerRestart
        }) | Out-Null
    }

    if ($IsDryRun) {
        return [ordered]@{
            plannedActions = @($planned.ToArray())
            applied        = @()
            skipped        = @($skipped.ToArray())
        }
    }

    $rbList = New-Object System.Collections.Generic.List[object]
    foreach ($old in (Read-RollbackEntries)) { $rbList.Add($old) | Out-Null }

    foreach ($id in $uniqueIds) {
        if (-not $catalog.ContainsKey($id)) { continue }
        $t = $catalog[$id]
        if ($t.requiresAdmin -and -not $script:IsAdmin) {
            $skipped.Add("$id (requires Administrator)") | Out-Null
            continue
        }
        try {
            switch ($id) {
                'hags_on' {
                    $p = 'HKLM:\SYSTEM\CurrentControlSet\Control\GraphicsDrivers'
                    Save-RegRollback $rbList $p 'HwSchMode'
                    Set-RegValueSafe $p 'HwSchMode' 2 'DWord'
                }
                'game_mode_on' {
                    $p = 'HKCU:\Software\Microsoft\GameBar'
                    Save-RegRollback $rbList $p 'AutoGameModeEnabled'
                    Set-RegValueSafe $p 'AutoGameModeEnabled' 1 'DWord'
                }
                'windowed_opt_on' {
                    $p = 'HKCU:\Software\Microsoft\DirectX\UserGpuPreferences'
                    Save-RegRollback $rbList $p 'DirectXUserGlobalSettings'
                    $cur = Get-RegValueState $p 'DirectXUserGlobalSettings'
                    $s = ''
                    if ($cur.valueExists -and $cur.value) { $s = [string]$cur.value }
                    if ($s -match 'SwapEffectUpgradeEnable=\d+;?') {
                        $s = $s -replace 'SwapEffectUpgradeEnable=\d+;?', 'SwapEffectUpgradeEnable=1;'
                    } else {
                        if ($s -and -not $s.EndsWith(';')) { $s += ';' }
                        $s += 'SwapEffectUpgradeEnable=1;'
                    }
                    Set-RegValueSafe $p 'DirectXUserGlobalSettings' $s 'String'
                }
                'gamedvr_off' {
                    $p1 = 'HKCU:\System\GameConfigStore'
                    $p2 = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\GameDVR'
                    Save-RegRollback $rbList $p1 'GameDVR_Enabled'
                    Save-RegRollback $rbList $p2 'AppCaptureEnabled'
                    Set-RegValueSafe $p1 'GameDVR_Enabled' 0 'DWord'
                    Set-RegValueSafe $p2 'AppCaptureEnabled' 0 'DWord'
                }
                'net_throttling_off' {
                    $p = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile'
                    Save-RegRollback $rbList $p 'NetworkThrottlingIndex'
                    Set-RegValueSafe $p 'NetworkThrottlingIndex' ([uint32]0xFFFFFFFF) 'DWord'
                }
                'power_ultimate' {
                    $cur = Get-ActivePowerPlan
                    if ($cur.guid) {
                        $rbList.Add([ordered]@{ type = 'power'; guid = $cur.guid; name = $cur.name }) | Out-Null
                    }
                    $listOut = (powercfg.exe /l 2>$null | Out-String)
                    $ultGuid = ''
                    foreach ($line in ($listOut -split "`r?`n")) {
                        if ($line -match '([0-9a-fA-F-]{36})\s*\(.*Ultimate Performance') {
                            $ultGuid = $Matches[1]
                            break
                        }
                    }
                    if (-not $ultGuid) {
                        $dupOut = (powercfg.exe -duplicatescheme e9a42b02-d5df-448d-aa00-03f14749eb61 2>$null | Out-String)
                        if ($dupOut -match '([0-9a-fA-F-]{36})') {
                            $ultGuid = $Matches[1]
                        }
                    }
                    if ($ultGuid) {
                        & powercfg.exe /setactive $ultGuid | Out-Null
                    } else {
                        throw 'Could not locate or duplicate Ultimate Performance power scheme.'
                    }
                }
                'diagtrack_off' {
                    $svc = Get-Service -Name 'DiagTrack' -ErrorAction SilentlyContinue
                    if ($svc) {
                        $rbList.Add([ordered]@{ type = 'service'; name = 'DiagTrack'; startType = [string]$svc.StartType; status = [string]$svc.Status }) | Out-Null
                        Set-Service -Name 'DiagTrack' -StartupType Disabled -ErrorAction Stop
                        Stop-Service -Name 'DiagTrack' -Force -ErrorAction SilentlyContinue
                    }
                }
                'telemetry_min' {
                    $p = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\DataCollection'
                    Save-RegRollback $rbList $p 'AllowTelemetry'
                    Set-RegValueSafe $p 'AllowTelemetry' 1 'DWord'
                }
                'classic_context_menu' {
                    $p = 'HKCU:\Software\Classes\CLSID\{86ca1aa0-34aa-4e8b-a509-50c905bae2a2}\InprocServer32'
                    Save-RegRollback $rbList $p '(Default)' -IsDefault $true
                    Set-RegValueSafe $p '(Default)' '' 'String'
                }
                'taskbar_left' {
                    $p = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced'
                    Save-RegRollback $rbList $p 'TaskbarAl'
                    Set-RegValueSafe $p 'TaskbarAl' 0 'DWord'
                }
                'hide_taskbar_clutter' {
                    $p = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced'
                    Save-RegRollback $rbList $p 'TaskbarDa'
                    Save-RegRollback $rbList $p 'TaskbarMn'
                    Save-RegRollback $rbList $p 'ShowTaskViewButton'
                    Set-RegValueSafe $p 'TaskbarDa' 0 'DWord'
                    Set-RegValueSafe $p 'TaskbarMn' 0 'DWord'
                    Set-RegValueSafe $p 'ShowTaskViewButton' 0 'DWord'
                }
                'bing_search_off' {
                    $p = 'HKCU:\Software\Policies\Microsoft\Windows\Explorer'
                    Save-RegRollback $rbList $p 'DisableSearchBoxSuggestions'
                    Set-RegValueSafe $p 'DisableSearchBoxSuggestions' 1 'DWord'
                }
                'transparency_off' {
                    $p = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize'
                    Save-RegRollback $rbList $p 'EnableTransparency'
                    Set-RegValueSafe $p 'EnableTransparency' 0 'DWord'
                }
                'instant_menus' {
                    $p = 'HKCU:\Control Panel\Desktop'
                    Save-RegRollback $rbList $p 'MenuShowDelay'
                    Set-RegValueSafe $p 'MenuShowDelay' '0' 'String'
                }
                'visualfx_perf' {
                    $p = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects'
                    Save-RegRollback $rbList $p 'VisualFXSetting'
                    Set-RegValueSafe $p 'VisualFXSetting' 2 'DWord'
                }
                'start_tips_off' {
                    $p = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager'
                    Save-RegRollback $rbList $p 'SystemPaneSuggestionsEnabled'
                    Set-RegValueSafe $p 'SystemPaneSuggestionsEnabled' 0 'DWord'
                }
            }
            $applied.Add($id) | Out-Null
            Add-Audit 'OK' 'apply_tweak' "Applied $id"
        } catch {
            $skipped.Add("$id ($($_.Exception.Message))") | Out-Null
            Add-Audit 'ERROR' 'apply_tweak' "$id failed: $($_.Exception.Message)"
        }
    }
    Write-RollbackEntries @($rbList.ToArray())
    return [ordered]@{
        plannedActions = @($planned.ToArray())
        applied        = @($applied.ToArray())
        skipped        = @($skipped.ToArray())
    }
}

function Invoke-TrimDisksAction {
    param([string[]]$FilterLetters, [bool]$IsDryRun)
    $storage = Get-DiskVolumesInfo
    $wantSet = New-Object System.Collections.Generic.HashSet[string]([StringComparer]::OrdinalIgnoreCase)
    foreach ($fl in $FilterLetters) {
        $clean = ($fl -replace '[^A-Za-z]', '').ToUpperInvariant()
        if ($clean) { [void]$wantSet.Add($clean) }
    }

    $targets = New-Object System.Collections.Generic.List[string]
    $skipped = New-Object System.Collections.Generic.List[string]
    $planned = New-Object System.Collections.Generic.List[object]

    foreach ($v in $storage.volumes) {
        $dl = [string]$v.driveLetter
        if (-not $v.trimSafe) {
            $label = $(if ($dl) { "${dl}:" } else { '(no letter)' })
            $skipped.Add("$label — $($v.protectedReason)") | Out-Null
            continue
        }
        if ($wantSet.Count -gt 0 -and -not $wantSet.Contains($dl)) { continue }
        $targets.Add($dl) | Out-Null
        $planned.Add([ordered]@{
            id                   = "trim_$dl"
            label                = "TRIM NTFS volume ${dl}:"
            current              = "$($v.freeGb) GB free / $($v.sizeGb) GB"
            apply                = "Optimize-Volume -DriveLetter $dl -ReTrim -Verbose"
            revert               = 'None needed (safe SSD TRIM)'
            risk                 = 'safe'
            requiresAdmin        = $true
            needsReboot          = $false
            needsExplorerRestart = $false
        }) | Out-Null
    }

    if ($IsDryRun) {
        return [ordered]@{
            plannedActions = @($planned.ToArray())
            applied        = @()
            skipped        = @($skipped.ToArray())
        }
    }
    if (-not $script:IsAdmin) {
        throw 'TrimDisks requires Administrator privileges.'
    }
    $applied = New-Object System.Collections.Generic.List[string]
    foreach ($dl in $targets) {
        try {
            Optimize-Volume -DriveLetter $dl -ReTrim -ErrorAction Stop | Out-Null
            $applied.Add("TRIM ${dl}:") | Out-Null
            Add-Audit 'OK' 'trim_disk' "ReTrimmed ${dl}:"
        } catch {
            $skipped.Add("${dl}: ($($_.Exception.Message))") | Out-Null
            Add-Audit 'WARN' 'trim_disk' "${dl}: failed — $($_.Exception.Message)"
        }
    }
    return [ordered]@{
        plannedActions = @($planned.ToArray())
        applied        = @($applied.ToArray())
        skipped        = @($skipped.ToArray())
    }
}

function Invoke-ReclaimSpaceAction {
    param([string[]]$Ids, [bool]$IsDryRun)
    $est = Get-ReclaimEstimates
    $planned = New-Object System.Collections.Generic.List[object]
    $applied = New-Object System.Collections.Generic.List[string]
    $skipped = New-Object System.Collections.Generic.List[string]

    $uniqueIds = @($Ids | Where-Object { $_ -and $_.Trim() } | Select-Object -Unique)
    foreach ($id in $uniqueIds) {
        switch ($id) {
            'UserTemp' {
                $planned.Add([ordered]@{
                    id='UserTemp'; label='User Temp Folder (>1h old files)'
                    current="$($est.userTempGb) GB"; apply="Clear unlocked files in $env:TEMP older than 1 hour"
                    revert='Temp files regenerate automatically'; risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$false
                }) | Out-Null
            }
            'WindowsTemp' {
                $planned.Add([ordered]@{
                    id='WindowsTemp'; label='Windows System Temp (>1h old files)'
                    current="$($est.windowsTempGb) GB"; apply='Clear unlocked files in C:\Windows\Temp older than 1 hour'
                    revert='Temp files regenerate automatically'; risk='safe'; requiresAdmin=$true; needsReboot=$false; needsExplorerRestart=$false
                }) | Out-Null
            }
            'RecycleBin' {
                $planned.Add([ordered]@{
                    id='RecycleBin'; label='Empty Recycle Bin'
                    current='All local drives'; apply='Clear-RecycleBin -Force'
                    revert='Permanent deletion (cannot undo)'; risk='low'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$false
                }) | Out-Null
            }
            'DeliveryOpt' {
                $planned.Add([ordered]@{
                    id='DeliveryOpt'; label='Delivery Optimization Cache'
                    current='Windows P2P update cache'; apply='Delete-DeliveryOptimizationCache -Force'
                    revert='Auto-redownloads if needed'; risk='safe'; requiresAdmin=$true; needsReboot=$false; needsExplorerRestart=$false
                }) | Out-Null
            }
            'WindowsUpdateCache' {
                $planned.Add([ordered]@{
                    id='WindowsUpdateCache'; label='Windows Update Download Cache'
                    current="$($est.windowsUpdateCacheGb) GB"; apply='Stop wuauserv/bits, clear SoftwareDistribution\Download, restart services'
                    revert='Auto-redownloads if needed'; risk='low'; requiresAdmin=$true; needsReboot=$false; needsExplorerRestart=$false
                }) | Out-Null
            }
            'DismComponentCleanup' {
                $planned.Add([ordered]@{
                    id='DismComponentCleanup'; label='DISM WinSxS Component Cleanup (reversible)'
                    current='Superseded OS components'; apply='dism /Online /Cleanup-Image /StartComponentCleanup (NO /ResetBase)'
                    revert='Superseded updates only'; risk='low'; requiresAdmin=$true; needsReboot=$false; needsExplorerRestart=$false
                }) | Out-Null
            }
            default {
                $skipped.Add("Unknown reclaim target: $id") | Out-Null
            }
        }
    }

    if ($IsDryRun) {
        return [ordered]@{
            plannedActions = @($planned.ToArray())
            applied        = @()
            skipped        = @($skipped.ToArray())
        }
    }

    foreach ($id in $uniqueIds) {
        try {
            switch ($id) {
                'UserTemp' {
                    $cutoff = (Get-Date).AddHours(-1)
                    $removed = 0
                    $bytes = [int64]0
                    Get-ChildItem -LiteralPath $env:TEMP -Recurse -Force -ErrorAction SilentlyContinue |
                        Where-Object { -not $_.PSIsContainer -and $_.LastWriteTime -lt $cutoff } |
                        ForEach-Object {
                            try {
                                $len = $_.Length
                                Remove-Item -LiteralPath $_.FullName -Force -ErrorAction Stop
                                $removed++
                                $bytes += $len
                            } catch {}
                        }
                    $applied.Add("UserTemp: removed $removed file(s) ($([Math]::Round($bytes / 1MB, 1)) MB)") | Out-Null
                }
                'WindowsTemp' {
                    if (-not $script:IsAdmin) { $skipped.Add('WindowsTemp (requires Administrator)') | Out-Null; continue }
                    $cutoff = (Get-Date).AddHours(-1)
                    $removed = 0
                    $bytes = [int64]0
                    if (Test-Path -LiteralPath 'C:\Windows\Temp') {
                        Get-ChildItem -LiteralPath 'C:\Windows\Temp' -Recurse -Force -ErrorAction SilentlyContinue |
                            Where-Object { -not $_.PSIsContainer -and $_.LastWriteTime -lt $cutoff } |
                            ForEach-Object {
                                try {
                                    $len = $_.Length
                                    Remove-Item -LiteralPath $_.FullName -Force -ErrorAction Stop
                                    $removed++
                                    $bytes += $len
                                } catch {}
                            }
                    }
                    $applied.Add("WindowsTemp: removed $removed file(s) ($([Math]::Round($bytes / 1MB, 1)) MB)") | Out-Null
                }
                'RecycleBin' {
                    Clear-RecycleBin -Force -ErrorAction Stop
                    $applied.Add('RecycleBin: emptied') | Out-Null
                }
                'DeliveryOpt' {
                    if (-not $script:IsAdmin) { $skipped.Add('DeliveryOpt (requires Administrator)') | Out-Null; continue }
                    Delete-DeliveryOptimizationCache -Force -ErrorAction Stop | Out-Null
                    $applied.Add('DeliveryOpt: cache cleared') | Out-Null
                }
                'WindowsUpdateCache' {
                    if (-not $script:IsAdmin) { $skipped.Add('WindowsUpdateCache (requires Administrator)') | Out-Null; continue }
                    Stop-Service -Name 'wuauserv', 'bits' -Force -ErrorAction SilentlyContinue
                    try {
                        $wuDir = 'C:\Windows\SoftwareDistribution\Download'
                        if (Test-Path -LiteralPath $wuDir) {
                            Get-ChildItem -LiteralPath $wuDir -Force -ErrorAction SilentlyContinue |
                                Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
                        }
                    } finally {
                        Start-Service -Name 'bits', 'wuauserv' -ErrorAction SilentlyContinue
                    }
                    $applied.Add('WindowsUpdateCache: cleared') | Out-Null
                }
                'DismComponentCleanup' {
                    if (-not $script:IsAdmin) { $skipped.Add('DismComponentCleanup (requires Administrator)') | Out-Null; continue }
                    & dism.exe /Online /Cleanup-Image /StartComponentCleanup | Out-Null
                    $applied.Add('DismComponentCleanup: completed') | Out-Null
                }
            }
        } catch {
            $skipped.Add("$id ($($_.Exception.Message))") | Out-Null
            Add-Audit 'WARN' 'reclaim' "$id failed: $($_.Exception.Message)"
        }
    }

    return [ordered]@{
        plannedActions = @($planned.ToArray())
        applied        = @($applied.ToArray())
        skipped        = @($skipped.ToArray())
    }
}

function Invoke-RestoreAllAction {
    param([bool]$IsDryRun)
    $entries = @(Read-RollbackEntries)
    $planned = New-Object System.Collections.Generic.List[object]
    $applied = New-Object System.Collections.Generic.List[string]
    $skipped = New-Object System.Collections.Generic.List[string]
    $remaining = New-Object System.Collections.Generic.List[object]

    foreach ($e in $entries) {
        $tp = [string]$e.type
        if ($tp -eq 'reg') {
            $needAdmin = ([string]$e.path -like 'HKLM:*')
            $desc = $(if ($e.valueExists) { "Restore $($e.path) [$($e.name)] = $($e.value)" } else { "Delete $($e.path) [$($e.name)]" })
            $planned.Add([ordered]@{
                id='restore_reg'; label='Restore registry entry'; current=$desc
                apply=$desc; revert='n/a'; risk='safe'; requiresAdmin=$needAdmin; needsReboot=$false; needsExplorerRestart=$true
            }) | Out-Null
        } elseif ($tp -eq 'power') {
            $planned.Add([ordered]@{
                id='restore_power'; label='Restore power plan'; current="$($e.name) ($($e.guid))"
                apply="powercfg /setactive $($e.guid)"; revert='n/a'; risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$false
            }) | Out-Null
        } elseif ($tp -eq 'service') {
            $planned.Add([ordered]@{
                id='restore_service'; label="Restore service $($e.name)"; current="StartType=$($e.startType)"
                apply="Set-Service $($e.name) -StartupType $($e.startType)"; revert='n/a'; risk='low'; requiresAdmin=$true; needsReboot=$false; needsExplorerRestart=$false
            }) | Out-Null
        } elseif ($tp -eq 'dns') {
            $prevDns = ((@($e.ipv4Servers) + @($e.ipv6Servers)) -join ', ')
            if (-not $prevDns) { $prevDns = 'Automatic (DHCP)' }
            $planned.Add([ordered]@{
                id="restore_dns_$($e.interfaceIndex)"; label="Restore DNS on $($e.name)"; current=$prevDns
                apply="Restore DNS servers ($prevDns)"; revert='n/a'; risk='safe'; requiresAdmin=$true; needsReboot=$false; needsExplorerRestart=$false
            }) | Out-Null
        }
    }

    if ($IsDryRun) {
        return [ordered]@{
            plannedActions = @($planned.ToArray())
            applied        = @()
            skipped        = @()
        }
    }

    # Restore in reverse order (LIFO)
    for ($i = $entries.Count - 1; $i -ge 0; $i--) {
        $e = $entries[$i]
        $tp = [string]$e.type
        try {
            if ($tp -eq 'reg') {
                $path = [string]$e.path
                if ($path -like 'HKLM:*' -and -not $script:IsAdmin) {
                    $skipped.Add("HKLM entry $($e.name) (requires Administrator)") | Out-Null
                    $remaining.Add($e) | Out-Null
                    continue
                }
                if ($e.name -eq '(Default)') {
                    if (-not $e.keyExists) {
                        $parent = Split-Path -Parent $path
                        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force -ErrorAction SilentlyContinue }
                        if ($parent -and (Test-Path -LiteralPath $parent)) {
                            $kids = @(Get-ChildItem -LiteralPath $parent -ErrorAction SilentlyContinue)
                            if ($kids.Count -eq 0) { Remove-Item -LiteralPath $parent -Force -ErrorAction SilentlyContinue }
                        }
                    } elseif ($e.valueExists) {
                        Set-Item -LiteralPath $path -Value ([string]$e.value) -ErrorAction SilentlyContinue
                    }
                } elseif ($e.valueExists) {
                    $kind = $(if ($e.kind) { [string]$e.kind } else { 'DWord' })
                    Set-RegValueSafe $path ([string]$e.name) $e.value $kind
                } else {
                    Remove-ItemProperty -LiteralPath $path -Name ([string]$e.name) -ErrorAction SilentlyContinue
                }
                $applied.Add("Restored $($e.name)") | Out-Null
            } elseif ($tp -eq 'power') {
                & powercfg.exe /setactive ([string]$e.guid) | Out-Null
                $applied.Add("Restored power plan $($e.name)") | Out-Null
            } elseif ($tp -eq 'service') {
                if (-not $script:IsAdmin) {
                    $skipped.Add("Service $($e.name) (requires Administrator)") | Out-Null
                    $remaining.Add($e) | Out-Null
                    continue
                }
                Set-Service -Name ([string]$e.name) -StartupType ([string]$e.startType) -ErrorAction Stop
                if ([string]$e.status -eq 'Running') {
                    Start-Service -Name ([string]$e.name) -ErrorAction SilentlyContinue
                }
                $applied.Add("Restored service $($e.name)") | Out-Null
            } elseif ($tp -eq 'dns') {
                if (-not $script:IsAdmin) {
                    $skipped.Add("DNS $($e.name) (requires Administrator)") | Out-Null
                    $remaining.Add($e) | Out-Null
                    continue
                }
                $idx = [int]$e.interfaceIndex
                $prevAddrs = @(@($e.ipv4Servers) + @($e.ipv6Servers) | Where-Object { $_ })
                if ($prevAddrs.Count -gt 0) {
                    Set-DnsClientServerAddress -InterfaceIndex $idx -ServerAddresses $prevAddrs -ErrorAction Stop
                } else {
                    Set-DnsClientServerAddress -InterfaceIndex $idx -ResetServerAddresses -ErrorAction Stop
                }
                try { Clear-DnsClientCache -ErrorAction SilentlyContinue } catch {}
                $applied.Add("Restored DNS on $($e.name)") | Out-Null
            }
        } catch {
            $skipped.Add("$tp failed: $($_.Exception.Message)") | Out-Null
            $remaining.Add($e) | Out-Null
        }
    }
    $remArr = @($remaining.ToArray())
    [array]::Reverse($remArr)
    Write-RollbackEntries $remArr
    return [ordered]@{
        plannedActions = @($planned.ToArray())
        applied        = @($applied.ToArray())
        skipped        = @($skipped.ToArray())
    }
}

function Invoke-RestartExplorerAction {
    if ($DryRun) {
        return [ordered]@{
            plannedActions = @([ordered]@{
                id='restart_explorer'; label='Restart Windows Explorer'; current='explorer.exe'
                apply='Stop-Process explorer -Force; Start-Process explorer.exe'; revert='n/a'
                risk='safe'; requiresAdmin=$false; needsReboot=$false; needsExplorerRestart=$false
            })
            applied = @()
            skipped = @()
        }
    }
    Stop-Process -Name 'explorer' -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 700
    Start-Process 'explorer.exe' | Out-Null
    Add-Audit 'OK' 'restart_explorer' 'Restarted explorer.exe'
    return [ordered]@{
        plannedActions = @()
        applied        = @('explorer.exe restarted')
        skipped        = @()
    }
}

try {
    $resultData = $null
    switch ($Action) {
        'Scan'            { $resultData = Invoke-ScanAction }
        'ScanDirs'        { $resultData = Invoke-ScanDirsAction }
        'ApplyTweaks'     { $resultData = Invoke-ApplyTweaksAction -Ids $TweakIds -IsDryRun ([bool]$DryRun) }
        'TrimDisks'       { $resultData = Invoke-TrimDisksAction -FilterLetters $DriveLetters -IsDryRun ([bool]$DryRun) }
        'ReclaimSpace'    { $resultData = Invoke-ReclaimSpaceAction -Ids $ReclaimIds -IsDryRun ([bool]$DryRun) }
        'SetEncryptedDns' { $resultData = Invoke-SetEncryptedDnsAction -Provider $DnsProvider -Scope $DnsScope -IsDryRun ([bool]$DryRun) }
        'RestoreAll'      { $resultData = Invoke-RestoreAllAction -IsDryRun ([bool]$DryRun) }
        'RestartExplorer' { $resultData = Invoke-RestartExplorerAction }
    }
    Emit-Envelope -Ok $true -Data $resultData
    exit 0
} catch {
    Add-Audit 'ERROR' $Action $_.Exception.Message
    Emit-Envelope -Ok $false -Data $null -ErrMsg $_.Exception.Message
    exit 1
}
