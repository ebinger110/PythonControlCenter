"""渲染主窗口全部页面与主要对话框为 PNG，供人工/视觉检查布局。"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication
from core.database import Database
from core.logger import LogCenter
from core.paths import resource_dir
from ui.dialogs import BatchEditDialog, ExitDialog, GroupDialog, ProgramDialog
from ui.main_window import MainWindow, NAV_ITEMS

OUT = Path("G:/Temp/pcc_ui_shots")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    # offscreen 平台自带字体库为空，只读加载系统中文字体以还原真实渲染
    from PySide6.QtGui import QFontDatabase
    msyh = "C:/Windows/Fonts/msyh.ttc"
    if os.path.isfile(msyh):
        QFontDatabase.addApplicationFont(msyh)
    qss = (resource_dir() / "resources" / "styles" / "dark_tech.qss").read_text(encoding="utf-8")
    app.setStyleSheet(qss)
    tmp = Path(tempfile.mkdtemp(prefix="pcc_shots_", dir="G:/Temp"))
    db = Database(tmp / "test.db")
    log = LogCenter(db, tmp / "logs")
    for name, cat in [
        ("PUBG", "游戏"), ("西游之旅", "游戏"), ("QQ自动机器人", "机器人"),
        ("记账系统", "管理系统"), ("数据分析系统", "数据分析"), ("QQ音乐", "音乐"),
    ]:
        p = tmp / (name + ".py")
        p.write_text("print('x')\n", encoding="utf-8")
        db.add_program({"display_name": name, "path": str(p), "category": cat,
                        "favorite": 1 if name == "PUBG" else 0, "interpreter": ""})
    db.add_group("游戏组", "游戏相关")
    db.set_group_items(1, [(1, 0, 0.5), (2, 1, 0.0)])
    log.start("PUBG", 1, 1234)
    log.stdout("PUBG", "hello 中文输出\n", 1)
    log.stderr("PUBG", "some warning\n", 1)

    win = MainWindow(db)
    win.resize(1400, 900)
    win.show()
    app.processEvents()
    for idx, (title, _) in enumerate(NAV_ITEMS):
        win.navigate(idx)
        app.processEvents()
        target = OUT / f"page_{idx}_{title}.png"
        win.grab().save(str(target))
        print("saved", target)

    # 对话框
    dlg = ProgramDialog(db, db.get_program(1), win)
    dlg.show()
    app.processEvents()
    dlg.grab().save(str(OUT / "dlg_program.png"))
    print("saved", OUT / "dlg_program.png")
    dlg.close()

    gd = GroupDialog(db, db.get_group(1), win)
    gd.show()
    app.processEvents()
    gd.grab().save(str(OUT / "dlg_group.png"))
    gd.close()

    be = BatchEditDialog(db, 3, win)
    be.show()
    app.processEvents()
    be.grab().save(str(OUT / "dlg_batch_edit.png"))
    be.close()

    ex = ExitDialog(3, win)
    ex.show()
    app.processEvents()
    ex.grab().save(str(OUT / "dlg_exit.png"))
    ex.close()

    win.close()
    app.processEvents()


if __name__ == "__main__":
    main()
