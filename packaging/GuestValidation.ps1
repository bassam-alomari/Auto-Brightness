param(
 [switch]$CheckTrayUpgrade,
 [switch]$CheckInAppUpgrade,
 [ValidatePattern('^\d+\.\d+\.\d+$')][string]$PreviousVersionRequired,
 [ValidatePattern('^\d+\.\d+\.\d+$')][string]$ExpectedVersion
)
$ErrorActionPreference='Stop'
if($PSScriptRoot -ne 'C:\AutoBrightnessInput\packaging'){throw 'Run only in the prepared validation Sandbox'}
$inputRoot='C:\AutoBrightnessInput'
$results='C:\AutoBrightnessResults'
$log=Join-Path $results ('guest-'+(Get-Date -Format yyyyMMdd-HHmmss)+'.txt')
Start-Transcript -LiteralPath $log
try{
 if($CheckTrayUpgrade -and $CheckInAppUpgrade){throw 'Choose one upgrade mode.'}
 if($CheckTrayUpgrade -or $CheckInAppUpgrade){
  if(!$ExpectedVersion){throw 'Pass -ExpectedVersion for the staged installer.'}
  $installed=Join-Path $env:LOCALAPPDATA 'Programs\AutoBrightness\AutoBrightness.exe'
  $settings=Join-Path $env:LOCALAPPDATA 'RoomBrightness\settings.json'
  $setup=Join-Path $inputRoot "dist\AutoBrightness-$ExpectedVersion-Setup.exe"
  if($CheckTrayUpgrade -and !(Test-Path -LiteralPath $setup)){throw 'Expected installer is not staged.'}
  $old=@(Get-Process -Name AutoBrightness -ErrorAction SilentlyContinue | Where-Object Path -eq $installed)
  if($old.Count -ne 1){throw 'Leave exactly one installed Auto Brightness instance running in the tray.'}
  if($CheckTrayUpgrade -and $old[0].MainWindowHandle -ne [IntPtr]::Zero){throw 'Close the application window to the tray first.'}
  $previousVersion=(& $installed --version | Out-String).Trim()
  if($LASTEXITCODE -ne 0 -or $previousVersion -notmatch '^\d+\.\d+\.\d+$' -or $previousVersion -eq $ExpectedVersion){throw 'Install a distinct previous version first.'}
  if($PreviousVersionRequired -and $previousVersion -ne $PreviousVersionRequired){throw "Expected previous version $PreviousVersionRequired, got $previousVersion."}
  $before=Get-Content -Raw -LiteralPath $settings | ConvertFrom-Json
  if($null -eq $before.low -or $null -eq $before.high){throw 'Save the test brightness limits before upgrading.'}
  if($CheckInAppUpgrade){
   Write-Host 'In the installed app, open Session and updates, check and download the update, then choose Install and restart. Accept the Setup prompt.'
   if(!$old[0].WaitForExit(300000)){throw 'The in-app update did not close the previous process.'}
   $restarted=$null
   for($attempt=0;$attempt -lt 180 -and !$restarted;$attempt++){
    Start-Sleep -Seconds 1
    $restarted=Get-Process -Name AutoBrightness -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $installed -and $_.Id -ne $old[0].Id -and $_.MainWindowHandle -ne [IntPtr]::Zero } | Select-Object -First 1
   }
   if(!$restarted){throw 'The in-app update did not restart the installed app.'}
  }else{
   Write-Host 'Accept the Setup prompt, then exit Auto Brightness from the tray.'
   $setupProcess=Start-Process -FilePath $setup -ArgumentList @('--wait-pid', $old[0].Id, '--restart') -PassThru
   if(!$setupProcess.WaitForExit(180000)){throw 'Installer did not exit within three minutes.'}
  }
  $old[0].Refresh()
  if(!$old[0].HasExited){throw 'The old instance was not exited from the tray.'}
  $actual=(& $installed --version | Out-String).Trim()
  if($LASTEXITCODE -ne 0 -or $actual -ne $ExpectedVersion){throw "Unexpected installed version: $actual"}
  $after=Get-Content -Raw -LiteralPath $settings | ConvertFrom-Json
  if($after.low -ne $before.low -or $after.high -ne $before.high){throw 'Saved brightness limits changed.'}
  foreach($key in @('brightness_curve','custom_points','display_target','display_profiles')){
   if((ConvertTo-Json -InputObject $before.$key -Depth 32 -Compress) -cne (ConvertTo-Json -InputObject $after.$key -Depth 32 -Compress)){throw "Saved setting changed: $key"}
  }
  $restarted=$null
  for($attempt=0;$attempt -lt 20 -and !$restarted;$attempt++){
   Start-Sleep -Seconds 1
   $restarted=Get-Process -Name AutoBrightness -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $installed -and $_.MainWindowHandle -ne [IntPtr]::Zero } | Select-Object -First 1
  }
  if(!$restarted){throw 'Setup did not restart the installed desktop app.'}
  $backup=Join-Path ((Split-Path $installed -Parent)+'-previous') 'AutoBrightness.exe'
  $backupVersion=(& $backup --version | Out-String).Trim()
  if($LASTEXITCODE -ne 0 -or $backupVersion -ne $previousVersion){throw 'Installed backup does not match the previous version.'}
  Write-Output "TRAY UPGRADE PASSED: restarted $actual; backup $backupVersion and saved brightness limits preserved."
  return
 }
 $core=Join-Path $inputRoot 'build\validation\InstallCoreTests.exe'
 & $core $env:TEMP
 if($LASTEXITCODE -ne 0){throw 'Install core checks failed'}
 $app=Join-Path $inputRoot 'dist\AutoBrightness\AutoBrightness.exe'
 & $app --version
 if($LASTEXITCODE -ne 0){throw 'Version check failed'}
 & $app --self-test
 if($LASTEXITCODE -ne 0){throw 'Desktop smoke check failed'}
 @'
AUTOMATED GUEST CHECKS COMPLETE. Remaining manual VM acceptance checks:
1. If build\validation\PreviousSetup.exe exists, install it inside this Sandbox first.
2. Before upgrading, open the previous app and choose Close to leave it running
   in the tray. In guest PowerShell run:
   C:\AutoBrightnessInput\packaging\GuestValidation.ps1 -CheckTrayUpgrade -ExpectedVersion <candidate>
   For an in-app update in a network-enabled Sandbox, use -CheckInAppUpgrade
   -PreviousVersionRequired 0.11.18 and -ExpectedVersion <candidate> instead.
   Accept Setup, then use Exit from the tray menu. The script checks that Setup
   installed the expected version and preserved your chosen brightness limits.
3. Verify current version, Start-menu/Desktop shortcuts and Windows uninstall registration.
4. Change a harmless preference, Exit, reopen and verify persistence (do not start camera).
5. Update an installed previous copy; verify preferences and previous-version backup.
6. Stop, select Return to previous installed version and confirm. Verify version/shortcuts.
7. Reinstall current, then run Uninstall. Verify app and previous folder removed, preferences retained.
8. Save observations in this results folder. Do not mark these steps passed unless performed.
Network, camera and microphone are disabled. Hardware support/live downloads require separate explicit tests.
'@ | Set-Content -LiteralPath (Join-Path $results 'MANUAL-ACCEPTANCE.txt') -Encoding UTF8
 Write-Output 'Guest smoke/core checks passed. Manual installed-app acceptance remains pending.'
}finally{Stop-Transcript}
