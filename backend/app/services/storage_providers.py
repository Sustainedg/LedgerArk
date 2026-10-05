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
import re
from pathlib import Path

import requests

from ..core.config import settings
from ..db.base import new_id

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

    @abc.abstractmethod
    def store(self, content: bytes, filename: str, content_type: str) -> str:
        """落地存储文件内容，返回 ``file_key``。

        方案 A（统一后端中转）的核心方法：后端接收文件流后调此方法，
        由具体 Provider 决定落到本地磁盘还是转发到外部网盘。

        - ``content``：原始文件字节流
        - ``filename``：原始文件名（仅供外部网盘命名用，本地存储用随机 file_key）
        - ``content_type``：MIME 类型
        - 返回值：``file_key``，落库到 ``Attachment.file_key``，供 ``get_preview_url`` 回溯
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
    """本地文件存储。

    文件落到 ``settings.storage_local_dir``（默认 ``data/attachments/``）下，
    ``file_key`` 用 ``att_`` 前缀随机 ID 命名（不含用户输入，无目录穿越风险）。
    预览走后端 ``/attachments-static/{file_key}`` 路由（同源静态文件）。

    ⚠️ 本地模式文件流经后端落盘，是红线 1 的明确例外（本地无外部网盘可直传）。
    仅用于无外部网盘的开发 / 个人场景；生产环境大文件应走 ``cloudreve`` / ``s3``。
    """

    name = "local"

    def store(self, content: bytes, filename: str, content_type: str) -> str:
        """写入本地磁盘，返回 ``file_key``。

        ``file_key`` 用 ``att_`` 前缀随机 ID，不含用户输入的文件名 ——
        既避免目录穿越，也避免中文文件名在文件系统里的编码问题。
        原始文件名单独存在 ``Attachment.file_name`` 字段。
        """
        file_key = new_id("att_")
        target_dir = settings.storage_local_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / file_key).write_bytes(content)
        log.info("本地附件已落盘 | file_key=%s size=%s", file_key, len(content))
        return file_key

    def get_upload_instruction(self, filename: str, content_type: str) -> dict:
        """方案 A 走后端中转，不签发前端直传指令。

        返回指向后端上传端点的说明书，仅供 ``get_upload_token`` 服务统一调用
        （前端实际走 ``POST /api/attachments/upload`` multipart 上传）。
        """
        return {
            "url": "/api/attachments/upload",
            "method": "POST",
            "headers": {},
            "form_fields": {},
            "file_key": new_id("att_"),
        }

    def get_preview_url(self, file_key: str) -> str:
        """返回同源静态托管 URL（``/attachments-static/{file_key}``）。

        ``main.py`` 注册了 ``/attachments-static/{filename}`` 路由托管本地附件目录。
        """
        return f"/attachments-static/{file_key}"


# ------------------------------------------------------------------
# Cloudreve 网盘
# ------------------------------------------------------------------
class CloudreveProvider(StorageProvider):
    """Cloudreve v4 网盘适配器。

    认证流程（v4 API）::

        POST {base_url}/api/v4/session/token
            body: {"email": "...", "password": "...", "captcha": "", "ticket": ""}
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
    #: 请求超时（秒）
    TIMEOUT = 10

    def __init__(self, base_url: str = "", email: str = "",
                 password: str = "") -> None:
        self.base_url: str = self._normalize_base_url(base_url or settings.storage_cloudreve_base_url)
        self.email: str = email or settings.storage_cloudreve_email
        self.password: str = password or settings.storage_cloudreve_password

    @staticmethod
    def _normalize_base_url(url: str) -> str:
        """规范化 base_url：去尾部斜杠、补 http(s) 前缀、去多余 /api/v4 后缀。

        用户可能在配置里填 ``https://cloud.example.com`` 或
        ``https://cloud.example.com/api/v4`` —— 统一输出前者，
        拼接时再补 ``API_PREFIX``。
        """
        url = (url or "").strip().rstrip("/")
        if not url:
            return ""
        if not url.startswith("http://") and not url.startswith("https://"):
            url = "https://" + url
        url = re.sub(r"/api/v4/?$", "", url)
        url = re.sub(r"/api/?$", "", url)
        return url.rstrip("/")

    def _api_url(self, path: str) -> str:
        """拼接完整 API URL：``{base_url}/api/v4/{path}``。"""
        return f"{self.base_url}{self.API_PREFIX}/{path.lstrip('/')}"

    # ---------- 认证 ----------
    def _login(self) -> str:
        """用 email + password 登录，返回 ``access_token``。

        调用 ``POST /api/v4/session/token``。失败时抛 ``ValueError``，
        由调用方（``test_connection`` / ``get_upload_instruction`` 等）捕获。

        ``captcha`` / ``ticket`` 发空串 —— Cloudreve 站点未启用验证码时
        直接放行；启用了则返回 40026 错误码，调用方可据此提示用户。
        """
        if not self.base_url:
            raise ValueError("Cloudreve base_url 未配置")
        if not self.email or not self.password:
            raise ValueError("Cloudreve 登录邮箱或密码未配置")
        url = self._api_url("/session/token")
        body = {
            "email": self.email,
            "password": self.password,
            "captcha": "",
            "ticket": "",
        }
        resp = requests.post(
            url, json=body, timeout=self.TIMEOUT,
            headers={"Content-Type": "application/json"},
        )
        raw = resp.json()
        if raw.get("code") != 0:
            raise ValueError(raw.get("msg") or "登录失败")
        token = (raw.get("data") or {}).get("token") or {}
        access_token = token.get("access_token")
        if not access_token:
            raise ValueError("登录响应中缺少 access_token")
        return access_token

    def _request(self, method: str, path: str, token: str = None,
                 **kwargs) -> requests.Response:
        """发送已认证的 API 请求。

        ``token`` 省略时自动登录获取。``kwargs`` 透传给 ``requests.request``。
        """
        if token is None:
            token = self._login()
        url = self._api_url(path)
        headers = kwargs.pop("headers", {})
        headers["Authorization"] = f"Bearer {token}"
        kwargs.setdefault("timeout", self.TIMEOUT)
        return requests.request(method, url, headers=headers, **kwargs)

    @staticmethod
    def _check(resp: requests.Response) -> dict:
        """解析 Cloudreve 响应，``code != 0`` 时抛 ``ValueError``。"""
        raw = resp.json()
        if raw.get("code") != 0:
            raise ValueError(raw.get("msg") or "Cloudreve API 错误")
        return raw.get("data") or {}

    # ---------- 文件操作（云盘管理页面） ----------
    @staticmethod
    def _normalize_file_obj(f: dict) -> dict:
        """把 Cloudreve v4 的文件对象归一成前端期望的格式。

        v4 返回 ``type`` 为整数（0=文件, 1=目录），URI 字段名为 ``path``；
        前端期望 ``is_dir`` 布尔与 ``uri`` 字段。
        """
        return {
            "id": f.get("id", ""),
            "name": f.get("name", ""),
            "uri": f.get("path", ""),
            "is_dir": f.get("type", 0) == 1,
            "size": f.get("size", 0),
            "created_at": f.get("created_at", ""),
            "updated_at": f.get("updated_at", ""),
        }

    def list_files(self, uri: str = "cloudreve://my/", page: int = 1,
                   page_size: int = 50) -> dict:
        """列出目录下的文件和子目录。

        ``GET /api/v4/file?uri=...&page=...&page_size=...``
        返回归一化后的 ``{"objects": [...], "parent": {...}, ...}``。
        """
        resp = self._request("GET", "/file", params={
            "uri": uri, "page": page, "page_size": page_size,
        })
        raw = self._check(resp)
        if isinstance(raw, dict) and "files" in raw:
            raw["objects"] = [self._normalize_file_obj(f) for f in raw["files"]]
        return raw

    def upload_file(self, uri: str, content: bytes,
                    content_type: str = "application/octet-stream") -> dict:
        """上传文件（PUT 原始二进制流）。

        ``PUT /api/v4/file/content?uri=...``
        ``content`` 是原始字节，``uri`` 是目标完整路径（含文件名）。
        """
        resp = self._request(
            "PUT", "/file/content",
            params={"uri": uri}, data=content,
            headers={"Content-Type": content_type},
        )
        return self._check(resp)

    def get_download_url(self, uris: list[str]) -> list:
        """获取文件下载 / 预览链接。

        ``POST /api/v4/file/url`` body ``{"uris": [...]}``
        返回下载链接列表。
        """
        resp = self._request("POST", "/file/url", json={"uris": uris})
        return self._check(resp)

    def delete_files(self, uris: list[str]) -> dict:
        """删除文件 / 目录。

        ``DELETE /api/v4/file`` body ``{"uris": [...]}``
        """
        resp = self._request("DELETE", "/file", json={"uris": uris})
        return self._check(resp)

    def rename_file(self, uri: str, new_name: str) -> dict:
        """重命名文件 / 目录。

        ``POST /api/v4/file/rename`` body ``{"uri": "...", "new_name": "..."}``
        """
        resp = self._request("POST", "/file/rename", json={
            "uri": uri, "new_name": new_name,
        })
        return self._check(resp)

    def create_directory(self, uri: str) -> dict:
        """创建文件夹。

        ``POST /api/v4/file/create`` body ``{"uri": "...", "type": "folder"}``
        """
        resp = self._request("POST", "/file/create", json={
            "uri": uri, "type": "folder",
        })
        return self._check(resp)

    # ---------- 上传 ----------
    def store(self, content: bytes, filename: str, content_type: str) -> str:
        """转发文件到 Cloudreve 网盘，返回完整 URI 作为 ``file_key``。

        目标 URI：``cloudreve://my/{base_path}/{att_id}_{safe_name}``。
        - ``base_path`` 来自配置（``storage.cloudreve.base_path``），空则落根目录
        - ``att_id`` 随机前缀防同名冲突
        - ``safe_name`` 对文件名做穿越防护（去 ``/`` ``\\``）
        """
        if not self.base_url:
            raise ValueError(
                "Cloudreve base_url 未配置；请在 config.yaml 的 storage.cloudreve.base_url 填入端点"
            )
        base_uri = settings.storage_cloudreve_base_uri  # cloudreve://my/{base_path}/
        safe_name = re.sub(r"[/\\]", "_", filename or "untitled")
        file_key = f"{base_uri}{new_id('att_')}_{safe_name}"
        self.upload_file(file_key, content, content_type)
        log.info("Cloudreve 附件已上传 | file_key=%s size=%s", file_key, len(content))
        return file_key

    def get_upload_instruction(self, filename: str, content_type: str) -> dict:
        """方案 A 走后端中转，不签发前端直传指令。

        前端实际走 ``POST /api/attachments/upload`` multipart 上传，
        后端调 ``store()`` 转发到 Cloudreve。本方法仅供 ``get_upload_token``
        服务统一调用，不会被前端直接使用。
        """
        return {
            "url": "/api/attachments/upload",
            "method": "POST",
            "headers": {},
            "form_fields": {},
            "file_key": f"{settings.storage_cloudreve_base_uri}{new_id('att_')}_{filename}",
        }

    # ---------- 预览 ----------
    def get_preview_url(self, file_key: str) -> str:
        """调 ``POST /api/v4/file/url`` 获取临时下载链接。

        ``file_key`` 存的是完整 Cloudreve URI（如
        ``cloudreve://my/附件/att_xxx_发票.pdf``），直接传给 ``get_download_url``。
        返回的临时链接由 ``GET /api/attachments/{id}/view`` 302 重定向到。
        """
        if not self.base_url:
            raise ValueError(
                "Cloudreve base_url 未配置；请在 config.yaml 的 storage.cloudreve.base_url 填入端点"
            )
        urls = self.get_download_url([file_key])
        if isinstance(urls, list) and urls:
            first = urls[0]
            url = first.get("url") if isinstance(first, dict) else first
            if url:
                return url
        raise ValueError(f"Cloudreve 未返回下载链接（file_key={file_key}）")

    # ---------- 连通性检查 ----------
    def test_connection(self) -> dict:
        """连通性检查：用 email + password 登录 Cloudreve v4。

        调用 ``POST /api/v4/session/token``，能拿到 ``access_token`` 即说明
        ``base_url`` 可达且凭据有效。超时 10 秒。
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
        except requests.exceptions.Timeout:
            return {"ok": False, "error": "连接超时（10 秒）", "message": None}
        except requests.exceptions.SSLError as exc:
            return {"ok": False, "error": f"SSL 证书验证失败：{exc}", "message": None}
        except requests.exceptions.ConnectionError as exc:
            return {"ok": False, "error": f"无法连接：{exc}", "message": None}
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "message": None}
        except Exception as exc:                     # noqa: BLE001
            return {"ok": False, "error": f"未知错误：{type(exc).__name__}: {exc}", "message": None}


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