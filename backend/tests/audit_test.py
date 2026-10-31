#!/usr/bin/env python3
"""操作日志（审计）回归：中间件自动落库 + 三种观察范围 + 「只记成功的写请求」。

⚠️ 三种观察范围是**接口层**的能力：日志页从 2026-10-15 起只认当前账本、
**只发缺省的 ``ledger``**（见 `frontend/js/views/audit.js` 抬头）。
本测试覆盖的是接口契约，不是页面上有没有档位。

为什么值得单独一个测试文件
--------------------------
操作日志的失效**全是静默的**：中间件漏记一整类动作、范围过滤多带了一条
``user_id``、失败请求也被记成「他改了数据」—— 这些都不会让任何一个页面变红，
只会让日志页**慢慢变得不可信**。而它的唯一价值就是「可信」。

所以本测试钉死六件不变量
------------------------
1. **三道闸**（纯词法，见 ``domain/audit.py``）：读请求不记、``/api/auth/login``
   不记、``/api/audit`` 整个前缀不记（否则「翻一页日志」就多一条日志）。
2. **动作判据优先看路径**：``POST /api/transactions/batch-purge`` 必须记成
   ``purge`` 而不是 ``create`` —— 按方法一刀切正是会写错的地方。
3. **落库的判据是「响应码 < 400」**：4xx / 5xx 的写请求在业务侧已整笔回滚，
   记成「他改了数据」是**假证据**，比不记更坏。
4. **日志挂得对**：``action`` / ``target_type`` / ``target_id`` / ``method`` /
   ``path`` / ``status`` 逐字正确，摘要与两个中文名由**后端**给出。
5. **三种范围互不串味（接口层；页面只用缺省的 ``ledger``）**：
   ``mine`` 只看人、``ledger`` 只看本账本、
   ``all`` 对非管理员**静默降级**成 ``ledger``（不是 403）。
6. **两个「刻意不」**：``operation_logs`` 不建外键（否则删账本 / 删用户会
   连带抹掉「谁删的」这句话）、不吃 ``TimestampMixin``（日志行不可变）。

顺带钉住「记账人」那条链：
* ``serializers.transaction_out`` 必须下发 ``userId``（§4）；
* **姓名必须由后端逐行下发**（``actor``，§4b）—— ``userId`` 只能靠**当前成员表**
  翻译，而**成员关系比流水短命**：把某人移出账本后，只发 id 的界面会渲染成裸 id
  ``u_xxx``（实测复现过）。所以读接口给姓名、成员表只作前端兜底。

用法（**不需要起服务**，与 ``multi_ledger_test.py`` 同一套纪律）::

    cd backend && python tests/audit_test.py
    cd backend && python tests/audit_test.py --keep   # 保留临时目录

⚠️ **绝不碰 ``data/ledger.db``**：复制 ``config.yaml`` 到临时目录、改写其中的
``sqlite.path``，用 ``LEDGER_CONFIG_PATH`` 指过去，跑完删掉临时目录。
"""
from __future__ import annotations

import os
import pathlib
import sys
import uuid

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]

# ==================================================================
# 临时实例（唯一目的：别把真实账本卷进来）
# ==================================================================
from _harness import bootstrap_temp_db, check, ensure_backend_on_path, summary

# 临时库必须在 import app.* 之前备好：settings 是 import 时载入的快照。
# （同进程里已有别的测试模块配过就沿用 —— 见 _harness.bootstrap_temp_db。）
_TMPDB = bootstrap_temp_db(prefix="ledger-audit-", db_name="audit.db")
ensure_backend_on_path()

from fastapi.testclient import TestClient  # noqa: E402

from app.domain import audit as D  # noqa: E402
from app.db.models import OperationLog  # noqa: E402
from app.main import app  # noqa: E402
from app.services.audit import DEFAULT_SCOPE, SCOPES, normalize_scope  # noqa: E402



def _register(c: TestClient, prefix: str,
              display_name: str | None = None) -> tuple[dict, str]:
    """注册一个全新用户，返回 ``(请求头, username)``。

    ``display_name`` 传了就与 username **不同** —— §4b 要靠这个差别证明
    「界面上显示的是后端从 ``users`` 表查出来的姓名」，而不是拿 username 顶的。
    """
    tag = uuid.uuid4().hex[:8]
    username = f"{prefix}{tag}"
    payload = {"username": username, "password": "pass1234"}
    if display_name is not None:
        payload["displayName"] = display_name
    r = c.post("/api/auth/register", json=payload)
    assert r.status_code in (200, 201), (r.status_code, r.text[:400])
    body = r.json()
    token = body.get("token") or body.get("accessToken")
    assert token, f"注册没回令牌：{body}"
    return {"Authorization": f"Bearer {token}"}, username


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


