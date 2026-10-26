#!/usr/bin/env python3
"""后台调度 job 回归：**定时生成的数据必须落在实体自己所属的账本里**。

为什么值得单独一个测试文件（以及为什么以前一个都没抓到）
------------------------------------------------------
六个真测试里**零处**调用过 job 函数本体（``_execute_due_plans`` /
``_execute_due_shares`` / ``_check_due`` / ``_scan_rules``）—— 它们都只走 API 路径，
而 API 路径的 ``repos`` 由 ``core.deps.get_repos`` 绑好了账本。job 路径不然：

    with db.transaction() as session:
        repos = Repositories(session)        # ← 三个 scope 全空

后果（2026-10-15 在临时实例上实测确认，本文件就是它转成的回归）：

* ``before_create`` 既不给 ``ledger_id`` 也不给 ``user_id`` ⇒ 写出的行
  ``ledger_id = NULL``，被 ``scope()``（``ledger_id == 当前账本``）永久挡在
  列表外 —— **接口 200、不报错、用户就是看不见**（站内信就是这么哑掉的）。
* 更糟：``rebuild_journal`` 在无作用域时会退化成「全库重算」，
  ``scope_token`` 也退化成 ``None`` ⇒ ``scoped_id('gl_equity', None)`` 给出**裸 id**，
  而系统科目是每账本一份的 ``gl_equity__l_<账本>`` ⇒ 撞外键
  ``FOREIGN KEY constraint failed`` ⇒ **定时记账整笔失败**，计划 ``next_date``
  不推进，每天重试每天失败，日志里只有一行「定期交易自动执行失败」。

    ⚠️ 崩溃发生在 ``rebuild_journal`` 的**插入**阶段，而它在那之前已经调过
    ``clear_lines()`` —— 那个方法当时在「双空」分支里 ``delete`` **整张**
    journal 表（所有用户所有账本）。数据没坏纯属侥幸：紧接着必崩 ⇒ 整笔回滚。
    也就是说，**那份数据的完整性是靠一个崩溃在兜底**。本文件 §6 钉住这道闸。

本文件钉死的不变量
------------------
1. ``Repositories.for_ledger`` 的语义（空 ``ledger_id`` ⇒ 原样返回，不抹作用域）。
2. 定期交易 job 真能记账：``ledger_id`` 落在本账本、``user_id`` 为空（⇒「系统」）、
   流水在列表里**看得见**、凭证重建后所有 ``account_id`` 都真实存在。
3. 收入分摊 job 同形（摊销流水落在本账本且可见）。
4. 待办到期 job 写出的站内信**收得到**（以前 ``GET /api/todo/notifications`` 恒为 ``[]``）。
5. 规则扫描 job 派生的任务 + 通知都落在规则所属账本。
6. 无作用域调 ``rebuild_journal`` **必须抛错**，且一条凭证都不能少。
7. 系统路径（没有请求人）取设置时回退到**账本 owner**，不是 ``Setting.id == 1``。
8. 两本账本一起跑：各自的 job 只动自己的账本（不串味、不互删凭证）。

用法（**不需要起服务**，与 ``multi_ledger_test.py`` / ``audit_test.py`` 同一套纪律）::

    cd backend && python tests/scheduler_test.py
    cd backend && python tests/scheduler_test.py --keep   # 保留临时目录

⚠️ **绝不碰 ``data/ledger.db``**：复制 ``config.yaml`` 到临时目录、改写其中的
``sqlite.path``，用 ``LEDGER_CONFIG_PATH`` 指过去，跑完删掉临时目录。
⚠️ 本文件与 smoke / audit / multi_ledger / e2e 一样会**自起临时后端**：
   别和其他「自起临时后端」的测试并行跑。
"""
from __future__ import annotations

import atexit
import datetime as dt
import os
import pathlib
import shutil
import sys
import tempfile
import uuid

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
CONFIG_SRC = BACKEND_DIR.parent / "config" / "config.yaml"

# ==================================================================
# 临时实例（唯一目的：别把真实账本卷进来）
# ==================================================================
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="ledger-sched-"))
_KEEP = "--keep" in sys.argv


