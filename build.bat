@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo [1/2] 安装依赖...
python -m pip install -r requirements.txt || goto :err

echo [1.5/3] 生成图标（仓库里不放二进制，图标脚本现画）...
if not exist assets\icon.ico (
  python assets\make_icon.py || goto :err
)

echo [2/2] 打包单文件 exe...
python -m PyInstaller --noconfirm --onefile --windowed --clean ^
  --name ShenXunAgent ^
  --icon assets\icon.ico ^
  --add-data "assets;assets" ^
  --collect-submodules smolagents ^
  --collect-data smolagents ^
  --hidden-import smolagents ^
  --exclude-module tkinter ^
  --exclude-module unittest ^
  main.py || goto :err

echo.
echo [3/3] 把内置运行库放到 exe 旁边...
if exist runtime (
  if not exist dist\runtime xcopy runtime dist\runtime /E /I /Q >nul
  echo 已就绪：dist\runtime
) else (
  echo 没找到 runtime 目录，跳过（run_python 会退回系统 Python）。
)

echo.
echo 打包完成：%~dp0dist\ShenXunAgent.exe
echo 别忘了把 llama\llama-server.exe 和 exe 放在一起。
pause
exit /b 0

:err
echo.
echo 打包失败，看上面的报错。
pause
exit /b 1