# ==================================================================
# §1 纯词法判据（domain/audit.py —— 不起服务也能跑）
# ==================================================================
def test_domain_vocabulary() -> None:
    """动作 / 资源 / 三道闸 —— 中间件的**唯一**判据来源，必须可单测。"""
    # ---- 三道闸 ----
    check("§1 GET 不记", not D.is_recordable("GET", "/api/transactions"))
    check("§1 HEAD / OPTIONS 不记",
          not D.is_recordable("HEAD", "/api/transactions")
          and not D.is_recordable("OPTIONS", "/api/transactions"))
    for m in ("POST", "PUT", "PATCH", "DELETE"):
        check(f"§1 {m} 记", D.is_recordable(m, "/api/transactions"))
        check(f"§1 {m} 小写也认", D.is_recordable(m.lower(), "/api/transactions"))
    check("§1 登录不记（无令牌 ⇒ 记了也只有 NULL 操作人）",
          not D.is_recordable("POST", "/api/auth/login"))
    check("§1 用 POST 表达的只读操作不记（探测 / 签名，不改数据）",
          not D.is_recordable("POST", "/api/attachments/storage-test")
          and not D.is_recordable("POST", "/api/attachments/drive/download-url"))
    check("§1 日志接口自己不记（否则翻页就会刷屏）",
          not D.is_recordable("POST", "/api/audit/purge")
          and not D.is_recordable("DELETE", "/api/audit/logs"))
    # MCP 是「一条路径承载全部工具调用」的 RPC 入口：判据只有方法 + 路径，
    # 分不出这条 POST 是纯读的 tools/list 还是写工具。不排除它，DSH 每同步一次
    # 工具清单就长一条「新增数据 · other」（实测 3 条纯读 = 3 行假记录）。
    check("§1 MCP 的 RPC 入口不记（方法+路径分不出读还是写）",
          not D.is_recordable("POST", "/api/mcp"))
    check("§1 非 /api 路径不记", not D.is_recordable("POST", "/login"))

    # ---- 动作判据：路径里的动作段 > 方法本身 ----
    cases = [
        ("DELETE", "/api/transactions/t_abcd123", "delete"),
        ("POST", "/api/transactions", "create"),
        ("PUT", "/api/accounts/a_abcd123", "update"),
        ("PATCH", "/api/accounts/a_abcd123", "update"),
        ("POST", "/api/transactions/batch-purge", "purge"),
        ("POST", "/api/transactions/batch-restore", "restore"),
        ("POST", "/api/transactions/batch-delete", "delete"),
        ("POST", "/api/state/clear", "clear"),
        ("POST", "/api/db/purge", "purge"),
        ("POST", "/api/state/reset-demo", "clear"),
        ("POST", "/api/ledgers/default/led_abcd123", "update"),
        ("POST", "/api/installments/i_abcd123/execute", "execute"),
        ("POST", "/api/accounts/a_abcd123/archive", "archive"),
        ("GET", "/api/health", "other"),
    ]
    for method, path, want in cases:
        got = D.action_of(method, path)
        check(f"§1 {method} {path} → {want}", got == want, f"实际 {got}")

    # ---- 资源判据：长前缀必须先命中 ----
    res = [
        ("/api/instrument-kinds", "instrument_kind"),
        ("/api/instrument-kinds/ik_abcd123", "instrument_kind"),
        ("/api/transactions", "transaction"),
        ("/api/transactions/t_abcd123", "transaction"),
        ("/api/reports/chat", "reports"),
        ("/api/income-share/plans", "income_share"),
        ("/api/fx-rates", "fx_rate"),
        ("/api/audit/logs", "audit"),
        ("/api/nonsense", "other"),
    ]
    for path, want in res:
        got = D.resource_of(path)
        check(f"§1 {path} → {want}", got == want, f"实际 {got}")

    # ---- 目标 id：只取「长得像主键」的那一段 ----
    ids = [
        ("/api/transactions/t_ab12cdxyz", "t_ab12cdxyz"),
        ("/api/ledgers/led_ab12/members/lm_9x", "led_ab12"),
        ("/api/transactions/batch-purge", None),
        ("/api/state/clear", None),
        ("/api/currencies/CNY", "CNY"),
        ("/api/transactions", None),
    ]
    for path, want in ids:
        got = D.target_id_of(path)
        check(f"§1 target_id({path}) = {want}", got == want, f"实际 {got}")

    check("§1 摘要中文化 + 带目标 id",
          D.summarize("delete", "transaction", "t_ab12cdxyz")
          == "删除流水（t_ab12cdxyz）")
    check("§1 摘要无目标 id 时不带括号",
          D.summarize("clear", "state", None) == "清空账本数据")
    check("§1 摘要带业务详情",
          D.summarize("create", "transaction", "t_abc", detail="购买原材料")
          == "新增流水（t_abc） · 购买原材料")
    check("§1 摘要带业务详情但无目标 id",
          D.summarize("create", "transaction", None, detail="购买原材料")
          == "新增流水 · 购买原材料")
    check("§1 摘要无业务详情时向后兼容（不追加 · ）",
          D.summarize("update", "account", "a_x1", detail="")
          == "修改科目（a_x1）")

    # ---- 设置键标签表必须与 SettingsPatch 契约闭合（2026-10-31 增）----
    # 契约加 / 删字段而漏改 _SETTINGS_KEY_LABELS 时，日志里该键显示成裸英文 ——
    # 静默不报错，所以这里必须红。与上面 ACTIONS / TARGET_TYPES 两张表同一纪律。
    from app.schemas.contracts import SettingsPatch
    from app.services.audit import _SETTINGS_KEY_LABELS
    contract_keys = set(SettingsPatch.model_fields)
    check("§1 设置标签表与 SettingsPatch 闭合（契约侧无多余键）",
          contract_keys == set(_SETTINGS_KEY_LABELS),
          f"差集 {sorted(contract_keys ^ set(_SETTINGS_KEY_LABELS))}")
    check("§1 设置标签表无空标签（每个键都有非空中文名）",
          all(label.strip() for label in _SETTINGS_KEY_LABELS.values()))

    # ---- 两张表必须闭合（前端下拉直接照 ACTIONS 渲染）----
    check("§1 ACTIONS 12 种", len(D.ACTIONS) == 12, f"实际 {len(D.ACTIONS)}")
    check("§1 TARGET_TYPES 35 种", len(D.TARGET_TYPES) == 35,
          f"实际 {len(D.TARGET_TYPES)}")
    check("§1 ACTION_LABELS 与 ACTIONS 一一对应",
          set(D.ACTION_LABELS) == set(D.ACTIONS))
    check("§1 TARGET_LABELS 与 TARGET_TYPES 一一对应",
          set(D.TARGET_LABELS) == set(D.TARGET_TYPES))

    # ---- 范围收敛：非管理员传 all 要**静默降级**，不是 403 ----
    check("§1 缺省范围是 ledger", DEFAULT_SCOPE == "ledger")
    # ⚠️ 这是**接口契约**，不是界面顺序 —— 2026-10-15 起日志页没有范围档位了
    # （只认当前账本）。顺序与取值域保留，供 `?scope=` 直连排查用。
    check("§1 SCOPES 取值域与顺序（接口契约）", SCOPES == ("ledger", "mine", "all"))
    check("§1 非管理员的 all 降级成 ledger",
          normalize_scope("all", is_admin=False) == "ledger")
    check("§1 管理员的 all 保留",
          normalize_scope("all", is_admin=True) == "all")
    check("§1 非法范围回落缺省",
          normalize_scope("bogus", is_admin=True) == "ledger"
          and normalize_scope(None, is_admin=True) == "ledger")
    check("§1 mine 任何人都能用",
          normalize_scope("mine", is_admin=False) == "mine")


