# Puts JARVIS on your desktop, and starts it with Windows if you like.
#
#   powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1 -StartWithWindows
#   powershell -ExecutionPolicy Bypass -File scripts\install_windows.ps1 -Remove
#
# It needs no administrator rights. -Remove deletes the two shortcuts and nothing else.

param(
    [switch] $StartWithWindows,
    [switch] $Remove,
    # Only for tests: other folders for the shortcuts.
    [string] $Desktop = [Environment]::GetFolderPath('Desktop'),
    [string] $Startup = [Environment]::GetFolderPath('Startup')
)
$ErrorActionPreference = 'Stop'

$root = Split-Path $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\pythonw.exe'
$desktopIcon = Join-Path $Desktop 'JARVIS.lnk'
$startupIcon = Join-Path $Startup 'JARVIS.lnk'

if ($Remove) {
    foreach ($icon in $desktopIcon, $startupIcon) {
        if (Test-Path -LiteralPath $icon) { Remove-Item -LiteralPath $icon }
    }
    Write-Host 'Removed the shortcuts. JARVIS and your data are still there.'
    exit
}
if (-not (Test-Path -LiteralPath $python)) {
    Write-Host 'Create the Python environment first. The README explains it under "Set up".'
    exit 1
}

function New-Shortcut([string] $path, [string] $more) {
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
    $shortcut.TargetPath = $python
    $shortcut.Arguments = "scripts\start_jarvis.pyw$more"
    $shortcut.WorkingDirectory = $root
    $shortcut.IconLocation = Join-Path $root 'frontend\icons\jarvis.ico'
    $shortcut.Description = 'Your personal AI assistant'
    $shortcut.Save()
}

New-Shortcut $desktopIcon ''
Write-Host 'JARVIS is on your desktop.'
if ($StartWithWindows) {
    New-Shortcut $startupIcon ' --quiet'
    Write-Host 'It starts by itself when you sign in to Windows.'
}

# On a second drive, Windows lets every account of the computer read new files.
# These two hold your conversations and your secret, so only you may open them.
$me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
foreach ($name in 'data', '.env') {
    $path = Join-Path $root $name
    if (Test-Path -LiteralPath $path) {
        $rights = if ($name -eq 'data') { '(OI)(CI)F' } else { 'F' }
        icacls $path /inheritance:r /grant:r "*${me}:$rights" "*S-1-5-18:$rights" "*S-1-5-32-544:$rights" /q | Out-Null
        if ($LASTEXITCODE -ne 0) { Write-Host "Could not protect $name. Other accounts of this computer may be able to read it." }
    }
}
