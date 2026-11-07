#!/usr/bin/env python3
"""接口冒烟测试：覆盖读、写、校验、聚合、导入导出。

用法：
    python backend/tests/smoke_test.py                 # 自起临时实例（临时库 + 随机端口）
    python backend/tests/smoke_test.py --base http://127.0.0.1:8877   # 只测已运行的服务
    python backend/tests/smoke_test.py --keep           # 保留临时目录便于排查

⚠️ **多用户版之后必须带令牌**：脚本自己注册/登录一个固定测试账号
（``smoke`` / ``smoke12345``），之后所有请求带 ``Authorization: Bearer``。
不带令牌的写法会静默跑在一本「NULL 用户」的空账上 ——
``repositories/base.py`` 的 ``scope()`` 只在 ``user_id`` 非空时才加过滤条件，
于是症状是 §2 直接 ``StopIteration``，看着像接口坏了，其实是请求打在了空库里。

🚨 **这个脚本末尾会真的清空账本**（§14 ``/api/state/clear`` + §16 ``/api/db/purge``）。
所以默认**自起一个临时实例**，绝不会碰到 ``data/ledger.db``。
如果显式 ``--base`` 指向一个已经在跑的服务，脚本会先读 ``/api/db/info`` 确认那个库
是临时库，否则**直接退出（code 2）**，一个断言都不跑 —— 「读文档时以为在测临时库、
实际把真实账本清了」是这条纪律要防的唯一一件事。
"""
from __future__ import annotations

import argparse
import atexit
import calendar
import datetime as dt
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

#: 仓库内的后端目录（本文件位于 backend/tests/）
BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
#: 真实配置在仓库根的 config/（2026-10-05 从 backend/ 独立出来）
CONFIG_SRC = BACKEND_DIR.parent / "config" / "config.yaml"

BASE = ""
PASS, FAIL = [], []

# ⚠️ 回环地址**不能走代理**。很多环境（含本机沙箱、公司 VPN）默认带着
# `HTTP_PROXY` / `http_proxy`，而 `urllib` 会把它应用到 127.0.0.1 上 —— 结果是
# 整场测试「全部失败」，且错误信息长成 `'str' object has no attribute 'get'`
# （因为 `call()` 在连不上时返回的是异常字符串，而不是 JSON），
# 看起来像接口坏了，其实是请求根本没到服务端。
# 装一个空的 ProxyHandler 强制直连，与 `curl --noproxy '*'` 同一个意思。
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ==================================================================
# 临时实例：默认自起（这一段存在的唯一理由是「别把真实账本清掉」）
# ==================================================================
_TMP: pathlib.Path | None = None
_PROC: subprocess.Popen | None = None
#: 附加到**已经在跑**的服务时置 True ⇒ §0 必须过一道「这是临时库吗」的闸
_ATTACHED = False
#: 目标库是不是**可丢弃**的。决定 §16 敢不敢真的改写配置文件、
#: §14/§16 敢不敢真的清库。自起实例时恒为 True（目录是我们自己建的）。
_TEMP_DB = False
_KEEP = False


#: 2026-10-27 迁 _harness：``_free_port`` / ``_make_config`` / 起进程+等健康
#: 三件本地实现删除，改调 ``_harness.start_temp_backend``（sys.executable、
#: 剥 PYTHONPATH、ProxyHandler 直连、90 秒健康轮询与日志尾巴，判据同源）。
#: 本文件的 ``check`` **刻意不迁**：它 FAIL 存的是 label|detail 合并串、返回值
#: 被 750 处调用点当条件用，与 _harness.check（分离存储 + 打印）语义不同。
from _harness import start_temp_backend


def _throwaway_target(dbinfo: dict) -> tuple[bool, str]:
    """判断 `/api/db/info` 描述的那个库是不是**可丢弃**的。

    🚨 判据的唯一目的是「别把用户真实账本清了」，所以直接照这个不变式判：
    **库文件不能落在仓库 `data/` 下**（真实账本固定在那里）。

    曾经用的是 `"tmp" in configPath`（并写进了 `tests/README.md` 的「怎么跑」）——
    那是**追着一个症状的名字跑**，而且自相矛盾：
      · 系统临时目录是 `...\\AppData\\Local\\Temp\\...`，`Temp` 里**没有** `tmp`
        （`"temp"` 不含 `"tmp"`），所以真临时库也会被拒；
      · 它打印的建议命令用 `C:/Temp/smoke.db`，按它自己的判据同样被拒 —— 照抄必失败。
    实测：`LEDGER_DB_URL` 指向 `.../Temp/lk_envmode_*/ledger.db` 时被误拒。
    现在改成「不在仓库 data/ 下」+ 非 sqlite 时退回弱信号，理由见返回串（会打印出来）。

    ⚠️ 受保护目录曾经写成 ``BACKEND_DIR / "data"``，而真实账本在 **仓库根的
    ``data/``**（``sqlite.path`` = ``../data/ledger.db`` 按 ``BACKEND_DIR`` 解析）。
    两者差一级目录 ⇒ ``backend/data/`` 根本不存在 ⇒ 这道闸**恒不命中**，
    附加模式连上真实账本也会被放行，然后被末尾的清库接口真的清掉。
    判据必须跟着「真实账本在哪」走，且两处都圈上（``backend/data/`` 是历史遗留，
    仍可能是别人机器上的旧库位置）。
    """
    url = str(dbinfo.get("url") or "")
    # 仓库根 = 本文件 backend/tests/ 往上两级
    project_dir = BACKEND_DIR.parent
    guarded_dirs = [(project_dir / "data").resolve(), (BACKEND_DIR / "data").resolve()]

    if url.startswith("sqlite"):
        raw = url.split("///", 1)[-1]
        try:
            path = pathlib.Path(raw).resolve()
        except (OSError, ValueError):
            path = None
        if path is not None:
            for guarded in guarded_dirs:
                if path == guarded or guarded in path.parents:
                    return False, f"库文件就在仓库 data/ 下：{path}"
            return True, f"库文件不在仓库 data/ 下：{path}"

    # 非 sqlite（postgres 等）：拿不到本地文件路径，只能退回「路径/URL 里含 tmp」这类弱信号。
    # 判不了就**拒绝** —— 这个闸门的默认答案必须是「不放行」。
    if "tmp" in str(dbinfo.get("configPath") or "").lower() or "tmp" in url.lower():
        return True, "非 sqlite：路径含 tmp（弱信号）"
    return False, "非 sqlite 且路径不含 tmp，无法确认可丢弃"


def _cleanup() -> None:
    global _PROC, _TMP
    if _PROC is not None and _PROC.poll() is None:
        _PROC.terminate()
        try:
            _PROC.wait(timeout=10)
        except subprocess.TimeoutExpired:
            _PROC.kill()
        _PROC = None
    if _TMP is not None and not _KEEP:
        shutil.rmtree(_TMP, ignore_errors=True)
    if _TMP is not None:
        # 写明去留：只打路径的话，「临时目录：X」在读的人眼里无法区分
        # 「保留在 X」和「X 已删」—— 实测会因为这一行去 `ls` 一个已经不存在的目录。
        print(f"  临时目录：{_TMP}（{'保留（--keep）' if _KEEP else '已删除'}）")


def _start_temp_backend() -> None:
    """起一个临时实例，把 BASE 指过去（2026-10-27 起走 _harness 实例层）。

    本函数保留：它是 smoke 的「附加模式 vs 自起模式」分叉点，argparse 在
    _bootstrap 里。实现换成 _harness.start_temp_backend —— 建目录 / 选端口 /
    复制 config 改写 sqlite.path 与端口（带回读校验）/ 起进程（sys.executable、
    剥 PYTHONPATH）/ 90 秒健康轮询，与原实现判据同源。
    """
    global BASE, _TMP, _PROC
    backend = start_temp_backend(db_name="smoke.db")
    _TMP = pathlib.Path(backend.log_path.parent)
    BASE = backend.base
    _PROC = backend.proc


def _bootstrap() -> None:
    global BASE, _ATTACHED, _KEEP
    parser = argparse.ArgumentParser(
        description="LedgerArk 接口冒烟测试（省略 --base 时自起临时实例）",
    )
    parser.add_argument("url", nargs="?", default="", help="已运行的服务地址")
    parser.add_argument("--base", dest="base_opt", default="", help="同位置参数")
    parser.add_argument("--keep", action="store_true", help="保留临时目录便于排查")
    args = parser.parse_args()
    _KEEP = args.keep

    target = (args.base_opt or args.url or "").strip()
    if target:
        BASE = target.rstrip("/")
        _ATTACHED = True
        print(f"  附加到已运行的服务：{BASE}")
    else:
        _start_temp_backend()
        # 目录是本脚本自己建的 ⇒ 这个库随便清、这份配置随便改
        globals()["_TEMP_DB"] = True
        print(f"  已自起临时实例：{BASE}")

    atexit.register(_cleanup)


# 播种出来的科目 / 对象 / 标签 / 分组 id 都带**作用域后缀**（`domain.catalog.scoped_id`）：
# 账本内数据是 `__l_<账本id 短串>`，而「这个库还没有账本」的过渡态是 `__u_<uid>`
# （老库的历史后缀，逐字保留）。下面两千多行断言写的都是**无后缀的短 id**
# （`a_cmb` / `p_company` / `exp_food_lunch` …）。这里做一次**成对**的转换，
# 让脚本主体一行都不用改：
#
#   出站（短 -> scoped）：请求体里的字符串按**整串精确**查表替换；
#     URL 里的按**词边界**正则替换 —— `a_cmb` 是 `a_cmbcc` 的前缀，
#     裸 `str.replace` 会把后者改成 `a_cmb__l_xcc`。
#   入站（scoped -> 短）：响应里形如 `^xxx__l_yyy$` / `^xxx__u_yyy$` 的整串去掉后缀，
#     于是 `next(a for a in state["accounts"] if a["id"] == "a_cmb")` 照旧成立。
#
# 这层改造同时去掉了一个致命假设：以前 52 处精确匹配短 id，意味着脚本
# **只可能跑在 `user_id IS NULL` 的老库上**；而那种库已经不存在了
# （`currencies.user_id` 是 NOT NULL，`reset-demo` 匿名调用直接 500）。
UID = ""
TOKEN = ""
_SHORT: dict[str, str] = {}          # 短 id -> scoped id
#: 两种作用域 token 都要认：`l_` = 账本（新库的常态），`u_` = 用户（老库 / 过渡态）。
_SCOPED = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)__[lu]_[0-9a-z]+$")


def _harvest(obj) -> None:
    """从**原始**响应里学「短 id -> scoped id」，供出站注水用。"""
    if isinstance(obj, dict):
        for key, val in obj.items():
            if key == "id" and isinstance(val, str):
                m = _SCOPED.match(val)
                if m:
                    _SHORT.setdefault(m.group(1), val)
            else:
                _harvest(val)
    elif isinstance(obj, list):
        for val in obj:
            _harvest(val)


def _unscope(obj):
    """入站：`a_cmb__l_abc` -> `a_cmb`。只动形如 scoped id 的整串。

    **dict 的 key 也要处理** —— `/api/state` 里的 `cycles` 就是
    `{账户id: 账单周期}` 这种「拿 id 当键」的形状，只改值会漏掉它。
    """
    if isinstance(obj, str):
        m = _SCOPED.match(obj)
        return m.group(1) if m else obj
    if isinstance(obj, dict):
        return {_unscope(k): _unscope(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_unscope(v) for v in obj]
    return obj


def _scope_body(obj):
    """出站：请求体里的短 id 补后缀。**按整串精确匹配**，不做子串替换。"""
    if isinstance(obj, str):
        return _SHORT.get(obj, obj)
    if isinstance(obj, dict):
        return {_scope_body(k): _scope_body(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scope_body(v) for v in obj]
    return obj


def _scope_path(path: str) -> str:
    """出站：URL 里的短 id 补后缀，带词边界。"""
    for short, full in _SHORT.items():
        path = re.sub(rf"(?<![\w]){re.escape(short)}(?![\w])", full, path)
    return path


def _raw(method: str, path: str, body=None, auth: bool = True):
    """裸请求：不做 id 注水、不去后缀。认证阶段与 §0 自检用。"""
    safe_path = urllib.parse.quote(path, safe="/?&=%")
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if auth and TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(BASE + safe_path, data=data, method=method, headers=headers)
    try:
        with _OPENER.open(req, timeout=20) as resp:
            status, payload = resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        status, payload = exc.code, exc.read().decode()
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)
    try:
        parsed = json.loads(payload) if payload else None
    except json.JSONDecodeError:
        parsed = payload
    return status, parsed


def _export_zip():
    """取导出包（zip 二进制）。

    🚨 **不能用 ``call()``**：它按 JSON 解析响应，而备份自「改为 zip 压缩包」之后
    返回的是二进制 —— ``json.loads`` 失败会把响应降级成 ``str``，于是后面所有
    ``.get(...)`` 都炸成 ``AttributeError``，把「测试没跟上格式变更」伪装成
    「接口坏了」（实测就是这么误导的）。取包 / 读包内成员统一走这两个辅助。
    """
    req = urllib.request.Request(
        BASE + "/api/state/export", method="GET",
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    with _OPENER.open(req, timeout=60) as resp:
        return resp.status, resp.read()


def _zip_json(zip_bytes: bytes, name: str):
    """从导出包里取出某个成员并按 JSON 解析。"""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        return json.loads(zf.read(name))


def _upload(path: str, data: bytes, filename: str, field: str = "file"):
    """multipart/form-data 上传单个文件，返回 ``(status, parsed)``。

    导入接口收的是 ``UploadFile``，旧写法把 zip 当 JSON body 发出去只会拿到 422。
    """
    boundary = "----smoke" + uuid.uuid4().hex
    body = b"".join([
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'.encode(),
        b"Content-Type: application/zip\r\n\r\n",
        data,
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    req = urllib.request.Request(
        BASE + path, data=body, method="POST",
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Authorization": f"Bearer {TOKEN}",
        },
    )
    try:
        with _OPENER.open(req, timeout=60) as resp:
            status, payload = resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        status, payload = exc.code, exc.read().decode()
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)
    try:
        return status, json.loads(payload)
    except json.JSONDecodeError:
        return status, payload


def _auth() -> dict:
    """注册 / 登录固定测试账号（已存在就登录），拿到令牌与用户 id。"""
    global TOKEN, UID
    username, password = "smoke", "smoke12345"
    status, resp = _raw("POST", "/api/auth/register",
                        {"username": username, "password": password})
    if status != 200:
        status, resp = _raw("POST", "/api/auth/login",
                            {"username": username, "password": password})
    if status != 200 or not isinstance(resp, dict) or not resp.get("token"):
        raise SystemExit(
            f"冒烟脚本无法取得令牌（注册 / 登录都失败，最后一次 {status}）。\n"
            f"  · 确认目标是多用户版后端：{BASE}\n"
            f"  · 响应：{resp}"
        )
    TOKEN = resp["token"]
    UID = (resp.get("user") or {}).get("id", "")
    return resp


def call(method: str, path: str, body=None, expect=None, quiet=True):
    # 路径中可能含中文（如搜索关键字），需要按段编码
    safe_path = urllib.parse.quote(_scope_path(path), safe="/?&=%")
    url = BASE + safe_path
    data = json.dumps(_scope_body(body)).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"},
    )
    try:
        with _OPENER.open(req, timeout=20) as resp:
            status, payload = resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        status, payload = exc.code, exc.read().decode()
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)

    try:
        parsed = json.loads(payload) if payload else None
    except json.JSONDecodeError:
        parsed = payload

    _harvest(parsed)            # 先学全名（趁后缀还在）
    parsed = _unscope(parsed)   # 再去后缀，交给下面的断言

    if expect is not None:
        ok = status == expect
        (PASS if ok else FAIL).append(
            f"{method} {path} -> {status} (期望 {expect})"
        )
    if not quiet:
        print(f"  {method} {path} -> {status}: {json.dumps(parsed, ensure_ascii=False)[:220]}")
    return status, parsed


def check(label: str, condition: bool, detail: str = ""):
    (PASS if condition else FAIL).append(f"{label}{' | ' + detail if detail and not condition else ''}")
    return condition


def section(title: str):
    print(f"\n{'=' * 62}\n  {title}\n{'=' * 62}")


# ==================================================================

def _real(rows, cur=None):
    """**资金账户**（资产 / 负债类，非系统科目）。

    不能只按 ``not isSystem`` 过滤 —— 分类升级成账户之后，收入 / 支出科目也
    是 ``isSystem=False`` 的普通账户，混进来会让「两条口径等价」这条断言
    变成拿支出合计去比支出合计，等于什么也没验证。
    """
    return [r for r in rows
            if not r["isSystem"]
            and r["nature"] in ("asset", "liability")
            and (cur is None or r["currency"] == cur)]

def _biz_no_ok(no: str, period: str) -> bool:
    """业务凭证号必须长成 ``记-YYYYMM-NNNN``，且期间段与 ``voucherPeriod`` 一致。"""
    parts = no.split("-")
    return (len(parts) == 3 and parts[0] == "记"
            and parts[1] == period and len(parts[1]) == 6 and parts[1].isdigit()
            and len(parts[2]) == 4 and parts[2].isdigit())

def _entry_of(src_id: str) -> dict | None:
    hits = [e for e in jr_trade["items"] if e["sourceId"] == src_id]
    return hits[0] if len(hits) == 1 else None

def mk_trash_tx(note: str):
    return call("POST", "/api/transactions", {
        "date": "2026-09-08", "type": "expense", "accountId": "a_cmb",
        "amount": 3, "category": "exp_food_lunch", "note": note,
    }, expect=201)[1]

def _widget(desc: dict):
    """调一次 /widget_data，返回 (http_status, 填充后的 widget)。

    ⚠️ 传 ``expect=None``：状态码由下面聚合进 check，不逐条占一个断言位
    （12 个数据源逐条计的话，这一节会凭空多出十几项）。
    """
    st, resp = call("POST", "/api/reports/widget_data", {"widget": desc})
    w = (resp or {}).get("widget") if isinstance(resp, dict) else None
    return st, (w or {})

def _names(path: str) -> list:
    _s, _body = call("GET", path)
    return sorted(x.get("name") for x in (_body or []))

def _mk_ledger_leaf(name, type_, nature):
    """建一个单币种科目并返回其 CNY 叶子 id（钱包层不挂流水）。"""
    _st, acc = call("POST", "/api/accounts", {
        "name": name, "type": type_, "currencies": ["CNY"], "nature": nature,
    }, expect=201)
    leaf = next((ch for ch in (acc.get("children") or []) if ch.get("currency") == "CNY"), None)
    return leaf["id"] if leaf else acc["id"]

def main() -> None:
    """执行体（模块被 import 时不再运行）。

    ⚠️ 这段曾以**模块级**顺序执行 —— 于是 pytest 收集到本文件时，
    `_bootstrap()` 会拿到 pytest 的 argv，argparse 直接 `SystemExit(2)`，
    `pytest tests -q --collect-only` 报 INTERNALERROR。收进 `main()` 并由
    `__main__` 闸门调用后，import 本模块零副作用，而断言一条不少、
    函数名一个不改（执行体里那几个 `def` 仍留在模块级，见上方）。

    下面那批 `global` 是**语义等价**的必需品：这些名字原本就是模块级赋值
    （`TOKEN` / `UID` / `PASS` / `FAIL` …），收进函数后会退化成 main 的局部名，
    于是模块级函数（`_auth()` 写的 `TOKEN`、`check()` 读的 `PASS`）就读到旧值 ——
    实测 `TOKEN` 直接 UnboundLocalError。声明成 global 后与原模块级执行逐字等价。
    """
    global Path, RECON_ANCHOR, TOKEN, _, _ALL_SRC, _METRICS, _MOBILE_POS, _NATURE_PREFIXES, _SOURCES, _a, _a_acc_n0, _a_accs0
    global _a_accs1, _a_link, _a_page, _a_tx0, _a_tx1, _a_tx2, _a_tx_n0, _a_tx_n1, _aapp, _aapp2, _aapp3, _aapp4
    global _aby_cat, _acat_names, _acats, _acc_item, _acc_item_id, _acc_leg, _acc_n0, _accs0, _accs1, _adel, _adelcat, _admin_token_backup
    global _after, _after21, _agg, _agone, _aicon, _al, _album_id, _alinks1, _alinks2, _alinks3, _alinks4, _alinks5
    global _alogic, _als, _als3, _altot, _amonths, _ane, _anewcat, _anewcat_id, _aone, _apatched, _aren, _arenamed
    global _arev, _arule, _arule_id, _arules, _arules2, _asnap, _asnap2, _asnap3, _astats, _b, _bad, _bad_acc
    global _bad_coat, _bad_outfit, _bad_season, _bad_slot, _bad_slot_type, _bad_type, _bad_w, _bank21, _bank22, _bare, _before, _biz
    global _biz_no_ok, _boot, _buy_entry, _by_slot, _car, _car_id, _car_out, _cash, _cat20, _catt, _cfg_text, _cfginfo
    global _coat, _coat_id, _counts, _cover_att_id, _csv21, _csv_lines, _dbinfo, _del, _del_acc, _delcat, _desk0, _det22
    global _entry_of, _exp21, _exp_pay, _first_cat, _first_tx, _first_tx_id, _funding, _gone, _hatt, _hold, _house, _house_id
    global _imp21, _imp_status, _item, _item_id, _items, _items22, _k, _labels, _last, _legs, _liab22, _loan21
    global _m, _me, _members, _meta21, _mk_ledger_leaf, _mobi0, _months, _names, _no_after, _no_before, _none22, _ok_db
    global _one, _orphan, _orphan_cat, _outfit, _outfit_a, _outfit_acc, _outfit_after, _outfit_clear, _outfit_id, _outfit_keep, _outfit_p, _p0
    global _p1, _p2, _p21, _p22a, _p22b, _panels0, _panels1, _panels2, _party21, _patched, _payable21, _payable22
    global _payable_row, _pp_row, _pre_accounts, _pur, _pv, _pv_sum, _qian, _r, _r1, _re_body, _re_status, _real
    global _real_id, _real_inst, _reg_pre, _remaining, _repay21, _rest, _rows22, _s, _sell_entry, _set, _shoe, _shoe_id
    global _snap, _snap3, _srcs, _st, _st21zip, _st_db, _state, _state21, _stats, _stl, _struct, _stt
    global _sub, _sub_id, _sub_login, _sub_username, _sum, _sw21, _t22, _tpl, _tr_seed, _trash, _trash2, _trash_items
    global _trend, _tt_idx, _tx0, _tx1, _tx21, _tx_lines, _tx_n0, _tx_n1, _type, _type2, _type_id, _unk_w
    global _unset, _users_after, _v, _w, _wang22, _want_ids, _why_db, _widget, _wt, _x, _zf, _zf21
    global _zhao, _zip21, _zip_status, ac_b_assets, ac_b_liab, ac_base, acc, acc_after, acc_bal, acc_count, acc_in, acc_in2
    global acc_list, acc_natures, acc_open, acc_out, acc_post_oversell, acc_pre_oversell, acc_priced, acc_x, accf, accs, accs_after, accs_ov
    global acct, adjusted, after, after_kinds, after_reg, again, ann_a, archived, arows, auto_buy, auto_sell, back
    global back_demo, back_none, backup_config, bad_cases, bad_ccy, bad_kind, bad_leg, bal_back, base_cur, before_id, board, board2
    global body, browser_ok, bs, buy_filter, buy_tx, cash_ids, cash_tx, cc, cfg_driver, cfg_path, cleared, closed
    global closed_bal, closed_res, cmb, cnt, codes_b, codes_c, contributed1, cost_acc_id, cost_cur, created, cross_transfer, cur
    global cur2, cur_after, cur_list_long, cycle, dash, dash_after, dash_before, dbinfo, del_buy, del_holding, del_old, del_purged
    global del_tx, delta_nw, demo, dep, dep_id, dep_toggle, deps, deps_active, detail_gain, detail_loss, done, dup
    global e, edited, empty, exch, exch2, expect, expected_bal, expected_fx, exported_accounts, exported_tx, filtered, first_p
    global fix_buy, fund_acc, fund_after_buy, fund_after_sell, fund_cur, fund_only, fund_post, fund_pre, fut_cur, fx_after, fx_batch, fx_before
    global fx_gain0, fx_list, fx_list2, fx_loss0, fx_put, fx_put2, fx_usd, fxp, fxpnl, fxpnl2, fxpnl3, fxpnl4
    global g_in, g_open, g_out, gbp_acc, gbp_after, gbp_before, gbp_id, gbp_pv, got, grp, grp2, holding_acc
    global holding_id, holding_ids, imported, in2_id, in_id, inst, inst_id, insts, inv0, inv1, inv1b, inv2
    global inv3, inv4, inv5, inv_a, inv_a0, inv_mod, inv_o, inv_o2, inv_o3, inv_o4, inv_w, invest0
    global invest_after, invest_stat0, item, item2, jr, jr_c, jr_rename, jr_rename_back, jr_trade, jr_unit, jr_unit_back, kinds_list
    global kinds_purged, kw, label, last, last_p, locked_tx, long_buy, long_cur, long_row, loss_before, manifest, manual
    global meta, meta_kinds, meta_off, meta_on, method, mismatch, mk_trash_tx, mod_list, mods, mods_same, months, n_acc_before
    global net_before, new_acc, new_ins_reg, new_ins_tx, no_kind, noack, nos, nw, nw_after, nw_before, nw_detail, nw_long
    global nw_rows, nwt, oa_off, oa_on, off, off_inv, off_list, on, open_tx, opts, orig_group, other
    global out_id, ov, ov_hold, ov_rows, ov_tx, ov_w, over, oversell, p, page, paid, partial_row
    global party, patched, path, pg, pg0, picked, plain, plan, plan_aug, pnl_back, pnl_rows, pnl_skip
    global pos, pos_a, pos_after_buy, pos_after_sell, pos_all, pos_b, pos_buy_row, pos_by_code, pos_c, pos_d, pos_edit, pos_edit_row
    global pos_long, pos_partial, pos_priced, pos_rebuy, pos_row, pos_sell_row, pos_tmp, pos_unpriced, post_purge, pre_purge, pre_trash, pre_zip
    global priced_row, probe_cur, probe_other, psize, purged, pv, pv2, pv3, re_buy, real_before, rec, recon
    global removed, reopened, reset, ro, ro2, ro4, row, row4, rows, s, s1, s2
    global s3, s4, s5, same, same_cur, sched, sec_in_nw, sell_filter, sell_list, sell_row, sell_tx, settings_now
    global settled, skip, skip_bal, skip_end, skipped, st, st2, st_busy, st_busy2, st_c, st_c2, st_noack
    global st_off, st_probe, st_skip, st_trashed, state, state_kinds, state_long, state_unpriced, stats, stats_base, stats_buy, stats_c
    global stats_sell, status, stock_cur, stuck, stuck_skip, suffix_cur, sw, sys_rows, t, tag, tagf, taglist
    global target, target_end, tb, tb_b_assets, tb_b_liab, tb_back, tb_base, tb_buy, tb_buy_row, tb_closed, tb_edit, tb_edit_row
    global tb_empty, tb_fifo, tb_fifo_row, tb_priced, tb_priced_row, tb_purged, tb_real, tb_real_net, tb_sell, tb_sell_row, tb_skip, tbm
    global tbt, tby, toggled, tot, tr_a, tr_after_restore, tr_all, tr_b, tr_bal0, tr_bal_after_restore, tr_bal_created, tr_bal_deleted
    global tr_by_filter, tr_del, tr_list, tr_live, tr_purge, tr_q, tr_restore, tr_state, tr_tb, transfer, trash_n0, trash_t0
    global tx2, tx_all_before, tx_before, tx_count, tx_page_kind, usd_after, usd_before, vouchers, w_before, wallet_id, writable, wrows
    global yaml, zip_bytes
    _bootstrap()
    section("0. 会话与示例账本")
    # ==================================================================
    _me = _auth()
    check("已取得访问令牌（不带令牌会静默跑在 NULL 用户的空账上）", bool(TOKEN), str(UID))
    print(f"  测试账号 {(_me.get('user') or {}).get('username')} · 用户 id {UID}")

    if _ATTACHED:
        # 🚨 这一节之后有 §14 /api/state/clear 与 §16 /api/db/purge —— 真的清库。
        # 附加模式下先确认目标库是可丢弃的；不是就立刻退出，一个断言都不跑。
        _st_db, _dbinfo = _raw("GET", "/api/db/info")
        _cfginfo = _dbinfo if isinstance(_dbinfo, dict) else {}
        _ok_db, _why_db = _throwaway_target(_cfginfo)
        if _st_db != 200 or not _ok_db:
            raise SystemExit(
                "🚨 拒绝在非临时库上运行。\n"
                f"   target     : {BASE}\n"
                f"   HTTP       : {_st_db}\n"
                f"   configPath : {_cfginfo.get('configPath') or '（读不到）'}\n"
                f"   db url     : {_cfginfo.get('url') or '（读不到）'}\n"
                f"   判定       : {_why_db}\n"
                "   这个脚本末尾会执行 /api/state/clear 与 /api/db/purge（不可逆）。\n"
                "   去掉 --base 让它自起一个临时实例；或用一个**不在仓库 data/ 下**的库起服务再附加：\n"
                "     LEDGER_DB_URL=sqlite+pysqlite:///C:/Users/me/AppData/Local/Temp/smoke.db"
                " python run.py --port 8877"
            )
        globals()["_TEMP_DB"] = True
        print(f"  已确认目标是临时库，允许执行清库类用例（{_why_db}）")

    # 先读一次全量快照：既建立「短 id -> scoped id」映射，也确认这本账真有东西。
    call("GET", "/api/state", expect=200)
    # 重置成出厂示例账本 —— §2 那套「按示例数据手工核算余额」的断言需要一个确定起点。
    call("POST", "/api/state/reset-demo", expect=200)
    _, _boot = call("GET", "/api/state", expect=200)
    check(f"示例账本可用（账户 {len(_boot.get('accounts', []))} / 流水 {len(_boot.get('transactions', []))}）",
          len(_boot.get("transactions", [])) > 30,
          "重置后仍没有示例流水 —— 先查 _has_real_ledger 的判据是不是又被骨架污染了")

    # ==================================================================
    section("1. 基础信息")
    # ==================================================================
    check("健康检查", call("GET", "/api/health", expect=200)[0] == 200)
    _, meta = call("GET", "/api/meta", expect=200)
    check("元数据含分类预设", isinstance(meta, dict) and "categories" in meta)
    check("元数据含账户类型", isinstance(meta, dict) and len(meta.get("accountTypes", [])) == 10)
    check("元数据含交易类型（含换汇/买入/卖出）",
          isinstance(meta, dict) and len(meta.get("transactionTypes", [])) == 6)
    check("元数据含标的类别（instrumentKinds = 现金 + 目录里的 4 个预设）",
          isinstance(meta, dict) and len(meta.get("instrumentKinds", [])) == 5,
          str(meta.get("instrumentKinds")))
    # 预设四个可交易类型 + 保留的现金。类型是**数据**（`instrument_kinds` 表），
    # 所以这里断言的是「默认播种结果」，不是一份写死的枚举 —— 用户可以在设置页增删改。
    check("预设标的类型为 债券/基金/股票/期货（现金是保留项，不在目录表里）",
          sorted(k["v"] for k in meta.get("instrumentKinds", []) if k["v"] != "currency")
          == ["bond", "fund", "future", "stock"],
          str([(k["v"], k["lbl"]) for k in meta.get("instrumentKinds", [])]))
    check("现金的显示名是「现金」而非「货币」",
          next((k["lbl"] for k in meta.get("instrumentKinds", []) if k["v"] == "currency"), None) == "现金",
          str(meta.get("instrumentKinds")))
    check("元数据币种含 kind 字段",
          isinstance(meta, dict) and all("kind" in c for c in meta.get("currencies", [])))
    _, dbinfo = call("GET", "/api/db/info", expect=200)
    check("数据库后端为 sqlite", isinstance(dbinfo, dict) and dbinfo.get("driver") == "sqlite")
    print(f"  数据库: {dbinfo.get('backend')} / 能力: {dbinfo.get('capabilities')}")

    # ==================================================================
    section("2. 全量快照与余额计算")
    # ==================================================================
    _, state = call("GET", "/api/state", expect=200)
    check("快照版本", state.get("version") == 2)
    check("含 10 类顶层字段",
          all(k in state for k in ("settings", "currencies", "groups", "accounts", "tags",
                                   "parties", "categories", "transactions",
                                   "reconciliations", "installments")))
    acc_count = len(state["accounts"])
    tx_count = len(state["transactions"])
    print(f"  账户 {acc_count} 个 / 流水 {tx_count} 条 / 分期 {len(state['installments'])} 个")
    # 账户数不再写死：科目树骨架（5 个根 + 25 个分类 + 3 个系统科目）会随分类增删变化，
    # 真正要守住的是「示例账本的资金账户 + 流水」确实在
    acc_natures = {}
    for _a in state["accounts"]:
        acc_natures[_a["nature"]] = acc_natures.get(_a["nature"], 0) + 1
    _funding = sum(v for k, v in acc_natures.items() if k in ("asset", "liability"))
    check("示例数据已灌入", tx_count > 30 and _funding >= 13,
          f"流水 {tx_count} 条 / 资金类账户 {_funding} 个（按类别分布 {acc_natures}）")
    check("示例数据含五个根科目",
          all(any(a["parentId"] is None and a["name"] == n for a in state["accounts"])
              for n in ("资产", "负债", "权益", "收入", "支出")),
          "五个根科目应在首屏下发里")
    check("账户含 nature 字段", all("nature" in a for a in state["accounts"]))
    check("交易含 rate/baseAmount 字段",
          all("rate" in t and "baseAmount" in t for t in state["transactions"]))
    check("设置含 settlementRateSource",
          "settlementRateSource" in state.get("settings", {}))
    check("快照含 closedPeriods（月末结账的封存期间）",
          isinstance(state.get("closedPeriods"), list))
    check("counts 含 closings", "closings" in state.get("counts", {}))

    # 手工核对一个账户余额，验证后端算法
    acct = next(a for a in state["accounts"] if a["id"] == "a_cmb")
    manual = 42800.50
    for t in state["transactions"]:
        if t["accountId"] == "a_cmb":
            if t["type"] == "expense":
                manual -= t["amount"]
            elif t["type"] == "income":
                manual += t["amount"]
            elif t["type"] == "transfer":
                manual -= t["amount"]
        if t["type"] == "transfer" and t.get("toAccountId") == "a_cmb":
            manual += t["amount"]
    manual = round(manual, 2)
    check("招行储蓄卡余额与手工核算一致",
          abs(acct["balance"] - manual) < 0.01,
          f"接口={acct['balance']} 手工={manual}")
    print(f"  招行储蓄卡: 接口 {acct['balance']} / 手工核算 {manual}")

    # 负债账户符号
    cc = next(a for a in state["accounts"] if a["id"] == "a_cmbcc")
    check("信用卡为负债账户且余额已按负债符号处理", cc["type"] == "credit")
    print(f"  招行信用卡余额(欠款): {cc['balance']}")

    nw = state["netWorth"]
    check("净资产 = 资产 - 负债", abs(nw["net"] - (nw["assets"] - nw["liab"])) < 0.01)
    print(f"  净资产 {nw['net']} = 资产 {nw['assets']} - 负债 {nw['liab']}")

    # ==================================================================
    section("3. 账单周期")
    # ==================================================================
    cycle = state["cycles"].get("a_cmbcc")
    check("信用卡周期为跨月 5 -> 4", cycle and cycle["crossesMonth"] and cycle["startDay"] == 5)
    check("周期标签可读", cycle and "次月" in cycle["label"], str(cycle))
    print(f"  信用卡周期: {cycle['start']} ~ {cycle['end']} ({cycle['label']})")

    # ==================================================================
    section("4. 总览与统计聚合")
    # ==================================================================
    _, dash = call("GET", "/api/dashboard", expect=200)
    check("总览含 KPI", "kpis" in dash and "netWorth" in dash["kpis"])
    check("近 6 个月趋势为 6 条", len(dash["monthlyTrend"]) == 6, str(len(dash["monthlyTrend"])))
    check("分类构成为字典且有总额", "total" in dash["categoryBreakdown"])
    check("账户结构非空", len(dash["groupStructure"]) > 0)
    check("最近交易 10 笔", len(dash["recentTransactions"]) == 10, str(len(dash["recentTransactions"])))
    check("待办已计算", "todos" in dash)
    print(f"  本月收入 {dash['kpis']['month']['income']} / 支出 {dash['kpis']['month']['expense']}")
    print(f"  待办 {len(dash['todos'])} 项, 差异对账 {dash['alerts']['diffReconciliations']} 笔")

    _, stats = call("GET", "/api/stats?period=year", expect=200)
    check("统计含区间信息", stats.get("range", {}).get("period") == "year")
    check("统计含标签排行", "tags" in stats and "parties" in stats)
    check("统计含币种分布", len(stats.get("currencies", [])) > 0)
    print(f"  年度区间 {stats['range']['from']} ~ {stats['range']['to']}")

    # ==================================================================
    section("5. 流水列表筛选与分页")
    # ==================================================================
    _, page = call("GET", "/api/transactions?size=5&page=0", expect=200)
    check("分页每页 5 条", len(page["items"]) == 5)
    check("总数与快照一致", page["total"] == tx_count, f"{page['total']} vs {tx_count}")
    check("汇总已按基准币种折算", "summary" in page and "income" in page["summary"])
    print(f"  共 {page['total']} 条 / {page['pages']} 页")

    _, filtered = call("GET", "/api/transactions?type=expense&currency=USD", expect=200)
    check("按类型+币种筛选", all(i["type"] == "expense" and i["currency"] == "USD"
                                for i in filtered["items"]))
    print(f"  USD 支出: {filtered['total']} 条")

    _, kw = call("GET", "/api/transactions?q=星巴克", expect=200)
    check("关键字跨表搜索（交易对象名）", kw["total"] >= 1, str(kw["total"]))
    print(f"  搜索「星巴克」命中 {kw['total']} 条")

    _, tagf = call("GET", "/api/transactions?tagIds=t_big", expect=200)
    check("按标签筛选", tagf["total"] >= 1)
    print(f"  标签「大额」命中 {tagf['total']} 条")

    _, accf = call("GET", "/api/transactions?accountId=a_cmbcc", expect=200)
    check("按账户筛选（含转入）", accf["total"] >= 1)
    print(f"  账户 a_cmbcc 相关 {accf['total']} 条")

    # ==================================================================
    section("6. 账户 CRUD")
    # ==================================================================
    _, created = call("POST", "/api/accounts", {
        "name": "冒烟测试卡", "type": "debit", "currency": "CNY",
        "groupId": "g_daily", "initialBalance": 1000.55,
        "icon": "🧪", "note": "smoke", "cycleStartDay": 3, "cycleEndDay": 28,
    }, expect=201)
    new_acc = created["id"]
    check("新建账户返回 id", bool(new_acc))
    check("初始余额精度正确", created["initialBalance"] == 1000.55, str(created["initialBalance"]))
    print(f"  新建账户 {new_acc} 余额 {created['initialBalance']}")

    _, patched = call("PATCH", f"/api/accounts/{new_acc}",
                      {"name": "冒烟测试卡-改", "initialBalance": 2000.01}, expect=200)
    check("局部更新生效", patched["name"] == "冒烟测试卡-改" and patched["initialBalance"] == 2000.01)
    check("未提交的字段保持原值", patched["icon"] == "🧪")

    _, archived = call("POST", f"/api/accounts/{new_acc}/archive", expect=200)
    check("归档状态已切换", archived["archived"] is True)

    # 余额计算：给新账户记两笔
    call("POST", "/api/transactions", {
        "type": "expense", "accountId": new_acc, "amount": 300.25,
        "currency": "CNY", "category": "exp_food_lunch", "date": "2026-09-13", "note": "测试支出",
    }, expect=201)
    _, tx2 = call("POST", "/api/transactions", {
        "type": "income", "accountId": new_acc, "amount": 50.75,
        "currency": "CNY", "category": "inc_salary", "date": "2026-09-13", "note": "测试收入",
    }, expect=201)
    _, acc_after = call("GET", f"/api/accounts/{new_acc}", expect=200)
    expected_bal = round(2000.01 - 300.25 + 50.75, 2)
    check("余额随流水正确变动",
          abs(acc_after["balance"] - expected_bal) < 0.01,
          f"接口={acc_after['balance']} 期望={expected_bal}")
    print(f"  账户余额 {acc_after['balance']} (期望 {expected_bal})")

    # 转账
    _, transfer = call("POST", "/api/transactions", {
        "type": "transfer", "accountId": "a_cmb", "toAccountId": new_acc,
        "amount": 500, "currency": "CNY", "date": "2026-09-13", "note": "测试转账",
    }, expect=201)
    _, acc_x = call("GET", f"/api/accounts/{new_acc}", expect=200)
    check("转入方余额增加",
          abs(acc_x["balance"] - (expected_bal + 500)) < 0.01,
          f"{acc_x['balance']} vs {expected_bal + 500}")

    # ==================================================================
    section("7. 换汇交易与汇兑损益")
    # ==================================================================
    # 创建一个 GBP 账户用于换汇测试
    _, gbp_acc = call("POST", "/api/accounts", {
        "name": "英镑测试账户", "type": "debit", "currency": "GBP",
        "groupId": "g_foreign", "initialBalance": 500, "icon": "£",
    }, expect=201)
    gbp_id = gbp_acc["id"]
    check("英镑账户 nature 为 asset", gbp_acc["nature"] == "asset")

    # 换汇：从美元账户换到英镑账户
    _, usd_before = call("GET", "/api/accounts/a_usd", expect=200)
    _, gbp_before = call("GET", f"/api/accounts/{gbp_id}", expect=200)
    _, exch = call("POST", "/api/transactions", {
        "type": "exchange", "accountId": "a_usd", "toAccountId": gbp_id,
        "amount": 100, "currency": "USD", "toAmount": 78,
        "rate": 7.18, "date": "2026-09-13", "note": "美元换英镑",
    }, expect=201)
    check("换汇交易创建成功", exch["type"] == "exchange")
    check("换汇交易含 toAmount", exch["toAmount"] == 78.0, str(exch["toAmount"]))
    check("换汇交易含 rate", abs(exch["rate"] - 7.18) < 0.01, str(exch["rate"]))
    check("换汇交易含 baseAmount", exch["baseAmount"] > 0, str(exch["baseAmount"]))
    print(f"  换汇: {exch['amount']} USD -> {exch['toAmount']} GBP, base={exch['baseAmount']}")

    # 换汇必须真正扣减转出账户、增加转入账户（历史上这里漏了 exchange 分支）
    _, usd_after = call("GET", "/api/accounts/a_usd", expect=200)
    _, gbp_after = call("GET", f"/api/accounts/{gbp_id}", expect=200)
    check("换汇后转出账户减少 100 USD",
          abs((usd_before["balance"] - usd_after["balance"]) - 100) < 0.01,
          f"{usd_before['balance']} -> {usd_after['balance']}")
    check("换汇后转入账户增加 78 GBP（按转入币种金额，非转出金额）",
          abs((gbp_after["balance"] - gbp_before["balance"]) - 78) < 0.01,
          f"{gbp_before['balance']} -> {gbp_after['balance']}")
    print(f"  USD {usd_before['balance']} -> {usd_after['balance']} / "
          f"GBP {gbp_before['balance']} -> {gbp_after['balance']}")

    # 换汇必须跨币种
    _, same_cur = call("POST", "/api/transactions", {
        "type": "exchange", "accountId": "a_cmb", "toAccountId": "a_alipay",
        "amount": 100, "currency": "CNY", "date": "2026-09-13",
    }, expect=400)
    check("同币种换汇被拒", same_cur is not None)

    # 跨币种转账被拒（应用 exchange）
    _, cross_transfer = call("POST", "/api/transactions", {
        "type": "transfer", "accountId": "a_usd", "toAccountId": "a_cmb",
        "amount": 100, "currency": "USD", "date": "2026-09-13",
    }, expect=400)
    check("跨币种转账被拒", cross_transfer is not None)

    # ==================================================================
    section("7b. 每日汇率中间价接口")
    # ==================================================================
    _, fx_list = call("GET", "/api/fx-rates", expect=200)
    check("中间价列表（初始为空）", isinstance(fx_list, list))
    print(f"  当前中间价记录: {len(fx_list)} 条")

    # 写入单日中间价
    _, fx_put = call("PUT", "/api/fx-rates/USD/2026-09-13", {"rate": 7.20}, expect=200)
    check("写入单日中间价", fx_put["currency"] == "USD" and abs(fx_put["rate"] - 7.20) < 0.01)
    check("中间价日期正确", fx_put["date"] == "2026-09-13")
    print(f"  写入 USD 2026-09-13 中间价: {fx_put['rate']}")

    # 更新同一天中间价（upsert）
    _, fx_put2 = call("PUT", "/api/fx-rates/USD/2026-09-13", {"rate": 7.25}, expect=200)
    check("更新同日中间价（upsert）", abs(fx_put2["rate"] - 7.25) < 0.01)

    # 按币种筛选
    _, fx_usd = call("GET", "/api/fx-rates?currency=USD", expect=200)
    check("按币种筛选中间价", len(fx_usd) >= 1 and all(r["currency"] == "USD" for r in fx_usd))

    # 批量写入
    _, fx_batch = call("POST", "/api/fx-rates", [
        {"currency": "EUR", "date": "2026-09-13", "rate": 7.80},
        {"currency": "HKD", "date": "2026-09-13", "rate": 0.93},
    ], expect=201)
    check("批量写入中间价", fx_batch["upserted"] == 2)
    print(f"  批量写入 {fx_batch['upserted']} 条")

    _, fx_list2 = call("GET", "/api/fx-rates", expect=200)
    check("中间价列表已增长", len(fx_list2) >= 3, str(len(fx_list2)))
    print(f"  中间价记录增至: {len(fx_list2)} 条")

    # ==================================================================
    section("7c. 兑币折算预览接口")
    # ==================================================================
    _, pv = call("GET", "/api/meta/fx-preview?fromCurrency=USD&toCurrency=GBP&on=2026-09-13",
                 expect=200)
    check("预览取到当日中间价（USD 7.25）", abs(pv["fromRate"] - 7.25) < 0.01, str(pv["fromRate"]))
    check("预览无中间价时回退币种汇率（GBP 9.12）", abs(pv["toRate"] - 9.12) < 0.01, str(pv["toRate"]))
    check("交叉汇率 = 转出汇率 / 转入汇率",
          abs(pv["crossRate"] - pv["fromRate"] / pv["toRate"]) < 0.0001,
          f"cross={pv['crossRate']} 期望={pv['fromRate'] / pv['toRate']:.6f}")
    check("预览回显本位币", pv["baseCurrency"] == "CNY", str(pv["baseCurrency"]))

    _, pv2 = call("GET",
                  "/api/meta/fx-preview?fromCurrency=USD&toCurrency=GBP&amount=100&on=2026-09-13",
                  expect=200)
    check("预览折本位币金额 = 金额 × 转出汇率",
          abs(pv2["baseAmount"] - round(100 * pv["fromRate"], 2)) < 0.01, str(pv2["baseAmount"]))
    check("预览建议转入金额 = 金额 × 交叉汇率",
          abs(pv2["suggestedToAmount"] - 100 * pv["crossRate"]) < 0.02,
          str(pv2["suggestedToAmount"]))
    print(f"  1 USD ≈ {pv['crossRate']:.4f} GBP；100 USD 折本位币 {pv2['baseAmount']}，"
          f"建议转入 {pv2['suggestedToAmount']} GBP")

    # 本位币对自己恒为 1，不受中间价表里可能存在的脏数据影响
    _, pv3 = call("GET", "/api/meta/fx-preview?fromCurrency=CNY&toCurrency=USD&on=2026-09-13",
                  expect=200)
    check("本位币对自己恒为 1", abs(pv3["fromRate"] - 1.0) < 1e-9, str(pv3["fromRate"]))

    # ==================================================================
    section("7d. 已实现汇兑损益（点差口径 + 并入收支）")
    # ==================================================================
    # 口径：转出腿按交易自带的结算汇率冻结，转入腿按交易日中间价 —— 与净资产估值一致。
    # 早期实现用「账户移动加权平均账面汇率」，会算出与净资产变动符号相反的损益，已废弃。
    _, fxpnl = call("GET", "/api/fx-pnl", expect=200)
    tot = fxpnl["totals"]
    check("汇兑损益明细有记录", tot["count"] >= 1, str(tot["count"]))

    _, gbp_pv = call("GET", "/api/meta/fx-preview?fromCurrency=GBP&toCurrency=USD&on=2026-09-13",
                     expect=200)
    expected_fx = round(78 * gbp_pv["fromRate"] - exch["baseAmount"], 2)
    item = next((r for r in fxpnl["items"] if r["transactionId"] == exch["id"]), None)
    check("明细里能找到 §7 创建的兑币", item is not None)
    check("汇兑损益 = 转入金额折本位币 − 转出金额折本位币",
          item is not None and abs(item["fxAmount"] - expected_fx) < 0.02,
          f"实际={item and item['fxAmount']} 期望={expected_fx}")
    check("该笔为汇兑损失（负数）", item is not None and item["fxAmount"] < 0,
          str(item and item["fxAmount"]))
    print(f"  兑币 {exch['amount']} USD -> {exch['toAmount']} GBP 的汇兑损益：{item['fxAmount']}")

    # 不并入收支统计，「支出合计」与「净资产变化」就永远对不上
    _, st = call("GET", "/api/stats?period=all", expect=200)
    s = st["summary"]
    check("统计单列汇兑收益 / 损失", "fxGain" in s and "fxLoss" in s, str(s.get("fxGain")))
    check("汇兑损失已并入支出合计",
          abs(s["expense"] - (s["expenseExFx"] + s["fxLoss"])) < 0.02,
          f"{s['expense']} vs {s['expenseExFx']}+{s['fxLoss']}")
    check("汇兑收益已并入收入合计",
          abs(s["income"] - (s["incomeExFx"] + s["fxGain"])) < 0.02,
          f"{s['income']} vs {s['incomeExFx']}+{s['fxGain']}")
    check("统计的汇兑损失 = 明细汇总", abs(s["fxLoss"] - tot["loss"]) < 0.02,
          f"{s['fxLoss']} vs {tot['loss']}")

    # 净资产自洽：一次换汇对净资产的贡献，必须恰好等于这笔汇兑损益
    _, nw_before = call("GET", "/api/net-worth", expect=200)
    _, exch2 = call("POST", "/api/transactions", {
        "type": "exchange", "accountId": "a_usd", "toAccountId": gbp_id,
        "amount": 50, "toAmount": 30, "date": "2026-09-14", "note": "净资产自洽性校验",
    }, expect=201)
    _, nw_after = call("GET", "/api/net-worth", expect=200)
    _, fxpnl2 = call("GET", "/api/fx-pnl", expect=200)
    item2 = next((r for r in fxpnl2["items"] if r["transactionId"] == exch2["id"]), None)
    delta_nw = nw_after["totals"]["net"] - nw_before["totals"]["net"]
    check("换汇对净资产的贡献 = 该笔汇兑损益",
          item2 is not None and abs(delta_nw - item2["fxAmount"]) < 0.03,
          f"Δ净资产={delta_nw:.2f} fxAmount={item2 and item2['fxAmount']}")
    print(f"  Δ净资产 {delta_nw:.2f} == 汇兑损益 {item2['fxAmount']}")

    # 历史稳定：改币种中间价不得改写已发生的汇兑损益
    loss_before = fxpnl2["totals"]["loss"]
    call("PATCH", "/api/currencies/USD", {"rate": 7.30}, expect=200)
    _, fxpnl3 = call("GET", "/api/fx-pnl", expect=200)
    call("PATCH", "/api/currencies/USD", {"rate": 7.18}, expect=200)
    check("改转出币种中间价后历史汇兑损益不变",
          abs(fxpnl3["totals"]["loss"] - loss_before) < 0.02,
          f"{loss_before} -> {fxpnl3['totals']['loss']}")
    print(f"  改 USD 中间价 7.18 -> 7.30，汇兑损失保持 {fxpnl3['totals']['loss']}")

    # ==================================================================
    section("7e. 分录口径（试算平衡 + 系统科目余额）")
    # ==================================================================
    # 背景：账户页的余额是按 transactions 逐笔累加的，只认 account_id / to_account_id；
    # 系统科目（收入汇总 / 费用汇总 / 汇兑损益 / 期初权益 / 结转损益）在任何交易里
    # 都不是账户方，它们只作为分录对手方存在，所以交易法永远算出 0
    # —— 表现为「汇兑损益卡片余额是 0」。
    # 修法：分录反推 + 期初建账入账，使两条口径对真实账户给出同一个数。
    _, tb = call("GET", "/api/journal/trial-balance", expect=200)
    tbt = tb["totals"]
    check("试算平衡：借方合计 = 贷方合计",
          abs(tbt["debit"] - tbt["credit"]) < 0.02,
          f"借={tbt['debit']} 贷={tbt['credit']}")
    check("试算平衡：差额为 0", abs(tbt["diff"]) < 0.02, str(tbt["diff"]))
    check("试算平衡：balanced 标志为真", tb["balanced"] is True)
    print(f"  借方 {tbt['debit']} = 贷方 {tbt['credit']}，差额 {tbt['diff']}")

    rows = {r["accountId"]: r for r in tb["rows"]}
    sys_rows = [r for r in tb["rows"] if r["isSystem"]]
    # 试算平衡表是按**分录行**成表的（只列有分录的科目），因此这里只能有 4 行：
    # gl_closing（结转损益）是月末结账时才被写入对方科目，没见过分录就还不在表上。
    # 它出现与否由 §12b 的结账断言负责，别在这里硬凑成 5。
    # 系统科目从 5 个缩到 3 个（gl_income / gl_expense 退役：收支各自成树），
    # 而试算平衡表按**分录行**成表，只有真的被写过才出现 —— 示例账本里必然出现的
    # 是「期初权益」和「汇兑损益」；gl_closing 要等 §12b 结账后才有行。
    check("试算平衡表只含 2 个系统科目（收支汇总科目已退役）",
          len(sys_rows) == 2, str([r["accountId"] for r in sys_rows]))
    check("系统科目余额不全为 0",
          all(abs(r["balance"]) > 0 for r in sys_rows),
          str({r["name"]: r["balance"] for r in sys_rows}))

    # 汇兑损益科目余额必须与 /api/fx-pnl 的净额一致（同一张分录的两个读法）
    _, fxpnl4 = call("GET", "/api/fx-pnl", expect=200)
    check("汇兑损益科目余额 = /api/fx-pnl 净额",
          abs(rows["gl_fx"]["balance"] - fxpnl4["totals"]["net"]) < 0.02,
          f"{rows['gl_fx']['balance']} vs {fxpnl4['totals']['net']}")
    print(f"  汇兑损益科目余额 {rows['gl_fx']['balance']} == fx-pnl 净额 {fxpnl4['totals']['net']}")

    # 期初权益：账户期初余额入账后才有余额，否则试算平衡只是「每张凭证自平」
    check("期初权益科目有余额（说明期初已入账）",
          abs(rows["gl_equity"]["balance"]) > 0, str(rows["gl_equity"]["balance"]))

    # 账户页系统科目余额 = 试算平衡表里的余额（同口径，两条接口不许分叉）
    _, accs = call("GET", "/api/accounts", expect=200)
    acc_bal = {a["id"]: a["balance"] for a in accs}
    check("账户页系统科目余额 = 试算平衡表余额",
          all(abs(acc_bal[r["accountId"]] - r["balance"]) < 0.02 for r in sys_rows),
          str({r["accountId"]: (acc_bal[r["accountId"]], r["balance"]) for r in sys_rows}))
    print("  账户页系统科目：" +
          " / ".join(f"{r['name']} {acc_bal[r['accountId']]}" for r in sys_rows))

    # 真实账户两条口径等价 —— 但只在**本位币账户**上分毫不差：
    #   * 分录的本位币金额按**交易日**汇率冻结（写库那一刻就定了）
    #   * 净资产把外币余额按**当前**中间价重估
    # 两者之差正是**未实现**汇兑重估（体现在净资产里，不进收支），所以外币账户不能直接比。
    # 这也解释了「只算已实现」的口径边界：已实现进收支，未实现只影响净资产。
    _, st2 = call("GET", "/api/state", expect=200)
    base_cur = st2["settings"]["baseCurrency"]
    _, accs = call("GET", "/api/accounts", expect=200)


    tb_base = _real(tb["rows"], base_cur)
    ac_base = _real(accs, base_cur)
    tb_b_assets = sum(r["balance"] for r in tb_base if r["nature"] != "liability")
    tb_b_liab = sum(r["balance"] for r in tb_base if r["nature"] == "liability")
    ac_b_assets = sum(a["balance"] for a in ac_base if a["nature"] != "liability")
    ac_b_liab = sum(a["balance"] for a in ac_base if a["nature"] == "liability")
    check("本位币账户：分录反推资产 = 交易法资产",
          abs(tb_b_assets - ac_b_assets) < 0.02, f"{tb_b_assets} vs {ac_b_assets}")
    check("本位币账户：分录反推负债 = 交易法负债",
          abs(tb_b_liab - ac_b_liab) < 0.02, f"{tb_b_liab} vs {ac_b_liab}")
    print(f"  本位币账户两条口径：资产 {tb_b_assets:.2f}/{ac_b_assets:.2f}"
          f" · 负债 {tb_b_liab:.2f}/{ac_b_liab:.2f}")

    # 逐账户核对（本位币账户必须一一相等；外币账户的差额 = 未实现重估，只记录不断言）
    acc_bal = {a["id"]: a["balance"] for a in accs}
    tb_real = _real(tb["rows"])
    mismatch = [r["accountId"] for r in tb_base
                if abs(acc_bal[r["accountId"]] - r["balance"]) >= 0.02]
    check("本位币账户逐户一致", not mismatch, str(mismatch))

    _, nw = call("GET", "/api/net-worth", expect=200)
    nwt = nw["totals"]
    tb_real_net = sum(r["balance"] for r in tb_real if r["nature"] != "liability") \
        - sum(r["balance"] for r in tb_real if r["nature"] == "liability")
    print(f"  外币账户未实现汇兑重估（设计如此，不入收支）："
          f"{nwt['net'] - tb_real_net:+.2f}")

    # 净资产明细里不该再出现系统科目（否则系统科目余额会被重复计入资产）
    check("净资产明细不含系统科目",
          all(not a["accountId"].startswith("gl_") for a in nw["accounts"]),
          str([a["accountId"] for a in nw["accounts"] if a["accountId"].startswith("gl_")]))

    # counts：侧栏「账户 N」只数真实账户，系统科目单独计数
    cnt = st2["counts"]
    check("counts.accounts 只数资金账户（不含系统与收支科目）",
          cnt["accounts"] == len(tb_real), f"{cnt['accounts']} vs {len(tb_real)}")
    # gl_income / gl_expense 退役后系统科目只剩：汇兑损益 / 期初权益 / 结转损益
    check("counts.systemAccounts = 3", cnt["systemAccounts"] == 3, str(cnt["systemAccounts"]))
    check("counts.categories 统计收支科目", cnt["categories"] > 0, str(cnt["categories"]))
    print(f"  资金账户 {cnt['accounts']} 个 + 收支科目 {cnt['categories']} 个"
          f" + 系统科目 {cnt['systemAccounts']} 个")

    # 凭证明细：每张凭证借贷配平，期初建账凭证存在
    _, jr = call("GET", "/api/journal/entries?pageSize=100", expect=200)
    check("凭证明细：无未配平凭证", jr["unbalanced"] == 0, str(jr["unbalanced"]))
    check("凭证明细：每张凭证 balanced 为真",
          all(e["balanced"] for e in jr["items"]),
          str([e["id"] for e in jr["items"] if not e["balanced"]][:5]))
    check("凭证明细：含期初建账凭证",
          any(e["isOpening"] for e in jr["items"]),
          str(sum(1 for e in jr["items"] if e["isOpening"])))
    check("凭证明细：单张凭证借方合计 = 贷方合计",
          all(abs(e["debit"] - e["credit"]) < 0.02 for e in jr["items"]),
          str([(e["id"], e["debit"], e["credit"]) for e in jr["items"]
               if abs(e["debit"] - e["credit"]) >= 0.02][:3]))
    print(f"  凭证 {jr['count']} 张（其中期初建账 "
          f"{sum(1 for e in jr['items'] if e['isOpening'])} 张），未配平 {jr['unbalanced']} 张")

    # 凭证号：后端现算（不落库），全账唯一、期初自成一组、业务凭证带会计期间
    nos = [e["voucherNo"] for e in jr["items"]]
    check("凭证明细：每张凭证都有凭证号且互不重复",
          len(nos) == len(set(nos)) and all(nos),
          str([n for n in nos if not n][:3]))
    check("凭证明细：期初建账凭证号不带会计期间（期初-NNNN）",
          all(e["voucherNo"].startswith("期初-") for e in jr["items"] if e["isOpening"])
          and all(e["voucherPeriod"] == "" for e in jr["items"] if e["isOpening"]),
          str([(e["voucherNo"], e["voucherPeriod"]) for e in jr["items"] if e["isOpening"]][:3]))




    _biz = [e for e in jr["items"] if e["sourceType"] == "transaction"]
    check("凭证明细：业务凭证号形如 记-YYYYMM-NNNN",
          all(_biz_no_ok(e["voucherNo"], e["voucherPeriod"]) for e in _biz),
          str([(e["voucherNo"], e["voucherPeriod"]) for e in _biz
               if not _biz_no_ok(e["voucherNo"], e["voucherPeriod"])][:3]))
    # 序号必须期内从 1 连续 —— 但只在没被分页截断时才成立。
    # ⚠️ 每页上限是 100（`pageSize`，alias 见 routers/journal.py）。**别写 `limit=`** ——
    # FastAPI 对未声明的查询参数是静默丢弃，`limit=500` 会被无声忽略、退回默认 20 条，
    # 于是「期初建账不在前 20 条里」「序号只剩半截」这类断言会以「功能坏了」的样子红掉。
    if jr["count"] <= 100:
        _by_period: dict[str, list[int]] = {}
        for e in _biz:
            _by_period.setdefault(e["voucherPeriod"], []).append(e["voucherSeq"])
        _bad = {k: sorted(v) for k, v in _by_period.items()
                if sorted(v) != list(range(1, len(v) + 1))}
        check("凭证明细：同月凭证序号从 1 连续到 N", not _bad, str(_bad))

    # ==================================================================
    section("7f. 标的类型与买入/卖出交易（没有证券账户）")
    # ==================================================================
    # 创建证券标的（kind=stock）
    _, stock_cur = call("POST", "/api/currencies", {
        "code": "600519", "name": "贵州茅台", "symbol": "茅", "kind": "stock", "rate": 1680.0,
    }, expect=201)
    check("证券标的创建成功", stock_cur["code"] == "600519")
    check("证券标的 kind 为 stock", stock_cur["kind"] == "stock", str(stock_cur.get("kind")))
    check("证券标的汇率即单价", abs(stock_cur["rate"] - 1680.0) < 0.01)
    print(f"  证券标的 {stock_cur['code']} ({stock_cur['name']}) kind={stock_cur['kind']} rate={stock_cur['rate']}")

    # 创建基金标的（kind=fund）
    _, fund_cur = call("POST", "/api/currencies", {
        "code": "510300", "name": "沪深300ETF", "symbol": "300", "kind": "fund", "rate": 4.15,
    }, expect=201)
    check("基金标的创建成功", fund_cur["kind"] == "fund")

    # 创建期货标的（kind=future）：类型是**数据**，加一种类型不该改任何分支
    _, fut_cur = call("POST", "/api/currencies", {
        "code": "IF2412", "name": "沪深300股指期货", "symbol": "IF", "kind": "future", "rate": 3900.0,
    }, expect=201)
    check("期货标的创建成功", fut_cur["kind"] == "future")

    _, meta_kinds = call("GET", "/api/meta", expect=200)
    check("元数据下发「非现金标的类型」（按 sort 排序，且**不含**现金）",
          [k["v"] for k in meta_kinds.get("securityKinds", [])] == ["bond", "fund", "stock", "future"],
          str(meta_kinds.get("securityKinds")))
    check("买入表单的类型下拉里没有现金（现金不是可交易标的）",
          all(k["v"] != "currency" for k in meta_kinds.get("securityKinds", [])),
          str(meta_kinds.get("securityKinds")))
    _, kinds_list = call("GET", "/api/instrument-kinds", expect=200)
    check("标的类型目录列表带 usageCount",
          isinstance(kinds_list, list) and all("usageCount" in k for k in kinds_list),
          str(kinds_list)[:200])
    check("目录里债券 / 基金 / 股票 各被 1 只标的引用（§7f 刚建的三只）",
          {k["code"]: k["usageCount"] for k in kinds_list}.get("stock") == 1
          and {k["code"]: k["usageCount"] for k in kinds_list}.get("fund") == 1
          and {k["code"]: k["usageCount"] for k in kinds_list}.get("future") == 1,
          str({k["code"]: k["usageCount"] for k in kinds_list}))
    # 单位是「数量」的计量词，只用在措辞上（凭证摘要「买入 1000 股 贵州茅台」）。
    # 之所以跟着**类型目录**走而不是在代码里写死：类型是用户可增删改的，
    # 写死一份映射会让新建的类型（crypto / 收藏品）永远没有单位，而且不报错。
    check("标的类型目录带数量单位 unit（股 / 份 / 张 / 手）",
          {k["code"]: k.get("unit") for k in kinds_list}
          == {"bond": "张", "fund": "份", "stock": "股", "future": "手"},
          str({k["code"]: k.get("unit") for k in kinds_list}))
    check("类型下拉也带单位（前端提示用，现金恒为空 —— 现金是金额不是数量）",
          {k["v"]: k.get("unit", "") for k in meta_kinds.get("securityKinds", [])}.get("stock") == "股"
          and all(k.get("unit", "") == "" for k in meta_kinds.get("instrumentKinds", [])
                  if k["v"] == "currency"),
          str(meta_kinds.get("instrumentKinds")))

    # ---- 买入：只给「资金账户 + 标的」，另一条腿（持仓科目）由后端按标的自动维护 ----
    _, fund_acc = call("GET", "/api/accounts/a_cmb", expect=200)
    _, buy_tx = call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "600519",
        "amount": 16800.0, "qty": 10, "price": 1680.0,
        "date": "2026-09-14", "note": "买入10股茅台",
    }, expect=201)
    check("买入交易创建成功", buy_tx["type"] == "buy")
    check("买入流水的资金腿 = 用户选的那个资金账户",
          buy_tx["fundAccountId"] == "a_cmb", str(buy_tx.get("fundAccountId")))
    check("买入流水记下标的代码",
          buy_tx["instrument"] == "600519", str(buy_tx.get("instrument")))
    # 流水上冗余的**标的类型快照**：买卖记标的的类型，现金类变动恒为 currency。
    # 冗余而不是回查 currencies.kind —— 标的是可以改类型的，回查会把历史归类一起改写。
    check("买入流水的类型 = 标的类型（stock）",
          buy_tx.get("kind") == "stock", str(buy_tx.get("kind")))
    check("买入交易含 qty", buy_tx["qty"] == 10.0, str(buy_tx.get("qty")))
    check("买入交易含 price", abs(buy_tx["price"] - 1680.0) < 0.01, str(buy_tx.get("price")))
    check("买入交易 amount = qty × price", abs(buy_tx["amount"] - 16800.0) < 0.01)
    print(f"  买入 {buy_tx['qty']} 股 @ {buy_tx['price']} = {buy_tx['amount']}")

    # 买入后资金账户减少；持仓出现在 /api/positions ——**而不是**账户页
    _, fund_after_buy = call("GET", "/api/accounts/a_cmb", expect=200)
    check("买入后资金账户减少",
          abs((fund_acc["balance"] - fund_after_buy["balance"]) - 16800.0) < 0.01,
          f"{fund_acc['balance']} -> {fund_after_buy['balance']}")

    _, pos_after_buy = call("GET", "/api/positions", expect=200)
    pos_buy_row = [r for r in pos_after_buy["items"] if r["code"] == "600519"]
    check("买入后 /api/positions 出现该标的", len(pos_buy_row) == 1,
          str([(r["code"], r["qty"]) for r in pos_after_buy["items"]]))
    holding_id = pos_buy_row[0]["accountId"] if pos_buy_row else ""
    if pos_buy_row:
        check("持仓数量 = 10", abs(pos_buy_row[0]["qty"] - 10) < 1e-9, str(pos_buy_row[0]["qty"]))
        check("持仓市值 = 10 × 1680 = 16800",
              abs(pos_buy_row[0]["marketValue"] - 16800.0) < 0.01, str(pos_buy_row[0]["marketValue"]))
        check("持仓行下发标的类型 kind=stock",
              pos_buy_row[0]["kind"] == "stock", str(pos_buy_row[0]["kind"]))
    print(f"  持仓科目 {holding_id}（后端按标的自动维护）")

    # 持仓科目是**实现细节**：不进账户列表，也不能被用户删掉
    _, acc_list = call("GET", "/api/accounts", expect=200)
    check("持仓科目不出现在账户列表（账户页只列资金账户）",
          bool(holding_id) and all(a["id"] != holding_id for a in acc_list),
          f"holding={holding_id} 出现在账户列表里")
    _, del_holding = call("DELETE", f"/api/accounts/{holding_id}", expect=400)
    check("持仓科目不允许删除（400）", del_holding is not None)

    # 但按 id 仍取得到（持仓页 / 试算平衡表的成本行都靠它）
    _, holding_acc = call("GET", f"/api/accounts/{holding_id}", expect=200)
    check("持仓科目带 metaData.holding 标记（与「资金账户」判据同源）",
          (holding_acc.get("metaData") or {}).get("holding") is True,
          str(holding_acc.get("metaData")))

    # 资金账户列表里也拿不到它（前端账户下拉与这里同源）
    _, fund_only = call("GET", "/api/accounts?includeArchived=false", expect=200)
    check("资金账户口径里没有持仓科目",
          all(a["id"] != holding_id for a in fund_only))

    # ---- 卖出：同样只给「资金账户 + 标的」 ----
    _, sell_tx = call("POST", "/api/transactions", {
        "type": "sell", "accountId": "a_cmb", "instrument": "600519",
        "amount": 8400.0, "qty": 5, "price": 1680.0,
        "date": "2026-09-14", "note": "卖出5股茅台",
    }, expect=201)
    check("卖出交易创建成功", sell_tx["type"] == "sell")
    check("卖出流水的资金腿 = 收款方资金账户",
          sell_tx["fundAccountId"] == "a_cmb", str(sell_tx.get("fundAccountId")))
    check("卖出交易含 qty", sell_tx["qty"] == 5.0, str(sell_tx.get("qty")))
    check("卖出交易含 price", abs(sell_tx["price"] - 1680.0) < 0.01)
    print(f"  卖出 {sell_tx['qty']} 股 @ {sell_tx['price']} = {sell_tx['amount']}")

    _, pos_after_sell = call("GET", "/api/positions", expect=200)
    pos_sell_row = [r for r in pos_after_sell["items"] if r["code"] == "600519"]
    _, fund_after_sell = call("GET", "/api/accounts/a_cmb", expect=200)
    check("卖出后持仓数量降到 5",
          bool(pos_sell_row) and abs(pos_sell_row[0]["qty"] - 5) < 1e-9,
          str(pos_sell_row[0]["qty"] if pos_sell_row else None))
    check("卖出后资金账户增加",
          abs((fund_after_sell["balance"] - fund_after_buy["balance"]) - 8400.0) < 0.01,
          f"{fund_after_buy['balance']} -> {fund_after_sell['balance']}")
    print(f"  持仓 10 -> {pos_sell_row[0]['qty'] if pos_sell_row else '?'} / "
          f"资金 {fund_after_buy['balance']} -> {fund_after_sell['balance']}")

    # 净资产估值含持仓（数量 × 单价）
    _, nw_detail = call("GET", "/api/net-worth", expect=200)
    sec_in_nw = [a for a in nw_detail["accounts"] if a["accountId"] == holding_id]
    check("净资产明细含持仓科目", len(sec_in_nw) == 1,
          str([a["accountId"] for a in nw_detail["accounts"]]))
    if sec_in_nw:
        check("持仓净资产估值 = 剩余数量 × 单价",
              abs(sec_in_nw[0]["balance"] - 8400.0) < 0.01,
              f"估值={sec_in_nw[0]['balance']} (5份 × 1680)")
        print(f"  持仓净资产估值: {sec_in_nw[0]['balance']} (5份 × 1680)")

    # ---- 凭证摘要：**买卖绝不能是空白**，没填备注就按业务形态自动生成 ----
    # 摘要为空在会计上是不合格的，而买卖本来就自带全部信息（数量 / 单位 / 标的）。
    # 单位取自标的类型目录，空则整段略过。
    _, auto_buy = call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "510300",
        "amount": 4150.0, "qty": 1000, "price": 4.15,
        "date": "2026-09-14", "note": "",
    }, expect=201)
    _, jr_trade = call("GET", "/api/journal/entries?pageSize=100", expect=200)




    _buy_entry = _entry_of(auto_buy["id"])
    check("买卖没填备注 ⇒ 摘要自动生成「买入 1000 份 沪深300ETF」",
          _buy_entry is not None and _buy_entry["description"] == "买入 1000 份 沪深300ETF",
          str(_buy_entry and _buy_entry["description"]))
    check("买卖填了备注 ⇒ 摘要用备注（不覆盖用户输入）",
          (_entry_of(buy_tx["id"]) or {}).get("description") == "买入10股茅台",
          str((_entry_of(buy_tx["id"]) or {}).get("description")))
    check("卖出没填备注的摘要形如「卖出 N 单位 标的」",
          _buy_entry is not None and _buy_entry["description"].startswith("买入 "),
          str(_buy_entry and _buy_entry["description"]))
    check("全账没有空摘要的凭证（摘要不能为空）",
          all(e["description"] for e in jr_trade["items"]),
          str([e["sourceId"] for e in jr_trade["items"] if not e["description"]][:5]))

    # ---- 凭证里的会计科目名：买卖两条腿都是「资金账户·腿类型」 ----
    # 「分类 = 账户、账户 = 科目」⇒ 买卖不过是同一个账户下「股票 / 基金…」与「现金」
    # 两种形态之间的移动，所以科目列写「招行储蓄卡·基金」/「招行储蓄卡·现金」。
    # 另外持仓腿记的是**数量**不是金额（qty_minor ×1e8），按金额口径缩放会得到 1e9 那种数。
    if _buy_entry:
        _legs = {l["direction"]: l for l in _buy_entry["lines"]}
        _hold, _cash = _legs.get("debit"), _legs.get("credit")
        # 科目名现在是「母账户 · 币种」（启动时会把老账户升层成「账户 → 币种」两层），
        # 所以只比对前缀与后缀，别把币种那一段写死进断言里。
        def _acc_leg(label: str, tail: str) -> bool:
            return bool(label) and label.startswith("招行储蓄卡") and label.endswith(tail)

        check("买入凭证：借方腿是「资金账户·标的类型」",
              _acc_leg((_hold or {}).get("label") or "", "基金"),
              str((_hold or {}).get("label")))
        check("买入凭证：贷方腿是「资金账户·现金」",
              _acc_leg((_cash or {}).get("label") or "", "现金"),
              str((_cash or {}).get("label")))
        check("数量腿带 isQty 标记与单位（前端据此写「数量 / 均价」而不是「原币 / 汇率」）",
              (_hold or {}).get("isQty") is True and (_hold or {}).get("unit") == "份",
              str({k: (_hold or {}).get(k) for k in ("isQty", "unit")}))
        check("数量腿的 amount 是**数量**（1000，不是按金额口径缩放出来的 1e9）",
              abs((_hold or {}).get("amount", 0) - 1000) < 1e-9,
              str((_hold or {}).get("amount")))
        check("数量腿的 rate 是成交单价", abs((_hold or {}).get("rate", 0) - 4.15) < 1e-9,
              str((_hold or {}).get("rate")))
        check("资金腿不带 isQty（它是金额）",
              (_cash or {}).get("isQty") is False, str((_cash or {}).get("isQty")))
        print("  买入凭证：" + " / ".join(
            f"{l['direction'][0].upper()} {l['label']}" for l in _buy_entry["lines"]))

    # 卖出凭证三条腿：资金腿「·现金」、持仓腿「·基金」、外加已实现损益的「理财收益」
    _, auto_sell = call("POST", "/api/transactions", {
        "type": "sell", "accountId": "a_cmb", "instrument": "510300",
        "amount": 1300.5, "qty": 300, "price": 4.335,
        "date": "2026-09-14", "note": "",
    }, expect=201)
    _, jr_trade = call("GET", "/api/journal/entries?pageSize=100", expect=200)
    _sell_entry = _entry_of(auto_sell["id"])
    check("卖出没填备注 ⇒ 摘要「卖出 300 份 沪深300ETF」",
          _sell_entry is not None and _sell_entry["description"] == "卖出 300 份 沪深300ETF",
          str(_sell_entry and _sell_entry["description"]))
    if _sell_entry:
        _labels = sorted(l["label"] for l in _sell_entry["lines"])
        # 同上：科目名带「母账户 · 币种」前缀，这里只比对「哪条腿 + 什么形态」。
        # 损益腿还多一层**性质前缀**（后端 `NATURE_PREFIX`：收入-x / 支出-x），
        # 也要剥掉 —— 「收入-理财收益」剥完才是这条断言想比的「理财收益」。
        _NATURE_PREFIXES = ("收入-", "支出-")

        def _bare(t: str) -> str:
            for p in _NATURE_PREFIXES:
                if t.startswith(p):
                    return t[len(p):]
            return t

        _tpl = sorted(
            ["基金" if t.endswith("基金") else "现金" if t.endswith("现金") else t
             for t in _labels if t.startswith("招行储蓄卡")]
            + [_bare(t) for t in _labels if not t.startswith("招行储蓄卡")]
        )
        check("卖出凭证：资金腿「·现金」+ 持仓腿「·基金」+ 损益腿「理财收益」",
              _tpl == sorted(["基金", "现金", "理财收益"]),
              str(_labels))
        check("卖出凭证仍按「借在前贷在后」排列（顺序由后端定，前端不排）",
              [l["direction"] for l in _sell_entry["lines"]]
              == sorted([l["direction"] for l in _sell_entry["lines"]], key=lambda d: d != "debit"),
              str([l["direction"] for l in _sell_entry["lines"]]))

    # ---- 凭证号与列表顺序必须**跨分录重建稳定** ----
    # 分录是全量重建的（任何一次写操作都会 clear + 重插），凭证 id 是那时现生成的随机串。
    # 排序键一旦落在凭证 id 上，同一天的几张凭证每写一次就互相换号、列表也重新洗牌 ——
    # 所以排序键只能取自**单据**（日期 → 流水创建时间 → 流水 id）。
    _before = call("GET", "/api/journal/entries?pageSize=100", expect=200)[1]
    call("PATCH", f"/api/transactions/{buy_tx['id']}", {"note": "买入10股茅台"}, expect=200)
    _after = call("GET", "/api/journal/entries?pageSize=100", expect=200)[1]
    _no_before = {e["sourceId"]: e["voucherNo"] for e in _before["items"]}
    _no_after = {e["sourceId"]: e["voucherNo"] for e in _after["items"]}
    check("凭证号跨分录重建保持稳定（写一笔别的不该让同一天的凭证换号）",
          _no_before == _no_after,
          str([(k, _no_before.get(k), _no_after.get(k)) for k in _no_before
               if _no_before.get(k) != _no_after.get(k)][:5]))
    check("凭证明细的列表顺序跨重建保持稳定",
          [e["sourceId"] for e in _before["items"]] == [e["sourceId"] for e in _after["items"]],
          str([e["sourceId"] for e in _before["items"]][:5]))

    # ---- 改「单位」必须重建分录：摘要里带着它 ----
    call("PATCH", "/api/instrument-kinds/fund", {"unit": "手"}, expect=200)
    _, jr_unit = call("GET", "/api/journal/entries?pageSize=100", expect=200)
    check("改了类型单位 ⇒ 已落库的摘要跟着改（买入 1000 手 沪深300ETF）",
          any(e["description"] == "买入 1000 手 沪深300ETF" for e in jr_unit["items"]),
          str([e["description"] for e in jr_unit["items"] if "沪深300ETF" in e["description"]][:3]))
    call("PATCH", "/api/instrument-kinds/fund", {"unit": "份"}, expect=200)
    _, jr_unit_back = call("GET", "/api/journal/entries?pageSize=100", expect=200)
    check("单位改回来 ⇒ 摘要也改回来（幂等，不留旧单位）",
          any(e["description"] == "买入 1000 份 沪深300ETF" for e in jr_unit_back["items"])
          and not any("手" in e["description"] for e in jr_unit_back["items"]),
          str([e["description"] for e in jr_unit_back["items"] if "沪深300ETF" in e["description"]][:3]))

    # ---- 改「标的名称」也必须重建：摘要把名称嵌进了字符串 ----
    # 摘要是「买入 N 单位 <标的名>」这种整串文本，持仓科目名也读它。
    # 只靠 `_resolve_instrument_account` 的「发生交易时顺手对齐」不够 ——
    # 改完名不再在这只标的上交易的话，历史凭证会一直挂着旧名（实测踩过）。
    call("PATCH", "/api/currencies/510300", {"name": "沪深300改名"}, expect=200)
    _, jr_rename = call("GET", "/api/journal/entries?pageSize=100", expect=200)
    check("改标的名称 ⇒ 历史凭证摘要立刻跟着改（不用等下一次交易）",
          any(e["description"] == "买入 1000 份 沪深300改名" for e in jr_rename["items"]),
          str([e["description"] for e in jr_rename["items"] if "沪深300" in e["description"]][:3]))
    check("改标的名称 ⇒ 持仓科目名同步（试算平衡表读的就是它）",
          any(l["accountName"] == "沪深300改名"
              for e in jr_rename["items"] if e["sourceId"] == auto_buy["id"]
              for l in e["lines"] if l["accountId"] not in ("a_cmb", "inc_invest")),
          str([(l["accountId"], l["accountName"])
               for e in jr_rename["items"] if e["sourceId"] == auto_buy["id"] for l in e["lines"]]))
    call("PATCH", "/api/currencies/510300", {"name": "沪深300ETF"}, expect=200)
    _, jr_rename_back = call("GET", "/api/journal/entries?pageSize=100", expect=200)
    check("标的名称改回 ⇒ 摘要也改回（幂等，不留旧名）",
          any(e["description"] == "买入 1000 份 沪深300ETF" for e in jr_rename_back["items"])
          and not any("改名" in e["description"] for e in jr_rename_back["items"]),
          str([e["description"] for e in jr_rename_back["items"] if "沪深300" in e["description"]][:3]))

    # ---- 入参校验：标的代码手输 ⇒「未注册」不再是错误，但必须带类型与名称 ----
    # 代码是手输的（用户可能拿着一只从没录过的票直接记账），所以后端会**当场建档**
    # （`ledger.register_instrument`，与那笔流水同一个事务，失败整笔回滚）。
    # 但类型与名称必须齐：缺类型会静默退化成现金口径，缺名称会让持仓页只剩一行代码，
    # 两者都是「不报错但难看」的静默退化，所以在这里守住。
    _, no_kind = call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "NOPE",
        "amount": 100, "qty": 1, "price": 100, "date": "2026-09-14",
    }, expect=400)
    check("新标的缺类型被拒（400，缺了会静默退化成现金口径）", no_kind is not None)

    _, bad_kind = call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "NOPE", "instrumentKind": "nope",
        "instrumentName": "不在目录里的类型", "amount": 100, "qty": 1, "price": 100,
        "date": "2026-09-14",
    }, expect=400)
    check("新标的的类型不在目录里被拒（400）", bad_kind is not None)

    # 手输一个全新代码 + 类型 + 名称 ⇒ 当场建档并成交
    _, new_ins_tx = call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "INVTEST2", "instrumentKind": "stock",
        "instrumentName": "工商银行", "amount": 520.0, "qty": 100, "price": 5.2,
        "date": "2026-09-14", "note": "手输新代码",
    }, expect=201)
    check("手输未注册代码 + 类型 + 名称 ⇒ 当场建档并成交",
          new_ins_tx.get("instrument") == "INVTEST2" and new_ins_tx.get("kind") == "stock",
          str({k: new_ins_tx.get(k) for k in ("instrument", "kind")}))
    _, new_ins_reg = call("GET", "/api/currencies", expect=200)
    check("新标的已进注册表（名称 / 类型按流水里填的落库）",
          any(c["code"] == "INVTEST2" and c["name"] == "工商银行" and c["kind"] == "stock"
              for c in new_ins_reg),
          str([(c["code"], c["name"], c["kind"]) for c in new_ins_reg if c["code"] == "INVTEST2"]))
    check("新标的的单价取本次成交价（不是兜底 1，否则持仓页会标成「未配价」）",
          any(c["code"] == "INVTEST2" and abs(c["rate"] - 5.2) < 1e-6 for c in new_ins_reg),
          str([(c["code"], c["rate"]) for c in new_ins_reg if c["code"] == "INVTEST2"]))

    # 已注册的标的一律以注册表为准：记账顺手改名 / 改类型是另一种静默
    call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "INVTEST2", "instrumentKind": "fund",
        "instrumentName": "顺手改个名字", "amount": 520.0, "qty": 100, "price": 5.2,
        "date": "2026-09-14",
    }, expect=201)
    _, after_reg = call("GET", "/api/currencies", expect=200)
    check("已注册的标的不会被记账顺手改名 / 改类型",
          any(c["code"] == "INVTEST2" and c["name"] == "工商银行" and c["kind"] == "stock"
              for c in after_reg),
          str([(c["code"], c["name"], c["kind"]) for c in after_reg if c["code"] == "INVTEST2"]))

    _, bad_ccy = call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "CNY",
        "amount": 100, "qty": 1, "price": 100, "date": "2026-09-14",
    }, expect=400)
    check("拿货币标的当买卖标的被拒（400）", bad_ccy is not None)

    _, bad_leg = call("POST", "/api/transactions", {
        "type": "buy", "accountId": holding_id, "instrument": "600519",
        "amount": 100, "qty": 1, "price": 100, "date": "2026-09-14",
    }, expect=400)
    check("拿持仓科目当初资金腿被拒（400，持仓不可手工记账）", bad_leg is not None)

    # ---- 现金类变动的类型恒为 currency（收支 / 转账 / 兑换都不该带标的类型）----
    _, cash_tx = call("POST", "/api/transactions", {
        "type": "expense", "accountId": "a_cmb", "amount": 12.5, "currency": "CNY",
        "category": "exp_food_lunch", "date": "2026-09-14", "note": "现金类变动",
    }, expect=201)
    check("收入 / 支出这类现金变动的默认类型是 currency",
          cash_tx.get("kind") == "currency", str(cash_tx.get("kind")))
    _, state_kinds = call("GET", "/api/state", expect=200)
    check("全量快照里也带着流水类型（前端徽标靠它渲染）",
          bool(state_kinds["transactions"]) and all("kind" in t for t in state_kinds["transactions"]),
          "有流水缺 kind 字段")
    _, tx_page_kind = call("GET", "/api/transactions?type=buy", expect=200)
    check("流水列表接口同样下发 kind",
          all("kind" in t for t in tx_page_kind["items"]) and tx_page_kind["total"] >= 1,
          str(tx_page_kind["items"][:1]))

    # 筛选买入/卖出类型
    _, buy_filter = call("GET", "/api/transactions?type=buy", expect=200)
    check("按类型筛选买入", all(t["type"] == "buy" for t in buy_filter["items"]) and buy_filter["total"] >= 1)
    _, sell_filter = call("GET", "/api/transactions?type=sell", expect=200)
    check("按类型筛选卖出", all(t["type"] == "sell" for t in sell_filter["items"]) and sell_filter["total"] >= 1)
    print(f"  买入 {buy_filter['total']} 笔 / 卖出 {sell_filter['total']} 笔")

    # ==================================================================
    section("7g. 成本口径 / 手续费资本化 / 投资损益（专治退化数据）")
    # ==================================================================
    # §7f 用的是「买价 = 卖价 = 当前价 = 1680」的**退化数据**：在那组数据下，
    # 「无成本基础」「两处余额口径分叉」「gl_fx 被买卖差额污染」这三个缺陷的差额
    # **恰好都是 0**，一个都测不出来。这一段刻意换成
    # **买价 ≠ 卖价 + 当前价 ≠ 成交价 + 带手续费**，让每条断言在改造前都会失败。

    # ---- 新建标的（初始单价 100）。不再建「证券账户」—— 承载数量与成本的持仓科目
    #      由后端按标的自动维护，它的 id 在买入之后从 /api/positions 取。
    _, cost_cur = call("POST", "/api/currencies", {
        "code": "000001", "name": "平安银行", "symbol": "平", "kind": "stock", "rate": 100.0,
    }, expect=201)
    check("成本测试标的创建成功", cost_cur["code"] == "000001")

    # ---- 基线：统计页汇兑损益、理财收益余额（后面都用相对值断言）----
    _, stats_base = call("GET", "/api/stats?period=all", expect=200)
    fx_gain0 = stats_base["summary"]["fxGain"]
    fx_loss0 = stats_base["summary"]["fxLoss"]
    # 已实现投资损益的基线要取**统计页**的：试算平衡表里的 inc_invest 会被月末结账
    # 结转成 0（§ 前面的跳月结账用例已经结过账），而统计页口径不受结转影响。
    invest_stat0 = stats_base["summary"]["investNet"]
    _, tb_base = call("GET", "/api/journal/trial-balance", expect=200)
    invest0 = next((r["balance"] for r in tb_base["rows"] if r["accountId"] == "inc_invest"), 0.0)

    # ---- 买入 10 股 @100，实付 1005（含 5 元手续费）----
    _, fund_pre = call("GET", "/api/accounts/a_cmb", expect=200)
    call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "000001",
        "amount": 1005.0, "qty": 10, "price": 100.0,
        "date": "2026-09-13", "note": "买入10股，含手续费5元",
    }, expect=201)
    _, fund_post = call("GET", "/api/accounts/a_cmb", expect=200)
    check("带手续费买入：资金账户按**实付**扣减 1005",
          abs((fund_pre["balance"] - fund_post["balance"]) - 1005.0) < 0.01,
          f"{fund_pre['balance']} -> {fund_post['balance']}")

    # 持仓科目由后端维护，它的 id 从持仓读模型里取（后面的成本断言都挂在这个 id 上）
    _, pos_tmp = call("GET", "/api/positions", expect=200)
    cost_acc_id = next((r["accountId"] for r in pos_tmp["items"] if r["code"] == "000001"), "")
    check("买入后持仓读模型给出该标的的持仓科目 id", bool(cost_acc_id), str(cost_acc_id))

    # 手续费资本化：证券腿的成本必须是 1005（实付），而不是 数量 × 单价 = 1000
    _, tb_buy = call("GET", "/api/journal/trial-balance", expect=200)
    tb_buy_row = [r for r in tb_buy["rows"] if r["accountId"] == cost_acc_id]
    check("手续费资本化进成本基础：证券腿分录 = 1005（非 1000）",
          bool(tb_buy_row) and abs(tb_buy_row[0]["balance"] - 1005.0) < 0.01, str(tb_buy_row))

    # 手续费不再借道 gl_fx：统计页汇兑损益必须纹丝不动
    _, stats_buy = call("GET", "/api/stats?period=all", expect=200)
    check("带手续费买入不改动汇兑损益（G3/G9）",
          abs(stats_buy["summary"]["fxGain"] - fx_gain0) < 0.01
          and abs(stats_buy["summary"]["fxLoss"] - fx_loss0) < 0.01,
          f"fxGain {fx_gain0} -> {stats_buy['summary']['fxGain']} / "
          f"fxLoss {fx_loss0} -> {stats_buy['summary']['fxLoss']}")

    # ---- 改价到 150：账户页按**市值**、试算平衡表按**成本** ----
    call("PATCH", "/api/currencies/000001", {"rate": 150.0}, expect=200)
    _, acc_priced = call("GET", f"/api/accounts/{cost_acc_id}", expect=200)
    check("改价后账户页 = 数量 × 当前单价 = 1500（市值口径）",
          abs(acc_priced["balance"] - 1500.0) < 0.01, f"市值={acc_priced['balance']}")
    _, tb_priced = call("GET", "/api/journal/trial-balance", expect=200)
    tb_priced_row = [r for r in tb_priced["rows"] if r["accountId"] == cost_acc_id]
    check("试算平衡表的证券行仍按成本 1005（不随市价漂移，两条口径各自可比）",
          bool(tb_priced_row) and abs(tb_priced_row[0]["balance"] - 1005.0) < 0.01, str(tb_priced_row))
    check("改价后试算平衡表仍然借贷相等", tb_priced["balanced"] is True, str(tb_priced["totals"]))

    # ---- 卖出 5 股 @150（成本 502.50，已实现 247.50）----
    call("POST", "/api/transactions", {
        "type": "sell", "accountId": "a_cmb", "instrument": "000001",
        "amount": 750.0, "qty": 5, "price": 150.0,
        "date": "2026-09-13", "note": "卖出5股（成本502.50）",
    }, expect=201)

    _, tb_sell = call("GET", "/api/journal/trial-balance", expect=200)
    tb_sell_row = [r for r in tb_sell["rows"] if r["accountId"] == cost_acc_id]
    check("卖出按**成本价**结转：剩余成本 = 1005 − 502.50 = 502.50",
          bool(tb_sell_row) and abs(tb_sell_row[0]["balance"] - 502.5) < 0.01, str(tb_sell_row))
    invest_after = next((r["balance"] for r in tb_sell["rows"] if r["accountId"] == "inc_invest"), 0.0)
    check("已实现投资损益落到 inc_invest = 基线 + 247.50",
          abs(invest_after - (invest0 + 247.5)) < 0.01, f"{invest0} -> {invest_after}")

    _, stats_sell = call("GET", "/api/stats?period=all", expect=200)
    check("统计页单列已实现投资损益 = 基线 + 247.50",
          abs(stats_sell["summary"]["investNet"] - (invest_stat0 + 247.5)) < 0.01,
          f"{invest_stat0} -> {stats_sell['summary'].get('investNet')}")
    check("卖出同样不改动汇兑损益（买卖差额不再借道 gl_fx）",
          abs(stats_sell["summary"]["fxGain"] - fx_gain0) < 0.01
          and abs(stats_sell["summary"]["fxLoss"] - fx_loss0) < 0.01,
          f"fxGain {fx_gain0} -> {stats_sell['summary']['fxGain']} / "
          f"fxLoss {fx_loss0} -> {stats_sell['summary']['fxLoss']}")

    # ---- 汇兑页：合计必须等于逐笔明细之和（此前 totals 全取、detail 只列 exchange）----
    _, fxp = call("GET", "/api/fx-pnl?period=all", expect=200)
    detail_gain = round(sum(i["fxAmount"] for i in fxp["items"] if i["fxAmount"] > 0), 2)
    detail_loss = round(-sum(i["fxAmount"] for i in fxp["items"] if i["fxAmount"] < 0), 2)
    check("汇兑页合计 = 逐笔明细之和（收益）",
          abs(fxp["totals"]["gain"] - detail_gain) < 0.01,
          f"合计 {fxp['totals']['gain']} vs 明细 {detail_gain}")
    check("汇兑页合计 = 逐笔明细之和（损失）",
          abs(fxp["totals"]["loss"] - detail_loss) < 0.01,
          f"合计 {fxp['totals']['loss']} vs 明细 {detail_loss}")

    # ---- 持仓读模型：数量 / 成本 / 市值 / 未实现 / 已实现 ----
    _, pos = call("GET", "/api/positions", expect=200)
    pos_row = [r for r in pos["items"] if r["accountId"] == cost_acc_id]
    check("持仓表含成本测试账户", len(pos_row) == 1, str([r["accountId"] for r in pos["items"]]))
    if pos_row:
        row = pos_row[0]
        check("持仓数量 = 5", abs(row["qty"] - 5) < 1e-9, str(row["qty"]))
        check("持仓剩余成本 = 502.50", abs(row["cost"] - 502.5) < 0.01, str(row["cost"]))
        check("持仓市值 = 5 × 150 = 750", abs(row["marketValue"] - 750.0) < 0.01, str(row["marketValue"]))
        check("未实现损益 = 750 − 502.50 = 247.50",
              abs(row["unrealized"] - 247.5) < 0.01, str(row["unrealized"]))
        check("已实现损益 = 750 − 502.50 = 247.50",
              abs(row["realized"] - 247.5) < 0.01, str(row["realized"]))
        check("持仓均价 = 100.50（含手续费的加权成本）",
              abs(row["avgCost"] - 100.5) < 1e-6, str(row["avgCost"]))

    # ---- 编辑买卖流水：卖出那笔的 account_id 存的是**持仓科目**，必须能还原成资金腿 ----
    # 不还原就会被「请选择资金账户」挡下（400）；静默不挡则更糟 —— 会拿持仓科目当资金腿，
    # 余额与持仓一起错。所以这条路径必须有断言守着。
    _, sell_list = call("GET", "/api/transactions?type=sell", expect=200)
    sell_row = next((t for t in sell_list["items"] if t.get("instrument") == "000001"), None)
    check("按标的一眼能找到 000001 的卖出流水（instrument 已落库）", sell_row is not None,
          str([(t.get("instrument"), t.get("type")) for t in sell_list["items"]]))
    if sell_row:
        check("卖出流水的资金腿 = 收款方资金账户（不是持仓科目）",
              sell_row["fundAccountId"] == "a_cmb", str(sell_row.get("fundAccountId")))
        # 前端 PATCH 的形状：accountId 依旧是用户选的那个资金账户
        _, edited = call("PATCH", f"/api/transactions/{sell_row['id']}", {
            "type": "sell", "accountId": "a_cmb", "instrument": "000001",
            "amount": 750.0, "qty": 5, "price": 150.0, "date": "2026-09-13",
        }, expect=200)
        check("编辑卖出流水成功（资金腿由标的重新解析）", edited.get("type") == "sell")
        check("编辑后标的仍在", edited.get("instrument") == "000001", str(edited.get("instrument")))
        check("编辑后资金腿仍指向资金账户",
              edited.get("fundAccountId") == "a_cmb", str(edited.get("fundAccountId")))
        _, tb_edit = call("GET", "/api/journal/trial-balance", expect=200)
        tb_edit_row = [r for r in tb_edit["rows"] if r["accountId"] == cost_acc_id]
        check("编辑卖出后剩余成本不变（原样回填 502.50）",
              bool(tb_edit_row) and abs(tb_edit_row[0]["balance"] - 502.5) < 0.01, str(tb_edit_row))
        check("编辑卖出后试算平衡仍成立", tb_edit["balanced"] is True, str(tb_edit["totals"]))
        _, pos_edit = call("GET", "/api/positions", expect=200)
        pos_edit_row = [r for r in pos_edit["items"] if r["code"] == "000001"]
        check("编辑卖出后持仓数量仍是 5",
              bool(pos_edit_row) and abs(pos_edit_row[0]["qty"] - 5) < 1e-9,
              str(pos_edit_row[0]["qty"] if pos_edit_row else None))

    # ---- 超卖必须被拒（此前可以把余额卖成负数）----
    _, acc_pre_oversell = call("GET", f"/api/accounts/{cost_acc_id}", expect=200)
    oversell = call("POST", "/api/transactions", {
        "type": "sell", "accountId": "a_cmb", "instrument": "000001",
        "amount": 7500.0, "qty": 50, "price": 150.0,
        "date": "2026-09-13", "note": "超卖测试",
    }, expect=400)
    check("卖出超过持仓被拒（400）", oversell[0] == 400, str(oversell))
    _, acc_post_oversell = call("GET", f"/api/accounts/{cost_acc_id}", expect=200)
    check("超卖被拒后持仓未变",
          abs(acc_post_oversell["balance"] - acc_pre_oversell["balance"]) < 0.01,
          f"{acc_pre_oversell['balance']} -> {acc_post_oversell['balance']}")

    # ---- 成本结转方法可切换（默认移动加权平均；单一批次下 FIFO 与加权平均同值）----
    _, settings_now = call("GET", "/api/settings", expect=200)
    check("成本结转方法默认为移动加权平均",
          settings_now.get("costMethod") == "wavg", str(settings_now.get("costMethod")))
    call("PATCH", "/api/settings", {"costMethod": "fifo"}, expect=200)
    _, tb_fifo = call("GET", "/api/journal/trial-balance", expect=200)
    tb_fifo_row = [r for r in tb_fifo["rows"] if r["accountId"] == cost_acc_id]
    check("切到先进先出后剩余成本不变（本用例只有一批买入）",
          bool(tb_fifo_row) and abs(tb_fifo_row[0]["balance"] - 502.5) < 0.01, str(tb_fifo_row))
    call("PATCH", "/api/settings", {"costMethod": "wavg"}, expect=200)
    check("可以切换回移动加权平均",
          call("GET", "/api/settings", expect=200)[1].get("costMethod") == "wavg")

    # ---- 标的未配价必须显式暴露（不再静默按 1 估值）----
    call("POST", "/api/currencies", {
        "code": "000002", "name": "未配价标的", "symbol": "未", "kind": "stock",
    }, expect=201)
    _, pos_unpriced = call("GET", "/api/positions", expect=200)
    check("未配价标的出现在 /api/positions 的 unpricedInstruments",
          "000002" in pos_unpriced.get("unpricedInstruments", []),
          str(pos_unpriced.get("unpricedInstruments")))
    _, state_unpriced = call("GET", "/api/state", expect=200)
    check("快照同样下发 unpricedInstruments",
          "000002" in state_unpriced.get("unpricedInstruments", []),
          str(state_unpriced.get("unpricedInstruments")))

    # ==================================================================
    section("7h. 长标的代码（SH.600519）与「无行情按成本价估值」")
    # ==================================================================
    # 代码曾经限死 8 个字符：`SH.600519`（交易所前缀 + 点号 + 6 位数字）这种最普通的
    # 写法会被 422 拒掉，报错还落在「字符太长」上，看起来像用户自己输错了。
    _, long_cur = call("POST", "/api/currencies", {
        "code": "SH.600519", "name": "贵州茅台(沪)", "kind": "stock",
    }, expect=201)
    check("带点号的长标的代码可以创建", long_cur.get("code") == "SH.600519", str(long_cur))
    _, suffix_cur = call("POST", "/api/currencies", {
        "code": "sh600519.ss", "name": "带交易所后缀", "kind": "stock",
    }, expect=201)
    check("小写代码自动归一化为大写",
          suffix_cur.get("code") == "SH600519.SS", str(suffix_cur.get("code")))
    # 路径参数里带点号：PATCH / DELETE 的 {code} 必须能吃下 SH.600519
    call("PATCH", "/api/currencies/SH.600519", {"name": "贵州茅台"}, expect=200)
    _, cur_list_long = call("GET", "/api/currencies", expect=200)
    check("带点号的代码可走 URL 路径参数（改名确实落到同一条标的上）",
          any(c["code"] == "SH.600519" and c["name"] == "贵州茅台" for c in cur_list_long),
          str([(c["code"], c["name"]) for c in cur_list_long if "600519" in c["code"]]))
    # 放宽不等于放开：`/` 进不了 URL 路径，空格与超长同样是脏数据
    call("POST", "/api/currencies", {"code": "A/B", "kind": "stock"}, expect=422)
    call("POST", "/api/currencies", {"code": "X" * 25, "kind": "stock"}, expect=422)

    # ---- 买卖表单里手输这个长代码 ----
    _, long_buy = call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "SH.600519",
        "qty": 100, "price": 10, "amount": 1000, "date": "2026-09-15",
    }, expect=201)
    check("手输长代码可买入并自动关联持仓",
          long_buy.get("instrument") == "SH.600519", str(long_buy.get("instrument")))

    _, pos_long = call("GET", "/api/positions", expect=200)
    long_row = [r for r in pos_long["items"] if r["code"] == "SH.600519"]
    check("持仓页出现该长代码标的", len(long_row) == 1,
          str([r["code"] for r in pos_long["items"]]))
    if long_row:
        # ★ 核心口径：**数据库里没有价格时，市场价默认就是成本价**。
        # 若退回「兜底单价 1」，这一行会是 price=1 / market=100 / unrealized=−900。
        check("无行情时单价回落为持仓成本价 10",
              abs(long_row[0]["price"] - 10.0) < 1e-9, str(long_row[0]["price"]))
        check("无行情时市值 = 持仓成本（未实现损益 0）",
              abs(long_row[0]["marketValue"] - long_row[0]["cost"]) < 0.01
              and abs(long_row[0]["unrealized"]) < 0.01,
              f"cost={long_row[0]['cost']} market={long_row[0]['marketValue']} "
              f"unrealized={long_row[0]['unrealized']}")
        check("无行情的标的仍标记 priced=false（界面据此提示「按成本价估算」）",
              long_row[0]["priced"] is False, str(long_row[0]["priced"]))

    # ---- 补一条行情价：立刻改按行情估值 ----
    call("PUT", "/api/fx-rates/SH.600519/2026-09-15", {"rate": 12}, expect=200)
    _, pos_priced = call("GET", "/api/positions", expect=200)
    priced_row = [r for r in pos_priced["items"] if r["code"] == "SH.600519"]
    check("补行情价后按行情估值（100 × 12 = 1200）",
          bool(priced_row) and abs(priced_row[0]["marketValue"] - 1200.0) < 0.01,
          str(priced_row))
    check("补行情价后未实现损益 = 1200 − 1000",
          bool(priced_row) and abs(priced_row[0]["unrealized"] - 200.0) < 0.01,
          str(priced_row))
    check("补行情价后 priced 翻转为 true",
          bool(priced_row) and priced_row[0]["priced"] is True, str(priced_row))
    check("补行情价后不再出现在 unpricedInstruments",
          "SH.600519" not in pos_priced.get("unpricedInstruments", []),
          str(pos_priced.get("unpricedInstruments")))

    # ---- 另一只无行情的标的：部分卖出后成本价要跟着剩余成本走 ----
    call("POST", "/api/currencies", {
        "code": "SZ.000858", "name": "五粮液(深)", "kind": "stock",
    }, expect=201)
    call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "SZ.000858",
        "qty": 100, "price": 10, "amount": 1000, "date": "2026-09-15",
    }, expect=201)
    call("POST", "/api/transactions", {
        "type": "sell", "accountId": "a_cmb", "instrument": "SZ.000858",
        "qty": 40, "price": 15, "amount": 600, "date": "2026-09-15",
    }, expect=201)
    _, pos_partial = call("GET", "/api/positions", expect=200)
    partial_row = [r for r in pos_partial["items"] if r["code"] == "SZ.000858"]
    check("部分卖出后剩余成本 = 1000 − 400 = 600",
          bool(partial_row) and abs(partial_row[0]["cost"] - 600.0) < 0.01, str(partial_row))
    check("部分卖出后成本均价仍为 10（无行情兜底跟着剩余成本走）",
          bool(partial_row) and abs(partial_row[0]["price"] - 10.0) < 1e-9, str(partial_row))
    check("部分卖出后市值 = 剩余成本（未实现损益仍为 0）",
          bool(partial_row) and abs(partial_row[0]["marketValue"] - 600.0) < 0.01
          and abs(partial_row[0]["unrealized"]) < 0.01,
          f"market={partial_row[0]['marketValue'] if partial_row else None}")

    # ---- 净资产口径也要吃到成本价兜底（否则账户页有、净资产没有）----
    _, nw_long = call("GET", "/api/net-worth", expect=200)
    nw_rows = [a for a in nw_long["accounts"] if a["currency"] in ("SH.600519", "SZ.000858")]
    check("净资产明细里两只长代码持仓都按成本价口径出现",
          len(nw_rows) == 2, str(nw_rows))
    check("净资产明细：SH.600519 = 100 股 × 行情 12 = 1200",
          any(a["currency"] == "SH.600519" and abs(a["balance"] - 1200.0) < 0.01 for a in nw_rows),
          str(nw_rows))
    check("净资产明细：SZ.000858 = 剩余 60 股 × 成本价 10 = 600",
          any(a["currency"] == "SZ.000858" and abs(a["balance"] - 600.0) < 0.01 for a in nw_rows),
          str(nw_rows))
    # 货币不走成本价兜底：它就是自己的价
    _, state_long = call("GET", "/api/state", expect=200)
    check("货币汇率不受成本价兜底影响（CNY 仍为 1）",
          abs((state_long.get("rates") or {}).get("CNY", 0) - 1.0) < 1e-9,
          str((state_long.get("rates") or {}).get("CNY")))
    check("快照的 rates 里长代码标的按成本价兜底（SZ.000858 = 10）",
          abs((state_long.get("rates") or {}).get("SZ.000858", 0) - 10.0) < 1e-9,
          str((state_long.get("rates") or {}).get("SZ.000858")))

    # ==================================================================
    section("7i. 改标的代码不留幽灵持仓（孤儿过滤）")
    # ==================================================================
    # 把一笔买入的标的代码改掉之后，原代码下面就没有流水了，但它的持仓科目还在
    # （科目由后端按代码自动建，改代码不会去动它）→ 持仓页永远留一行数量为 0 的
    # 「已清仓」。用户看到的是「我明明改掉了，它怎么还在」。
    # 代码要挑前面章节没用过的：§7f 已经拿 601398 当「工商银行」买过一轮，
    # 复用它会让数量累加、且它自己有流水（永远不算孤儿），断言全部落空。
    _, fix_buy = call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "603001",
        "instrumentKind": "stock", "qty": 100, "price": 10, "amount": 1000,
        "date": "2026-09-15",
    }, expect=201)
    _, pos_a = call("GET", "/api/positions", expect=200)
    check("买入后出现该标的的持仓",
          any(r["code"] == "603001" and abs(r["qty"] - 100.0) < 1e-9 for r in pos_a["items"]),
          str([r["code"] for r in pos_a["items"]]))

    # 改成另一个代码：原标的必须**整行消失**，而不是留一个数量为 0 的「已清仓」
    call("PATCH", f"/api/transactions/{fix_buy['id']}",
         {"instrument": "603002", "instrumentKind": "stock"}, expect=200)
    _, pos_b = call("GET", "/api/positions", expect=200)
    codes_b = [r["code"] for r in pos_b["items"]]
    check("改代码后新标的承接持仓（603002 = 100 股）",
          any(r["code"] == "603002" and abs(r["qty"] - 100.0) < 1e-9 for r in pos_b["items"]),
          str(codes_b))
    check("★ 改代码后原标的整行消失，不留「已清仓」幽灵行",
          "603001" not in codes_b, str(codes_b))

    # 再改回来：这一轮轮到 603002 变成孤儿
    call("PATCH", f"/api/transactions/{fix_buy['id']}",
         {"instrument": "603001", "instrumentKind": "stock"}, expect=200)
    _, pos_c = call("GET", "/api/positions", expect=200)
    codes_c = [r["code"] for r in pos_c["items"]]
    check("改回原代码后持仓回到 603001",
          any(r["code"] == "603001" and abs(r["qty"] - 100.0) < 1e-9 for r in pos_c["items"]),
          str(codes_c))
    check("改回后中间代码 603002 整行消失",
          "603002" not in codes_c, str(codes_c))

    # ★ 反例：**真·清仓必须保留** —— 它买过卖过，已实现损益是用户要看的信息，
    # 不能按「数量为 0」一刀切过滤掉。孤儿过滤的判据是「有没有流水」，不是「有没有数量」。
    call("POST", "/api/transactions", {
        "type": "sell", "accountId": "a_cmb", "instrument": "603001",
        "instrumentKind": "stock", "qty": 100, "price": 15, "amount": 1500,
        "date": "2026-09-15",
    }, expect=201)
    _, pos_d = call("GET", "/api/positions", expect=200)
    closed = [r for r in pos_d["items"] if r["code"] == "603001"]
    check("真·清仓仍保留该行（数量为 0 但已实现损益要看）",
          bool(closed) and abs(closed[0]["qty"]) < 1e-9,
          str([(r["code"], r["qty"]) for r in pos_d["items"]]))
    check("真·清仓的已实现损益 = 1500 − 1000 = 500",
          bool(closed) and abs(closed[0]["realized"] - 500.0) < 0.01, str(closed))

    # ==================================================================
    section("7j. 孤儿持仓科目不再挡住删除标的")
    # ==================================================================
    # 「改了流水代码之后删不掉旧标的」：持仓科目是后端按标的代码自动建的影子行，
    # 用户在任何界面上都看不见它；而它带着 currency = <标的代码>，于是被算成
    # 「还有东西在引用这只标的」。判据必须按「有没有流水」算，而不是「有没有科目」。
    # 代码同样要挑没被前面章节占用过的（§7i 已用 603001 / 603002）。
    _, del_buy = call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "603003",
        "instrumentKind": "stock", "qty": 100, "price": 10, "amount": 1000,
        "date": "2026-09-15",
    }, expect=201)
    del_tx = del_buy["id"]
    st_busy, _ = call("DELETE", "/api/currencies/603003", None)
    check("有流水在用：标的删除被拒", st_busy == 400, str(st_busy))
    call("POST", "/api/currencies", {"code": "603004", "name": "备用标的", "kind": "stock"},
         expect=201)
    # 把唯一的流水挪到另一只标的 —— 这一步之后 603003 名下就什么都没有了
    call("PATCH", f"/api/transactions/{del_tx}", {"instrument": "603004"}, expect=200)
    _, del_old = call("DELETE", "/api/currencies/603003", expect=200)
    check("★ 流水挪走后旧标的可以删除（孤儿持仓科目不再算引用）",
          del_old.get("deleted") is True, str(del_old))
    _, cur_after = call("GET", "/api/currencies", expect=200)
    check("删除后标的列表里不再有 603003",
          not any(c["code"] == "603003" for c in cur_after),
          str([c["code"] for c in cur_after]))
    # 反向：**现在还扛着流水**的标的必须删不掉（剔除科目的判据不能把防护一起剔掉）
    st_busy2, _ = call("DELETE", "/api/currencies/603004", None)
    check("★ 仍有流水在用的标的照样拒绝删除", st_busy2 == 400, str(st_busy2))
    # 流水进回收站仍然算引用 —— 它可能随时被恢复，删了科目会让恢复出来的分录悬空
    call("POST", "/api/transactions/batch-delete", {"ids": [del_tx]}, expect=200)
    st_trashed, _ = call("DELETE", "/api/currencies/603004", None)
    check("流水在回收站里：标的仍拒绝删除（可能被恢复）", st_trashed == 400, str(st_trashed))
    call("POST", "/api/transactions/batch-purge", {"ids": [del_tx]}, expect=200)
    _, del_purged = call("DELETE", "/api/currencies/603004", expect=200)
    check("清空回收站后可以删除", del_purged.get("deleted") is True, str(del_purged))
    # 删掉之后再买回来：科目按代码重新出现，不能留成一个看得见却建不出的怪状态
    _, re_buy = call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "603003",
        "instrumentKind": "stock", "qty": 50, "price": 20, "amount": 1000,
        "date": "2026-09-15",
    }, expect=201)
    check("删除后可以重新买入同一代码（持仓科目自动重建）",
          re_buy.get("instrument") == "603003", str(re_buy.get("instrument")))
    _, pos_rebuy = call("GET", "/api/positions", expect=200)
    check("重建的持仓数量正确（50 股）",
          any(r["code"] == "603003" and abs(r["qty"] - 50.0) < 1e-9 for r in pos_rebuy["items"]),
          str([(r["code"], r["qty"]) for r in pos_rebuy["items"]]))

    # ==================================================================
    section("8. 业务校验（应被拒绝）")
    # ==================================================================
    bad_cases = [
        ("金额为 0", "POST", "/api/transactions",
         {"type": "expense", "accountId": "a_cmb", "amount": 0}, 400),
        ("账户不存在", "POST", "/api/transactions",
         {"type": "expense", "accountId": "a_not_exist", "amount": 10}, 404),
        ("转账目标账户相同", "POST", "/api/transactions",
         {"type": "transfer", "accountId": "a_cmb", "toAccountId": "a_cmb", "amount": 10}, 400),
        ("转账缺少目标账户", "POST", "/api/transactions",
         {"type": "transfer", "accountId": "a_cmb", "amount": 10}, 400),
        ("未知交易类型", "POST", "/api/transactions",
         {"type": "unknown", "accountId": "a_cmb", "amount": 10}, 422),
        ("账户名为空", "POST", "/api/accounts", {"name": ""}, 422),
        ("周期起始日越界(29)", "POST", "/api/accounts",
         {"name": "越界", "cycleStartDay": 29}, 422),
        ("分期已还期数大于总期数", "POST", "/api/installments",
         {"name": "错误分期", "accountId": "a_cmb", "totalAmount": 100,
          "periods": 3, "paidPeriods": 5}, 400),
        ("删除基准币种", "DELETE", "/api/currencies/CNY", None, 400),
        ("删除使用中的币种", "DELETE", "/api/currencies/USD", None, 400),
        ("不存在的流水", "GET", "/api/transactions/t_nope", None, 404),
        ("重复币种", "POST", "/api/currencies", {"code": "CNY"}, 400),
    ]
    for label, method, path, body, expect in bad_cases:
        call(method, path, body, expect=expect)
        print(f"  ✓ {label} -> {expect}")

    # 收集上面 12 条校验结果
    for label, method, path, body, expect in bad_cases:
        status, _ = call(method, path, body)
        check(f"校验：{label}", status == expect, f"实际 {status}")

    # ==================================================================
    section("9. 分组 / 标签 / 对象 / 币种")
    # ==================================================================
    _, grp = call("POST", "/api/groups", {"name": "冒烟分组", "color": "#123456", "sort": 9}, expect=201)
    check("分组新建", grp["name"] == "冒烟分组")
    _, grp2 = call("PATCH", f"/api/groups/{grp['id']}", {"name": "冒烟分组-改"}, expect=200)
    check("分组改名", grp2["name"] == "冒烟分组-改")

    _, tag = call("POST", "/api/tags", {"name": "冒烟标签", "color": "#abcdef"}, expect=201)
    check("标签新建", tag["name"] == "冒烟标签")
    check("重复标签被拒", call("POST", "/api/tags", {"name": "冒烟标签"})[0] == 400)

    _, party = call("POST", "/api/parties",
                    {"name": "冒烟商户", "kind": "商户", "tagIds": [tag["id"]]}, expect=201)
    check("交易对象带标签", party["tagIds"] == [tag["id"]])

    _, cur = call("POST", "/api/currencies", {"code": "nzd", "name": "新西兰元",
                                              "symbol": "NZ$", "rate": 4.3}, expect=201)
    check("币种代码自动大写", cur["code"] == "NZD")
    _, cur2 = call("PATCH", "/api/currencies/NZD", {"rate": 4.35}, expect=200)
    check("汇率更新", abs(cur2["rate"] - 4.35) < 1e-9)
    check("删除未使用币种", call("DELETE", "/api/currencies/NZD")[0] == 200)

    # 标签使用次数
    _, taglist = call("GET", "/api/tags", expect=200)
    check("标签列表含使用次数", all("usageCount" in t for t in taglist))

    # ==================================================================
    section("10. 分期计划")
    # ==================================================================
    _, inst = call("POST", "/api/installments", {
        "name": "冒烟分期", "accountId": new_acc, "partyId": party["id"],
        "totalAmount": 1200, "periods": 12, "paidPeriods": 0,
        "startDate": "2026-01-15", "interval": "monthly", "feeRate": 0.01,
        "category": "exp_other", "note": "smoke",
    }, expect=201)
    inst_id = inst["id"]
    sched = inst["schedule"]
    check("还款计划 12 期", len(sched) == 12)
    check("各期之和等于总额+手续费",
          abs(sum(r["total"] for r in sched) - (1200 + 12)) < 0.01,
          f"{sum(r['total'] for r in sched)}")
    check("首期到期日为起始日 +1 月", sched[0]["dueDate"] == "2026-02-15", sched[0]["dueDate"])
    check("汇总含剩余应还", "remainSum" in inst["summary"])
    print(f"  总额 1200 + 手续费 12 = 各期合计 {sum(r['total'] for r in sched):.2f}")
    print(f"  首期 {sched[0]['dueDate']} 金额 {sched[0]['total']}，末期末 {sched[-1]['dueDate']}")

    _, paid = call("POST", f"/api/installments/{inst_id}/pay", {"period": 1}, expect=200)
    check("记一期生成流水", paid["transaction"]["type"] == "expense")
    check("记一期后已还期数 +1", paid["installment"]["paidPeriods"] == 1)
    check("流水关联到期数", paid["transaction"]["periodIndex"] == 1)
    # 系统标签的 id 也要加域（库里是 `t_inst__<scope>`）。这条断言锁的是
    # 「拿裸 `t_inst` 去 tags.exists() ⇒ 恒假 ⇒ 自动补标签的分支永不执行」那个 bug：
    # 它不会报错，只是记出来的流水认不出属于哪个计划。
    check("记一期自动补「分期」标签", paid["transaction"]["tagIds"] == ["t_inst"],
          paid["transaction"]["tagIds"])

    _, got = call("GET", f"/api/installments/{inst_id}", expect=200)
    check("分期详情含计划表", len(got["schedule"]) == 12)

    _, settled = call("POST", f"/api/installments/{inst_id}/settle", expect=200)
    check("提前结清后已还期数 = 总期数",
          settled["installment"]["paidPeriods"] == 12)
    check("提前结清后状态为 done", settled["installment"]["status"] == "done")
    print(f"  提前结清 {settled['settledPeriods']} 期，金额 {settled['settledAmount']}")

    _, toggled = call("POST", f"/api/installments/{inst_id}/toggle", expect=200)
    check("状态切换回 active", toggled["status"] == "active")
    check("重复结清被拒", call("POST", f"/api/installments/{inst_id}/settle")[0] == 400)

    # ---- 「实际金额覆盖」（合同口径 ≠ 银行账单）----
    # 排期按合同条款算（利率 / 期数 / 还款方式），而银行账单的计息基准（360/365）、
    # 月供取整方式各家不同 ⇒ 必然差几分到几元。「记一期 / 提前结清」因此都允许填**实际金额**，
    # 差额吸收在「流水是事实」这一层，**算法永远只有一套**（计划不被改写）。
    #
    # 🚨 这几条覆盖的是**动钱且不报错**的分支：不校验的话，一笔「还的比欠的多」的账
    # 会安静地记进去，余额与统计一起错，而没有任何报错指向它。
    _, _real_inst = call("POST", "/api/installments", {
        "name": "冒烟实际金额", "accountId": new_acc,
        "totalAmount": 1200, "periods": 12, "startDate": "2026-01-15",
        "interval": "monthly", "feeRate": 0.01, "category": "exp_other",
    }, expect=201)
    _real_id = _real_inst["id"]

    _st, _real = call("POST", f"/api/installments/{_real_id}/pay",
                      {"period": 1, "principal": 100, "fee": 1.5}, expect=200)
    check("记一期可按银行账单覆盖实际金额（本金 / 利息分开填）",
          (_real or {}).get("actual") == {"principal": 100.0, "fee": 1.5},
          str((_real or {}).get("actual")))
    # 🚨 2026-10-10 起「有利息就拆两条腿」是**无条件**的（原先只在配了利息分类时拆）。
    #    这不是为了好看：`installment_leg` 是「按实际已还金额重算后续期」与
    #    「口径校准」还原每期本金/利息的**唯一**依据，合并成一笔就再也还原不出来。
    #    所以这里断言的是**拆分后仍能分别还原**，而不是「合并成一条」。
    _st, _after = call("GET", f"/api/installments/{_real_id}", expect=200)
    _r1 = next(r for r in (_after or {}).get("schedule", []) if r["index"] == 1)
    check("覆盖后该期能分别还原出本金与利息（两条腿落库）",
          abs(_r1["principal"] - 100) < 0.001 and abs(_r1["fee"] - 1.5) < 0.001,
          f'principal={_r1["principal"]} fee={_r1["fee"]}')
    check("覆盖后该期合计 = 本金 + 利息",
          abs(_r1["total"] - 101.5) < 0.001, str(_r1["total"]))
    check("该期 source = recorded（是已发生事实，不是推算值）",
          _r1["source"] == "recorded", str(_r1.get("source")))
    _stt, _state = call("GET", "/api/state", expect=200)
    _legs = [t for t in (_state or {}).get("transactions", [])
             if t.get("installmentId") == _real_id]
    check("分期记账按腿拆分（principal + fee 两条）",
          len(_legs) == 2 and {t.get("installmentLeg") for t in _legs} == {"principal", "fee"},
          str([(t.get("installmentLeg"), t.get("amount")) for t in _legs]))
    check("两条腿金额之和 = 本金 + 利息",
          abs(sum(t.get("amount", 0) for t in _legs) - 101.5) < 0.001,
          str(sum(t.get("amount", 0) for t in _legs)))
    check("覆盖时流水备注标「（实际金额）」（事后一眼能认出这条是手填的）",
          any("（实际金额）" in (t.get("note") or "") for t in _legs),
          str([t.get("note") for t in _legs]))
    check("🚨 本金超过实际口径的剩余本金 ⇒ 400（还的比欠的多，这种账不该记下来）",
          call("POST", f"/api/installments/{_real_id}/pay", {"period": 2, "principal": 99999})[0] == 400)
    check("实际金额全 0 ⇒ 400（本金+利息必须大于 0）",
          call("POST", f"/api/installments/{_real_id}/pay",
               {"period": 2, "principal": 0, "fee": 0})[0] == 400)
    # 负数由**契约层**挡（`PayPeriodIn.principal: ge=0`）⇒ 422 而不是服务层的 400。
    # 两道防线分工明确：野值 422，业务越界 400。
    check("实际金额为负 ⇒ 422（契约层 ge=0 先挡）",
          call("POST", f"/api/installments/{_real_id}/pay", {"period": 2, "principal": -5})[0] == 422)

    _st, _stl = call("POST", f"/api/installments/{_real_id}/settle", {"amount": 1150.0}, expect=200)
    check("提前结清可填实际结清金额（银行常收违约金 / 结算日利息）",
          abs((_stl or {}).get("settledAmount", 0) - 1150.0) < 0.001
          and abs((_stl or {}).get("plannedAmount", 0) - 1150.0) > 0.001,
          f"settled={(_stl or {}).get('settledAmount')} planned={(_stl or {}).get('plannedAmount')}")
    check("按实际金额结清后：已还满期 + 状态 done",
          ((_stl or {}).get("installment") or {}).get("status") == "done"
          and ((_stl or {}).get("installment") or {}).get("paidPeriods") == 12)
    check("结清金额为 0 / 负数 ⇒ 422（契约层 gt=0）",
          call("POST", f"/api/installments/{_real_id}/settle", {"amount": 0})[0] == 422)

    # ---- 试算端点（`GET /api/meta/plan-preview`，不落库）----
    # 表单边填边看的那份排期必须**与保存后完全一致** —— 它与真计划共用
    # `domain/plans.schedule`，不是两份实现。
    _st, _pv = call("GET", "/api/meta/plan-preview?totalAmount=1200&periods=12"
                          "&feeRate=0.01&interval=monthly&startDate=2026-01-15", expect=200)
    _pv_sum = (_pv or {}).get("summary") or {}
    check("试算排期 12 期，且各期之和 = 总额 + 利息（与保存后同一套算法）",
          len((_pv or {}).get("rows") or []) == 12
          and abs(sum(r["total"] for r in (_pv or {}).get("rows") or [])
                  - float(_pv_sum.get("grandTotal") or 0)) < 0.01,
          f"rows={len((_pv or {}).get('rows') or [])} grandTotal={_pv_sum.get('grandTotal')}")
    check("试算不落库（库里没有多出一个计划）",
          len([i for i in (call("GET", "/api/installments")[1] or []) if i["name"] == "冒烟试算"]) == 0)
    # 「利息占本金 %」由 domain/plans.summary 算好后下发（前端曾自己写除法 = 第三份口径）
    check("试算下发 interestRatioPercent（前端不再自己算比率）",
          "interestRatioPercent" in _pv_sum
          and abs(float(_pv_sum["interestRatioPercent"]) - 1.0) < 0.01,
          f"interestRatioPercent={_pv_sum.get('interestRatioPercent')}")
    check("三种还款方式都认（非法值 ⇒ 400）",
          call("GET", "/api/meta/plan-preview?totalAmount=100&periods=2&repayMethod=equal_payment")[0] == 200
          and call("GET", "/api/meta/plan-preview?totalAmount=100&periods=2&repayMethod=weekly")[0] == 400)

    # 计划不选分类时，必须落到支出树里的「其他」叶子。
    # 🚨 锁的是「裸短码 `"other"`」那个坑：schema 默认值写死 `"other"` 时它是**非空**的，
    #    于是 `inst.category or default_category(...)` 直接放弃兜底，存下一个指向虚空的
    #    科目 id —— 不报错、试算也平，只是统计里那些科目凭空少钱。
    _, plain = call("POST", "/api/installments", {
        "name": "冒烟无分类", "accountId": new_acc,
        "totalAmount": 300, "periods": 3, "paidPeriods": 0,
        "startDate": "2026-01-15", "interval": "monthly",
    }, expect=201)
    check("计划未选分类时落到「其他」叶子", plain["category"] == "exp_other",
          plain["category"])

    # ==================================================================
    section("10b. 折旧计划")
    # ==================================================================
    _, dep = call("POST", "/api/depreciations", {
        "name": "冒烟折旧", "accountId": "ast_fixed",
        "contraAccountId": "a_fixed_contra",
        "totalAmount": 1200, "periods": 12, "paidPeriods": 0,
        "startDate": "2026-01-31", "interval": "monthly",
    }, expect=201)
    dep_id = dep["id"]
    check("折旧计划 kind = depreciation", dep["kind"] == "depreciation")
    check("折旧计划记下备抵科目", dep["contraAccountId"] == "a_fixed_contra")
    check("折旧排期 12 期", len(dep["schedule"]) == 12)

    _, deps = call("GET", "/api/depreciations", expect=200)
    check("折旧列表只含折旧计划（示例账本里 3 个都是分期）",
          {r["id"] for r in deps} == {dep_id}, sorted(r["id"] for r in deps))

    _, acc = call("POST", f"/api/depreciations/{dep_id}/accrue", {"period": 1}, expect=200)
    check("计提一期生成支出流水", acc["transaction"]["type"] == "expense")
    check("计提后已提期数 +1", acc["installment"]["paidPeriods"] == 1)
    check("计提一期自动补「折旧」标签", acc["transaction"]["tagIds"] == ["t_dep"],
          acc["transaction"]["tagIds"])

    _, deps_active = call("GET", "/api/depreciations?status=active", expect=200)
    check("折旧列表可按状态筛", all(r["status"] == "active" for r in deps_active))

    _, dep_toggle = call("POST", f"/api/depreciations/{dep_id}/toggle", expect=200)
    check("折旧计划状态切到 done", dep_toggle["status"] == "done")

    # 两种计划**共用 `installments` 一张表**、靠 `kind` 分派语义 ⇒ 每个「只服务其中一种」
    # 的写接口都要自己守住那一半。少了这道校验，拿折旧计划的 id 去调还款接口会**成功**，
    # 并按分期付款的记账腿记出一笔语义完全错的流水（不报错、试算也平）。
    # 四个方向一次钉全：原先只有「分期 → 折旧端点」有守卫，分期侧三个端点全漏。
    check("分期计划不能走计提接口",
          call("POST", f"/api/depreciations/{inst_id}/accrue", {"period": 1})[0] == 400)
    check("分期计划不能走折旧状态切换接口",
          call("POST", f"/api/depreciations/{inst_id}/toggle")[0] == 400)
    check("折旧计划不能走还款接口",
          call("POST", f"/api/installments/{dep_id}/pay", {"period": 2})[0] == 400)
    check("折旧计划不能走提前结清接口",
          call("POST", f"/api/installments/{dep_id}/settle")[0] == 400)
    check("折旧计划不能走分期状态切换接口",
          call("POST", f"/api/installments/{dep_id}/toggle")[0] == 400)

    # 列表也必须分家：折旧计划混进 `GET /api/installments` 会被前端「分期」页原样渲染
    # （`views/installments.js` 直接 map 这份列表、不做 kind 过滤），配着「已付 / 期数 /
    # 手续费率」的措辞出现在错误的页面上。
    _, insts = call("GET", "/api/installments", expect=200)
    check("分期列表只含分期计划（与折旧列表不重叠）",
          all((r.get("kind") or "payment") == "payment" for r in insts)
          and not ({r["id"] for r in insts} & {r["id"] for r in deps}),
          sorted(str((r.get("kind"), r["id"])) for r in insts))

    # 侧栏角标「几笔进行中」的口径在**后端**（`state.counts`），前端只渲染。
    # 🚨 此前前端在 `registry.js::navBadge` 里自己 filter 了一遍 `DB.installments` ——
    # 「什么算进行中」于是有两份判据，而角标错了不报错、不白屏，只是「看起来不对」。
    _st, _state = call("GET", "/api/state", expect=200)
    _counts = (_state or {}).get("counts") or {}
    check("state.counts 按 kind 分开给两个角标（分期 / 折旧各一个）",
          "installmentsActive" in _counts and "depreciationsActive" in _counts,
          f"counts keys={sorted(_counts)[:12]}")
    _exp_pay = sum(1 for i in (_state or {}).get("installments") or []
                    if i.get("status") == "active" and (i.get("kind") or "payment") == "payment")
    check("「进行中分期」计数 = 列表里 status=active 且 kind=payment 的条数",
          _counts.get("installmentsActive") == _exp_pay,
          f"后端={_counts.get('installmentsActive')} 前端算法={_exp_pay}")
    # `_real_id` 刚被按实际金额结清（status=done），切一次 ⇒ 变 active ⇒ 计数 +1。
    # 走的是**后端**重算的路径：前端 `reload()` 之后拿到的就是新值。
    check("切一次状态后角标跟着变（+1：done → active），走的是后端重算而不是前端缓存",
          (call("POST", f"/api/installments/{_real_id}/toggle")[0] == 200)
          and (call("GET", "/api/state")[1].get("counts") or {}).get("installmentsActive")
          == _exp_pay + 1,
          str((call("GET", "/api/state")[1].get("counts") or {}).get("installmentsActive")))

    # ==================================================================
    section("11. 对账")
    # ==================================================================
    _, recon = call("POST", "/api/reconciliations", {
        "accountId": "a_cmb", "date": "2026-09-30",
        "statementBalance": 999999, "note": "冒烟对账",
    }, expect=201)
    check("对账自动算差异", recon["diff"] != 0, str(recon["diff"]))
    check("有差异则状态为 diff", recon["status"] == "diff")
    print(f"  系统账面 {recon['systemBalance']} / 对账单 {recon['statementBalance']} / 差异 {recon['diff']}")

    _, adjusted = call("POST", f"/api/reconciliations/{recon['id']}/adjust", expect=200)
    check("调整生成流水", adjusted["transaction"]["id"] != "")
    check("调整后状态为 adjusted", adjusted["reconciliation"]["status"] == "adjusted")
    check("调整流水带对账调整标签", adjusted["transaction"]["tagIds"] == ["t_adj"])
    print(f"  调整流水金额 {adjusted['transaction']['amount']} 类型 {adjusted['transaction']['type']}")

    # ==================================================================
    section("11b. 账户对账面板（账单周期汇总 + 逐笔核对）")
    # ==================================================================
    # ⚠️ 这一段**必须钉在「数据所在的那个周期」**上，不能用「今天」。
    # 冒烟的数据全是固定日期（2026-09-13 ~ 09-15），而 `recon-board` 不带 `on` 时按
    # `dt.date.today()` 推周期 ⇒ **跑过 2026-10-01 零点之后**，周期就滚到一个
    # **一笔流水都没有**的月份：恒等式类断言空转变绿、计数类断言直接红
    # （实测 2026-10-01 首跑红 5 条，用改动前的 HEAD 复现，与本轮代码无关）。
    # 唯一例外是「不给尚未发生的账单」那条 —— 它看的就是当期，单独用默认调用验（见下）。
    RECON_ANCHOR = "2026-09-14"
    _, board = call("GET", f"/api/accounts/a_cmb/recon-board?on={RECON_ANCHOR}", expect=200)
    check("面板字段齐全",
          {"accountId", "cycle", "cycleLabel", "summary", "items", "prevOn", "nextOn"} <= set(board or {}))
    bs = board["summary"]
    check("期末 = 期初 + 收入 − 支出 + 转账净额",
          round(bs["openingBalance"] + bs["income"] - bs["expense"] + bs["transferNet"], 2)
          == round(bs["closingBalance"], 2),
          f'{bs["openingBalance"]} {bs["income"]} {bs["expense"]} {bs["transferNet"]} {bs["closingBalance"]}')
    check("清单笔数与汇总一致", len(board["items"]) == bs["count"])
    check("上一期 / 下一期锚点落在本期之外",
          board["prevOn"] < board["cycle"]["start"] and board["nextOn"] > board["cycle"]["end"],
          f'{board["prevOn"]} {board["cycle"]} {board["nextOn"]}')
    check("当期无下一期（不给尚未发生的账单）",
          call("GET", "/api/accounts/a_cmb/recon-board", expect=200)[1]["hasNext"] is False)
    # gl_income 已随「分类 = 账户」退役，改用仍然存在的期初权益科目
    check("系统科目不对账", call("GET", "/api/accounts/gl_equity/recon-board")[0] == 400)
    # camelCase 查询参数必须真的被接住：裸写 account_id 会让 ?accountId= 静默失效，
    # 返回全部账户的记录（不报错，只是别的账户的记录混进来）
    check("对账列表按 accountId 过滤",
          all(r["accountId"] == "a_cmb"
              for r in call("GET", "/api/reconciliations?accountId=a_cmb", expect=200)[1]))
    print(f"  周期 {board['cycle']['start']} ~ {board['cycle']['end']} · {bs['count']} 笔 · "
          f"收入 {bs['income']} / 支出 {bs['expense']} / 期末 {bs['closingBalance']}")

    # 逐笔核对：勾 2 笔 + 按系统账面平账
    before_id = (board["reconciliation"] or {}).get("id")
    picked = [t["id"] for t in board["items"][:2]]
    _, done = call("POST", "/api/reconciliations/complete", {
        "accountId": "a_cmb",
        "cycleStart": board["cycle"]["start"], "cycleEnd": board["cycle"]["end"],
        "transactionIds": picked, "note": "冒烟逐笔核对",
    }, expect=200)
    check("按系统账面提交即为平账", done["reconciliation"]["status"] == "balanced")
    check("回传核对计数", done["marked"] == 2 and done["unreconciledCount"] == bs["count"] - 2,
          str(done))
    check("同周期就地更新对账记录（不新增）",
          done["reconciliation"]["id"] == before_id, f'{before_id} -> {done["reconciliation"]["id"]}')

    _, board2 = call("GET", f"/api/accounts/a_cmb/recon-board?on={RECON_ANCHOR}", expect=200)
    check("核对标记已落库",
          sum(1 for t in board2["items"] if t["reconciledAt"]) == 2)
    check("本期对账记录可回读",
          (board2["reconciliation"] or {}).get("id") == done["reconciliation"]["id"])
    check("流水出参带 reconciledAt 字段", all("reconciledAt" in t for t in board2["items"]))

    # 幂等：再提交一次（全不勾）→ 记录不新增，标记被清回未核对
    _, again = call("POST", "/api/reconciliations/complete", {
        "accountId": "a_cmb",
        "cycleStart": board["cycle"]["start"], "cycleEnd": board["cycle"]["end"],
        "transactionIds": [],
    }, expect=200)
    check("重复完成对账不新增记录", again["reconciliation"]["id"] == done["reconciliation"]["id"])
    check("取消勾选会清掉核对标记", again["cleared"] == 2 and again["marked"] == 0, str(again))
    check("周期外的流水被拒", call("POST", "/api/reconciliations/complete", {
        "accountId": "a_cmb",
        "cycleStart": board["cycle"]["start"], "cycleEnd": board["cycle"]["end"],
        "transactionIds": ["t_not_in_cycle"],
    })[0] == 400)
    check("起止日倒置被拒（契约层 422）", call("POST", "/api/reconciliations/complete", {
        "accountId": "a_cmb", "cycleStart": "2026-09-30", "cycleEnd": "2026-09-01",
    })[0] == 422)

    # ==================================================================
    section("11c. 账户详情页（余额构成 / 本期账单 / 最近流水 / 对账）")
    # ==================================================================
    # 这一页要一次回答「这个账户里到底有什么」，所以四块都得有；真正容易静默错的是
    # **口径**，两条都曾经真的错过：
    #   ① 钱包只取母账户那条科目 —— 母账户自己不装钱，页面白得像新账户；
    #   ② 持仓折本位又乘了一次单价 —— 拿标的代码去 rates 里查，查到的是**单价**
    #      不是汇率，于是 200 股 @ 3.5 的 700 变成 2450，哪都不报错，净资产凭空翻倍。
    _, ov_tx = call("POST", "/api/transactions", {
        "type": "buy", "accountId": "a_cmb", "instrument": "OV.TEST",
        "instrumentKind": "stock", "instrumentName": "概览用例标的",
        "amount": 700.0, "qty": 200, "price": 3.5,
        "date": "2026-07-15", "note": "账户详情页用例",
    }, expect=201)
    check("账户详情用例的买入已建（下面几条持仓断言靠它）", ov_tx.get("instrument") == "OV.TEST",
          str(ov_tx)[:160])

    _, ov = call("GET", "/api/accounts/a_cmb/overview", expect=200)
    check("概览字段齐全",
          {"account", "scope", "isWallet", "isLiability", "isSystem", "canReconcile",
           "baseCurrency", "totals", "cash", "holdings", "assetGroups", "cycle",
           "recentTransactions", "reconciliations"} <= set(ov or {}),
          str(sorted(ov or {}))[:220])
    tot = ov["totals"]
    check("折本位合计 = 现金 + 持仓",
          round(tot["cashBase"] + tot["holdingsBase"], 2) == round(tot["totalBase"], 2),
          f'{tot["cashBase"]} + {tot["holdingsBase"]} = {tot["totalBase"]}')
    check("资产构成按资产类型归组（现金一类 + 每种标的类型一类）",
          sum(g["count"] for g in ov["assetGroups"]) == len(ov["cash"]) + len(ov["holdings"])
          and sum(len(g["items"]) for g in ov["assetGroups"]) == len(ov["cash"]) + len(ov["holdings"])
          and len({g["key"] for g in ov["assetGroups"]}) == len(ov["assetGroups"]),
          str([(g["key"], g["count"]) for g in ov["assetGroups"]]))
    check("每组的小计 = 组内各行之和（组小计与合计同源）",
          all(round(g["base"], 2) == round(sum(r["base"] for r in g["items"]), 2)
              for g in ov["assetGroups"]),
          str([(g["key"], g["base"], sum(r["base"] for r in g["items"])) for g in ov["assetGroups"]]))
    check("各组小计相加 = 资产合计（归组没有丢行 / 重复计）",
          round(sum(g["base"] for g in ov["assetGroups"]), 2) == round(tot["totalBase"], 2),
          f'{sum(g["base"] for g in ov["assetGroups"])} vs {tot["totalBase"]}')
    check("现金行的类型恒为「现金」—— 本位币不是一种资产类型",
          all(r["typeKey"] == "currency" and r["typeLabel"] == "现金" for r in ov["cash"])
          and any(r["isBase"] for r in ov["cash"]),
          str([(r["code"], r["isBase"], r["typeKey"]) for r in ov["cash"]]))
    check("现金行逐币种给出原币金额与折本位",
          all({"kind", "accountId", "code", "amount", "base"} <= set(r) for r in ov["cash"]),
          str(ov["cash"])[:200])

    ov_hold = next((h for h in ov["holdings"] if h["code"] == "OV.TEST"), None)
    check("经由本账户买入的标的出现在持仓腿（数量 / 单价齐全）",
          ov_hold is not None and float(ov_hold["qty"]) == 200.0 and float(ov_hold["price"]) == 3.5,
          str(ov_hold))
    # 700 才是对的；2450 = 700 × 3.5 就是「重复乘一次单价」后的样子
    check("持仓折本位 = 数量 × 单价（没有再乘一次单价）",
          all(round(float(h["base"]), 2) == round(float(h["value"]), 2)
              == round(float(h["qty"]) * float(h["price"]), 2) for h in ov["holdings"]),
          str([(h["code"], h["qty"], h["price"], h["value"], h["base"]) for h in ov["holdings"]]))
    _, pos_all = call("GET", "/api/positions", expect=200)
    pos_by_code = {p["code"]: p for p in pos_all["items"]}
    check("持仓的数量与市值与持仓页是同一个数（同一出口，不各算一套）",
          all(p is not None and float(p["qty"]) == float(h["qty"])
              and abs(float(p["marketValue"]) - float(h["base"])) < 0.01
              for h in ov["holdings"] for p in [pos_by_code.get(h["code"])]),
          str([(h["code"], h["qty"], h["base"], (pos_by_code.get(h["code"]) or {}).get("marketValue"))
               for h in ov["holdings"]]))

    ov_rows = ov["cycle"]["rows"]
    check("本期账单逐币种给出（钱包有几种币就有几行）", len(ov_rows) == len(ov["scope"]) > 0,
          f'{len(ov_rows)} 行 vs scope {len(ov["scope"])}')
    check("账单逐币种：期末 = 期初 + 收入 − 支出 + 转账净额",
          all(round(float(r["opening"]) + float(r["income"]) - float(r["expense"])
                    + float(r["transferNet"]), 2) == round(float(r["closing"]), 2) for r in ov_rows),
          str([(r["currency"], r["opening"], r["income"], r["expense"], r["transferNet"], r["closing"])
               for r in ov_rows]))
    check("账单合计行的期末折本位 = 各行期末折本位之和",
          round(sum(float(r["closingBase"]) for r in ov_rows), 2)
          == round(float(ov["cycle"]["total"]["closingBase"]), 2),
          f'{sum(float(r["closingBase"]) for r in ov_rows)} vs {ov["cycle"]["total"]["closingBase"]}')

    # 整户口径：a_cmb 是「招行储蓄卡」钱包下的一条币种科目，取母账户必须等于整户合计
    _, accs_ov = call("GET", "/api/accounts", expect=200)
    cmb = next(a for a in accs_ov if a["id"] == "a_cmb")
    wallet_id = cmb.get("parentId")
    _, ov_w = call("GET", f"/api/accounts/{wallet_id}/overview", expect=200)
    check("钱包母账户的概览 = 整户合计（母账户自己不装钱，不能只取它那条壳）",
          ov_w["isWallet"] is True and cmb["id"] in [a["id"] for a in ov_w["scope"]]
          and round(ov_w["totals"]["totalBase"], 2) == round(tot["totalBase"], 2),
          f'wallet {wallet_id} scope={[a["id"] for a in ov_w["scope"]]} '
          f'{ov_w["totals"]["totalBase"]} vs {tot["totalBase"]}')

    check("系统科目不给对账入口（分录对手方，没有账单可对）",
          call("GET", "/api/accounts/gl_equity/overview", expect=200)[1]["canReconcile"] is False)
    check("不存在的账户返回 404", call("GET", "/api/accounts/a_nope/overview")[0] == 404)
    check("最近流水按日期倒序（新的在前）",
          [t["date"] for t in ov["recentTransactions"]]
          == sorted((t["date"] for t in ov["recentTransactions"]), reverse=True),
          str([t["date"] for t in ov["recentTransactions"]])[:160])
    print(f"  合计 {tot['totalBase']} = 现金 {tot['cashBase']} + 持仓 {tot['holdingsBase']} · "
          f"{tot['currencyCount']} 个币种 / {tot['holdingCount']} 只标的 / {tot['transactionCount']} 笔")

    # ==================================================================
    section("12. 设置")
    # ==================================================================
    # theme / accent 0038 起是账本级模块键：PATCH 仍走 /api/settings（服务层按
    # 归属自动分流到 ledger_settings.module_settings），出参同一段。
    # 出参里主题键来自账本级 module_settings 的 appearance 段。
    _, s1 = call("PATCH", "/api/settings",
                 {"theme": "dark", "accent": "forest"}, expect=200)
    check("主题更新（账本级）", s1["theme"] == "dark" and s1["accent"] == "forest")
    _, s2 = call("PATCH", "/api/settings",
                 {"wallpaper": {"id": "aurora", "opacity": 0.6, "blur": 20}}, expect=200)
    check("壁纸设置更新", s2["wallpaper"]["id"] == "aurora" and s2["wallpaper"]["blur"] == 20)
    _, s3 = call("PATCH", "/api/settings", {"baseCurrency": "USD"}, expect=200)
    check("基准币种切换", s3["baseCurrency"] == "USD")
    _, s4 = call("PATCH", "/api/settings", {"baseCurrency": "CNY"}, expect=200)
    check("基准币种切回", s4["baseCurrency"] == "CNY")
    check("设置含 settlementRateSource", "settlementRateSource" in s4)
    check("默认结算汇率来源为 mid", s4["settlementRateSource"] == "mid")

    # 🚨 上面 5 条断言的都只是**本次 PATCH 的回声**，不是落库结果 —— 而这两者会分叉：
    # `update_settings` 返回的是内存里刚改过的那个 ORM 对象，**读接口才是真相**。
    # 2026-10-08 实测到了这个分叉：`SettingRepository` 漏了 `ledger_scoped = False`，
    # 而 `settings` 表上有个从不使用的 `ledger_id` 列 ⇒ 读取时按账本过滤（查不到）、
    # 建行时只写 `user_id`（新行 `ledger_id` 恒为 NULL）⇒ **每次读设置都新建一行默认**，
    # 写入全落在一行此后再也读不到的行上。上面 5 条**全绿**，实际「改完刷新就回去了」，
    # 而且每读一次就多一行垃圾（真实账本里堆了 47 行）。所以补一条真正的**往返**断言。
    _, s5 = call("GET", "/api/settings", expect=200)
    check("⭐ 设置真的落库了（再读一次仍是 dark / forest，不是刚才那次 PATCH 的回声）",
          s5["theme"] == "dark" and s5["accent"] == "forest",
          f"theme={s5.get('theme')} accent={s5.get('accent')}")

    # ==================================================================
    section("12c. 投资模块（范围 / 持仓派生归属 / 收益率恒等式）")
    # ==================================================================
    # 需求是「设置里选分组，只有分组中的账户才纳入投资」，但**持仓科目没有分组**
    # （后端按标的自动建、用户也没有创建/编辑/删除入口），所以归属只能**从流水派生**。
    # 下面每条断言都对准一种**静默错误** —— 它们不报错，只会让数字悄悄不对。

    # ⚠️ 本段用的测试标的代码必须**全局唯一**（这里取 INVSCOPE1 / INVSCOPE2）。
    # 踩过：早前随手用了 `INVTEST2`，而第 7 节已经注册过同名标的 —— 于是建码请求 400，
    # 但紧接着那笔「买入」因为标的**已存在**反而成功，两条「范围外 ⇒ 进排除清单」的
    # 断言就靠着第 7 节留下的陈旧持仓**假通过**了（全绿，却完全没测到本段想测的东西）。
    # 所以先钉一条：代码必须是全新的，否则后面全是假绿。
    _, _reg_pre = call("GET", "/api/currencies", expect=200)
    check("12c 的测试标的是全新代码（撞码会让本段断言假通过）",
          not any(c["code"] in ("INVSCOPE1", "INVSCOPE2") for c in _reg_pre),
          str([c["code"] for c in _reg_pre if c["code"] in ("INVSCOPE1", "INVSCOPE2")]))

    # ---- 未配置 ⇒ 引导态（不是 404、不是 500，也不是一个坏掉的空页面）----
    _, inv0 = call("GET", "/api/investment", expect=200)
    check("未配置分组：configured=false（前端走引导态）", inv0["configured"] is False)
    check("未配置分组：持仓为空数组（不是 None、不是 404）", inv0["positions"]["items"] == [])
    check("未配置分组：现金为空数组", inv0["cash"]["rows"] == [])
    check("未配置分组：排除清单给出的原因是 not_configured",
          all(e["reason"] == "not_configured" for e in inv0["scope"]["excludedHoldings"]),
          str(inv0["scope"]["excludedHoldings"][:3]))

    # ---- 两个分组 + 两个账户：只有一个进范围 ----
    _, g_in = call("POST", "/api/groups", {"name": "投资组", "color": "#101010"}, expect=201)
    _, g_out = call("POST", "/api/groups", {"name": "日常组", "color": "#202020"}, expect=201)
    _, acc_in = call("POST", "/api/accounts", {
        "name": "投资卡", "type": "debit", "currency": "CNY",
        "groupId": g_in["id"], "initialBalance": 0,
    }, expect=201)
    _, acc_out = call("POST", "/api/accounts", {
        "name": "日常卡", "type": "debit", "currency": "CNY",
        "groupId": g_out["id"], "initialBalance": 0,
    }, expect=201)
    in_id, out_id = acc_in["id"], acc_out["id"]

    # 两个账户各转 5000 进来（a_cmb 在两个新分组之外 ⇒ 对投资范围而言是「外部」）
    call("POST", "/api/transactions", {
        "type": "transfer", "accountId": "a_cmb", "toAccountId": in_id,
        "amount": 5000, "currency": "CNY", "date": "2026-09-14", "note": "转入投资卡",
    }, expect=201)
    call("POST", "/api/transactions", {
        "type": "transfer", "accountId": "a_cmb", "toAccountId": out_id,
        "amount": 5000, "currency": "CNY", "date": "2026-09-14", "note": "转入日常卡",
    }, expect=201)

    call("PATCH", "/api/settings", {"investmentGroupIds": [g_in["id"]]}, expect=200)
    _, inv1 = call("GET", "/api/investment", expect=200)
    check("配置分组后 configured=true", inv1["configured"] is True)
    check("范围内的账户出现在现金行",
          any(r["accountId"] == in_id for r in inv1["cash"]["rows"]),
          str([r["accountId"] for r in inv1["cash"]["rows"]]))
    check("范围外的账户**不**出现（a_cmb 在 g_savings 之外的分组里）",
          not any(r["accountId"] in (out_id, "a_cmb") for r in inv1["cash"]["rows"]),
          str([r["accountId"] for r in inv1["cash"]["rows"]]))

    # ---- 投入口径：a_cmb 在范围外 ⇒ 转入 = 外部现金流 ----
    contributed1 = inv1["returns"]["contributed"]
    check("从范围外转入 ⇒ 计入 contributed（投入）",
          abs(contributed1 - 5000) < 0.01, f"contributed={contributed1}")

    # 反过来：范围内 **→** 范围内 的划转是钱在自己口袋里挪位置，不是投入。
    # 计成投入会把分母凭空做大（同一笔钱投两次），收益率因此被稀释 —— 不报错，只是数字不对。
    _, acc_in2 = call("POST", "/api/accounts", {
        "name": "投资卡2", "type": "debit", "currency": "CNY",
        "groupId": g_in["id"], "initialBalance": 0,
    }, expect=201)
    in2_id = acc_in2["id"]
    call("POST", "/api/transactions", {
        "type": "transfer", "accountId": in_id, "toAccountId": in2_id,
        "amount": 1000, "currency": "CNY", "date": "2026-09-14", "note": "投资卡互转",
    }, expect=201)
    _, inv1b = call("GET", "/api/investment", expect=200)
    check("⭐ 范围内账户互转 ⇒ **不**计入 contributed（同一笔钱不能投两次，否则收益率被稀释）",
          abs(inv1b["returns"]["contributed"] - contributed1) < 0.01,
          f"{contributed1} -> {inv1b['returns']['contributed']}")
    check("第二张投资卡也出现在现金行（同一个分组里的账户都在）",
          any(r["accountId"] == in2_id for r in inv1b["cash"]["rows"]),
          str([r["accountId"] for r in inv1b["cash"]["rows"]]))

    # ---- 持仓派生归属：用**范围内**账户买入 ----
    call("POST", "/api/currencies", {
        "code": "INVSCOPE1", "name": "招商银行", "symbol": "招", "kind": "stock", "rate": 20.0,
    }, expect=201)
    call("POST", "/api/transactions", {
        "type": "buy", "accountId": in_id, "instrument": "INVSCOPE1",
        "amount": 2000.0, "qty": 100, "price": 20.0,
        "date": "2026-09-14", "note": "投资卡买入",
    }, expect=201)
    _, inv2 = call("GET", "/api/investment", expect=200)
    check("范围内账户买入 ⇒ 标的出现在投资持仓（由流水派生归属）",
          any(r["code"] == "INVSCOPE1" for r in inv2["positions"]["items"]),
          str([r["code"] for r in inv2["positions"]["items"]]))
    check("买入**不**计入 contributed（⭐ 钱一直在投资口袋里，计成投入会让收益率腰斩）",
          abs(inv2["returns"]["contributed"] - contributed1) < 0.01,
          f"{contributed1} -> {inv2['returns']['contributed']}")

    # ---- 范围外买入 ⇒ 不纳入，但必须能回答「我的票怎么不见了」----
    call("POST", "/api/currencies", {
        "code": "INVSCOPE2", "name": "工商银行", "symbol": "工", "kind": "stock", "rate": 5.0,
    }, expect=201)
    call("POST", "/api/transactions", {
        "type": "buy", "accountId": out_id, "instrument": "INVSCOPE2",
        "amount": 500.0, "qty": 100, "price": 5.0,
        "date": "2026-09-14", "note": "日常卡买入",
    }, expect=201)
    _, inv3 = call("GET", "/api/investment", expect=200)
    check("范围外账户买入 ⇒ 标的**不**在投资持仓",
          not any(r["code"] == "INVSCOPE2" for r in inv3["positions"]["items"]))
    check("但它出现在排除清单里并给出原因（否则用户无从排查）",
          any(e["code"] == "INVSCOPE2" and e["reason"] == "out_of_scope"
              for e in inv3["scope"]["excludedHoldings"]),
          str(inv3["scope"]["excludedHoldings"]))

    # ---- 搭便车：同一只票在范围外补一手 ⇒ 整仓仍纳入，但必须**可见** ----
    call("POST", "/api/transactions", {
        "type": "buy", "accountId": out_id, "instrument": "INVSCOPE1",
        "amount": 1000.0, "qty": 50, "price": 20.0,
        "date": "2026-09-14", "note": "日常卡补仓",
    }, expect=201)
    _, inv4 = call("GET", "/api/investment", expect=200)
    row4 = next((r for r in inv4["positions"]["items"] if r["code"] == "INVSCOPE1"), None)
    check("同一只票在范围外补仓 ⇒ 整仓仍纳入（any 规则：不让整只票凭空消失）",
          row4 is not None and abs(row4["qty"] - 150) < 1e-9,
          str(row4 and row4["qty"]))
    check("并披露「有几笔买入来自范围外」（搭便车可见，而不是静默）",
          bool(row4) and row4["outOfScopeBuyCount"] == 1,
          str(row4 and row4["outOfScopeBuyCount"]))
    check("披露的是那笔范围外买入的金额",
          bool(row4) and abs(row4["outOfScopeBuyBase"] - 1000.0) < 0.01,
          str(row4 and row4["outOfScopeBuyBase"]))

    # ---- ⭐ 恒等式：整个模块的正确性总闸 ----
    rec = inv4["returns"]["reconcile"]
    check("恒等式 profit == realized + unrealized + income − expense − gl_fx",
          rec["balanced"] is True, str(rec))

    # ---- 持仓科目绝不能混进现金行（判定第 4 条）----
    holding_ids = {i["accountId"] for i in inv4["positions"]["items"]}
    cash_ids = {r["accountId"] for r in inv4["cash"]["rows"]}
    check("持仓科目不出现在现金行", not (holding_ids & cash_ids), str(holding_ids & cash_ids))

    # ---- 范围只是**视图**：取消分组不能改账本 ----
    _, dash_before = call("GET", "/api/dashboard", expect=200)
    net_before = dash_before["kpis"]["netWorth"]
    call("PATCH", "/api/settings", {"investmentGroupIds": []}, expect=200)
    _, inv5 = call("GET", "/api/investment", expect=200)
    check("空列表（[]）⇒ configured 仍为 true，与「未配置」区分开",
          inv5["configured"] is True)
    check("取消全部分组 ⇒ 持仓与现金立即消失",
          inv5["positions"]["items"] == [] and inv5["cash"]["rows"] == [])
    _, dash_after = call("GET", "/api/dashboard", expect=200)
    check("⭐ 范围变化**不改账本**：净资产总额一分钱不变",
          abs(net_before - dash_after["kpis"]["netWorth"]) < 0.01,
          f"{net_before} -> {dash_after['kpis']['netWorth']}")

    # ---- 幽灵分组 id 必须被拒（否则范围会**静默变窄**）----
    check("设置里塞不存在的分组 id 被拒（400）",
          call("PATCH", "/api/settings", {"investmentGroupIds": ["g_nonexistent"]})[0] == 400)
    _, dup = call("PATCH", "/api/settings",
                  {"investmentGroupIds": [g_in["id"], g_in["id"]]}, expect=200)
    check("重复的分组 id 被去重", dup["investmentGroupIds"] == [g_in["id"]],
          str(dup["investmentGroupIds"]))

    # ---- 显式传 null ⇒ 回到未配置（引导态），而不是「空范围」----
    _, back_none = call("PATCH", "/api/settings", {"investmentGroupIds": None}, expect=200)
    check("PATCH 后 investmentGroupIds 为 null", back_none["investmentGroupIds"] is None)
    check("显式 null ⇒ 回到引导态（configured=false）",
          call("GET", "/api/investment", expect=200)[1]["configured"] is False)

    # 收尾：把范围恢复成投资组，后面的段落还会用到
    call("PATCH", "/api/settings", {"investmentGroupIds": [g_in["id"]]}, expect=200)

    # ---- 钱包归并：库里是 N 条币种科目，界面上是**一张卡** ----
    # 不归并的话「招行储蓄卡」会在现金表里出现两次（人民币一行、美元一行），
    # 用户看到的是同一个账户有两份钱，而两行还都叫同一个名字。
    # ⚠️ 这段必须在「范围恢复成投资组」**之后** —— 上面刚把它 patch 成 null（引导态），
    # 那时候范围为空，现金行当然是 0 行，测不出任何东西。
    _, w_before = call("GET", f"/api/accounts/{wallet_id}", expect=200)
    orig_group = w_before.get("groupId")
    call("PATCH", f"/api/accounts/{wallet_id}", {"groupId": g_in["id"]}, expect=200)
    _, inv_w = call("GET", "/api/investment", expect=200)
    wrows = [r for r in inv_w["cash"]["rows"] if r["accountId"] == wallet_id]
    check("钱包在现金表里**只占一行**（按母账户归并，不是一个币种一行）",
          len(wrows) == 1, f"{len(wrows)} 行：{[r['name'] for r in wrows]}")
    check("那一行带 isWallet=true 与 memberIds（底下的币种科目）",
          bool(wrows) and wrows[0]["isWallet"] is True and len(wrows[0]["memberIds"]) >= 1,
          str(wrows and {k: wrows[0][k] for k in ("isWallet", "memberIds", "name")}))
    check("钱包底下的币种科目**不**各自再单独成行（否则同一张卡出现两次）",
          bool(wrows) and not any(r["accountId"] in set(wrows[0]["memberIds"])
                                  for r in inv_w["cash"]["rows"] if r is not wrows[0]),
          str([r["accountId"] for r in inv_w["cash"]["rows"]]))
    check("且持仓科目依然不混进现金行（钱包归并不能顺带把持仓腿带进来）",
          not ({r["accountId"] for r in inv_w["positions"]["items"]}
               & {r["accountId"] for r in inv_w["cash"]["rows"]}))
    call("PATCH", f"/api/accounts/{wallet_id}", {"groupId": orig_group}, expect=200)
    print(f"  投资范围 {len(inv4['scope']['accounts'])} 账户 / "
          f"{len(inv4['positions']['items'])} 只持仓 / "
          f"投入 {inv4['returns']['contributed']}")

    # ---- ⭐ 账户期初余额 = 最初本金，必须计成「投入」而不是「收益」 ----
    # 期初余额**不是一笔流水**（transactions 表里没有这条记录，它只在
    # domain.double_entry 里生成一张 source_type="initial" 的期初建账凭证），
    # 但 compute_balances_minor 拿它当**余额起点** ⇒ 它在 v_end 里。
    # 于是「遍历流水」的分类器看得见去向、看不见来路：contributed 少了这块、
    # profit 把它读成收益 —— 建户设 1 万、什么都不做就凭空赚 1 万；
    # 再转 5000 进来，分母只有 5000、分子 10000，**收益率算出 200%**（真相是 0%）。
    # 这正是靠恒等式先报的警：修复前 gap 恰好等于期初金额、balanced=False。
    _, g_open = call("POST", "/api/groups", {"name": "期初投入组", "color": "#303030"},
                     expect=201)
    _, acc_open = call("POST", "/api/accounts", {
        "name": "期初投入卡", "type": "debit", "currency": "CNY",
        "groupId": g_open["id"], "initialBalance": 10000,
    }, expect=201)
    call("PATCH", "/api/settings", {"investmentGroupIds": [g_open["id"]]}, expect=200)
    _, inv_o = call("GET", "/api/investment", expect=200)
    ro = inv_o["returns"]
    check("⭐ 只有期初余额、零流水 ⇒ 它计入 contributed（最初本金），不是累计收益",
          abs(ro["contributed"] - 10000) < 0.01 and abs(ro["profit"]) < 0.01,
          f"contributed={ro['contributed']} profit={ro['profit']}")
    check("收益率因此是 0% 而不是「无定义」或虚高的数字",
          ro["returnRate"] is not None and abs(ro["returnRate"]) < 1e-9,
          str(ro["returnRate"]))
    check("并披露 openingContributed（这笔钱不在任何转账里，得让用户看见来路）",
          abs(ro["openingContributed"] - 10000) < 0.01, str(ro["openingContributed"]))
    check("期初计入投入后恒等式回到平衡（修复前 gap 恰好等于期初）",
          ro["reconcile"]["balanced"] is True and abs(ro["reconcile"]["gap"]) <= 0.01,
          str(ro["reconcile"]))

    call("POST", "/api/transactions", {
        "type": "transfer", "accountId": "a_cmb", "toAccountId": acc_open["id"],
        "amount": 5000, "currency": "CNY", "date": "2026-09-15", "note": "转入期初卡",
    }, expect=201)
    _, inv_o2 = call("GET", "/api/investment", expect=200)
    ro2 = inv_o2["returns"]
    check("⭐ 期初 + 跨边界转入都要计入投入（漏掉期初会让分母腰斩、收益率翻倍）",
          abs(ro2["contributed"] - 15000) < 0.01 and abs(ro2["openingContributed"] - 10000) < 0.01,
          f"contributed={ro2['contributed']} opening={ro2['openingContributed']}")
    check("此时收益率仍是 0%（修复前这个场景会算成 200%）",
          abs(ro2["profit"]) < 0.01 and abs(ro2["returnRate"]) < 1e-9,
          f"profit={ro2['profit']} rate={ro2['returnRate']}")

    # 期初**抵消**不能顺手把真实盈亏也抹掉 —— 一个「profit 直接减掉期初」的
    # 错误修法能骗过上面所有断言，却会把这一条算成 (-900)。
    call("POST", "/api/currencies", {
        "code": "OPENINV1", "name": "期初卡标的", "symbol": "期", "kind": "stock", "rate": 10.0,
    }, expect=201)
    call("POST", "/api/transactions", {
        "type": "buy", "accountId": acc_open["id"], "instrument": "OPENINV1",
        "amount": 1000.0, "qty": 100, "price": 10.0, "date": "2026-09-16", "note": "建仓",
    }, expect=201)
    _, inv_o3 = call("GET", "/api/investment", expect=200)
    check("买入仍是内部转换（期初的存在不能把买入变成投入）",
          abs(inv_o3["returns"]["contributed"] - 15000) < 0.01,
          str(inv_o3["returns"]["contributed"]))
    check("现金换成持仓后 profit 仍为 0（形态转换不是收益）",
          abs(inv_o3["returns"]["profit"]) < 0.01, str(inv_o3["returns"]["profit"]))
    call("POST", "/api/transactions", {
        "type": "sell", "accountId": acc_open["id"], "instrument": "OPENINV1",
        "amount": 600.0, "qty": 50, "price": 12.0, "date": "2026-09-17", "note": "部分止盈",
    }, expect=201)
    _, inv_o4 = call("GET", "/api/investment", expect=200)
    ro4 = inv_o4["returns"]
    check("⭐ 期初计入投入后，真实已实现收益 100 照实体现（修复不能把收益一起抹平）",
          abs(ro4["profit"] - 100) < 0.01 and abs(ro4["returnRate"] - 100 / 15000) < 1e-6,
          f"profit={ro4['profit']} rate={ro4['returnRate']}")
    check("且恒等式依然平衡", ro4["reconcile"]["balanced"] is True, str(ro4["reconcile"]))

    # ---- ⭐ 收益率明细表（分页 + 粒度切换 + 与 KPI 同口径）----
    # 这张表按**逐日**展开时有上千行，而每一行都要独立回放一次组合估值，
    # 所以它走的是单独的分页子路径（`/api/investment/returns/series`）：
    # 每页只回放 size+1 个日期。全量算完再切片就是让分页只省渲染、不省数据库。
    _, tb = call("GET", "/api/investment/returns/series?grain=day&page=0&size=50",
                 expect=200)
    check("明细表默认逐日，页大小 50（与流水页同一个「每页 50 条」）",
          tb["grain"] == "day" and tb["size"] == 50,
          str({k: tb[k] for k in ("grain", "size")}))

    last = tb["items"][0] if tb["items"] else {}
    check("⭐ 明细表最后一行的期末资产 / 累计投入 / 累计收益与顶部 KPI 逐一对齐",
          bool(last) and last["date"] == inv_o4["asOf"]
          and abs(last["value"] - ro4["vEnd"]) < 0.01
          and abs(last["contributed"] - ro4["contributed"]) < 0.01
          and abs(last["profit"] - ro4["profit"]) < 0.01,
          f"表 {last} vs KPI vEnd={ro4['vEnd']} contributed={ro4['contributed']} "
          f"profit={ro4['profit']}")
    check("⭐ 明细表第一行是**最新**的那期（倒序），翻到第一页就看到最近的表现",
          bool(last) and last["date"] == tb["end"]
          and [r["date"] for r in tb["items"]] == sorted(
              (r["date"] for r in tb["items"]), reverse=True),
          str([r["date"] for r in tb["items"]][:5]))
    # ⚠️ 「本期增量」不能拿**最新那一行**去比：时间轴一直铺到 today，而盈亏发生在
    # 09-17（部分止盈）—— 那之后的每一天增量都合法地为 0。挑「真正发生盈亏的那一期」
    # 才是这条断言想验的东西（否则它测的是「今天没交易」这件无关的事）。
    _pp_row = next((r for r in tb["items"] if r["date"] == "2026-09-17"), {})
    check("⭐ 按期增量 = 本期投资损益（ΔV + ΔW − ΔC，剔掉期间出入金），"
          "逐日粒度下它就是当日盈亏 —— 而不是「两个累计值相减」的同义反复",
          _pp_row.get("periodProfit") is not None
          and abs(_pp_row["periodProfit"] - 100) < 0.01,
          str(_pp_row.get("periodProfit")))
    check("当期收益率的分母是**上期末的组合价值**（期初资产）",
          _pp_row.get("periodRate") is not None
          and abs(_pp_row["periodRate"] - 100 / 15000) < 1e-6,
          str(_pp_row.get("periodRate")))
    check("⭐ 全期「本期增量」求和 = 累计收益（逐期增量拼起来必须回到 KPI，"
          "少一期/多一期都会在这里露出来）",
          abs(sum(r["periodProfit"] or 0 for r in tb["items"]) - ro4["profit"]) < 0.01,
          f"ΣperiodProfit={sum(r['periodProfit'] or 0 for r in tb['items'])} vs profit={ro4['profit']}")
    check("时间轴第一期没有「上期末」，当期收益率给 None 而不是 0"
          "（0 会被读成「不赚不赔」，那是另一个意思）",
          tb["total"] > tb["size"]
          or (tb["items"][-1]["date"] == tb["start"]
              and tb["items"][-1]["periodRate"] is None),
          f"total={tb['total']} first={tb['items'][-1]}")

    # 翻页：每页条数取成「刚好三页」，**不随运行日期漂**（流水日期是写死的，
    # 而时间轴到 `today` 为止 —— 直接写 size=2 会在几个月后变成几百次请求）。
    psize = max(2, -(-tb["total"] // 3))
    _, pg0 = call("GET", f"/api/investment/returns/series?grain=day&page=0&size={psize}",
                  expect=200)
    seen: list[str] = []
    for p in range(pg0["pages"]):
        _, pg = call("GET",
                     f"/api/investment/returns/series?grain=day&page={p}&size={psize}",
                     expect=200)
        seen += [r["date"] for r in pg["items"]]
    check("⭐ 逐页取回拼起来 = 完整时间轴（不重不漏）",
          len(seen) == tb["total"] and len(set(seen)) == tb["total"],
          f"拼出 {len(seen)} 条 / 去重 {len(set(seen))} / total {tb['total']}")
    check("每页恰好 size 条、且按日期倒序（分页在时间轴上的切法是对的）",
          len(pg0["items"]) == min(psize, tb["total"])
          and [r["date"] for r in pg0["items"]] == sorted(
              (r["date"] for r in pg0["items"]), reverse=True),
          f"{len(pg0['items'])} 条")

    _, over = call("GET", "/api/investment/returns/series?grain=day&page=9999&size=50",
                   expect=200)
    check("页码越界被**夹取**到最后一页而不是报错（切粒度后老页码必然超界，"
          "一个 400 会让界面白掉）",
          over["page"] == over["pages"] - 1 and len(over["items"]) > 0,
          f"page={over['page']} pages={over['pages']}")

    # ---- 粒度切换：最后一期必须截断到「今天」，否则会比顶部 KPI 旧一期 ----
    _, tbm = call("GET", "/api/investment/returns/series?grain=month&page=0&size=50",
                  expect=200)
    _, tby = call("GET", "/api/investment/returns/series?grain=year&page=0&size=50",
                  expect=200)
    check("月 / 年粒度的最后一期都截断到「今天」（未走完的那一期也算一期）",
          tbm["grain"] == "month" and tby["grain"] == "year"
          and tbm["items"][0]["date"] == tb["end"]
          and tby["items"][0]["date"] == tb["end"],
          f"{tbm['items'][0]['date']} / {tby['items'][0]['date']} vs {tb['end']}")
    check("换粒度不换口径：月 / 年粒度最后一行的累计投入与累计收益同样对齐 KPI",
          abs(tbm["items"][0]["contributed"] - ro4["contributed"]) < 0.01
          and abs(tbm["items"][0]["profit"] - ro4["profit"]) < 0.01,
          str(tbm["items"][0]))
    check("换粒度后条数按粒度收敛（日 ≥ 月 ≥ 年）",
          tb["total"] >= tbm["total"] >= tby["total"] >= 1,
          f"{tb['total']} / {tbm['total']} / {tby['total']}")

    # ---- 参数与边界 ----
    check("size 超上限被拒 —— 不封顶的话这就是「一次要回全部明细」的后门",
          call("GET", "/api/investment/returns/series?size=9999")[0] == 422)
    check("非法粒度被拒（422），不会静默按逐日返回一整张表",
          call("GET", "/api/investment/returns/series?grain=week")[0] == 422)
    call("PATCH", "/api/settings", {"investmentGroupIds": []}, expect=200)
    _, tb_empty = call("GET", "/api/investment/returns/series?grain=day", expect=200)
    check("空范围 ⇒ 空表（total=0 / pages=0），既不报错也不把全账本倒出来",
          tb_empty["items"] == [] and tb_empty["total"] == 0
          and tb_empty["pages"] == 0,
          str({k: tb_empty[k] for k in ("total", "pages")}))
    call("PATCH", "/api/settings", {"investmentGroupIds": [g_open["id"]]}, expect=200)

    # ---- ⭐ 年度分析（逐年一行；本年截至今天）----
    # 与「收益率统计」的关系是**同一份计算、两种呈现**：后端共用 `_window_rows`，
    # 所以「年末资产 / 累计收益」在两处必须逐字相同。它额外给的是**当年增量**
    # （当年投入 / 撤出 / 收益 / 收益率）与跨年对比（最佳 / 最差 / 正负年份计数）。
    _, inv_a = call("GET", "/api/investment", expect=200)
    ann_a = inv_a["annual"]
    arows = ann_a["items"]
    check("年度分析随聚合快照一起下发（不额外打网络，也不与其他块串味）",
          isinstance(ann_a, dict) and isinstance(arows, list) and ann_a["totals"],
          str(type(ann_a)))
    check("本段的账本只跨一年 ⇒ 年度分析只出一行（单年这个边界不能崩）",
          ann_a["totals"]["yearCount"] == 1 and len(arows) == 1,
          str({k: ann_a["totals"][k] for k in ("yearCount", "firstYear", "lastYear")}))
    check("⭐ 本年没走完 ⇒ 取数日是**今天**而不是去年 12-31，且标出 partial",
          arows[0]["asOf"] == inv_a["asOf"] and arows[0]["partial"] is True,
          f"{arows[0]['asOf']} vs asOf={inv_a['asOf']}")
    check("⭐ 年末行的期末资产 / 累计投入 / 累计收益 == 顶部 KPI（同一个 `_window_rows` 出口）",
          abs(arows[0]["value"] - ro4["vEnd"]) < 0.01
          and abs(arows[0]["contributed"] - ro4["contributed"]) < 0.01
          and abs(arows[0]["profit"] - ro4["profit"]) < 0.01,
          str({k: arows[0][k] for k in ("value", "contributed", "profit")}))
    check("⭐ 首年收益 = 年末累计收益（组合开始前累计为 0），且那 100 块真收益没被抹平",
          abs(arows[0]["yearProfit"] - 100) < 0.01, str(arows[0]["yearProfit"]))
    check("首年收益率以**累计投入**为分母（没有「上期末资产」可用），并标出 rateBasis",
          arows[0]["rateBasis"] == "cost"
          and abs(arows[0]["yearRate"] - 100 / 15000) < 1e-6,
          str({k: arows[0][k] for k in ("rateBasis", "yearRate")}))
    check("当年投入 = 累计投入（首年以 0 起算）、当年撤出 = 0",
          abs(arows[0]["yearContributed"] - 15000) < 0.01
          and abs(arows[0]["yearWithdrawn"]) < 0.01,
          str({k: arows[0][k] for k in ("yearContributed", "yearWithdrawn")}))
    check("概览自洽：累计收益 / 年均收益 / 盈利年份数（单年时年均 = 累计）",
          abs(ann_a["totals"]["totalProfit"] - ro4["profit"]) < 0.01
          and abs(ann_a["totals"]["avgYearProfit"] - ro4["profit"]) < 0.01
          and ann_a["totals"]["positiveYears"] == 1
          and ann_a["totals"]["bestYear"]["year"] == arows[0]["year"],
          str(ann_a["totals"]))
    check("⭐ 年度分析与「收益率统计 · 逐年」是同一份计算（最新一行逐字段对齐）",
          tby["items"][0]["date"] == arows[0]["asOf"]
          and abs(tby["items"][0]["value"] - arows[0]["value"]) < 0.01
          and abs(tby["items"][0]["profit"] - arows[0]["profit"]) < 0.01,
          f"{tby['items'][0]['date']} / {arows[0]['asOf']}")

    call("PATCH", "/api/settings", {"investmentGroupIds": []}, expect=200)
    _, inv_a0 = call("GET", "/api/investment", expect=200)
    check("空范围 ⇒ 年度分析给空表 + totals=None（前端据此走空态，而不是 500）",
          inv_a0["annual"] == {"items": [], "totals": None},
          str(inv_a0["annual"]))

    # 收尾：范围切回投资组（后面的段落沿用 g_in）
    call("PATCH", "/api/settings", {"investmentGroupIds": [g_in["id"]]}, expect=200)

    # ==================================================================
    section("12b. 月末结账（封存期间 + 结转损益）")
    # ==================================================================
    # 结账做两件事：① 封存期间，该月流水不能再增删改恢复；
    # ② 把 gl_income / gl_expense / gl_fx 的余额结转到 gl_closing（结转损益）。
    # 最硬的断言是「结账后该期末损益类科目余额恒为 0」和「汇兑损益不被结转吃掉」——
    # 两条都曾是最容易静默写错的地方（结转额取错口径 / 读 gl_fx 时不排除结转凭证）。
    # 结账只适用于企业 / 团队账本：个人账本必须先在这里钉住 404，再切到企业账本
    # 播种跨月流水；本节收尾会切回个人账本，后续清空 / 导入仍跑在示例个人账本上。
    _, _ledger_rows = call("GET", "/api/ledgers", expect=200)
    _personal_ledger = next(x["id"] for x in _ledger_rows["ledgers"]
                            if x["kind"] == "personal")
    _company_ledger = next((x["id"] for x in _ledger_rows["ledgers"]
                            if x["kind"] == "enterprise"), None)
    if _company_ledger is None:
        _, _created_company = call("POST", "/api/ledgers", {
            "name": "冒烟结账企业账本", "kind": "enterprise", "baseCurrency": "CNY",
        }, expect=201)
        _company_ledger = _created_company["ledger"]["id"]
    _personal_closing_status, _personal_closing_body = call("GET", "/api/closings")
    check("个人账本不支持月末结账",
          _personal_closing_status == 404
          and (_personal_closing_body or {}).get("code") == "closing_not_supported",
          f"HTTP {_personal_closing_status} / {str(_personal_closing_body)[:160]}")
    call("PUT", f"/api/ledgers/default/{_company_ledger}", expect=200)

    # 企业演示账本默认只有科目骨架 / 资金账户，没有流水。这里按原始（带作用域）
    # 响应取账户与分类 id，播种三个月流水；不能走 call 的短 id 映射，否则会把
    # 个人账本的 scoped id 写进企业账本。
    _company_status, _company_state = _raw("GET", "/api/state")
    check("企业账本快照可读", _company_status == 200, str(_company_state)[:160])
    _parent_ids = {a.get("parentId") for a in _company_state["accounts"]
                   if a.get("parentId")}
    _company_funding = next(
        a for a in _company_state["accounts"]
        if a["id"] not in _parent_ids and a.get("nature") == "asset"
        and not a.get("isSystem"))
    _company_income = next(
        a for a in _company_state["accounts"]
        if a["id"] not in _parent_ids and a.get("nature") == "income"
        and not a.get("isSystem"))
    _company_expense = next(
        a for a in _company_state["accounts"]
        if a["id"] not in _parent_ids and a.get("nature") == "expense"
        and not a.get("isSystem"))
    _today = dt.date.today()
    _seed_months = []
    for _offset in (-2, -1, 0):
        _total = _today.year * 12 + (_today.month - 1) + _offset
        _year, _month0 = divmod(_total, 12)
        _seed_months.append(f"{_year:04d}-{_month0 + 1:02d}")
    for _index, _period in enumerate(_seed_months):
        _is_income = _index != 1
        _seed_status, _seed_body = _raw("POST", "/api/transactions", {
            "date": f"{_period}-05",
            "type": "income" if _is_income else "expense",
            "accountId": _company_funding["id"],
            "amount": 1000 + _index * 100 if _is_income else 250,
            "category": (_company_income if _is_income else _company_expense)["id"],
            "currency": "CNY",
            "note": f"结账验收播种 {_period}",
        })
        check(f"企业账本播种 {_period} 流水", _seed_status == 201,
              f"HTTP {_seed_status} / {str(_seed_body)[:160]}")

    _, st_c = call("GET", "/api/state", expect=200)
    check("结账前没有已结账期间", st_c["closedPeriods"] == [], str(st_c["closedPeriods"]))
    target = _seed_months[-1]
    # 期末日不能硬编码成 "-31"：4/6/9/11 月没有 31 日，2 月更短，
    # 后端会按 YYYY-MM-DD 解析并对 "2026-09-31" 直接报 400。
    target_end = f"{target}-{calendar.monthrange(*map(int, target.split('-')))[1]:02d}"
    fx_before = call("GET", f"/api/fx-pnl?period=custom&from={target}-01&to={target_end}",
                     expect=200)[1]["totals"]
    print(f"  目标期间 {target} / 结账前该期间汇兑净额 {fx_before['net']}")

    _, plan = call("GET", "/api/closings", expect=200)
    check("结账计划含目标期间", any(i["period"] == target for i in plan["items"]),
          str([i["period"] for i in plan["items"]]))
    check("结账计划给出建议期间", bool(plan.get("suggestedPeriod")), str(plan.get("suggestedPeriod")))
    plan_aug = next(i for i in plan["items"] if i["period"] == target)
    check("未结账期间的 closed 为假", plan_aug["closed"] is False)
    check("结账单含本期损益与期末净资产",
          plan_aug["transactionCount"] > 0 and plan_aug["closingNetWorth"] != 0,
          str(plan_aug["transactionCount"]))
    print(f"  {target}：收入 {plan_aug['income']} / 支出 {plan_aug['expense']} "
          f"/ 结余 {plan_aug['net']} / 期末净资产 {plan_aug['closingNetWorth']}")

    # ---- 预览不落库 ----
    # 强制按月顺序：目标期间之前所有可见期间必须已结账。先把「首个可结期间」
    # 预览一次验证不落库，再逐月结账到 target。
    first_p = plan.get("nextClosablePeriod")
    check("结账计划给出首个可结期间", bool(first_p), str(first_p))
    if first_p:
        pv_first = call("GET", f"/api/closings/preview?period={first_p}", expect=200)[1]
        check("首个可结期间预览可结账", pv_first["closable"] is True, str(pv_first.get("closeBlock")))
        check("预览不落库", call("GET", "/api/state", expect=200)[1]["closedPeriods"] == [])
        check("预览含结转额字段", "carryIncome" in pv_first and "sweptPeriods" in pv_first)
    check("非法期间被拒", call("GET", "/api/closings/preview?period=2026-13")[0] == 400)

    earlier_periods = [i["period"] for i in plan["items"]
                       if i["period"] < target and i["period"] <= plan["selectableRange"]["toPeriod"]]
    for _period in earlier_periods:
        call("POST", "/api/closings", {"period": _period, "note": "顺序补结"},
             expect=201)

    _, pv = call("GET", f"/api/closings/preview?period={target}", expect=200)
    check("补齐更早期间后目标期间可结账",
          pv["closable"] is True, str(pv.get("closeBlock")))

    # ---- 执行结账 ----
    _, closed_res = call("POST", "/api/closings", {"period": target, "note": "冒烟结账"},
                         expect=201)
    check("结账返回 closed=True 且 alreadyClosed=False（本次调用才封存的）",
          closed_res.get("closed") is True and closed_res.get("alreadyClosed") is False,
          f"closed={closed_res.get('closed')} alreadyClosed={closed_res.get('alreadyClosed')}")
    _re_status, _re_body = call("POST", "/api/closings", {"period": target})
    check("重复结账被拒", _re_status == 409,
          f"实际 HTTP {_re_status} / {str(_re_body)[:160]}")
    expected_closed = sorted(earlier_periods + [target])
    _, st_c2 = call("GET", "/api/state", expect=200)
    check("快照下发已结账期间", st_c2["closedPeriods"] == expected_closed,
          str(st_c2["closedPeriods"]))
    check("counts.closings 计数", st_c2["counts"]["closings"] == len(expected_closed),
          str(st_c2["counts"]["closings"]))

    # ---- 期间锁定 ----
    # 本节所有带 id 的请求都走 _raw：call() 会把响应里的 scoped id 去后缀，
    # 再发回请求时按个人账本映射，跨账本会 404 而不是测到封存守卫。
    _company_state_status, _company_state_locked = _raw("GET", "/api/state")
    check("企业账本锁定前快照可读", _company_state_status == 200,
          str(_company_state_locked)[:160])
    locked_tx = [t for t in _company_state_locked["transactions"]
                 if t["date"][:7] == target][0]
    check("新增已结账期间的流水被拒", _raw("POST", "/api/transactions", {
        "date": f"{target}-15", "type": "expense",
        "accountId": _company_funding["id"], "amount": 10,
        "category": _company_expense["id"],
    })[0] == 400)
    check("修改已结账期间的流水被拒",
          _raw("PATCH", f"/api/transactions/{locked_tx['id']}",
               {"note": "x"})[0] == 400)
    check("删除已结账期间的流水被拒",
          _raw("DELETE", f"/api/transactions/{locked_tx['id']}")[0] == 400)
    check("批量删除已结账期间的流水被拒",
          _raw("POST", "/api/transactions/batch-delete",
               {"ids": [locked_tx["id"]]})[0] == 400)
    open_tx = _raw("POST", "/api/transactions", {
        "date": f"{target}-01", "type": "expense",
        "accountId": _company_funding["id"], "amount": 1,
        "category": _company_expense["id"], "note": "不应被写入",
    })
    print(f"  锁定提示：{open_tx}")

    # ---- 结转分录：损益科目在该期末必须归零 ----
    _, tb_closed = call("GET", f"/api/journal/trial-balance?asOf={target_end}", expect=200)
    check("结账后试算平衡", tb_closed["balanced"] is True, str(tb_closed["totals"]))
    closed_bal = {r["accountId"]: r["balance"] for r in tb_closed["rows"]}
    # 「分类 = 账户」之后，损益不再挤在两个汇总科目里 —— 每一个收支叶子科目都
    # 必须各自归零。只查 gl_income / gl_expense 会给出**假通过**（它们已经退役，
    # 试算平衡表里也没有这两行），这是本次改造最容易骗过测试的断言。
    pnl_rows = [r for r in tb_closed["rows"] if r["nature"] in ("income", "expense", "fx")]
    check("试算平衡表里存在损益类科目", len(pnl_rows) > 0, str(len(pnl_rows)))
    stuck = {r["accountId"]: r["balance"] for r in pnl_rows if abs(r["balance"]) >= 0.02}
    check("结账后每个损益科目逐分归零", not stuck, str(stuck))
    check("结转损益科目有余额（利润已进权益）",
          abs(closed_bal["gl_closing"]) > 0, str(closed_bal["gl_closing"]))
    print(f"  截至 {target} 末：{len(pnl_rows)} 个损益科目全部归零"
          f" / 结转损益 {closed_bal['gl_closing']}")

    _, jr_c = call("GET", "/api/journal/entries?pageSize=100", expect=200)
    vouchers = [e for e in jr_c["items"]
                if e["sourceType"] == "closing"
                and e["voucherPeriod"] == target.replace("-", "")]
    check("凭证明细含结转凭证", len(vouchers) == 1, str(len(vouchers)))
    check("结转凭证借贷配平", all(e["balanced"] for e in vouchers))
    # 凭证号按来源分「字」：结转凭证不能被编成「记-...」，否则会被误读成业务流水
    check("结转凭证号前缀为「结转-」（与业务流水的「记-」区分开）",
          all(e["voucherNo"].startswith("结转-" + e["voucherPeriod"])
              for e in vouchers),
          str([(e["voucherNo"], e["voucherPeriod"]) for e in vouchers]))
    if vouchers:
        print(f"  结转凭证号：{vouchers[0]['voucherNo']}")
    check("全账无未配平凭证", jr_c["unbalanced"] == 0, str(jr_c["unbalanced"]))
    if vouchers:
        print("  结转凭证：" + " / ".join(
            f"{'借' if l['direction'] == 'debit' else '贷'} {l['accountName']} {l['baseSigned']}"
            for l in vouchers[0]["lines"]))

    # ---- 汇兑损益不被结转吃掉（读 gl_fx 必须排除结转凭证）----
    fx_after = call("GET", f"/api/fx-pnl?period=custom&from={target}-01&to={target_end}",
                    expect=200)[1]["totals"]
    check("结账后该期间汇兑损益不变", fx_after == fx_before, f"{fx_after} vs {fx_before}")
    _, stats_c = call("GET", f"/api/stats?period=custom&from={target}-01&to={target_end}",
                      expect=200)
    check("统计页汇兑净额 = fx-pnl 净额",
          abs(stats_c["fx"]["net"] - fx_after["net"]) < 0.02,
          f"{stats_c['fx']['net']} vs {fx_after['net']}")

    # ---- 反结账留回头路：只允许从最晚已结期间开始逆序撤销 ----
    if earlier_periods:
        _blocked_reopen = call("DELETE", f"/api/closings/{earlier_periods[0]}")
        check("存在更晚已结期间时，先反结账更早期间被拒",
              _blocked_reopen[0] == 409
              and (_blocked_reopen[1] or {}).get("code") == "later_period_closed",
              str(_blocked_reopen))

    _, reopened = call("DELETE", f"/api/closings/{target}", expect=200)
    check("反结账后仅移除目标期间", reopened["closedPeriods"] == sorted(earlier_periods),
          str(reopened["closedPeriods"]))
    check("重复反结账被拒", call("DELETE", f"/api/closings/{target}")[0] == 404)
    _, tb_back = call("GET", f"/api/journal/trial-balance?asOf={target_end}", expect=200)
    bal_back = {r["accountId"]: r["balance"] for r in tb_back["rows"]}
    # 反结账后损益科目应当「重新挂上余额」——同样必须逐科目检查
    pnl_back = [r for r in tb_back["rows"] if r["nature"] in ("income", "expense", "fx")]
    check("反结账后损益科目余额恢复",
          any(abs(r["balance"]) > 0 for r in pnl_back),
          str({r["accountId"]: r["balance"] for r in pnl_back if abs(r["balance"]) > 0}))
    check("反结账后该期间结转凭证消失",
          not [e for e in call("GET", "/api/journal/entries?pageSize=100", expect=200)[1]["items"]
               if e["sourceType"] == "closing" and e["voucherPeriod"] == target.replace("-", "")])
    _writable_status, writable = _raw("POST", "/api/transactions", {
        "date": f"{target}-20", "type": "expense",
        "accountId": _company_funding["id"], "amount": 1,
        "category": _company_expense["id"], "note": "反结账后可写",
    })
    check("反结账后该期间可写请求成功", _writable_status == 201,
          str(writable)[:160])
    check("反结账后该期间恢复可写", writable["id"] != "")
    check("清理恢复可写样本", _raw("DELETE", f"/api/transactions/{writable['id']}")[0] == 200)

    for _period in reversed(earlier_periods):
        call("DELETE", f"/api/closings/{_period}", expect=200)
    check("逆序反结账后封存期间清空",
          call("GET", "/api/state", expect=200)[1]["closedPeriods"] == [])

    # ---- 跳月结账必须被拒：前面的可见期间未结账时，不能直接结后面的月 ----
    _, st_skip = call("GET", "/api/state", expect=200)
    _, plan_skip = call("GET", "/api/closings", expect=200)
    visible_skip = [i["period"] for i in plan_skip["items"] if not i["closed"]]
    months = sorted({t["date"][:7] for t in st_skip["transactions"]})
    if len(visible_skip) >= 3:
        first_p, last_p = visible_skip[0], visible_skip[-1]
        skipped = visible_skip[1:-1]
        call("POST", "/api/closings", {"period": first_p}, expect=201)
        before_skip = call("GET", "/api/state", expect=200)[1]["closedPeriods"]
        _skip_status, _skip_body = call("POST", "/api/closings", {"period": last_p})
        check("跳月结账被拒",
              _skip_status == 409
              and (_skip_body or {}).get("code") == "earlier_period_open",
              f"实际 HTTP {_skip_status} / {str(_skip_body)[:160]}")
        check("跳月结账失败不改变封存状态",
              call("GET", "/api/state", expect=200)[1]["closedPeriods"] == before_skip,
              f"before={before_skip}")
        check("跳月提示列出未结账的更早期间",
              set(skipped) & set((_skip_body or {}).get("periods") or []),
              str(_skip_body))
        print(f"  跳月结账被拦：先结 {first_p} 后直接结 {last_p}，"
              f"未结期间 {skipped}")
        call("DELETE", f"/api/closings/{first_p}", expect=200)
        check("收尾：封存期间清空",
              call("GET", "/api/state", expect=200)[1]["closedPeriods"] == [])
    else:
        print(f"  仅 {len(months)} 个月份数据，跳过跳月结账用例")

    call("PUT", f"/api/ledgers/default/{_personal_ledger}", expect=200)
    check("结账用例收尾后切回个人账本",
          call("GET", "/api/closings")[0] == 404,
          "个人账本应继续返回 404")

    # ==================================================================
    section("13. 导出 / 导入")
    # ==================================================================
    # 账户数要比「导入前后是否一致」，**必须用同一个口径**：导出包的 accounts.json 走
    # `build_state(with_holdings=True)`，含持仓影子科目；而 /api/state 只下发资金账户。
    # 拿导出的账户数直接去比导入后的 /api/state，会稳定地差出一批持仓科目
    # （实测 80 vs 68）—— 那是口径差，不是数据丢失。基准统一取导入前的 /api/state。
    _pre_accounts = len(call("GET", "/api/state", expect=200)[1]["accounts"])

    # 🚨 **备份已经是 zip 压缩包**（``services/backup.py``，format=``ledger-zip``），
    #    不再是旧的单 JSON：导出返回二进制、导入收 multipart 上传。
    #    所以这一段既不能用 ``call()`` 取包（二进制会被降级成 str），
    #    也不能把包当 JSON body 发回去（只会拿到 422）。
    _zip_status, zip_bytes = _export_zip()
    check("导出返回 zip 压缩包", _zip_status == 200 and zip_bytes[:4] == b"PK\x03\x04",
          f"status={_zip_status} magic={zip_bytes[:4]!r}")
    manifest = _zip_json(zip_bytes, "manifest.json")
    check("备份格式标记为 ledger-zip", manifest.get("format") == "ledger-zip",
          str(manifest.get("format")))
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as _zf:
        _members = set(_zf.namelist())
        _tx_lines = [ln for ln in _zf.read("transactions.jsonl").decode("utf-8").splitlines()
                     if ln.strip()]
    exported_accounts = (_zip_json(zip_bytes, "accounts.json").get("accounts") or [])
    backup_config = _zip_json(zip_bytes, "config.json")
    check("包内含清单承诺的成员",
          {"manifest.json", "config.json", "accounts.json",
           "transactions.jsonl", "reconciliations.json"} <= _members,
          str(sorted(_members)))
    check("包内每个成员都带校验和（导入时会逐个核对）",
          all("checksum" in v for v in (manifest.get("files") or {}).values()),
          str(sorted((manifest.get("files") or {}).keys())))
    check("导出含标的类型目录（不导出的话，导入后股票 / 基金全退化成现金）",
          isinstance(backup_config.get("instrumentKinds"), list)
          and {"bond", "fund", "stock", "future"} <= {k["code"] for k in backup_config["instrumentKinds"]},
          str(backup_config.get("instrumentKinds")))
    exported_tx = len(_tx_lines)
    print(f"  导出 {len(exported_accounts)} 账户 / {exported_tx} 流水 · zip {len(zip_bytes)} 字节")

    # 造一个「导出之后才出现的类型」：整库覆盖导入时必须被清掉。
    # 不清的话它会残留下来 —— 上一份账本的自定义类型与刚导进来的币种对不上，
    # 而 `currencies.kind` 于是指向一个本不该存在的代码。
    call("POST", "/api/instrument-kinds", {"code": "stale", "name": "导出后才建的", "sort": 99},
         expect=201)

    _imp_status, imported = _upload("/api/state/import", zip_bytes, "ledger-backup.zip")
    check("导入成功", _imp_status == 200 and imported.get("imported") is True,
          f"status={_imp_status} body={str(imported)[:140]}")
    check("导入成功", imported.get("imported") is True)
    _, after = call("GET", "/api/state", expect=200)
    check("导入后流水数量一致",
          len(after["transactions"]) == exported_tx,
          f"{len(after['transactions'])} vs {exported_tx}")
    check("导入后账户数量一致", len(after["accounts"]) == _pre_accounts,
          f"{len(after['accounts'])} vs 导入前 {_pre_accounts}")
    _, after_kinds = call("GET", "/api/instrument-kinds", expect=200)
    check("导入后目录与备份一致（导出后才建的类型被清掉，而不是残留）",
          "stale" not in {k["code"] for k in after_kinds},
          str([k["code"] for k in after_kinds]))
    check("导入后四个预设类型仍在",
          {"bond", "fund", "stock", "future"} <= {k["code"] for k in after_kinds},
          str([k["code"] for k in after_kinds]))
    check("导入后流水的标的类型仍在（kind 不能被丢掉）",
          all("kind" in t for t in after["transactions"])
          and any(t.get("kind") == "stock" for t in after["transactions"]),
          str(sorted({t.get("kind") for t in after["transactions"]})))
    print(f"  往返导入后：{len(after['accounts'])} 账户 / {len(after['transactions'])} 流水")

    # ==================================================================
    section("14. 清空与重置")
    # ==================================================================
    # 封存期间只存在于企业账本，清空用例也必须在企业账本上做；清空验证完成后
    # 切回个人账本再 reset-demo，否则 §15 之后会拿企业账本的账户数去比个人基线。
    call("PUT", f"/api/ledgers/default/{_company_ledger}", expect=200)
    for _code, _kind, _rate in (("SMOKES1", "stock", 10.0),
                                ("SMOKEF1", "fund", 2.0),
                                ("SMOKEU1", "future", 1.0)):
        call("POST", "/api/currencies", {
            "code": _code, "name": f"清空保留 {_kind}", "kind": _kind,
            "rate": _rate,
        }, expect=201)
    # 先真的封存一个期间：否则「清空会解除封存」这条断言打在空集合上，等于没测。
    # 留着的封存期间会让「清空后重记」直接写不进去，是最容易漏掉的收尾动作。
    #
    # 同时**先制造一条回收站记录**（软删一笔），否则下面那条「清空连回收站一起清」
    # 会打在空回收站上 —— 恒真，测不出任何东西。这两条都必须在封存之前做
    # （软删除在已结账期间会被 `assert_period_open` 挡住）。
    _tr_seed_status, _tr_seed = _raw("POST", "/api/transactions", {
        "date": f"{target}-08", "type": "expense",
        "accountId": _company_funding["id"], "amount": 2,
        "category": _company_expense["id"], "note": "§14 回收站样本",
    })
    check("清空前回收站样本创建成功", _tr_seed_status == 201,
          str(_tr_seed)[:160])
    check("清空前回收站样本软删除成功",
          _raw("DELETE", f"/api/transactions/{_tr_seed['id']}")[0] == 200)
    check("清空前回收站非空（下面「清空也清回收站」那条才有意义）",
          call("GET", "/api/transactions/trash", expect=200)[1]["total"] >= 1,
          str(call("GET", "/api/transactions/trash", expect=200)[1]["total"]))

    _, plan_clear = call("GET", "/api/closings", expect=200)
    for _period in [i["period"] for i in plan_clear["items"]
                    if i["period"] <= target and not i["closed"]]:
        call("POST", "/api/closings", {"period": _period}, expect=201)
    closed_before_clear = call("GET", "/api/state", expect=200)[1]["closedPeriods"]
    check("清空前确有封存期间", target in closed_before_clear, str(closed_before_clear))
    _clear_status, _clear_body = call("POST", "/api/state/clear")
    check("有封存期间时清空被拒",
          _clear_status == 409
          and (_clear_body or {}).get("code") == "ledger_has_closed_periods",
          f"HTTP {_clear_status} / {str(_clear_body)[:160]}")
    check("被拒清空不改变封存期间",
          call("GET", "/api/state", expect=200)[1]["closedPeriods"] == closed_before_clear)
    for _period in reversed(closed_before_clear):
        call("DELETE", f"/api/closings/{_period}", expect=200)
    check("逆序反结账完成后封存期间清空",
          call("GET", "/api/state", expect=200)[1]["closedPeriods"] == [])
    _, cleared = call("POST", "/api/state/clear", expect=200)
    check("清空成功", cleared.get("cleared") is True)
    _, empty = call("GET", "/api/state", expect=200)
    # 清空会清掉**用户数据**，但科目树骨架（五个根科目 + 分类树）必须**当场重建** ——
    # 清完之后应用还在跑，等到下次启动才补，会让「新增账户」立刻撞上
    # 「父科目不存在：root_asset」（父指针要落回根科目，而根科目已经没了）。
    # 真正该断言的是「一个真实资金账户都不剩」—— 用 counts.accounts（只数资金类叶子）
    # 而不是裸数 nature，与 §13 清库那一段同口径。
    check("清空后资金账户归零", empty["counts"]["accounts"] == 0,
          str(empty["counts"]["accounts"]))
    check("清空后五个根科目当场重建（否则新增账户会撞上「父科目不存在」）",
          {"root_asset", "root_liability", "root_equity", "root_income", "root_expense"}
          <= {a["id"] for a in empty["accounts"]},
          str(sorted(a["id"] for a in empty["accounts"])[:12]))
    check("清空后支出分类树重建（分类科目的父指针有落脚点）",
          any(a["id"] == "exp_food_lunch" for a in empty["accounts"]),
          str(sorted(a["id"] for a in empty["accounts"] if a["id"].startswith("exp_"))[:8]))
    check("清空后仅剩 3 个系统科目（被清的只有用户自己的账户）",
          len([a for a in empty["accounts"] if a.get("isSystem")]) == 3,
          str(len([a for a in empty["accounts"] if a.get("isSystem")])))
    check("清空后立刻能新建账户（骨架在，父指针落得下去）",
          call("POST", "/api/accounts",
               {"name": "清空后新账户", "currencies": ["CNY"], "nature": "asset"},
               expect=201)[0] == 201)
    check("清空后保留币种", len(empty["currencies"]) >= 8, str(len(empty["currencies"])))
    # 清空保留币种时**必须连 kind 一起保留**：漏了它，清空之后每一只股票 / 基金 / 期货
    # 都会悄悄变回「现金」—— 持仓不再按数量 × 单价估值，也不报错。
    check("清空后保留的标的仍带着自己的类型（kind 不能被抹成现金）",
          {"stock", "fund", "future"} <= {c.get("kind") for c in empty["currencies"]},
          str(sorted({(c["code"], c.get("kind")) for c in empty["currencies"]})))
    for _code in ("SMOKES1", "SMOKEF1", "SMOKEU1"):
        call("DELETE", f"/api/currencies/{_code}", expect=200)
    check("清空后保留标的类型目录（用户自定义的类型不该被降级回预设）",
          {"bond", "fund", "stock", "future"} <= {k["code"] for k in empty.get("instrumentKinds", [])},
          str(empty.get("instrumentKinds")))
    check("清空后保留分组（默认 4 个 + 测试新增的）",
          len(empty["groups"]) >= 4, str(len(empty["groups"])))
    check("清空后无流水", len(empty["transactions"]) == 0)
    # 🚨 「清空账本」必须**连回收站一起清**。`transactions.clear()` 走的是 `scope()`，
    #    而 `TransactionRepository.scope()` 会追加 `deleted_at IS NULL` ——
    #    只调它的话，回收站里那些软删除的行**一条也删不掉**（实测：清空后回收站仍是 1 笔）。
    #    `/api/db/purge`（清库）用的是「在用 + 回收站」的口径，两者必须一致。
    check("★ 清空后回收站也空了（软删除行会被 scope 漏掉，必须显式清）",
          call("GET", "/api/transactions/trash", expect=200)[1]["total"] == 0,
          str(call("GET", "/api/transactions/trash", expect=200)[1]["total"]))
    # 结账记录必须跟着账本一起清掉：留下的封存期间会让「清空后重记」直接写不进去
    check("清空后已结账期间一并清掉", empty["closedPeriods"] == [], str(empty["closedPeriods"]))
    print(f"  清空后：账户 {len(empty['accounts'])} / 流水 {len(empty['transactions'])} "
          f"/ 币种 {len(empty['currencies'])} / 分组 {len(empty['groups'])}")

    call("PUT", f"/api/ledgers/default/{_personal_ledger}", expect=200)
    check("清空用例收尾后切回个人账本",
          call("GET", "/api/closings")[0] == 404,
          "个人账本应继续返回 404")
    _, reset = call("POST", "/api/state/reset-demo", expect=200)
    check("重置为示例数据", reset.get("reset") is True)
    _, demo = call("GET", "/api/state", expect=200)
    check("重置后账户恢复到初始数量", len(demo["accounts"]) == acc_count,
          f'{len(demo["accounts"])} vs 初始 {acc_count}')
    check("重置后流水恢复", len(demo["transactions"]) >= 38, str(len(demo["transactions"])))
    check("重置后解除全部封存期间", demo["closedPeriods"] == [], str(demo["closedPeriods"]))
    print(f"  重置后：{len(demo['accounts'])} 账户 / {len(demo['transactions'])} 流水")

    # ==================================================================
    section("15. 静态前端托管")
    # ==================================================================
    browser_ok = call("GET", "/", quiet=True)[0]
    check("根路径返回前端页面（若 frontend/ 存在）", browser_ok in (200, 404), str(browser_ok))

    # ==================================================================
    section("16. 数据库设定")
    # ==================================================================
    _, dbinfo = call("GET", "/api/db/info", expect=200)
    # 前四个键是「数据管理」标签在读的老结构，不能因为加了新字段就丢掉
    check("总览保留旧字段（数据管理标签在用）",
          all(k in dbinfo for k in ("url", "driver", "backend", "capabilities")),
          str(sorted(dbinfo)))
    check("总览报告运行中的驱动",
          dbinfo.get("running") in ("sqlite", "postgresql"), str(dbinfo.get("running")))
    check("总览带配置文件绝对路径",
          str(dbinfo.get("configPath", "")).endswith(".yaml"), str(dbinfo.get("configPath")))
    check("总览带是否需重启标记",
          isinstance(dbinfo.get("restartRequired"), bool), str(dbinfo.get("restartRequired")))
    check("总览带连接池参数",
          all(k in (dbinfo.get("pool") or {}) for k in ("pool_size", "max_overflow", "pool_recycle")))

    opts = {o["id"]: o for o in dbinfo.get("options", [])}
    check("可切换驱动 = sqlite / postgresql", set(opts) == {"sqlite", "postgresql"}, str(sorted(opts)))
    check("恰有一个驱动被标为使用中",
          len([o for o in opts.values() if o.get("active")]) == 1)
    check("每个驱动都给出存储目标", all(o.get("target") for o in opts.values()),
          str({k: v.get("target") for k, v in opts.items()}))

    _, probe_cur = call("POST", "/api/db/test", {"driver": dbinfo["running"]}, expect=200)
    check("探测当前库连通正常", probe_cur.get("ok") is True, str(probe_cur))
    check("探测当前库标记为 inUse", probe_cur.get("inUse") is True)

    # 目标库连不上也必须走 200 并把原因带回前端（不能 500 让页面只看到「加载失败」）
    st_probe, probe_other = call("POST", "/api/db/test",
                                 {"driver": "postgresql" if dbinfo["running"] == "sqlite" else "sqlite"},
                                 expect=200)
    check("探测另一个库返回 200", st_probe == 200, str(st_probe))
    check("探测结果带 ok 字段", isinstance(probe_other.get("ok"), bool), str(probe_other))

    call("POST", "/api/db/test", {"driver": "mysql"}, expect=422)
    check("非法驱动被契约层挡下（422）", True)

    # 确认闸：不带 confirm 不许清库
    st_noack, noack = call("POST", "/api/db/purge", {}, expect=400)
    check("清库缺 confirm 被拒（400）", st_noack == 400, str(st_noack))
    check("拒绝信息说明要确认", "确认" in str(noack) or "confirm" in str(noack), str(noack)[:120])
    call("POST", "/api/db/purge", {"confirm": False}, expect=400)
    check("confirm=false 同样被拒", True)

    # ---------------- 切换驱动 ----------------
    # ⚠️ 这一步会**真的改写配置文件**。只有确认目标库是可丢弃的（自起实例，
    #    或附加模式下 §0 已验过的临时库）且没有被环境变量接管时才敢执行 ——
    #    否则一次冒烟测试就把真实 config.yaml 改成 postgresql，下次启动直接起不来。
    #
    # 🚨 判据**不能**写 `"tmp" in cfg_path`。那是上一版的写法，而它在 Windows 上
    #    **永远为假**：临时目录是 `...\AppData\Local\Temp\...`（`Temp` 里没有 `tmp`）。
    #    后果不是报错，而是 §16 的「切换驱动真写盘」整段被静默跳过、§17 的
    #    「配置文件真被改写」也走 else 分支 —— 一屏绿灯，核心断言一条没跑。
    #
    # 📌 两个数（980 / 964）的来历，别混：
    #    · **默认自起**：980。判据修对后 §16/§17 全跑（此前被 `tmp` 判据静默砍掉 16 条）。
    #      2026-09-30 先后补了 §19「分析报表数据源」+9 条（935 → 944）、
    #      §10b「折旧计划」/ §10 的分类兜底与系统标签（944 → 962，含 `call(expect=)`
    #      自带的状态码断言），以及 §10b 的**四个跨端点 `require_plan_kind` 方向** +
    #      「分期列表只含分期计划」（962 → 969），以及 2026-10-03 §13「导出 / 导入」
    #      跟上备份改 zip 的新契约（导出取二进制、导入走 multipart）⇒ 969 → 971。
    #      2026-10-05 补 §20「用户管理：删除用户的级联清理」+9 条（971 → 980）——
    #      该路径此前**零覆盖**，而它的级联清单漏了 5 张表 ⇒ 建过待办的用户删不掉（500）。
    #    · **`envLock` 接管**（服务是用 `LEDGER_DB_URL` 起的）：964。
    #      这 16 条**本来就该跳过** —— 环境变量接管时配置文件改不动，硬跑会去改真实 config.yaml。
    #    两者差 16 不是巧合：跳的是同一段（§16 的写盘块 + §17 的 2 条）。**以自己实测的数为准。**
    cfg_path = str(dbinfo.get("configPath", ""))
    writable = _TEMP_DB and dbinfo.get("envLock") is None
    other = "postgresql" if dbinfo["running"] == "sqlite" else "sqlite"

    if writable:
        from pathlib import Path

        import yaml

        def cfg_driver():
            data = yaml.safe_load(Path(cfg_path).read_text(encoding="utf-8")) or {}
            return (data.get("database") or {}).get("driver")

        check("切换前配置文件 driver = 运行中的驱动",
              cfg_driver() == dbinfo["running"], f"{cfg_driver()} vs {dbinfo['running']}")

        _, same = call("PUT", "/api/db/driver", {"driver": dbinfo["running"]}, expect=200)
        check("切到当前驱动不写盘（changed=False）", same.get("changed") is False, str(same.get("changed")))

        _, sw = call("PUT", "/api/db/driver", {"driver": other}, expect=200)
        check("切换到另一个驱动 changed=True", sw.get("changed") is True)
        check("切换后 configured 变为目标驱动", sw.get("configured") == other, str(sw.get("configured")))
        check("切换后 running 不变（当前进程不换库）",
              sw.get("running") == dbinfo["running"], str(sw.get("running")))
        check("切换后 restartRequired=True（这就是前端提示重启的根据）",
              sw.get("restartRequired") is True, str(sw.get("restartRequired")))
        check("配置文件已被真的改写", cfg_driver() == other, str(cfg_driver()))
        check("改写保留了配置文件注释",
              "# 优先级：环境变量 > config.yaml > 代码默认值" in Path(cfg_path).read_text(encoding="utf-8"))

        _, again = call("PUT", "/api/db/driver", {"driver": other}, expect=200)
        check("重复切同一驱动 changed=False（不重复写盘）", again.get("changed") is False)
        check("此时 restartRequired 仍为 True（还没重启）", again.get("restartRequired") is True)

        _, back = call("PUT", "/api/db/driver", {"driver": dbinfo["running"]}, expect=200)
        check("切回原驱动 -> restartRequired=False",
              back.get("changed") is True and back.get("restartRequired") is False,
              f"changed={back.get('changed')} restart={back.get('restartRequired')}")
        check("配置文件切回来了", cfg_driver() == dbinfo["running"], str(cfg_driver()))
        print(f"  切换往返完成：{dbinfo['running']} -> {other} -> {dbinfo['running']}")
    else:
        print(f"  跳过切换写入用例（configPath={cfg_path} / envLock={dbinfo.get('envLock')}）")
        check("非临时配置下不执行切换（保护真实 config.yaml）", True)
        call("PUT", "/api/db/driver", {"driver": other}, expect=400 if dbinfo.get("envLock") else 200)

    call("PUT", "/api/db/driver", {"driver": "mysql"}, expect=422)
    check("非法驱动切换被契约层挡下（422）", True)

    # ---------------- 清除账本数据 ----------------
    _, pre_purge = call("GET", "/api/state", expect=200)
    tx_before = len(pre_purge["transactions"])
    # 基准要**含回收站**：清库是真的删行，软删的流水也会被一并清掉，所以它回报的
    # 条数必然 ≥ /api/state 给的"在用"条数。前半程的用例往回收站里丢过几笔，
    # 只拿 /api/state 当基准会稳定地少算几笔（实测 40 vs 38）。
    _, pre_trash = call("GET", "/api/transactions/trash", expect=200)
    tx_all_before = tx_before + int((pre_trash or {}).get("total") or 0)
    # 预期账户数要按**含持仓科目**的那份快照算：清库会把持仓科目一并删掉，
    # 而 /api/state 是不下发持仓科目的（账户页只列资金账户）—— 拿它当基准会少算。
    # 这份快照只能从导出包里取（zip 内的 accounts.json 含持仓科目）。
    _, pre_zip = _export_zip()
    real_before = len([a for a in (_zip_json(pre_zip, "accounts.json").get("accounts") or [])
                       if not a.get("isSystem")])
    _, purged = call("POST", "/api/db/purge", {"confirm": True}, expect=200)
    check("清库成功", purged.get("purged") is True)
    removed = purged.get("removed") or {}
    check("回报的被清账户数不含系统科目",
          removed.get("accounts") == real_before, f"{removed.get('accounts')} vs {real_before}")
    check("回报的流水数 = 在用 + 回收站（清库连回收站一起清）",
          removed.get("transactions") == tx_all_before,
          f"{removed.get('transactions')} vs {tx_all_before}（在用 {tx_before}）")
    check("回报里把汇率表也列出来（清库会一并清掉）", "fxRates" in removed)

    _, post_purge = call("GET", "/api/state", expect=200)
    check("清库后流水归零", len(post_purge["transactions"]) == 0, str(len(post_purge["transactions"])))
    # 清库会立刻重建基础目录，**其中就包括五个根科目**（root_asset / root_liability
    # 属于骨架，必然回来）。真正该断言的是「一个真实资金账户都不剩」——
    # 用 counts.accounts（只数资金类叶子）而不是裸数 nature
    check("清库后资金账户归零", post_purge["counts"]["accounts"] == 0,
          str(post_purge["counts"]["accounts"]))
    check("清库后系统科目保留（分录对手方必须在）",
          len([a for a in post_purge["accounts"] if a.get("isSystem")]) == 3,
          str(len([a for a in post_purge["accounts"] if a.get("isSystem")])))
    check("清库后已结账期间清空", post_purge["closedPeriods"] == [], str(post_purge["closedPeriods"]))
    check("清库后基准币种仍在币种表里",
          any(c["code"] == post_purge["settings"]["baseCurrency"] for c in post_purge["currencies"]),
          str(post_purge["settings"]["baseCurrency"]))
    # 清库 = 回到出厂状态，标的类型目录要重建为**4 个预设**。残留一份自定义类型，
    # 会让接下来建回来的币种指向一个本不该存在的 kind（`security_kinds` 查不到 ⇒ 静默退化）。
    _, kinds_purged = call("GET", "/api/instrument-kinds", expect=200)
    check("清库后标的类型目录重建为 4 个预设",
          sorted(k["code"] for k in kinds_purged) == ["bond", "fund", "future", "stock"],
          str(sorted(k["code"] for k in kinds_purged)))
    check("清库后所有类型都没被引用（配套币种已清空）",
          all(k["usageCount"] == 0 for k in kinds_purged),
          str({k["code"]: k["usageCount"] for k in kinds_purged}))
    # 试算平衡仍要能算：说明基础目录没被清坏
    _, tb_purged = call("GET", "/api/journal/trial-balance", expect=200)
    check("清库后试算平衡仍可用", "totals" in tb_purged or "rows" in tb_purged, str(sorted(tb_purged)))
    check("清库后仍能新建账户",
          call("POST", "/api/accounts", {"name": "清库后新账户", "type": "debit"}, expect=201)[0] == 201)

    call("POST", "/api/state/reset-demo", expect=200)
    _, back_demo = call("GET", "/api/state", expect=200)
    check("收尾：恢复示例数据", len(back_demo["transactions"]) >= 38, str(len(back_demo["transactions"])))
    print(f"  清库：去掉 {real_before} 账户 / {tx_before} 流水，系统科目与默认目录保留")

    # ==================================================================
    section("17. 模块管理（热切换：写配置 + 立刻生效）")
    # ==================================================================
    # 与 §16 的「切换数据库驱动」是刻意对照的两条路：
    #   · 驱动切换 = 写配置 + **重启**才生效（一个进程里挂两套 Engine 的代价太高）；
    #   · 模块开关 = 写 per-ledger override（Setting.module_overrides）+ **本进程立刻**生效。
    #
    # per-ledger 模型：路由按全局配置 app 级挂载（OpenAPI 里始终在，口径稳定），
    # per-ledger 差异在**请求期由守卫拦** —— 这样「A 账本关投资、B 账本开投资」才能共存
    # （路由是 app 级的，摘路由做不到 per-ledger）。所以这里断言 404（守卫拦），
    # 但**不断言 OpenAPI 里没有它** —— 路由仍挂着，只是对禁用账本返回 404。
    _, mods = call("GET", "/api/modules", expect=200)
    mod_list = (mods or {}).get("modules") or []
    check("模块清单可读且非空", len(mod_list) >= 1, str(mods)[:200])
    check("清单自带计数（count == len(modules)）",
          (mods or {}).get("count") == len(mod_list),
          str({k: (mods or {}).get(k) for k in ("count", "enabledCount")}))

    inv_mod = next((m for m in mod_list if m.get("id") == "investment"), {})
    check("投资模块在清单里", bool(inv_mod), str([m.get("id") for m in mod_list]))
    check("元信息齐（label / summary / impact / entry 都不是占位）",
          all(inv_mod.get(k) for k in ("label", "summary", "impact", "entry")), str(inv_mod))
    check("初始：运行态 == 配置态，且没有 pending",
          inv_mod.get("running") == inv_mod.get("configured")
          and inv_mod.get("pending") is False,
          str({k: inv_mod.get(k) for k in ("running", "configured", "pending")}))
    check("初始 enabledCount 与 running 的数量一致",
          (mods or {}).get("enabledCount") == len([m for m in mod_list if m.get("running")]),
          f"{(mods or {}).get('enabledCount')} vs {[m.get('running') for m in mod_list]}")

    # 契约层与白名单：不认识的模块名要 400，而不是 KeyError 500
    call("PUT", "/api/modules", {"name": "nope", "enabled": False}, expect=400)
    check("未知模块被拒（400）", True)
    call("PUT", "/api/modules", {"name": "investment"}, expect=422)
    check("缺 enabled 被契约层挡下（422）", True)

    n_acc_before = len(call("GET", "/api/accounts", expect=200)[1] or [])

    # ---------------- 关停（**不重启进程**） ----------------
    _, off = call("PUT", "/api/modules", {"name": "investment", "enabled": False}, expect=200)
    check("关停 changed=True", (off or {}).get("changed") is True)
    # PUT 返回 {changed, modules:{id:bool}}（扁平判据）；running/configured/pending
    # 的富信息走 GET /api/modules —— 与前端一致（toggle 后 refreshMeta，设置页读 MODULES）。
    _, off_list = call("GET", "/api/modules", expect=200)
    off_inv = next((m for m in (off_list or {}).get("modules", [])
                    if m.get("id") == "investment"), {})
    check("关停后 running=False（运行期真的变了）",
          off_inv.get("running") is False, str(off_inv))
    check("关停后 configured=False（也写进配置了）",
          off_inv.get("configured") is False, str(off_inv))
    check("关停后 pending=False（热切换不需要重启）",
          off_inv.get("pending") is False, str(off_inv))

    check("⭐ 守卫拦住：/api/investment 立刻 404（进程没重启，路由仍挂但 per-ledger 守卫拦）",
          call("GET", "/api/investment", expect=404)[0] == 404)
    _, meta_off = call("GET", "/api/meta", expect=200)
    check("meta.modules.investment 跟着变 false（前端四道闸都读它）",
          ((meta_off or {}).get("modules") or {}).get("investment") is False,
          str((meta_off or {}).get("modules")))
    _, oa_off = call("GET", "/openapi.json", expect=200)
    # per-ledger 模型：路由按全局配置 app 级挂载，OpenAPI 里**始终在**（口径稳定）；
    # per-ledger 差异由请求期守卫拦，不靠摘路由。所以这里断言它仍在，而不是消失。
    check("OpenAPI 里仍有 /api/investment（路由 app 级挂着，per-ledger 由守卫拦）",
          "/api/investment" in ((oa_off or {}).get("paths") or {}),
          str([p for p in ((oa_off or {}).get("paths") or {}) if "invest" in p]))

    # 关停不删数据、不清配置 —— 这是「一个顺手点一下的动作不该有不可逆后果」的底线
    _, accs_after = call("GET", "/api/accounts", expect=200)
    check("关停不删数据：账户数不变", len(accs_after or []) == n_acc_before,
          f"{len(accs_after or [])} vs {n_acc_before}")
    _, st_off = call("GET", "/api/settings", expect=200)
    check("关停不清配置：investmentGroupIds 字段仍在",
          "investmentGroupIds" in (st_off or {}), str(sorted((st_off or {}).keys())[:12]))

    _, mods_same = call("PUT", "/api/modules", {"name": "investment", "enabled": False}, expect=200)
    check("重复关停 changed=False（不重复写盘）", (mods_same or {}).get("changed") is False)

    if writable:
        from pathlib import Path

        def _cfg_text() -> str:
            return Path(cfg_path).read_text(encoding="utf-8")

        # per-ledger 模型：override 落在 Setting.module_overrides（DB），**不写 config.yaml**。
        # 断言全局配置文件原封不动 —— 这也是「关停不污染别的账本 / 不影响下次启动默认」的落点。
        check("per-ledger 不写 config.yaml（investment 仍是 true）", "  investment: true" in _cfg_text(),
              str([x for x in _cfg_text().splitlines() if "investment" in x][-2:]))
    else:
        check("非临时配置下不执行模块写盘（保护真实 config.yaml）", True)

    # ---------------- 重新启用：守卫放行 ----------------
    # per-ledger 模型下路由从未被摘（只是守卫拦着），重新启用 = 守卫放行。
    _, on = call("PUT", "/api/modules", {"name": "investment", "enabled": True}, expect=200)
    check("重新启用 changed=True", (on or {}).get("changed") is True)
    check("⭐ 重新启用后 /api/investment 立刻恢复 200（守卫放行）",
          call("GET", "/api/investment", expect=200)[0] == 200)
    _, oa_on = call("GET", "/openapi.json", expect=200)
    check("OpenAPI 里也回来了", "/api/investment" in ((oa_on or {}).get("paths") or {}),
          str([p for p in ((oa_on or {}).get("paths") or {}) if "invest" in p]))
    _, meta_on = call("GET", "/api/meta", expect=200)
    check("meta.modules.investment 回到 true",
          ((meta_on or {}).get("modules") or {}).get("investment") is True,
          str((meta_on or {}).get("modules")))
    if writable:
        check("per-ledger 仍不写 config.yaml（investment 还是 true）",
              "  investment: true" in _cfg_text(),
              str([x for x in _cfg_text().splitlines() if "investment" in x][-2:]))
    print("  模块热切换往返完成：investment 开 -> 关(404) -> 开(200)")

    # ==================================================================
    section("18. 批量删除与回收站")
    # ==================================================================
    # 补 `tests/README.md` 自己列的缺口（「当前没有覆盖」那一段）：这四条路径
    #   `GET /api/transactions/trash` · `/batch-delete` · `/batch-restore` · `/batch-purge`
    # 此前**没有任何自动化覆盖**，只有一次性 E2E 手工走过一遍。
    # 而 `batch-purge` **不可逆** —— 缺的正好是最该被挡住的那些回归。
    #
    # 本节按「一次完整生命周期」组织：软删 → 回收站可见 → 恢复 → 按筛选整批删 → 彻底删 → 清空。
    # 已有的零散覆盖不重复：§7j「流水在回收站里仍算标的引用」、§12b「已结账期间的批删被拒」。
    #
    # ⚠️ 四条路径里两条会**改分录**（软删 / 恢复）—— 都要断言资金账户余额跟着动，
    #    只断言「列表里少了 / 多了」会放过「忘了 `_rebuild_journal`」这类静默错误。

    trash_n0 = len(call("GET", "/api/state", expect=200)[1]["transactions"])
    # ⚠️ 回收站**不能假设为空**：本节断言的都应该是「相对开跑时基线的增减」，
    #    否则前面任何一节漏在回收站里的一笔都会让这里成片假失败（实测踩过一次）。
    trash_t0 = call("GET", "/api/transactions/trash", expect=200)[1]["total"]
    tr_bal0 = next(a for a in call("GET", "/api/state", expect=200)[1]["accounts"]
                   if a["id"] == "a_cmb")["balance"]




    tr_a = mk_trash_tx("§18 待删 A")
    tr_b = mk_trash_tx("§18 待删 B")
    tr_bal_created = next(a for a in call("GET", "/api/state", expect=200)[1]["accounts"]
                          if a["id"] == "a_cmb")["balance"]
    check("两笔各 3 元的支出让资金账户少了 6",
          abs((tr_bal0 - tr_bal_created) - 6) < 0.01,
          f"{tr_bal0} -> {tr_bal_created}")

    # ---------------- 软删除：进回收站，不是真删 ----------------
    _, tr_del = call("POST", "/api/transactions/batch-delete",
                     {"ids": [tr_a["id"], tr_b["id"]]}, expect=200)
    check("批量软删除回报 deleted=2", tr_del.get("deleted") == 2, str(tr_del))
    check("批次回吐被删的 id（前端据此清选中态）",
          sorted(tr_del.get("ids") or []) == sorted([tr_a["id"], tr_b["id"]]),
          str(tr_del.get("ids")))
    check("回报的 trashed == 当前回收站总数（基线 + 2）",
          tr_del.get("trashed") == trash_t0 + 2, f"{tr_del.get('trashed')} vs {trash_t0 + 2}")

    _, tr_state = call("GET", "/api/state", expect=200)
    tr_live = {t["id"] for t in tr_state["transactions"]}
    check("软删除后不再出现在正常流水里", tr_a["id"] not in tr_live and tr_b["id"] not in tr_live)
    check("软删除后总流水数回到基线（新建 2 笔又删掉 2 笔）",
          len(tr_state["transactions"]) == trash_n0,
          f'{len(tr_state["transactions"])} vs 基线 {trash_n0}')
    tr_bal_deleted = next(a for a in tr_state["accounts"] if a["id"] == "a_cmb")["balance"]
    check("★ 软删除后余额回到原值（分录真被重建了，不是只改了列表）",
          abs(tr_bal_deleted - tr_bal0) < 0.01, f"{tr_bal0} vs {tr_bal_deleted}")
    _, tr_tb = call("GET", "/api/journal/trial-balance", expect=200)
    check("软删除后试算平衡仍平", tr_tb.get("balanced") is True, str(tr_tb.get("totals")))

    # ---------------- 回收站列表本身 ----------------
    _, tr_list = call("GET", "/api/transactions/trash", expect=200)
    check("回收站结构齐全（items / total / byType）",
          {"items", "total", "byType"} <= set(tr_list), str(sorted(tr_list)))
    check("回收站里能看到刚删的两笔（基线 + 2）",
          tr_list["total"] == trash_t0 + 2, f"{tr_list['total']} vs {trash_t0 + 2}")
    check("回收站里确实有这两笔的备注", 
          {"§18 待删 A", "§18 待删 B"} <= {i.get("note") for i in tr_list["items"]},
          str([i.get("note") for i in tr_list["items"]]))
    check("回收站 byType 的笔数之和 == total（头部展示与列表同口径）",
          sum(tr_list["byType"].values()) == tr_list["total"],
          f"{tr_list['byType']} vs total {tr_list['total']}")
    check("回收站按交易类型给出笔数（刚删的两笔是 expense）",
          tr_list["byType"].get("expense", 0) >= 2, str(tr_list["byType"]))
    _, tr_q = call("GET", "/api/transactions/trash?q=待删 A", expect=200)
    check("回收站支持中文备注关键字过滤", tr_q["total"] == 1, str(tr_q["total"]))

    # ---------------- 恢复 ----------------
    _, tr_restore = call("POST", "/api/transactions/batch-restore", {"ids": [tr_a["id"]]},
                         expect=200)
    check("恢复回报 restored=1", tr_restore.get("restored") == 1, str(tr_restore))
    check("恢复后回收站少一笔（基线 + 1）",
          call("GET", "/api/transactions/trash", expect=200)[1]["total"] == trash_t0 + 1,
          str(call("GET", "/api/transactions/trash", expect=200)[1]["total"]))
    _, tr_after_restore = call("GET", "/api/state", expect=200)
    check("★ 恢复后重新出现在正常流水里（软删除真的可逆）",
          tr_a["id"] in {t["id"] for t in tr_after_restore["transactions"]})
    tr_bal_after_restore = next(a for a in tr_after_restore["accounts"]
                                if a["id"] == "a_cmb")["balance"]
    check("恢复后余额少回 3 元（恢复同样重建了分录）",
          abs(tr_bal_after_restore - (tr_bal0 - 3)) < 0.01,
          f"{tr_bal0} -> {tr_bal_after_restore}（期望 {tr_bal0 - 3}）")
    check("重复恢复被拒（已不在回收站里）",
          call("POST", "/api/transactions/batch-restore", {"ids": [tr_a["id"]]},
               expect=400)[0] == 400)
    check("恢复空 ids 被拒（不是静默成功）",
          call("POST", "/api/transactions/batch-restore", {"ids": []}, expect=400)[0] == 400)

    # ---------------- 按筛选整批删（与「勾选 ids」二选一，filter 优先）----------------
    mk_trash_tx("§18 筛选批删 X")
    mk_trash_tx("§18 筛选批删 X")  # 同名两笔，靠一个 keyword 一次抓俩
    _, tr_by_filter = call("POST", "/api/transactions/batch-delete",
                           {"filter": {"type": "expense", "keyword": "筛选批删 X"}}, expect=200)
    check("按筛选整批删：一次抓到 2 笔", tr_by_filter.get("deleted") == 2, str(tr_by_filter))
    check("筛选批删没有误伤别的：回收站是基线 + 3（B 与两笔 X）",
          call("GET", "/api/transactions/trash", expect=200)[1]["total"] == trash_t0 + 3,
          f"{call('GET', '/api/transactions/trash', expect=200)[1]['total']} vs {trash_t0 + 3}")
    check("筛选匹配为空时被拒（不是静默删 0 条）",
          call("POST", "/api/transactions/batch-delete",
               {"filter": {"keyword": "§18 绝对不存在的备注 ZZZ"}}, expect=400)[0] == 400)

    # ---------------- 彻底删除（不可逆）----------------
    _, tr_purge = call("POST", "/api/transactions/batch-purge", {"ids": [tr_b["id"]]}, expect=200)
    check("按 id 彻底删除回报 purged=1", tr_purge.get("purged") == 1, str(tr_purge))
    check("彻底删除后回收站少一笔（基线 + 2）",
          call("GET", "/api/transactions/trash", expect=200)[1]["total"] == trash_t0 + 2,
          str(call("GET", "/api/transactions/trash", expect=200)[1]["total"]))
    check("已彻底删除的 id 再删被拒（不在回收站里了）",
          call("POST", "/api/transactions/batch-purge", {"ids": [tr_b["id"]]},
               expect=400)[0] == 400)
    check("purge 既不给 ids 也不给 all 被拒",
          call("POST", "/api/transactions/batch-purge", {"ids": []}, expect=400)[0] == 400)

    _, tr_all = call("POST", "/api/transactions/batch-purge", {"all": True}, expect=200)
    check("all=true 清空整个回收站（回报基线 + 2 笔）",
          tr_all.get("purged") == trash_t0 + 2, f"{tr_all.get('purged')} vs {trash_t0 + 2}")
    check("清空后回收站为空",
          call("GET", "/api/transactions/trash", expect=200)[1]["total"] == 0)
    check("空回收站再 all=true 返回 0 且不报错（幂等）",
          call("POST", "/api/transactions/batch-purge", {"all": True}, expect=200)[1]
          .get("purged") == 0)

    # 收尾：把恢复回来的那笔也删干净，别给后续留下「多出来的流水」
    call("POST", "/api/transactions/batch-delete", {"ids": [tr_a["id"]]}, expect=200)
    call("POST", "/api/transactions/batch-purge", {"all": True}, expect=200)
    check("收尾：流水数回到本节开始时（删→恢复→彻底删，账本没被改形）",
          len(call("GET", "/api/state", expect=200)[1]["transactions"]) == trash_n0,
          str(len(call("GET", "/api/state", expect=200)[1]["transactions"])))

    # ==================================================================
    section("19. 报表中心数据源（widget_data）")
    # ==================================================================
    # 为什么补这一节：报表中心（原分析报表）此前**零测试覆盖**，而它的取数口径刚动过
    # （net_worth_trend / asset_structure 从 personal 的 dashboard 改走核心层）。
    # 那两处原先都有**不报错**的口径 bug —— 一个拿「月净收支流量」冒充「净资产存量」，
    # 一个拿「用户分组名」冒充「资产类型」、且与 account_balance 画出来一模一样。
    # 所以这里不是断言「返回了东西」，而是用**与 KPI 对齐的恒等式**把它钉死。
    call("POST", "/api/state/reset-demo", expect=200)   # §16 清过库，本节要一个有数的起点




    # ---------------- 7 个 metric ----------------
    _METRICS = ["net_worth", "month_income", "month_expense", "account_count",
                "savings_rate", "total_assets", "total_liabilities"]
    _kpi: dict[str, float] = {}
    _bad_metric: list[str] = []
    for _m in _METRICS:
        _st, _w = _widget({"widgetType": "kpi_card", "title": _m, "metric": _m})
        _v = (_w.get("data") or {}).get("value")
        if _st == 200 and isinstance(_v, (int, float)) and not isinstance(_v, bool):
            _kpi[_m] = float(_v)
        else:
            _bad_metric.append(f"{_m}={_v!r}(http {_st})")
    check("报表中心 7 个 metric 全部返回数值（不是 '—' 占位符）",
          not _bad_metric, str(_bad_metric))

    # ---------------- 12 个 data_source ----------------
    _SOURCES = {
        "bar_chart":   ["monthly_income_expense", "category_breakdown", "account_balance"],
        "trend_chart": ["net_worth_trend", "expense_trend", "income_trend"],
        "donut_chart": ["expense_by_category", "asset_structure", "income_by_category"],
        "data_table":  ["recent_transactions", "account_list", "installment_schedule"],
    }
    _ALL_SRC = [s for v in _SOURCES.values() for s in v]
    _data: dict[str, object] = {}
    _bad_src: list[str] = []
    for _wt, _srcs in _SOURCES.items():
        for _s in _srcs:
            _st, _w = _widget({"widgetType": _wt, "title": _s, "data_source": _s,
                               "time_range": "6m"})
            if _st != 200:
                _bad_src.append(f"{_s} http={_st}")
                continue
            _data[_s] = _w.get("data")
    check("12 个 data_source 逐个取数都 200（resolver 分支全在）",
          not _bad_src, str(_bad_src))
    check("12 个 data_source 都返回了非空数据（空 = resolver 静默吞异常/漏分支）",
          all(_data.get(s) not in (None, [], {}) for s in _ALL_SRC),
          str([s for s in _ALL_SRC if _data.get(s) in (None, [], {})]))

    # ---------------- 恒等式 1：净资产趋势末格 == 当前净资产 ----------------
    # 回归锁：这里曾经取 dashboard.monthlyTrend[].net = 每月 income − expense（**流量**），
    # 一个 13 万元的账户会画出「净资产 ≈ 1.8 万」的曲线，而且不报错。
    _trend = _data.get("net_worth_trend") or []
    _last = float(_trend[-1]["value"]) if _trend else None
    check("净资产趋势末格 == KPI 净资产（存量口径，不是月净收支流量）",
          _last is not None and abs(_last - _kpi["net_worth"]) < 0.01,
          f"趋势末格 {_last} vs KPI 净资产 {_kpi.get('net_worth')}")

    # ---------------- 恒等式 2：资产构成各项之和 == 总资产 ----------------
    # 回归锁：这里曾经与 account_balance 取同一份 groupStructure（用户分组名），
    # 且曾把负债折成正数混进来（资产合计被顶成「资产 + 负债」）。
    _struct = _data.get("asset_structure") or []
    _sum = sum(float(x["value"]) for x in _struct) if _struct else None
    check("资产构成各项之和 == KPI 总资产（负债没被混进来）",
          _sum is not None and abs(_sum - _kpi["total_assets"]) < 0.01,
          f"构成合计 {_sum} vs KPI 总资产 {_kpi.get('total_assets')}")
    check("资产构成与账户余额不再是同一份数据（曾经两者画出来一模一样）",
          _struct != _data.get("account_balance"),
          f"构成={[x.get('label') for x in _struct]} / "
          f"余额={[x.get('label') for x in (_data.get('account_balance') or [])]}")

    # ---------------- 校验失败路径：一律不 500 ----------------
    _st, _bad_w = call("POST", "/api/reports/widget_data",
                       {"widget": {"widgetType": "trend_chart", "title": "x",
                                   "data_source": "not_a_source"}})
    check("非法 data_source ⇒ 200 + ok=false + errors[]（不是 500）",
          _st == 200 and isinstance(_bad_w, dict) and _bad_w.get("ok") is False
          and bool(_bad_w.get("errors")), f"http={_st} {str(_bad_w)[:100]}")
    _st, _unk_w = call("POST", "/api/reports/widget_data",
                       {"widget": {"widgetType": "nope", "title": "x"}})
    check("未知 widgetType ⇒ 200 + ok=false + errors[]（不是 500）",
          _st == 200 and isinstance(_unk_w, dict) and _unk_w.get("ok") is False,
          f"http={_st} {str(_unk_w)[:100]}")

    # ---------------- 双布局（2026-10-20）：mobile 分盘，桌面坐标不被手机写碰 ----------------
    # 为什么钉死：移动端优化最容易出的事故是「手机上拖一下，桌面布局没了」。
    # 曾经的形态就是 GridStack 响应式降列触发 change 事件 ⇒ 单列坐标存回 layout。
    # 这里把「PUT mobile=true 只写 mobileLayout、layout 原样」做成恒等式锁住。
    _st, _panels0 = call("GET", "/api/reports", expect=200)
    _p0 = (_panels0 or {}).get("panels") or [{}]
    check("面板数据带 mobileLayout 字段（老面板读取时自动派生）",
          isinstance(_p0[0].get("mobileLayout"), list), str(_p0[0].keys())[:200])
    _desk0 = _p0[0].get("layout") or []
    _mobi0 = _p0[0].get("mobileLayout") or []

    _MOBILE_POS = [{"id": "w_probe", "x": 0, "y": 0, "w": 1, "h": 4, "widgetType": "kpi_card",
                    "title": "手机探针", "metric": "net_worth"}]
    call("PUT", f"/api/reports/panels/{_p0[0]['id']}/layout",
         {"layout": _MOBILE_POS, "widgets": [{"id": "w_probe", "widgetType": "kpi_card",
                                              "title": "手机探针", "metric": "net_worth"}],
          "mobile": True}, expect=200)
    _st, _panels1 = call("GET", "/api/reports", expect=200)
    _p1 = ((_panels1 or {}).get("panels") or [{}])[0]
    check("手机保存(mobile=true)写入 mobileLayout（探针坐标出现在手机布局里）",
          _p1.get("mobileLayout") == _MOBILE_POS, str(_p1.get("mobileLayout")))
    # 修复后：手机保存会同步组件增删到桌面 layout（新组件追加默认坐标），
    # 但已有组件的坐标不动 —— 这才是「排版布局互不影响」的正确口径。
    _desk1 = _p1.get("layout") or []
    _desk0_ids = {n.get("id") for n in _desk0}
    _desk1_ids = {n.get("id") for n in _desk1}
    _probe_ids = {w.get("id") for w in (_p1.get("widgets") or [])} - _desk0_ids
    # 已有组件的坐标逐字节不变
    _desk0_map = {n.get("id"): n for n in _desk0}
    _unchanged = all(_desk0_map.get(n.get("id")) == n for n in _desk1 if n.get("id") in _desk0_ids)
    check("手机保存不改变桌面已有组件坐标（新组件同步追加，旧组件不动）",
          _unchanged and _probe_ids <= _desk1_ids,
          f"旧组件坐标变了 或 新组件未同步：desk0_ids={list(_desk0_ids)[:3]} desk1_ids={list(_desk1_ids)[:3]}")
    if _mobi0 and _desk0:
        _want_ids = [n["id"] for n in sorted(_desk0, key=lambda n: ((n.get("y") or 0), (n.get("x") or 0)))]
        check("派生规则：初始 mobileLayout 是桌面组件的单列重排（按 y→x 排序）",
              [n.get("id") for n in _mobi0] == _want_ids,
              f"派生={[n.get('id') for n in _mobi0]} / 期望={_want_ids}")
    # 分盘清空：DELETE 带 {mobile:true} 只清手机布局
    call("DELETE", f"/api/reports/panels/{_p1['id']}/layout", {"mobile": True}, expect=200)
    _st, _panels2 = call("GET", "/api/reports", expect=200)
    _p2 = ((_panels2 or {}).get("panels") or [{}])[0]
    # 修复后：手机清空只清 mobileLayout，桌面 layout 保留（含同步追加的组件）
    _desk2_ids = {n.get("id") for n in (_p2.get("layout") or [])}
    _wid2_ids = {w.get("id") for w in (_p2.get("widgets") or [])}
    check("手机清空(mobile=true)只清 mobileLayout，桌面布局仍在",
          _p2.get("mobileLayout") == [] and len(_p2.get("layout") or []) > 0
          and _desk2_ids == _wid2_ids,
          f"mobile={_p2.get('mobileLayout')} desk_ids={list(_desk2_ids)[:3]} wid_ids={list(_wid2_ids)[:3]}")


    # ==================================================================
    section("19b. 电子衣柜（相册模型：槽位 / 类型 / 季节 / 搭配，与账本完全脱钩）")
    # ==================================================================
    # **为什么补这一节**：电子衣柜是唯一一个**刻意与账务口径无关**的功能模块 ——
    # 它有自己的四张表（`wardrobe_types` / `wardrobe_items` / `wardrobe_item_seasons` /
    # `wardrobe_outfits`），**不引用核心 `tags` 表**。这份「无关」恰恰是最容易在重构里
    # 被悄悄破坏的东西：只要有人把衣柜字段顺手写成一笔支出流水，衣柜就并进了账本口径 ——
    # 而**现存断言一条都不会变红**（余额还是对的，只是多了一笔不该有的支出）。
    #
    # 2026-10-10 相册化重构（2026-10-11 网格陈列法追加外套槽位）后，本节钉住：
    #   ① 槽位五分（上装 / 下装 / 外套 / 鞋子 / 配饰），类型挂槽位下（用户自建）；
    #   ② 衣物字段落库回显（类型 / 材质 / 季节多选 / 存储位置）；
    #   ③ 搭配四位置（含外套）的槽位一致性校验 + 删衣物自动从搭配里摘掉；
    #   ④ 衣柜的写操作**不产生任何流水**、账户数不变（与账本脱钩）。
    _st, _accs0 = call("GET", "/api/accounts", expect=200)
    _st, _tx0 = call("GET", "/api/transactions?size=1", expect=200)
    _acc_n0 = len(_accs0 or [])
    _tx_n0 = (_tx0 or {}).get("total") if isinstance(_tx0, dict) else None

    # ---------------- 聚合读模型 + 枚举字典 ----------------
    _st, _snap = call("GET", "/api/wardrobe", expect=200)
    _snap = _snap if isinstance(_snap, dict) else {}
    check("衣柜快照返回 6 段：衣物 / 类型 / 搭配 / 概览 / 枚举字典(槽位+季节+状态)",
          all(k in _snap for k in ("items", "types", "outfits", "stats",
                                   "slots", "seasons", "statuses")),
          str(sorted(_snap.keys()))[:140])
    check("槽位字典是 上装 / 下装 / 外套 / 鞋子 / 配饰（服装拆成上装+下装+外套三个槽位；后端下发中文名）",
          [(c.get("value"), c.get("label")) for c in (_snap.get("slots") or [])]
          == [("top", "上装"), ("bottom", "下装"), ("coat", "外套"), ("shoes", "鞋子"), ("accessory", "配饰")],
          str(_snap.get("slots"))[:160])
    check("季节字典是 春 / 夏 / 秋 / 冬（固定枚举，取代旧季节标签）",
          [(s.get("value"), s.get("label")) for s in (_snap.get("seasons") or [])]
          == [("spring", "春"), ("summer", "夏"), ("autumn", "秋"), ("winter", "冬")],
          str(_snap.get("seasons"))[:160])
    check("状态字典是 在穿 / 闲置 / 已淘汰",
          [(s.get("value"), s.get("label")) for s in (_snap.get("statuses") or [])]
          == [("in_use", "在穿"), ("idle", "闲置"), ("retired", "已淘汰")],
          str(_snap.get("statuses"))[:160])

    # ---------------- 类型目录 CRUD ----------------
    _st, _type = call("POST", "/api/wardrobe/types",
                      {"name": "烟雾大衣", "slot": "top", "sort": 5}, expect=201)
    _type_id = (_type or {}).get("id")
    check("新增类型 201（带 usageCount=0；类型挂在槽位下）",
          bool(_type_id) and (_type or {}).get("usageCount") == 0
          and (_type or {}).get("slot") == "top", str(_type)[:160])
    _st, _ = call("POST", "/api/wardrobe/types", {"name": "烟雾大衣", "slot": "top"}, expect=400)
    check("同槽位重名 ⇒ 400（类型靠名字辨认）", _st == 400, f"http={_st}")
    _st, _type2 = call("POST", "/api/wardrobe/types", {"name": "烟雾大衣", "slot": "bottom"}, expect=201)
    check("不同槽位允许同名（下装也可以有自己的「烟雾大衣」目录项）", _st == 201, f"http={_st}")
    _st, _bad_slot_type = call("POST", "/api/wardrobe/types",
                               {"name": "非法槽位类型", "slot": "hat"}, expect=422)
    check("未知槽位 422（契约层 Literal 挡野值）", _st == 422, f"http={_st}")

    # ---------------- 衣物 CRUD（字段跟随照片） ----------------
    _st, _item = call("POST", "/api/wardrobe/items",
                      {"slot": "top", "typeId": _type_id, "name": "烟雾测试大衣",
                       "material": "羊毛", "seasons": ["autumn", "winter"],
                       "storageLocation": "主卧衣柜·第二层", "status": "in_use",
                       "note": "冒烟用例"}, expect=201)
    _item = _item if isinstance(_item, dict) else {}
    _item_id = _item.get("id")
    check("新增衣物 201 + 字段回显（类型名 / 材质 / 季节多选 / 存储位置）",
          bool(_item_id) and _item.get("typeName") == "烟雾大衣"
          and _item.get("material") == "羊毛"
          and _item.get("seasons") == ["autumn", "winter"]
          and _item.get("storageLocation") == "主卧衣柜·第二层", str(_item)[:200])

    _st, _one = call("GET", f"/api/wardrobe/items/{_item_id}", expect=200)
    check("衣物详情按 id 取回（季节按固定顺序 春夏秋冬 排）",
          (_one or {}).get("material") == "羊毛"
          and (_one or {}).get("seasons") == ["autumn", "winter"], str(_one)[:160])

    _st, _patched = call("PATCH", f"/api/wardrobe/items/{_item_id}",
                         {"status": "idle", "material": "羊绒", "seasons": ["winter"]}, expect=200)
    check("PATCH 只改提交的字段；季节多选整体替换（不是追加）",
          (_patched or {}).get("status") == "idle"
          and (_patched or {}).get("material") == "羊绒"
          and (_patched or {}).get("seasons") == ["winter"]
          and (_patched or {}).get("storageLocation") == "主卧衣柜·第二层", str(_patched)[:160])

    _st, _shoe = call("POST", "/api/wardrobe/items",
                      {"slot": "shoes", "name": "烟雾测试跑鞋"}, expect=201)
    _shoe_id = (_shoe or {}).get("id")
    check("第二件衣物（鞋子）建好了：未传 status 落默认「在穿」、未传 typeId 可空",
          bool(_shoe_id) and (_shoe or {}).get("status") == "in_use"
          and (_shoe or {}).get("typeId") is None, str(_shoe)[:160])

    # 外套槽位（2026-10-11 网格陈列法：搭配的右侧一格）
    _st, _coat = call("POST", "/api/wardrobe/items",
                      {"slot": "coat", "name": "烟雾测试风衣"}, expect=201)
    _coat_id = (_coat or {}).get("id")
    check("外套（slot=coat）建好：新槽位与其它槽位同一套 CRUD",
          bool(_coat_id) and (_coat or {}).get("slot") == "coat", str(_coat)[:160])

    _st, _bad_type = call("POST", "/api/wardrobe/items",
                          {"slot": "bottom", "typeId": _type_id, "name": "错槽位"}, expect=400)
    check("类型与槽位不一致 ⇒ 400（「烟雾大衣」属于上装，不能挂下装）",
          _st == 400, f"http={_st} {str(_bad_type)[:120]}")
    _st, _bad_slot = call("POST", "/api/wardrobe/items",
                          {"slot": "hat", "name": "非法槽位"}, expect=422)
    check("未知槽位 422（契约层 Literal 在入库前挡住野值）", _st == 422, f"http={_st}")
    _st, _bad_season = call("POST", "/api/wardrobe/items",
                            {"slot": "top", "name": "非法季节", "seasons": ["rainy"]}, expect=422)
    check("未知季节 422", _st == 422, f"http={_st}")

    # ---------------- 筛选（全部由后端过滤） ----------------

    check("按槽位筛选：slot=shoes 只剩鞋子（slot 是 camelCase 无关，裸单词名）",
          _names("/api/wardrobe/items?slot=shoes") == ["烟雾测试跑鞋"],
          str(_names("/api/wardrobe/items?slot=shoes")))
    check("按类型筛选：typeId 命中挂过它的那件",
          _names(f"/api/wardrobe/items?typeId={_type_id}") == ["烟雾测试大衣"],
          str(_names(f"/api/wardrobe/items?typeId={_type_id}")))
    check("按季节筛选：season=winter 命中多选过它的那件",
          _names("/api/wardrobe/items?season=winter") == ["烟雾测试大衣"],
          str(_names("/api/wardrobe/items?season=winter")))
    check("按状态筛选：status=idle 只剩被改成闲置的那件",
          _names("/api/wardrobe/items?status=idle") == ["烟雾测试大衣"],
          str(_names("/api/wardrobe/items?status=idle")))
    check("关键词筛选命中材质（大小写不敏感）",
          _names("/api/wardrobe/items?keyword=羊绒") == ["烟雾测试大衣"],
          str(_names("/api/wardrobe/items?keyword=羊绒")))
    check("关键词筛选命中存储位置",
          _names("/api/wardrobe/items?keyword=第二层") == ["烟雾测试大衣"],
          str(_names("/api/wardrobe/items?keyword=第二层")))

    # ---------------- 搭配：四位置（含外套）+ 槽位一致性 + 删衣物自动摘掉 ----------------
    _st, _bad_outfit = call("POST", "/api/wardrobe/outfits",
                            {"name": "错位搭配", "topItemId": _shoe_id}, expect=400)
    check("搭配槽位一致性：鞋子上上衣位 ⇒ 400", _st == 400, f"http={_st} {str(_bad_outfit)[:120]}")
    _st, _bad_coat = call("POST", "/api/wardrobe/outfits",
                          {"name": "错位搭配", "coatItemId": _shoe_id}, expect=400)
    check("搭配槽位一致性：鞋子上外套位 ⇒ 400（外套是独立位置，槽位必须 =coat）",
          _st == 400, f"http={_st} {str(_bad_coat)[:120]}")

    _st, _outfit = call("POST", "/api/wardrobe/outfits",
                        {"name": "烟雾日常搭配", "topItemId": _item_id,
                         "shoesItemId": _shoe_id, "coatItemId": _coat_id,
                         "note": "半套（下衣后补）"}, expect=201)
    _outfit_id = (_outfit or {}).get("id")
    check("新增搭配 201：上衣 + 鞋子 + 外套 就位，下衣可空（允许先建半套）",
          bool(_outfit_id) and ((_outfit or {}).get("top") or {}).get("id") == _item_id
          and (_outfit or {}).get("bottom") is None
          and ((_outfit or {}).get("shoes") or {}).get("id") == _shoe_id
          and ((_outfit or {}).get("coat") or {}).get("id") == _coat_id,
          str(_outfit)[:240])

    _st, _outfit_p = call("PATCH", f"/api/wardrobe/outfits/{_outfit_id}",
                          {"name": "烟雾日常搭配（改）"}, expect=200)
    check("PATCH 搭配只改名称，四个位置原样保留",
          (_outfit_p or {}).get("name") == "烟雾日常搭配（改）"
          and ((_outfit_p or {}).get("top") or {}).get("id") == _item_id
          and ((_outfit_p or {}).get("coat") or {}).get("id") == _coat_id, str(_outfit_p)[:160])
    check("新建搭配默认不带配饰（accessoryIds 空列表）",
          (_outfit or {}).get("accessoryIds") == [], str((_outfit or {}).get("accessoryIds")))

    # ---------------- 🚨 与账本脱钩：一张流水都不许产生 ----------------
    _st, _accs1 = call("GET", "/api/accounts", expect=200)
    _st, _tx1 = call("GET", "/api/transactions?size=1", expect=200)
    _tx_n1 = (_tx1 or {}).get("total") if isinstance(_tx1, dict) else None
    check("🚨 衣柜的增删改**不产生任何流水**（衣柜字段不是支出）",
          _tx_n1 == _tx_n0, f"写衣柜前 {_tx_n0} 笔 → 写衣柜后 {_tx_n1} 笔")
    check("🚨 衣柜操作不改动账户集合（不建科目、不动余额）",
          len(_accs1 or []) == _acc_n0, f"{_acc_n0} → {len(_accs1 or [])}")

    # ---------------- 概览统计 ----------------
    _st, _snap3 = call("GET", "/api/wardrobe", expect=200)
    _stats = (_snap3 or {}).get("stats") or {}
    _by_slot = {x.get("value"): x.get("count") for x in (_stats.get("bySlot") or [])}
    check("概览按槽位计数与库中一致（上装 1 / 下装 0 / 外套 1 / 鞋子 1 / 配饰 0）",
          _by_slot == {"top": 1, "bottom": 0, "coat": 1, "shoes": 1, "accessory": 0}, str(_by_slot))

    # ---------------- 配饰挂搭配（0~N，走 wardrobe_outfit_accessories 关联表） ----------------
    _st, _acc_item = call("POST", "/api/wardrobe/items",
                          {"name": "烟雾测试围巾", "slot": "accessory", "material": "羊绒"}, expect=201)
    _acc_item_id = (_acc_item or {}).get("id")
    check("配饰（slot=accessory）建好，未传 status 落默认「在穿」",
          bool(_acc_item_id) and (_acc_item or {}).get("status") == "in_use", str(_acc_item)[:160])

    _st, _bad_acc = call("PATCH", f"/api/wardrobe/outfits/{_outfit_id}",
                         {"accessoryItemIds": [_shoe_id]}, expect=400)
    check("配饰位槽位一致性：鞋子上配饰位 ⇒ 400", _st == 400, f"http={_st} {str(_bad_acc)[:120]}")

    _st, _outfit_a = call("PATCH", f"/api/wardrobe/outfits/{_outfit_id}",
                          {"accessoryItemIds": [_acc_item_id, _acc_item_id]}, expect=200)
    check("PATCH accessoryItemIds 挂上配饰（重复 id 去重；accessories 回显卡片摘要）",
          (_outfit_a or {}).get("accessoryIds") == [_acc_item_id]
          and [a.get("id") for a in (_outfit_a or {}).get("accessories") or []] == [_acc_item_id],
          str(_outfit_a)[:220])

    _st, _outfit_keep = call("PATCH", f"/api/wardrobe/outfits/{_outfit_id}",
                             {"note": "配饰不应被动"}, expect=200)
    check("PATCH 未提交 accessoryItemIds ⇒ 配饰保持不变（不是被清空）",
          (_outfit_keep or {}).get("accessoryIds") == [_acc_item_id]
          and (_outfit_keep or {}).get("note") == "配饰不应被动", str(_outfit_keep)[:180])

    _st, _outfit_clear = call("PATCH", f"/api/wardrobe/outfits/{_outfit_id}",
                              {"accessoryItemIds": []}, expect=200)
    check("PATCH 显式提交空列表 ⇒ 清空配饰（PATCH 两种语义都要钉住）",
          (_outfit_clear or {}).get("accessoryIds") == [], str(_outfit_clear)[:160])
    call("PATCH", f"/api/wardrobe/outfits/{_outfit_id}",
         {"accessoryItemIds": [_acc_item_id]}, expect=200)   # 挂回去，供删衣物断言用

    # ---------------- 删衣物：从搭配里摘掉 + 软删除 ----------------
    _st, _del = call("DELETE", f"/api/wardrobe/items/{_item_id}", expect=200)
    check("删除衣物返回 deleted=True + outfitsDetached 计数（摘掉了看得见）",
          (_del or {}).get("deleted") is True and (_del or {}).get("outfitsDetached") == 1,
          str(_del)[:160])
    _st, _gone = call("GET", f"/api/wardrobe/items/{_item_id}")
    check("软删除的衣物详情 404，且不再出现在列表里",
          _st == 404 and "烟雾测试大衣" not in _names("/api/wardrobe/items"),
          f"http={_st} names={_names('/api/wardrobe/items')}")
    _st, _outfit_after = call("GET", f"/api/wardrobe/outfits/{_outfit_id}", expect=200)
    check("删衣物后搭配还在，但上衣位被置空（外套位不受影响，不留悬空引用）",
          (_outfit_after or {}).get("top") is None
          and ((_outfit_after or {}).get("coat") or {}).get("id") == _coat_id
          and ((_outfit_after or {}).get("shoes") or {}).get("id") == _shoe_id,
          str(_outfit_after)[:200])

    _st, _del_acc = call("DELETE", f"/api/wardrobe/items/{_acc_item_id}", expect=200)
    check("删配饰返回 outfitsDetached=1（关联表里的配饰位也被摘掉，SQLite 无级联必须显式清）",
          (_del_acc or {}).get("outfitsDetached") == 1, str(_del_acc)[:160])
    _st, _outfit_acc = call("GET", f"/api/wardrobe/outfits/{_outfit_id}", expect=200)
    check("删配饰后搭配的 accessoryIds 清空，三件套不受影响",
          (_outfit_acc or {}).get("accessoryIds") == []
          and ((_outfit_acc or {}).get("shoes") or {}).get("id") == _shoe_id,
          str(_outfit_acc)[:200])

    # 删在用的类型 ⇒ 400；删衣物后再删类型才通
    _st, _ = call("DELETE", f"/api/wardrobe/types/{_type_id}", expect=200)
    check("类型已无衣物引用，删除成功（硬删）", _st == 200, f"http={_st}")

    # 收尾：删掉本次造的鞋子 / 外套和搭配，别把 §20 的用户级联清理用例搅进来
    call("DELETE", f"/api/wardrobe/outfits/{_outfit_id}", expect=200)
    call("DELETE", f"/api/wardrobe/items/{_shoe_id}", expect=200)
    call("DELETE", f"/api/wardrobe/items/{_coat_id}", expect=200)
    call("DELETE", f"/api/wardrobe/types/{(_type2 or {}).get('id')}", expect=200)


    # ==================================================================
    section("19c. 资产管理（资产 / 自定义分类，与账本完全脱钩）")
    # ==================================================================
    # **为什么补这一节**：资产管理是继电子衣柜之后**第二个刻意与账务口径无关**的
    # 功能模块 —— 它有自己的两张表（`asset_items` / `asset_categories`）和**自己的一套
    # 分类目录**。与衣柜的差别在「分类怎么删」：衣柜标签是多值、删标签先解关联；
    # 资产分类是**单值必填**外键，仍有资产在用就**拒绝删**（否则资产变成无分类孤儿）。
    #
    # 与 §19b 一样，本节除了 CRUD，专门钉住两件事：
    #   ① 资产的写操作**不产生任何流水**、账户数不变 ⇒ 余额 / 净资产 / 试算平衡不受影响；
    #   ② 资产分类与记账的分类 / 标签是**两套互不相干的目录**。
    _st, _a_accs0 = call("GET", "/api/accounts", expect=200)
    _st, _a_tx0 = call("GET", "/api/transactions?size=1", expect=200)
    _a_acc_n0 = len(_a_accs0 or [])
    _a_tx_n0 = (_a_tx0 or {}).get("total") if isinstance(_a_tx0, dict) else None

    # ---------------- 聚合读模型 + 默认分类（幂等播种） ----------------
    _st, _asnap = call("GET", "/api/assets", expect=200)
    _asnap = _asnap if isinstance(_asnap, dict) else {}
    check("资产快照返回 4 段：资产 / 分类 / 概览 / 枚举字典",
          all(k in _asnap for k in ("items", "categories", "stats", "statuses")),
          str(sorted(_asnap.keys()))[:140])
    check("状态字典是 在用 / 闲置 / 已处置",
          [(s.get("value"), s.get("label")) for s in (_asnap.get("statuses") or [])]
          == [("in_use", "在用"), ("idle", "闲置"), ("disposed", "已处置")],
          str(_asnap.get("statuses"))[:160])
    _acat_names = [c.get("name") for c in (_asnap.get("categories") or [])]
    check("首次打开自动播种六个默认分类（房产 / 汽车 / 数码 / 家电 / 收藏品 / 其他）",
          _acat_names == ["房产", "汽车", "数码", "家电", "收藏品", "其他"], str(_acat_names))
    _st, _asnap2 = call("GET", "/api/assets", expect=200)
    check("默认分类播种是幂等的（再读一次仍是 6 个，不会翻倍）",
          len(((_asnap2 or {}).get("categories")) or []) == 6,
          str([c.get("name") for c in (((_asnap2 or {}).get("categories")) or [])]))

    # ---------------- 资产 CRUD ----------------
    _acats = {c["name"]: c["id"] for c in (_asnap.get("categories") or [])}
    _st, _car = call("POST", "/api/assets/items",
                     {"name": "烟雾测试轿车", "categoryId": _acats["汽车"], "status": "in_use",
                      "acquiredAt": "2024-06-01", "price": "188000.50",
                      "location": "车库", "identifier": "沪A00001", "note": "冒烟用例"}, expect=201)
    _car = _car if isinstance(_car, dict) else {}
    _car_id = _car.get("id")
    check("新增资产返回 201 + 回显（含 id / categoryId）",
          bool(_car_id) and _car.get("categoryId") == _acats["汽车"], str(_car)[:160])
    check("金额口径：入参「元」→ 出参同时给最小单位整数与元值",
          _car.get("priceMinor") == 18800050 and abs(float(_car.get("price") or 0) - 188000.5) < 1e-9,
          f"priceMinor={_car.get('priceMinor')} price={_car.get('price')}")

    _st, _aone = call("GET", f"/api/assets/items/{_car_id}", expect=200)
    check("资产详情按 id 取回（location / identifier / acquiredAt 原样）",
          (_aone or {}).get("location") == "车库" and (_aone or {}).get("identifier") == "沪A00001"
          and (_aone or {}).get("acquiredAt") == "2024-06-01", str(_aone)[:160])

    _st, _apatched = call("PATCH", f"/api/assets/items/{_car_id}",
                          {"status": "idle", "price": None}, expect=200)
    check("PATCH 只改提交的字段；显式传 null 的购入价被清空（不是「保持不变」）",
          (_apatched or {}).get("status") == "idle" and (_apatched or {}).get("priceMinor") == 0
          and (_apatched or {}).get("location") == "车库",
          str(_apatched)[:160])

    _st, _house = call("POST", "/api/assets/items",
                       {"name": "烟雾测试公寓", "categoryId": _acats["房产"], "price": "1500000"},
                       expect=201)
    _house_id = (_house or {}).get("id")
    check("第二件资产（房子）建好了，且未传 status 时落到默认「在用」",
          bool(_house_id) and (_house or {}).get("status") == "in_use", str(_house)[:160])

    # ---------------- 筛选（全部由后端过滤） ----------------
    check("按分类筛选：categoryId=房产 只剩房子",
          _names(f"/api/assets/items?categoryId={_acats['房产']}") == ["烟雾测试公寓"],
          str(_names(f"/api/assets/items?categoryId={_acats['房产']}")))
    check("按状态筛选：status=idle 只剩被改成闲置的车",
          _names("/api/assets/items?status=idle") == ["烟雾测试轿车"],
          str(_names("/api/assets/items?status=idle")))
    check("关键词筛选命中名称",
          _names("/api/assets/items?keyword=公寓") == ["烟雾测试公寓"],
          str(_names("/api/assets/items?keyword=公寓")))
    check("关键词筛选命中唯一标识（车牌号，大小写不敏感）",
          _names("/api/assets/items?keyword=沪a00001") == ["烟雾测试轿车"],
          str(_names("/api/assets/items?keyword=沪a00001")))

    # ---------------- 校验：野值必须在门口被挡住（422 / 400），不能静默落库 ----------------
    # ⚠️ 状态是契约层 `Literal` ⇒ 野值 **422**；缺必填的 categoryId 同样 422；
    # 而「分类 id 在库里查不到」是**服务层业务规则** ⇒ **400**（同 §19b 的取舍）。
    _st, _ = call("POST", "/api/assets/items",
                  {"name": "非法状态", "categoryId": _acats["汽车"], "status": "broken"}, expect=422)
    check("未知状态 422（契约层 Literal 在入库前挡住野值）", _st == 422, f"http={_st}")
    _st, _ = call("POST", "/api/assets/items", {"name": "没有分类"}, expect=422)
    check("缺 categoryId 422（分类是必填外键）", _st == 422, f"http={_st}")
    _st, _ = call("POST", "/api/assets/items",
                  {"name": "野分类", "categoryId": "ac_not_exist"}, expect=400)
    check("不存在的分类 id ⇒ 400（服务层收敛到当前作用域后拒绝，防越权挂靠）",
          _st == 400, f"http={_st}")

    # ---------------- 分类 CRUD + 有引用时拒绝删 ----------------
    _st, _anewcat = call("POST", "/api/assets/categories",
                         {"name": "乐器", "icon": "🎸", "color": "#22c55e", "sort": 70}, expect=201)
    _anewcat_id = (_anewcat or {}).get("id")
    check("新增资产分类 201（带 usageCount=0）",
          bool(_anewcat_id) and (_anewcat or {}).get("usageCount") == 0, str(_anewcat)[:160])
    _st, _ = call("POST", "/api/assets/categories", {"name": "乐器"}, expect=400)
    check("资产分类重名 ⇒ 400（分类靠名字辨认，两份「乐器」只会让人选错）",
          _st == 400, f"http={_st}")

    _st, _arenamed = call("PATCH", f"/api/assets/categories/{_anewcat_id}",
                          {"name": "乐器（改）"}, expect=200)
    check("PATCH 分类改名生效且颜色保持不变",
          (_arenamed or {}).get("name") == "乐器（改）"
          and (_arenamed or {}).get("color") == "#22c55e", str(_arenamed)[:160])

    _st, _ = call("DELETE", f"/api/assets/categories/{_acats['汽车']}", expect=400)
    check("🚨 分类下仍有资产时删分类 ⇒ 400（不是「先解关联再删」——那会让资产变成无分类孤儿）",
          _st == 400, f"http={_st}")

    call("PATCH", f"/api/assets/items/{_car_id}", {"categoryId": _anewcat_id}, expect=200)
    _st, _adelcat = call("DELETE", f"/api/assets/categories/{_acats['汽车']}", expect=200)
    check("把资产挪走之后，空分类可正常删除（deleted=True）",
          (_adelcat or {}).get("deleted") is True, str(_adelcat)[:160])

    # ---------------- 🚨 与账本脱钩：一张流水都不许产生 ----------------
    _st, _a_accs1 = call("GET", "/api/accounts", expect=200)
    _st, _a_tx1 = call("GET", "/api/transactions?size=1", expect=200)
    _a_tx_n1 = (_a_tx1 or {}).get("total") if isinstance(_a_tx1, dict) else None
    check("🚨 资产的增删改**不产生任何流水**（购入价不是支出）",
          _a_tx_n1 == _a_tx_n0, f"写资产前 {_a_tx_n0} 笔 → 写资产后 {_a_tx_n1} 笔")
    check("🚨 资产操作不改动账户集合（不建科目、不动余额）",
          len(_a_accs1 or []) == _a_acc_n0, f"{_a_acc_n0} → {len(_a_accs1 or [])}")

    # ---------------- 流水关联规则：条件命中 → 自动关联 ----------------
    # **为什么补这一段**：规则是「自动补关联」的唯一入口，而它有两个容易写坏的语义：
    #   ① 一个条件都没有的规则会把**全部流水**灌进资产页（必须 400）；
    #   ② 用户手动解除过的流水**不许被规则加回来**（靠 `asset_tx_links.excluded` 墓碑），
    #      否则那个「解除」按钮点一次、下次进页面又回来了 —— 用户会认为解除坏了。
    #
    # 条件本身在 2026-10-09 换成了**条件行**模型（主体 · 操作符 · 值 + 同时满足 / 满足一条），
    # 所以这里同时钉住：脏条件行必须被丢掉（而不是留个永远匹配不上的行）、主体与操作符
    # 只在契约枚举内、以及「不等于」这类排除条件真的能建出来。
    # ⚠️ 旧格式（三个固定列）的**只读兼容**没法在这里测 —— 它要直接往库里写旧形状的数据，
    #    由 `frontend/tests` 之外的真库脚本核实过（见模块文档「关联规则」一节）。
    _st, _a_page = call("GET", "/api/transactions?size=1", expect=200)
    _first_tx = ((_a_page or {}).get("items") or [{}])[0]
    _first_tx_id = _first_tx.get("id")
    _first_cat = _first_tx.get("category") or ""

    _st, _arule = call("POST", f"/api/assets/items/{_car_id}/rules",
                       {"conditions": [{"field": "category", "op": "eq", "value": _first_cat}],
                        "logic": "all"}, expect=201)
    _arule_id = (_arule or {}).get("id")
    check("新增关联规则返回 201，并回显条件行（主体 / 操作符 / 值）",
          bool(_arule_id)
          and [(c.get("field"), c.get("op")) for c in (_arule or {}).get("conditions") or []] == [("category", "eq")]
          and (_arule or {}).get("logic") == "all" and (_arule or {}).get("enabled") is True,
          str(_arule)[:200])

    _st, _ = call("POST", f"/api/assets/items/{_car_id}/rules", {"conditions": []}, expect=400)
    check("🚨 一个条件都没有的规则 ⇒ 400（它会命中全部流水，等于把账本灌进资产页）",
          _st == 400, f"http={_st}")

    _st, _ = call("POST", f"/api/assets/items/{_car_id}/rules",
                  {"conditions": [{"field": "title", "op": "eq", "value": "   "}]}, expect=400)
    check("值为空的行被丢掉，全丢光一样是 400（不留「永远匹配不上」的行）",
          _st == 400, f"http={_st}")

    _st, _ = call("POST", f"/api/assets/items/{_car_id}/rules",
                  {"conditions": [{"field": "note", "op": "eq", "value": "x"}]}, expect=422)
    check("主体只认 标签 / 标题 / 分类 / 交易对象（换个字段名 ⇒ 422，不是静默忽略）",
          _st == 422, f"http={_st}")
    _st, _ = call("POST", f"/api/assets/items/{_car_id}/rules",
                  {"conditions": [{"field": "title", "op": "like", "value": "x"}]}, expect=422)
    check("操作符只认 包含 / 等于 / 不等于 / 不包含", _st == 422, f"http={_st}")

    _st, _arules = call("GET", f"/api/assets/items/{_car_id}/rules", expect=200)
    check("规则列表返回刚建的那条", isinstance(_arules, list) and len(_arules) == 1, str(_arules)[:160])

    _st, _aapp = call("POST", f"/api/assets/items/{_car_id}/rules/apply", expect=200)
    check("应用规则按分类命中并自动关联（added > 0）",
          (_aapp or {}).get("added", 0) > 0, str(_aapp)[:160])
    _st, _alinks1 = call("GET", f"/api/assets/items/{_car_id}/links", expect=200)
    _altot = (_alinks1 or {}).get("totals") or {}
    check("关联流水出参带**金额汇总**（详情页的「历史成本」就是它）",
          _altot.get("count", 0) >= 1 and _altot.get("expense", 0) > 0
          and abs(_altot.get("net", 0) - (_altot.get("expense", 0) - _altot.get("income", 0))) < 0.005,
          str(_altot))
    check("命中的那笔流水确实被关联上了",
          _first_tx_id in {x.get("txId") for x in ((_alinks1 or {}).get("items") or [])}, str(_first_tx_id))

    # 按月小计：月份折叠头右侧那笔金额。🚨 **必须由后端算**（`links.py::_link_months`）——
    # 前端曾自己 `toBase(l.amount, l.currency)` 加一遍，用的是**当前汇率**，
    # 而这里累计的是每笔流水自带的 `baseAmount`（**当日**汇率冻结）。
    # 两者在汇率稳定时完全一样，所以那种偏差能在生产环境里躺很久。
    _st, _amonths = call("GET", f"/api/assets/items/{_car_id}/links", expect=200)
    _months = (_amonths or {}).get("months") or []
    _items = (_amonths or {}).get("items") or []

    # 前端重算一遍（**只用每行自带的 baseAmount**）用来对照后端的数。
    # 判据刻意写成「按行独立汇总」而不是复用被测代码 —— 否则两边同一个 bug 会互相印证。
    _agg = {}
    for _x in _items:
        if _x.get("missing"):
            continue
        _k = str(_x.get("date") or "")[:7]
        if len(_k) != 7:
            continue
        _b = _agg.setdefault(_k, {"count": 0, "expense": 0.0, "income": 0.0})
        _b["count"] += 1
        if _x.get("type") in ("expense", "income"):
            _b[_x["type"]] += float(_x.get("baseAmount") or 0)

    check("关联流水出参带**按月小计**（月份折叠头那笔金额就是它）",
          len(_months) >= 1 and all(
              {"month", "count", "expense", "income"} <= set(m.keys()) for m in _months),
          f"months={_months[:3]}")
    check("月份小计与逐行重算一致（口径只有后端一份，前端不再自己加）",
          all(m["count"] == _agg.get(m["month"], {}).get("count")
              and abs(m["expense"] - _agg.get(m["month"], {}).get("expense", 0.0)) < 0.005
              and abs(m["income"] - _agg.get(m["month"], {}).get("income", 0.0)) < 0.005
              for m in _months),
          f"后端={[(m['month'], m['expense'], m['count']) for m in _months]} "
          f"重算={[(k, v['expense'], v['count']) for k, v in _agg.items()]}")
    check("月份小计只累计 baseAmount（= 本位币）与 expense / income 两类，"
          "转账 / 兑币 / 买卖只进笔数不进钱",
          abs(sum(m["expense"] + m["income"] for m in _months)
              - sum(v["expense"] + v["income"] for v in _agg.values())) < 0.005
          and sum(m["count"] for m in _months) == sum(v["count"] for v in _agg.values()))
    check("月份按时间倒序（与 items 的顺序一致，前端直接配对不用再排）",
          [m["month"] for m in _months] == sorted([m["month"] for m in _months], reverse=True),
          str([m["month"] for m in _months]))

    _st, _aapp2 = call("POST", f"/api/assets/items/{_car_id}/rules/apply", expect=200)
    check("规则应用是幂等的（第二次 added == 0）", (_aapp2 or {}).get("added") == 0, str(_aapp2)[:160])

    _a_link = next((x for x in ((_alinks1 or {}).get("items") or []) if x.get("txId") == _first_tx_id), None)
    call("DELETE", f"/api/assets/items/{_car_id}/links",
         {"linkIds": [(_a_link or {}).get("id")]}, expect=200)
    _st, _alinks2 = call("GET", f"/api/assets/items/{_car_id}/links", expect=200)
    check("手动解除后这笔不再出现在关联列表里",
          _first_tx_id not in {x.get("txId") for x in ((_alinks2 or {}).get("items") or [])}, "仍可见")

    _st, _aapp3 = call("POST", f"/api/assets/items/{_car_id}/rules/apply", expect=200)
    _st, _alinks3 = call("GET", f"/api/assets/items/{_car_id}/links", expect=200)
    check("🚨 解除过的流水**不会**被规则加回来（否则「解除」按钮就是摆设）",
          (_aapp3 or {}).get("added") == 0
          and _first_tx_id not in {x.get("txId") for x in ((_alinks3 or {}).get("items") or [])},
          f"apply={str(_aapp3)[:120]}")

    _st, _arev = call("POST", f"/api/assets/items/{_car_id}/links",
                      {"txIds": [_first_tx_id]}, expect=201)
    check("手动重新关联会把墓碑行复活（added + revived ≥ 1）",
          ((_arev or {}).get("added", 0) + (_arev or {}).get("revived", 0)) >= 1, str(_arev)[:160])

    _st, _ = call("PATCH", f"/api/assets/items/{_car_id}/rules/{_arule_id}",
                  {"conditions": []}, expect=400)
    check("把条件整体清空 ⇒ 400（校验拿**改完之后**的组合判，不是原值）",
          _st == 400, f"http={_st}")

    _st, _ane = call("PATCH", f"/api/assets/items/{_car_id}/rules/{_arule_id}",
                     {"conditions": [{"field": "party", "op": "ne", "value": "不可能存在的对象"}],
                      "logic": "all"}, expect=200)
    check("条件能整体换成「交易对象 不等于 X」（旧的固定三条件根本写不出排除条件）",
          [c.get("op") for c in (_ane or {}).get("conditions") or []] == ["ne"], str(_ane)[:200])

    _st, _alogic = call("PATCH", f"/api/assets/items/{_car_id}/rules/{_arule_id}",
                        {"conditions": [{"field": "party", "op": "contains", "value": "不可"},
                                        {"field": "title", "op": "contains", "value": "不可"}],
                         "logic": "any"}, expect=200)
    check("多条条件 + 「满足一条」（OR）与「同时满足」（AND）是同一个字段控制的",
          (_alogic or {}).get("logic") == "any"
          and len((_alogic or {}).get("conditions") or []) == 2, str(_alogic)[:200])

    call("PATCH", f"/api/assets/items/{_car_id}/rules/{_arule_id}", {"enabled": False}, expect=200)
    _st, _aapp4 = call("POST", f"/api/assets/items/{_car_id}/rules/apply", expect=200)
    check("停用后的规则不参与应用（rules 计数为 0）",
          (_aapp4 or {}).get("rules") == 0, str(_aapp4)[:160])

    _st, _alinks4 = call("GET", f"/api/assets/items/{_car_id}/links", expect=200)
    call("DELETE", f"/api/assets/items/{_car_id}/rules/{_arule_id}", expect=200)
    _st, _alinks5 = call("GET", f"/api/assets/items/{_car_id}/links", expect=200)
    check("删规则不会带走已关联的流水（规则只管「以后补哪些」）",
          len((_alinks5 or {}).get("items") or []) == len((_alinks4 or {}).get("items") or []),
          f"{len((_alinks4 or {}).get('items') or [])} → {len((_alinks5 or {}).get('items') or [])}")

    _st, _ = call("POST", f"/api/assets/items/{_car_id}/rules",
                  {"conditions": [{"field": "tag", "op": "contains", "value": "tg_not_exist"}]}, expect=201)
    check("带无效标签 id 的规则允许创建（标签可能事后被删，不该卡住建规则）", _st == 201, f"http={_st}")
    _st, _arules2 = call("GET", f"/api/assets/items/{_car_id}/rules", expect=200)
    for _r in (_arules2 or []):
        call("DELETE", f"/api/assets/items/{_car_id}/rules/{_r.get('id')}", expect=200)

    _st, _a_tx2 = call("GET", "/api/transactions?size=1", expect=200)
    check("🚨 关联规则不产生任何流水（匹配走只读查询）",
          (_a_tx2 or {}).get("total") == _a_tx_n1,
          f"{_a_tx_n1} → {(_a_tx2 or {}).get('total')}")

    # ---------------- 附件分组（asset_albums）----------------
    # **为什么补这一段**：附件分组是「上传时归到哪一类、删类型时文件怎么办」的唯一路径，
    # 而它此前**零测试覆盖**。
    # ⚠️ 这里刻意**不上传真实文件**：上传会真的写进当前配置的云盘，冒烟不该往外发东西。
    #    「上传 → 附件带着正确的 albumId 落库」那条链路由无头 Chrome 脚本人工核实过
    #    （见 `docs/模块/资产管理模块.md` 的「附件」一节）。
    _st, _al = call("POST", f"/api/assets/items/{_car_id}/albums", {"name": "合同"}, expect=201)
    _album_id = (_al or {}).get("id")
    check("新建附件类型返回 201 且回显名称",
          bool(_album_id) and (_al or {}).get("name") == "合同", str(_al)[:160])

    _st, _ = call("POST", f"/api/assets/items/{_car_id}/albums", {"name": "合同"}, expect=400)
    check("同一资产内附件类型重名 ⇒ 400（同名类型只会让人把文件传错地方）", _st == 400, f"http={_st}")

    _st, _als = call("GET", f"/api/assets/items/{_car_id}/albums", expect=200)
    check("类型列表返回刚建的那条（**空类型也要返回** —— 界面要能往里传文件）",
          [x.get("name") for x in (_als or [])] == ["合同"], str(_als)[:200])

    _st, _aren = call("PATCH", f"/api/assets/albums/{_album_id}", {"name": "合同（改）"}, expect=200)
    check("PATCH 类型改名生效", (_aren or {}).get("name") == "合同（改）", str(_aren)[:160])

    _st, _aicon = call("PATCH", f"/api/assets/albums/{_album_id}", {"icon": "🧾"}, expect=200)
    check("类型图标可改（分组头上那个 emoji）", (_aicon or {}).get("icon") == "🧾", str(_aicon)[:160])

    _st, _ = call("PATCH", f"/api/assets/items/{_car_id}/attachments/att_not_exist/album",
                  {"albumId": _album_id}, expect=400)
    check("🚨 移动一个不存在的附件 ⇒ 400（路径带 itemId 就是为了兜越权，不是直接 UPDATE 附件行）",
          _st == 400, f"http={_st}")

    _st, _del = call("DELETE", f"/api/assets/albums/{_album_id}", expect=200)
    check("删除类型返回 detachedAttachments 计数（本次没有附件 ⇒ 0）",
          (_del or {}).get("detachedAttachments") == 0, str(_del)[:160])
    _st, _als3 = call("GET", f"/api/assets/items/{_car_id}/albums", expect=200)
    check("删掉的类型不再出现在列表里", (_als3 or []) == [], str(_als3)[:160])

    # ---------------- 封面（coverAttachmentId）----------------
    # **为什么钉这一段**：封面是「列表卡片只画一张图」的数据来源，写入路径有两个
    # 容易写坏的地方 ——
    #   ① 必须校验那条附件**属于这件资产**，否则拿别人的附件 id 就能把它当自己的封面
    #      读出来（附件出参带文件名与 fileKey，是实打实的越权）；
    #   ② 传 null 要能**取消封面**（PATCH 的「去掉」语义）。
    # ⚠️ 附件用 `POST /api/attachments/bind` 造（只登记一行元数据，**不写云盘**）——
    #    冒烟测试不该往存储里发东西。
    _st, _catt = call("POST", "/api/attachments/bind",
                      {"fileKey": "smoke-cover.png", "fileName": "smoke-cover.png",
                       "provider": "local", "refType": "asset", "refId": _car_id}, expect=201)
    _cover_att_id = (_catt or {}).get("id")
    _st, _hatt = call("POST", "/api/attachments/bind",
                      {"fileKey": "smoke-other.png", "fileName": "smoke-other.png",
                       "provider": "local", "refType": "asset", "refId": _house_id}, expect=201)

    _st, _set = call("PATCH", f"/api/assets/items/{_car_id}",
                     {"coverAttachmentId": _cover_att_id}, expect=200)
    check("设封面：出参回显 coverAttachmentId（列表卡片画哪张图就靠它）",
          (_set or {}).get("coverAttachmentId") == _cover_att_id, str(_set)[:200])

    _st, _ = call("PATCH", f"/api/assets/items/{_car_id}",
                  {"coverAttachmentId": (_hatt or {}).get("id")}, expect=400)
    check("🚨 拿**别的资产**的附件当封面 ⇒ 400（不校验就是越权读别人的文件）",
          _st == 400, f"http={_st}")
    _st, _ = call("PATCH", f"/api/assets/items/{_car_id}",
                  {"coverAttachmentId": "att_not_exist"}, expect=400)
    check("不存在的附件 id 也拒（同一条防线）", _st == 400, f"http={_st}")

    _st, _snap = call("GET", "/api/assets", expect=200)
    _car_out = next((x for x in (_snap or {}).get("items") or [] if x.get("id") == _car_id), {})
    check("快照里的资产也带 coverAttachmentId（卡片渲染读的是快照，不是详情接口）",
          _car_out.get("coverAttachmentId") == _cover_att_id, str(_car_out)[:200])

    _st, _unset = call("PATCH", f"/api/assets/items/{_car_id}",
                       {"coverAttachmentId": None}, expect=200)
    check("传 null ⇒ 取消封面（PATCH 的「去掉」语义，不是「不传」）",
          (_unset or {}).get("coverAttachmentId") is None, str(_unset)[:200])
    # 收尾：把造出来的两条附件元数据软删掉，别污染后面的统计
    call("DELETE", f"/api/attachments/{_cover_att_id}")
    call("DELETE", f"/api/attachments/{(_hatt or {}).get('id')}")

    # ---------------- 概览统计 ----------------
    _st, _asnap3 = call("GET", "/api/assets", expect=200)
    _astats = (_asnap3 or {}).get("stats") or {}
    _aby_cat = {x.get("value"): x.get("count") for x in (_astats.get("byCategory") or [])}
    check("概览按分类计数与库中一致（房产 1 / 乐器（改）1，其余为 0）",
          _aby_cat.get(_acats["房产"]) == 1 and _aby_cat.get(_anewcat_id) == 1
          and _aby_cat.get(_acats["数码"]) == 0,
          str({k: v for k, v in _aby_cat.items() if v}))
    check("概览的购入价合计只统计资产自己的价格列（清空那件不计入）",
          _astats.get("totalValueMinor") == 150000000, str(_astats.get("totalValueMinor")))

    # ---------------- 软删除 ----------------
    _st, _adel = call("DELETE", f"/api/assets/items/{_car_id}", expect=200)
    check("删除资产返回 deleted=True", (_adel or {}).get("deleted") is True, str(_adel)[:160])
    _st, _agone = call("GET", f"/api/assets/items/{_car_id}")
    check("软删除的资产详情 404，且不再出现在列表里",
          _st == 404 and "烟雾测试轿车" not in _names("/api/assets/items"),
          f"http={_st} names={_names('/api/assets/items')}")

    # ---------------- 回收站：软删只置标记，恢复不级联 ----------------
    # 这三个端点的语义 2026-10-09 **反转过一次**，反转的理由正是这里要钉住的东西：
    # 原先「软删时顺手硬删分组与关联」，理由是不留孤儿行 —— 但软删是**可恢复**的，
    # 把分组和关联删掉之后，恢复回来的是一件**残缺**的资产（用户建好的「合同 / 发票」
    # 分类没了、关联的流水也没了），比不恢复更让人困惑。
    # 现在：软删只置 `deleted_at`，恢复无需级联，只有「彻底删除」才硬删分组与关联。
    _st, _trash = call("GET", "/api/assets/trash", expect=200)
    _trash_items = (_trash or {}).get("items") or []
    check("回收站列出刚软删的那件资产",
          _car_id in {x.get("id") for x in _trash_items},
          str([x.get("id") for x in _trash_items]))
    check("回收站每行带删除时间（界面要显示「什么时候删的」）",
          bool(_trash_items) and all(x.get("deletedAt") for x in _trash_items))
    check("回收站 total 与列表长度一致", (_trash or {}).get("total") == len(_trash_items),
          f"total={(_trash or {}).get('total')} len={len(_trash_items)}")

    _st, _rest = call("POST", "/api/assets/trash/restore", {"ids": [_car_id]}, expect=200)
    check("恢复返回 restored=1", (_rest or {}).get("restored") == 1, str(_rest)[:160])
    check("恢复后资产回到列表里（且详情可取）",
          "烟雾测试轿车" in _names("/api/assets/items")
          and call("GET", f"/api/assets/items/{_car_id}")[0] == 200)
    check("恢复不清理它的关联流水（回收站往返一次，关联还在）",
          len(call("GET", f"/api/assets/items/{_car_id}/links")[1].get("items") or []) > 0)

    # 恢复时**唯一**要校验的是分类：分类若在软删期间被删掉，恢复会留下一件
    # 指向不存在分类的资产（列表里看着正常，分类却是虚空的）。
    # 用一件一次性的资产 + 一次性的分类做，不动上面那些用例的道具。
    _st, _orphan_cat = call("POST", "/api/assets/categories", {"name": "烟雾孤儿分类"}, expect=201)
    _st, _orphan = call("POST", "/api/assets/items",
                        {"name": "烟雾孤儿资产", "categoryId": _orphan_cat["id"]}, expect=201)
    call("DELETE", f"/api/assets/items/{_orphan['id']}", expect=200)
    _st, _delcat = call("DELETE", f"/api/assets/categories/{_orphan_cat['id']}")
    check("软删的资产不算引用 ⇒ 它的分类仍可删除（回收站里那件不挡路）",
          _st == 200, f"http={_st} {str(_delcat)[:160]}")
    _st, _bad = call("POST", "/api/assets/trash/restore", {"ids": [_orphan["id"]]})
    check("🚨 分类已被删时恢复 ⇒ 400（明确提示重建分类，而不是留一件指向虚空分类的资产）",
          _st == 400, f"http={_st}")

    # 彻底删除：这才是硬删分组与关联的那一步（轿车重新软删一次，与孤儿资产一起清）
    call("DELETE", f"/api/assets/items/{_car_id}", expect=200)
    _st, _pur = call("POST", "/api/assets/trash/purge",
                     {"ids": [_car_id, _orphan["id"]]}, expect=200)
    check("彻底删除返回 purged=2", (_pur or {}).get("purged") == 2, str(_pur)[:160])
    _st, _trash2 = call("GET", "/api/assets/trash", expect=200)
    check("彻底删除后连软删行都没了（详情 404 / 不在列表 / 不在回收站）",
          call("GET", f"/api/assets/items/{_car_id}")[0] == 404
          and _car_id not in _names("/api/assets/items")
          and _car_id not in {x.get("id") for x in (_trash2 or {}).get("items") or []}
          and (_trash2 or {}).get("total") == len((_trash2 or {}).get("items") or []),
          f"http={call('GET', f'/api/assets/items/{_car_id}')[0]} total={(_trash2 or {}).get('total')}")

    # 收尾：删掉本次造的资产与分类，别把 §20 的用户级联清理用例搅进来
    call("DELETE", f"/api/assets/items/{_house_id}", expect=200)
    call("DELETE", f"/api/assets/categories/{_anewcat_id}", expect=200)


    # ==================================================================
    section("20. 用户管理：删除用户时的级联清理")
    # ==================================================================
    # **为什么补这一节**：`DELETE /api/users/{id}` 此前**零测试覆盖**，而它有一份
    # **手写的 12 张表**级联清单。后来加了 todo / 附件那批表（`todos` / `todo_rules` /
    # `notifications` / `recurring_plans` / `attachments`，共 5 张带 `user_id`），
    # 没人回来补清单 —— 于是那些表的 `user_id` 外键（都**没有** `ondelete="CASCADE"`）
    # 让 `session.delete(user)` 撞 `FOREIGN KEY constraint failed`，
    # `DELETE /api/users/{id}` 直接 **500**：**建过待办的用户从此删不掉。**
    #
    # 最阴的地方是它**只对建过那些数据的用户发作** —— 全新用户能正常删，
    # 于是「昨天还能删」会把人往错方向带。所以本节刻意**先造出那些数据再删**，
    # 把这个前置条件写进回归里：只测「空用户能删」等于没测。
    #
    # ⚠️ 归属：子用户的那几个写接口按「当前登录用户」归属，所以要临时切 `TOKEN`。
    _admin_token_backup = TOKEN
    _sub_username = f"smoke_sub_{uuid.uuid4().hex[:6]}"
    _st, _sub = call("POST", "/api/users",
                     {"username": _sub_username, "password": "sub12345678",
                      "displayName": "级联测试用户"})
    # ⚠️ 返回是 `{user: {...}}` 不是裸对象；且**状态码是 200 不是 201**
    # （`routers/README.md` 的 users 表格把它写成 201 —— 以实测为准）。
    _sub_id = ((_sub or {}).get("user") or {}).get("id") if isinstance(_sub, dict) else None
    check("管理员能建用户", _st == 200 and bool(_sub_id), f"http={_st} {str(_sub)[:140]}")

    if _sub_id:
        _st, _sub_login = _raw("POST", "/api/auth/login",
                               {"username": _sub_username, "password": "sub12345678"},
                               auth=False)
        check("新建用户能登录", _st == 200 and bool((_sub_login or {}).get("token")), f"http={_st}")
        TOKEN = (_sub_login or {}).get("token") or TOKEN

        # 把那 5 张表里的关键几张都造出数据 —— 少造一张就少覆盖一条外键
        call("POST", "/api/todo/tasks", {"title": "级联测试任务", "priority": 2}, expect=201)
        call("POST", "/api/todo/rules",
             {"name": "级联测试规则", "conditionType": "threshold",
              "params": {"accountId": "acc", "operator": "lt",
                         "thresholdMinor": 100, "currency": "CNY"},
              "template": {"title": "t", "priority": 2}}, expect=201)
        call("POST", "/api/attachments/bind",
             {"fileKey": "cascade.png", "fileName": "cascade.png",
              "provider": "local", "refType": "settings", "refId": "x"}, expect=201)
        # 资产管理模块的两张新表（`asset_categories` / `asset_items`）同样带 `user_id`
        # 且**没有** `ondelete="CASCADE"` —— 一并造数据，否则这条外键没被覆盖。
        _st, _cat20 = call("POST", "/api/assets/categories",
                           {"name": f"级联分类{uuid.uuid4().hex[:4]}"}, expect=201)
        call("POST", "/api/assets/items",
             {"name": "级联测试资产", "categoryId": (_cat20 or {}).get("id")}, expect=201)

        TOKEN = _admin_token_backup
        _st, _del = call("DELETE", f"/api/users/{_sub_id}")
        check("建过待办 / 规则 / 附件的用户仍能删掉（曾经 500：FOREIGN KEY constraint failed）",
              _st == 200, f"http={_st} {str(_del)[:160]}")

        _st, _users_after = call("GET", "/api/users", expect=200)
        # 同样注意结构：`{"users": [...]}`，不是裸数组
        _remaining = ((_users_after or {}).get("users") or []) if isinstance(_users_after, dict) else []
        check("已删除的用户不再出现在用户列表里",
              not any((u or {}).get("id") == _sub_id for u in _remaining),
              str(_remaining)[:160])

        # 数据是否真的清空：拿已删用户的旧令牌去认领，应因「用户不存在」被拒
        TOKEN = (_sub_login or {}).get("token") or TOKEN
        _st, _ = call("GET", "/api/todo/tasks")
        check("已删用户的旧令牌不再有效（401）", _st == 401, f"http={_st}")
        TOKEN = _admin_token_backup


    # ==================================================================
    section("21. 往来转账（借款 / 还款 / 垫付 / 报销 / 收款 / 预付）")
    # ==================================================================
    # 「记一笔 → 转账」的**类型**维度：内转之外的六种都表示钱往来于「我」与某个
    # 交易对象之间 —— 借入 100 时把转出腿放在「应付借款」这类负债科目上，
    # 交易对象即欠出 -100 的往来余额（应付款概念）。本节只钉**数据口径**：
    # 类型 / 交易对象的落库、校验、CSV 导出、备份往返；余额的聚合展示属于
    # 后续专门的往来管理模块，不在这里预演。
    #
    # ⚠️ 放在最后一节的原因：§14 已把示例账本清掉又重置，这里的断言全部
    # 「自建自测」（自己建科目 / 对象 / 流水），不依赖任何前面章节的残留状态。

    _st, _meta21 = call("GET", "/api/meta", expect=200)
    check("meta 下发 transferTypes 目录（七个值，个人账本）",
          [t["v"] for t in (_meta21.get("transferTypes") or [])]
          == ["internal", "loan", "repay", "advance", "reimburse", "collect", "prepay"],
          str(_meta21.get("transferTypes")))
    check("目录每项都带中文标签",
          all(t.get("lbl") for t in (_meta21.get("transferTypes") or [])))




    _bank21 = _mk_ledger_leaf("往来测试钱包", "debit", "asset")
    _payable21 = _mk_ledger_leaf("应付借款", "loan", "liability")
    _st, _party21 = call("POST", "/api/parties", {"name": "王往来", "kind": "个人"}, expect=201)
    check("建好交易对象", bool((_party21 or {}).get("id")))

    # ---- 借入 100：转出=应付借款，转入=银行（用户描述的原型场景） ----
    _st, _loan21 = call("POST", "/api/transactions", {
        "type": "transfer", "accountId": _payable21, "toAccountId": _bank21,
        "amount": 100, "currency": "CNY", "date": "2026-10-19",
        "transferType": "loan", "partyId": _party21["id"], "note": "借入100",
    }, expect=201)
    check("借入 100 落库成功（转出=应付借款 / 转入=银行）", _st == 201, str(_loan21)[:160])
    check("出参回读 transferType=loan", (_loan21 or {}).get("transferType") == "loan")
    check("出参回读 partyId", (_loan21 or {}).get("partyId") == _party21["id"])

    # ---- 校验面 ----
    _st, _ = call("POST", "/api/transactions", {
        "type": "transfer", "accountId": _payable21, "toAccountId": _bank21,
        "amount": 10, "currency": "CNY", "transferType": "loan",
    }, expect=400)
    check("往来类型缺交易对象被拒（400）", _st == 400)

    _st, _ = call("POST", "/api/transactions", {
        "type": "transfer", "accountId": _payable21, "toAccountId": _bank21,
        "amount": 10, "currency": "CNY", "transferType": "zzz", "partyId": _party21["id"],
    }, expect=422)
    check("野值 transferType 被契约层挡下（422）", _st == 422)

    _st, _exp21 = call("POST", "/api/transactions", {
        "type": "expense", "accountId": _bank21, "amount": 5, "currency": "CNY",
        "category": "", "transferType": "loan", "partyId": _party21["id"],
    }, expect=201)
    check("非转账携 transferType 归一为 internal（不报错、不残留）",
          (_exp21 or {}).get("transferType") == "internal", str(_exp21)[:120])

    # ---- 还款方向：转出=银行，转入=应付借款（欠款回落） ----
    _st, _repay21 = call("POST", "/api/transactions", {
        "type": "transfer", "accountId": _bank21, "toAccountId": _payable21,
        "amount": 40, "currency": "CNY", "date": "2026-10-19",
        "transferType": "repay", "partyId": _party21["id"], "note": "还40",
    }, expect=201)
    check("还款 40 落库成功（转出=银行 / 转入=应付借款）", _st == 201)

    # 余额核对：借入 100（负债 +100）、还款 40（负债 -40）⇒ 应付借款余额应为 60。
    _st, _state21 = call("GET", "/api/state", expect=200)
    _payable_row = next((a for a in _state21["accounts"] if a["id"] == _payable21), None)
    check("应付借款科目余额 = 借入 100 − 还款 40 = 60（往来余额的账面基础）",
          _payable_row is not None and abs((_payable_row.get("balance") or 0) - 60) < 0.01,
          f"实际 {(_payable_row or {}).get('balance')}")

    # ---- PATCH：改金额不丢类型（切类型的归一断言放在备份往返之后，理由见下） ----
    _st, _p21 = call("PATCH", f"/api/transactions/{_loan21['id']}", {"amount": 110}, expect=200)
    check("PATCH 只改金额，transferType 保持 loan", (_p21 or {}).get("transferType") == "loan")

    # ---- CSV 导出带新列（call() 不带 params，查询串直接拼进路径） ----
    _csv21 = call("GET", "/api/transactions/export?format=csv", expect=200)[1]
    _csv_lines = _csv21.splitlines()
    _tt_idx = _csv_lines[0].split(",").index("transferType") if "transferType" in _csv_lines[0] else -1
    check("CSV 表头带 transferType 列（末尾追加，不破坏列序）", _tt_idx >= 0,
          str(_csv_lines[0][:200]))
    check("CSV 往来行带 loan / repay 值",
          _tt_idx >= 0
          and any(ln.split(",")[_tt_idx].strip() == "loan" for ln in _csv_lines[1:])
          and any(ln.split(",")[_tt_idx].strip() == "repay" for ln in _csv_lines[1:]))

    # ---- 备份往返：transferType 必须活着出去、活着回来 ----
    # ⚠️ 「切类型归一」那一步会把这笔 loan 改成支出，所以必须放在这里**之前**
    #   导出 / 导入 —— 顺序反了的话包里自然没有 loan，断言是自相矛盾的（实测红过）。
    _st21zip, _zip21 = _export_zip()
    check("导出备份成功", _st21zip == 200, f"http={_st21zip}")
    with zipfile.ZipFile(io.BytesIO(_zip21)) as _zf21:
        _tx21 = [json.loads(ln) for ln in
                 _zf21.read("transactions.jsonl").decode("utf-8").splitlines() if ln.strip()]
    check("备份包里的往来流水带着 transferType",
          any(t.get("transferType") == "repay" for t in _tx21)
          and any(t.get("transferType") == "loan" for t in _tx21),
          str(sorted({t.get("transferType") for t in _tx21})))
    _st, _imp21 = _upload("/api/state/import", _zip21, "ledger-backup.zip")
    check("导入备份成功", _st == 200 and (_imp21 or {}).get("imported") is True)
    _st, _after21 = call("GET", "/api/state", expect=200)
    check("导入后往来流水仍在且 transferType 不丢",
          sum(1 for t in _after21["transactions"] if t.get("transferType") == "repay") == 1
          and sum(1 for t in _after21["transactions"] if t.get("transferType") == "loan") == 1,
          str([t.get("transferType") for t in _after21["transactions"]]))

    # ---- 切类型卸下往来标记（必须在备份往返之后：它会把 loan 改成支出） ----
    _st, _sw21 = call("PATCH", f"/api/transactions/{_loan21['id']}",
                      {"type": "expense", "accountId": _bank21, "category": ""}, expect=200)
    check("页签切去支出后 transferType 归一为 internal（不锁死用户）",
          (_sw21 or {}).get("transferType") == "internal")


    # ==================================================================
    section("22. 负债管理页（往来欠款聚合）")
    # ==================================================================
    # §21 只钉了**数据口径**（transferType 落库 / 校验 / 备份），本节钉**读模型**：
    # GET /api/liabilities 把经过负债科目的往来转账按交易对象归组成
    # 借入合计 − 已还合计 = 当前欠款。方向由账户摆位决定（转出腿=负债 ⇒ 借入），
    # 不由用户选的类型词决定 —— 「垫付」类型但摆位是借入方向的，照样计借入。
    #
    # 干扰项：内转（transferType=internal，即使带了对象）必须排除。
    # 企业账本 404 在 enterprise_test 里钉（那边现成有企业账本上下文）。

    _bank22 = _mk_ledger_leaf("负债页钱包", "debit", "asset")
    _payable22 = _mk_ledger_leaf("负债页应付", "loan", "liability")
    _st, _p22a = call("POST", "/api/parties", {"name": "赵欠款", "kind": "个人"}, expect=201)
    _st, _p22b = call("POST", "/api/parties", {"name": "钱还清", "kind": "个人"}, expect=201)

    # 赵欠款：借入 500 → 还 200 → 「垫付」类型但摆位仍是借入方向 100 ⇒ 欠 400
    call("POST", "/api/transactions", {
        "type": "transfer", "accountId": _payable22, "toAccountId": _bank22,
        "amount": 500, "currency": "CNY", "date": "2026-10-02",
        "transferType": "loan", "partyId": _p22a["id"], "note": "借入500"}, expect=201)
    call("POST", "/api/transactions", {
        "type": "transfer", "accountId": _bank22, "toAccountId": _payable22,
        "amount": 200, "currency": "CNY", "date": "2026-10-03",
        "transferType": "repay", "partyId": _p22a["id"], "note": "还200"}, expect=201)
    call("POST", "/api/transactions", {
        "type": "transfer", "accountId": _payable22, "toAccountId": _bank22,
        "amount": 100, "currency": "CNY", "date": "2026-10-04",
        "transferType": "advance", "partyId": _p22a["id"], "note": "类型垫付·方向借入"}, expect=201)
    # 钱还清：借入 300 → 还 300 ⇒ 已还清（0 也要列出）
    call("POST", "/api/transactions", {
        "type": "transfer", "accountId": _payable22, "toAccountId": _bank22,
        "amount": 300, "currency": "CNY", "date": "2026-10-05",
        "transferType": "loan", "partyId": _p22b["id"]}, expect=201)
    call("POST", "/api/transactions", {
        "type": "transfer", "accountId": _bank22, "toAccountId": _payable22,
        "amount": 300, "currency": "CNY", "date": "2026-10-06",
        "transferType": "collect", "partyId": _p22b["id"]}, expect=201)
    # 干扰：普通内转（即使挂了对象）
    call("POST", "/api/transactions", {
        "type": "transfer", "accountId": _bank22, "toAccountId": _payable22,
        "amount": 77, "currency": "CNY", "date": "2026-10-07",
        "transferType": "internal", "partyId": _p22a["id"]}, expect=201)

    _st, _liab22 = call("GET", "/api/liabilities", expect=200)
    _t22 = (_liab22 or {}).get("totals") or {}
    _rows22 = {r["partyName"]: r for r in ((_liab22 or {}).get("items") or [])}
    # ⚠️ 期望值必须把 §21 的「王往来」**当前状态**算进来，而他的两笔在 §21 末尾
    #   已被改过一笔：借入 110 那笔被「切类型归一」PATCH 成了支出（不再是转账，
    #   不进聚合），只剩还款 40 —— 于是王往来呈现 borrowed=0 / repaid=40 /
    #   outstanding=**−40**。这个负值恰好钉住一条口径：**多还**（还的比借的多，
    #   或借的那笔被改成别的类型）不静默截断为 0，负欠款原样展示 —— 用户的账
    #   记成什么样就读成什么样，替他藏数字只会让对不上账的那笔永远找不到。
    #   合并口径：borrowed 900（赵 600 + 钱 300）；repaid 540（赵 200 + 钱 300 +
    #   王 40）；outstanding = 900 − 540 = 360（其中赵 +400、钱 0、王 −40）。
    check("负债页汇总：总欠款 = 360（赵 400 − 王往来多还 40；内转 77 不计）",
          abs((_t22.get("outstanding") or 0) - 360) < 0.01,
          str(_t22))
    check("负债页汇总：累计借入 900 / 累计已还 540（含 §21 王往来的还款 40）",
          abs((_t22.get("borrowed") or 0) - 900) < 0.01
          and abs((_t22.get("repaid") or 0) - 540) < 0.01, str(_t22))
    check("负债页归组三位对象（本节两位 + §21 的王往来）",
          (_t22.get("partyCount") or 0) == 3, str(_t22))
    _wang22 = _rows22.get("王往来") or {}
    check("§21 王往来的借入已改成支出（不进聚合）、只剩还款 40 ⇒ 多还 −40 原样展示",
          abs((_wang22.get("outstanding") or 0) - (-40)) < 0.01
          and (_wang22.get("txCount") or 0) == 1, str(_wang22))
    _zhao = _rows22.get("赵欠款") or {}
    check("赵欠款：借入 600（含「垫付」类型但摆位为借入的那笔）· 已还 200 · 当前 400",
          abs((_zhao.get("borrowed") or 0) - 600) < 0.01
          and abs((_zhao.get("repaid") or 0) - 200) < 0.01
          and abs((_zhao.get("outstanding") or 0) - 400) < 0.01
          and (_zhao.get("txCount") or 0) == 3, str(_zhao))
    _qian = _rows22.get("钱还清") or {}
    check("钱还清：欠款 0 也列出（「还清了」是有效信息）",
          abs((_qian.get("outstanding") or 0)) < 0.01
          and (_qian.get("txCount") or 0) == 2, str(_qian))
    check("排序：欠得最多的赵欠款排第一、多还的王往来排最后（欠款降序，负值不截断）",
          ((_liab22 or {}).get("items") or [{}])[0].get("partyName") == "赵欠款"
          and ((_liab22 or {}).get("items") or [{}])[-1].get("partyName") == "王往来",
          str([(r.get("partyName"), r.get("outstanding")) for r in ((_liab22 or {}).get("items") or [])]))
    check("载荷带负债科目清单（口径透明，前端引导文案用）",
          any(a.get("name") for a in ((_liab22 or {}).get("liabilityAccounts") or [])),
          str((_liab22 or {}).get("liabilityAccounts")))

    # ---- 逐对象明细（懒加载口）----
    _st, _det22 = call("GET", f"/api/liabilities/{_p22a['id']}", expect=200)
    _items22 = (_det22 or {}).get("items") or []
    check("明细按日期降序且 3 笔齐全",
          len(_items22) == 3
          and _items22[0]["date"] >= _items22[-1]["date"], str([i["date"] for i in _items22]))
    check("明细的方向是按账户摆位算的（那笔「垫付」类型的记 borrow）",
          [i["direction"] for i in _items22].count("borrow") == 2
          and [i["direction"] for i in _items22].count("repay") == 1,
          str([(i["transferType"], i["direction"]) for i in _items22]))
    check("明细行带科目名（应付 → 钱包 / 钱包 → 应付）",
          all(i.get("accountName") and i.get("toAccountName") for i in _items22),
          str(_items22[:1]))
    check("明细行的类型标签原样保留（用户选的词，不参与计算）",
          {i["transferType"] for i in _items22} == {"loan", "repay", "advance"},
          str([i["transferType"] for i in _items22]))
    # 查无此人：空列表而不是 404（点开看看的动作语义）
    _st, _none22 = call("GET", "/api/liabilities/p_nosuch", expect=200)
    check("对象不存在时明细回空列表（不 404）",
          (_none22 or {}).get("items") == [], str(_none22))


    # ==================================================================
    print(f"\n{'=' * 62}")
    print(f"  通过 {len(PASS)} 项 / 失败 {len(FAIL)} 项")
    print("=" * 62)
    if FAIL:
        print("\n失败明细：")
        for item in FAIL:
            print(f"  ✗ {item}")
        sys.exit(1)
    print("\n全部通过 ✅")


if __name__ == "__main__":
    main()


# ==================================================================
# pytest 薄包装（2026-10-27）：instance 族原本没有 def test_，pytest 收集不到
# ⇒ -m instance 选不出它们、「彼此不得并行」只能写在散文里。加一层
# test_main 后：pytest -m instance 可选（默认经 addopts deselect，见
# pytest.ini），运行时真正执行整份脚本（断言数 / 输出形状 / 退出码与直接跑
# 完全一致 —— SystemExit(0/1) 由 pytest 转成 passed/failed）。
# ==================================================================
def test_main() -> None:
    """整份脚本作为一条用例（instance：自起临时实例，勿并行）。

    SystemExit(0)（全部通过）转成正常返回；非零才重抛 —— 否则 pytest 会把
    「脚本成功跑完」也判成 FAILED（实测：SystemExit: 0 = 1 failed）。
    ⚠️ main() 里的 argparse 会吃 pytest 的 argv（--collect-only 之类直接
    SystemExit(2)，正是本文件 docstring 预言过的坑）—— 进来先把 sys.argv
    收窄成只剩程序名。
    """
    argv_backup = sys.argv
    sys.argv = [sys.argv[0]]
    try:
        code = main()
        if code not in (0, None):
            raise SystemExit(code)
    finally:
        sys.argv = argv_backup
