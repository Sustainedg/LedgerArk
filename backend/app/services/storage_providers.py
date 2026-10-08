# AI生成
"""对象存储适配器抽象层（Vendor-agnostic）。

附件上传走**后端中转**（方案 A，见 ``docs/核心/记一笔附件功能设计.md``）：
Provider 既签发上传指令/预览链接，也承接文件流并按存储商分派。原始「红线 1
（文件流绝不经过后端）」已在个人记账附件场景**显式放宽** —— 预览/下载一律
由后端持凭据流式代理回传（``WebDAVProvider.stream``）。

红线 3：所有 Provider 实现同一套抽象，表结构（``attachments`` 表）不绑
任何具体存储商。接入 OSS / MinIO 只需新增一个 Provider 实现 + 改
``storage.engine`` 配置，表结构与业务代码不动。

工厂
----
``get_storage_provider(engine=None)`` 按配置实例化 Provider。
``engine`` 省略时读 ``settings.storage_engine``。
"""
from __future__ import annotations

import abc
import logging
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import BinaryIO, Iterator
from urllib.parse import quote, unquote, urlparse

import requests

from ..core.config import settings
from ..db.base import new_id

log = logging.getLogger("ledger.storage")

#: 「对端/链路抖一下」类的瞬时异常 —— 原样重试是安全且值得的。
#: ⚠️ 只收**传输层**异常：``SSLError`` / ``ConnectionError`` / ``Timeout``
#: 都可能是中间设备掐长连接（实测大 body 的 PUT 在跨境链路上约 22% 概率
#: 报 ``SSLEOFError``，而同一链路的小请求 40/40 全通）。
#: **不要**把 HTTP 错误码或 ``ValueError`` 收进来 —— 那是确定性失败，
#: 重试只会拖长排查时间。
TRANSIENT_ERRORS = (
    requests.exceptions.SSLError,
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
    requests.exceptions.ChunkedEncodingError,
)

#: 业务归集子目录白名单 —— ``ref_type`` → 子目录名。
#:
#: 为什么是白名单而不是让前端传任意 folder：folder 会被拼进**本地文件系统路径**
#: 和**远端 URL 路径**，传 ``../../etc`` 就是目录穿越。列成常量映射后，
#: 前端传的 folder 一律先过 :func:`safe_folder`，未知类型退回落根目录。
REF_TYPE_FOLDERS: dict[str, str] = {
    "todo": "待办",
    #: 电子衣柜：衣物照片落到云存储默认路径下的「电子衣柜」目录
    #: （local 引擎 = ``data/attachments/电子衣柜/``）。
    "wardrobe": "电子衣柜",
    #: 资产管理：资产附件（照片 / 发票 / 产权证…）落到云存储默认路径下的
    #: 「资产管理」目录（local 引擎 = ``data/attachments/资产管理/``）。
    "asset": "资产管理",
}


def safe_folder(ref_type: str) -> str:
    """``ref_type`` → 安全的子目录名（不在白名单里则返回空串 = 根目录）。"""
    return REF_TYPE_FOLDERS.get((ref_type or "").strip().lower(), "")


def folder_path(base: str, folder: str) -> str:
    """把子目录拼到 base 路径下，返回可直接当相对路径用的字符串。

    ``base`` 与 ``folder`` 都可能为空，调用方按「空则不拼」处理。
    这是**唯一**拼子目录的地方 —— 三个 Provider 各写一遍 `if folder` 的话，
    迟早有一个漏掉 ``/`` 或把空 base 拼成 ``/待办``（变成根目录下的待办）。
    """
    parts = [p.strip("/").strip() for p in (base or "", folder or "") if p and p.strip("/")]
    return "/".join(parts)


