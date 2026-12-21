param([ValidateRange(0,60)][int]$Seconds=0,[switch]$Poll)
$ErrorActionPreference='Stop'
if ((Get-FileHash 'D:\Src\env\Python env.md').Hash -ne 'B865782EF4766DA0A31AD09BA4B44A415574E82711A792DE6B3F092293B4C584'){throw 'rules changed'}
. "$PSScriptRoot\ProjectPython.ps1"
Invoke-ProjectPython --version
$wx=@(Get-Process Weixin | Where-Object MainWindowHandle -ne 0)
if($wx.Count -ne 1){throw 'window unavailable'}
$wx=$wx[0]
$code=Get-Content -Raw -Encoding UTF8 "$PSScriptRoot\probe.py"
$info=[Diagnostics.ProcessStartInfo]::new($py,"-I -u - $($wx.MainWindowHandle) $($wx.Id) $Seconds $Poll")
$info.WorkingDirectory=$PSScriptRoot
$info.UseShellExecute=$false
$info.CreateNoWindow=$true
$info.RedirectStandardInput=$info.RedirectStandardOutput=$info.RedirectStandardError=$true
$t=[Diagnostics.Process]::Start($info)
try{
$stdout=$t.StandardOutput.ReadToEndAsync()
$stderr=$t.StandardError.ReadToEndAsync()
$t.StandardInput.WriteLine($code.Replace("微信","\u5fae\u4fe1"))
$t.StandardInput.Close()
if(!$t.WaitForExit(9000 + 1000*$Seconds)){ $t.Kill(); $t.WaitForExit(); 'timeout' }
$stdout.Result -split "`n" | Where-Object {$_ -match '^probe '}
"exit=$($t.ExitCode)"
if($t.ExitCode -ne 0){$stderr.Result -split "`n" | Where-Object {$_ -match '^[a-zA-Z.]+Error:'} | ForEach-Object {($_ -split ':')[0]}}
}finally{
if(!$t.HasExited){$t.Kill();$t.WaitForExit()}
"remaining=$(@(Get-Process -Id $t.Id -ErrorAction SilentlyContinue).Count)"
"responding=$((Get-Process -Id $wx.Id).Responding)"
}
exit $t.ExitCode
