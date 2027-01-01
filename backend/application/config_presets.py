"""Global service config preset use cases."""
from __future__ import annotations

from typing import Any

from ..domain.models import ConfigPresetCreate, ConfigPresetUpdate
from ..infrastructure import config_presets as ops


class ConfigPresetUseCases:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    def list(self, service: str | None = None) -> list[dict[str, Any]]:
        return ops.list_presets(self.db_path, service)

    def get(self, preset_id: int) -> dict[str, Any]:
        return ops.get_preset(self.db_path, int(preset_id))

    def create(self, payload: ConfigPresetCreate) -> dict[str, Any]:
        return ops.create_preset(self.db_path, payload.model_dump())

    def update(self, preset_id: int, payload: ConfigPresetUpdate) -> dict[str, Any]:
        return ops.update_preset(self.db_path, int(preset_id), payload.model_dump(exclude_unset=True))

    def delete(self, preset_id: int) -> dict[str, Any]:
        return ops.delete_preset(self.db_path, int(preset_id))

    def set_default(self, preset_id: int) -> dict[str, Any]:
        return ops.set_default_preset(self.db_path, int(preset_id))


__all__ = ["ConfigPresetUseCases"]