# ==================================================================
# §1b 表结构：两个「刻意不」
# ==================================================================
def test_table_shape() -> None:
    t = OperationLog.__table__
    cols = {c.name for c in t.columns}
    want = {"id", "user_id", "ledger_id", "action", "target_type", "target_id",
            "summary", "detail", "method", "path", "status", "ip", "affected",
            "created_at"}
    check("§1b 表名 operation_logs", t.name == "operation_logs")
    check("§1b 14 列（0041 加 detail：业务详情单独存列，不靠拆 summary）",
          len(cols) == 14, f"实际 {len(cols)}：{sorted(cols)}")
    check("§1b 列名与设计一致", cols == want, f"差集 {sorted(cols ^ want)}")
    check("§1b 刻意不建外键（日志要比被记录的东西活得久）",
          len(t.foreign_keys) == 0, f"实际 {len(t.foreign_keys)} 个外键")
    check("§1b 不吃 TimestampMixin（日志行不可变）",
          "updated_at" not in cols)
    idx = {i.name for i in t.indexes}
    check("§1b 三条观察范围索引齐全",
          {"ix_operation_logs_ledger_created", "ix_operation_logs_user_created",
           "ix_operation_logs_target"} <= idx, f"实际 {sorted(idx)}")


# ==================================================================
# §2 中间件端到端（成功的写请求必须落库）
# ==================================================================
def test_middleware_records_success() -> None:
    with TestClient(app) as c:
        c.follow_redirects = False
        H, username = _register(c, "aud")

        # ---- 注册本身没有令牌 ⇒ 不会出现在「我的」范围里 ----
        base = c.get("/api/audit/logs", headers=H, params={"scope": "mine"}).json()
        check("§2 注册请求不产生「我的」日志（无令牌 ⇒ 操作人为空）",
              base["total"] == 0, f"实际 {base['total']}")

        # ---- 一次成功的写请求 ----
        r = c.post("/api/ledgers", headers=H,
                   json={"name": "审计测试账本", "kind": "personal",
                         "baseCurrency": "CNY"})
        assert r.status_code == 200, (r.status_code, r.text[:400])
        new_ledger = r.json()["ledger"]["id"]

        page = c.get("/api/audit/logs", headers=H, params={"scope": "mine"}).json()
        rows = [x for x in page["items"]
                if x["targetType"] == "ledger" and x["action"] == "create"]
        row = rows[0] if rows else None
        check("§2 成功的写请求落了一条日志", bool(row),
              f"本页 {len(page['items'])} 条：{[x['path'] for x in page['items']]}")
        if row is None:
            return
        my_id = row["userId"]

        check("§2 动作 / 资源正确",
              row["action"] == "create" and row["targetType"] == "ledger",
              f"{row['action']}/{row['targetType']}")
        check("§2 创建操作的 targetId 从响应体回填（2026-10-31 改：路径里没有 id，"
              "但响应体 ledger.id 里有 —— 不回填的话日志追不到账本）",
              row["targetId"] == new_ledger,
              f"实际 {row['targetId']!r} / 期望 {new_ledger!r}")
        check("§2 HTTP 三要素原样记下",
              row["method"] == "POST" and row["path"] == "/api/ledgers"
              and row["status"] == 200,
              f"{row['method']} {row['path']} {row['status']}")
        check("§2 摘要由后端生成且中文化",
              row["summary"].startswith("新增账本"), f"实际 {row['summary']!r}")
        check("§2 两个中文名由后端给（前端不查字典）",
              row["actionLabel"] == "新增" and row["targetLabel"] == "账本",
              f"{row['actionLabel']}/{row['targetLabel']}")
        check("§2 日志挂在我名下", bool(my_id), f"实际 {my_id!r}")
        check("§2 操作人显示名可读（actor 已填充）",
              bool((row.get("actor") or {}).get("displayName")),
              f"实际 {row.get('actor')}")
        check("§2 日志记的是当时激活的那本账本", bool(row["ledgerId"]))

        # ---- 读请求一条都不该落 ----
        n_before = c.get("/api/audit/overview", headers=H).json()["total"]
        for _ in range(3):
            c.get("/api/transactions", headers=H)
            c.get("/api/accounts", headers=H)
            c.get("/api/audit/logs", headers=H)      # 自指：翻日志也不该记
        n_after = c.get("/api/audit/overview", headers=H).json()["total"]
        check("§2 读请求不写日志（含翻日志本身）",
              n_before == n_after, f"{n_before} → {n_after}")

        # ---- 失败的写请求一条都不该落（回滚掉的不算证据）----
        bad = [
            ("404", c.post("/api/transactions", headers=H,
                           json={"type": "expense", "accountId": "a_not_exist",
                                 "amount": 10})),
            ("422", c.post("/api/accounts", headers=H, json={"name": ""})),
        ]
        for label, resp in bad:
            check(f"§2 制造一个 {label}", resp.status_code >= 400,
                  f"实际 {resp.status_code}")
        n_bad = c.get("/api/audit/overview", headers=H).json()["total"]
        check("§2 失败的写请求不写日志（status < 400 才记）",
              n_bad == n_after, f"{n_after} → {n_bad}")

        # ---- 登录也不该落（它不是「写数据」，是「发令牌」）----
        login = c.post("/api/auth/login",
                       json={"username": username, "password": "pass1234"})
        check("§2 登录是成功的（否则下面的断言没意义）",
              login.status_code in (200, 201), f"实际 {login.status_code}")
        logs = c.get("/api/audit/logs", headers=H,
                     params={"scope": "mine", "size": 200}).json()
        check("§2 没有任何一条日志来自 /api/auth/login",
              not any(x["path"] == "/api/auth/login" for x in logs["items"]))

        # ---- 显式造一条 update：PUT /default/{id} 的路径段是 default ----
        c.put(f"/api/ledgers/default/{new_ledger}", headers=H)
        after = c.get("/api/audit/logs", headers=H,
                      params={"scope": "mine", "size": 200}).json()["items"]
        upd = [x for x in after
               if x["path"].startswith("/api/ledgers/default/")]
        check("§2 路径段 default 记为 update（不是 create）",
              bool(upd) and all(x["action"] == "update" for x in upd),
              f"实际 {[x['action'] for x in upd]}")
        check("§2 带 id 的路径把 targetId 记下来了",
              bool(upd) and all(x["targetId"] == new_ledger for x in upd),
              f"实际 {[x['targetId'] for x in upd]} / 期望 {new_ledger}")


