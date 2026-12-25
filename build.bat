@echo off
rem ============================================================
rem  opsbox 一键打包脚本（Windows / Python 3.9+）
rem  产出:
rem    dist\opsbox.exe      控制台版（全部 CLI 子命令 + opsbox gui）
rem    dist\opsbox-gui.exe  图形界面版（双击即开，无控制台窗口）
rem  用法: build.bat            (默认用 python)
rem        build.bat py.exe     (指定解释器)
rem ============================================================
setlocal
set PY=python
if not "%~1"=="" set PY=%~1

%PY% make_icon.py || goto :err

echo [1/2] 打包命令行版 opsbox.exe ...
%PY% -m PyInstaller --noconfirm --clean --onefile --console ^
  --name opsbox --icon opsbox.ico --version-file version_info.txt ^
  --exclude-module unittest --exclude-module pydoc ^
  --distpath dist --workpath build main.py || goto :err

echo [2/2] 打包图形界面版 opsbox-gui.exe ...
%PY% -m PyInstaller --noconfirm --clean --onefile --noconsole ^
  --name opsbox-gui --icon opsbox.ico --version-file version_info.txt ^
  --add-data "opsbox.ico;." ^
  --exclude-module unittest --exclude-module pydoc ^
  --distpath dist --workpath build main_gui.py || goto :err

echo.
echo [OK] 打包完成:
dir /b "%~dp0dist\opsbox.exe" "%~dp0dist\opsbox-gui.exe"
exit /b 0

:err
echo [ERROR] 打包失败，请检查上面的日志
exit /b 1
