"""应用配置加载。

读取顺序（后者覆盖前者）：
    代码默认值  ->  backend/config.yaml  ->  环境变量

本模块同时是**配置文件唯一的读写入口**：``write_driver()`` 允许运行期把
``database.driver`` 写回 ``config.yaml``（设置页的「数据库」标签用它）。
写回是**外科式改写**：只动 driver 那一行，注释与排版原样保留。
"""
from __future__ import annotations

import os
import re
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


def resolve_config_path() -> Path:
    """定位配置文件。

    默认 ``backend/config.yaml``；``LEDGER_CONFIG_PATH`` 可指向别处。
    这个开关有两个用途：多套部署各用各的配置；以及让「切换数据库驱动」
    这类**会写文件**的操作能在临时配置上被隔离验证，不污染真实配置。
    """
    raw = os.getenv("LEDGER_CONFIG_PATH")
    if raw and raw.strip():
        return Path(raw.strip()).expanduser().resolve()
    return BACKEND_DIR / "config.yaml"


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
    #: 功能模块开关。关掉某个模块 ⇒ 它的路由**根本不注册**（不是运行时返回 404），
    #: 前端也不渲染入口、不注册视图。改这里**必须重启后端**
    #: —— 与 ``database.driver`` 同一条规矩，因为路由装配发生在启动期。
    #:
    #: **缺省全开**：老配置文件里没有 ``modules`` 这一段时，模块照常启用。
    #: 缺省写成 False 是最危险的一种写法 —— 老用户升级后模块凭空消失，
    #: 而账本数据还在，只会以为程序坏了。
    "modules": {
        "investment": True,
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
    #: 配置文件里**实际写了什么**（未经默认值合并）。
    #: 「下次启动会用什么驱动」必须看它，而不是看被默认值填满的 ``raw`` ——
    #: 否则用户删掉 driver 行后，界面会以为文件指定了 sqlite。
    file_raw: dict[str, Any] = field(default_factory=dict)
    config_path: Path = field(default_factory=resolve_config_path)

    # ---------- 构造 ----------
    @classmethod
    def load(cls, config_path: Path | None = None) -> "Settings":
        path = config_path or resolve_config_path()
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

        # 功能模块开关：``LEDGER_MODULES_INVESTMENT=false``。
        # 存在的意义是「起一个关停态实例」不需要新的机制 —— 临时实例 / e2e 直接用
        # 环境变量就能验证「模块关干净了没有」，不必去改配置文件。
        modules_cfg = merged.setdefault("modules", {})
        for name in {*_DEFAULTS["modules"], *modules_cfg}:
            flag = _env_bool(f"LEDGER_MODULES_{name.upper()}")
            if flag is not None:
                modules_cfg[name] = flag

        return cls(
            raw=merged,
            db_url_override=os.getenv("LEDGER_DB_URL"),
            file_raw=file_cfg,
            config_path=path,
        )

    # ---------- 数据库 ----------
    @property
    def db(self) -> dict[str, Any]:
        return self.raw["database"]

    @property
    def driver(self) -> str:
        return str(self.db.get("driver", "sqlite")).strip().lower()

    @property
    def file_driver(self) -> str | None:
        """配置文件里写着的 driver；没写返回 None（此时生效的是默认值 sqlite）。"""
        raw = (self.file_raw or {}).get("database")
        if not isinstance(raw, dict):
            return None
        value = raw.get("driver")
        return str(value).strip().lower() if value else None

    @property
    def default_driver(self) -> str:
        return str(_DEFAULTS["database"]["driver"]).strip().lower()

    @property
    def next_driver(self) -> str:
        """**下次启动**会用到的驱动。

        优先级与 `Settings.load` 完全一致：环境变量 > 配置文件 > 默认值。
        这个属性和「当前正在跑的驱动」不一致时，就是「需要重启」。
        """
        env = os.getenv("LEDGER_DB_DRIVER")
        if env and env.strip():
            return env.strip().lower()
        return self.file_driver or self.default_driver

    @property
    def env_lock(self) -> str | None:
        """哪个环境变量接管了数据库选择；没有接管返回 None。

        被接管时改配置文件**不会生效**，所以设置页必须据此禁用切换并说明原因，
        否则用户会「切了、重启了、什么都没变」。
        """
        if os.getenv("LEDGER_DB_URL"):
            return "LEDGER_DB_URL"
        if os.getenv("LEDGER_DB_DRIVER"):
            return "LEDGER_DB_DRIVER"
        return None

    @property
    def echo_sql(self) -> bool:
        env = _env_bool("LEDGER_DB_ECHO")
        return self.db.get("echo", False) if env is None else env

    def build_db_url(self) -> str:
        """产出**当前生效**的 SQLAlchemy 连接串。"""
        if self.db_url_override:
            return self.db_url_override
        url = self.build_url_for(self.driver)
        # 首次运行时把 sqlite 所在目录建出来，否则 SQLAlchemy 连不出这个文件。
        # 只对「当前生效」的连接串做这件事 —— 候选驱动的探测不该有建目录的副作用。
        if url.startswith("sqlite+pysqlite:///"):
            Path(url.split("///", 1)[-1]).parent.mkdir(parents=True, exist_ok=True)
        return url

    def build_url_for(self, driver: str) -> str:
        """按指定驱动产出连接串（**忽略** ``LEDGER_DB_URL`` 覆盖）。

        设置页要展示「切过去之后连的是哪个库」，所以这里必须能算出**另一个**
        驱动的目标，而不能被当前覆盖串带跑。
        """
        key = (driver or "sqlite").strip().lower()

        if key.startswith("postgres"):
            cfg = self.db.get("postgresql", {})
            from urllib.parse import quote_plus

            user = quote_plus(str(cfg.get("user", "postgres")))
            password = quote_plus(str(cfg.get("password", "")))
            host = cfg.get("host", "127.0.0.1")
            port = cfg.get("port", 5432)
            name = quote_plus(str(cfg.get("database", "ledger")))
            auth = f"{user}:{password}" if password else user
            return f"postgresql+psycopg://{auth}@{host}:{port}/{name}"

        cfg = self.db.get("sqlite", {})
        raw_path = str(cfg.get("path") or "../data/ledger.db")
        db_path = Path(raw_path)
        if not db_path.is_absolute():
            db_path = (BACKEND_DIR / db_path).resolve()
        return f"sqlite+pysqlite:///{db_path}"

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

    # ---------- 功能模块 ----------
    def module_enabled(self, name: str) -> bool:
        """功能模块是否启用（``config.yaml`` 的 ``modules`` 段）。

        **缺省 True**：文件里没有 ``modules`` 段、或没有这个模块的键时，模块照常
        启用 —— 见 ``_DEFAULTS`` 里的说明（缺省写成 False 会让老用户升级后
        模块凭空消失，而账本数据还在，只会以为程序坏了）。
        """
        return bool((self.raw.get("modules") or {}).get(name, True))

    @property
    def frontend_dir(self) -> Path:
        return PROJECT_DIR / "frontend"


# ------------------------------------------------------------------
# 配置文件回写（`database.driver`）
# ------------------------------------------------------------------
#: 匹配一行 `driver: xxx`（可带缩进、可带行尾注释）
_DRIVER_LINE = re.compile(r"^(?P<indent>\s*)driver\s*:\s*(?P<value>[^#\r\n]*?)\s*(?P<comment>#.*)?$")
#: 匹配顶层 `database:` 键（行首无缩进）
_TOP_KEY = re.compile(r"^(?P<indent>\s*)(?P<key>[A-Za-z_][\w-]*)\s*:")


def _find_database_block(lines: list[str]) -> tuple[int, int]:
    """返回顶层 ``database:`` 的 (行号, 子项缩进)；找不到返回 (-1, 2)。"""
    for index, line in enumerate(lines):
        if line[:1].isspace():
            continue
        match = _TOP_KEY.match(line)
        if match and match.group("key") == "database":
            # 子项缩进沿用文件里已有的写法（默认 2 空格）
            for follow in lines[index + 1:]:
                if not follow.strip() or follow.lstrip().startswith("#"):
                    continue
                if follow[:1].isspace():
                    return index, len(follow) - len(follow.lstrip())
                break
            return index, 2
    return -1, 2


def _rewrite_driver(text: str, driver: str) -> str:
    """把 ``driver`` 写进 ``database.driver``，其余内容逐字节保留。"""
    lines = text.splitlines(keepends=True)
    db_index, child_indent = _find_database_block(lines)

    if db_index >= 0:
        # 只在 database 块内找 driver：块从 database 的下一行开始，
        # 到下一个「行首无缩进且非空非注释」的顶层键为止。
        for index in range(db_index + 1, len(lines)):
            line = lines[index]
            if line.strip() and not line[:1].isspace() and not line.lstrip().startswith("#"):
                break
            match = _DRIVER_LINE.match(line.rstrip("\n").rstrip("\r"))
            if not match:
                continue
            tail = ""
            if match.group("comment"):
                tail = "  " + match.group("comment")
            newline = "\n" if line.endswith("\n") else ""
            lines[index] = f"{match.group('indent')}driver: {driver}{tail}{newline}"
            return "".join(lines)

        # database 存在但没有 driver 行 → 紧跟着插一行
        newline = "\n"
        if not lines[db_index].endswith("\n"):
            lines[db_index] = lines[db_index] + newline
        insert_at = db_index + 1
        lines.insert(insert_at, f"{' ' * child_indent}driver: {driver}{newline}")
        return "".join(lines)

    # 连 database 块都没有 → 追加一块
    if lines and not lines[-1].endswith("\n"):
        lines[-1] = lines[-1] + "\n"
    if lines and lines[-1].strip():
        lines.append("\n")
    lines.append("database:\n")
    lines.append(f"  driver: {driver}\n")
    return "".join(lines)


def write_driver(driver: str, path: Path | None = None) -> Path:
    """把 ``database.driver`` 写回配置文件，**保留全部注释与排版**。

    为什么不用 ``yaml.safe_dump`` 整份重写：``config.yaml`` 里每一段都带着
    说明性注释（优先级、各字段含义），dump 一次就全没了，之后没人知道
    ``pool_recycle`` 该填什么。所以这里走「逐行外科式改写」。

    写入是原子的（先写临时文件再 ``os.replace``），写完还会**回读校验**：
    新内容必须能解析且 ``database.driver`` 正是目标值，否则把原文件还原并报错——
    宁可切换失败，也不能留下一个下次启动直接崩掉的配置。
    """
    target = path or settings.config_path
    target.parent.mkdir(parents=True, exist_ok=True)
    original = target.read_text(encoding="utf-8") if target.exists() else ""

    updated = _rewrite_driver(original, driver)

    tmp = target.parent / f"{target.name}.tmp"
    tmp.write_text(updated, encoding="utf-8")
    os.replace(tmp, target)

    try:
        with target.open("r", encoding="utf-8") as fp:
            reloaded = yaml.safe_load(fp) or {}
        if ((reloaded.get("database") or {}).get("driver")) != driver:
            raise ValueError("回读校验失败：driver 未落成目标值")
    except Exception:
        # 还原现场，绝不把坏配置留在磁盘上
        tmp.write_text(original, encoding="utf-8")
        os.replace(tmp, target)
        raise

    return target


settings = Settings.load()


def modules_enabled(name: str) -> bool:
    """``settings.module_enabled`` 的模块级快捷方式 —— 路由装配处读它。

    ⚠️ 得到的值在**整个进程生命周期内不变**：路由装配发生在启动期
    （``main.py`` 里那个静态元组），所以改 ``config.yaml`` 必须重启才生效，
    与 ``database.driver`` 是同一条规矩。

    关停一个模块要**四道闸同时落**（后端不注册路由 / 菜单不渲染 /
    路由 ``guard`` 回退 / 设置标签不出现），这里只是其中的第一道。
    """
    return settings.module_enabled(name)
