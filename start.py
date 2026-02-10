#!/usr/bin/env python3
"""
AutoPaper Hunter — 跨平台启动脚本
自动创建 venv、安装依赖、初始化数据文件、启动后端和前端
"""

import os
import sys
import json
import subprocess
import signal
import platform
from pathlib import Path

# 项目根目录
PROJECT_ROOT = Path(__file__).parent.resolve()
VENV_DIR = PROJECT_ROOT / "venv"
DATA_DIR = PROJECT_ROOT / "backend" / "data"
PAPERS_DIR = PROJECT_ROOT / "papers"

# 子进程
processes = []


def info(msg):
    print(f"\033[94m[INFO]\033[0m  {msg}")


def success(msg):
    print(f"\033[92m[OK]\033[0m    {msg}")


def error(msg):
    print(f"\033[91m[ERROR]\033[0m {msg}")


def get_python_executable():
    """获取虚拟环境中的 Python 路径"""
    if platform.system() == "Windows":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def get_pip_executable():
    """获取虚拟环境中的 pip 路径"""
    if platform.system() == "Windows":
        return VENV_DIR / "Scripts" / "pip.exe"
    return VENV_DIR / "bin" / "pip"


def cleanup(signum=None, frame=None):
    """清理：停止所有子进程"""
    print("\n")
    info("正在停止服务...")
    for proc in processes:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
    success("所有服务已停止，再见！")
    sys.exit(0)


def create_venv():
    """创建虚拟环境"""
    if not VENV_DIR.exists():
        info("创建 Python 虚拟环境...")
        subprocess.run([sys.executable, "-m", "venv", str(VENV_DIR)], check=True)
        success(f"虚拟环境已创建: {VENV_DIR}")
    else:
        success(f"虚拟环境已存在: {VENV_DIR}")


def install_python_deps():
    """安装 Python 依赖"""
    info("安装 Python 依赖...")
    pip = get_pip_executable()
    req_file = PROJECT_ROOT / "backend" / "requirements.txt"
    subprocess.run([str(pip), "install", "-q", "-r", str(req_file)], check=True)
    success("Python 依赖安装完成")


def install_frontend_deps():
    """安装前端依赖"""
    info("安装前端 npm 依赖...")
    frontend_dir = PROJECT_ROOT / "frontend"
    subprocess.run(["npm", "install", "--silent"], cwd=frontend_dir, check=True, shell=(platform.system() == "Windows"))
    success("前端依赖安装完成")


def init_data_files():
    """初始化数据文件"""
    info("初始化数据目录和文件...")
    
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PAPERS_DIR.mkdir(parents=True, exist_ok=True)
    
    files = {
        "metadata.json": [],
        "dedup.json": {"downloaded_dois": [], "last_updated": None},
        "failed_downloads.json": [],
        "subscriptions.json": [],
        "tasks.json": [],
        "update_log.json": [],
    }
    
    for filename, content in files.items():
        filepath = DATA_DIR / filename
        if not filepath.exists():
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(content, f)
            success(f"已创建: {filename}")
    
    success("数据文件初始化完成")


def start_backend():
    """启动后端服务"""
    info("启动后端服务 (uvicorn :8000)...")
    python = get_python_executable()
    proc = subprocess.Popen(
        [str(python), "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"],
        cwd=PROJECT_ROOT
    )
    processes.append(proc)
    success(f"后端已启动 (PID: {proc.pid})")


def start_frontend():
    """启动前端服务"""
    info("启动前端服务 (vite :5173)...")
    frontend_dir = PROJECT_ROOT / "frontend"
    proc = subprocess.Popen(
        ["npm", "run", "dev"],
        cwd=frontend_dir,
        shell=(platform.system() == "Windows")
    )
    processes.append(proc)
    success(f"前端已启动 (PID: {proc.pid})")


def main():
    print()
    print("\033[96m========================================\033[0m")
    print("\033[96m  AutoPaper Hunter — 启动中...\033[0m")
    print("\033[96m========================================\033[0m")
    print()
    
    # 注册信号处理
    signal.signal(signal.SIGINT, cleanup)
    signal.signal(signal.SIGTERM, cleanup)
    
    try:
        # 1. 创建虚拟环境
        create_venv()
        
        # 2. 安装 Python 依赖
        install_python_deps()
        
        # 3. 安装前端依赖
        install_frontend_deps()
        
        # 4. 初始化数据文件
        init_data_files()
        
        # 5. 启动后端
        start_backend()
        
        # 6. 启动前端
        start_frontend()
        
        # 就绪提示
        print()
        print("\033[96m========================================\033[0m")
        print("\033[92m  AutoPaper Hunter 已就绪！\033[0m")
        print("\033[96m========================================\033[0m")
        print()
        print("  \033[94m后端 API:\033[0m  http://localhost:8000")
        print("  \033[94mAPI 文档:\033[0m  http://localhost:8000/docs")
        print("  \033[94m前端界面:\033[0m  http://localhost:5173")
        print()
        print("  按 \033[93mCtrl+C\033[0m 停止所有服务")
        print()
        
        # 等待子进程
        for proc in processes:
            proc.wait()
            
    except subprocess.CalledProcessError as e:
        error(f"命令执行失败: {e}")
        cleanup()
    except Exception as e:
        error(f"发生错误: {e}")
        cleanup()


if __name__ == "__main__":
    main()
