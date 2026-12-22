"""进程管理核心：QProcess 独立管理每个程序，安全进程树停止，批量启动与自动重启。

安全边界：
- 停止只作用于「本次 QProcess 启动的 PID 及其递归子进程」，绝不按进程名全系统搜杀。
- 停止前校验 PID 创建时间，防止 PID 复用后误杀无关进程。
- 每个程序独立 QProcess 实例，互不影响。
"""

from __future__ import annotations

import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil
from PySide6.QtCore import QObject, QProcess, QTimer, Signal
from shiboken6 import isValid as _qt_is_valid

from .database import now_str
from .paths import fallback_python, safe_path_text

ACTIVE_STATUSES = ("starting", "running", "stopping")
FAILED_STATUSES = ("launch_failed", "crashed")


def split_args(text: str) -> list[str]:
    """按 Windows 命令行习惯拆分参数，保留引号内的空格。"""
    return [tok.strip('"') for tok in re.findall(r'"[^"]*"|\S+', text or "") if tok.strip('"')]


@dataclass
class RunEntry:
    program_id: int
    program_name: str
    program: dict[str, Any]
    process: QProcess | None = None
    status: str = "not_started"
    pid: int | None = None
    started_at: datetime | None = None
    stopped_at: datetime | None = None
    exit_code: int | None = None
    history_id: int | None = None
    restart_count: int = 0
    user_stopped: bool = False
    launch_source: str = "manual"
    failure_reason: str = ""
    create_time: float | None = None