def _make_config(tmp: pathlib.Path) -> pathlib.Path:
    """复制 config.yaml，只改 sqlite.path 指向临时库（判据同 smoke_test）。"""
    out: list[str] = []
    for line in CONFIG_SRC.read_text(encoding="utf-8").splitlines():
        if line.startswith("    path: ../data/ledger.db"):
            out.append(f"    path: {(tmp / 'sched.db').as_posix()}")
        else:
            out.append(line)
    cfg = tmp / "config.yaml"
    cfg.write_text("\n".join(out) + "\n", encoding="utf-8")
    if (tmp / "sched.db").as_posix() not in cfg.read_text(encoding="utf-8"):
        raise SystemExit(
            "临时配置没写进 sqlite 路径（config.yaml 的 database.sqlite.path 变了？）"
        )
    return cfg


# ⚠️ setdefault 而不是无条件覆盖：settings 是 import 时载入的快照，
#    同进程里第二个这么写的测试模块只会改变量、改不动已经建好的引擎。
if "LEDGER_CONFIG_PATH" not in os.environ:
    os.environ["LEDGER_CONFIG_PATH"] = str(_make_config(_TMP))
    for _key in ("LEDGER_DB_URL", "LEDGER_DB_DRIVER"):
        os.environ.pop(_key, None)
    _OWNS_TMP = True
else:
    _OWNS_TMP = False
sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select              # noqa: E402

from app.db.engine import db               # noqa: E402
from app.db.models import (                # noqa: E402
    Account,
    JournalEntry,
    JournalLine,
    Notification,
    RecurringPlan,
    Transaction,
    User,
)
from app.main import app                   # noqa: E402
from app.repositories.base import RepositoryError  # noqa: E402
from app.repositories.repos import Repositories    # noqa: E402

# ------------------------------------------------------------------
# pytest 是**可选**依赖（已在 requirements.txt 的「开发与测试」一节登记；
# 本脚本的正门是直接 `python tests/scheduler_test.py`）——所以下面这个 fixture 必须**装不装都能跑**。
#
# 为什么需要它：本文件的 8 个 `test_*(c: TestClient)` 用例原先只由 `main()`
# 建一个 client 逐个直调；`pytest tests` 收集到它们时会把 `c` 当成 fixture 名，
# 报 `fixture 'c' not found` —— 整目录跑一次就有 8 个 ERROR（2026-10-20 实测）。
# 补上它之后两种跑法都成立，与 audit / multi_ledger 那几份「deftest_* 另有 main()」
# 的写法对齐。
# ------------------------------------------------------------------
try:
    import pytest  # noqa: E402
except ImportError:  # pragma: no cover —— 没装 pytest 时本脚本照常直接跑
    pytest = None

if pytest is not None:

    @pytest.fixture
    def c():
        """给 pytest 用的临时客户端（函数级：每个用例一份 lifespan）。"""
        with TestClient(app) as client:
            yield client

PASS, FAIL = [], []
TODAY = dt.date.today()


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}"
          + (f" —— {detail}" if detail and not cond else ""))


def info(msg: str) -> None:
    print(f"  ·  {msg}")


def _cleanup() -> None:
    if _OWNS_TMP and _TMP.exists() and not _KEEP:
        shutil.rmtree(_TMP, ignore_errors=True)
    if _OWNS_TMP:
        print(f"  临时目录：{_TMP}（{'保留（--keep）' if _KEEP else '已删除'}）")


atexit.register(_cleanup)


# ==================================================================
# 小工具：注册用户 / 取当前账本 / 挑叶子科目
# ==================================================================
def _register(c: TestClient, prefix: str) -> tuple[dict, str]:
    """注册一个全新用户，返回 ``(请求头, username)``。注册即播种一本默认账本。"""
    tag = uuid.uuid4().hex[:8]
    username = f"{prefix}{tag}"
    r = c.post("/api/auth/register",
               json={"username": username, "password": "pass1234"})
    assert r.status_code in (200, 201), (r.status_code, r.text[:400])
    body = r.json()
    token = body.get("token") or body.get("accessToken")
    assert token, f"注册没回令牌：{body}"
    return {"Authorization": f"Bearer {token}"}, username


def _my_id(c: TestClient, headers: dict) -> str:
    """当前用户 id —— ``/api/state`` 的成员名单是它唯一的现成出口。"""
    rows = c.get("/api/state", headers=headers).json().get("members") or []
    return rows[0]["userId"] if rows else ""


def _default_ledger_id(c: TestClient, headers: dict) -> str:
    """当前激活账本 —— 直接读 ``User.default_ledger_id``。

    不在 ``GET /api/ledgers`` 里找 ``isDefault``：那个接口**不下发**这个字段
    （``_ledger_dict`` 只有 id / name / role 那一串），拿列表首项当默认账本
    在多账本场景下会挑错 —— 而 ``get_repos`` 判的恰恰就是这一列。
    """
    uid = _my_id(c, headers)
    with db.transaction() as s:
        return s.execute(
            select(User.default_ledger_id).where(User.id == uid)
        ).scalar_one()


