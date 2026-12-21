param([string]$OutputDir="dist")
. "$PSScriptRoot\ProjectPython.ps1"
Invoke-ProjectPython --version
$env:PATH="$p\Library\bin;$p;$env:PATH"
Invoke-ProjectPython -m PyInstaller --distpath $OutputDir --clean --noconfirm --onefile --windowed --name DistillWechat --collect-data qt_material --collect-data rapidocr_onnxruntime --collect-all windows_capture --collect-all uiautomation --collect-binaries onnxruntime --hidden-import win32timezone --log-level WARN app.py
