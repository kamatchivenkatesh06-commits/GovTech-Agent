"""Configuration management for GovTech-Agent."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def _find_project_root() -> Path:
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "pyproject.toml").exists():
            return parent
    return Path.cwd()


PROJECT_ROOT = _find_project_root()


@dataclass(frozen=True)
class Settings:
    """Application settings resolved from environment variables."""

    project_root: Path
    db_path: Path
    snapshots_dir: Path
    agy_storage_dir: Path
    data_dir: Path
    gemini_api_key: str
    sam_gov_api_key: str
    host: str
    port: int
    gemini_model: str | None


def get_settings() -> Settings:
    """Load .env if present and construct Settings."""
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=False)

    data_dir = PROJECT_ROOT / "data"
    db_rel = os.getenv("GOVTECH_DB_PATH", "data/govtech.db")
    db_path = Path(db_rel)
    if not db_path.is_absolute():
        db_path = PROJECT_ROOT / db_path

    snapshots_rel = os.getenv("GOVTECH_SNAPSHOTS_DIR", "data/snapshots")
    snapshots_dir = Path(snapshots_rel)
    if not snapshots_dir.is_absolute():
        snapshots_dir = PROJECT_ROOT / snapshots_dir

    agy_storage_dir = data_dir / "agy_storage"

    return Settings(
        project_root=PROJECT_ROOT,
        db_path=db_path,
        snapshots_dir=snapshots_dir,
        agy_storage_dir=agy_storage_dir,
        data_dir=data_dir,
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        sam_gov_api_key=os.getenv("SAM_GOV_API_KEY", "").strip(),
        host=os.getenv("GOVTECH_HOST", "127.0.0.1"),
        port=int(os.getenv("GOVTECH_PORT", "8000")),
        gemini_model=os.getenv("GOVTECH_GEMINI_MODEL") or None,
    )
