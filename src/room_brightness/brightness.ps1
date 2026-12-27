param([ValidateSet('read','set','worker')][string]$Action='read',[int]$Value=40)
$ErrorActionPreference='Stop'
function Invoke-BrightnessRequest([string]$Action,[int]$Value) {
 $b=@(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness | Where-Object Active)
 if($b.Count -ne 1){throw 'Expected one active internal display'}
 if($Action -eq 'set'){
  if($Value -lt 0 -or $Value -gt 100){throw 'Brightness outside safe range'}
  $m=Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | Where-Object InstanceName -eq $b[0].InstanceName
  if(!$m){throw 'Brightness control unavailable'}
  $r=Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{Timeout=[uint32]1;Brightness=[byte]$Value}
  # Some providers omit ReturnValue. Missing status is not proof of failure
  # or success: always confirm the actual display brightness below.
  if($null -ne $r.ReturnValue -and $r.ReturnValue -ne 0){throw "WmiSetBrightness returned error code $($r.ReturnValue)"}
  $deadline=[DateTime]::UtcNow.AddSeconds(4)
  do {
   Start-Sleep -Milliseconds 200
   $actual=@(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness | Where-Object InstanceName -eq $b[0].InstanceName)
   if($actual.Count -ne 1 -or $null -eq $actual[0].CurrentBrightness){throw 'Brightness readback unavailable'}
   if([int]$actual[0].CurrentBrightness -eq $Value){
    Write-Output ([int]$actual[0].CurrentBrightness)
    return
   }
  } while([DateTime]::UtcNow -lt $deadline)
  throw "Brightness readback mismatch: requested $Value%, received $($actual[0].CurrentBrightness)%"
 }
 if($null -eq $b[0].CurrentBrightness){throw "Brightness readback unavailable"}
 Write-Output ([int]$b[0].CurrentBrightness)
}
if($Action -eq 'worker'){
 while($null -ne ($line=[Console]::ReadLine())){
  try {
   $request=[int]$line
   $result=if($request -eq -1){Invoke-BrightnessRequest 'read' 0}else{Invoke-BrightnessRequest 'set' $request}
   [Console]::WriteLine("OK|$result")
  } catch {
   [Console]::WriteLine("ERROR|"+($_.Exception.Message -replace '[\r\n]+',' '))
  }
 }
} else {
 try {Invoke-BrightnessRequest $Action $Value}
 catch {[Console]::Error.WriteLine($_.Exception.Message);exit 1}
}
