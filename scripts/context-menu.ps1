param(
    [Parameter(Mandatory = $true)][string]$Launcher,
    [string]$Icon = 'cmd.exe',
    [switch]$Remove
)
# Adds (or removes) "Open FreeCode here" to the Explorer right-click menu for folders and folder backgrounds.
# Only touches HKEY_CURRENT_USER, so no administrator rights are needed.
$keys = @(
    'HKCU:\Software\Classes\Directory\Background\shell\FreeCode',
    'HKCU:\Software\Classes\Directory\shell\FreeCode'
)
if ($Remove) {
    foreach ($k in $keys) { if (Test-Path $k) { Remove-Item -Path $k -Recurse -Force } }
    Write-Host '  Removed the right-click menu entry.'
    exit 0
}
$command = 'cmd.exe /k cd /d "%V" && "' + $Launcher + '"'
foreach ($k in $keys) {
    New-Item -Path $k -Force | Out-Null
    Set-ItemProperty -Path $k -Name '(default)' -Value 'Open FreeCode here'
    Set-ItemProperty -Path $k -Name 'Icon' -Value $Icon
    New-Item -Path "$k\command" -Force | Out-Null
    Set-ItemProperty -Path "$k\command" -Name '(default)' -Value $command
}
Write-Host '  Added "Open FreeCode here" to the folder right-click menu.'
Write-Host '  (On Windows 11 it is under "Show more options".)'