# ==================================================================
# §3 三种范围互不串味 + 概览
# ==================================================================
def test_scopes_and_overview() -> None:
    with TestClient(app) as c:
        c.follow_redirects = False
        H_a, _ = _register(c, "sca")
        H_b, _ = _register(c, "scb")

        # A 写一笔；B 也写一笔（各自在自己账本上）
        c.post("/api/ledgers", headers=H_a,
               json={"name": "A 的账本", "kind": "personal", "baseCurrency": "CNY"})
        c.post("/api/ledgers", headers=H_b,
               json={"name": "B 的账本", "kind": "personal", "baseCurrency": "CNY"})

        mine_a = c.get("/api/audit/logs", headers=H_a,
                       params={"scope": "mine", "size": 200}).json()
        check("§3 mine 范围只有自己",
              bool(mine_a["items"])
              and len({x["userId"] for x in mine_a["items"]}) == 1,
              f"实际操作人 {sorted({x['userId'] for x in mine_a['items']})}")
        my_id = mine_a["items"][0]["userId"]

        ledger_a = c.get("/api/audit/logs", headers=H_a,
                         params={"scope": "ledger", "size": 200}).json()
        check("§3 ledger 范围只含本账本",
              all(x["ledgerId"] == ledger_a["items"][0]["ledgerId"]
                  for x in ledger_a["items"]),
              f"实际 {sorted({x['ledgerId'] for x in ledger_a['items']})}")
        check("§3 缺省范围就是 ledger",
              c.get("/api/audit/logs", headers=H_a,
                    params={"size": 200}).json()["total"] == ledger_a["total"])

        # B 又写一笔 ⇒ A 的两个范围都不该受影响（隔离）
        c.post("/api/ledgers", headers=H_b,
               json={"name": "B 的账本 2", "kind": "personal", "baseCurrency": "CNY"})
        mine_a2 = c.get("/api/audit/logs", headers=H_a,
                        params={"scope": "mine", "size": 200}).json()
        ledger_a2 = c.get("/api/audit/logs", headers=H_a,
                          params={"scope": "ledger", "size": 200}).json()
        check("§3 别人记账不会串进我的 mine 范围",
              mine_a2["total"] == mine_a["total"],
              f"{mine_a['total']} → {mine_a2['total']}")
        check("§3 别人记账不会串进我的 ledger 范围",
              ledger_a2["total"] == ledger_a["total"],
              f"{ledger_a['total']} → {ledger_a2['total']}")

        # ---- 非管理员传 all ⇒ 静默降级（响应里回显降级后的范围）----
        all_a = c.get("/api/audit/logs", headers=H_a,
                      params={"scope": "all", "size": 200}).json()
        check("§3 非管理员的 all 静默降级成 ledger（不是 403）",
              all_a["scope"] == "ledger", f"实际 {all_a['scope']!r}")
        check("§3 降级后的 total 等于 ledger 范围",
              all_a["total"] == ledger_a["total"])

        # ---- 筛选：动作 / 资源 / 按人 / 关键词 ----
        only_create = c.get("/api/audit/logs", headers=H_a,
                            params={"scope": "mine", "action": ["create"],
                                    "size": 200}).json()
        check("§3 按动作筛（action=create）",
              bool(only_create["items"])
              and all(x["action"] == "create" for x in only_create["items"]))
        by_target = c.get("/api/audit/logs", headers=H_a,
                          params={"scope": "mine", "targetType": ["ledger"],
                                  "size": 200}).json()
        check("§3 按资源类型筛（targetType=ledger）",
              bool(by_target["items"])
              and all(x["targetType"] == "ledger" for x in by_target["items"]))
        by_user = c.get("/api/audit/logs", headers=H_a,
                        params={"scope": "ledger", "userId": my_id,
                                "size": 200}).json()
        check("§3 按人筛叠加在范围之上",
              all(x["userId"] == my_id for x in by_user["items"]))
        kw = c.get("/api/audit/logs", headers=H_a,
                   params={"scope": "mine", "q": "账本", "size": 200}).json()
        check("§3 关键词能命中摘要 / 路径",
              any("账本" in x["summary"] or "账本" in x["path"]
                  for x in kw["items"]))
        # 追一条记录的历史：拿本页第一条的 targetId
        first_target = ledger_a["items"][0]["targetId"]
        if first_target:
            hist = c.get("/api/audit/logs", headers=H_a,
                         params={"scope": "mine", "targetId": first_target,
                                 "size": 200}).json()
            check("§3 按 targetId 追单条记录的历史",
                  bool(hist["items"])
                  and all(x["targetId"] == first_target for x in hist["items"]))

        # ---- 分页 ----
        p0 = c.get("/api/audit/logs", headers=H_a,
                   params={"scope": "mine", "size": 1, "page": 0}).json()
        p1 = c.get("/api/audit/logs", headers=H_a,
                   params={"scope": "mine", "size": 1, "page": 1}).json()
        check("§3 分页：size / pages 算得对",
              p0["size"] == 1 and p0["pages"] == p0["total"],
              f"size={p0['size']} pages={p0['pages']} total={p0['total']}")
        check("§3 分页：第二页是另一条（按时间倒序）",
              not p0["items"] or not p1["items"]
              or p0["items"][0]["id"] != p1["items"][0]["id"])

        # ---- 概览 ----
        ov = c.get("/api/audit/overview", headers=H_a).json()
        check("§3 概览下发 isAdmin（保留字段，页面已不消费）",
              ov.get("isAdmin") is False, f"实际 {ov.get('isAdmin')!r}")
        check("§3 概览下发 scopes", ov.get("scopes") == list(SCOPES),
              f"实际 {ov.get('scopes')}")
        check("§3 概览 total 与 ledger 范围一致",
              ov["total"] == ledger_a["total"],
              f"{ov['total']} vs {ledger_a['total']}")
        check("§3 概览 today 不超过 total",
              0 <= ov["today"] <= ov["total"], f"today={ov['today']}")
        check("§3 概览 actions 全表 12 项（顺序即词表声明顺序）",
              [a["action"] for a in ov["actions"]] == list(D.ACTIONS))
        check("§3 概览 targetTypes 全表 35 项",
              [t["type"] for t in ov["targetTypes"]] == list(D.TARGET_TYPES))
        created = next(a for a in ov["actions"] if a["action"] == "create")
        check("§3 概览里 create 已出现（present=True 且计数 > 0）",
              created["present"] and created["count"] > 0,
              f"实际 {created}")
        check("§3 操作人榜里有我且计数 > 0",
              any(a["userId"] == my_id and a["count"] > 0 for a in ov["actors"]),
              f"实际 {ov['actors']}")
        check("§3 下拉取值域与筛选同源（选项 label 来自后端词表）",
              created["label"] == D.ACTION_LABELS["create"])


