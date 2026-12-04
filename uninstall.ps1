foreach ($t in "ClevoThermaldGui", "ClevoThermald") {
    Stop-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $t -Confirm:$false -ErrorAction SilentlyContinue
}
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'clevo_thermald|clevo_gui' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Remove-Item "$([Environment]::GetFolderPath('Desktop'))\Clevo Fan Control.lnk" -ErrorAction SilentlyContinue
Set-Location (Split-Path -Parent $MyInvocation.MyCommand.Path)
python auto_fans.py
Write-Host "Removed. Fans are back on EC automatic control."
