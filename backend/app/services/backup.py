"""备份与恢复：压缩包格式导出/导入。

数据分为三类分文件组织：
- config.json：配置数据（settings + currencies + instrument_kinds + tags + parties + period_closings + fx_rates）
- accounts.json：账户数据（accounts + groups + installments + recurring_plans）
- transactions.jsonl：流水数据（JSON Lines，逐行写入/读取）
- reconciliations.json：对账记录
- journal_snapshot.jsonl：分录快照（可选，流水 >= 阈值时包含）

导入时自动识别 zip / json 格式，旧版单 JSON 备份仍可导入。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import zipfile

from ..repositories.base import RepositoryError
from ..repositories.repos import Repositories
from . import serializers as S
from .ledger import _clamp, _to_date as _ledger_to_date
from ..domain.tx_types import BUY, SELL, TRANSFER

BACKUP_VERSION = 3
BACKUP_FORMAT = "ledger-zip"
JOURNAL_SNAPSHOT_THRESHOLD = 500

#: 导出时剔除的凭据类键（不离开本机）。AI 时代的 6 个 LLM 凭据键
#: （aiPanelOpenai* / aiPanelLocal*）已随 2026-10-20「报表中心」化改造删除。
#: 这层「备份不带凭据」的机制保留着，将来再有凭据类字段时在这里登记。
LLM_CREDENTIAL_KEYS: tuple[str, ...] = ()


def _sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _json_bytes(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")


def _jsonl_bytes(rows) -> bytes:
    buf = io.BytesIO()
    for row in rows:
        buf.write(json.dumps(row, ensure_ascii=False, default=str).encode("utf-8"))
        buf.write(b"\n")
    return buf.getvalue()


def _fx_rate_out(row) -> dict:
    return S.fx_rate_out(row)


def _journal_entry_out(entry) -> dict:
    return {
        "type": "entry",
        "id": entry.id,
        "date": entry.date.isoformat() if entry.date else None,
        "sourceType": entry.source_type,
        "sourceId": entry.source_id,
        "description": entry.description,
    }


def _journal_line_out(line) -> dict:
    return {
        "type": "line",
        "id": line.id,
        "entryId": line.entry_id,
        "accountId": line.account_id,
        "direction": line.direction,
        "currency": line.currency,
        "amountMinor": line.amount_minor,
        "baseAmountMinor": line.base_amount_minor,
        "rateMicro": line.rate_micro,
        "category": line.category,
    }


def export_state_zip(repos: Repositories) -> bytes:
    """导出整份账本为 zip 压缩包。

    🚨 **已知缺口（2026-10-05 记录，未修）**：载荷**不含**后加的 4 张 per-user 表
    —— `todos` / `todo_rules` / `notifications` / `attachments`。
    导出「整份账本」却丢待办与规则，属于数据缺口；而它与
    `ledger_maintenance.py::_wipe_ledger()` 是**一对**：那边也没清这几张表（详见该函数的说明）。
    ⚠️ 两者必须**一起修**：只让 `_wipe_ledger` 去清、而这里仍不导出，
    会让「导入备份」变成「静默删掉用户的待办且无法恢复」。
    附件元数据是否纳入需要产品判断（文件本体在外部网盘，备份了元数据也恢复不出文件）。
    """
    from .state import build_state

    state = build_state(repos, with_holdings=True)

    for _k in LLM_CREDENTIAL_KEYS:
        (state.get("settings") or {}).pop(_k, None)

    tx_count = len(state.get("transactions") or [])
    include_journal = tx_count >= JOURNAL_SNAPSHOT_THRESHOLD

    config = {
        "settings": state.get("settings") or {},
        "currencies": state.get("currencies") or [],
        "instrumentKinds": state.get("instrumentKinds") or [],
        "tags": state.get("tags") or [],
        "parties": state.get("parties") or [],
        "periodClosings": [
            S.period_closing_out(pc)
            for pc in repos.closings.list()
        ],
        "fxRates": [
            _fx_rate_out(r)
            for r in repos.fx_rates.list()
        ],
    }

    accounts_data = {
        "groups": state.get("groups") or [],
        "accounts": state.get("accounts") or [],
        "installments": state.get("installments") or [],
        "recurringPlans": [
            S.recurring_out(rp)
            for rp in repos.recurring.list()
        ],
        # 收入分摊计划 🚨 必须一起备份：不带它的话，流水（收款 / 摊销）会回来、
        # 计划却全没了，用户看到的是「一笔笔没有来源的收入」和一个
        # 再也解释不清的合同负债余额 —— 账仍然配平，但没人能回答「这是哪份合同」。
        "incomeShares": [
            S.income_share_out(share)
            for share in repos.income_shares.list()
        ],
    }

    transactions = state.get("transactions") or []
    reconciliations = state.get("reconciliations") or []

    files: dict[str, bytes] = {}
    files["config.json"] = _json_bytes(config)
    files["accounts.json"] = _json_bytes(accounts_data)
    files["transactions.jsonl"] = _jsonl_bytes(transactions)
    files["reconciliations.json"] = _json_bytes(reconciliations)

    if include_journal:
        journal_rows = []
        for entry in repos.journal.list():
            journal_rows.append(_journal_entry_out(entry))
            for line in entry.lines:
                journal_rows.append(_journal_line_out(line))
        files["journal_snapshot.jsonl"] = _jsonl_bytes(journal_rows)

    manifest = {
        "version": BACKUP_VERSION,
        "format": BACKUP_FORMAT,
        "exportedAt": dt.datetime.now().isoformat(timespec="seconds"),
        "includesJournalSnapshot": include_journal,
        "files": {},
    }
    for name, data in files.items():
        records = None
        if name.endswith(".jsonl"):
            records = data.count(b"\n")
        elif name == "config.json":
            records = None
        elif name == "accounts.json":
            obj = json.loads(data)
            records = len(obj.get("accounts") or [])
        elif name == "reconciliations.json":
            records = len(json.loads(data))
        manifest["files"][name] = {
            "records": records,
            "checksum": _sha256(data),
        }

    files["manifest.json"] = _json_bytes(manifest)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in ["manifest.json", "config.json", "accounts.json",
                      "transactions.jsonl", "reconciliations.json"]:
            if name in files:
                zf.writestr(name, files[name])
        if "journal_snapshot.jsonl" in files:
            zf.writestr("journal_snapshot.jsonl", files["journal_snapshot.jsonl"])
    return buf.getvalue()


def import_state_zip(repos: Repositories, zip_bytes: bytes) -> dict:
    """从 zip 压缩包导入账本，整体覆盖当前账本。"""
    from .ledger import _ensure_system_accounts, _rebuild_journal
    from .ledger_maintenance import _wipe_ledger
    from .seed import seed_instrument_kinds
    from ..modules.personal.services.seed import seed_personal_defaults as _seed_personal
    from ..domain.catalog import CURRENCY_KIND
    from ..domain.money import to_minor, to_micro, to_qty_minor
    from ..domain.double_entry import base_minor
    from ..db.base import new_id

    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile:
        raise RepositoryError("导入失败：不是有效的 zip 文件")

    names = set(zf.namelist())
    if "manifest.json" not in names:
        raise RepositoryError("导入失败：压缩包缺少 manifest.json")

    manifest = json.loads(zf.read("manifest.json"))
    if manifest.get("format") != BACKUP_FORMAT:
        raise RepositoryError(f"导入失败：不支持的备份格式 {manifest.get('format')}")

    for fname, finfo in (manifest.get("files") or {}).items():
        if fname not in names:
            raise RepositoryError(f"导入失败：压缩包缺少 {fname}")
        expected = finfo.get("checksum")
        if expected:
            actual = _sha256(zf.read(fname))
            if actual != expected:
                raise RepositoryError(f"导入失败：{fname} 校验和不匹配")

    config = json.loads(zf.read("config.json"))
    accounts_data = json.loads(zf.read("accounts.json"))

    tx_lines = zf.read("transactions.jsonl").decode("utf-8").splitlines()
    transactions = [json.loads(line) for line in tx_lines if line.strip()]

    reconciliations = json.loads(zf.read("reconciliations.json"))

    include_journal = manifest.get("includesJournalSnapshot", False)
    journal_rows = []
    if include_journal and "journal_snapshot.jsonl" in names:
        jl_lines = zf.read("journal_snapshot.jsonl").decode("utf-8").splitlines()
        journal_rows = [json.loads(line) for line in jl_lines if line.strip()]

    _wipe_ledger(repos)

    # ---- 标的类型（必须先于币种）----
    for item in config.get("instrumentKinds") or []:
        code = str(item.get("code") or "").strip().lower()
        if not code or code == CURRENCY_KIND or repos.instrument_kinds.exists(code):
            continue
        repos.instrument_kinds.create({
            "code": code,
            "name": item.get("name") or code,
            "sort": int(item.get("sort") or 0),
        })
    seed_instrument_kinds(repos)

    # ---- 币种 ----
    for cur in config.get("currencies") or []:
        code = str(cur.get("code") or "").strip().upper()
        if not code:
            continue
        repos.currencies.create({
            "code": code,
            "name": cur.get("name") or code,
            "symbol": cur.get("symbol") or code,
            "rate_micro": to_micro(cur.get("rate") or 1),
            "kind": cur.get("kind") or CURRENCY_KIND,
        })

    # ---- 分组 / 标签 / 对象 ----
    for group in accounts_data.get("groups") or []:
        gid = group.get("id")
        if not gid or repos.groups.exists(gid):
            continue
        repos.groups.create({
            "id": gid, "name": group.get("name") or gid,
            "color": group.get("color") or "#4f6ef7",
            "sort": int(group.get("sort") or 1),
        })

    valid_tag_ids = set()
    for tag in config.get("tags") or []:
        tid = tag.get("id")
        if not tid or repos.tags.exists(tid):
            continue
        repos.tags.create({
            "id": tid, "name": tag.get("name") or tid,
            "color": tag.get("color") or "#737b95",
        })
        valid_tag_ids.add(tid)

    _seed_personal(repos)
    for tag in repos.tags.list():
        valid_tag_ids.add(tag.id)

    for party in config.get("parties") or []:
        pid = party.get("id")
        if not pid or repos.parties.exists(pid):
            continue
        repos.parties.create({
            "id": pid,
            "name": party.get("name") or pid,
            "kind": party.get("kind") or "商户",
            "tag_ids": [t for t in (party.get("tagIds") or []) if t in valid_tag_ids],
        })

    # ---- 已结账期间 ----
    for pc in config.get("periodClosings") or []:
        period = pc.get("period")
        if period and not repos.closings.find_one(period=period):
            repos.closings.create({
                "period": period,
                "note": pc.get("note") or "",
            })

    # ---- 每日汇率中间价 ----
    for fx in config.get("fxRates") or []:
        currency = (fx.get("currency") or "").strip().upper()
        if not currency:
            continue
        date_str = fx.get("date")
        if not date_str:
            continue
        try:
            date_val = dt.date.fromisoformat(str(date_str)[:10])
        except ValueError:
            continue
        repos.fx_rates.upsert_rate(currency, date_val, to_micro(fx.get("rate") or 1))

    repos.session.flush()

    # ---- 账户 ----
    accounts = accounts_data.get("accounts") or []
    for acc in accounts:
        aid = acc.get("id")
        if not aid or repos.accounts.exists(aid):
            continue
        group_id = acc.get("groupId")
        if group_id and not repos.groups.exists(group_id):
            group_id = None
        acc_type = acc.get("type") or "debit"
        repos.accounts.create({
            "id": aid,
            "name": acc.get("name") or aid,
            "type": acc_type,
            "nature": acc.get("nature") or "asset",
            "currency": (acc.get("currency") or "CNY").upper(),
            "group_id": group_id,
            "initial_balance_minor": to_minor(acc.get("initialBalance") or 0),
            "icon": acc.get("icon") or "",
            "note": acc.get("note") or "",
            "archived": bool(acc.get("archived")),
            "cycle_start_day": _clamp(acc.get("cycleStartDay"), 1, 28, 1),
            "cycle_end_day": _clamp(acc.get("cycleEndDay"), 1, 31, 31),
        })

    _ensure_system_accounts(repos)
    repos.session.flush()

    # ---- 分期（先于流水）----
    valid_inst_ids: set[str] = set()
    for inst in accounts_data.get("installments") or []:
        iid = inst.get("id")
        if not iid or repos.installments.exists(iid):
            continue
        account_id = inst.get("accountId")
        if account_id and not repos.accounts.exists(account_id):
            account_id = None
        party_id = inst.get("partyId")
        if party_id and not repos.parties.exists(party_id):
            party_id = None
        repos.installments.create({
            "id": iid,
            "name": inst.get("name") or iid,
            "party_id": party_id,
            "account_id": account_id,
            "total_amount_minor": to_minor(inst.get("totalAmount") or 0),
            "currency": (inst.get("currency") or "CNY").upper(),
            "periods": max(1, int(inst.get("periods") or 1)),
            "paid_periods": max(0, int(inst.get("paidPeriods") or 0)),
            "start_date": _to_date(inst.get("startDate")) or dt.date.today(),
            "interval": inst.get("interval") or "monthly",
            "fee_rate_micro": to_micro(inst.get("feeRate") or 0),
            "category": inst.get("category") or _default_category(repos, "expense"),
            "tag_ids": [t for t in (inst.get("tagIds") or []) if t in valid_tag_ids],
            "note": inst.get("note") or "",
            "status": inst.get("status") or "active",
            "kind": inst.get("kind") or "payment",
            "contra_account_id": inst.get("contraAccountId"),
        })
        valid_inst_ids.add(iid)

    # ---- 定期交易计划 ----
    for rp in accounts_data.get("recurringPlans") or []:
        rid = rp.get("id")
        if not rid or repos.recurring.exists(rid):
            continue
        account_id = rp.get("accountId")
        if account_id and not repos.accounts.exists(account_id):
            account_id = None
        to_account_id = rp.get("toAccountId")
        if to_account_id and not repos.accounts.exists(to_account_id):
            to_account_id = None
        party_id = rp.get("partyId")
        if party_id and not repos.parties.exists(party_id):
            party_id = None
        repos.recurring.create({
            "id": rid,
            "name": rp.get("name") or rid,
            "tx_type": rp.get("txType") or "expense",
            "account_id": account_id,
            "to_account_id": to_account_id,
            "amount_minor": to_minor(rp.get("amount") or 0),
            "currency": (rp.get("currency") or "CNY").upper(),
            "interval": rp.get("interval") or "monthly",
            "start_date": _to_date(rp.get("startDate")) or dt.date.today(),
            "next_date": _to_date(rp.get("nextDate")) or dt.date.today(),
            "periods": int(rp.get("periods") or 0) or None,
            "executed_count": int(rp.get("executedCount") or 0),
            "category": rp.get("category") or _default_category(repos, rp.get("txType") or "expense"),
            "party_id": party_id,
            "note": rp.get("note") or "",
            "status": rp.get("status") or "active",
            "tag_ids": [t for t in (rp.get("tagIds") or []) if t in valid_tag_ids],
        })

    repos.session.flush()

    # ---- 收入分摊计划 ----
    # 🚨 必须排在**流水之前**建好：流水的 income_share_id 是指向它的外键，
    # 反过来的话这些流水的归属会全部落空（表现为「收入还在、合同没了」）。
    # 仍然采用「指不到就置 None」的宽容策略，与上面几张表一致。
    for sh in accounts_data.get("incomeShares") or []:
        sid = sh.get("id")
        if not sid or repos.income_shares.exists(sid):
            continue

        def _acc(value):
            return value if value and repos.accounts.exists(value) else None

        repos.income_shares.create({
            "id": sid,
            "name": sh.get("name") or sid,
            "party_id": sh.get("partyId") if sh.get("partyId")
            and repos.parties.exists(sh.get("partyId")) else None,
            "total_amount_minor": to_minor(sh.get("totalAmount") or 0),
            "currency": (sh.get("currency") or "CNY").upper(),
            "account_id": _acc(sh.get("accountId")),
            "liability_account_id": _acc(sh.get("liabilityAccountId")),
            "income_account_id": _acc(sh.get("incomeAccountId")),
            "interval": sh.get("interval") or "monthly",
            "start_date": _to_date(sh.get("startDate")) or dt.date.today(),
            "periods": max(1, int(sh.get("periods") or 12)),
            "received_at": _to_date(sh.get("receivedAt")) or dt.date.today(),
            # receipt_tx_id 留空：它指向的那条收款流水在下面才导入，
            # 此刻填了也是悬空引用。详情页的「收款凭证编号」会退化为空串，
            # 不影响任何金额 —— 凭证是按 source_id 现算的。
            "status": sh.get("status") or "active",
            "terminated_at": _to_datetime(sh.get("terminatedAt")),
            "note": sh.get("note") or "",
        })

    # ---- 流水 ----
    from .ledger import _resolve_instrument_account
    tx_rows: list[dict] = []
    for tx in transactions:
        account_id = tx.get("accountId")
        if account_id and not repos.accounts.exists(account_id):
            account_id = None
        to_account_id = tx.get("toAccountId")
        if to_account_id and not repos.accounts.exists(to_account_id):
            to_account_id = None
        party_id = tx.get("partyId")
        if party_id and not repos.parties.exists(party_id):
            party_id = None
        installment_id = tx.get("installmentId")
        if installment_id and installment_id not in valid_inst_ids:
            installment_id = None
        #: 收入分摊归属：同样「指不到就置 None」。丢了它，那笔收款 / 摊销
        #: 流水还在、金额还在，但再也不知道它属于哪份合同 —— 详情页的期数列表
        #: 会全变成「未执行」，而账已经发生过了。
        income_share_id = tx.get("incomeShareId")
        if income_share_id and not repos.income_shares.exists(income_share_id):
            income_share_id = None

        currency = (tx.get("currency") or "CNY").upper()
        cur = repos.currencies.get(currency)
        rate_micro = int(cur.rate_micro) if cur else 1_000_000
        amount_minor = to_minor(tx.get("amount") or 0)
        base_amount_minor = base_minor(amount_minor, rate_micro)

        tx_type = tx.get("type") or "expense"
        instrument = (tx.get("instrument") or "").strip().upper()
        if tx_type in {BUY, SELL}:
            fund_id = account_id if tx_type == BUY else to_account_id
            fund_acc = repos.accounts.get(fund_id) if fund_id else None
            if fund_acc is None:
                continue
            if not instrument:
                sec_id = to_account_id if tx_type == BUY else account_id
                sec_acc = repos.accounts.get(sec_id) if sec_id else None
                instrument = (sec_acc.currency if sec_acc else "") or ""
            if not instrument:
                continue
            holding = _resolve_instrument_account(repos, instrument)
            account_id = fund_acc.id if tx_type == BUY else holding.id
            to_account_id = holding.id if tx_type == BUY else fund_acc.id

        row_kind = (tx.get("kind") or "").strip()
        if not row_kind:
            instrument_row = repos.currencies.get(instrument) if instrument else None
            row_kind = (instrument_row.kind if instrument_row else "") or CURRENCY_KIND

        tx_rows.append({
            "id": tx.get("id") or new_id("t_"),
            "date": _to_date(tx.get("date")) or dt.date.today(),
            "time": _to_time(tx.get("time")),
            "type": tx_type,
            "account_id": account_id,
            "to_account_id": to_account_id,
            "amount_minor": amount_minor,
            "to_amount_minor": 0,
            "currency": currency,
            "rate_micro": rate_micro,
            "base_amount_minor": base_amount_minor,
            "qty_minor": to_qty_minor(tx.get("qty") or 0),
            "price_micro": to_micro(tx.get("price") or 0),
            "instrument": instrument,
            "kind": row_kind,
            "category": tx.get("category") or _default_category(repos, tx_type),
            "party_id": party_id,
            # 往来类型：备份里没有（老版本导出的包）时按非转账一律回 internal，
            # 与迁移 0029 给老库行落的默认值同口径 —— 导入不引入第二种取值来源。
            "transfer_type": (
                (tx.get("transferType") or "internal")
                if tx_type == TRANSFER else "internal"
            ),
            "note": tx.get("note") or "",
            "installment_id": installment_id,
            "income_share_id": income_share_id,
            "period_index": tx.get("periodIndex"),
            "tags": [t for t in (tx.get("tagIds") or []) if t in valid_tag_ids],
        })

    for row in tx_rows:
        tag_ids = row.pop("tags")
        obj = repos.transactions.create(row)
        if tag_ids:
            repos.transactions.update(obj, {"tag_ids": tag_ids})

    # ---- 对账 ----
    for recon in reconciliations:
        account_id = recon.get("accountId")
        if account_id and not repos.accounts.exists(account_id):
            account_id = None
        repos.reconciliations.create({
            "id": recon.get("id") or new_id("r_"),
            "account_id": account_id,
            "date": _to_date(recon.get("date")) or dt.date.today(),
            "statement_balance_minor": to_minor(recon.get("statementBalance") or 0),
            "system_balance_minor": to_minor(recon.get("systemBalance") or 0),
            "diff_minor": to_minor(recon.get("diff") or 0),
            "status": recon.get("status") or "balanced",
            "note": recon.get("note") or "",
        })

    # ---- 设置 ----
    raw_settings = config.get("settings") or {}
    if raw_settings:
        from .ledger import update_settings
        patch: dict = {}
        if raw_settings.get("baseCurrency"):
            patch["base_currency"] = str(raw_settings["baseCurrency"]).upper()
        if raw_settings.get("theme"):
            patch["theme"] = raw_settings["theme"]
        if raw_settings.get("accent"):
            patch["accent"] = raw_settings["accent"]
        if isinstance(raw_settings.get("navOrder"), list):
            patch["nav_order"] = raw_settings["navOrder"]
        if isinstance(raw_settings.get("navGroups"), list):
            patch["nav_groups"] = raw_settings["navGroups"]
        wp = raw_settings.get("wallpaper")
        if isinstance(wp, dict):
            patch["wallpaper"] = {
                "id": wp.get("id") or "none",
                "custom": wp.get("custom"),
                "opacity": wp.get("opacity") or 0.78,
                "blur": wp.get("blur") or 16,
            }
        if patch:
            update_settings(repos, patch)

    repos.session.flush()

    # ---- 分录处理 ----
    if include_journal and journal_rows:
        _load_journal_snapshot(repos, journal_rows)
    else:
        from . import recompute as recompute_service

        # 备份恢复是整本替换 ⇒ 人工兜底全量（原因码 maintenance_forced）。
        _rebuild_journal(
            repos, recompute_service.maintenance_scope(repos, "backup.restore"))

    return {
        "imported": True,
        "recovered": {
            "accounts": len(accounts),
            "transactions": len(tx_rows),
        },
    }


def _load_journal_snapshot(repos: Repositories, journal_rows: list[dict]) -> None:
    """从分录快照直接加载，跳过重建。"""
    from ..db.base import new_id
    from ..db.models import JournalLine

    entry_id_map: dict[str, str] = {}

    for row in journal_rows:
        if row.get("type") == "entry":
            old_id = row.get("id")
            entry = repos.journal.create({
                "date": _to_date(row.get("date")) or dt.date.today(),
                "source_type": row.get("sourceType") or "transaction",
                "source_id": row.get("sourceId"),
                "description": row.get("description") or "",
            })
            if old_id:
                entry_id_map[old_id] = entry.id
        elif row.get("type") == "line":
            old_entry_id = row.get("entryId")
            new_entry_id = entry_id_map.get(old_entry_id) if old_entry_id else None
            if not new_entry_id:
                continue
            repos.session.add(JournalLine(
                id=new_id("l_"),
                user_id=repos.user_id,
                ledger_id=repos.ledger_id,
                entry_id=new_entry_id,
                account_id=row.get("accountId"),
                direction=row.get("direction") or "debit",
                currency=row.get("currency") or "CNY",
                amount_minor=int(row.get("amountMinor") or 0),
                base_amount_minor=int(row.get("baseAmountMinor") or 0),
                rate_micro=int(row.get("rateMicro") or 1_000_000),
                category=row.get("category"),
            ))
    repos.session.flush()


def _to_date(value, *, strict: bool = False) -> dt.date | None:
    """导入用宽松日期解析（``strict=False`` 默认）—— 委托给 ``ledger._to_date``。"""
    return _ledger_to_date(value, strict=strict)


def _to_time(value) -> dt.time | None:
    """``"HH:MM"`` / ``time`` → ``time``，空值 → None。给 transactions.time 用。"""
    if value is None or value == "":
        return None
    if isinstance(value, dt.time):
        return value
    try:
        return dt.time.fromisoformat(str(value))
    except ValueError:
        return None


def _to_datetime(value) -> dt.datetime | None:
    """ISO 字符串 → ``datetime``（给 ``terminated_at`` 这类时间戳列用）。

    刻意不拿 ``_to_date`` 的结果去填：那是 ``date``，塞进 ``DateTime`` 列会
    被驱动截成当天零点，而终止时间恰恰需要区分「哪一天点的」—— 补录一份
    昨天终止的合同时，``created_at`` 与 ``terminated_at`` 就都成了今天，
    排序与排查全都乱掉。
    """
    if value is None or value == "":
        return None
    if isinstance(value, dt.datetime):
        return value
    if isinstance(value, dt.date):
        return dt.datetime.combine(value, dt.time.min)
    raw = str(value).strip().replace("Z", "+00:00")
    try:
        return dt.datetime.fromisoformat(raw)
    except ValueError:
        pass
    try:
        return dt.datetime.fromisoformat(raw[:19])
    except ValueError:
        return None


def _default_category(repos: Repositories, tx_type: str) -> str:
    from .ledger import default_category
    return default_category(repos, tx_type)