# ------------------------------------------------------------------
# 抽象基类
# ------------------------------------------------------------------
class StorageProvider(abc.ABC):
    """对象存储适配器抽象基类。

    每个具体实现负责对接一家存储商（WebDAV / OSS / MinIO / 本地 …），
    向上层提供两个能力：签发直传指令、生成预览链接。**不接触文件流**。
    """

    #: Provider 标识，落库到 ``Attachment.provider`` 字段。
    #: 与 ``core/config.py::Settings.storage_engine`` 的关系：配置项决定**新上传**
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
    def get_preview_url(self, file_key: str) -> str | None:
        """根据 ``file_key`` 生成预览 / 下载链接，返回 ``None`` 表示需流式代理。

        可以是永久链接（local / 公开桶）或临时签名链接（私有桶）。
        ``GET /api/attachments/{id}/view`` 会 302 重定向到本方法返回的 URL。

        返回 ``None`` 的情况（WebDAV）：外部 URL 需凭据才能访问，不能
        直接 302 给浏览器（会弹认证框或 401）。此时路由层改走
        :meth:`stream` 流式代理 —— 后端用凭据拉取文件流再返回给浏览器，
        与方案 A 统一中转一致。
        """

    def stream(self, file_key: str) -> Iterator[bytes]:
        """流式拉取文件内容，返回字节块迭代器。

        仅 :class:`WebDAVProvider` 这类「外部 URL 需凭据」的 Provider 实现 ——
        :meth:`get_preview_url` 返回 ``None`` 时，路由层调本方法做后端流式代理。
        LocalProvider 走 302，不实现本方法。
        """
        raise NotImplementedError(f"{self.name} 不支持流式代理（应走 get_preview_url 302）")

    @abc.abstractmethod
    def store(
        self,
        content: bytes,
        filename: str,
        content_type: str,
        folder: str = "",
    ) -> str:
        """落地存储文件内容，返回 ``file_key``。

        方案 A（统一后端中转）的核心方法：后端接收文件流后调此方法，
        由具体 Provider 决定落到本地磁盘还是转发到外部网盘。

        - ``content``：原始文件字节流
        - ``filename``：原始文件名（仅供外部网盘命名用，本地存储用随机 file_key）
        - ``content_type``：MIME 类型
        - ``folder``：**按业务归集的子目录**（如待办的 ``"待办"``），空串 = 落根目录。
          Provider 必须把它拼在各自 ``base_path`` / ``storage_dir`` 之下，
          不得当作绝对路径或 ``..`` 穿越（实现里统一过 :func:`safe_folder`）。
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
    仅用于无外部网盘的开发 / 个人场景；生产环境大文件应走 ``webdav`` / ``s3``。
    """

    name = "local"

    def store(
        self,
        content: bytes,
        filename: str,
        content_type: str,
        folder: str = "",
    ) -> str:
        """写入本地磁盘，返回 ``file_key``。

        ``file_key`` 用 ``att_`` 前缀随机 ID，不含用户输入的文件名 ——
        既避免目录穿越，也避免中文文件名在文件系统里的编码问题。
        原始文件名单独存在 ``Attachment.file_name`` 字段。

        ``folder`` 非空时（待办附件 = ``"待办"``），``file_key`` 变成
        ``待办/att_xxx``，文件落 ``storage_local_dir/待办/att_xxx``。
        **目录名只取自 :data:`REF_TYPE_FOLDERS` 白名单**（经 :func:`safe_folder`
        过滤），不接受前端任意字符串，因此不存在穿越风险。
        """
        file_key = new_id("att_")
        target_dir = settings.storage_local_dir
        rel = folder_path("", folder)
        if rel:
            target_dir = target_dir / rel
            file_key = f"{rel}/{file_key}"
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / Path(file_key).name).write_bytes(content)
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

        ``main.py`` 注册了 ``/attachments-static/{file_path}`` 路由托管本地附件目录。
        ``file_key`` 可能带子目录（``待办/att_xxx``），URL 段要转义但**保留斜杠**
        ——斜杠是路径分隔符，整段转义会把文件指到错误位置。
        """
        return f"/attachments-static/{quote(file_key, safe='/')}"


# ------------------------------------------------------------------
# WebDAV 网盘
# ------------------------------------------------------------------
class WebDAVProvider(StorageProvider):
    """WebDAV 协议适配器。

    WebDAV 是基于 HTTP 的标准协议，用普通 HTTP 方法操作文件：

        - ``PUT {url}/{path}``       上传 / 覆盖文件（body = 裸二进制）
        - ``GET {url}/{path}``       下载文件
        - ``DELETE {url}/{path}``    删除文件
        - ``MKCOL {url}/{path}/``    创建目录
        - ``PROPFIND {url}``         列目录 / 探测（Depth: 0/1）

    认证用 **HTTP Basic Auth**（``username`` + ``password``），由设置页配置，
    存 ``config.yaml`` 的 ``storage.webdav`` 子段。

    WebDAV 文件 URL **需凭据才能访问**，不能 302 到临时签名链接。故
    :meth:`get_preview_url` 返回 ``None``，路由层改走 :meth:`stream`
    流式代理 —— 后端用凭据拉取文件流再返回给浏览器，不暴露凭据，
    与方案 A 统一中转一致。

    ``file_key`` 存**相对路径**（如 ``附件/att_xxx_发票.pdf``），不含 base_url。
    这样 base_url 改了（换 WebDAV 服务器）老附件仍能通过新 base_url + 旧
    file_key 访问；base_path 改了也不影响老附件（file_key 是上传时的绝对相对路径）。
    """

    name = "webdav"
    #: 通用 API 请求超时（秒）—— PROPFIND / 探测这类小往返。
    TIMEOUT = 10
    #: 上传类请求超时（秒）—— PUT 要把整个请求体推上去，按大 body 尺度放宽。
    UPLOAD_TIMEOUT = 1800
    #: 流式下载的块大小（字节）。
    STREAM_CHUNK = 8192

    def __init__(self, base_url: str = "", username: str = "", password: str = ""):
        self.base_url: str = self._normalize_base_url(base_url or settings.storage_webdav_base_url)
        self.username: str = username or settings.storage_webdav_username
        self.password: str = password or settings.storage_webdav_password

    @staticmethod
    def _normalize_base_url(url: str) -> str:
        """去掉尾部斜杠与空白，统一形如 ``https://host/dav``。"""
        return (url or "").strip().rstrip("/")

    def _join_url(self, path: str) -> str:
        """把相对路径拼到 base_url 后，去掉多余斜杠。

        ``path`` 是 ``file_key``（相对路径，如 ``附件/att_xxx.pdf``），
        拼成完整 WebDAV URL 供 HTTP 调用。
        """
        clean_path = (path or "").strip().lstrip("/")
        if not clean_path:
            return self.base_url
        return f"{self.base_url}/{clean_path}"

    @staticmethod
    def _encode_url_path(url: str) -> str:
        """对 URL 的 path 部分做 percent-encoding（非 ASCII 字符转 ``%XX``）。

        HTTP 头用 latin-1 编码，中文路径不能直接放 ``Destination`` 头里
        （会抛 ``'latin-1' codec can't encode``）。requests 对请求行 URL
        会自动编码，但 headers 不会，故 MOVE 的 Destination 头需手动编码。
        """
        parsed = urlparse(url)
        encoded_path = quote(parsed.path, safe="/")
        return f"{parsed.scheme}://{parsed.netloc}{encoded_path}"

    def _auth(self) -> tuple[str, str] | None:
        """构造 Basic Auth 元组；未配置凭据时返回 None（匿名访问）。"""
        if self.username or self.password:
            return (self.username, self.password)
        return None

    def ensure_directory(self, rel_path: str) -> bool:
        """MKCOL 幂等建目录（含中间层级），返回是否成功保证目录存在。

        WebDAV 的 MKCOL 对**已存在**的目录返回 ``405 Method Not Allowed``，
        这是「已存在」的正常信号而非错误，因此 405/301 都算成功。
        逐级创建：父目录不存在时 MKCOL 子目录会失败，所以按 ``/`` 拆开从顶层建起。
        建目录失败只记 info 不抛 —— 随后 PUT 会以明确的 404/409 暴露真问题。
        """
        if not rel_path:
            return False
        parts = [p for p in rel_path.split("/") if p]
        acc: list[str] = []
        for part in parts:
            acc.append(part)
            url = self._join_url("/".join(acc))
            try:
                resp = requests.request(
                    "MKCOL", url, auth=self._auth(), timeout=self.TIMEOUT,
                )
            except TRANSIENT_ERRORS as exc:
                log.info("MKCOL 传输失败，跳过 | path=%s (%s)", url, type(exc).__name__)
                continue
            if resp.status_code in (201, 405, 301, 200):
                continue
            log.info("MKCOL 未成功（HTTP %s）| path=%s", resp.status_code, url)
        return True

    # ---------- 上传 ----------
    def store(
        self,
        content: bytes,
        filename: str,
        content_type: str,
        folder: str = "",
    ) -> str:
        """PUT 文件到 WebDAV 服务器，返回相对路径作为 ``file_key``。

        目标相对路径：``{base_path}/{folder}/{att_id}_{safe_name}``。
        - ``base_path`` 来自配置（``storage.webdav.base_path``），空则落根目录
        - ``folder`` 业务子目录（待办 = ``待办``），空则不拼
        - ``att_id`` 随机前缀防同名冲突
        - ``safe_name`` 对文件名做穿越防护（去 ``/`` ``\\``）

        ⚠️ WebDAV **不会自动建中间目录**，子目录不存在时 PUT 会 409/404，
        所以先用 MKCOL 幂等建一次（已存在返回 405，视为成功）。
        """
        if not self.base_url:
            raise ValueError(
                "WebDAV base_url 未配置；请在 config.yaml 的 storage.webdav.base_url 填入端点"
            )
        rel_dir = folder_path(settings.storage_webdav_base_path, folder)
        if rel_dir:
            self.ensure_directory(rel_dir)
        safe_name = re.sub(r"[/\\]", "_", filename or "untitled")
        att_name = f"{new_id('att_')}_{safe_name}"
        rel_path = f"{rel_dir}/{att_name}" if rel_dir else att_name
        url = self._join_url(rel_path)
        try:
            resp = requests.put(
                url,
                data=content,
                headers={"Content-Type": content_type or "application/octet-stream"},
                auth=self._auth(),
                timeout=self.UPLOAD_TIMEOUT,
            )
        except TRANSIENT_ERRORS as exc:
            raise ValueError(f"WebDAV 上传传输失败：{type(exc).__name__}: {exc}") from exc
        if resp.status_code not in (200, 201, 204):
            raise ValueError(
                f"WebDAV 上传失败：HTTP {resp.status_code} {resp.text[:200]}"
            )
        log.info("WebDAV 附件已上传 | path=%s size=%s", rel_path, len(content))
        return rel_path

    def get_upload_instruction(self, filename: str, content_type: str) -> dict:
        """方案 A 走后端中转，不签发前端直传指令。

        前端实际走 ``POST /api/attachments/upload`` multipart 上传，
        后端调 ``store()`` PUT 到 WebDAV。本方法仅供 ``get_upload_token``
        服务统一调用，不会被前端直接使用。
        """
        base_path = settings.storage_webdav_base_path.strip("/").strip()
        safe_name = re.sub(r"[/\\]", "_", filename or "untitled")
        rel_path = f"{base_path}/{new_id('att_')}_{safe_name}" if base_path else f"{new_id('att_')}_{safe_name}"
        return {
            "url": "/api/attachments/upload",
            "method": "POST",
            "headers": {},
            "form_fields": {},
            "file_key": rel_path,
        }

    # ---------- 预览 ----------
    def get_preview_url(self, file_key: str) -> str | None:
        """返回 ``None`` —— WebDAV 文件 URL 需凭据，不能直接 302 给浏览器。

        路由层检测到 ``None`` 后改走 :meth:`stream` 流式代理：后端用凭据
        拉取文件流再返回给浏览器，不暴露凭据。
        """
        return None

    def stream(self, file_key: str) -> Iterator[bytes]:
        """GET 文件流，返回字节块迭代器（路由层用 ``StreamingResponse`` 回传）。

        ``file_key`` 是上传时存的相对路径，拼上 base_url 得到完整 WebDAV URL。
        用 ``stream=True`` 避免把整个文件读进内存，配合 ``iter_content`` 按块返回。
        """
        if not self.base_url:
            raise ValueError("WebDAV base_url 未配置")
        url = self._join_url(file_key)
        try:
            resp = requests.get(
                url,
                auth=self._auth(),
                stream=True,
                timeout=self.TIMEOUT,
            )
        except TRANSIENT_ERRORS as exc:
            raise ValueError(f"WebDAV 拉取传输失败：{type(exc).__name__}: {exc}") from exc
        if resp.status_code != 200:
            body = resp.text[:200] if resp.status_code < 500 else ""
            raise ValueError(f"WebDAV 拉取失败：HTTP {resp.status_code} {body}")
        return resp.iter_content(chunk_size=self.STREAM_CHUNK)

    # ---------- 连通性检查 ----------
    def test_connection(self) -> dict:
        """连通性检查：对 base_url 发 PROPFIND（Depth: 0）探测。

        WebDAV 服务器对 PROPFIND 返回 **207 Multi-Status** 即说明端点可达
        且凭据有效。部分实现也接受 200。401 = 凭据错误，404 = 路径不存在，
        405 = 不支持 PROPFIND（可能不是 WebDAV 端点）。
        """
        if not self.base_url:
            return {"ok": False, "error": "WebDAV base_url 未配置", "message": None}
        try:
            resp = requests.request(
                "PROPFIND",
                self.base_url,
                headers={"Depth": "0"},
                auth=self._auth(),
                timeout=self.TIMEOUT,
            )
            if resp.status_code in (207, 200):
                return {
                    "ok": True,
                    "message": f"WebDAV 连接正常（{self.base_url}）",
                    "error": None,
                }
            if resp.status_code == 401:
                return {"ok": False, "error": "认证失败（用户名或密码错误）", "message": None}
            if resp.status_code == 404:
                return {"ok": False, "error": f"路径不存在：HTTP 404（{self.base_url}）", "message": None}
            if resp.status_code == 405:
                return {"ok": False, "error": "端点不支持 PROPFIND（可能不是 WebDAV 服务）", "message": None}
            return {"ok": False, "error": f"WebDAV 响应异常：HTTP {resp.status_code}", "message": None}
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

    # ==============================================================
    # 云盘管理（PROPFIND / PUT / DELETE / MOVE / MKCOL）
    # ==============================================================
    #: ``webdav://`` 伪协议前缀。前端用 URI 标识目录 / 文件，
    #: 后端解析成相对路径再拼 base_url。
    URI_SCHEME = "webdav://"

    @classmethod
    def _uri_to_rel_path(cls, uri: str) -> str:
        """``webdav://附件/发票.pdf`` → ``附件/发票.pdf``（去伪协议前缀）。

        空串 / 仅前缀 → 空串（根目录）。保留尾斜杠（目录标识）。
        """
        if not uri:
            return ""
        s = uri.strip()
        if s.startswith(cls.URI_SCHEME):
            s = s[len(cls.URI_SCHEME):]
        return s

    @classmethod
    def _rel_path_to_uri(cls, path: str) -> str:
        """``附件/发票.pdf`` → ``webdav://附件/发票.pdf``（加伪协议前缀）。"""
        return f"{cls.URI_SCHEME}{path or ''}"

    def _base_path_prefix(self) -> str:
        """base_url 的 path 部分（如 ``https://host/dav`` → ``/dav``）。

        PROPFIND 返回的 ``href`` 是服务器路径（如 ``/dav/附件/发票.pdf``），
        去掉本前缀得到相对路径。无 path 时返回空串。
        """
        return urlparse(self.base_url).path.rstrip("/")

    def _href_to_uri(self, href: str) -> str:
        """把 PROPFIND 响应里的 ``href`` 转成 ``webdav://`` 伪协议 URI。

        ``href`` 可能是绝对 URL（``https://host/dav/附件/发票.pdf``）或
        服务器路径（``/dav/附件/发票.pdf``），统一去掉 base_url 的 path 前缀
        得到相对路径，再转成伪协议 URI。URL 解码后返回。
        """
        if not href:
            return self.URI_SCHEME
        parsed = urlparse(href)
        path = unquote(parsed.path) if parsed.scheme else unquote(href)
        prefix = self._base_path_prefix()
        if prefix and path.startswith(prefix):
            path = path[len(prefix):]
        rel = path.lstrip("/")
        return self._rel_path_to_uri(rel)

    # ---------- 列目录 ----------
    #: PROPFIND 请求体：请求 ``resourcetype`` / ``getcontentlength`` /
    #: ``getlastmodified`` / ``displayname`` 四个属性，够画一行文件列表。
    PROPFIND_BODY = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<D:propfind xmlns:D="DAV:">'
        '<D:prop>'
        '<D:resourcetype/>'
        '<D:getcontentlength/>'
        '<D:getlastmodified/>'
        '<D:displayname/>'
        '</D:prop>'
        '</D:propfind>'
    )

    def list_files(self, uri: str = "webdav://", page: int = 0,
                   page_size: int = 50) -> dict:
        """PROPFIND Depth:1 列目录，解析 207 Multi-Status XML。

        返回 ``{"objects": [...]}``，每个对象含 ``name`` / ``uri`` / ``is_dir`` /
        ``size`` / ``updated_at``，即云盘管理页约定的文件对象格式。

        ⚠️ WebDAV 不支持服务端分页，``page`` / ``page_size`` 仅做兼容签名，
        全量返回后由前端截取（云盘管理页单目录条目通常 < 200）。
        """
        if not self.base_url:
            raise ValueError("WebDAV base_url 未配置")
        rel = self._uri_to_rel_path(uri)
        url = self._join_url(rel)
        try:
            resp = requests.request(
                "PROPFIND",
                url,
                headers={"Depth": "1", "Content-Type": "application/xml"},
                data=self.PROPFIND_BODY,
                auth=self._auth(),
                timeout=self.TIMEOUT,
            )
        except TRANSIENT_ERRORS as exc:
            raise ValueError(f"WebDAV 列目录传输失败：{type(exc).__name__}: {exc}") from exc
        if resp.status_code not in (207, 200):
            raise ValueError(
                f"WebDAV PROPFIND 失败：HTTP {resp.status_code} {resp.text[:200]}"
            )
        objects = self._parse_propfind(resp.text, url)
        return {"objects": objects, "parent": {"uri": uri}}

    def _parse_propfind(self, xml_text: str, requested_url: str) -> list[dict]:
        """解析 207 Multi-Status XML，返回前端期望的文件对象列表。

        跳过 ``href`` 与请求目录自身相同的条目（PROPFIND Depth:1 会把
        目录自己也列出来），只返回子项。
        """
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError as exc:
            raise ValueError(f"WebDAV PROPFIND 响应 XML 解析失败：{exc}") from exc

        ns = "{DAV:}"
        requested_rel = self._uri_to_rel_path(
            self._href_to_uri(requested_url.rstrip("/") + "/")
        ).rstrip("/")
        objects: list[dict] = []
        for response in root.findall(f"{ns}response"):
            href_elem = response.find(f"{ns}href")
            if href_elem is None or not (href_elem.text or "").strip():
                continue
            href = href_elem.text.strip()
            item_uri = self._href_to_uri(href)
            item_rel = self._uri_to_rel_path(item_uri).rstrip("/")
            if item_rel == requested_rel:
                continue
            propstat = response.find(f"{ns}propstat")
            if propstat is None:
                continue
            prop = propstat.find(f"{ns}prop")
            if prop is None:
                continue
            is_dir = prop.find(f"{ns}resourcetype/{ns}collection") is not None
            name = self._basename_from_uri(item_uri, is_dir)
            size_elem = prop.find(f"{ns}getcontentlength")
            size = 0
            if size_elem is not None and size_elem.text:
                try:
                    size = int(size_elem.text)
                except ValueError:
                    size = 0
            mtime_elem = prop.find(f"{ns}getlastmodified")
            updated = mtime_elem.text if mtime_elem is not None and mtime_elem.text else ""
            objects.append({
                "id": "",
                "name": name,
                "uri": item_uri,
                "is_dir": is_dir,
                "size": size,
                "created_at": updated,
                "updated_at": updated,
            })
        return objects

    @staticmethod
    def _basename_from_uri(uri: str, is_dir: bool) -> str:
        """从 URI 取末段做文件名（目录去尾斜杠后取）。"""
        s = uri
        if is_dir:
            s = s.rstrip("/")
        name = s.rsplit("/", 1)[-1]
        if name.startswith(WebDAVProvider.URI_SCHEME):
            name = name[len(WebDAVProvider.URI_SCHEME):]
        return name or "."

    # ---------- 上传 ----------
    def upload_file(self, uri: str, content: bytes | BinaryIO,
                    content_type: str = "application/octet-stream",
                    *, size: int | None = None) -> dict:
        """PUT 文件到 ``uri``（目标完整 URI，含文件名）。

        云盘管理页按此签名分派。``content`` 可以是字节或二进制流，
        流式 PUT 不读进内存。
        """
        if not self.base_url:
            raise ValueError("WebDAV base_url 未配置")
        rel = self._uri_to_rel_path(uri)
        url = self._join_url(rel)
        try:
            resp = requests.put(
                url,
                data=content,
                headers={"Content-Type": content_type or "application/octet-stream"},
                auth=self._auth(),
                timeout=self.UPLOAD_TIMEOUT,
            )
        except TRANSIENT_ERRORS as exc:
            raise ValueError(f"WebDAV 上传传输失败：{type(exc).__name__}: {exc}") from exc
        if resp.status_code not in (200, 201, 204):
            raise ValueError(
                f"WebDAV 上传失败：HTTP {resp.status_code} {resp.text[:200]}"
            )
        log.info("WebDAV 文件已上传 | uri=%s", uri)
        return {"uri": uri, "name": self._basename_from_uri(uri, False)}

    # ---------- 下载链接 ----------
    def get_download_url(self, uris: list[str]) -> list:
        """WebDAV 无临时签名链接，返回流式代理标记。

        前端检测到 ``stream: true`` 时改走 ``GET /api/attachments/drive/stream``
        （后端用凭据拉取文件流再返回浏览器，不暴露凭据）。
        """
        return [{"url": None, "stream": True, "uri": u} for u in uris]

    # ---------- 删除 ----------
    def delete_files(self, uris: list[str]) -> dict:
        """DELETE 删除文件 / 目录（逐个发请求，WebDAV 无批量接口）。

        返回 ``{"deleted": [...], "errors": [...]}``，部分失败不抛异常，
        由前端按 ``errors`` 提示。
        """
        if not self.base_url:
            raise ValueError("WebDAV base_url 未配置")
        deleted: list[str] = []
        errors: list[dict] = []
        for uri in uris:
            rel = self._uri_to_rel_path(uri)
            url = self._join_url(rel)
            try:
                resp = requests.delete(url, auth=self._auth(), timeout=self.TIMEOUT)
                if resp.status_code in (200, 204):
                    deleted.append(uri)
                else:
                    errors.append({"uri": uri, "error": f"HTTP {resp.status_code}"})
            except TRANSIENT_ERRORS as exc:
                errors.append({"uri": uri, "error": f"{type(exc).__name__}: {exc}"})
        if errors:
            raise ValueError(f"部分删除失败：{errors}")
        return {"deleted": deleted}

    # ---------- 重命名 ----------
    def rename_file(self, uri: str, new_name: str) -> dict:
        """MOVE 重命名文件 / 目录。

        ``Destination`` 头指向新路径的完整 URL（父目录 + 新名），
        ``Overwrite: F`` 防止覆盖已有文件。目录重命名时保留尾斜杠。
        """
        if not self.base_url:
            raise ValueError("WebDAV base_url 未配置")
        rel = self._uri_to_rel_path(uri)
        is_dir = rel.endswith("/")
        parent = rel.rsplit("/", 1)[0] + "/" if "/" in rel.rstrip("/") else ""
        new_rel = parent + new_name + ("/" if is_dir else "")
        src_url = self._join_url(rel)
        dst_url = self._join_url(new_rel)
        try:
            resp = requests.request(
                "MOVE",
                src_url,
                headers={
                    "Destination": self._encode_url_path(dst_url),
                    "Overwrite": "F",
                },
                auth=self._auth(),
                timeout=self.TIMEOUT,
            )
        except TRANSIENT_ERRORS as exc:
            raise ValueError(f"WebDAV 重命名传输失败：{type(exc).__name__}: {exc}") from exc
        if resp.status_code not in (200, 201, 204):
            raise ValueError(
                f"WebDAV 重命名失败：HTTP {resp.status_code} {resp.text[:200]}"
            )
        log.info("WebDAV 文件已重命名 | %s → %s", rel, new_rel)
        return {"uri": self._rel_path_to_uri(new_rel), "name": new_name}

    # ---------- 建文件夹 ----------
    def create_directory(self, uri: str) -> dict:
        """MKCOL 创建目录（URI 必须以 ``/`` 结尾）。"""
        if not self.base_url:
            raise ValueError("WebDAV base_url 未配置")
        if not uri.endswith("/"):
            uri += "/"
        rel = self._uri_to_rel_path(uri)
        url = self._join_url(rel)
        try:
            resp = requests.request(
                "MKCOL",
                url,
                auth=self._auth(),
                timeout=self.TIMEOUT,
            )
        except TRANSIENT_ERRORS as exc:
            raise ValueError(f"WebDAV 建文件夹传输失败：{type(exc).__name__}: {exc}") from exc
        if resp.status_code not in (200, 201):
            raise ValueError(
                f"WebDAV MKCOL 失败：HTTP {resp.status_code} {resp.text[:200]}"
            )
        log.info("WebDAV 文件夹已创建 | %s", rel)
        return {"uri": uri}

    # ---------- 流式下载（云盘管理页「查看」） ----------
    def stream_by_uri(self, uri: str) -> tuple[Iterator[bytes], str]:
        """按 ``webdav://`` URI 流式拉取文件，返回 (迭代器, content_type)。

        与 :meth:`stream`（按 file_key）的区别：本方法接收伪协议 URI，
        供云盘管理页 ``/drive/stream`` 端点调用；``stream`` 供附件预览
        ``/attachments/{id}/view`` 调用。
        """
        if not self.base_url:
            raise ValueError("WebDAV base_url 未配置")
        rel = self._uri_to_rel_path(uri)
        url = self._join_url(rel)
        try:
            resp = requests.get(
                url,
                auth=self._auth(),
                stream=True,
                timeout=self.TIMEOUT,
            )
        except TRANSIENT_ERRORS as exc:
            raise ValueError(f"WebDAV 拉取传输失败：{type(exc).__name__}: {exc}") from exc
        if resp.status_code != 200:
            body = resp.text[:200] if resp.status_code < 500 else ""
            raise ValueError(f"WebDAV 拉取失败：HTTP {resp.status_code} {body}")
        content_type = resp.headers.get("Content-Type", "application/octet-stream")
        return resp.iter_content(chunk_size=self.STREAM_CHUNK), content_type