def _accounts(c: TestClient, headers: dict) -> list[dict]:
    return c.get("/api/accounts", headers=headers).json()


def _leaf(accs: list[dict], nature: str) -> str | None:
    """挑一个该性质的**真叶子**科目（有子科目的父科目挂不了流水）。"""
    parents = {a["parentId"] for a in accs if a.get("parentId")}
    for a in accs:
        if a.get("nature") != nature or a.get("isSystem"):
            continue
        if (a.get("metaData") or {}).get("root") or a["id"] in parents:
            continue
        return a["id"]
    return None


def _rows(model, *where) -> list:
    """读一张表（新事务，绕开请求作用域，直接看落库的原始列）。"""
    with db.transaction() as s:
        stmt = select(model)
        if where:
            stmt = stmt.where(*where)
        return list(s.execute(stmt).scalars().all())


# ==================================================================
# §1 for_ledger 语义（纯单元，不起服务）
# ==================================================================
def test_for_ledger() -> None:
    """``for_ledger`` 是三个 job 修复的共同落点，语义必须逐字钉住。"""
    with db.transaction() as s:
        plain = Repositories(s)
        check("§1 无作用域 ⇒ 新实例不共享同一个对象",
              plain.for_ledger("led_xxx") is not plain)
        scoped = plain.for_ledger("led_xxx")
        check("§1 投了作用域 ⇒ ledger_id 生效", scoped.ledger_id == "led_xxx")
        check("§1 user_id 默认空 ⇒ 写出去的流水挂「系统」",
              scoped.user_id is None, f"实际 {scoped.user_id!r}")
        check("§1 显式传 user_id ⇒ 保留（站内信要落到收件人名下）",
              plain.for_ledger("led_xxx", user_id="u_1").user_id == "u_1")
        check("§1 ledger_id 为空 ⇒ **原样返回**（不把请求路径的作用域抹掉）",
              plain.for_ledger(None) is plain)
        bound = Repositories(s, user_id="u_1", ledger_id="led_xxx")
        check("§1 请求路径的实例投同一个账本，仍是原对象（不丢操作人）",
              bound.for_ledger("led_xxx") is bound)
        check("§1 显式指定操作人时以实参为准",
              bound.for_ledger("led_xxx", user_id="u_2").user_id == "u_2")
        check("§1 投**别的**账本 ⇒ 新实例、操作人清空（系统身份，job 走的就是这条）",
              plain.for_ledger("led_yyy").user_id is None
              and bound.for_ledger("led_yyy").ledger_id == "led_yyy"
              and bound.for_ledger("led_yyy").user_id is None)
        check("§1 共用同一个 session（job 靠一个事务包住全部账本）",
              scoped.session is plain.session)


