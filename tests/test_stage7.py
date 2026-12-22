"""第七阶段增量自检：验证打包后的 EXE 可独立启动、可写配置/数据库/日志。"""
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "build" / "dist" / "PythonControlCenter.exe"


def main():
    assert EXE.is_file(), f"未找到打包产物: {EXE}"
    print("EXE:", EXE, f"{EXE.stat().st_size / 1024 / 1024:.1f} MB")
    proc = subprocess.Popen(
        [str(EXE)],
        cwd=str(EXE.parent),
        creationflags=0x00000008 | 0x00000200,  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        close_fds=True,
    )
    try:
        deadline = time.time() + 40
        db_file = EXE.parent / "data" / "control_center.db"
        ready = False
        while time.time() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"EXE 提前退出，退出码 {proc.returncode}")
            if db_file.is_file() and (EXE.parent / "logs").is_dir() and (EXE.parent / "config").is_dir():
                ready = True
                break
            time.sleep(0.4)
        assert ready, "EXE 启动后未创建配置/数据库/日志目录"
        # 再给 3 秒确认 GUI 初始化完成未崩溃
        time.sleep(3)
        assert proc.poll() is None, f"EXE 运行后崩溃，退出码 {proc.returncode}"
        print("EXE RUNNING OK, PID:", proc.pid)
        print("DATA:", db_file, db_file.stat().st_size, "bytes")
        print("LOGS:", [p.name for p in (EXE.parent / "logs").rglob("*.log")])
        print("STAGE7 SELFTEST PASS")
    finally:
        # onefile 模式会派生 GUI 子进程，按进程树完整清理，避免残留后台窗口
        import psutil
        try:
            parent = psutil.Process(proc.pid)
            tree = [parent, *parent.children(recursive=True)]
            for p in reversed(tree):
                try:
                    p.terminate()
                except Exception:
                    pass
            gone, alive = psutil.wait_procs(tree, timeout=5)
            for p in alive:
                try:
                    p.kill()
                except Exception:
                    pass
        except Exception:
            if proc.poll() is None:
                proc.kill()


if __name__ == "__main__":
    main()