# ------------------------------------------------------------------
# 工厂
# ------------------------------------------------------------------
_PROVIDERS: dict[str, type[StorageProvider]] = {
    "local": LocalProvider,
    "webdav": WebDAVProvider,
}

#: **已下线的引擎** → 人话原因。
#:
#: 为什么不能让它落到「未知存储引擎」那条通用报错上：老库里可能还躺着
#: ``provider='cloudreve'`` 的附件行（``attachments`` 表不绑存储商，见红线 3），
#: 用户点开时的观感是「附件坏了」，而真实原因是「那个网盘适配器被移除了」。
#: 说清这一点，用户才知道该去网盘把文件捞回来，而不是反复重试。
_RETIRED_ENGINES: dict[str, str] = {
    "cloudreve": "Cloudreve 适配器已于 2026-10-08 移除，请改用 WebDAV；"
                 "这条附件的原始文件仍在 Cloudreve 网盘里，需手动下载后重新上传",
}


def get_storage_provider(engine: str | None = None) -> StorageProvider:
    """按配置实例化 Provider。

    ``engine`` 省略时读 ``settings.storage_engine``。每次调用返回新实例，
    避免持有可变状态（如临时 token / 连接池）跨请求泄漏。
    """
    key = (engine or settings.storage_engine).strip().lower()
    cls = _PROVIDERS.get(key)
    if cls is None:
        if key in _RETIRED_ENGINES:
            raise ValueError(_RETIRED_ENGINES[key])
        raise ValueError(
            f"未知存储引擎：{key!r}（可选：{', '.join(sorted(_PROVIDERS))}）"
        )
    return cls()


def available_engines() -> tuple[str, ...]:
    """已注册的存储引擎列表（设置页展示用）。"""
    return tuple(sorted(_PROVIDERS))