# ==================================================================
# §2 定期交易 job：真调 _execute_due_plans()
# ==================================================================
def test_recurring_job(c: TestClient) -> None:
    from app.modules.recurring.services.scheduler import _execute_due_plans

    H, _ = _register(c, "rec")
    user_id = _my_id(c, H)
    ledger_id = _default_ledger_id(c, H)
    fund = _leaf(_accounts(c, H), "asset")
    check("§2 拿到可用的资金账户（后面几步的前提）", bool(fund), f"fund={fund}")
    if not fund:
        return

    r = c.post("/api/recurring", headers=H, json={
        "name": "调度核查·房租", "txType": "expense", "accountId": fund,
        "amount": "1234.56", "interval": "monthly",
        "startDate": TODAY.isoformat(), "nextDate": TODAY.isoformat(),
        "periods": 0,
    })
    check("§2 定期计划建出来了", r.status_code == 201, r.text[:200])
    if r.status_code != 201:
        return
    plan_id = r.json()["id"]

    # 真调 job 函数本体（与每天 01:00 跑的是同一个）
    _execute_due_plans()

    txs = _rows(Transaction, Transaction.recurring_id == plan_id)
    check("§2 job 真的记出了流水（修复前是整笔失败、一条都没有）",
          len(txs) == 1, f"实际 {len(txs)} 条")
    if not txs:
        return
    tx = txs[0]
    info(f"job 生成的流水：ledger_id={tx.ledger_id!r} user_id={tx.user_id!r}")
    check("§2 【核心】流水的 ledger_id 落在本账本（不是 NULL）",
          tx.ledger_id == ledger_id, f"实际 {tx.ledger_id!r} != {ledger_id!r}")
    check("§2 流水的 user_id 为空 ⇒ 前端「记账人」显示「系统」",
          tx.user_id is None, f"实际 {tx.user_id!r}")
    check("§2 流水没有被标成别的账本的人记的", tx.user_id != user_id,
          f"实际 {tx.user_id!r}（= 请求人 = 错）")

    plan = _rows(RecurringPlan, RecurringPlan.id == plan_id)[0]
    check("§2 计划推进了（修复前 next_date 原地不动 ⇒ 每天重试每天失败）",
          plan.executed_count == 1 and plan.next_date > TODAY,
          f"executed_count={plan.executed_count} next_date={plan.next_date}")

    page = c.get("/api/transactions", headers=H, params={"size": 100}).json()
    items = page["items"]
    check("§2 这笔流水在**流水列表里看得见**（scope 筛得到）",
          any(x["id"] == tx.id for x in items),
          f"列表 {len(items)} 条，不含 {tx.id}")

    # ---------- 出参：这一笔属于哪个定期计划 ----------
    row = next((x for x in items if x["id"] == tx.id), None)
    check("§2 列表行带 recurringId ⇒ 调用方能认出「这笔是定期生成的」",
          (row or {}).get("recurringId") == plan_id,
          f"实际 {(row or {}).get('recurringId')!r} / 期望 {plan_id!r}")

    # ---------- 「没有记账人」那一桶：既要**筛得出**，又不能**筛了等于没筛** ----------
    from app.repositories.repos import SYSTEM_ACTOR_ID
    opts = {a["userId"]: a for a in (page.get("actors") or [])}
    check("§2 取值域里有「没有记账人」那一桶（job 生成的流水正落在那里）",
          SYSTEM_ACTOR_ID in opts, f"实际 {sorted(opts)}")
    check("§2 那一桶的显示名是「系统」",
          (opts.get(SYSTEM_ACTOR_ID) or {}).get("displayName") == "系统",
          f"实际 {(opts.get(SYSTEM_ACTOR_ID) or {}).get('displayName')!r}")

    sys_page = c.get("/api/transactions", headers=H,
                     params={"userId": SYSTEM_ACTOR_ID, "size": 100}).json()
    check("§2【核心】按「没有记账人」筛 ⇒ 正好筛出 job 生成的那一笔",
          [x["id"] for x in sys_page.get("items", [])] == [tx.id],
          f"实际 {[x['id'] for x in sys_page.get('items', [])]}")
    mine = c.get("/api/transactions", headers=H,
                 params={"userId": user_id, "size": 500}).json()
    check("§2【核心】按请求人自己筛 ⇒ **筛不出**这一笔（job 记的是系统身份，不是他）",
          all(x["id"] != tx.id for x in mine.get("items", [])),
          f"筛出 {mine.get('total')} 条，其中含 job 那一笔 {tx.id}")
    csv_text = c.get("/api/transactions/export", headers=H,
                     params={"format": "csv", "userId": SYSTEM_ACTOR_ID}).text
    check("§2 导出 CSV 里记账人那格写的是「系统」（不是空单元格）",
          "系统" in csv_text, f"实际 {csv_text!r}")

    # 凭证：修复前这一步会在裸 gl_equity 上撞外键
    lines = _rows(JournalLine, JournalLine.ledger_id == ledger_id)
    account_ids = {a.id for a in _rows(Account)}
    bare_system = [ln.account_id for ln in lines
                   if ln.account_id in {"gl_fx", "gl_equity", "gl_closing"}]
    check("§2 本账本凭证行全部指向**真实存在**的科目（外键不再炸）",
          bool(lines) and all(ln.account_id in account_ids for ln in lines),
          f"{len(lines)} 行，越界的 "
          f"{sorted({ln.account_id for ln in lines} - account_ids)[:3]}")
    check("§2 凭证里没有「不带账本后缀」的裸系统科目 id",
          not bare_system, f"实际 {sorted(set(bare_system))}")


