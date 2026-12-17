"""Runtime configuration, read from the environment on each call.

Reading configuration lazily (rather than at import time) keeps the app testable:
a test can point ``INVENTORY_DB`` at a temporary file without reloading modules.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Settings:
    db_path: str
    api_title: str
    api_version: str
    default_page_size: int
    max_page_size: int


def get_settings() -> Settings:
    return Settings(
        db_path=os.environ.get("INVENTORY_DB", "inventory.db"),
        api_title=os.environ.get("INVENTORY_TITLE", "Asset Inventory API"),
        api_version="1.0.0",
        default_page_size=int(os.environ.get("INVENTORY_PAGE_SIZE", "50")),
        max_page_size=int(os.environ.get("INVENTORY_MAX_PAGE_SIZE", "200")),
    )
