# AI生成
"""「系统架构」渲染注册表：服务端解析 / 消毒 / 目录 / CSP 注入。

前端**不解析 Markdown、不拼 HTML**；桌面与移动消费同一份服务端结果，避免两套
解析器漂移。两种文档各有一个 ``DocumentRenderer`` 实现，按 ``kind`` 注册 ——
新增格式只加实现并登记，不在 router 或前端散落 ``if kind == ...``。
"""
from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass, field
from typing import Protocol

import nh3
from markdown_it import MarkdownIt
from markdown_it.common.utils import escapeHtml

#: 注入架构图完整文档的 CSP。iframe 是 ``sandbox=""``，这里是第二道防线。
DIAGRAM_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
    "font-src 'none'; script-src 'none'; connect-src 'none'; "
    "form-action 'none'; base-uri 'none'"
)

#: Markdown 消毒白名单。刻意不含 script / style / iframe / object / embed / form / input。
_MD_TAGS = {
    "h1", "h2", "h3", "h4", "h5", "h6", "p", "br", "hr", "strong", "em",
    "b", "i", "u", "s", "del", "code", "pre", "blockquote", "table", "thead",
    "tbody", "tr", "th", "td", "ul", "ol", "li", "a", "span",
}
_MD_ATTRS = {
    "a": {"href", "target", "rel", "title", "class"},
    "h1": {"id"}, "h2": {"id"}, "h3": {"id"},
    "h4": {"id"}, "h5": {"id"}, "h6": {"id"},
    "code": {"class"},
    "span": {"class", "title"},
}

#: 架构图白名单：允许保留自带的 style / 页内锚点；仍不允许脚本与外部资源。
_HTML_TAGS = {
    "html", "head", "title", "body", "style", "div", "span", "section",
    "nav", "main", "header", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
    "p", "br", "hr", "strong", "em", "b", "i", "u", "s", "code", "pre",
    "blockquote", "table", "thead", "tbody", "tr", "th", "td", "ul", "ol",
    "li", "a",
}
_HTML_ATTRS = {
    "a": {"href", "title"},
    "div": {"id", "class", "style"},
    "span": {"id", "class", "style"},
    "section": {"id", "class", "style"},
    "nav": {"id", "class", "style"},
    "main": {"id", "class", "style"},
    "header": {"id", "class", "style"},
    "footer": {"id", "class", "style"},
    "h1": {"id", "class", "style"}, "h2": {"id", "class", "style"},
    "h3": {"id", "class", "style"}, "h4": {"id", "class", "style"},
    "h5": {"id", "class", "style"}, "h6": {"id", "class", "style"},
    "p": {"id", "class", "style"}, "table": {"id", "class", "style"},
    "thead": {"id", "class", "style"}, "tbody": {"id", "class", "style"},
    "tr": {"id", "class", "style"}, "th": {"id", "class", "style"},
    "td": {"id", "class", "style"}, "ul": {"id", "class", "style"},
    "ol": {"id", "class", "style"}, "li": {"id", "class", "style"},
    "code": {"class"}, "pre": {"class", "style"},
}

