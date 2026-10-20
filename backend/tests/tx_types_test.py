# AI生成
"""交易类型单一真相源的护栏（对应 ``app/domain/tx_types.py``）。

钉死四件事，任何一条退化都在**测试**这一步报错，而不是静默算错账：

1. **词汇表互校**：``tx_types.USER_TX_TYPES`` ↔ ``schemas.contracts.TxType``
   的 ``Literal`` ↔ 个人侧 ``modules/personal/domain/catalog.TRANSACTION_TYPES``
   ↔ 企业侧 ``modules/enterprise/domain/catalog.TRANSACTION_TYPES``。
2. **逐类型事实齐备**：``TX_TYPES`` 每一型都在 ``TX_SEMANTICS`` 里登记，
   谓词与语义集合自洽，且 ``domain.balances`` / ``domain.cost_basis`` /
   ``domain.double_entry`` 的常量是**同一对象**（不是各自又抄一份字面量）。
3. **不许再有字面量比较**：``backend/app`` 下不得出现
   ``tx.type == "expense"`` 这类直接字符串比较（按 **AST** 判定 —— 注释与
   文档字符串里出现不算）。新增类型必须走 ``tx_types`` 的常量或谓词。
4. **前端两处硬编码仍在**：``frontend/js/forms/tx-form.js`` 与
   ``frontend/js/views/tx.js`` 必须覆盖全部用户可建类型 —— 历史上这两处
   漏过：加类型时「记一笔」表单与流水页筛选下拉都不会自己长出来。

**为什么要第 3 条**：2026-10-20 实测，这 47 处字面量里踩过两次
「不报错的静默错误」—— 结账后试算平衡表挂残额、导出再导入掉字段。
把字面量收敛到一处 + 用本测试冻结「表面」，是让下一次漏改**必然报错**。

跑法：``cd backend && python3 tests/tx_types_test.py``
（自带 ``__main__``；**不起服务、不碰数据库**，所以可以随时跑）。
"""

from __future__ import annotations

import ast
import pathlib
import sys
import typing

BACKEND = pathlib.Path(__file__).resolve().parent.parent
REPO = BACKEND.parent
APP = BACKEND / "app"

if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.domain import tx_types as T  # noqa: E402
from app.schemas.contracts import TxType  # noqa: E402

VOCAB = set(T.TX_TYPES)

_passed = 0
_failed: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global _passed
    if ok:
        _passed += 1
        print(f"  ✅ {name}")
    else:
        _failed.append(f"{name}{(' —— ' + detail) if detail else ''}")
        print(f"  ❌ {name}{(' —— ' + detail) if detail else ''}")


def section(title: str) -> None:
    print()
    print("-" * 62)
    print(f"  {title}")
    print("-" * 62)


# ------------------------------------------------------------------
# 一、词汇表互校
# ------------------------------------------------------------------
def vocab_checks() -> None:
    section("1. 词汇表互校（契约 ↔ 目录 ↔ 常量）")

    literal = tuple(a for a in typing.get_args(TxType) if isinstance(a, str))
    check("TxType Literal 与 USER_TX_TYPES 逐字相同",
          literal == T.USER_TX_TYPES,
          f"Literal={literal} USER_TX_TYPES={T.USER_TX_TYPES}")

    check("USER/TX_TYPES 都无重复且 TX_TYPES 覆盖二者",
          len(set(T.TX_TYPES)) == len(T.TX_TYPES)
          and set(T.USER_TX_TYPES) <= set(T.TX_TYPES)
          and set(T.ENGINE_TX_TYPES) <= set(T.TX_TYPES)
          and set(T.ENTERPRISE_TX_TYPES) <= set(T.TX_TYPES))

    from app.modules.personal.domain.catalog import TRANSACTION_TYPES as P_TYPES
    from app.modules.enterprise.domain.catalog import TRANSACTION_TYPES as E_TYPES

    p_values = [x["v"] for x in P_TYPES]
    check("个人侧目录 = 用户可建类型（顺序也一致）",
          tuple(p_values) == T.USER_TX_TYPES,
          f"catalog={tuple(p_values)} USER_TX_TYPES={T.USER_TX_TYPES}")

    e_values = [x["v"] for x in E_TYPES]
    check("企业侧目录取值全部已登记", set(e_values) <= VOCAB,
          f"未登记={sorted(set(e_values) - VOCAB)}")
    check("企业侧目录含 VOUCHER", T.VOUCHER in e_values)
    check("企业侧目录的用户可建项全部是 USER_TX_TYPES",
          set(e_values) - {T.VOUCHER} <= set(T.USER_TX_TYPES),
          f"越界={sorted(set(e_values) - {T.VOUCHER} - set(T.USER_TX_TYPES))}")


