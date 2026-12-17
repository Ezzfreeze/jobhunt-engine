param(
    [string]$Branch,
    [switch]$NoDemo,
    [switch]$Yes,
    [switch]$Uninstall,
    [switch]$NoShortcut,
    [switch]$NoPath,
    [string]$InstallDir
)

$ErrorActionPreference = 'Stop'
$script:CurrentStep = 'validate installer options'
$script:InstallSource = 'https://github.com/Ezzfreeze/jobhunt-engine@main' # REPO-RENAME: update after repository rename
$sourceParts = $script:InstallSource -split '@', 2
$RepoUrl = $sourceParts[0]
if ([string]::IsNullOrWhiteSpace($Branch)) { $Branch = $sourceParts[1] }
if ($Branch -notmatch '^[A-Za-z0-9._/-]+$' -or $Branch -match '(^/|/$|\.\.|//|(^|/)\.($|/))') {
    Write-Host "Installer stopped during step '$script:CurrentStep': branch contains unsupported characters." -ForegroundColor Red
    exit 1
}
if ([string]::IsNullOrWhiteSpace($InstallDir)) {
    if ([string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        Write-Host "Installer stopped during step '$script:CurrentStep': LOCALAPPDATA is not set." -ForegroundColor Red
        exit 1
    }
    $InstallDir = Join-Path $env:LOCALAPPDATA 'Legwork'
}
$InstallDir = [System.IO.Path]::GetFullPath($InstallDir)
if ($InstallDir -match '[%*?]') {
    Write-Host "Installer stopped during step '$script:CurrentStep': install directory contains unsupported wildcard characters." -ForegroundColor Red
    exit 1
}
$UserHome = [System.IO.Path]::GetFullPath([Environment]::GetFolderPath('UserProfile'))
$DataHome = if ([string]::IsNullOrWhiteSpace($env:LEGWORK_HOME)) { Join-Path $UserHome '.legwork' } else { [System.IO.Path]::GetFullPath($env:LEGWORK_HOME) }
$DemoHome = if ([string]::IsNullOrWhiteSpace($env:LEGWORK_DEMO_HOME)) { Join-Path $UserHome '.legwork-demo' } else { [System.IO.Path]::GetFullPath($env:LEGWORK_DEMO_HOME) }
if ([System.StringComparer]::OrdinalIgnoreCase.Equals($InstallDir.TrimEnd('\'), [System.IO.Path]::GetPathRoot($InstallDir).TrimEnd('\')) -or
    [System.StringComparer]::OrdinalIgnoreCase.Equals($InstallDir, $UserHome) -or
    [System.StringComparer]::OrdinalIgnoreCase.Equals($InstallDir, $DataHome) -or
    [System.StringComparer]::OrdinalIgnoreCase.Equals($InstallDir, $DemoHome)) {
    Write-Host "Installer stopped during step '$script:CurrentStep': install directory must be separate from user data." -ForegroundColor Red
    exit 1
}
foreach ($dataHome in @($DataHome, $DemoHome)) {
    if ($InstallDir.StartsWith($dataHome.TrimEnd('\') + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase) -or
        $dataHome.StartsWith($InstallDir.TrimEnd('\') + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
        Write-Host "Installer stopped during step '$script:CurrentStep': install directory must be separate from Legwork data." -ForegroundColor Red
        exit 1
    }
}
$BinDir = Join-Path $InstallDir 'bin'
$VenvDir = Join-Path $InstallDir 'venv'
$Shim = Join-Path $BinDir 'legwork.cmd'
$Manifest = Join-Path $InstallDir 'install.json'
$UserBinDir = $BinDir
$script:PathAdded = $false
$script:PreviousInstall = $null
$script:InstallerManagedPath = $false
$StartMenu = [Environment]::GetFolderPath('StartMenu')
if ([string]::IsNullOrWhiteSpace($StartMenu)) { $StartMenu = Join-Path ([Environment]::GetFolderPath('UserProfile')) 'AppData\Roaming\Microsoft\Windows\Start Menu' }
$Shortcut = Join-Path $StartMenu 'Programs\Legwork.lnk'
$script:CurrentStep = 'initialization'

function Stop-Step([string]$Message) {
    throw $Message
}

function Test-Interactive {
    try {
        return (-not [Console]::IsInputRedirected) -and (-not [Console]::IsOutputRedirected)
    } catch {
        return $false
    }
}

function Remove-UserPathEntry {
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if ([string]::IsNullOrWhiteSpace($userPath)) { return }
    $kept = @()
    foreach ($entry in ($userPath -split ';')) {
        if ([string]::IsNullOrWhiteSpace($entry)) { continue }
        $same = $false
        try {
            $left = [System.IO.Path]::GetFullPath($entry.Trim()).TrimEnd('\')
            $right = [System.IO.Path]::GetFullPath($BinDir).TrimEnd('\')
            $same = [System.StringComparer]::OrdinalIgnoreCase.Equals($left, $right)
        } catch { }
        if (-not $same) { $kept += $entry }
    }
    $newUserPath = $kept -join ';'
    if (-not [string]::IsNullOrWhiteSpace($newUserPath)) {
        [Environment]::SetEnvironmentVariable('Path', $newUserPath, 'User')
    } else {
        [Environment]::SetEnvironmentVariable('Path', $null, 'User')
    }
}

function Read-InstallMarker {
    if (-not (Test-Path -LiteralPath $Manifest -PathType Leaf)) { return $null }
    try {
        $data = Get-Content -LiteralPath $Manifest -Raw | ConvertFrom-Json
        $expected = [System.IO.Path]::GetFullPath($InstallDir).TrimEnd('\')
        $recorded = [System.IO.Path]::GetFullPath([string]$data.installDir).TrimEnd('\')
        if (-not [System.StringComparer]::OrdinalIgnoreCase.Equals($expected, $recorded)) { return $null }
        if ($data.repo -ne $RepoUrl -or $data.launcher -ne $Shim) { return $null }
        if ($data.kind -notin @('git', 'zip', 'local')) { return $null }
        if ($data.pathAdded -isnot [bool]) { return $null }
        if ($data.kind -eq 'local' -and [string]::IsNullOrWhiteSpace([string]$data.source)) { return $null }
        if ([string]$data.branch -notmatch '^[A-Za-z0-9._/-]+$' -or [string]$data.branch -match '(^/|/$|\.\.|//|(^|/)\.($|/))') { return $null }
            return $data
    } catch {
        return $null
    }
}

function Test-OwnedShim {
    if (-not (Test-Path -LiteralPath $Shim -PathType Leaf)) { return $true }
    $expected = "@echo off`r`n`"%~dp0..\venv\Scripts\legwork.exe`" %*`r`n"
    $actual = [System.IO.File]::ReadAllText($Shim, [System.Text.Encoding]::ASCII)
    return [System.StringComparer]::Ordinal.Equals($expected, $actual)
}

function Uninstall-Legwork {
    $script:CurrentStep = 'uninstall'
    Write-Host 'Step 1/1: Remove the Legwork virtual environment and owned launcher.'
    $data = Read-InstallMarker
    if ($null -eq $data) {
        Stop-Step "Uninstall stopped: no valid Legwork install marker for $InstallDir. Nothing was removed."
    }
    if (-not (Test-OwnedShim)) {
        Stop-Step "Uninstall stopped: launcher contents were changed, so no files or PATH entries were removed."
    }
    $shortcutOwned = $false
    if (Test-Path -LiteralPath $Shortcut -PathType Leaf) {
        try {
            $existing = (New-Object -ComObject WScript.Shell).CreateShortcut($Shortcut)
            $shortcutOwned = ($existing.TargetPath -eq $Shim -and $existing.Arguments -eq 'serve')
        } catch { }
    }
    if (Test-Path -LiteralPath $InstallDir -PathType Container) {
        foreach ($item in @(Get-ChildItem -LiteralPath $InstallDir -Force)) {
            if ($item.FullName -ne $BinDir -and $item.FullName -ne $VenvDir -and $item.FullName -ne $Manifest) {
                Stop-Step "Uninstall stopped: unexpected file in install directory ($($item.Name)); no files were removed."
            }
        }
    }
    if (Test-Path -LiteralPath $BinDir -PathType Container) {
        foreach ($item in @(Get-ChildItem -LiteralPath $BinDir -Force)) {
            if ($item.FullName -ne $Shim) {
                Stop-Step "Uninstall stopped: unexpected launcher file ($($item.Name)); no files were removed."
            }
        }
    }
    if ($shortcutOwned) { Remove-Item -LiteralPath $Shortcut -Force }
    if ($data.pathAdded) { Remove-UserPathEntry }
    $ManagedCli = Join-Path $VenvDir 'Scripts\legwork.exe'
    if (Test-Path -LiteralPath $ManagedCli -PathType Leaf) {
        try { & $ManagedCli setup --remove-native } catch { Write-Host 'Native messaging cleanup was skipped; remove app.legwork.bridge registrations manually.' }
    }
    if (Test-Path -LiteralPath $Manifest -PathType Leaf) { Remove-Item -LiteralPath $Manifest -Force }
    if (Test-Path -LiteralPath $VenvDir) { Remove-Item -LiteralPath $VenvDir -Recurse -Force }
    if (Test-Path -LiteralPath $Shim -PathType Leaf) { Remove-Item -LiteralPath $Shim -Force }
    $binEmpty = $false
    if (Test-Path -LiteralPath $BinDir -PathType Container) {
        $remainingBin = @(Get-ChildItem -LiteralPath $BinDir -Force)
        $binEmpty = $remainingBin.Count -eq 0
        if ($binEmpty) { Remove-Item -LiteralPath $BinDir -Force }
    }
    $remaining = @()
    if (Test-Path -LiteralPath $InstallDir -PathType Container) {
        $remaining = @(Get-ChildItem -LiteralPath $InstallDir -Force)
        if ($remaining.Count -eq 0) { Remove-Item -LiteralPath $InstallDir -Force }
    }
    if ($remaining.Count -gt 0) {
        Write-Host "Legwork was uninstalled; unrecognized files were left untouched in $InstallDir."
    } else {
        Write-Host 'Legwork was uninstalled. Your Legwork data was left alone at %USERPROFILE%\.legwork (or LEGWORK_HOME).'
    }
}

function Find-Python {
    $candidates = @(
        @{ Name = 'py'; Prefix = @('-3') },
        @{ Name = 'python3'; Prefix = @() },
        @{ Name = 'python'; Prefix = @() }
    )
    if (-not [string]::IsNullOrWhiteSpace($env:LEGWORK_PYTHON)) {
        $candidates = @(@{ Name = $env:LEGWORK_PYTHON; Prefix = @() }) + $candidates
    }
    foreach ($candidate in $candidates) {
        $command = Get-Command $candidate.Name -ErrorAction SilentlyContinue
        if ($null -eq $command) { continue }
        $checkArgs = @($candidate.Prefix) + @('-c', 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)')
        $previousErrorAction = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        & $command.Source @checkArgs 2>$null
        $ErrorActionPreference = $previousErrorAction
        if ($LASTEXITCODE -eq 0) {
            return @{ Exe = $command.Source; Prefix = @($candidate.Prefix) }
        }
    }
    return $null
}

function Invoke-PipInstall([string]$Spec) {
    $pipArgs = @($script:Python.Prefix) + @('-m', 'pip', 'install', '--upgrade', $Spec)
    & $script:Python.Exe @pipArgs
    if ($LASTEXITCODE -ne 0) { Stop-Step 'pip install returned an error.' }
}

try {
    if ($Uninstall) {
        Uninstall-Legwork
        exit 0
    }

    $script:CurrentStep = 'find Python 3.10 or newer'
    Write-Host 'Step 1/6: Find Python 3.10 or newer.'
    $script:Python = Find-Python
    if ($null -eq $script:Python) {
        Write-Host 'Python 3.10 or newer was not found.'
        $winget = Get-Command winget -ErrorAction SilentlyContinue
        if ($null -eq $winget) {
            Write-Host 'Install Python 3.12 from python.org, then run this installer again.'
            exit 1
        }
        if ($Yes -or -not (Test-Interactive)) {
            Write-Host 'Python was not installed: installing it needs a separate, explicit y/N confirmation. Run winget install Python.Python.3.12 yourself, then rerun this installer.'
            exit 1
        }
        try { $answer = Read-Host 'Install Python 3.12 with winget? [y/N]' } catch { $answer = 'n' }
        if ($answer -notmatch '^(?i:y|yes)$') {
            Write-Host 'Python was not installed. Install Python 3.10 or newer, then run this installer again.'
            exit 1
        }
        & $winget.Source install Python.Python.3.12
        if ($LASTEXITCODE -ne 0) { Stop-Step 'winget install Python.Python.3.12 failed.' }
        Write-Host 'Python installation finished. Close this window, open a new one, and run this installer again.'
        exit 0
    }
    $versionArgs = @($script:Python.Prefix) + @('-c', 'import sys; print(sys.version)')
    & $script:Python.Exe @versionArgs
    if ($LASTEXITCODE -ne 0) { Stop-Step 'Could not run the selected Python interpreter.' }

    $script:CurrentStep = 'create private install directory and virtual environment'
    Write-Host 'Step 2/6: Create a private install directory and its virtual environment.'
    if (Test-Path -LiteralPath $InstallDir) {
        $script:PreviousInstall = Read-InstallMarker
        if ($null -eq $script:PreviousInstall) {
            Stop-Step "Install directory exists without a valid Legwork marker: $InstallDir"
        }
        $script:PathAdded = [bool]$script:PreviousInstall.pathAdded
        if ($script:PreviousInstall.kind -eq 'local') {
            if ([string]::IsNullOrWhiteSpace($env:LEGWORK_INSTALL_SOURCE)) {
                Stop-Step 'This install uses a local source; set LEGWORK_INSTALL_SOURCE to update it.'
            }
            $requestedSource = [System.IO.Path]::GetFullPath($env:LEGWORK_INSTALL_SOURCE)
            if (-not [System.StringComparer]::OrdinalIgnoreCase.Equals($requestedSource, [string]$script:PreviousInstall.source)) {
                Stop-Step 'Local source changed; refusing to replace the installed source.'
            }
        }
    }
    New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
    if (-not (Test-Path -LiteralPath $Shim) -and (Test-Path -LiteralPath $BinDir)) {
        $binItems = @(Get-ChildItem -LiteralPath $BinDir -Force)
        if ($binItems.Count -gt 0) { Stop-Step "Launcher directory already contains files: $BinDir" }
    }
    New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
    $venvArgs = @($script:Python.Prefix) + @('-m', 'venv', $VenvDir)
    & $script:Python.Exe @venvArgs
    if ($LASTEXITCODE -ne 0) { Stop-Step 'Creating the virtual environment failed.' }
    $script:Python = @{ Exe = Join-Path $VenvDir 'Scripts\python.exe'; Prefix = @() }

    $script:CurrentStep = 'install Legwork into the virtual environment'
    Write-Host 'Step 3/6: Install Legwork and its MCP/import extras into the virtual environment.'
    $source = $env:LEGWORK_INSTALL_SOURCE
    $sourcePath = ''
    if (-not [string]::IsNullOrWhiteSpace($source)) {
        $source = [System.IO.Path]::GetFullPath($source)
        $sourcePath = $source
        if (-not (Test-Path -LiteralPath $source -PathType Container)) { Stop-Step "LEGWORK_INSTALL_SOURCE is not a directory: $source" }
        Push-Location $source
        try {
            Invoke-PipInstall '.[mcp,import]'
            $installKind = 'local'
        } finally { Pop-Location }
    } else {
        $sourcePath = ''
        $git = Get-Command git -ErrorAction SilentlyContinue
        if ($null -ne $git) {
            Invoke-PipInstall "legwork-app[mcp,import] @ git+$RepoUrl@$Branch"
            $installKind = 'git'
        } else {
            $parts = ([uri]$RepoUrl).AbsolutePath.Trim('/').Split('/')
            if ($parts.Length -ne 2) { Stop-Step 'The repository URL must identify a GitHub owner and repository.' }
            $owner = $parts[0]
            $repo = $parts[1] -replace '\.git$', ''
            $archive = "https://github.com/$owner/$repo/archive/refs/heads/$Branch.zip"
            Invoke-PipInstall "legwork-app[mcp,import] @ $archive"
            $installKind = 'zip'
        }
    }
    if ($installKind -eq 'local' -and $null -ne $script:PreviousInstall -and $sourcePath -eq '') {
        $installKind = [string]$script:PreviousInstall.kind
        $sourcePath = [string]$script:PreviousInstall.source
    }
    $metadata = [ordered]@{ kind = $installKind; repo = $RepoUrl; branch = $Branch; installDir = $InstallDir; launcher = $Shim; pathAdded = $script:PathAdded; source = $sourcePath }
    $script:CurrentStep = 'install user launcher and update PATH'
    Write-Host 'Step 4/6: Install the user launcher and add its folder to your USER PATH if needed.'
    if ((Test-Path -LiteralPath $BinDir -PathType Container) -and -not (Test-Path -LiteralPath $Shim -PathType Leaf)) {
        $otherFiles = @(Get-ChildItem -LiteralPath $BinDir -Force)
        if ($otherFiles.Count -gt 0) { Stop-Step "Launcher folder contains unrecognized files: $BinDir" }
    }
    $shimText = "@echo off`r`n`"%~dp0..\venv\Scripts\legwork.exe`" %*`r`n"
    if (Test-Path -LiteralPath $Shim -PathType Leaf) {
        $oldShim = [System.IO.File]::ReadAllText($Shim, [System.Text.Encoding]::ASCII)
        if (-not [System.StringComparer]::Ordinal.Equals($oldShim, $shimText)) {
            Stop-Step "A different launcher already exists at $Shim"
        }
    } else {
        [System.IO.File]::WriteAllText($Shim, $shimText, [System.Text.Encoding]::ASCII)
    }
    if ($NoPath) {
        Write-Host 'USER PATH was not changed (-NoPath).'
        if ($null -eq $script:PreviousInstall) { $script:PathAdded = $false }
        Write-Host ('Add this folder to USER PATH manually if needed: ' + $BinDir)
    } else {
        $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
        $present = $false
        foreach ($entry in ($userPath -split ';')) {
            if ([string]::IsNullOrWhiteSpace($entry)) { continue }
            try {
                $left = [System.IO.Path]::GetFullPath($entry.Trim()).TrimEnd('\')
                $right = [System.IO.Path]::GetFullPath($BinDir).TrimEnd('\')
                if ([System.StringComparer]::OrdinalIgnoreCase.Equals($left, $right)) { $present = $true }
            } catch { }
        }
        if (-not $present) {
            $newPath = if ([string]::IsNullOrWhiteSpace($userPath)) { $BinDir } else { $userPath.TrimEnd(';') + ';' + $BinDir }
            [Environment]::SetEnvironmentVariable('Path', $newPath, 'User')
            $script:PathAdded = $true
            Write-Host 'Added the Legwork launcher folder to your USER PATH. Open a new terminal to use it.'
        } else {
            $script:PathAdded = $true
            Write-Host 'The Legwork launcher folder is already on your USER PATH.'
        }
    }
    $metadata['pathAdded'] = $script:PathAdded
    $metadata['source'] = $sourcePath
    if ($NoPath -and $null -ne $script:PreviousInstall) { $metadata['pathAdded'] = [bool]$script:PreviousInstall.pathAdded }
    if ($null -ne $script:PreviousInstall -and $script:PreviousInstall.kind -eq 'local' -and $sourcePath -eq '') {
        $metadata['kind'] = 'local'
        $metadata['source'] = $script:PreviousInstall.source
    }
    $metadataJson = $metadata | ConvertTo-Json
    [System.IO.File]::WriteAllText($Manifest, $metadataJson, (New-Object System.Text.UTF8Encoding($false)))

    $script:CurrentStep = 'create optional Start menu shortcut'
    Write-Host 'Step 5/6: Create the optional Start-menu shortcut.'
    if ($NoShortcut) {
        Write-Host 'Start-menu shortcut skipped (-NoShortcut).'
    } else {
        $programs = Split-Path -Parent $Shortcut
        New-Item -ItemType Directory -Force -Path $programs | Out-Null
        $shell = New-Object -ComObject WScript.Shell
        $link = $shell.CreateShortcut($Shortcut)
        $link.TargetPath = $Shim
        $link.Arguments = 'serve'
        $link.WorkingDirectory = $InstallDir
        $link.Description = 'Open the Legwork dashboard'
        $link.Save()
    }

    $script:CurrentStep = 'run doctor and open the demo'
    Write-Host 'Step 6/6: Run the offline install check, then offer the fictional demo.'
    & $script:Python.Exe -m legwork.cli doctor --offline
    if ($LASTEXITCODE -ne 0) { Stop-Step 'legwork doctor --offline reported a problem.' }
    $openDemo = $false
    if (-not $NoDemo) {
        if ($Yes -or -not (Test-Interactive)) {
            $openDemo = $true
        } else {
            try {
                $answer = Read-Host 'Open the demo with fictional data now? [Y/n]'
                $openDemo = $answer -notmatch '^(?i:n|no)$'
            } catch {
                $openDemo = $true
            }
        }
    }
    if ($openDemo) {
        $process = Start-Process -FilePath $Shim -ArgumentList @('demo') `
            -WorkingDirectory $InstallDir -PassThru
        if ($null -eq $process) { Stop-Step 'Could not start legwork demo.' }
        Write-Host 'Started legwork demo with fictional data; your browser should open shortly.'
    } else {
        Write-Host 'Demo skipped. You can open it later with: legwork demo'
    }
    Write-Host ''
    Write-Host 'Next: legwork serve  (open the dashboard and finish setup in your browser)'
    Write-Host '      legwork demo   (explore with fictional data)'
    Write-Host 'Uninstall: install.ps1 -Uninstall'
} catch {
    Write-Host ("Installer stopped during step '{0}': {1}" -f $script:CurrentStep, $_.Exception.Message) -ForegroundColor Red
    exit 1
}