# ==================================================================
# §4 「记账人」那条链（deliverable：补齐谁记的这笔账）
# ==================================================================
def test_actor_field() -> None:
    """``transaction_out`` 必须下发 ``userId``；``/api/state.members`` 能翻译它。"""
    with TestClient(app) as c:
        c.follow_redirects = False
        H, _ = _register(c, "act")

        state = c.get("/api/state", headers=H).json()
        members = state.get("members")
        check("§4 /api/state 下发 members（把 userId 翻成名字的唯一来源）",
              isinstance(members, list) and len(members) >= 1,
              f"实际 {type(members).__name__} / {members!r:.120}")
        member_ids = {m["userId"] for m in members or []}
        check("§4 成员项带 userId + displayName",
              all(m.get("userId") and m.get("displayName") for m in members or []))

        page = c.get("/api/transactions", headers=H).json()
        items = page.get("items") or []
        check("§4 播种账本里本来就有流水可断言", bool(items),
              f"实际 {len(items)} 条")
        check("§4 每条流水都带 userId 字段（出参契约）",
              all("userId" in t for t in items),
              f"缺字段的行：{[t.get('id') for t in items if 'userId' not in t][:3]}")
        attributed = [t for t in items if t.get("userId")]
        check("§4 流水真的有记账人（不是一片空白）", bool(attributed),
              f"{len(items)} 条里只有 {len(attributed)} 条带 userId")
        check("§4 记账人 id 能在成员名单里翻到名字",
              bool(attributed)
              and {t["userId"] for t in attributed} <= member_ids,
              f"流水上的 id {sorted({t.get('userId') for t in attributed})} "
              f"/ 成员 {sorted(member_ids)}")

        # 同一笔「写」在两条链上的操作人必须一致：日志的 userId == 流水的 userId。
        # 先真做一次写（否则日志里一条都没有，断言会退化成「空集 ⊆ 空集」）。
        c.post("/api/ledgers", headers=H,
               json={"name": "记账人链路", "kind": "personal",
                     "baseCurrency": "CNY"})
        logs = c.get("/api/audit/logs", headers=H,
                     params={"scope": "mine", "size": 200}).json()
        log_ids = {x["userId"] for x in logs["items"] if x.get("userId")}
        check("§4 我做的写操作在日志里挂在我名下", log_ids == member_ids,
              f"日志操作人 {sorted(log_ids)} / 成员 {sorted(member_ids)}")
        check("§4 日志的操作人 == 流水的记账人（同一条链）",
              bool(attributed) and {t["userId"] for t in attributed} <= log_ids,
              f"流水 {sorted({t.get('userId') for t in attributed})} "
              f"/ 日志 {sorted(log_ids)}")


