# opsbox 一键打包（PowerShell）
# 用法:  powershell -ExecutionPolicy Bypass -File .\build.ps1
$ErrorActionPreference = "Stop"

$python = "python"
if ($args.Count -ge 1) { $python = $args[0] }

Write-Host "[1/2] 生成图标..." -ForegroundColor Cyan
& $python make_icon.py

Write-Host "[2/2] PyInstaller 打包..." -ForegroundColor Cyan
& $python -m PyInstaller --noconfirm --clean --onefile --console `
    --name opsbox --icon opsbox.ico --version-file version_info.txt `
    --exclude-module tkinter --exclude-module unittest --exclude-module pydoc `
    --distpath dist --workpath build main.py

$exe = Join-Path $PSScriptRoot "dist\opsbox.exe"
if (Test-Path $exe) {
    $size = [math]::Round((Get-Item $exe).Length / 1MB, 2)
    Write-Host "[OK] 打包完成: $exe ($size MB)" -ForegroundColor Green
} else {
    Write-Host "[ERROR] 未找到 $exe" -ForegroundColor Red
    exit 1
}