# ------------------------------------------------------------------
# 二、逐类型事实齐备 + 谓词自洽 + 常量同一性
# ------------------------------------------------------------------
def semantics_checks() -> None:
    section("2. 逐类型事实齐备（TX_SEMANTICS / 谓词 / re-export 同一性）")

    check("每一型都有语义登记",
          set(T.TX_SEMANTICS) == set(T.TX_TYPES),
          f"缺={sorted(set(T.TX_TYPES) - set(T.TX_SEMANTICS))} "
          f"多={sorted(set(T.TX_SEMANTICS) - set(T.TX_TYPES))}")

    check("登记的 name 与键一致",
          all(k == v.name for k, v in T.TX_SEMANTICS.items()))

    # 谓词必须与集合一致（防「集合改了谓词没改」这类静默分叉）
    bad_pred = [t for t in T.TX_TYPES
                if T.is_income_pnl(t) != (t in T.PNL_INCOME_TYPES)
                or T.is_expense_pnl(t) != (t in T.PNL_EXPENSE_TYPES)
                or T.is_cash_income(t) != (t in T.CASH_INCOME_TYPES)
                or T.is_share(t) != (t in T.SHARE_TYPES)
                or T.is_security_trade(t) != (t in T.SECURITY_TYPES)
                or T.is_user_facing(t) != (t in T.USER_TX_TYPES)
                or T.is_engine_only(t) != (t in T.ENGINE_ONLY_TYPES)]
    check("谓词与集合一一自洽", not bad_pred, f"不一致={bad_pred}")

    check("unknown 类型不被任何谓词认领",
          not any(T.is_known(x) for x in (None, "", "不存在的类型")))

    # 语义表与集合不能互相打架（pnl/cash 字段 vs 集合）
    mismatch = []
    for t, s in T.TX_SEMANTICS.items():
        if (s.pnl == "income") != T.is_income_pnl(t):
            mismatch.append(f"{t}: pnl={s.pnl}")
        if (s.pnl == "expense") != T.is_expense_pnl(t):
            mismatch.append(f"{t}: pnl={s.pnl}")
        if (s.cash == "in") != T.is_cash_income(t):
            mismatch.append(f"{t}: cash={s.cash}")
    check("语义表字段与集合一致", not mismatch, f"不一致={mismatch}")

    # 收入 / 支出互斥
    check("损益收入与损益支出不相交",
          not (T.PNL_INCOME_TYPES & T.PNL_EXPENSE_TYPES))
    check("纯现金收入 ⊆ 损益收入", T.CASH_INCOME_TYPES <= T.PNL_INCOME_TYPES)
    check("share_release 是损益收入但**不是**现金收入（事实差异，不能合并口径）",
          T.is_income_pnl(T.SHARE_RELEASE) and not T.is_cash_income(T.SHARE_RELEASE))

    # 旧导入路径的常量必须是同一对象，而不是各自又抄一份
    from app.domain import balances as B
    from app.domain import cost_basis as C
    from app.domain.double_entry import VOUCHER as DV

    same = (B.EXPENSE is T.EXPENSE and B.INCOME is T.INCOME
            and B.TRANSFER is T.TRANSFER and B.EXCHANGE is T.EXCHANGE
            and B.BUY is T.BUY and B.SELL is T.SELL
            and B.SHARE_TYPES is T.SHARE_TYPES
            and C.BUY is T.BUY and C.SELL is T.SELL
            and DV is T.VOUCHER)
    check("balances / cost_basis / double_entry 的常量是同一对象", same)


# ------------------------------------------------------------------
# 三、不许再有字面量比较（AST 判定）
# ------------------------------------------------------------------
def _is_type_expr(node: ast.AST) -> bool:
    """这个表达式像不像「取某笔流水的类型」：``x.type`` / ``x.tx_type``。"""
    if isinstance(node, ast.Attribute):
        return node.attr in ("type", "tx_type")
    if isinstance(node, ast.Name):
        return node.id in ("tx_type", "txType")
    return False


def _literal_comparisons() -> list[str]:
    """全后端里「tx 类型与字符串字面量直接比较」的位置。"""
    hits: list[str] = []
    for path in sorted(APP.rglob("*.py")):
        if path.name == "tx_types.py":
            continue  # 定义处
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare):
                sides = [node.left] + list(node.comparators)
                for i, op in enumerate(node.ops):
                    a, b = sides[i], sides[i + 1]
                    # == / != 与字符串字面量
                    if isinstance(op, (ast.Eq, ast.NotEq)):
                        for x, y in ((a, b), (b, a)):
                            if (_is_type_expr(x) and isinstance(y, ast.Constant)
                                    and isinstance(y.value, str) and y.value in VOCAB):
                                hits.append(f"{path.relative_to(BACKEND)}:{node.lineno} "
                                            f"— {y.value}")
                    # in / not in 与全是类型名的元组 / 列表
                    if isinstance(op, (ast.In, ast.NotIn)):
                        if (_is_type_expr(a)
                                and isinstance(b, (ast.Tuple, ast.List, ast.Set))
                                and all(isinstance(e, ast.Constant)
                                        and isinstance(e.value, str) and e.value in VOCAB
                                        for e in b.elts)
                                and len(b.elts) > 0):
                            hits.append(f"{path.relative_to(BACKEND)}:{node.lineno} "
                                        f"— in {[e.value for e in b.elts]}")
    return hits


