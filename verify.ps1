$ErrorActionPreference="Stop"
pwsh -NoProfile -File .\build.ps1 *> build-final.log
if($LASTEXITCODE -ne 0){Get-Content build-final.log -Tail 20; throw "build failed"}
$log=Join-Path $PWD ("test-"+[guid]::NewGuid().ToString()+".log")
$proc=Start-Process -PassThru -WindowStyle Hidden -FilePath .\dist\DistillWechat.exe -ArgumentList "--test $args `"$log`""
if(!$proc.WaitForExit(60000)){throw "test timeout"}
Get-Content $log -Encoding UTF8
if((Get-Content $log -Raw -Encoding UTF8) -notlike '*GUI OK*'){throw 'test failed'}
