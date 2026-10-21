"""会话编排：**所有框架共用**的那半段生命周期。

框架之间真正不同的只有「怎么把消息变成事件」；而下面这些是**每个框架都一样**的：

    · 取会话（给了 id 就用它，没有就新建）
    · 把用户消息记进会话
    · 发首条 conversation_id 事件（前端据此把这一轮挂到哪个会话上）
    · **把异常转成 error 事件**（响应头已发出，异常没法改成 500，只能这么兜）
    · 发末条 done 事件

早先这段在两个框架的生成器里**各抄了一份** —— 两份一旦漂移，表现就是
「其中一个框架的会话偶尔不落库 / 不自动命名」，而且不报错。现在只有这一份。

框架侧只需要实现：
    `async runner(repos, message, cfg, conv_id) -> AsyncIterator[dict]`
产出内容类事件（content_delta / thinking / status / tool_start / tool_result /
error），并自行负责它那套**助手侧**的落库（OpenAI 要存 tool_calls 与 tool 消息，
dsh 只存正文 —— 这个差异是真实的，不该硬抹平）。

2026-10-21 补的一段：**落库时机**（用户报告「刷新时正在进行的对话就没了」）
--------------------------------------------------------------------
整条 SSE 是一次请求，所有写都挂在请求级会话上，正常由
`SessionCommitMiddleware` 在响应体发完之前统一提交。问题出在客户端**中途刷新**：

  · 浏览器把这条 fetch 丢掉 ⇒ Starlette（spec_version 2.3 那条路径）取消流任务、
    生成器被丢弃；
  · 中间件永远等不到「正常收尾」那一刻 ⇒ 这一轮的写**全部回滚**；
  · 于是「回复明明在屏幕上滚过」，刷新后库里一个字都没有。

所以本模块不再把落库全押在请求末尾：

  ① 用户消息写上就**立刻提交**（用户自己刚打出去的那句最不该丢）；
  ② 流式正文按节流间隔**原地更新 + 提交**（全程只有一条 assistant 消息，
     不是每帧一条 —— 那会把会话刷成碎片）；
  ③ 收尾在 `finally` 里做：正常跑完、异常、以及**生成器被丢弃**
     （GeneratorExit）都会走到它，把已经流出去的内容补齐后再交一笔；
  ④ 框架侧自己落库的（`persist_mode="runner"`）也要在这里兜一次 —— 它同样是
     「跑完才写」，流被切断时连写都没跑到。这里按库里已有的正文算出差额补上，
     并在收尾时提交：否则它刚写的那条也还在事务里，一样会随回滚消失。
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, AsyncIterator, Callable

from ....repositories.repos import Repositories
from . import conversation

log = logging.getLogger("ledger.ai.orchestrator")

#: 流式正文的落库 / 提交节流间隔（秒）。
#: 为什么要有节流：增量事件是高频的（一条长回答几百帧），每帧提交会把
#: SQLite 的写放大成灾；而丢数据的窗口只要小于「人眼能察觉的一次刷新」就够了。
_STREAM_FLUSH_INTERVAL = 0.25


def sse(obj: dict[str, Any]) -> str:
    """一帧 SSE（含结尾空行）。"""
    return f"data: {json.dumps(obj, ensure_ascii=False, default=str)}\n\n"


def ensure_conversation(repos: Repositories, conversation_id: str | None) -> str:
    """拿到本次要用的会话 id：给了合法 id 就用，否则新建一个。"""
    if conversation_id:
        conv = conversation.get_conversation(repos, conversation_id)
        if conv is not None:
            return conv["id"]
    return conversation.create_conversation(repos)["id"]


def _checkpoint(repos: Repositories, why: str) -> bool:
    """把当前事务提交掉 —— 让「用户已经看到的东西」先落库（见模块文档 ①②③）。

    返回是否提交成功。失败**不静默**：调用方据此给用户发一条 error 事件，
    否则表现就是「屏幕上一切正常、刷新后什么都没了」。

    只看 `repos.session`：仓储集合之外（未来若有别的实现）没有可提交的东西，
    不能因此把对话打断。
    """
    session = getattr(repos, "session", None)
    if session is None:
        return True
    try:
        session.commit()
        return True
    except Exception:  # noqa: BLE001 —— 落库失败必须让用户知道，不能只躺在日志里
        log.exception("AI 会话落库失败（%s），本次改动已回滚", why)
        try:
            session.rollback()
        except Exception:  # noqa: BLE001
            log.exception("落库失败后的回滚也失败了")
        return False


def _write_streaming_reply(repos: Repositories, conv_id: str, text: str,
                           last_written: str | None) -> str | None:
    """把累积正文写成**一条** assistant 消息（逐步更新，而不是每帧追加一条）。

    `last_written` 是上一次由本函数写进去的文本。只有「会话尾部的 assistant
    内容恰好等于上一次写的」时才原位替换；否则追加一条新的 —— 后者是必要的
    防御：`persist_mode="runner"` 的框架可能在同一轮里插入了 tool 行，
    盲替换会把别人的消息吃掉。

    返回这次写进去的文本（供下一次比对）；会话已被删除时返回 `None`，不抛。
    """
    conv = conversation.get_conversation(repos, conv_id)
    if conv is None:
        return None
    msgs = [dict(m) for m in (conv.get("messages") or [])]
    if (last_written is not None and msgs
            and msgs[-1].get("role") == "assistant"
            and msgs[-1].get("content") == last_written):
        msgs[-1] = {"role": "assistant", "content": text}
    else:
        msgs.append({"role": "assistant", "content": text})
    conversation.update_messages(repos, conv_id, msgs)
    return text


def _reconcile_runner_reply(repos: Repositories, conv_id: str, baseline: int,
                            text: str) -> None:
    """框架侧自己落库的场景，补上「流被切断、它还没跑到落库那一步」的正文。

    判据只看**从这一轮开始之后**新增的消息（`baseline` 之后的切片），
    因为库里本来就躺着历史轮次的正文，不能拿它去比对：

      · 已攒正文 == 本轮正文        ⇒ 生成器写过了，什么都不做（**正常路径走这里**）；
      · 已攒正文是本轮正文的**前缀** ⇒ 差额就是被切断时丢掉的尾巴，补一条；
      · 其它（对不上又没有前缀关系） ⇒ 只记日志、不动库 —— 宁可不补，
        也不要把一段来历不明的文本塞进会话（那会污染模型的下一轮上下文）。
    """
    if not text:
        return
    conv = conversation.get_conversation(repos, conv_id)
    if conv is None:
        return
    msgs = list(conv.get("messages") or [])
    tail = msgs[max(0, baseline):]
    persisted = "".join(str(m.get("content") or "") for m in tail if m.get("role") == "assistant")
    if persisted == text:
        return
    if text.startswith(persisted):
        suffix = text[len(persisted):]
        if suffix:
            conversation.append_message(repos, conv_id, {"role": "assistant", "content": suffix})
            log.info("AI 流被提前切断：补存 %d 字正文", len(suffix))
        return
    log.warning("AI 流被提前切断，但库里的正文对不上（已存 %d 字 / 本轮 %d 字），不补写",
                len(persisted), len(text))


async def orchestrate(repos: Repositories, message: str, conversation_id: str | None,
                      cfg: dict[str, Any],
                      runner: Callable[..., AsyncIterator[dict[str, Any]]],
                      persist_mode: str = "orchestrator") -> AsyncIterator[str]:
    """把「一次用户提问」跑成一条 SSE 流。**框架无关。**

    :param persist_mode: `"orchestrator"` ⇒ 本函数把累积到的正文落成一条
        assistant 消息；`"runner"` ⇒ 生成器自己已经存了（它可能需要额外历史行，
        如 OpenAI 的 `assistant(tool_calls)` / `tool` 行），本函数只在
        流被切断时按差额补写。取值来自框架注册表的 `assistant_persistence`。
    """
    conv_id = ensure_conversation(repos, conversation_id)
    yield sse({"type": "conversation_id", "id": conv_id})

    # ① 用户消息立刻落库 + 提交。刷新丢历史时，用户自己刚打出去的那句最不该丢
    #    —— 它是用户能确认「我说过」的唯一凭据。
    conv_after_user = conversation.append_message(
        repos, conv_id, {"role": "user", "content": message})
    if conv_after_user is None:
        # 会话在取到 id 之后被删掉了（另一个标签页删的）。重建一个，不能让
        # 用户的消息凭空消失；新 id 要再发一次，前端才会把这一轮挂到新会话上。
        conv_id = conversation.create_conversation(repos)["id"]
        yield sse({"type": "conversation_id", "id": conv_id})
        conv_after_user = conversation.append_message(
            repos, conv_id, {"role": "user", "content": message})
    baseline = len((conv_after_user or {}).get("messages") or [])
    if not _checkpoint(repos, "用户消息"):
        yield sse({"type": "error",
                   "message": "你的消息没能存进会话（数据库写入失败），刷新后可能看不到这一轮。"})

    parts: list[str] = []
    written: str | None = None
    last_flush = 0.0
    try:
        async for ev in runner(repos, message, cfg, conv_id):
            if not ev:
                continue
            if ev.get("type") == "content_delta":
                # 正文一律累积 —— **两种模式都要**：
                #   · orchestrator：本函数拿它落成一条 assistant 消息；
                #   · runner：本函数不写，但流被切断时要靠它算出「生成器还差哪一段」
                #     （见 _reconcile_runner_reply）。少了这一步，runner 模式的
                #     补写判据永远是空的，等于没兜住。
                parts.append(str(ev.get("content") or ""))
                # ② 节流：把「已经流出去、用户屏幕上看得见」的正文先落库再提交。
                #    只在 orchestrator 模式写 —— runner 模式的正文归生成器写，
                #    这里插一手会变成一轮两条 assistant。
                now = time.monotonic()
                if (persist_mode == "orchestrator"
                        and (now - last_flush) >= _STREAM_FLUSH_INTERVAL):
                    written = _write_streaming_reply(repos, conv_id, "".join(parts), written)
                    _checkpoint(repos, "流式正文")
                    last_flush = now
            yield sse(ev)
    except Exception as exc:  # noqa: BLE001 —— 这里就是要兜住一切
        log.exception("AI 对话流异常")
        yield sse({"type": "error", "message": f"服务端处理失败：{exc}"})
    finally:
        # ③ 收尾。放 finally 而不是循环之后：**流被丢弃时**（客户端刷新 / 关页面，
        #    生成器收到 GeneratorExit）循环之后的代码根本不会执行，只有这里会。
        #    写成同步代码也是刻意的 —— 这一节里没有 await，取消投递不进来，
        #    这一笔提交一定能做完。
        try:
            text = "".join(parts)
            if persist_mode == "orchestrator":
                if text:
                    written = _write_streaming_reply(repos, conv_id, text, written)
                    _checkpoint(repos, "流式正文收尾")
            else:
                # ④ 框架侧落库的场合：按差额补写，并**无条件提交** ——
                #    正常路径上生成器刚写的那条也还在事务里，不提交照样会回滚。
                _reconcile_runner_reply(repos, conv_id, baseline, text)
                _checkpoint(repos, "框架侧回复收尾")
        except Exception:  # noqa: BLE001
            log.exception("AI 回复收尾落库失败（这一轮可能只有用户消息进库）")

    yield sse({"type": "done"})


async def sse_error_only(message: str) -> AsyncIterator[str]:
    """框架没配好时的极简流（只发一条 error + done）。"""
    yield sse({"type": "error", "message": message})
    yield sse({"type": "done"})
