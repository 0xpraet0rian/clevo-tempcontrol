$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = (Get-Command pythonw.exe).Source
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

function Register-Clevo($name, $script, $extra, $delaySec) {
    $arg = "`"$dir\$script`" $extra".Trim()
    $action = New-ScheduledTaskAction -Execute $py -Argument $arg -WorkingDirectory $dir
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    if ($delaySec -gt 0) { $trigger.Delay = "PT${delaySec}S" }
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
}

Register-Clevo "ClevoThermald" "clevo_thermald.py" "" 0
Register-Clevo "ClevoThermaldGui" "clevo_gui.pyw" "--minimized" 10

$lnk = (New-Object -ComObject WScript.Shell).CreateShortcut("$([Environment]::GetFolderPath('Desktop'))\Clevo Fan Control.lnk")
$lnk.TargetPath = $py
$lnk.Arguments = "`"$dir\clevo_gui.pyw`""
$lnk.WorkingDirectory = $dir
if (Test-Path "$dir\assets\icon.ico") { $lnk.IconLocation = "$dir\assets\icon.ico" }
$lnk.Save()

$running = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'clevo_thermald|clevo_gui' }
if (-not ($running | Where-Object { $_.CommandLine -match 'clevo_thermald' })) { Start-ScheduledTask -TaskName "ClevoThermald" }
if (-not ($running | Where-Object { $_.CommandLine -match 'clevo_gui' })) { Start-ScheduledTask -TaskName "ClevoThermaldGui" }
Write-Host "Installed: daemon + GUI start at logon (GUI minimized to tray). Desktop shortcut created."
