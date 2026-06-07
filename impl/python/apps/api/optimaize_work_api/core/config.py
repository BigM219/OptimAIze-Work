# Copyright (c) 2026 OptimAIze.
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    api_title: str = "OptimAIze Work API"
    api_version: str = "0.1.0"
    cors_origins: tuple[str, ...] = (
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:5180",
        "http://localhost:5180",
        "http://127.0.0.1:7850",
        "http://localhost:7850",
    )


def get_settings() -> Settings:
    default = ",".join(Settings.cors_origins)
    return Settings(
        cors_origins=tuple(_csv(os.getenv("OPTIMAIZE_WORK_CORS_ORIGINS", default))),
    )
