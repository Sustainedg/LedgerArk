"""应用配置加载。

读取顺序（后者覆盖前者）：
    代码默认值  ->  backend/config.yaml  ->  环境变量
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

#: 本文件位于 backend/app/core/config.py，逐级回溯定位各层目录。
#: 注意：目录层级一旦调整，这里必须同步修改，否则会静默找错 config.yaml。
CORE_DIR = Path(__file__).resolve().parent
APP_DIR = CORE_DIR.parent
BACKEND_DIR = APP_DIR.parent
PROJECT_DIR = BACKEND_DIR.parent


# ------------------------------------------------------------------
# 默认值
# ------------------------------------------------------------------
_DEFAULTS: dict[str, Any] = {
    "database": {
        "driver": "sqlite",
        "echo": False,
        "pool_size": 5,
        "max_overflow": 10,
        "pool_recycle": 1800,
        "sqlite": {"path": "../data/ledger.db", "wal": True},
        "postgresql": {
            "host": "127.0.0.1",
            "port": 5432,
            "user": "postgres",
            "password": "postgres",
            "database": "ledger",
            "schema": "public",
        },
    },
    "server": {
        "host": "127.0.0.1",
        "port": 8000,
        "cors_origins": ["*"],
        "serve_static": True,
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _env_bool(name: str) -> bool | None:
    raw = os.getenv(name)
    if raw is None:
        return None
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str) -> int | None:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return None
    try:
        return int(raw.strip())
    except ValueError:
        return None


@dataclass
class Settings:
    """全局配置对象。"""

    raw: dict[str, Any] = field(default_factory=dict)
    db_url_override: str | None = None

    # ---------- 构造 ----------
    @classmethod
    def load(cls, config_path: Path | None = None) -> "Settings":
        path = config_path or (BACKEND_DIR / "config.yaml")
        file_cfg: dict[str, Any] = {}
        if path.exists():
            with path.open("r", encoding="utf-8") as fp:
                file_cfg = yaml.safe_load(fp) or {}

        merged = _deep_merge(_DEFAULTS, file_cfg)

        # 环境变量覆盖
        driver = os.getenv("LEDGER_DB_DRIVER")
        if driver:
            merged["database"]["driver"] = driver.strip().lower()

        host = os.getenv("LEDGER_HOST")
        if host:
            merged["server"]["host"] = host
        port = _env_int("LEDGER_PORT")
        if port:
            merged["server"]["port"] = port

        return cls(raw=merged, db_url_override=os.getenv("LEDGER_DB_URL"))

    # ---------- 数据库 ----------
    @property
    def db(self) -> dict[str, Any]:
        return self.raw["database"]

    @property
    def driver(self) -> str:
        return str(self.db.get("driver", "sqlite")).strip().lower()

    @property
    def echo_sql(self) -> bool:
        env = _env_bool("LEDGER_DB_ECHO")
        return self.db.get("echo", False) if env is None else env

    def build_db_url(self) -> str:
        """产出 SQLAlchemy 连接串。"""
        if self.db_url_override:
            return self.db_url_override

        if self.driver.startswith("postgres"):
            cfg = self.db.get("postgresql", {})
            from urllib.parse import quote_plus

            user = quote_plus(str(cfg.get("user", "postgres")))
            password = quote_plus(str(cfg.get("password", "")))
            host = cfg.get("host", "127.0.0.1")
            port = cfg.get("port", 5432)
            name = quote_plus(str(cfg.get("database", "ledger")))
            auth = f"{user}:{password}" if password else user
            return f"postgresql+psycopg://{auth}@{host}:{port}/{name}"

        # 默认 sqlite
        cfg = self.db.get("sqlite", {})
        raw_path = str(cfg.get("path") or "../data/ledger.db")
        db_path = Path(raw_path)
        if not db_path.is_absolute():
            db_path = (BACKEND_DIR / db_path).resolve()
        db_path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite+pysqlite:///{db_path}"

    @property
    def sqlite_wal(self) -> bool:
        return bool(self.db.get("sqlite", {}).get("wal", True))

    @property
    def sqlite_path(self) -> Path | None:
        """当前 sqlite 库的绝对路径（非 sqlite 驱动时返回 None）。"""
        url = self.build_db_url()
        if not url.startswith("sqlite"):
            return None
        tail = url.split("///", 1)[-1]
        return Path(tail) if tail else None

    # ---------- 服务 ----------
    @property
    def server(self) -> dict[str, Any]:
        return self.raw["server"]

    @property
    def cors_origins(self) -> list[str]:
        raw = self.server.get("cors_origins") or ["*"]
        if isinstance(raw, str):
            return [raw]
        return list(raw)

    @property
    def serve_static(self) -> bool:
        return bool(self.server.get("serve_static", True))

    @property
    def frontend_dir(self) -> Path:
        return PROJECT_DIR / "frontend"


settings = Settings.load()
