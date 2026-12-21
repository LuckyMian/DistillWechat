$ErrorActionPreference='Stop'
$p=Join-Path $PSScriptRoot ".conda"
$py="$p\python.exe"
function Invoke-ProjectPython {
if(!(Test-Path "$p\conda-meta" -PathType Container) -or !(Test-Path $py -PathType Leaf) -or ((Get-Item -Force $p).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'invalid environment'}
$actual=& $py -I -c "import sys;print(sys.prefix)"
if($LASTEXITCODE -ne 0 -or $actual -ne $p){throw "prefix mismatch $actual"}
Write-Host "prefix=$actual"
& $py -I @args
if($LASTEXITCODE -ne 0){throw "failed $LASTEXITCODE"}
}