class ProcessManager(QObject):
    state_changed = Signal(int, str)
    program_started = Signal(int, int)
    program_stopped = Signal(int, int, str)
    program_failed = Signal(int, str)
    batch_progress = Signal(int, int, int, int)  # done, total, success, failed
    output_ready = Signal(int, str, bool)        # program_id, text, is_stderr
    auto_restart_scheduled = Signal(int, int, int)  # program_id, attempt, max_restarts
    restart_limit_reached = Signal(int, int, str)   # program_id, max_restarts, reason

    def __init__(self, db, log_center, parent=None):
        super().__init__(parent)
        self.db = db
        self.log = log_center
        self._entries: dict[int, RunEntry] = {}
        self._batch_queue: list[tuple[int, float]] = []
        self._batch_total = 0
        self._batch_done = 0
        self._batch_success = 0
        self._batch_failed = 0
        self._batch_timer = QTimer(self)
        self._batch_timer.setSingleShot(True)
        self._batch_timer.timeout.connect(self._process_batch_next)
        self._restart_timers: dict[int, QTimer] = {}

    # ---------------- 查询接口 ----------------

    def entry(self, program_id: int) -> RunEntry | None:
        return self._entries.get(program_id)

    def pid(self, program_id: int) -> int | None:
        e = self._entries.get(program_id)
        return e.pid if e else None

    def status(self, program_id: int) -> str:
        e = self._entries.get(program_id)
        return e.status if e else "not_started"

    def status_map(self) -> dict[int, str]:
        return {pid: e.status for pid, e in self._entries.items()}

    def running_count(self) -> int:
        return sum(1 for e in self._entries.values() if e.status in ACTIVE_STATUSES)

    def active_pids(self) -> dict[int, float | None]:
        return {e.pid: e.create_time for e in self._entries.values()
                if e.status in ("starting", "running") and e.pid}

    def entries(self) -> list[RunEntry]:
        return list(self._entries.values())

    def runtime_seconds(self, program_id: int) -> float:
        e = self._entries.get(program_id)
        if not e or not e.started_at:
            return 0.0
        end = e.stopped_at or datetime.now()
        return max(0.0, (end - e.started_at).total_seconds())

    # ---------------- 启动命令解析 ----------------

    def _default_python(self) -> str:
        saved = self.db.get_setting("default_python", "")
        if saved and Path(saved).is_file():
            return saved
        for env in self.db.list_environments():
            if env["is_default"] and Path(env["python_path"]).is_file():
                return env["python_path"]
        return fallback_python()

    def build_command(self, program: dict) -> tuple[str, list[str], str]:
        """返回 (可执行程序, 参数列表, 工作目录)。"""
        path = safe_path_text(program["path"])
        args = split_args(program.get("arguments", ""))
        interpreter = safe_path_text(program.get("interpreter", ""))
        workdir = safe_path_text(program.get("working_dir", ""))
        if not workdir or not Path(workdir).is_dir():
            workdir = str(Path(path).parent) if path else str(Path.cwd())
        ext = Path(path).suffix.lower()

        if ext in (".py", ".pyw"):
            py = interpreter if interpreter and Path(interpreter).is_file() else self._default_python()
            return py, [path, *args], workdir
        if ext in (".bat", ".cmd"):
            tail = (" " + " ".join(f'"{a}"' if " " in a else a for a in args)) if args else ""
            return "cmd.exe", ["/d", "/c", f'"{path}"{tail}'], workdir
        if interpreter and Path(interpreter).is_file():
            return interpreter, [path, *args], workdir
        return path, args, workdir

    # ---------------- 单独启动 ----------------

    def start_program(self, program_id: int, launch_source: str = "manual",
                      delay: float = 0.0) -> bool:
        program = self.db.get_program(program_id)
        if not program:
            return False
        if delay > 0:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: self.start_program(program_id, launch_source, 0.0))
            timer.start(int(delay * 1000))
            return True
        return self._start_now(program, launch_source)

    def _start_now(self, program: dict, launch_source: str) -> bool:
        pid = program["id"]
        name = program["display_name"]
        entry = self._entries.get(pid)
        if entry and entry.status in ACTIVE_STATUSES:
            self.log.system(f"跳过重复启动：{name}（当前状态 {entry.status}）", "WARN")
            return False
        # 取消待执行的自动重启定时器
        timer = self._restart_timers.pop(pid, None)
        if timer:
            timer.stop()
            timer.deleteLater()

        path = safe_path_text(program["path"])
        if not path or not Path(path).exists():
            reason = f"程序文件不存在：{path}"
            self.log.exception(name, reason, pid)
            self._mark_failed(pid, program, reason, "launch_failed")
            return False

        try:
            exe, args, workdir = self.build_command(program)
        except Exception as exc:
            reason = f"构建启动命令失败：{exc}"
            self.log.exception(name, reason, pid)
            self._mark_failed(pid, program, reason, "launch_failed")
            return False

        # 防止打包版在未设置默认环境时把管理中心 EXE 当成 Python 解释器
        if not exe or Path(exe).name.lower() == "pythoncontrolcenter.exe":
            reason = ("未设置有效的 Python 解释器：请先在「环境管理」自动识别并设为默认环境，"
                      "或在本程序的「Python 解释器」中明确指定 python.exe")
            self.log.exception(name, reason, pid)
            self._mark_failed(pid, program, reason, "launch_failed")
            return False

        if entry is None:
            entry = RunEntry(program_id=pid, program_name=name, program=program)
            self._entries[pid] = entry
        else:
            entry.program = program
            entry.program_name = name
            entry.restart_count = 0 if launch_source != "auto_restart" else entry.restart_count

        proc = QProcess(self)
        proc.setProgram(exe)
        proc.setArguments(args)
        proc.setWorkingDirectory(workdir)
        proc.setProcessChannelMode(QProcess.SeparateChannels)
        # Windows 服务器默认 GBK 控制台编码会让 print(emoji) 直接抛 UnicodeEncodeError，
        # 统一给子进程注入 UTF-8 输出编码，不修改用户原脚本
        env = proc.processEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PYTHONUNBUFFERED", "1")  # 单个 .py 运行时 print 立即写入日志，不等缓冲区满
        proc.setProcessEnvironment(env)
        proc.started.connect(lambda _p=proc, e=entry: self._on_started(e))
        proc.finished.connect(
            lambda code, status, _p=proc, e=entry: self._on_finished(e, code, status)
        )
        proc.errorOccurred.connect(
            lambda err, _p=proc, e=entry: self._on_error(e, err)
        )
        proc.readyReadStandardOutput.connect(
            lambda _p=proc, e=entry: self._read_output(e, False)
        )
        proc.readyReadStandardError.connect(
            lambda _p=proc, e=entry: self._read_output(e, True)
        )

        entry.process = proc
        entry.status = "starting"
        entry.pid = None
        entry.started_at = None
        entry.stopped_at = None
        entry.exit_code = None
        entry.user_stopped = False
        entry.failure_reason = ""
        entry.launch_source = launch_source
        entry.create_time = None

        try:
            proc.start()
        except Exception as exc:
            reason = f"QProcess 启动异常：{exc}"
            self.log.exception(name, reason, pid)
            self._mark_failed(pid, program, reason, "launch_failed")
            return False

        entry.history_id = self.db.start_history(pid, name, None, launch_source)
        self.log.start(name, pid, None, f"命令={exe} 参数={' '.join(args)}")
        self.state_changed.emit(pid, entry.status)
        return True

    def _on_started(self, entry: RunEntry) -> None:
        entry.status = "running"
        entry.pid = entry.process.processId() if entry.process else None
        entry.started_at = datetime.now()
        try:
            entry.create_time = psutil.Process(entry.pid).create_time() if entry.pid else None
        except Exception:
            entry.create_time = None
        try:
            if entry.history_id:
                self.db.execute("UPDATE process_history SET pid=? WHERE id=?",
                                (entry.pid, entry.history_id))
        except Exception:
            pass
        self.log.start(entry.program_name, entry.program_id, entry.pid, "启动成功")
        self.program_started.emit(entry.program_id, entry.pid or 0)
        self.state_changed.emit(entry.program_id, entry.status)

    @staticmethod
    def _decode_output(raw: bytes) -> str:
        for enc in ("utf-8", "gbk", "mbcs"):
            try:
                return raw.decode(enc)
            except (UnicodeDecodeError, LookupError):
                continue
        return raw.decode("utf-8", errors="replace")

    def _read_output(self, entry: RunEntry, is_stderr: bool) -> None:
        if not _qt_is_valid(self) or not entry.process or not _qt_is_valid(entry.process):
            return
        try:
            raw = entry.process.readAllStandardError() if is_stderr else entry.process.readAllStandardOutput()
            text = self._decode_output(bytes(raw))
        except Exception:
            return
        if not text.strip():
            return
        if is_stderr:
            self.log.stderr(entry.program_name, text, entry.program_id)
        else:
            self.log.stdout(entry.program_name, text, entry.program_id)
        self.output_ready.emit(entry.program_id, text, is_stderr)

    def _on_error(self, entry: RunEntry, error: QProcess.ProcessError) -> None:
        if entry.status == "starting":
            err_text = {
                QProcess.FailedToStart: "无法启动进程（解释器或文件不可执行）",
                QProcess.Crashed: "进程崩溃",
                QProcess.Timedout: "进程等待超时",
                QProcess.WriteError: "写入进程失败",
                QProcess.ReadError: "读取进程输出失败",
                QProcess.UnknownError: "未知进程错误",
            }.get(error, str(error))
            entry.failure_reason = err_text
            self.log.exception(entry.program_name, f"启动失败：{err_text}", entry.program_id)
            self._mark_failed(entry.program_id, entry.program, err_text, "launch_failed")
        elif error == QProcess.Crashed and entry.status == "running":
            entry.failure_reason = "进程崩溃"
            self.log.exception(entry.program_name, "进程崩溃", entry.program_id)

    def _mark_failed(self, program_id: int, program: dict, reason: str, status: str) -> None:
        entry = self._entries.get(program_id)
        if entry is None:
            entry = RunEntry(program_id=program_id,
                             program_name=program.get("display_name", ""),
                             program=program)
            self._entries[program_id] = entry
        entry.status = status
        entry.stopped_at = datetime.now()
        entry.failure_reason = reason
        try:
            if entry and entry.history_id:
                self.db.finish_history(entry.history_id, None, status, 0.0)
            self.db.update_program(program_id, {"last_exit_code": None, "last_launch_at": now_str()})
        except Exception:
            pass
        self.state_changed.emit(program_id, status)
        self.program_failed.emit(program_id, reason)
        self._maybe_auto_restart(entry, status)

    def _on_finished(self, entry: RunEntry, exit_code: int,
                     exit_status: QProcess.ExitStatus) -> None:
        if not _qt_is_valid(self):
            return
        was_user_stopped = entry.user_stopped or entry.status == "stopping"
        duration = self.runtime_seconds(entry.program_id)
        entry.stopped_at = datetime.now()
        entry.exit_code = exit_code
        entry.pid = None

        if was_user_stopped:
            status = "stopped"
            reason = "用户主动停止"
        elif exit_status == QProcess.NormalExit and exit_code == 0:
            status = "stopped"
            reason = f"正常退出 code={exit_code}"
        else:
            status = "crashed"
            reason = f"程序报错退出，退出码={exit_code}（进程已自行结束）"
            entry.failure_reason = reason

        entry.status = status
        try:
            if entry.history_id:
                self.db.finish_history(entry.history_id, exit_code, status, duration)
            self.db.update_program(entry.program_id, {
                "last_exit_code": exit_code,
                "last_launch_at": entry.started_at.strftime("%Y-%m-%d %H:%M:%S")
                if entry.started_at else now_str(),
            })
        except Exception:
            pass
        if status == "crashed":
            self.log.exception(entry.program_name, reason, entry.program_id)
        else:
            self.log.stop(entry.program_name, entry.program_id, None, reason)
        if not _qt_is_valid(self):
            return
        self.program_stopped.emit(entry.program_id, exit_code, status)
        self.state_changed.emit(entry.program_id, status)
        if status == "crashed":
            self._maybe_auto_restart(entry, status)

    # ---------------- 自动重启 ----------------

    def _maybe_auto_restart(self, entry: RunEntry | None, status: str) -> None:
        if not entry or status not in FAILED_STATUSES:
            return
        cfg = entry.program
        if not cfg.get("auto_restart") or entry.user_stopped:
            return
        max_restarts = max(0, int(cfg.get("max_restarts") or 0))
        if entry.restart_count >= max_restarts:
            reason = f"已达到最大重启次数（{max_restarts}），停止重试：{entry.failure_reason}"
            self.log.exception(entry.program_name, reason, entry.program_id)
            if _qt_is_valid(self):
                self.restart_limit_reached.emit(entry.program_id, max_restarts, reason)
            return
        interval = max(0.5, float(cfg.get("restart_interval") or 3.0))
        # 连续失败保护：启动后极短时间内就退出，视为反复失败
        if cfg.get("failure_protection") and entry.started_at:
            alive = (datetime.now() - entry.started_at).total_seconds()
            if alive < 2.0 and entry.restart_count >= 1:
                reason = f"连续失败保护触发（存活 {alive:.1f} 秒），停止自动重启"
                self.log.exception(entry.program_name, reason, entry.program_id)
                if _qt_is_valid(self):
                    self.restart_limit_reached.emit(entry.program_id, max_restarts, reason)
                return
        entry.restart_count += 1
        pid = entry.program_id
        self.log.system(
            f"{entry.program_name} 将在 {interval:.1f} 秒后自动重启 "
            f"({entry.restart_count}/{max_restarts})", "WARN"
        )
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._restart_timers.pop(pid, None))
        timer.timeout.connect(lambda: self.start_program(pid, "auto_restart"))
        self._restart_timers[pid] = timer
        timer.start(int(interval * 1000))
        if _qt_is_valid(self):
            self.auto_restart_scheduled.emit(pid, entry.restart_count, max_restarts)

    # ---------------- 安全停止 ----------------

    def _tree_pids(self, pid: int, create_time: float | None) -> list[psutil.Process]:
        """只收集该 PID 及其递归子进程，并校验创建时间防 PID 复用。"""
        try:
            root = psutil.Process(pid)
            if create_time is not None and abs(root.create_time() - create_time) > 2.0:
                self.log.system(
                    f"PID {pid} 创建时间与记录不符，已拒绝停止以防误杀", "ERROR"
                )
                return []
            return [root, *root.children(recursive=True)]
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return []

    def _terminate_tree(self, pid: int, create_time: float | None,
                        force: bool = False, wait: float = 2.0) -> None:
        procs = self._tree_pids(pid, create_time)
        if not procs:
            return
        # 子进程先终止，避免父进程退出后子进程变孤儿
        procs_sorted = sorted(procs, key=lambda p: (p.ppid() == pid, p.pid), reverse=True)
        if not force:
            for proc in procs_sorted:
                try:
                    proc.terminate()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            gone, alive = psutil.wait_procs(procs_sorted, timeout=wait)
        else:
            alive = procs_sorted
        for proc in alive:
            try:
                proc.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        if alive:
            psutil.wait_procs(alive, timeout=1.0)

    def stop_program(self, program_id: int, force: bool = False,
                     reason: str = "用户主动停止") -> bool:
        entry = self._entries.get(program_id)
        if not entry or entry.status not in ACTIVE_STATUSES:
            return False
        entry.user_stopped = True
        entry.status = "stopping"
        self.state_changed.emit(program_id, entry.status)
        self.log.stop(entry.program_name, program_id, entry.pid, reason + ("（强制）" if force else ""))
        saved_pid, saved_create = entry.pid, entry.create_time
        if saved_pid:
            try:
                self._terminate_tree(saved_pid, saved_create, force=force,
                                     wait=0.5 if force else 2.0)
            except Exception as exc:
                self.log.exception(entry.program_name, f"停止进程树异常：{exc}", program_id)
        if entry.process and entry.process.state() != QProcess.NotRunning:
            try:
                if force:
                    entry.process.kill()
                else:
                    entry.process.terminate()
                if not entry.process.waitForFinished(1500):
                    entry.process.kill()
                    entry.process.waitForFinished(1500)
            except Exception:
                pass
        # 兜底：如果 finished 信号尚未触发（极少数情况），手动收尾
        if entry.status == "stopping":
            entry.status = "stopped"
            entry.stopped_at = datetime.now()
            if entry.history_id:
                duration = self.runtime_seconds(program_id)
                self.db.finish_history(entry.history_id, entry.exit_code, "stopped", duration)
            self.state_changed.emit(program_id, "stopped")
            self.program_stopped.emit(program_id, entry.exit_code or 0, "stopped")
        return True

    def stop_all(self, force: bool = False, reason: str = "批量停止") -> int:
        count = 0
        for program_id, entry in list(self._entries.items()):
            if entry.status in ACTIVE_STATUSES:
                if self.stop_program(program_id, force=force, reason=reason):
                    count += 1
        return count

    def force_stop(self, program_id: int) -> bool:
        return self.stop_program(program_id, force=True, reason="超时强制停止")

    # ---------------- 一键结束所有 Python 进程（解除端口占用） ----------------

    @staticmethod
    def _is_python_exe(name: str) -> bool:
        n = (name or "").lower()
        return n.startswith("python") and n.endswith(".exe")

    def _protected_pids(self) -> set[int]:
        """绝不结束管理中心自身及其父进程链（源码模式下管理中心也是 python.exe）。"""
        protected = {os.getpid()}
        try:
            for parent in psutil.Process(os.getpid()).parents():
                protected.add(parent.pid)
        except Exception:
            pass
        main_file = str(Path(__file__).resolve().parent.parent / "main.py").lower()
        try:
            for proc in psutil.process_iter(["pid", "name", "cmdline"]):
                try:
                    cmd = " ".join(proc.info.get("cmdline") or []).lower()
                    # 只保护本管理中心入口，不保护使用该环境解释器的用户程序
                    if "pythoncontrolcenter.exe" in cmd or (main_file and main_file in cmd):
                        protected.add(proc.info["pid"])
                except Exception:
                    continue
        except Exception:
            pass
        return protected

    def list_python_processes(self) -> list[dict]:
        """列出可被「一键结束所有 Python 进程」影响的进程，供确认弹窗展示。"""
        protected = self._protected_pids()
        result = []
        try:
            for proc in psutil.process_iter(["pid", "name", "cmdline"]):
                try:
                    name = proc.info.get("name") or ""
                    if not self._is_python_exe(name):
                        continue
                    cmd = " ".join(proc.info.get("cmdline") or [])
                    result.append({
                        "pid": proc.info["pid"], "name": name,
                        "cmdline": cmd[:200], "protected": proc.info["pid"] in protected,
                    })
                except Exception:
                    continue
        except Exception:
            pass
        return result

    def kill_all_python_processes(self) -> dict:
        """结束所有 python.exe / pythonw.exe 进程，释放被占用的端口。

        安全边界：
        - 排除管理中心自身及父进程链；
        - 本中心管理的程序走安全进程树停止并标记用户主动停止，避免自动重启；
        - 只处理 Python 可执行文件，不碰其他无关程序。
        """
        protected = self._protected_pids()
        managed_pids = {entry.pid for entry in self._entries.values()
                        if entry.status in ACTIVE_STATUSES and entry.pid}
        # 先标记为"用户主动停止"，防止 QProcess finished 后触发自动重启
        for entry in self._entries.values():
            if entry.status in ACTIVE_STATUSES:
                entry.user_stopped = True
        managed = self.stop_all(force=True, reason="一键结束所有 Python 进程")

        targets: list[psutil.Process] = []
        try:
            for proc in psutil.process_iter(["pid", "name", "cmdline"]):
                try:
                    pid = proc.info["pid"]
                    if pid in protected or pid in managed_pids:
                        continue
                    if not self._is_python_exe(proc.info.get("name") or ""):
                        continue
                    targets.append(proc)
                except Exception:
                    continue
        except Exception:
            pass

        terminated = 0
        for proc in targets:
            try:
                proc.terminate()
                terminated += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            except Exception:
                continue

        deadline = time.monotonic() + 1.2
        survivors = []
        for proc in targets:
            try:
                proc.wait(timeout=max(0.05, deadline - time.monotonic()))
            except psutil.TimeoutExpired:
                survivors.append(proc)
            except Exception:
                continue
        for proc in survivors:
            try:
                proc.kill()
            except Exception:
                continue

        result = {"managed": managed, "other": terminated,
                  "total": managed + terminated, "protected": len(protected)}
        self.log.system(
            f"一键结束所有 Python 进程：管理中心管理 {managed} 个，其他 {terminated} 个"
            f"（已保护管理中心自身）", "WARN")
        return result

    # ---------------- 批量启动 ----------------

    def batch_start(self, program_ids: list[int], source: str = "batch",
                    delays: dict[int, float] | None = None) -> int:
        """按队列顺序启动，单个失败不影响后续；启动延迟逐项生效。"""
        self._batch_timer.stop()
        self._batch_queue = []
        for pid in program_ids:
            program = self.db.get_program(pid)
            if not program:
                continue
            delay = (delays or {}).get(pid)
            if delay is None:
                delay = float(program.get("launch_delay") or 0.0)
            self._batch_queue.append((pid, max(0.0, delay)))
        self._batch_total = len(self._batch_queue)
        self._batch_done = self._batch_success = self._batch_failed = 0
        if not self._batch_queue:
            self.batch_progress.emit(0, 0, 0, 0)
            return 0
        self._process_batch_next()
        return self._batch_total

    def _process_batch_next(self) -> None:
        if not self._batch_queue:
            self.batch_progress.emit(self._batch_done, self._batch_total,
                                     self._batch_success, self._batch_failed)
            return
        pid, delay = self._batch_queue.pop(0)
        ok = self.start_program(pid, "batch" if self._batch_total > 1 else "manual", delay)
        self._batch_done += 1
        if ok:
            self._batch_success += 1
        else:
            self._batch_failed += 1
        self.batch_progress.emit(self._batch_done, self._batch_total,
                                 self._batch_success, self._batch_failed)
        interval = float(self.db.get_setting("batch_launch_interval", "0.8") or 0.8)
        if self._batch_queue:
            self._batch_timer.start(max(100, int(interval * 1000)))

    def is_batch_running(self) -> bool:
        return bool(self._batch_queue) or self._batch_timer.isActive()

    def shutdown(self) -> None:
        """仅清理内部定时器与 Qt 信号绑定，绝不默认停止用户程序。"""
        self._batch_timer.stop()
        for timer in self._restart_timers.values():
            timer.stop()
        self._restart_timers.clear()
        # 只断开 QProcess 的 Qt 回调，不终止进程；避免主窗口销毁后仍触发已删除对象的信号
        for entry in self._entries.values():
            proc = entry.process
            if proc is None:
                continue
            import warnings
            for sig in (proc.started, proc.finished, proc.errorOccurred,
                        proc.readyReadStandardOutput, proc.readyReadStandardError):
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", RuntimeWarning)
                        sig.disconnect()
                except Exception:
                    pass