_CSS_IMPORT_RE = re.compile(r"@import\s+[^;{}]+;?", re.IGNORECASE)
_CSS_EXPRESSION_RE = re.compile(r"expression\s*\([^)]*\)", re.IGNORECASE)
_CSS_URL_RE = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE | re.DOTALL)
_STYLE_BLOCK_RE = re.compile(r"(<style\b[^>]*>)(.*?)(</style>)", re.IGNORECASE | re.DOTALL)
_STYLE_ATTR_RE = re.compile(r'(style\s*=\s*")([^"]*)(")', re.IGNORECASE | re.DOTALL)
_STYLE_ATTR_SINGLE_RE = re.compile(r"(style\s*=\s*')([^']*)(')", re.IGNORECASE | re.DOTALL)
_HREF_ATTR_RE = re.compile(r'\s+href\s*=\s*"[^"]*"', re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_HEAD_RE = re.compile(r"<head\b[^>]*>", re.IGNORECASE)
_TITLE_RE = re.compile(r"<title\b[^>]*>.*?</title>", re.IGNORECASE | re.DOTALL)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_INVISIBLE_RE = re.compile(
    r"<(head|title|style|script)\b[^>]*>.*?</\1\s*>", re.IGNORECASE | re.DOTALL
)


class RenderError(RuntimeError):
    """渲染 / 消毒失败；由路由降级为 ``unavailable``，不输出半成品。"""


@dataclass(frozen=True, slots=True)
class OutlineItem:
    level: int
    text: str
    anchor: str


@dataclass(frozen=True, slots=True)
class RenderedDocument:
    html: str
    outline: tuple[OutlineItem, ...] = field(default_factory=tuple)


class DocumentRenderer(Protocol):
    """渲染扩展点。新增文档格式 = 新实现 + 在 ``RENDERERS`` 登记。"""

    def render(self, source: str, doc_id: str) -> RenderedDocument: ...


def _scrub_css(css: str) -> str:
    """移除会加载外部资源 / 执行表达式的 CSS；仅保留 ``data:image/``。

    含反斜杠转义（如 ``u\\72l(...)``）的 CSS 整段丢弃：正则无法可靠地把转义
    还原成原字符，宁可降级为无样式，也不让消毒层被绕过。
    """
    if "\\" in css:
        return ""
    css = _CSS_IMPORT_RE.sub("", css)
    css = _CSS_EXPRESSION_RE.sub("none", css)

    def _url(match: re.Match[str]) -> str:
        target = match.group(2).strip().lower()
        if target.startswith("data:image/"):
            return match.group(0)
        return "none"

    return _CSS_URL_RE.sub(_url, css)


def _scrub_styles(markup: str) -> str:
    markup = _STYLE_BLOCK_RE.sub(
        lambda m: m.group(1) + _scrub_css(m.group(2)) + m.group(3), markup
    )
    markup = _STYLE_ATTR_RE.sub(
        lambda m: m.group(1) + _scrub_css(m.group(2)) + m.group(3), markup
    )
    return _STYLE_ATTR_SINGLE_RE.sub(
        lambda m: m.group(1) + _scrub_css(m.group(2)) + m.group(3), markup
    )


def _only_fragment_links(markup: str) -> str:
    """架构图只保留 ``#页内锚点``；其余 href 一律删掉（不给外链 / 相对路径开口）。"""

    def _href(match: re.Match[str]) -> str:
        value = re.search(r'href\s*=\s*"([^"]*)"', match.group(0), re.IGNORECASE)
        raw = (value.group(1) if value else "").strip()
        return match.group(0) if raw.startswith("#") else ""

    return _HREF_ATTR_RE.sub(_href, markup)


def _has_visible_text(markup: str) -> bool:
    """只把正文标签里的文字当内容；head / title / style / script / 注释不算。"""
    markup = _COMMENT_RE.sub(" ", markup)
    markup = _INVISIBLE_RE.sub(" ", markup)
    text = html_lib.unescape(_TAG_RE.sub(" ", markup))
    return bool(text.replace("\xa0", " ").strip())


class MarkdownRenderer:
    """Markdown → 消毒 HTML 片段 + 稳定锚点的目录。"""

    def __init__(self) -> None:
        self._md = MarkdownIt("commonmark", {"html": False, "linkify": False})
        self._md.enable(["table", "strikethrough"])
        renderer = self._md.renderer
        default_token = renderer.renderToken

        def heading_open(tokens, idx, options, env):
            token = tokens[idx]
            level = int(token.tag[1])
            seq = env.setdefault("_heading_seq", 0) + 1
            env["_heading_seq"] = seq
            anchor = f"arch-{env['_arch_doc_id']}-{seq}"
            token.attrSet("id", anchor)
            inline = tokens[idx + 1] if idx + 1 < len(tokens) else None
            text = ""
            if inline is not None:
                text = "".join(
                    child.content for child in (inline.children or [])
                    if child.type in {"text", "code_inline"}
                ).strip()
            env.setdefault("_outline", []).append(OutlineItem(level, text, anchor))
            return default_token(tokens, idx, options, env)

        def link_open(tokens, idx, options, env):
            token = tokens[idx]
            href = (token.attrGet("href") or "").strip()
            stack = env.setdefault("_link_stack", [])
            if href.startswith("#") and len(href) > 1:
                token.attrSet("class", "md-anchor")
                stack.append("a")
                return default_token(tokens, idx, options, env)
            if href.startswith(("http://", "https://")):
                token.attrSet("target", "_blank")
                token.attrSet("rel", "noopener noreferrer")
                stack.append("a")
                return default_token(tokens, idx, options, env)
            # 仓库相对路径 / 源码 / 其它协议：降级为不可点文本。
            stack.append("span")
            title = "该链接指向仓库内文件，请在仓库中查看"
            return f'<span class="md-link-disabled" title="{escapeHtml(title)}">'

        def link_close(tokens, idx, options, env):
            stack = env.setdefault("_link_stack", [])
            return "</a>" if stack and stack.pop() == "a" else "</span>"

        def image(tokens, idx, options, env):
            alt = (tokens[idx].content or "").strip() or "图片"
            return (
                '<span class="md-image-disabled" title="图片见仓库">'
                f"{escapeHtml(alt)}（图片见仓库）</span>"
            )

        renderer.rules["heading_open"] = heading_open
        renderer.rules["link_open"] = link_open
        renderer.rules["link_close"] = link_close
        renderer.rules["image"] = image

    def render(self, source: str, doc_id: str) -> RenderedDocument:
        env = {"_arch_doc_id": doc_id, "_outline": [], "_heading_seq": 0}
        try:
            raw = self._md.render(source, env)
            cleaned = nh3.clean(
                raw,
                tags=_MD_TAGS,
                attributes=_MD_ATTRS,
                clean_content_tags=set(),
                link_rel=None,
                url_schemes={"http", "https"},
            )
        except Exception as exc:  # noqa: BLE001 - 统一降级为不可用
            raise RenderError("architecture markdown render failed") from exc
        if not _has_visible_text(cleaned):
            raise RenderError("architecture markdown rendered empty")
        return RenderedDocument(cleaned, tuple(env.get("_outline", [])))


class HtmlDiagramRenderer:
    """完整 HTML 架构图 → 消毒完整文档 + CSP meta；由前端装入 sandbox iframe。"""

    def render(self, source: str, doc_id: str) -> RenderedDocument:
        try:
            cleaned = nh3.clean(
                source,
                tags=_HTML_TAGS,
                attributes=_HTML_ATTRS,
                clean_content_tags=set(),
                link_rel=None,
                url_schemes=set(),
            )
            cleaned = _scrub_styles(cleaned)
            cleaned = _only_fragment_links(cleaned)
        except Exception as exc:  # noqa: BLE001 - 统一降级为不可用
            raise RenderError("architecture diagram render failed") from exc
        if not _has_visible_text(cleaned):
            raise RenderError("architecture diagram rendered empty")
        meta = (
            '<meta http-equiv="Content-Security-Policy" '
            f'content="{html_lib.escape(DIAGRAM_CSP, quote=True)}">'
        )
        # nh3 输出扁平片段（html/head/body 会被去掉）；这里重新包成完整文档，
        # 让 iframe.srcdoc 有明确的 head，CSP meta 不会被浏览器当成 body 内容忽略。
        title_match = _TITLE_RE.search(cleaned)
        title = title_match.group(0) if title_match else ""
        if title_match:
            cleaned = cleaned[:title_match.start()] + cleaned[title_match.end():]
        document = (
            "<!doctype html><html><head><meta charset=\"utf-8\">"
            + meta + title + "</head><body>" + cleaned + "</body></html>"
        )
        return RenderedDocument(document, ())


#: ``kind`` → 渲染器。未知 kind 由 ``render_document`` 拒绝，绝不回退到不消毒的路径。
RENDERERS: dict[str, DocumentRenderer] = {
    "markdown": MarkdownRenderer(),
    "html": HtmlDiagramRenderer(),
}


def render_document(kind: str, source: str, doc_id: str) -> RenderedDocument:
    renderer = RENDERERS.get(kind)
    if renderer is None:
        raise RenderError(f"unsupported architecture document kind: {kind}")
    return renderer.render(source, doc_id)