# ==================================================================
# §4b 记账人「姓名」：成员被移出账本后仍必须是真名
# ==================================================================
def test_transaction_actor_chain() -> None:
    """读接口必须逐行下发 ``actor``（姓名），而不是只给一个要靠成员表翻译的 ``userId``。

    为什么值得单独一节：§4 钉的是「出参带 ``userId``」，而 ``userId`` 只能靠
    **当前账本的成员表**（``/api/state.members``）翻译。**成员关系比流水短命** ——
    把某人移出账本之后，界面上那一格就只剩裸 id ``u_xxx``（实测复现过：流水还在、
    名字没了，同一件事在操作日志页却叫得出名字，两条链口径分叉）。

    ⇒ 姓名的**权威来源收在后端**（``serializers.user_labels``），前端
    ``txActorName`` 优先用它、成员表只作兜底。
    """
    with TestClient(app) as c:
        c.follow_redirects = False

        # ---------- ① 纯单元：``actor_of`` 的「空记账人」判据只写在一处 ----------
        from app.services.serializers import actor_of
        check("§4b actor_of：空 userId ⇒ None（系统流水，不是空字典）",
              actor_of({"u_1": {"username": "a", "displayName": "A"}}, None) is None)
        check("§4b actor_of：查不到的 id ⇒ None",
              actor_of({}, "u_ghost") is None)
        check("§4b actor_of：查得到就原样返回（不做二次包装）",
              actor_of({"u_1": {"username": "a", "displayName": "A"}}, "u_1")
              == {"username": "a", "displayName": "A"})

        # ---------- ② 共享账本：A（owner）+ B（write，显示名与用户名不同）----------
        Ha, ua = _register(c, "ara", display_name="账本A主")
        Hb, ub = _register(c, "arb", display_name="小B")

        r = c.post("/api/ledgers", headers=Ha,
                   json={"name": "共享账本", "kind": "personal",
                         "baseCurrency": "CNY"})
        assert r.status_code == 200, (r.status_code, r.text[:400])
        shared = r.json()["ledger"]["id"]

        r = c.post(f"/api/ledgers/{shared}/members", headers=Ha,
                   json={"username": ub, "role": "write"})
        check("§4b A 把 B 邀进共享账本",
              r.status_code in (200, 201), f"实际 {r.status_code} {r.text[:200]}")

        # 两边都切到这本账本（新建账本**不会**自动切默认账本，见 multi_ledger_test）
        c.put(f"/api/ledgers/default/{shared}", headers=Ha)
        c.put(f"/api/ledgers/default/{shared}", headers=Hb)

        # ⚠️ ``accountId`` 要的是**资金账户**（资产 / 负债），支出分类是另一个字段
        # —— 拿支出科目当 accountId 会被 400「账户必须是资产 / 负债类科目」挡下。
        accs_b = c.get("/api/accounts", headers=Hb).json()
        fund = _leaf(accs_b, "asset")
        cat = _leaf(accs_b, "expense")
        check("§4b 共享账本里有资金账户 + 支出分类（否则记不了账）",
              bool(fund) and bool(cat), f"fund={fund!r} cat={cat!r}")

        r = c.post("/api/transactions", headers=Hb,
                   json={"type": "expense", "accountId": fund, "amount": 12.5,
                         "category": cat or "", "note": f"B 记的{ub}"})
        check("§4b B 在共享账本里记了一笔",
              r.status_code in (200, 201), f"实际 {r.status_code} {r.text[:200]}")
        if r.status_code not in (200, 201):
            return
        b_tx = r.json()["id"]
        check("§4b 写接口回参的 actor 恒为 None（名字只由读接口下发）",
              r.json().get("actor") is None, f"实际 {r.json().get('actor')!r}")

        # ---------- ③ 读路径：姓名由后端给 ----------
        def _find(page_items: list[dict]) -> dict | None:
            return next((t for t in page_items if t["id"] == b_tx), None)

        page = c.get("/api/transactions", headers=Ha, params={"size": 200}).json()
        row = _find(page.get("items") or [])
        check("§4b A 能在流水列表里看到 B 记的那笔", row is not None)
        check("§4b【核心】列表行带 actor.displayName（后端从 users 表查的名字）",
              ((row or {}).get("actor") or {}).get("displayName") == "小B",
              f"实际 {(row or {}).get('actor')!r}")
        check("§4b actor 同时带 username（前端降级用）",
              ((row or {}).get("actor") or {}).get("username") == ub,
              f"实际 {(row or {}).get('actor')!r}")

        d = c.get(f"/api/transactions/{b_tx}", headers=Ha).json()
        check("§4b 详情页同样下发 actor 姓名",
              (d.get("actor") or {}).get("displayName") == "小B",
              f"实际 {d.get('actor')!r}")

        st = c.get("/api/state", headers=Ha).json()
        strow = _find(st.get("transactions") or [])
        check("§4b /api/state 的 transactions 也带 actor（首页最近流水同一口径）",
              ((strow or {}).get("actor") or {}).get("displayName") == "小B",
              f"实际 {(strow or {}).get('actor')!r}")

        exp = c.get("/api/transactions/export", headers=Ha,
                    params={"format": "json"}).json()
        check("§4b JSON 导出也是读路径（每行带 actor 键，与列表同源）",
              all("actor" in t for t in exp),
              f"实际 {(exp or [])[:1]}")
        check("§4b 导出的那一行认得出记账人姓名（导出文件不再只剩裸 id）",
              ((_find(exp) or {}).get("actor") or {}).get("displayName") == "小B",
              f"实际 {(_find(exp) or {}).get('actor')!r}")

        b_id = next((m["userId"] for m in (st.get("members") or [])
                     if m.get("displayName") == "小B"), None)
        check("§4b 拿到 B 的用户 id（从成员名册里，与前端同一条路）", bool(b_id))

        # ---------- ④ 把 B 移出账本 —— 这一节存在的理由 ----------
        r = c.delete(f"/api/ledgers/{shared}/members/{b_id}", headers=Ha)
        check("§4b 把 B 移出账本成功",
              r.status_code in (200, 204), f"实际 {r.status_code} {r.text[:200]}")

        st2 = c.get("/api/state", headers=Ha).json()
        member_ids = {m["userId"] for m in (st2.get("members") or [])}
        member_names = {m.get("displayName") for m in (st2.get("members") or [])}
        check("§4b 前置：成员名册里确实已经没有 B 了（否则下面的断言证明不了什么）",
              b_id not in member_ids, f"成员 {sorted(member_ids)}")
        check("§4b 前置：成员名册**也翻不出**「小B」这个名字（兜底链已死）",
              "小B" not in member_names, f"成员名 {sorted(n for n in member_names if n)}")

        page2 = c.get("/api/transactions", headers=Ha, params={"size": 200}).json()
        row2 = _find(page2.get("items") or [])
        check("§4b【核心】B 被移出账本后，那笔流水的记账人**仍是真名**（不是裸 id）",
              ((row2 or {}).get("actor") or {}).get("displayName") == "小B",
              f"实际 {(row2 or {}).get('actor')!r}")
        check("§4b 与此同时 userId 仍是 B 的 id（口径没变，只是多了姓名）",
              (row2 or {}).get("userId") == b_id,
              f"实际 {(row2 or {}).get('userId')!r} / 期望 {b_id!r}")

        # ---------- ⑤ 回收站也是读路径 ----------
        r = c.delete(f"/api/transactions/{b_tx}", headers=Ha)
        check("§4b A 删掉 B 记的那笔（进回收站）",
              r.status_code in (200, 204), f"实际 {r.status_code} {r.text[:200]}")
        trash = c.get("/api/transactions/trash", headers=Ha,
                      params={"limit": 200}).json()
        trow = _find(trash.get("items") or [])
        check("§4b 回收站也下发 actor（恢复之前先看清这笔是谁记的）",
              ((trow or {}).get("actor") or {}).get("displayName") == "小B",
              f"实际 {(trow or {}).get('actor')!r}")
        check("§4b 回收站的记账人同样不受「B 已不是成员」影响",
              (trow or {}).get("userId") == b_id,
              f"实际 {(trow or {}).get('userId')!r}")