# ==================================================================
# §3 收入分摊 job：真调 _execute_due_shares()
# ==================================================================
def test_income_share_job(c: TestClient) -> None:
    from app.modules.income_share.services.scheduler import _execute_due_shares

    H, _ = _register(c, "ish")
    # income_share 是 enterprise_only 模块。注册时已播种一本「演示企业账本」
    # （模块全开、含示例科目），直接切过去用 —— 新建空企业账本只有根科目没叶子。
    ledgers = c.get("/api/ledgers", headers=H).json().get("ledgers") or []
    ent = next((lg for lg in ledgers if lg.get("kind") == "enterprise"), None)
    check("§3 找到演示企业账本", ent is not None, str([lg.get("kind") for lg in ledgers]))
    if ent is None:
        return
    ledger_id = ent["id"]
    c.put(f"/api/ledgers/default/{ledger_id}", headers=H)
    accs = _accounts(c, H)
    asset, liab, income = (_leaf(accs, "asset"),
                           _leaf(accs, "liability"),
                           _leaf(accs, "income"))
    check("§3 拿到收款 / 合同负债 / 收入三个叶子科目",
          bool(asset and liab and income), f"{asset} {liab} {income}")
    if not (asset and liab and income):
        return

    r = c.post("/api/income-share", headers=H, json={
        "name": "调度核查·年费", "totalAmount": "1200",
        "accountId": asset, "liabilityAccountId": liab, "incomeAccountId": income,
        "periods": 12, "startDate": TODAY.isoformat(), "receivedAt": TODAY.isoformat(),
    })
    check("§3 分摊计划建出来了（并已生成收款凭证）", r.status_code == 201, r.text[:200])
    if r.status_code != 201:
        return
    plan_id = r.json()["id"]

    _execute_due_shares()

    releases = [t for t in _rows(Transaction, Transaction.income_share_id == plan_id)
                if t.type == "share_release"]
    check("§3 job 摊出了第 1 期（修复前整笔失败）", len(releases) == 1,
          f"实际 {len(releases)} 条")
    if not releases:
        return
    tx = releases[0]
    info(f"job 生成的摊销流水：ledger_id={tx.ledger_id!r} user_id={tx.user_id!r}")
    check("§3 【核心】摊销流水的 ledger_id 落在本账本", tx.ledger_id == ledger_id,
          f"实际 {tx.ledger_id!r}")
    check("§3 摊销流水的 user_id 为空（系统确认的收入）", tx.user_id is None,
          f"实际 {tx.user_id!r}")

    items = c.get("/api/transactions", headers=H, params={"size": 100}).json()["items"]
    check("§3 「借合同负债 / 贷收入」这笔记账看得见",
          any(x["id"] == tx.id for x in items), f"列表 {len(items)} 条")


# ==================================================================
# §4 待办到期 job：站内信必须收得到
# ==================================================================
def test_todo_due_job(c: TestClient) -> None:
    from app.modules.todo.services.scheduler import _check_due

    H, _ = _register(c, "due")
    ledger_id = _default_ledger_id(c, H)
    user_id = _my_id(c, H)

    # 到期检查是「每 5 分钟轮询」，没有常驻服务就不会跑 —— 所以真调 job 本体。
    r = c.post("/api/todo/tasks", headers=H, json={
        "title": "调度核查·到期任务",
        "dueDate": (TODAY - dt.timedelta(days=1)).isoformat(),
    })
    check("§4 待办任务建出来了", r.status_code == 201, r.text[:200])
    if r.status_code != 201:
        return

    _check_due()

    notes = _rows(Notification)
    mine = [n for n in notes if n.title == "调度核查·到期任务"]
    check("§4 job 写出了站内信", len(mine) == 1, f"实际 {len(mine)} 条 / 全库 {len(notes)}")
    if not mine:
        return
    n = mine[0]
    info(f"站内信：ledger_id={n.ledger_id!r} user_id={n.user_id!r}")
    check("§4 【核心】站内信挂在任务所属账本上（不是 NULL）",
          n.ledger_id == ledger_id, f"实际 {n.ledger_id!r}")
    check("§4 站内信挂在收件人名下", n.user_id == user_id, f"实际 {n.user_id!r}")

    got = c.get("/api/todo/notifications", headers=H, params={"size": 50})
    check("§4 【核心】GET /api/todo/notifications 收得到它"
          "（修复前按账本过滤 ⇒ 恒为 []）",
          got.status_code == 200
          and any(x["id"] == n.id for x in got.json()),
          f"{got.status_code} {str(got.json())[:160]}")


