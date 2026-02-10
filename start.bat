@echo off
chcp 65001 >nul
REM ============================================================================
REM AutoPaper Hunter — Windows 一键启动脚本
REM 自动创建 venv、安装依赖、初始化数据文件、启动后端和前端
REM ============================================================================

setlocal enabledelayedexpansion

echo.
echo ========================================
echo   AutoPaper Hunter — 启动中...
echo ========================================
echo.

set "PROJECT_ROOT=%~dp0"
set "PROJECT_ROOT=%PROJECT_ROOT:~0,-1%"
set "VENV_DIR=%PROJECT_ROOT%\venv"
set "DATA_DIR=%PROJECT_ROOT%\backend\data"
set "PAPERS_DIR=%PROJECT_ROOT%\papers"

REM ============================================================================
REM 1. Python 虚拟环境
REM ============================================================================
if not exist "%VENV_DIR%" (
    echo [INFO]  创建 Python 虚拟环境...
    python -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo [ERROR] 创建虚拟环境失败，请确保已安装 Python
        pause
        exit /b 1
    )
    echo [OK]    虚拟环境已创建: %VENV_DIR%
) else (
    echo [OK]    虚拟环境已存在: %VENV_DIR%
)

echo [INFO]  激活虚拟环境...
call "%VENV_DIR%\Scripts\activate.bat"
echo [OK]    虚拟环境已激活

REM ============================================================================
REM 2. 安装 Python 依赖
REM ============================================================================
echo [INFO]  安装 Python 依赖...
pip install -q -r "%PROJECT_ROOT%\backend\requirements.txt"
if errorlevel 1 (
    echo [ERROR] Python 依赖安装失败
    pause
    exit /b 1
)
echo [OK]    Python 依赖安装完成

REM ============================================================================
REM 3. 安装前端依赖
REM ============================================================================
echo [INFO]  安装前端 npm 依赖...
cd /d "%PROJECT_ROOT%\frontend"
call npm install --silent
if errorlevel 1 (
    echo [ERROR] 前端依赖安装失败
    pause
    exit /b 1
)
echo [OK]    前端依赖安装完成
cd /d "%PROJECT_ROOT%"

REM ============================================================================
REM 4. 初始化数据文件
REM ============================================================================
echo [INFO]  初始化数据目录和文件...

if not exist "%DATA_DIR%" mkdir "%DATA_DIR%"
if not exist "%PAPERS_DIR%" mkdir "%PAPERS_DIR%"

if not exist "%DATA_DIR%\metadata.json" (
    echo []> "%DATA_DIR%\metadata.json"
    echo [OK]    已创建: metadata.json
)
if not exist "%DATA_DIR%\dedup.json" (
    echo {"downloaded_dois": [], "last_updated": null}> "%DATA_DIR%\dedup.json"
    echo [OK]    已创建: dedup.json
)
if not exist "%DATA_DIR%\failed_downloads.json" (
    echo []> "%DATA_DIR%\failed_downloads.json"
    echo [OK]    已创建: failed_downloads.json
)
if not exist "%DATA_DIR%\subscriptions.json" (
    echo []> "%DATA_DIR%\subscriptions.json"
    echo [OK]    已创建: subscriptions.json
)
if not exist "%DATA_DIR%\tasks.json" (
    echo []> "%DATA_DIR%\tasks.json"
    echo [OK]    已创建: tasks.json
)
if not exist "%DATA_DIR%\update_log.json" (
    echo []> "%DATA_DIR%\update_log.json"
    echo [OK]    已创建: update_log.json
)

echo [OK]    数据文件初始化完成

REM ============================================================================
REM 5. 启动后端和前端
REM ============================================================================
echo.
echo ========================================
echo   AutoPaper Hunter 正在启动服务...
echo ========================================
echo.

echo [INFO]  启动后端服务 (uvicorn :8000)...
start "AutoPaper-Backend" cmd /k "cd /d "%PROJECT_ROOT%" && call "%VENV_DIR%\Scripts\activate.bat" && uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload"

echo [INFO]  启动前端服务 (vite :5173)...
start "AutoPaper-Frontend" cmd /k "cd /d "%PROJECT_ROOT%\frontend" && npm run dev"

echo.
echo ========================================
echo   AutoPaper Hunter 已就绪！
echo ========================================
echo.
echo   后端 API:  http://localhost:8000
echo   API 文档:  http://localhost:8000/docs
echo   前端界面:  http://localhost:5173
echo.
echo   关闭服务请直接关闭对应的命令行窗口
echo.

pause