# ==================================================================
# §4c 按记账人筛选 + 导出列：看得见，也要**筛得出、导得出**
# ==================================================================
def test_actor_filter_and_export() -> None:
    """「记账人」这条链的下半段：出参有了名字，还得能按它筛选、能导出来。

    三处「看得见却取不出来」的收口：

    1. **取值域不能来自当前成员表**。记账人可能**已经被移出账本**（成员关系比
       流水短命），拿成员表当取值域就会出现「列表里看得见这个人记的账、下拉里
       却找不到他」—— 与 §4b 同一个根因，只是换了个出口。
    2. **取值域必须与列表同口径**（只是不含「按记账人」那一条），否则会变成
       「下拉里有这个选项，选出来一条都没有」。
    3. **「没有记账人」要用一个独立的值去筛**。查询参数里空串表示「不筛选」，
       拿空串去选「系统」的话，点它是**全部流水** —— 不报错，只是数字悄悄变多。
    """
    from app.repositories.repos import SYSTEM_ACTOR_ID
    from app.services.serializers import actor_label

    # ---------- ① 纯单元：``actor_label`` 的三级降级 ----------
    check("§4c actor_label：有姓名用姓名",
          actor_label({"username": "ub", "displayName": "小B"}, "u_1") == "小B")
    check("§4c actor_label：只有 username 时拿它顶（姓名缺失不留空）",
          actor_label({"username": "ub", "displayName": ""}, "u_1") == "ub")
    check("§4c actor_label：查不到人（已删号）降级到**原始 id**",
          actor_label(None, "u_ghost") == "u_ghost")
    check("§4c actor_label：真没有记账人 ⇒ 「系统」而不是留空",
          actor_label(None, None) == "系统")

    with TestClient(app) as c:
        c.follow_redirects = False

        # ---------- ② 共享账本：A 与 B 各记一笔 ----------
        Ha, ua = _register(c, "fxa", display_name="筛A")
        Hb, ub = _register(c, "fxb", display_name="筛B")

        r = c.post("/api/ledgers", headers=Ha,
                   json={"name": "筛选账本", "kind": "personal",
                         "baseCurrency": "CNY"})
        assert r.status_code == 200, (r.status_code, r.text[:400])
        shared = r.json()["ledger"]["id"]
        c.post(f"/api/ledgers/{shared}/members", headers=Ha,
               json={"username": ub, "role": "write"})
        c.put(f"/api/ledgers/default/{shared}", headers=Ha)
        c.put(f"/api/ledgers/default/{shared}", headers=Hb)

        accs = c.get("/api/accounts", headers=Hb).json()
        fund = _leaf(accs, "asset")
        cat = _leaf(accs, "expense")
        check("§4c 共享账本里有资金账户 + 支出分类",
              bool(fund) and bool(cat), f"fund={fund!r} cat={cat!r}")
        if not (fund and cat):
            return

        def _add(headers, amount, note):
            resp = c.post("/api/transactions", headers=headers,
                          json={"type": "expense", "accountId": fund,
                                "amount": amount, "category": cat, "note": note})
            assert resp.status_code in (200, 201), (resp.status_code, resp.text[:300])
            return resp.json()["id"]

        b_tx = _add(Hb, 12.5, f"B 记的{ub}")
        a_tx = _add(Ha, 7.5, f"A 记的{ua}")

        st = c.get("/api/state", headers=Ha).json()
        ids = {m.get("displayName"): m["userId"] for m in (st.get("members") or [])}
        a_id, b_id = ids.get("筛A"), ids.get("筛B")
        check("§4c 从成员名册拿到 A / B 的用户 id",
              bool(a_id) and bool(b_id), f"a={a_id!r} b={b_id!r}")
        if not (a_id and b_id):
            return

        # ---------- ③ 取值域：与列表同一次请求下发 ----------
        page = c.get("/api/transactions", headers=Ha, params={"size": 100}).json()
        opts = {a["userId"]: a for a in (page.get("actors") or [])}
        check("§4c 取值域里 A 与 B 都在（两个人都记过账）",
              a_id in opts and b_id in opts, f"实际 {sorted(opts)}")
        check("§4c 取值域带**条数**（下拉里要显示「筛B（1）」）",
              (opts.get(b_id) or {}).get("count") == 1,
              f"实际 {(opts.get(b_id) or {}).get('count')!r}")
        check("§4c 取值域里给的是**姓名**（不是 id、也不是 username）",
              (opts.get(b_id) or {}).get("displayName") == "筛B",
              f"实际 {(opts.get(b_id) or {}).get('displayName')!r}")

        # ---------- ④ 按记账人筛选 ----------
        only_b = c.get("/api/transactions", headers=Ha,
                       params={"userId": b_id, "size": 100}).json()
        check("§4c【核心】按 B 筛 ⇒ 只剩 B 那一笔（A 的不许漏进来）",
              [t["id"] for t in only_b.get("items", [])] == [b_tx],
              f"实际 {[t['id'] for t in only_b.get('items', [])]}")
        check("§4c 筛选后的 total 也跟着变（不是只筛了当前页）",
              only_b.get("total") == 1, f"实际 {only_b.get('total')!r}")

        only_a = c.get("/api/transactions", headers=Ha,
                       params={"userId": a_id, "size": 100}).json()
        check("§4c 按 A 筛 ⇒ 只剩 A 那一笔",
              [t["id"] for t in only_a.get("items", [])] == [a_tx],
              f"实际 {[t['id'] for t in only_a.get('items', [])]}")

        # 🚨 取值域必须在**筛选之后的那个响应**里检查：前端每次刷新都是拿当前筛选
        # 去请求、再用同一个响应里的 actors 重填下拉。在「不带筛选」的响应上检查
        # 是**测不出口径写错**的（那时两种口径恰好等价 —— 变异验证就是这么发现的）。
        opts_b = {a["userId"]: a for a in (only_b.get("actors") or [])}
        check("§4c【核心】筛选响应里的取值域**没塌成一个人**（前端就拿它重填下拉）",
              set(opts_b) == {a_id, b_id}, f"实际 {sorted(opts_b)}")
        check("§4c 取值域的条数是**不含记账人条件**算出来的（A 仍是 1 条）",
              (opts_b.get(a_id) or {}).get("count") == 1,
              f"实际 {(opts_b.get(a_id) or {}).get('count')!r}")

        # ---------- ⑤ 「没有记账人」那一桶：哨兵 ≠ 不筛选 ----------
        sys_page = c.get("/api/transactions", headers=Ha,
                         params={"userId": SYSTEM_ACTOR_ID, "size": 100}).json()
        check("§4c【核心】哨兵是**真筛选**（本账本没有系统流水 ⇒ 0 条，而不是全部）",
              sys_page.get("total") == 0 and page.get("total", 0) >= 2,
              f"哨兵 {sys_page.get('total')!r} / 全部 {page.get('total')!r}")
        check("§4c 哨兵不是任何一个真实用户 id（撞上就分不清了）",
              SYSTEM_ACTOR_ID not in {a_id, b_id})

        # ---------- ⑥ 导出：CSV 要有名字，也要跟着筛 ----------
        csv_all = c.get("/api/transactions/export", headers=Ha,
                        params={"format": "csv"}).text
        header = (csv_all.splitlines() or [""])[0].split(",")
        check("§4c CSV 表头补上了 userId 与 actorName 两列",
              "userId" in header and "actorName" in header, f"实际 {header}")
        check("§4c CSV 里读得到真名（导出文件不再只剩裸 id）",
              "筛B" in csv_all and "筛A" in csv_all)

        csv_b = c.get("/api/transactions/export", headers=Ha,
                      params={"format": "csv", "userId": b_id}).text
        check("§4c CSV 导出**跟着筛选走**（按 B 导 ⇒ 只有 B 的行）",
              "筛B" in csv_b and "筛A" not in csv_b,
              f"行数 {len(csv_b.splitlines())}")
        check("§4c CSV 里同时留下 id 那一列（拿文件回填时用得上）",
              b_id in csv_b, f"实际没有 {b_id!r}")

        # ---------- ⑦ 把 B 移出账本 —— 本节存在的理由 ----------
        r = c.delete(f"/api/ledgers/{shared}/members/{b_id}", headers=Ha)
        check("§4c 把 B 移出账本",
              r.status_code in (200, 204), f"实际 {r.status_code} {r.text[:200]}")

        page2 = c.get("/api/transactions", headers=Ha, params={"size": 100}).json()
        opts2 = {a["userId"]: a for a in (page2.get("actors") or [])}
        check("§4c【核心】B 不再是成员，取值域里**仍然有他**（成员表当取值域就会丢）",
              b_id in opts2, f"实际 {sorted(opts2)}")
        check("§4c 移出之后取值域里的名字仍是真名",
              (opts2.get(b_id) or {}).get("displayName") == "筛B",
              f"实际 {(opts2.get(b_id) or {}).get('displayName')!r}")

        only_b2 = c.get("/api/transactions", headers=Ha,
                        params={"userId": b_id, "size": 100}).json()
        check("§4c 移出之后按他筛，仍然筛得出那一笔",
              [t["id"] for t in only_b2.get("items", [])] == [b_tx],
              f"实际 {[t['id'] for t in only_b2.get('items', [])]}")

        csv_b2 = c.get("/api/transactions/export", headers=Ha,
                       params={"format": "csv", "userId": b_id}).text
        check("§4c 移出之后 CSV 里也是真名（导出不依赖成员表）",
              "筛B" in csv_b2, f"实际 {csv_b2!r}")

        # ---------- ⑧ 归属字段三兄弟齐了 ----------
        row = next((t for t in (page2.get("items") or []) if t["id"] == b_tx), None)
        check("§4c 出参带 recurringId（与 installmentId / incomeShareId 对齐）",
              row is not None and "recurringId" in row, f"实际 {(row or {}).keys()}")
        check("§4c 手记的流水 recurringId / installmentId 都是 None",
              (row or {}).get("recurringId") is None
              and (row or {}).get("installmentId") is None,
              f"实际 {((row or {}).get('recurringId'), (row or {}).get('installmentId'))!r}")