# ==================================================================
# §5 规则扫描 job：派生任务 + 通知都归本账本
# ==================================================================
def test_rule_scan_job(c: TestClient) -> None:
    from app.modules.todo.services.scheduler import _scan_rules

    H, _ = _register(c, "scan")
    ledger_id = _default_ledger_id(c, H)
    fund = _leaf(_accounts(c, H), "asset")
    if not fund:
        check("§5 拿到资金账户（前提）", False, "没有可用资产叶子科目")
        return

    # 建一个「时间类」规则：定期计划到期前提醒 —— 与 §2 是同一批数据源。
    rp = c.post("/api/recurring", headers=H, json={
        "name": "调度核查·规则源", "txType": "expense", "accountId": fund,
        "amount": "88", "interval": "monthly",
        "startDate": TODAY.isoformat(),
        "nextDate": (TODAY + dt.timedelta(days=3)).isoformat(),
        "periods": 0,
    })
    if rp.status_code != 201:
        check("§5 规则数据源（定期计划）建出来了", False, rp.text[:200])
        return

    r = c.post("/api/todo/rules", headers=H, json={
        "name": "调度核查·到期规则",
        "conditionType": "schedule",
        "params": {"sourceType": "recurring", "leadDays": 7, "overdueOnly": False},
        "template": {"title": "定期计划 {name} 要到期了", "priority": 2},
    })
    check("§5 规则建出来了", r.status_code == 201, r.text[:300])
    if r.status_code != 201:
        return

    before = _rows(Notification)
    _scan_rules()
    new_notes = [n for n in _rows(Notification) if n.id not in {x.id for x in before}]

    check("§5 job 派生了任务并发了通知", bool(new_notes),
          f"新增通知 {len(new_notes)} 条")
    check("§5 【核心】派生通知的 ledger_id 落在规则所属账本",
          bool(new_notes) and all(n.ledger_id == ledger_id for n in new_notes),
          f"实际 {sorted({n.ledger_id for n in new_notes})}")
    check("§5 派生通知挂在规则所有人名下",
          bool(new_notes) and all(n.user_id for n in new_notes),
          f"实际 {sorted({n.user_id for n in new_notes})}")

    got = c.get("/api/todo/notifications", headers=H, params={"size": 50}).json()
    check("§5 因此它在通知列表里看得见（不再是不报错地消失）",
          bool(new_notes) and any(x["id"] == new_notes[0].id for x in got),
          f"{len(got)} 条")


# ==================================================================
# §6 双空后门已堵：无作用域不许「删全表」
# ==================================================================
def test_no_scope_refuses() -> None:
    """``clear_lines`` 的 ``ledger_id`` / ``user_id`` 双空分支必须抛错。

    它是「重建一本账本」与「删掉所有人所有名本」的分界线，一旦静默通过，
    数据完整性就只剩下「崩溃回滚」这一层兜底。
    """
    from app.services.journaling import rebuild_journal

    before_entries = len(_rows(JournalEntry))
    before_lines = len(_rows(JournalLine))
    check("§6 库里本来就有凭证可断言", before_entries > 0 and before_lines > 0,
          f"entries={before_entries} lines={before_lines}")

    raised = None
    with db.transaction() as s:
        try:
            rebuild_journal(Repositories(s))          # ← 双空
        except RepositoryError as exc:
            raised = exc
    check("§6 【核心】无作用域调 rebuild_journal ⇒ 抛 RepositoryError",
          isinstance(raised, RepositoryError), f"实际 {raised!r}")
    check("§6 报错文案指路（提示用 for_ledger 投作用域）",
          raised is not None and "for_ledger" in str(raised),
          f"实际 {str(raised)[:120]}")
    check("§6 一条凭证都没少（事务回滚，绝不落到删全表）",
          len(_rows(JournalEntry)) == before_entries
          and len(_rows(JournalLine)) == before_lines,
          f"entries {before_entries}→{len(_rows(JournalEntry))} "
          f"lines {before_lines}→{len(_rows(JournalLine))}")


# ==================================================================
# §7 系统路径取设置：回退到账本 owner，不是 Setting.id == 1
# ==================================================================
def test_settings_owner_fallback(c: TestClient) -> None:
    """job 没有请求人，但**基准币种 / 成本结转方法**必须取对人。

    少这一步会掉到 ``Setting.id == 1``（库里的第一行）—— 多用户下那是别人
    的设置，定时任务算出来的本位币金额会与你手记的悄悄不一致。
    """
    H2, _ = _register(c, "own2")
    me2 = _my_id(c, H2)
    ledger2 = _default_ledger_id(c, H2)

    with db.transaction() as s:
        row = Repositories(s, ledger_id=ledger2).settings.get_singleton()
        check("§7 【核心】无 user_id 时取到的是**账本 owner** 的设置行",
              row.user_id == me2, f"实际 {row.user_id!r} != {me2!r}")
        detail = Repositories(s, user_id=me2, ledger_id=ledger2).settings.get_singleton()
        check("§7 请求路径（有 user_id）取的还是同一行",
              detail.id == row.id, f"{detail.id} vs {row.id}")
        legacy = Repositories(s).settings.get_singleton()
        check("§7 对照组：**连账本都没有**时才退回历史单例行"
              "（多用户下那是别人的设置 —— 这条回退就是修复前的行为）",
              legacy.user_id != me2,
              f"实际 {legacy.user_id!r}（等于 me2 说明对照组没建起来）")


