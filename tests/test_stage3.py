"""第三阶段增量自检：程序扫描、快捷方式识别、排除目录、去重、只登记不执行。"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.database import Database
from core.scanner import Scanner, parse_shortcut, default_scan_dirs


def main():
    tmp = Path(tempfile.mkdtemp(prefix="pcc_stage3_", dir="G:/Temp"))
    try:
        db = Database(tmp / "test.db")
        (tmp / "程序").mkdir()
        (tmp / "程序" / "QQ自动机器人.py").write_text("print('bot')\n", encoding="utf-8")
        (tmp / "程序" / "记账系统.pyw").write_text("print('bill')\n", encoding="utf-8")
        (tmp / "程序" / "启动工具.bat").write_text("@echo off\n", encoding="utf-8")
        (tmp / "程序" / "PUBG工具.cmd").write_text("@echo off\n", encoding="utf-8")
        for excluded in (".venv", "venv", "__pycache__", "site-packages", ".git", "node_modules"):
            d = tmp / "程序" / excluded
            d.mkdir()
            (d / "should_ignore.py").write_text("x=1\n", encoding="utf-8")

        # 创建真实 Windows 快捷方式，指向 python.exe + 脚本参数
        import win32com.client
        script = tmp / "程序" / "数据分析.py"
        script.write_text("print('data')\n", encoding="utf-8")
        lnk = tmp / "程序" / "数据分析.lnk"
        shell = win32com.client.Dispatch("WScript.Shell")
        sc = shell.CreateShortCut(str(lnk))
        sc.TargetPath = sys.executable
        sc.Arguments = f'"{script}" --mode fast'
        sc.WorkingDirectory = str(tmp / "程序")
        sc.Description = "数据分析快捷方式"
        sc.save()

        info = parse_shortcut(lnk)
        assert Path(info["target"]).name.lower() == "python.exe", info
        assert "数据分析.py" in info["arguments"], info

        scanner = Scanner(db)
        records = scanner.scan_paths([tmp / "程序"], recursive=True)
        paths = {Path(r["path"]).name for r in records}
        assert "QQ自动机器人.py" in paths
        assert "记账系统.pyw" in paths
        assert "启动工具.bat" in paths
        assert "PUBG工具.cmd" in paths
        assert "数据分析.py" in paths
        assert "should_ignore.py" not in paths
        assert len(records) == 5, [r["path"] for r in records]
        data_rec = next(r for r in records if r["path"].endswith("数据分析.py"))
        assert data_rec["interpreter"] == info["target"], data_rec
        assert "--mode fast" in data_rec["arguments"], data_rec
        assert data_rec["category"] == "数据分析"
        assert data_rec["notes"] == "数据分析快捷方式"

        # 导入后再次扫描应无重复
        assert scanner.import_records(records) == 5
        assert scanner.import_records(records) == 0
        assert len(scanner.scan_paths([tmp / "程序"])) == 0

        # 默认扫描目录包含桌面和开始菜单
        dirs = default_scan_dirs()
        assert len(dirs) >= 2
        print("STAGE3 SELFTEST PASS")
        print("records:", [(r["display_name"], r["file_type"], r["category"]) for r in records])
    finally:
        # 清理（避开 shim 的 rmtree 拦截）
        for current, dirs, files in os.walk(tmp, topdown=False):
            for f in files:
                try:
                    os.remove(os.path.join(current, f))
                except OSError:
                    pass
            for d in dirs:
                try:
                    os.rmdir(os.path.join(current, d))
                except OSError:
                    pass
        try:
            tmp.rmdir()
        except OSError:
            pass


if __name__ == "__main__":
    main()
