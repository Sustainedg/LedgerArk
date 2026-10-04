# AI生成
"""对象存储适配器抽象层（Vendor-agnostic）。

红线 1：文件流**绝不**经过 FastAPI 后端中转。Provider 只签发「上传指令」
与「预览链接」，不接收任何文件内容。

红线 3：所有 Provider 实现同一套抽象，表结构（``attachments`` 表）不绑
任何具体存储商。切换 Cloudreve → OSS / MinIO 只需新增一个 Provider 实现
+ 改 ``STORAGE_ENGINE`` 配置，表结构与业务代码不动。

工厂
----
``get_storage_provider(engine=None)`` 按配置实例化 Provider。
``engine`` 省略时读 ``settings.storage_engine``。
"""
from __future__ import annotations

import abc
import json
import logging
import urllib.error
import urllib.request

from ..core.config import settings

log = logging.getLogger("ledger.storage")


# ------------------------------------------------------------------
# 抽象基类
# ------------------------------------------------------------------
class StorageProvider(abc.ABC):
    """对象存储适配器抽象基类。

    每个具体实现负责对接一家存储商（Cloudreve / OSS / MinIO / 本地 …），
    向上层提供两个能力：签发直传指令、生成预览链接。**不接触文件流**。
    """

    #: Provider 标识，落库到 ``Attachment.provider`` 字段。
    #: 与 ``core/config.py::STORAGE_ENGINE`` 的关系：配置项决定**新上传**
    #: 走哪个 provider，``Attachment.provider`` 记录**这一条**当初用了哪个
    #: —— 两者可以不同（切了存储商之后老附件仍指向原来的 provider）。
    name: str = "abstract"

    @abc.abstractmethod
    def get_upload_instruction(self, filename: str, content_type: str) -> dict:
        """签发直传指令，返回给前端的 JSON「上传说明书」。

        前端按此说明书直传网盘，**文件流不经过本后端**（红线 1）。
        返回结构约定::

            {
                "url": "https://...",        # 直传目标地址
                "method": "POST",            # HTTP 方法（POST / PUT）
                "headers": {...},            # 请求头（含鉴权凭证）
                "form_fields": {...},        # 表单字段（如 S3 的 policy/signature）
                "file_key": "...",           # 预期文件 key（上传成功后带回 bind 接口）
            }

        ``file_key`` 是外部网盘返回的唯一文件 ID 或 Object Key。前端直传
        成功后把它带回 ``POST /api/attachments/bind``，后端据此登记元数据。
        """

    @abc.abstractmethod
    def get_preview_url(self, file_key: str) -> str:
        """根据 ``file_key`` 生成预览 / 下载链接。

        可以是永久链接（local / 公开桶）或临时签名链接（私有桶 / Cloudreve）。
        ``GET /api/attachments/{id}/view`` 会 302 重定向到本方法返回的 URL。
        """

    def test_connection(self) -> dict:
        """连通性检查，返回 ``{"ok": bool, "message": str, "error": str | None}``。

        非抽象：默认实现返回 ok=True，具体 Provider 按需覆写。
        设置页「测试连接」按钮调此方法，**不写配置、不传文件**。
        """
        return {"ok": True, "message": f"{self.name} 存储就绪"}


# ------------------------------------------------------------------
# 本地存储（开发 / 测试 fallback）
# ------------------------------------------------------------------
class LocalProvider(StorageProvider):
    """本地文件存储骨架。

    第一期作为 fallback / 开发环境用。文件落到 ``data/attachments/`` 下，
    预览走后端静态托管。

    ⚠️ 本地模式本质上是「伪直传」：文件仍需经某个端点落到磁盘。严格的红线 1
    在生产环境应走 ``cloudreve`` / ``s3``；``local`` 仅用于无外部网盘的开发场景。
    具体实现（PUT 端点 / 静态托管路径）由用户后续填充。
    """

    name = "local"

    def get_upload_instruction(self, filename: str, content_type: str) -> dict:
        # TODO: 生成 file_key + 返回直传指令。
        # 本地模式下可走 PUT 到 /api/attachments/local-upload（开发环境专用），
        # 但该端点接收文件流，与红线 1 相悖 —— 仅限开发环境，生产禁用。
        raise NotImplementedError(
            "LocalProvider.get_upload_instruction 暂未实现；"
            "开发环境请配置 STORAGE_ENGINE=cloudreve 并填 Cloudreve 端点"
        )

    def get_preview_url(self, file_key: str) -> str:
        # TODO: 返回 /attachments/{file_key} 的静态托管 URL
        raise NotImplementedError(
            f"LocalProvider.get_preview_url 暂未实现（file_key={file_key}）"
        )


