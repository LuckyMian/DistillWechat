. "$PSScriptRoot\ProjectPython.ps1"
Set-Location -LiteralPath $PSScriptRoot
Invoke-ProjectPython -c "import sys; print(sys.version)"
$windowed=Join-Path $p 'pythonw.exe'
$app=Join-Path $PSScriptRoot 'app.py'
function Get-PanelRestartEvent($processId){
    $signal=$null
    if([Threading.EventWaitHandle]::TryOpenExisting("DistillWechatRestart-$processId",[ref]$signal)){
        return $signal
    }
}
$old=Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | Where-Object {
    $_.ExecutablePath -eq $windowed -and $_.CommandLine.Contains('"' + $app + '"')
}
foreach($item in $old){
    $proc=Get-Process -Id $item.ProcessId -ErrorAction SilentlyContinue
    if(!$proc){continue}
    $signal=Get-PanelRestartEvent $proc.Id
    if($signal){
        try {$requested=$signal.Set()} finally {$signal.Dispose()}
    }else{
        $requested=$proc.CloseMainWindow()
    }
    if(!$requested -or !$proc.WaitForExit(15000)){
        throw '旧窗口未能正常关闭，请先完成弹窗操作。'
    }
}
if(Get-Process DistillWechat -ErrorAction SilentlyContinue | Where-Object Path -eq "$PSScriptRoot\dist\DistillWechat.exe"){
    throw '请先退出正在运行的旧版 DistillWechat.exe。'
}
$desk=Start-Process -FilePath $windowed -WorkingDirectory $PSScriptRoot -ArgumentList ('-E -s "' + $app + '"') -WindowStyle Normal -PassThru
for($attempt=0; $attempt -lt 80; $attempt++){
    Start-Sleep -Milliseconds 250
    $desk.Refresh()
    if($desk.HasExited){throw '程序提前退出，请检查项目环境。'}
    if($desk.MainWindowHandle -ne 0){return}
    $signal=Get-PanelRestartEvent $desk.Id
    if($signal){$signal.Dispose();return}
}
throw '未检测到程序主窗口，请检查启动状态。'