def test_business_detail_richness() -> None:
    """§5 业务详情丰富（2026-10-31）：记一笔 / 改设置后，日志行答得出「动了什么」。

    钉四件事：
    * 创建操作的 ``targetId`` 从**响应体**里解析回填（路径里没有 id）——
      没有它，「凭流水号追一条记录」就断了；
    * 流水的 ``detail`` = 类型+金额+分类+账户+备注（凭证再加首行摘要）；
    * 设置的 ``detail`` 从**请求体**提取改了哪几项（响应体是全量快照，分不出）；
    * ``summary`` = 基础摘要 + `` · `` + detail，两处口径由同一个函数保证。
    """
    with TestClient(app) as c:
        c.follow_redirects = False
        H, _ = _register(c, "det")

        # ---- 记一笔支出（带备注 / 分类 / 账户）----
        accs = c.get("/api/accounts", headers=H).json()
        fund_leaf = _leaf(accs, "asset")
        cat_leaf = _leaf(accs, "expense")
        check("§5 播种账本里有资金叶子 + 支出分类叶子（前提）",
              bool(fund_leaf) and bool(cat_leaf),
              f"fund={fund_leaf} cat={cat_leaf}")
        if not (fund_leaf and cat_leaf):
            return

        r = c.post("/api/transactions", headers=H,
                   json={"type": "expense", "accountId": fund_leaf,
                         "amount": 35.5, "currency": "CNY",
                         "category": cat_leaf, "note": "公司楼下午餐"})
        check("§5 记一笔支出成功", r.status_code in (200, 201),
              f"{r.status_code} {r.text[:200]}")
        tx_id = r.json().get("id")

        # ---- 改一次设置（两个键）----
        r2 = c.patch("/api/settings", headers=H,
                     json={"theme": "dark", "accent": "red"})
        check("§5 改设置成功", r2.status_code == 200,
              f"{r2.status_code} {r2.text[:200]}")

        # ---- 断言日志行 ----
        logs = c.get("/api/audit/logs", headers=H,
                     params={"scope": "mine", "size": 200}).json()
        tx_rows = [x for x in logs["items"]
                   if x["targetType"] == "transaction" and x["action"] == "create"]
        row = tx_rows[0] if tx_rows else None
        check("§5 新增流水落了一条日志", bool(row),
              f"本页 {len(logs['items'])} 条")
        if row is None:
            return

        check("§5 创建操作的 targetId 从响应体回填（凭流水号可追）",
              row["targetId"] == tx_id,
              f"实际 {row['targetId']!r} / 期望 {tx_id!r}")

        detail = row.get("detail") or ""
        check("§5 detail 含类型 / 金额 / 备注",
              detail.startswith("支出") and "¥35.50" in detail
              and "公司楼下午餐" in detail,
              f"实际 {detail!r}")
        check("§5 detail 单独下发（不靠前端拆 summary）",
              "detail" in row and isinstance(row.get("detail"), str))
        check("§5 summary = 基础摘要 + 分隔符 + detail（同一函数拼出）",
              row["summary"] == f"新增流水（{tx_id}） · {detail}",
              f"summary={row['summary']!r}")

        # 分类 / 账户名也该出现（叶子账户名可能自带 ·，整体匹配即可）
        wanted = [a["name"] for a in accs if a["id"] in (fund_leaf, cat_leaf)]
        check("§5 detail 含分类与账户名",
              all(name in detail for name in wanted if name),
              f"期望包含 {wanted} / detail={detail!r}")

        # ---- 设置那条日志 ----
        set_rows = [x for x in logs["items"]
                    if x["targetType"] == "settings" and x["action"] == "update"]
        srow = set_rows[0] if set_rows else None
        check("§5 改设置落了一条日志", bool(srow))
        if srow is not None:
            sdetail = srow.get("detail") or ""
            check("§5 设置 detail 从请求体精确提取（改了哪几项）",
                  "主题" in sdetail and "强调色" in sdetail,
                  f"实际 {sdetail!r}")

        # ---- 读请求不落日志（详情丰富没破坏三道闸）----
        before = c.get("/api/audit/overview", headers=H).json()["total"]
        c.get("/api/transactions", headers=H)
        c.get("/api/audit/logs", headers=H)
        after = c.get("/api/audit/overview", headers=H).json()["total"]
        check("§5 详情丰富不改变「读请求不记」的闸", before == after,
              f"{before} → {after}")


def _main() -> int:
    print("=== §操作日志（审计）回归 ===")
    print("-- §1 纯词法判据 --")
    test_domain_vocabulary()
    print("-- §1b 表结构 --")
    test_table_shape()
    print("-- §2 中间件端到端 --")
    test_middleware_records_success()
    print("-- §3 三种范围与概览 --")
    test_scopes_and_overview()
    print("-- §4 记账人那条链 --")
    test_actor_field()
    print("-- §4b 记账人姓名（成员被移出后仍是真名）--")
    test_transaction_actor_chain()
    print("-- §4c 按记账人筛选 + 导出列 --")
    test_actor_filter_and_export()
    print("-- §5 业务详情丰富（记一笔 / 改设置后答得出动了什么）--")
    test_business_detail_richness()
    return summary(style="cn")


if __name__ == "__main__":
    sys.exit(_main())