# ------------------------------------------------------------------
# Cloudreve 网盘
# ------------------------------------------------------------------
class CloudreveProvider(StorageProvider):
    """Cloudreve v4 网盘适配器。

    认证流程（v4 API）::

        POST {base_url}/api/v4/session/token
            body: {"email": "...", "password": "..."}
            -> {"code": 0, "data": {"token": {"access_token": "...", ...}}}

    后续请求带 ``Authorization: Bearer {access_token}``。
    token 有过期时间，本 Provider 每次调用都重新登录（简化实现，
    避免在无状态服务端维护 token 缓存）。

    上传 / 下载的具体端点逻辑待填充（get_upload_instruction /
    get_preview_url 仍为 NotImplementedError 占位）。
    """

    name = "cloudreve"
    #: Cloudreve v4 API 前缀
    API_PREFIX = "/api/v4"

    def __init__(self, base_url: str = "", email: str = "",
                 password: str = "") -> None:
        self.base_url: str = (base_url or settings.storage_cloudreve_base_url).rstrip("/")
        self.email: str = email or settings.storage_cloudreve_email
        self.password: str = password or settings.storage_cloudreve_password

    # ---------- 认证 ----------
    def _login(self) -> str:
        """用 email + password 登录，返回 ``access_token``。

        调用 ``POST /api/v4/session/token``。失败时抛 ``ValueError``，
        由调用方（``test_connection`` / ``get_upload_instruction`` 等）捕获。
        """
        if not self.base_url:
            raise ValueError("Cloudreve base_url 未配置")
        if not self.email or not self.password:
            raise ValueError("Cloudreve 登录邮箱或密码未配置")
        url = self.base_url + self.API_PREFIX + "/session/token"
        body = json.dumps({"email": self.email, "password": self.password}).encode()
        req = urllib.request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = json.loads(resp.read())
        if raw.get("code") != 0:
            raise ValueError(raw.get("msg") or "登录失败")
        token = (raw.get("data") or {}).get("token") or {}
        access_token = token.get("access_token")
        if not access_token:
            raise ValueError("登录响应中缺少 access_token")
        return access_token

    # ---------- 上传 ----------
    def get_upload_instruction(self, filename: str, content_type: str) -> dict:
        """签发上传指令（待填充）。

        v4 上传流程：登录 → ``POST /api/v4/file/create`` 创建上传会话 →
        返回直传 URL + 表单字段 → 前端直传 → 回调完成。
        具体实现需按 Cloudreve v4 的 ``CreateFileService`` 请求体填充。
        """
        if not self.base_url:
            raise ValueError(
                "Cloudreve base_url 未配置；请在 config.yaml 的 storage.cloudreve.base_url 填入端点"
            )
        raise NotImplementedError(
            "CloudreveProvider.get_upload_instruction 待填充："
            "请按 Cloudreve v4 API 实现 POST /api/v4/file/create 上传流程"
        )

    # ---------- 预览 ----------
    def get_preview_url(self, file_key: str) -> str:
        """生成预览 / 下载链接（待填充）。

        v4 下载流程：登录 → ``POST /api/v4/file/url`` 获取下载 URL。
        """
        if not self.base_url:
            raise ValueError(
                "Cloudreve base_url 未配置；请在 config.yaml 的 storage.cloudreve.base_url 填入端点"
            )
        raise NotImplementedError(
            f"CloudreveProvider.get_preview_url 待填充（file_key={file_key}）"
        )

    # ---------- 连通性检查 ----------
    def test_connection(self) -> dict:
        """连通性检查：用 email + password 登录 Cloudreve v4。

        调用 ``POST /api/v4/session/token``，能拿到 ``access_token`` 即说明
        ``base_url`` 可达且凭据有效。用标准库 ``urllib``，超时 10 秒。
        """
        if not self.base_url:
            return {"ok": False, "error": "Cloudreve base_url 未配置", "message": None}
        if not self.email or not self.password:
            return {"ok": False, "error": "Cloudreve 登录邮箱或密码未配置", "message": None}
        try:
            token = self._login()
            return {
                "ok": True,
                "message": f"Cloudreve 连接正常，登录成功（{self.base_url}）",
                "error": None,
            }
        except urllib.error.HTTPError as exc:
            # 401/403 = 凭据错误，404 = 端点不存在，其他 = 服务端问题
            detail = ""
            try:
                detail = json.loads(exc.read()).get("msg") or ""
            except Exception:                       # noqa: BLE001
                pass
            msg = detail or exc.reason
            return {"ok": False, "error": f"HTTP {exc.code}：{msg}", "message": None}
        except urllib.error.URLError as exc:
            return {"ok": False, "error": f"无法连接：{exc.reason}", "message": None}
        except (TimeoutError, OSError) as exc:
            return {"ok": False, "error": f"连接超时或失败：{exc}", "message": None}
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "message": None}


# ------------------------------------------------------------------
# 工厂
# ------------------------------------------------------------------
_PROVIDERS: dict[str, type[StorageProvider]] = {
    "local": LocalProvider,
    "cloudreve": CloudreveProvider,
}


def get_storage_provider(engine: str | None = None) -> StorageProvider:
    """按配置实例化 Provider。

    ``engine`` 省略时读 ``settings.storage_engine``。每次调用返回新实例，
    避免持有可变状态（如 Cloudreve 临时 token）跨请求泄漏。
    """
    key = (engine or settings.storage_engine).strip().lower()
    cls = _PROVIDERS.get(key)
    if cls is None:
        raise ValueError(
            f"未知存储引擎：{key!r}（可选：{', '.join(sorted(_PROVIDERS))}）"
        )
    return cls()


def available_engines() -> tuple[str, ...]:
    """已注册的存储引擎列表（设置页展示用）。"""
    return tuple(sorted(_PROVIDERS))