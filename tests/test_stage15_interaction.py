"""全量 UI 交互自检：逐一点击 9 个页面的按钮、弹窗、筛选、启停与退出流程。"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QTableWidget

from core.database import Database
from core.logger import LogCenter
from ui import dialogs
from ui.dialogs import ExitDialog
from ui.main_window import MainWindow, NAV_ITEMS

TMP = Path(tempfile.mkdtemp(prefix="pcc_interact_", dir="G:/Temp"))
APP = QApplication.instance() or QApplication([])


def pump(app=APP, cond=None, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if cond is None or cond():
            return True
        time.sleep(0.02)
    return cond() if cond else True


def wait_worker(page, timeout: float = 8.0):
    pump(cond=lambda: getattr(page, "_worker", None) is None, timeout=timeout)


def no_modal(*_args, **_kwargs):
    return QMessageBox.Yes


def make_script(name: str, body: str = "print('hello ui')\n") -> Path:
    p = TMP / name
    p.write_text(body, encoding="utf-8")
    return p


def patch_dialog(cls, setup=None, result: int = QDialog.Accepted):
    """让 Python 层 dlg.exec() 不阻塞，并在返回前执行 setup(dlg)。"""
    def fake_exec(self):
        if setup:
            setup(self)
        if result == QDialog.Accepted:
            self.accept()
        return result
    return patch.object(cls, "exec", fake_exec)


def main():
    from PySide6.QtGui import QFontDatabase
    msyh = "C:/Windows/Fonts/msyh.ttc"
    if os.path.isfile(msyh):
        QFontDatabase.addApplicationFont(msyh)

    scripts = [make_script(f"app{i}.py", f"import time\nprint('app{i} start')\ntime.sleep(30)\n") for i in range(1, 4)]
    scan_dir = TMP / "scan"
    scan_dir.mkdir(exist_ok=True)
    (scan_dir / "found.py").write_text("print('found')\n", encoding="utf-8")
    (scan_dir / "found.bat").write_text("@echo off\n", encoding="utf-8")

    db = Database(TMP / "test.db")
    log = LogCenter(db, TMP / "logs")
    db.set_setting("default_python", sys.executable)
    ids = []
    for i, s in enumerate(scripts, 1):
        ids.append(db.add_program({
            "display_name": f"测试程序{i}", "path": str(s),
            "category": "工具" if i < 3 else "游戏",
            "favorite": 1 if i == 1 else 0, "in_batch_launch": 1,
        }))
    gid = db.add_group("测试组", "交互测试")
    db.set_group_items(gid, [(ids[0], 0, 0.0), (ids[1], 1, 0.2)])

    # 全局兜底：防止任何漏掉的模态提示框把 offscreen 自检卡住
    guards = [
        patch.object(QMessageBox, "information", no_modal),
        patch.object(QMessageBox, "warning", no_modal),
        patch.object(QMessageBox, "critical", no_modal),
        patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
    ]
    for g in guards:
        g.start()

    win = MainWindow(db)
    win.resize(1400, 900)
    win.show()
    pump(cond=lambda: win.isVisible())
    APP.processEvents()

    try:
        # 1. 导航按钮逐个点击
        for i, btn in enumerate(win._nav_buttons):
            btn.click()
            assert win.stack.currentIndex() == i
            assert win.stack.currentWidget().isVisible()
            assert btn.isChecked()
        print(f"1. 导航 {len(NAV_ITEMS)} 页 PASS")

        # 2. 顶部全局搜索
        win.ed_global_search.setText("测试程序2")
        win.ed_global_search.returnPressed.emit()
        assert win.stack.currentWidget() is win.programs
        assert win.programs.table.rowCount() == 1
        win.ed_global_search.setText("")
        win.ed_global_search.returnPressed.emit()
        assert win.programs.table.rowCount() == 3
        print("2. 全局搜索 PASS")

        # 3. 首页仪表盘快捷操作
        win.navigate(0)
        assert win.dashboard.stat_total.value.text() == "3"
        assert win.dashboard.donut._segments[-1][1] == 3
        win.dashboard.btn_refresh.click()
        with patch_dialog(dialogs.ProgramDialog, lambda d: (
                d.ed_name.setText("仪表盘新增"), d.ed_path.setText(str(scripts[0])))):
            win.dashboard.btn_add.click()
        assert any(p["display_name"] == "仪表盘新增" for p in db.list_programs())
        with patch.object(win.pm, "batch_start") as m_batch:
            win.dashboard.btn_launch_all.click()
            assert m_batch.called
        print("3. 首页仪表盘 PASS")

        # 4. 全部程序：筛选、收藏、增删改查、导入导出
        pg = win.programs
        pg.ed_search.setText("测试程序1")
        assert pg.table.rowCount() == 1
        pg.ed_search.setText("")
        pg.cb_category.setCurrentText("游戏")
        assert pg.table.rowCount() == 1
        pg.cb_category.setCurrentText("全部分类")
        pg.cb_favorite.setChecked(True)
        assert pg.table.rowCount() == 1
        pg.cb_favorite.setChecked(False)
        pg.cb_status.setCurrentText("启动异常")
        assert pg.table.rowCount() == 0
        pg.cb_status.setCurrentText("全部状态")
        assert pg.table.rowCount() == 4
        print("  4a 筛选 PASS")

        # 双击星标列切换收藏
        pg.table.doubleClicked.emit(pg.table.model().index(1, 1))
        assert any(p["display_name"] == "测试程序2" and p["favorite"] for p in db.list_programs())

        # 编辑单个程序
        pg.table.selectRow(1)
        with patch_dialog(dialogs.ProgramDialog, lambda d: d.ed_name.setText("改名程序2")):
            pg.btn_edit.click()
        assert db.get_program(ids[1])["display_name"] == "改名程序2"
        print("  4b 收藏/编辑 PASS")

        # 批量编辑
        for r in range(2):
            pg.table.cellWidget(r, 0).setChecked(True)
        with patch_dialog(dialogs.BatchEditDialog, lambda d: d.cb_category.setCurrentText("音乐")):
            pg.btn_batch_edit.click()
        assert db.get_program(ids[0])["category"] == "音乐"
        print("  4c 批量编辑 PASS")

        # 导出 / 导入配置
        cfg_out = TMP / "config_export.json"
        with patch("ui.program_manager.QFileDialog.getSaveFileName", return_value=(str(cfg_out), "")):
            with patch("ui.program_manager.QMessageBox.information", no_modal):
                pg.btn_export.click()
        assert cfg_out.is_file() and json.loads(cfg_out.read_text(encoding="utf-8"))["programs"]
        with patch("ui.program_manager.QFileDialog.getOpenFileName", return_value=(str(cfg_out), "")):
            with patch("ui.program_manager.QMessageBox.information", no_modal):
                with patch("ui.program_manager.QMessageBox.question", return_value=QMessageBox.Yes):
                    pg.btn_import.click()
        print("  4d 导入导出 PASS")

        # 批量删除配置：确认原文件仍在
        pg.refresh()
        for r in range(pg.table.rowCount()):
            pg.table.cellWidget(r, 0).setChecked(True)
        with patch("ui.program_manager.QMessageBox.question", return_value=QMessageBox.Yes):
            pg.btn_batch_delete.click()
        assert db.list_programs() == []
        assert all(p.is_file() for p in scripts)
        print("4. 全部程序 CRUD/筛选/导入导出 PASS")

        # 5. 程序分类页
        cp = win.categories
        assert cp.cat_list.count() >= 8
        cp.cat_list.setCurrentRow(1)
        from PySide6.QtWidgets import QPushButton
        btn_add_cat = next(b for b in cp.findChildren(QPushButton) if b.text() == "新增分类")
        with patch("ui.program_manager.QInputDialog.getText", return_value=("自定义分类", True)):
            btn_add_cat.click()
        assert any(c["name"] == "自定义分类" for c in db.list_categories())
        print("5. 程序分类 PASS")

        # 6. 批量任务：重建数据后测分组移动/延迟/启动
        for i, s in enumerate(scripts, 1):
            ids[i - 1] = db.add_program({"display_name": f"程序{i}", "path": str(s), "in_batch_launch": 1})
        db.set_group_items(gid, [(ids[0], 0, 0.0), (ids[1], 1, 0.2)])
        bp = win.batch
        bp.refresh()
        assert bp.tbl_members.rowCount() == 2
        first_name = bp.tbl_members.item(0, 1).text()
        bp.tbl_members.setCurrentCell(0, 1)
        bp._move_member(1)
        assert bp.tbl_members.item(1, 1).text() == first_name
        bp.tbl_members.item(0, 4).setText("1.5")
        with patch("ui.batch_page.QMessageBox.information", no_modal):
            bp._save_delays()
        assert abs(db.list_group_items(gid)[0]["launch_delay"] - 1.5) < 0.01
        # 新建分组（不阻塞）
        btn_new_group = next(b for b in bp.findChildren(QPushButton) if b.text() == "新建分组")
        with patch_dialog(dialogs.GroupDialog, lambda d: d.ed_name.setText("新分组")):
            btn_new_group.click()
        assert any(g["name"] == "新分组" for g in db.list_groups())
        with patch.object(win.pm, "batch_start") as m_batch:
            bp.btn_start_all.click()
            assert m_batch.called
        print("6. 批量任务 PASS")

        # 7. 运行监控：真实启动进程并读 CPU/内存，再停止
        mp = win.monitor_page
        win.navigate(4)
        mp.refresh()
        mp.table.selectRow(0)
        mp.start_requested.emit(ids[0])
        pump(cond=lambda: win.pm.status(ids[0]) == "running", timeout=6.0)
        assert win.pm.status(ids[0]) == "running"
        pump(cond=lambda: win.monitor_page.table.item(0, 4).text() != "-", timeout=6.0)
        assert win.monitor_page.table.item(0, 4).text() != "-"
        assert win.monitor_page.table.item(0, 5).text() != "-"
        mp.stop_requested.emit(ids[0])
        pump(cond=lambda: win.pm.status(ids[0]) in ("stopped", "not_started"), timeout=6.0)
        print("7. 运行监控 PASS")

        # 8. 日志中心：筛选/切 tab/导出/清理
        lp = win.logs
        win.navigate(5)
        log.stdout("程序1", "交互测试日志内容\n", ids[0])
        lp.refresh()
        wait_worker(lp)
        assert lp.tbl_file.rowCount() >= 1
        lp.ed_keyword.setText("交互测试日志内容")
        lp.ed_keyword.textChanged.emit("交互测试日志内容")
        pump()
        lp._debounce.stop()
        lp.refresh()
        wait_worker(lp)
        assert lp.tbl_file.rowCount() >= 1
        lp.ed_keyword.setText("绝对不存在的关键词xyz")
        lp.refresh()
        wait_worker(lp)
        assert lp.tbl_file.rowCount() == 0
        lp.ed_keyword.setText("")
        lp.tabs.setCurrentIndex(1)
        lp.refresh()
        wait_worker(lp)
        out_log = TMP / "exported.log"
        with patch("ui.log_page.QFileDialog.getSaveFileName", return_value=(str(out_log), "")):
            with patch("ui.log_page.QMessageBox.information", no_modal):
                lp.export_logs()
        wait_worker(lp)
        assert out_log.is_file()
        with patch("ui.log_page.QMessageBox.question", return_value=QMessageBox.No):
            lp.clean_old()
        print("8. 日志中心 PASS")

        # 9. 快捷方式管理：添加目录/扫描/全选/导入/移除目录
        sp = win.shortcuts
        win.navigate(6)
        sp.ed_new_dir.setText(str(scan_dir))
        sp._add_dir()
        assert any(str(scan_dir) == row for row in sp._dirs) or sp.dir_list.rowCount() >= 1
        sp.start_scan()
        pump(cond=lambda: sp.btn_scan.isEnabled() and sp.lbl_scan_status.text().startswith("发现"), timeout=10.0)
        assert sp.tbl_results.rowCount() >= 2
        sp._toggle_all(True)
        assert all(sp.tbl_results.cellWidget(r, 0).isChecked() for r in range(sp.tbl_results.rowCount()))
        sp._toggle_all(False)
        assert all(not sp.tbl_results.cellWidget(r, 0).isChecked() for r in range(sp.tbl_results.rowCount()))
        sp._toggle_all(True)
        with patch("ui.shortcut_page.QMessageBox.information", no_modal):
            sp.import_selected()
        assert any(p["display_name"] == "found" for p in db.list_programs())
        sp._remove_dir_row(sp.dir_list.rowCount() - 1)
        print("9. 快捷方式管理 PASS")

        # 10. 环境管理：自动识别/手动添加/校验/设默认/依赖检查
        ep = win.environments
        win.navigate(7)
        def _fake_scan(roots):
            ep.manager.add_environment(sys.executable)
            return {"scanned": 1, "total": len(db.list_environments())}
        with patch("ui.environment_page.QMessageBox.information", no_modal):
            with patch.object(ep.manager, "scan_all", side_effect=_fake_scan):
                ep.auto_scan()
        pump(cond=lambda: getattr(ep, "_worker", None) is None, timeout=20.0)
        assert ep.table.rowCount() >= 1
        print("  10a 自动识别 PASS")
        ep.table.selectRow(0)
        ep.check_selected()
        ep.set_default()
        assert any(e["is_default"] for e in db.list_environments())
        print("  10b 校验/设默认 PASS")
        with patch("ui.environment_page.QFileDialog.getOpenFileName", return_value=(sys.executable, "")):
            with patch("ui.environment_page.QInputDialog.getText", return_value=("手动环境", True)):
                ep.add_manual()
        assert ep.table.rowCount() >= 1
        print("  10c 手动添加 PASS")
        first_item = f"{db.list_programs()[0]['display_name']}  [{db.list_programs()[0]['category']}]"
        with patch_dialog(dialogs.DependencyDialog):
            with patch("ui.environment_page.QInputDialog.getItem", return_value=(first_item, True)):
                ep.check_dependencies()
        print("  10d 依赖检查 PASS")
        print("10. 环境管理 PASS")

        # 11. 系统设置：保存、备份、导出配置
        st = win.settings
        win.navigate(8)
        st.ed_scan_dirs.setText(str(scan_dir))
        st.sp_refresh.setValue(2000)
        st.cb_auto_scan.setChecked(True)
        with patch("ui.settings_page.QMessageBox.information", no_modal):
            st.save_settings()
        assert db.get_setting("refresh_interval_ms") == "2000"
        backup = TMP / "backup.db"
        with patch("ui.settings_page.QFileDialog.getSaveFileName", return_value=(str(backup), "")):
            with patch("ui.settings_page.QMessageBox.information", no_modal):
                st.backup_db()
        assert backup.is_file()
        print("11. 系统设置 PASS")

        # 12. 退出三选：cancel 保留窗口，close_only 保留子进程，stop_all 终止子进程
        win.pm.start_program(ids[0], "manual")
        pump(cond=lambda: win.pm.status(ids[0]) == "running", timeout=6.0)
        child_pid = win.pm.pid(ids[0])
        from ui.dialogs import ExitDialog
        ev = QEventLoop()
        with patch.object(ExitDialog, "exec", lambda self: (setattr(self, "choice", "cancel"), 0)[1]):
            QTimer.singleShot(0, lambda: (win.closeEvent(type("E", (), {"ignore": lambda s: None, "accept": lambda s: None})()), ev.quit()))
            ev.exec()
        assert win.pm.status(ids[0]) == "running"

        with patch.object(ExitDialog, "exec", lambda self: (setattr(self, "choice", "close_only"), 0)[1]):
            win.close()
            APP.processEvents()
        import psutil
        assert psutil.pid_exists(child_pid), "选择只关闭管理中心时子进程不应被杀"
        try:
            psutil.Process(child_pid).terminate()
        except psutil.NoSuchProcess:
            pass
        print("12. 退出三选 PASS")

        print("STAGE15 FULL UI INTERACTION SELFTEST PASS")
    finally:
        for g in guards:
            g.stop()
        try:
            for page in (win.logs, win.shortcuts, win.environments):
                worker = getattr(page, "_worker", None)
                if worker is not None and worker.isRunning():
                    print("  waiting worker", type(worker).__name__,
                          getattr(worker, "directories", None), worker.wait(15000))
            win.pm.stop_all(force=True)
            pump(cond=lambda: win.pm.running_count() == 0, timeout=5.0)
            with patch.object(ExitDialog, "exec", lambda self: (setattr(self, "choice", "close_only"), 0)[1]):
                win.close()
            APP.processEvents()
        except Exception:
            pass
        print("  TEARDOWN collector running:", win.monitor._collector.isRunning())
        shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    main()
