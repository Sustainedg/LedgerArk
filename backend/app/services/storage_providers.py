# AI生成
"""对象存储适配器抽象层（Vendor-agnostic）。

附件上传走**后端中转**（方案 A，见 ``docs/核心/记一笔附件功能设计.md``）：
Provider 既签发上传指令/预览链接，也承接文件流并按存储商分派。原始「红线 1
（文件流绝不经过后端）」已在个人记账附件场景**显式放宽**；大文件由
``CloudreveProvider`` 的会话式分片上传兜住（单车请求撞反代 50 MiB 上限）。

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
import time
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
    def get_preview_url(self, file_key: str) -> str | None:
        """根据 ``file_key`` 生成预览 / 下载链接，返回 ``None`` 表示需流式代理。

        可以是永久链接（local / 公开桶）或临时签名链接（私有桶 / Cloudreve）。
        ``GET /api/attachments/{id}/view`` 会 302 重定向到本方法返回的 URL。

        返回 ``None`` 的情况（如 WebDAV）：外部 URL 需凭据才能访问，不能
        直接 302 给浏览器（会弹认证框或 401）。此时路由层改走
        :meth:`stream` 流式代理 —— 后端用凭据拉取文件流再返回给浏览器，
        与方案 A 统一中转一致。
        """

    def stream(self, file_key: str) -> Iterator[bytes]:
        """流式拉取文件内容，返回字节块迭代器。

        仅 :class:`WebDAVProvider` 这类「外部 URL 需凭据」的 Provider 实现 ——
        :meth:`get_preview_url` 返回 ``None`` 时，路由层调本方法做后端流式代理。
        LocalProvider / CloudreveProvider 走 302，不实现本方法。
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
    仅用于无外部网盘的开发 / 个人场景；生产环境大文件应走 ``cloudreve`` / ``s3``。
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

    上传走**两条路**：小文件单请求 ``PUT /api/v4/file/content``；超过
    :attr:`CHUNK_THRESHOLD` 的文件走会话式分片上传（``PUT /api/v4/file/upload``
    开会话 → 逐片上传 → 收尾），原因见该常量的注释。
    """

    name = "cloudreve"
    #: Cloudreve v4 API 前缀
    API_PREFIX = "/api/v4"
    #: 通用 API 请求超时（秒）—— 列目录 / 重命名 / 建文件夹这类小 JSON 往返。
    TIMEOUT = 10
    #: **上传类**请求超时（秒）。
    #: 通用超时 10 秒是按小 JSON 往返定的，而上传要把整个请求体推上去；
    #: 实测 55MB 单次 PUT 在本机就耗掉 9.2 秒 —— 链路稍慢一点，失败原因
    #: 就从「被代理拒绝」静默变成 ``ReadTimeout``，排查方向会被带偏。
    #: 分片后单片请求体小了很多，这个上限只是兜底。
    UPLOAD_TIMEOUT = 1800
    #: 超过这个大小改走**会话式分片上传**。这不是性能取舍，是硬约束：
    #: Cloudreve 前面通常压着 nginx，站点默认 ``client_max_body_size 50m``
    #: （实测 **52428800 字节通过、+1 字节即 413**，而 nginx 是在读完
    #: 请求头就拒，实际传输 0 字节）。单请求 PUT 整个文件必然被挡，
    #: 分片后每片都小于该上限，天然绕开。取 32MB 是给代理上限留够余量。
    CHUNK_THRESHOLD = 32 * 1024 * 1024
    #: S3 兼容策略：分片走预签名 URL 直传对象存储（**不经过 Cloudreve
    #: 及其前置代理**），收尾要 CompleteMultipartUpload + 回调。
    S3_LIKE_POLICIES = frozenset({"s3", "ks3", "oss", "cos", "obs"})
    #: Cloudreve「目标已存在」错误码（``msg = "Object existed"``）。
    ERR_OBJECT_EXISTED = 40004
    #: Cloudreve「锁冲突」错误码（``msg = "Lock conflict"``）。目标路径被一个
    #: **未完成的上传会话**占住时返回。响应 ``data`` 是**列表**，每项形如
    #: ``{"path": ..., "token": ..., "owner": {"application": {"type": "upload"}}}``
    #: —— ``token`` 就是锁凭据，发给 ``DELETE /api/v4/file/lock`` 可强制解锁。
    #: ⚠️ 实测 ``entity_type=version`` **绕不过**这个锁（一样 40073）。
    ERR_LOCK_CONFLICT = 40073
    #: 分片 PUT 的重试次数。分片上传是**幂等**的（同一 ``partNumber`` 重传
    #: 即覆盖），所以瞬时链路故障直接重试即可。
    PART_RETRIES = 3
    #: 分片重试的退避基数（秒）：第 n 次重试前等 ``BACKOFF * n``。
    PART_RETRY_BACKOFF = 1.5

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
    def _response_json(resp: requests.Response) -> dict:
        """解析响应 JSON；不是 JSON（前置代理的 HTML 错误页）时抛人话错误。"""
        try:
            return resp.json()
        except ValueError:
            raise ValueError(CloudreveProvider._explain_unparsable(resp)) from None

    def _check(self, resp: requests.Response) -> dict:
        """解析 Cloudreve 响应，``code != 0`` 时抛 ``ValueError``。"""
        raw = self._response_json(resp)
        if raw.get("code") != 0:
            raise ValueError(raw.get("msg") or "Cloudreve API 错误")
        return raw.get("data") or {}

    @staticmethod
    def _explain_unparsable(resp: requests.Response) -> str:
        """响应不是 JSON 时，给出**人能看懂**的说明。

        最常见的来源是前置反向代理拦下请求后返回的 HTML 错误页。

        ⚠️ 不这么做的话，``resp.json()`` 会抛
        ``JSONDecodeError: Expecting value: line 1 column 1 (char 0)``
        —— 用户在前端看到的就是这句与病因毫无关联的天书，完全猜不到
        「文件太大」才是原因（这正是 413 当初的表现）。
        """
        if resp.status_code == 413:
            return (
                f"文件被 Cloudreve 前置的反向代理拒绝（HTTP 413 Request Entity Too Large）："
                f"请求体超过了站点配置的上限（nginx 默认 client_max_body_size 50m）。"
                f"超过 {CloudreveProvider.CHUNK_THRESHOLD // 1024 // 1024}MB 的文件本会自动改走"
                f"分片上传；仍报此错说明**单个分片**也超了，"
                f"请在 Cloudreve 站点的 nginx 配置里调大 client_max_body_size（如 0 = 不限制）。"
            )
        body = (resp.text or "").strip().replace("\n", " ")[:160]
        return (
            f"Cloudreve 返回了非 JSON 响应（HTTP {resp.status_code}）——"
            f"通常是前置反向代理的错误页，而非 Cloudreve 本身。响应开头：{body}"
        )

    # ---------- 瞬时故障重试 / 上传会话清理 ----------
    def _retry(self, fn, what: str, retries: int | None = None):
        """执行 ``fn``，遇**传输层**瞬时故障就退避重试。

        只用于**幂等**操作（分片 PUT / 分片合并 / 回调通知）：同一
        ``partNumber`` 重传即覆盖，重试不会造成重复数据。

        最后一次仍失败时抛**原始异常**，由调用方包成人话 —— 不在这里吞掉，
        否则「到底是网络坏了还是参数错了」就再也分不出来。
        """
        attempts = self.PART_RETRIES if retries is None else retries
        last: BaseException | None = None
        for i in range(1, attempts + 1):
            try:
                return fn()
            except TRANSIENT_ERRORS as exc:
                last = exc
                if i >= attempts:
                    break
                wait = self.PART_RETRY_BACKOFF * i
                log.warning("%s 第 %s/%s 次失败（%s），%.1fs 后重试",
                            what, i, attempts, type(exc).__name__, wait)
                time.sleep(wait)
        raise last

    def _delete_upload_session(self, session_id: str, uri: str,
                               token: str = None) -> bool:
        """删除上传会话，**释放它持有的文件锁**。尽力而为，不抛异常。

        ⚠️ 这是「上传失败后」必须做的一步。会话不删，目标路径就一直被锁住：
        之后**连小文件上传**都会被拒成 ``Lock conflict``，而用户点「重试」
        时看到的正是这个 —— 完全指不到最初真正的失败原因。
        """
        if not session_id:
            return False
        try:
            raw = self._response_json(self._request(
                "DELETE", "/file/upload", token=token,
                json={"id": session_id, "uri": uri}, timeout=self.TIMEOUT))
        except Exception as exc:                      # noqa: BLE001
            log.warning("删除上传会话失败 | session=%s err=%s", session_id, exc)
            return False
        if raw.get("code") == 0:
            log.info("已删除上传会话（释放文件锁）| session=%s uri=%s", session_id, uri)
            return True
        return False

    def _force_unlock(self, tokens: list[str], token: str) -> bool:
        """``DELETE /api/v4/file/lock``：按 40073 回显的 token 强制解锁。

        用来清掉**上一次崩掉时残留**的会话锁 —— 那些会话 id 已无从得知，
        只有 40073 响应里的 token 能解开。
        """
        if not tokens:
            return False
        try:
            raw = self._response_json(self._request(
                "DELETE", "/file/lock", token=token,
                json={"tokens": tokens}, timeout=self.TIMEOUT))
        except Exception as exc:                      # noqa: BLE001
            log.warning("强制解锁失败 | %s", exc)
            return False
        ok = raw.get("code") == 0
        log.info("强制解锁%s | tokens=%s", "成功" if ok else "失败", tokens)
        return ok

    @staticmethod
    def _lock_tokens(raw: dict) -> list[str]:
        """从 40073 响应里取锁 token（``data`` 是列表，每项带 ``token``）。"""
        data = raw.get("data")
        if not isinstance(data, list):
            return []
        return [str(it["token"]) for it in data
                if isinstance(it, dict) and it.get("token")]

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

    def list_files(self, uri: str = "cloudreve://my/", page: int = 0,
                   page_size: int = 50) -> dict:
        """列出目录下的文件和子目录。

        ``GET /api/v4/file?uri=...&page=...&page_size=...``
        返回归一化后的 ``{"objects": [...], "parent": {...}, ...}``。

        ⚠️ ``page`` **从 0 起**（v4 文档：``page ≥ 0``，示例 ``0``；旧值 1
        会跳过第一页）。服务端在游标模式下会忽略它 —— 响应
        ``pagination.is_cursor`` 为 true 时 ``page`` 无意义，翻页要用
        ``next_page_token``。所以传 0 是唯一不会错的取值。
        """
        resp = self._request("GET", "/file", params={
            "uri": uri, "page": page, "page_size": page_size,
        })
        raw = self._check(resp)
        if isinstance(raw, dict) and "files" in raw:
            raw["objects"] = [self._normalize_file_obj(f) for f in raw["files"]]
        return raw

    def upload_file(self, uri: str, content: bytes | BinaryIO,
                    content_type: str = "application/octet-stream",
                    *, size: int | None = None) -> dict:
        """上传文件到 ``uri``（目标**完整路径**，含文件名）。

        - ``content``：原始字节，或**二进制流**（如 ``UploadFile.file``）。
          传流时必须同时给 ``size``：分片时按需读取，几百 MB 的文件不会
          整个驻留内存（``bytes`` 走切片，多一份副本）。
        - 小于 :attr:`CHUNK_THRESHOLD` → 单请求 ``PUT /api/v4/file/content``；
          超过 → 会话式分片（:meth:`_upload_chunked`）。

        两条路都**带瞬时故障重试**，且都能**自愈残留的会话锁**（见
        :meth:`_put_content` / :meth:`_create_upload_session`）。
        """
        total = len(content) if isinstance(content, (bytes, bytearray)) else size
        if total is None:
            raise ValueError("以流上传时必须给出 size（字节数）")
        if total <= self.CHUNK_THRESHOLD:
            blob = bytes(content) if isinstance(content, (bytes, bytearray)) else content.read()
            return self._put_content(uri, blob, content_type)
        return self._upload_chunked(uri, content, total, content_type)

    def _put_content(self, uri: str, blob: bytes, content_type: str) -> dict:
        """小文件：单请求 ``PUT /api/v4/file/content``（重名直接覆盖）。

        带两件事：① 瞬时故障重试（这一跳走 Cloudreve，但链路偶发抖动一样
        会废掉整次上传）；② **锁自愈** —— 若回 ``40073``，说明这条路被上一次
        分片上传遗留的会话锁住了，拿响应里的 token 强制解锁后重发一次。
        不做 ② 的话，症状是「大文件传挂之后，**同一个文件连小文件都传不上**」。
        """
        name = uri.rsplit("/", 1)[-1]

        def send():
            return self._request(
                "PUT", "/file/content", params={"uri": uri}, data=blob,
                headers={"Content-Type": content_type},
                timeout=self.UPLOAD_TIMEOUT,
            )

        raw = self._response_json(self._retry(send, what=f"{name} 上传"))
        if raw.get("code") == self.ERR_LOCK_CONFLICT:
            if self._force_unlock(self._lock_tokens(raw), self._login()):
                raw = self._response_json(send())
        if raw.get("code") != 0:
            raise ValueError(self._upload_error(raw, uri, "上传"))
        return raw.get("data") or {}

    # ---------- 分片上传（大文件） ----------
    @staticmethod
    def _iter_parts(content: bytes | BinaryIO, size: int,
                    chunk_size: int) -> Iterator[tuple[int, bytes]]:
        """按 ``chunk_size`` 切分，产出 ``(分片下标, 分片字节)``。

        ⚠️ 分片边界**必须**与 Cloudreve 算的一致（第 i 片 = ``[i*chunk_size,
        (i+1)*chunk_size)``）：预签名 URL 把 ``content-length`` 签进了签名，
        片长对不上会被对象存储直接拒成 ``SignatureDoesNotMatch``。
        """
        if isinstance(content, (bytes, bytearray)):
            for i in range(0, size, chunk_size):
                yield i // chunk_size, bytes(content[i:i + chunk_size])
            return
        read, remaining, i = content.read, size, 0
        while remaining > 0:
            part = read(min(chunk_size, remaining))
            if not part:
                raise ValueError(
                    f"上传流提前结束：还剩 {remaining} 字节没读到（声明总长 {size}）"
                )
            remaining -= len(part)
            yield i, part
            i += 1

    def _upload_chunked(self, uri: str, content: bytes | BinaryIO, size: int,
                        content_type: str) -> dict:
        """会话式分片上传：开会话 → 逐片上传 → 收尾。

        收尾方式按 ``storage_policy.type`` 分派：S3 兼容走预签名 URL +
        CompleteMultipartUpload + 回调；本机 / 中继策略把分片直接 POST 给
        Cloudreve，最后一片上传完即自动完成。

        ⚠️ **失败必须删会话**。会话不删，目标路径就被锁死（Cloudreve 回
        ``40073 Lock conflict``），之后**连小文件上传**都会被拒 —— 用户点
        「重试」时看到的将是这个，而不是最初真正的失败原因（网络抖动之类），
        排查方向会被彻底带偏。故此处用 ``try/except`` 包住全流程，
        失败时先放锁、再原样抛出。
        """
        token = self._login()
        session = self._create_upload_session(uri, size, content_type, token)
        session_id = session.get("session_id")
        try:
            if session.get("encrypt_metadata"):
                raise ValueError(
                    "该存储策略启用了服务端加密：分片上传要求客户端先加密数据，"
                    "本后端未实现，硬传会写进一个**打不开的文件**。"
                    "请改用小于 32MB 的文件，或在 Cloudreve 里关掉该策略的加密。"
                )
            chunk_size = int(session.get("chunk_size") or 0) or size
            policy_type = ((session.get("storage_policy") or {}).get("type") or "").lower()
            if policy_type in self.S3_LIKE_POLICIES:
                self._upload_chunks_s3(session, content, size, chunk_size, token)
            else:
                self._upload_chunks_relay(session, content, size, chunk_size, token)
        except Exception:
            self._delete_upload_session(session_id, uri, token)
            raise
        log.info(
            "Cloudreve 分片上传完成 | uri=%s size=%s chunk_size=%s parts=%s policy=%s",
            uri, size, chunk_size, -(-size // chunk_size), policy_type or "?",
        )
        return {"uri": session.get("uri") or uri, "size": size,
                "chunkSize": chunk_size, "policyType": policy_type}

    def _session_json(self, body: dict, token: str) -> dict:
        """``PUT /file/upload`` 一次往返，返回原始 JSON（**不**校验 code）。"""
        return self._response_json(self._request(
            "PUT", "/file/upload", token=token, json=body,
            timeout=self.UPLOAD_TIMEOUT))

    @staticmethod
    def _upload_error(raw: dict, uri: str, action: str) -> str:
        """把 Cloudreve 的上传失败翻成人话（锁冲突单说，因为它可自愈）。"""
        code = raw.get("code")
        if code == CloudreveProvider.ERR_LOCK_CONFLICT:
            return (
                f"Cloudreve 拒绝{action}（40073 Lock conflict）：{uri} 被一个"
                f"**未完成的上传会话**锁住，且自动解锁没成功。"
                f"可在 Cloudreve 网页端看到那个残留的上传条目并删掉它，或稍后重试。"
            )
        return f"{action}失败（code={code}）：{raw.get('msg') or '未知错误'}"

    @staticmethod
    def _chunk_network_error(what: str, exc: BaseException, retries: int) -> str:
        """把「直连对象存储被掐断」翻成人话。

        这是**传输层**故障，既不是签名错、也不是 Cloudreve 的锁 —— 不点明
        这一点，排查方向会被带到 Cloudreve 的权限/锁上去。
        """
        return (
            f"{what} 连不上对象存储（已重试 {retries} 次）："
            f"{type(exc).__name__}: {str(exc)[:160]}\n"
            f"→ 这是**后端直连对象存储**（S3 预签名 URL，这一跳不经过 Cloudreve）"
            f"的网络故障，不是 Cloudreve 的锁、也不是签名错误。常见原因："
            f"① 后端进程没有走代理（run_server.sh 默认会清掉 HTTP(S)_PROXY），"
            f"而本机访问该对象存储需要代理；② 跨境链路质量差。"
            f"本文件的锁已释放，可直接重试。"
        )

    def _create_upload_session(self, uri: str, size: int, content_type: str,
                               token: str) -> dict:
        """``PUT /api/v4/file/upload``：创建上传会话。

        会话里带 ``upload_urls``（每片一个上传地址）、``completeURL``、
        ``chunk_size``、``callback_secret``。``policy_id`` 省略即用账号的默认
        存储策略（实测可行，不必先查策略列表）。

        两级兜底，对应两种**不同**的「路径已占用」：

        1. **正常重名**（目标已是完整文件）→ ``40004 Object existed``。
           带 ``entity_type=version`` 重试即「覆盖」语义。**必须补这一步**：
           小文件那条路（``PUT /file/content``）重名是直接成功的，会话接口
           不带参数会被拒，两边的症状是「同一个文件，小于 32MB 能传、
           大于 32MB 报错」。
        2. **被残留会话锁住**（上次崩在中途、会话没删）→ 带 ``version``
           **也绕不过**，回 ``40073 Lock conflict``，响应 ``data`` 里回显锁
           ``token``。把 token 发给 ``DELETE /file/lock`` 强制解锁后再试一次
           —— 这是**自愈**，用户不必手工去 Cloudreve 后台清理。
        """
        body: dict = {
            "uri": uri,
            "size": size,
            "last_modified": int(time.time() * 1000),
            "mime_type": content_type or "application/octet-stream",
        }
        raw = self._session_json(body, token)
        if raw.get("code") == self.ERR_OBJECT_EXISTED:
            body["entity_type"] = "version"
            raw = self._session_json(body, token)
        if raw.get("code") in (self.ERR_OBJECT_EXISTED, self.ERR_LOCK_CONFLICT):
            if self._force_unlock(self._lock_tokens(raw), token):
                raw = self._session_json(body, token)
        if raw.get("code") != 0:
            raise ValueError(self._upload_error(raw, uri, "创建上传会话"))
        return raw.get("data") or {}

    def _upload_chunks_s3(self, session: dict, content: bytes | BinaryIO,
                          size: int, chunk_size: int, token: str) -> None:
        """S3 / KS3 / OSS / COS / OBS：分片 PUT 到预签名 URL。

        ① 逐片 ``PUT upload_urls[i]``，收 ``ETag`` 响应头；
        ② ``POST completeURL`` 带 ``<CompleteMultipartUpload>`` 合并分片；
        ③ 回调 Cloudreve 入库。（预签名 URL 直指对象存储，**不经过
        Cloudreve 及其前置代理** —— 这正是它绕开 50MB 请求体上限的原因。）

        ⚠️ 这一跳是**直连对象存储传大 body**，全链路里最容易断的地方：
        实测跨境链路上 25 MiB 的片约 **22%** 概率报 ``SSLEOFError``
        （TLS 被中间设备掐断，失败比成功还快），而同一链路上的小请求
        40/40 全通。分片 PUT 是幂等的（同一 ``partNumber`` 重传即覆盖），
        所以逐片用 :meth:`_retry` 退避重试。
        """
        urls = session.get("upload_urls") or []
        if not urls:
            raise ValueError("上传会话未返回 upload_urls，无法分片上传")
        tag = (session.get("uri") or "?").rsplit("/", 1)[-1]
        etags: list[str] = []
        for index, part in self._iter_parts(content, size, chunk_size):
            if index >= len(urls):
                raise ValueError(
                    f"分片数超出会话给出的上传地址数（第 {index + 1} 片 > {len(urls)} 个）"
                )
            what = f"{tag} 分片 {index + 1}/{len(urls)}"
            try:
                resp = self._retry(
                    lambda u=urls[index], p=part: requests.put(
                        u, data=p, timeout=self.UPLOAD_TIMEOUT,
                        headers={"Content-Type": "application/octet-stream"}),
                    what=what,
                )
            except TRANSIENT_ERRORS as exc:
                raise ValueError(self._chunk_network_error(
                    what, exc, retries=self.PART_RETRIES)) from None
            etag = resp.headers.get("ETag") or resp.headers.get("etag")
            if resp.status_code != 200 or not etag:
                raise ValueError(
                    f"分片 {index + 1}/{len(urls)} 上传失败：HTTP {resp.status_code} "
                    f"{resp.text[:160]}"
                )
            etags.append(etag)

        complete_url = session.get("completeURL")
        if not complete_url:
            raise ValueError("上传会话未返回 completeURL，无法完成分片合并")
        parts = "".join(
            f"<Part><PartNumber>{i + 1}</PartNumber><ETag>{etag}</ETag></Part>"
            for i, etag in enumerate(etags)
        )
        xml = f"<CompleteMultipartUpload>{parts}</CompleteMultipartUpload>"
        resp = self._retry(
            lambda: requests.post(
                complete_url, data=xml.encode(), timeout=self.UPLOAD_TIMEOUT,
                headers={"Content-Type": "application/octet-stream"}),
            what=f"{tag} 分片合并",
        )
        # ⚠️ S3 的怪癖：CompleteMultipartUpload 失败时也可能回 HTTP 200，
        # 错误藏在响应体的 <Error> 里 —— 只看状态码会把失败当成功。
        if resp.status_code != 200 or "<Error>" in resp.text:
            raise ValueError(f"分片合并失败：HTTP {resp.status_code} {resp.text[:200]}")

        self._notify_s3_upload(session, token)

    def _notify_s3_upload(self, session: dict, token: str) -> None:
        """``GET /api/v4/callback/{policyType}/{session_id}/{callback_secret}``。

        不做这一步，对象就是对象存储里的**孤儿**：分片合并成功、空间也占了，
        但文件永远不会出现在 Cloudreve 的目录列表里。
        """
        session_id = session.get("session_id")
        secret = session.get("callback_secret")
        policy_type = ((session.get("storage_policy") or {}).get("type") or "s3").lower()
        if not session_id or not secret:
            raise ValueError("上传会话缺少 session_id / callback_secret，无法通知 Cloudreve 入库")
        resp = self._retry(
            lambda: self._request(
                "GET", f"/callback/{policy_type}/{session_id}/{secret}",
                token=token, timeout=self.UPLOAD_TIMEOUT),
            what="Cloudreve 入库回调",
        )
        self._check(resp)

    def _upload_chunks_relay(self, session: dict, content: bytes | BinaryIO,
                             size: int, chunk_size: int, token: str) -> None:
        """本机 / 中继策略：分片直接 ``POST`` 给 Cloudreve。

        ``POST /api/v4/file/upload/{session_id}/{index}``，body 是裸二进制、
        必须带 ``Content-Length``，且**必须从 index 0 顺序上传**。
        本机策略在最后一片上传完时**自动完成**，无需额外收尾调用。

        这一跳走 Cloudreve 本身（境内站点通常稳），但仍逐片重试 —— 同一条
        链路上偶发的瞬时断连一样会把整次上传废掉。
        """
        session_id = session.get("session_id")
        if not session_id:
            raise ValueError("上传会话缺少 session_id")
        tag = (session.get("uri") or "?").rsplit("/", 1)[-1]
        for index, part in self._iter_parts(content, size, chunk_size):
            resp = self._retry(
                lambda i=index, p=part: self._request(
                    "POST", f"/file/upload/{session_id}/{i}", token=token, data=p,
                    headers={"Content-Type": "application/octet-stream",
                             "Content-Length": str(len(p))},
                    timeout=self.UPLOAD_TIMEOUT),
                what=f"{tag} 分片 {index + 1}",
            )
            self._check(resp)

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

    def ensure_directory(self, uri: str) -> bool:
        """幂等建目录：已存在则跳过，返回是否真的新建了。

        Cloudreve 的 ``/file/create`` 对已存在目录会报错（而具体错误码随版本变），
        所以这里**先探测再创建**：``list_files`` 能列通 = 目录已存在。
        创建失败降级成 info 日志而不是抛异常 —— 目录已存在时 create 报错是正常
        路径，不该让上传整个失败；真正的失败会在随后的 ``upload_file`` 里以
        明确的 HTTP 错误抛出。
        """
        if not uri or uri.rstrip("/").endswith(":"):
            return False
        try:
            self.list_files(uri, page=0, page_size=1)
        except Exception:                             # noqa: BLE001
            pass
        else:
            return False                              # 列得通 = 已存在
        try:
            self.create_directory(uri)
        except Exception as exc:                      # noqa: BLE001
            log.info("目录可能已存在，跳过创建 | uri=%s (%s)", uri, exc)
            return False
        log.info("已创建网盘目录 | uri=%s", uri)
        return True

    # ---------- 上传 ----------
    def store(
        self,
        content: bytes,
        filename: str,
        content_type: str,
        folder: str = "",
    ) -> str:
        """转发文件到 Cloudreve 网盘，返回完整 URI 作为 ``file_key``。

        目标 URI：``cloudreve://my/{base_path}/{folder}/{att_id}_{safe_name}``。
        - ``base_path`` 来自配置（``storage.cloudreve.base_path``），空则落根目录
        - ``folder`` 业务子目录（待办 = ``待办``），空则不拼
        - ``att_id`` 随机前缀防同名冲突
        - ``safe_name`` 对文件名做穿越防护（去 ``/`` ``\\``）

        ⚠️ Cloudreve **不会自动建中间目录**，子目录不存在时上传会 404，
        所以这里先 :meth:`ensure_directory` 幂等创建一次（已存在时静默跳过）。
        """
        if not self.base_url:
            raise ValueError(
                "Cloudreve base_url 未配置；请在 config.yaml 的 storage.cloudreve.base_url 填入端点"
            )
        base_uri = settings.storage_cloudreve_base_uri  # cloudreve://my/{base_path}/
        if folder:
            self.ensure_directory(f"{base_uri}{folder.strip('/')}")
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

    与 Cloudreve 的关键差异：WebDAV 文件 URL **需凭据才能访问**，不能像
    Cloudreve 那样 302 到临时签名链接。故 :meth:`get_preview_url` 返回
    ``None``，路由层改走 :meth:`stream` 流式代理 —— 后端用凭据拉取文件流
    再返回给浏览器，不暴露凭据，与方案 A 统一中转一致。

    ``file_key`` 存**相对路径**（如 ``附件/att_xxx_发票.pdf``），不含 base_url。
    这样 base_url 改了（换 WebDAV 服务器）老附件仍能通过新 base_url + 旧
    file_key 访问；base_path 改了也不影响老附件（file_key 是上传时的绝对相对路径）。
    """

    name = "webdav"
    #: 通用 API 请求超时（秒）—— PROPFIND / 探测这类小往返。
    TIMEOUT = 10
    #: 上传类请求超时（秒）—— PUT 整个请求体推上去，按 Cloudreve 同尺度放宽。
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
    #: ``webdav://`` 伪协议前缀，与 Cloudreve 的 ``cloudreve://my/`` 对应。
    #: 前端用 URI 标识目录 / 文件，后端解析成相对路径再拼 base_url。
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

        返回与 :meth:`CloudreveProvider.list_files` 同构的
        ``{"objects": [...]}``，每个对象含 ``name`` / ``uri`` / ``is_dir`` /
        ``size`` / ``updated_at``，前端无需感知后端引擎差异。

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

        与 :meth:`CloudreveProvider.upload_file` 同签名，路由层按 engine
        分派。``content`` 可以是字节或二进制流，流式 PUT 不读进内存。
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
    "cloudreve": CloudreveProvider,
    "webdav": WebDAVProvider,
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