# ==================================================================
# §8 两本账本一起跑：各自的 job 只动自己的账本
# ==================================================================
def test_two_ledgers_isolated(c: TestClient) -> None:
    """跨账本扫描 + 各自执行 —— 这正是修复后 job 的常态形态。

    要钉住两件事：① 每笔流水落在**自己计划所属**的账本；
    ② 跑 B 账本的 job 不会把 A 账本的凭证删了重插（那是「全库重算」的症状）。
    """
    from app.modules.recurring.services.scheduler import _execute_due_plans

    H, _ = _register(c, "iso")
    ledger_a = _default_ledger_id(c, H)
    fund_a = _leaf(_accounts(c, H), "asset")

    r = c.post("/api/ledgers", headers=H,
               json={"name": "调度核查·第二本", "kind": "personal",
                     "baseCurrency": "CNY"})
    check("§8 第二本账本建出来了", r.status_code in (200, 201), r.text[:200])
    if r.status_code not in (200, 201):
        return
    ledger_b = r.json()["ledger"]["id"]
    c.put(f"/api/ledgers/default/{ledger_b}", headers=H)
    # 新账本默认非系统模块全关（ledgers.py 的设计：「保持纯净，用户按需启用」），
    # per-ledger 守卫会拦禁用模块的路由。本节要在 B 本上建定期计划，先启用 recurring。
    c.put("/api/modules", headers=H, json={"name": "recurring", "enabled": True})
    fund_b = _leaf(_accounts(c, H), "asset")
    check("§8 第二本账本有自己的科目骨架（不是空壳）",
          bool(fund_b) and fund_b != fund_a, f"A={fund_a} B={fund_b}")
    if not (fund_a and fund_b):
        return

    plan_b = c.post("/api/recurring", headers=H, json={
        "name": "调度核查·B本", "txType": "expense", "accountId": fund_b,
        "amount": "11", "interval": "monthly",
        "startDate": TODAY.isoformat(), "nextDate": TODAY.isoformat(), "periods": 0,
    }).json()["id"]

    c.put(f"/api/ledgers/default/{ledger_a}", headers=H)
    plan_a = c.post("/api/recurring", headers=H, json={
        "name": "调度核查·A本", "txType": "expense", "accountId": fund_a,
        "amount": "22", "interval": "monthly",
        "startDate": TODAY.isoformat(), "nextDate": TODAY.isoformat(), "periods": 0,
    }).json()["id"]

    # A 本先记一笔，用它来验「B 的 job 不会把 A 的凭证洗掉」
    a_lines_before = len(_rows(JournalLine, JournalLine.ledger_id == ledger_a))

    _execute_due_plans()

    tx_a = _rows(Transaction, Transaction.recurring_id == plan_a)
    tx_b = _rows(Transaction, Transaction.recurring_id == plan_b)
    check("§8 两本账本的到期计划都被执行了",
          len(tx_a) == 1 and len(tx_b) == 1,
          f"A={len(tx_a)} B={len(tx_b)}")
    if not (tx_a and tx_b):
        return
    check("§8 【核心】A 本的流水落在 A 本", tx_a[0].ledger_id == ledger_a,
          f"实际 {tx_a[0].ledger_id!r}")
    check("§8 【核心】B 本的流水落在 B 本", tx_b[0].ledger_id == ledger_b,
          f"实际 {tx_b[0].ledger_id!r}")

    check("§8 A 本的凭证没被 B 本的 job 删空/洗掉",
          len(_rows(JournalLine, JournalLine.ledger_id == ledger_a)) >= a_lines_before,
          f"{a_lines_before} → "
          f"{len(_rows(JournalLine, JournalLine.ledger_id == ledger_a))}")

    # 可见性：两本的列表各看各的
    c.put(f"/api/ledgers/default/{ledger_a}", headers=H)
    items_a = c.get("/api/transactions", headers=H, params={"size": 100}).json()["items"]
    c.put(f"/api/ledgers/default/{ledger_b}", headers=H)
    items_b = c.get("/api/transactions", headers=H, params={"size": 100}).json()["items"]
    check("§8 A 本列表看得见 A 的流水、看不见 B 的",
          any(x["id"] == tx_a[0].id for x in items_a)
          and not any(x["id"] == tx_b[0].id for x in items_a))
    check("§8 B 本列表看得见 B 的流水、看不见 A 的",
          any(x["id"] == tx_b[0].id for x in items_b)
          and not any(x["id"] == tx_a[0].id for x in items_b))


