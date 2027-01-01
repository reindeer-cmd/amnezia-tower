"""Background worker lifecycle managed by the FastAPI lifespan/container."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from ..infrastructure import tracker as tracker_ops
from ..infrastructure.config import Settings
from .activity import ActivityCollector, ActivityService


class WorkerManager:
    """Owns the collector, tracker and panel-quota daemon threads."""

    def __init__(
        self,
        settings: Settings,
        activity_service: ActivityService,
        user_service: Any,
    ) -> None:
        self.settings = settings
        self.activity_service = activity_service
        self.user_service = user_service
        self.logger = logging.getLogger("amnezia.workers")
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._threads = [
            ActivityCollector(self.activity_service, self._stop).start(),
            threading.Thread(target=self._tracker_loop, name="tower-tracker", daemon=True),
            threading.Thread(target=self._quota_loop, name="panel-user-quota", daemon=True),
        ]
        for thread in self._threads[1:]:
            thread.start()
        self.logger.info(
            "background workers started (scrape=%ss tracker=%ss quota=%ss)",
            self.settings.scrape_interval,
            self.settings.tracker_interval,
            self.settings.quota_interval,
        )

    def stop(self) -> None:
        if not self._started:
            return
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=2.0)
        self._threads = []
        self._started = False
        self.logger.info("background workers stopped")

    def _tracker_loop(self) -> None:
        while not self._stop.is_set():
            started = time.time()
            try:
                tracker_ops.collect_once(
                    self.settings.dashboard_db,
                    retention_days=self.settings.retention_days,
                )
            except Exception:  # noqa: BLE001
                self.logger.exception("server tracker cycle failed")
            elapsed = time.time() - started
            self._stop.wait(max(5.0, self.settings.tracker_interval - elapsed))

    def _quota_loop(self) -> None:
        while not self._stop.wait(self.settings.quota_interval):
            try:
                self.user_service.reconcile()
            except Exception:  # noqa: BLE001
                self.logger.exception("panel-user quota reconciliation failed")


__all__ = ["WorkerManager"]
