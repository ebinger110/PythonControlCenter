"""第一阶段增量自检：路径、SQLite 数据库、日志中心。"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.database import Database
from core.logger import LogCenter
from core.paths import safe_name, is_under


def _cleanup_tree(path: Path) -> None:
    import os
    for current, dirs, files in os.walk(path, topdown=False):
        for name in files:
            try:
                os.remove(os.path.join(current, name))
            except OSError:
                pass
        for name in dirs:
            try:
                os.rmdir(os.path.join(current, name))
            except OSError:
                pass
    try:
        path.rmdir()
    except OSError:
        pass


def main():
    tmp_path = Path(tempfile.mkdtemp(prefix="pcc_stage1_", dir="G:/Temp"))
    try:
        db = Database(tmp_path / "data" / "test.db")
        logs = LogCenter(db, tmp_path / "logs", max_bytes=200)

        # 分类与默认设置
        cats = db.list_categories()
        assert len(cats) == 8, f"分类数异常: {len(cats)}"
        assert db.get_setting("log_retention_days") == "30"

        # 程序 CRUD
        pid = db.add_program({
            "display_name": "中文目录测试程序",
            "path": str(tmp_path / "我的脚本" / "demo.py"),
            "category": "工具",
            "interpreter": sys.executable,
            "favorite": 1,
        })
        assert db.get_program(pid)["display_name"] == "中文目录测试程序"
        assert db.update_program(pid, {"notes": "备注"}) is True
        assert db.get_program(pid)["notes"] == "备注"

        # 历史与统计
        hid = db.start_history(pid, "中文目录测试程序", 1234, "manual")
        db.finish_history(hid, 0, "stopped", 12.5)
        stats = db.dashboard_stats({pid: "running"})
        assert stats["total"] == 1 and stats["running"] == 1 and stats["today_launches"] == 1
        assert stats["today_runtime_seconds"] == 12.5
        assert db.runtime_ranking()[0]["total_seconds"] == 12.5
        from datetime import datetime
        assert db.daily_launch_counts()[-1]["date"] == datetime.now().strftime("%Y-%m-%d")
        assert db.daily_launch_counts()[-1]["count"] == 1

        # 分组
        gid = db.add_group("游戏组", "游戏相关")
        db.set_group_items(gid, [(pid, 0, 0.5)])
        assert len(db.list_group_items(gid)) == 1

        # 环境
        eid = db.upsert_environment({"name": "默认环境", "python_path": sys.executable,
                                     "version": "3.13", "is_default": True})
        assert db.list_environments()[0]["id"] == eid

        # 日志中心
        logs.start("中文目录测试程序", pid, 1234)
        logs.stdout("中文目录测试程序", "hello 中文输出\n第二行\n", pid)
        logs.stderr("中文目录测试程序", "some error\n", pid)
        logs.exception("中文目录测试程序", "崩溃测试", pid)
        logs.system("系统启动")
        found = logs.search(keyword="中文")
        assert any(r["category"] == "START" for r in found)
        assert logs.search(category="STDERR")[0]["message"] == "some error"
        assert len(logs.search(program_name="中文目录测试程序")) >= 4

        # 轮转
        for i in range(10):
            logs.stdout("中文目录测试程序", "x" * 100 + str(i), pid)
        assert len(list((tmp_path / "logs" / safe_name("中文目录测试程序")).glob("*.log"))) >= 2

        # 导出 / 导入 / 备份
        cfg_file = tmp_path / "config.json"
        db.export_config(cfg_file)
        data = json.loads(cfg_file.read_text(encoding="utf-8"))
        assert data["group_items"][0]["group_name"] == "游戏组"
        assert db.import_config(cfg_file)["programs"] == 1
        assert len(db.list_programs()) == 1  # 按路径去重
        backup = db.backup(tmp_path / "backup.db")
        assert backup.is_file()
        db.delete_program(pid)
        assert len(db.list_programs()) == 0
        db.restore(backup)
        assert len(db.list_programs()) == 1
        assert db.list_group_items(gid)[0]["program_id"] == pid
        assert logs.export_logs(tmp_path / "export.log").is_file()
        assert logs.clean_old_logs(30) == 0

        # 路径安全
        assert safe_name('a/b:c*?".py') == "a_b_c___.py"
        assert is_under(tmp_path / "sub" / "a.py", tmp_path)
        assert not is_under(tmp_path.parent, tmp_path)
        print("STAGE1 SELFTEST PASS")
        print("stats:", stats)
    finally:
        _cleanup_tree(tmp_path)


if __name__ == "__main__":
    main()