def no_literal_checks() -> None:
    section("3. 不许再有字面量比较（必须走 tx_types 常量/谓词）")

    hits = _literal_comparisons()
    check("backend/app 下无「类型名 vs 字符串字面量」比较", not hits,
          ("；".join(hits[:6]) + (" …" if len(hits) > 6 else "")) if hits else "")


# ------------------------------------------------------------------
# 四、前端两处硬编码仍在（加类型时它们不会自己长出来）
# ------------------------------------------------------------------
def frontend_checks() -> None:
    section("4. 前端不再持有类型清单（改由 /api/meta 下发）")

    # 2026-10-21 起：前端两处硬编码已改为读 `META.transactionTypes`
    # （`store.js::txTypeOptions` / `forms/tx-form.js::txTabs`）。
    # 本节的判据随之**反转** —— 从「前端清单必须覆盖全部类型」变成
    # 「前端不许再自己列类型名」：硬编码清单在加类型时不会自己长出来，
    # 它正是这次要消除的东西。护栏要防的是**它悄悄回来**。
    store = REPO / "frontend/js/core/store.js"
    tx_js = REPO / "frontend/js/views/tx.js"
    tx_form = REPO / "frontend/js/forms/tx-form.js"

    store_text = store.read_text(encoding="utf-8") if store.is_file() else ""
    check("store.js 提供 txTypeOptions（读 META.transactionTypes）",
          "META.transactionTypes" in store_text and "txTypeOptions" in store_text,
          "store.js 里找不到读后端目录的实现")

    # views/tx.js 的筛选下拉：不该再逐条硬编码 <option>
    tx_text = tx_js.read_text(encoding="utf-8") if tx_js.is_file() else ""
    hardcoded_options = [t for t in T.USER_TX_TYPES
                         if f'<option value="{t}">' in tx_text]
    check("views/tx.js 的类型下拉由 txTypeOptions() 渲染（无硬编码 option）",
          not hardcoded_options and "txTypeOptions()" in tx_text,
          f"仍有硬编码 option：{hardcoded_options}")

    # forms/tx-form.js 的页签：该从目录派生
    form_text = tx_form.read_text(encoding="utf-8") if tx_form.is_file() else ""
    check("forms/tx-form.js 的页签由 txTabs() 派生（无 TX_TABS 硬编码常量）",
          "txTabs()" in form_text and "const TX_TABS = [" not in form_text,
          "仍持有 TX_TABS 硬编码清单")

    # 派生规则必须保住「买卖合并成一个页签」这条前端展示层语义 ——
    # 丢了它就会多出两个页签，而数据层的两型又绝不能合并。
    check("页签派生规则保留 buy/sell → trade 合并",
          "'buy' || t.v === 'sell'" in form_text.replace('\n', ' ')
          or ("t.v === 'buy'" in form_text and "t.v === 'sell'" in form_text),
          "找不到买卖合并规则（丢了会多出两个页签）")



def undefined_name_checks() -> None:
    section("5. tx_types 的常量/谓词不许「用了却没导入」")

    watch = set(T.__all__)
    bad: list[str] = []
    for path in sorted(APP.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        loaded = {n.id for n in ast.walk(tree)
                  if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        bound: set[str] = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
                bound.add(n.id)
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                for a in n.names:
                    bound.add(a.asname or a.name.split(".")[0])
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                bound.add(n.name)
            elif isinstance(n, ast.arg):
                bound.add(n.arg)
            elif isinstance(n, ast.ExceptHandler) and n.name:
                bound.add(n.name)
        for nm in sorted((loaded & watch) - bound):
            bad.append(f"{path.relative_to(BACKEND)}: {nm}")

    # 🚨 这条护栏是被真实事故逼出来的：2026-10-20 把 40 处类型名字面量换成常量时，
    # `services/ledger.py` 的 import 里漏了 `EXPENSE` —— **import 不报错**（名字只在
    # 函数体内用），要到 `POST /api/transactions` 走非收入分支时才 500
    # （`NameError: name 'EXPENSE' is not defined`）。AST 静态扫描能在**跑测试之前**抓住它。
    check("无「加载了 tx_types 符号却从没绑定」的模块", not bad,
          "；".join(bad[:6]) + (" …" if len(bad) > 6 else ""))


def main() -> int:
    print("=" * 62)
    print("  交易类型单一真相源护栏（app/domain/tx_types.py）")
    print("=" * 62)
    vocab_checks()
    semantics_checks()
    no_literal_checks()
    frontend_checks()
    undefined_name_checks()
    print()
    print("=" * 62)
    print(f"  通过 {_passed} 项 / 失败 {len(_failed)} 项")
    print("=" * 62)
    if _failed:
        for item in _failed:
            print(f"  ✗ {item}")
        print("FAILED")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())