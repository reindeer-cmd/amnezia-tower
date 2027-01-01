"""Application activity service and legacy collector loop."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from ..infrastructure import activity as activity_ops
from ..infrastructure.config import LegacyConfig, Settings


class ActivityService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.cfg = LegacyConfig.from_settings(settings)
        self.logger = logging.getLogger("amnezia.activity")

    def overview(self, range_key: str = "24h") -> dict[str, Any]:
        return activity_ops.build_overview(
            self.settings.dashboard_db,
            range_key,
            self.settings.online_window,
            self.settings.server_name,
            self.settings.containers,
        )

    def metrics(self) -> str:
        return activity_ops.build_metrics(
            self.settings.dashboard_db,
            self.settings.online_window,
            self.settings.server_name,
        )

    def run_collection_cycle(self, now: int | None = None) -> dict[str, Any]:
        started = time.time()
        now = int(now if now is not None else started)
        try:
            results = activity_ops.collect_all(self.cfg)
            server_clients = activity_ops.collect_server_clients(self.cfg)
            clients = activity_ops.load_clients(self.settings.clients_file)
            conn = activity_ops.connect(self.settings.dashboard_db)
            try:
                outcome = activity_ops.scrape_once(
                    conn,
                    now,
                    results,
                    clients,
                    self.settings.online_window,
                    self.settings.retention_days,
                    server_clients,
                )
                if outcome["status"]:
                    self.logger.info(
                        "activity collected: online=%s peers=%s active24h=%s errors=%s",
                        outcome["online"],
                        outcome["total_peers"],
                        outcome["active_24h"],
                        outcome["errors"] or "none",
                    )
                else:
                    self.logger.error("activity collection failed: %s", "; ".join(outcome["errors"]))
                return outcome
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("activity collector cycle failed")
            try:
                conn = activity_ops.connect(self.settings.dashboard_db)
                try:
                    activity_ops.record_failure(conn, now, str(exc))
                finally:
                    conn.close()
            except Exception:  # noqa: BLE001
                self.logger.exception("failed to record activity failure")
            return {"status": 0, "errors": [str(exc)]}


class ActivityCollector:
    """Thread loop that periodically scrapes the legacy AWG activity view."""

    def __init__(self, service: ActivityService, stop_event: threading.Event) -> None:
        self.service = service
        self.stop_event = stop_event
        self.logger = logging.getLogger("amnezia.activity")
        self.thread: threading.Thread | None = None

    def start(self) -> threading.Thread:
        self.thread = threading.Thread(target=self._run, name="awg-collector", daemon=True)
        self.thread.start()
        return self.thread

    def _run(self) -> None:
        while not self.stop_event.is_set():
            started = time.time()
            self.service.run_collection_cycle()
            elapsed = time.time() - started
            self.stop_event.wait(max(1.0, self.service.settings.scrape_interval - elapsed))


__all__ = ["ActivityService", "ActivityCollector"]
