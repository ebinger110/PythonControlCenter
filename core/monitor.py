"""运行监控：后台线程采集 PID/CPU/内存，不阻塞 GUI 主线程。

两份数据严格区分，避免混用：
- _Collector._targets：{pid: 进程创建时间(float)}，仅用于校验 PID 未被复用；
- Monitor._metrics：{pid: {"cpu", "memory", "threads", "status"}}，真正的采集指标，
  供运行监控界面与 /api/status 共同读取，带锁跨线程安全访问。
"""

from __future__ import annotations

import threading

import psutil
from PySide6.QtCore import QObject, QThread, QTimer, Signal


class _Collector(QThread):
    # 跨线程 queued 连接不能声明 Signal(dict)，否则 PySide6 无法转换为 C++ 类型
    metrics_ready = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lock = threading.Lock()
        self._targets: dict[int, float | None] = {}
        self._running = True

    def update_targets(self, targets: dict[int, float | None]) -> None:
        """更新待采集目标：{pid: 进程创建时间}，不是指标数据。"""
        with self._lock:
            self._targets = dict(targets)

    def stop(self) -> None:
        self._running = False
        self.requestInterruption()
        self.wait(5000)

    def run(self) -> None:
        while self._running and not self.isInterruptionRequested():
            with self._lock:
                targets = dict(self._targets)
            metrics: dict[int, dict] = {}
            for pid, create_time in targets.items():
                try:
                    proc = psutil.Process(pid)
                    if create_time is not None and abs(proc.create_time() - create_time) > 2.0:
                        continue
                    with proc.oneshot():
                        mem = proc.memory_info().rss
                        cpu = proc.cpu_percent(interval=None)
                        metrics[pid] = {
                            "cpu": round(float(cpu), 1),
                            "memory": int(mem),
                            "threads": proc.num_threads(),
                            "status": proc.status(),
                        }
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue
            self.metrics_ready.emit(metrics)
            # 分段等待，确保退出时能及时响应停止请求
            for _ in range(12):
                if not self._running or self.isInterruptionRequested():
                    break
                self.msleep(100)


class Monitor(QObject):
    metrics_ready = Signal(object)

    def __init__(self, process_manager, interval_ms: int = 1500, parent=None):
        super().__init__(parent)
        self.pm = process_manager
        self.interval_ms = max(500, interval_ms)
        self._metrics_lock = threading.Lock()
        self._metrics: dict[int, dict] = {}
        self._collector = _Collector(self)
        self._collector.metrics_ready.connect(self._on_metrics)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def metrics(self) -> dict[int, dict]:
        """线程安全地读取最新采集指标副本，供 /api/status 等后台线程使用。"""
        with self._metrics_lock:
            return dict(self._metrics)

    def _on_metrics(self, data: dict[int, dict]) -> None:
        if not isinstance(data, dict):
            return
        with self._metrics_lock:
            self._metrics = {pid: dict(v) for pid, v in data.items() if isinstance(v, dict)}
        self.metrics_ready.emit(self.metrics())

    def start(self) -> None:
        self._timer.start(self.interval_ms)
        if not self._collector.isRunning():
            self._collector.start()
        self._tick()

    def stop(self) -> None:
        self._timer.stop()
        self._collector.stop()
        with self._metrics_lock:
            self._metrics = {}

    def set_interval(self, ms: int) -> None:
        self.interval_ms = max(500, int(ms))
        if self._timer.isActive():
            self._timer.start(self.interval_ms)

    def _tick(self) -> None:
        # 主线程只把进程创建时间快照交给采集线程，实际 psutil 采集在 _Collector 线程完成
        self._collector.update_targets(self.pm.active_pids())
