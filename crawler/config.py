"""项目配置加载器（纯 Python 标准库，无外部依赖）。"""

from __future__ import annotations

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CRAWLER_DIR = ROOT_DIR / "crawler"
DATA_DIR = ROOT_DIR / "data"
SITE_DIR = ROOT_DIR / "site"
SITE_DATA_DIR = SITE_DIR / "data"
DB_PATH = DATA_DIR / "jobs.db"
EMPLOYER_DICT_PATH = CRAWLER_DIR / "data" / "employer_dict.json"
SOURCES_CONFIG_PATH = CRAWLER_DIR / "sources_config.json"
MANUAL_JOBS_PATH = CRAWLER_DIR / "data" / "manual_jobs.json"


def _load_dotenv_file(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_env() -> None:
    """按优先级加载根目录和 crawler 目录下的 .env（不覆盖已有环境变量）。"""
    _load_dotenv_file(ROOT_DIR / ".env")
    _load_dotenv_file(CRAWLER_DIR / ".env")


load_env()

SITE_URL: str = os.getenv("SITE_URL", "https://zhaopin.baofulc2027.top").rstrip("/")
SITE_TITLE: str = os.getenv("SITE_TITLE", "2027届计算机校招聚合看板")

LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "https://newapi.dragon3api.com/v1").rstrip("/")
LLM_API_KEY: str = os.getenv("LLM_API_KEY", "").strip()
LLM_MODEL: str = os.getenv("LLM_MODEL", "").strip()

HTTP_TIMEOUT_SECONDS: int = int(os.getenv("HTTP_TIMEOUT_SECONDS", "12"))
CLOSING_SOON_DAYS: int = int(os.getenv("CLOSING_SOON_DAYS", "7"))

SUPABASE_URL: str = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_SERVICE_KEY: str = os.getenv("SUPABASE_SERVICE_KEY", "").strip()