# ==================================================================
# §9 单点失败不留残账（保存点 / 一次只回滚一个实体）
# ==================================================================
def test_per_entity_savepoint(c: TestClient) -> None:
    """job 的循环**吞掉异常继续跑**，而整批共用一个事务。

    不套保存点的话，失败前已经 ``flush`` 的写会被后面那次 commit 一起提交
    ⇒ **流水落了库、凭证却没重建**：账面不平、界面无提示。
    这里用「注入一个写完之后才失败的计划」把这条不变量钉死。
    """
    from app.modules.recurring.services import plans as rec_plans
    from app.modules.recurring.services.scheduler import _execute_due_plans

    H, _ = _register(c, "sp")
    ledger_id = _default_ledger_id(c, H)
    fund = _leaf(_accounts(c, H), "asset")
    if not fund:
        check("§9 拿到资金账户（前提）", False, "没有可用资产叶子科目")
        return

    def _mk(name: str, amount: str) -> str:
        return c.post("/api/recurring", headers=H, json={
            "name": name, "txType": "expense", "accountId": fund,
            "amount": amount, "interval": "monthly",
            "startDate": TODAY.isoformat(), "nextDate": TODAY.isoformat(),
            "periods": 0,
        }).json()["id"]

    bad_id, good_id = _mk("调度核查·坏计划", "1"), _mk("调度核查·好计划", "2")

    orig = rec_plans.execute_recurring_period

    def _boom(repos, plan_id):
        """坏计划：**先真写一条流水再抛错**（模拟「写完之后失败」）。"""
        if plan_id != bad_id:
            return orig(repos, plan_id)
        repos.transactions.create({
            "date": TODAY, "type": "expense", "account_id": fund,
            "to_amount_minor": 0, "amount_minor": 1, "currency": "CNY",
            "rate_micro": 1_000_000, "base_amount_minor": 1,
            "note": "保存点探针·半途而废", "recurring_id": plan_id,
        })
        repos.session.flush()
        raise RuntimeError("模拟：流水写完、凭证还没重建就失败")

    rec_plans.execute_recurring_period = _boom
    try:
        _execute_due_plans()
    finally:
        rec_plans.execute_recurring_period = orig

    leftovers = _rows(Transaction, Transaction.note == "保存点探针·半途而废")
    check("§9 【核心】失败计划半途写下的流水**没被提交**（保存点回滚）",
          not leftovers, f"残留 {[t.id for t in leftovers]}")
    bad_plan = _rows(RecurringPlan, RecurringPlan.id == bad_id)[0]
    check("§9 失败计划的排期也没被推进（下次调度还会重试它）",
          bad_plan.executed_count == 0 and bad_plan.next_date == TODAY,
          f"executed_count={bad_plan.executed_count} next_date={bad_plan.next_date}")

    good_txs = _rows(Transaction, Transaction.recurring_id == good_id)
    check("§9 同一批里**好的计划照常成功**（单点失败不拖垮整批）",
          len(good_txs) == 1 and good_txs[0].ledger_id == ledger_id,
          f"{len(good_txs)} 条 / ledger={good_txs[0].ledger_id if good_txs else None!r}")


def _main() -> int:
    print("=== §后台调度 job 回归（数据必须落在实体自己的账本里）===")
    print("-- §1 for_ledger 语义 --")
    test_for_ledger()
    with TestClient(app) as c:
        c.follow_redirects = False
        print("-- §2 定期交易 job --")
        test_recurring_job(c)
        print("-- §3 收入分摊 job --")
        test_income_share_job(c)
        print("-- §4 待办到期 job --")
        test_todo_due_job(c)
        print("-- §5 规则扫描 job --")
        test_rule_scan_job(c)
        print("-- §8 两本账本隔离 --")
        test_two_ledgers_isolated(c)
        print("-- §9 单点失败不留残账 --")
        test_per_entity_savepoint(c)
    print("-- §6 双空后门 --")
    test_no_scope_refuses()
    print("-- §7 设置回退到账本 owner --")
    with TestClient(app) as c:
        c.follow_redirects = False
        test_settings_owner_fallback(c)

    print(f"\n通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        print("失败项：", *FAIL, sep="\n  - ")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
