"""运行监控：后台线程采集 PID/CPU/内存，不阻塞 GUI 主线程。"""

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
        self._snapshot: dict[int, float | None] = {}
        self._running = True

    def update_snapshot(self, snapshot: dict[int, float | None]) -> None:
        with self._lock:
            self._snapshot = dict(snapshot)

    def stop(self) -> None:
        self._running = False
        self.requestInterruption()
        self.wait(5000)

    def run(self) -> None:
        while self._running and not self.isInterruptionRequested():
            with self._lock:
                snapshot = dict(self._snapshot)
            metrics: dict[int, dict] = {}
            for pid, create_time in snapshot.items():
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
        self._collector = _Collector(self)
        self._collector.metrics_ready.connect(self.metrics_ready)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        self._timer.start(self.interval_ms)
        if not self._collector.isRunning():
            self._collector.start()
        self._tick()

    def stop(self) -> None:
        self._timer.stop()
        self._collector.stop()

    def set_interval(self, ms: int) -> None:
        self.interval_ms = max(500, int(ms))
        if self._timer.isActive():
            self._timer.start(self.interval_ms)

    def _tick(self) -> None:
        # 主线程只读取纯数据快照，实际 psutil 采集在 _Collector 线程完成
        self._collector.update_snapshot(self.pm.active_pids())
