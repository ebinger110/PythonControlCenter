"""执行 PyInstaller 打包，输出 build/dist/PythonControlCenter.exe。"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
sys.path.insert(0, str(ROOT))


def main() -> int:
    # 确保临时目录与缓存全部位于 G 盘，不写入 C 盘
    os.environ["TMP"] = "G:\\Temp"
    os.environ["TEMP"] = "G:\\Temp"
    os.environ["PYINSTALLER_CACHE_DIR"] = "G:\\Temp\\pyinstaller_cache"
    os.environ["PYINSTALLER_CONFIG_DIR"] = "G:\\Temp\\pyinstaller_config"
    os.environ["XDG_CACHE_HOME"] = "G:\\Temp\\xdg_cache"
    # 打包中间产物放 G 盘临时目录，不污染项目 build/，结束后自动清理
    workpath = Path("G:/Temp/pcc_build_tmp")
    workpath.mkdir(parents=True, exist_ok=True)
    from PyInstaller.__main__ import run
    try:
        run([
            str(BUILD / "PythonControlCenter.spec"),
            "--distpath", str(BUILD / "dist"),
            "--workpath", str(workpath),
            "--noconfirm",
            "--clean",
        ])
    finally:
        shutil.rmtree(workpath, ignore_errors=True)
    exe = BUILD / "dist" / "PythonControlCenter.exe"
    if exe.is_file():
        print("BUILD OK:", exe, f"{exe.stat().st_size / 1024 / 1024:.1f} MB")
        return 0
    print("BUILD FAILED: exe not found")
    return 1


if __name__ == "__main__":
    sys.exit(main())
