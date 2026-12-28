# -*- coding: utf-8 -*-
"""刷新流程：抓騰訊快照＋未復權日線 → 過濾未完成 K 線 → 寫快取／snapshots。

app.py（本機 API）、refresh_cli.py、daily_job.py 共用。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable

import pandas as pd

import free_data as fd
import store
from config import HKT_OFFSET_HOURS, HISTORY_CALENDAR_DAYS, HISTORY_MAX_CALENDAR_DAYS

HKT = timezone(timedelta(hours=HKT_OFFSET_HOURS))


def _parse_date(s: Any) -> date | None:
    t = str(s or "").strip()[:10]
    if not t:
        return None
    try:
        return datetime.strptime(t, "%Y-%m-%d").date()
    except ValueError:
        return None


def filter_completed_bars(df: pd.DataFrame, completed_date: str) -> pd.DataFrame:
    """只保留 date <= 最後已完成交易日的日線（剔除交易時段未完成 K 線／未來日期）。"""
    if df is None or df.empty:
        return df
    d = df.copy()
    if "date" not in d.columns and "time_key" in d.columns:
        d["date"] = d["time_key"].astype(str).str.slice(0, 10)
    if "date" not in d.columns:
        return d.iloc[0:0]
    d["date"] = d["date"].astype(str).str.slice(0, 10)
    cut = str(completed_date or "")[:10]
    if cut:
        d = d[d["date"] <= cut]
    return d.reset_index(drop=True)


def compute_fetch_start(cfg: dict[str, Any], today: date, days: int | None = None) -> date:
    """決定日線抓取起始日：預設 2 年；如計算起始日更早則加長（上限 ~1090 曆日 ≈ 780 根 K 線）。"""
    start = today - timedelta(days=HISTORY_CALENDAR_DAYS)
    cfg_start = _parse_date((cfg or {}).get("start_date"))
    if cfg_start:
        candidate = cfg_start - timedelta(days=60)
        if candidate < start:
            start = candidate
    if days and days > 0:
        candidate = today - timedelta(days=int(days))
        if candidate < start:
            start = candidate
    floor = today - timedelta(days=HISTORY_MAX_CALENDAR_DAYS)
    if start < floor:
        start = floor
    return start


@dataclass
class RefreshOptions:
    workers: int = 3
    fetch_quotes: bool = True
    days: int | None = None
    include_legacy_check: bool = True


def refresh_codes(
    codes: Iterable[str],
    cfg: dict[str, Any] | None = None,
    options: RefreshOptions | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """刷新指定股票（快照＋日線）。任何一隻失敗不會影響其他股票；失敗時保留舊快取。"""
    opts = options or RefreshOptions()
    cfg = cfg or store.load_config()
    say = progress or (lambda _m: None)

    watch: list[str] = []
    invalid: list[str] = []
    for raw in codes or []:
        try:
            hk = fd.code_to_hk(raw)
        except ValueError:
            invalid.append(str(raw))
            continue
        if hk not in watch:
            watch.append(hk)

    if not watch:
        return {
            "ok": False,
            "total": 0,
            "success": 0,
            "failed": 0,
            "results": [],
            "invalid": invalid,
            "error": "沒有有效港股代碼",
            "expected_last_date": "",
            "fetched_at": store.now_hkt_iso(),
        }

    now_iso = store.now_hkt_iso()
    now_hkt = datetime.now(HKT)
    today = now_hkt.date()

    # 1) 快照（名稱、總股數、流通股數）
    quotes: dict[str, dict[str, Any]] = {}
    quote_errors: dict[str, str] = {}
    if opts.fetch_quotes:
        try:
            quotes, qerrs = fd.fetch_tencent_quotes(watch)
            for c, msg in qerrs:
                quote_errors[c] = msg
        except Exception as exc:  # noqa: BLE001
            say(f"騰訊行情快照失敗（將沿用舊快取股數）：{exc}")
        if quotes:
            store.upsert_snapshots(fd.snapshots_from_quotes(quotes, now_iso))

    # 2) 最後已完成交易日
    completed = fd.latest_completed_trade_date()
    say(f"最後已完成交易日：{completed}")

    # 3) 抓取範圍
    fetch_start = compute_fetch_start(cfg, today, opts.days)
    fetch_end = today
    say(f"日線抓取範圍：{fetch_start} → {fetch_end}（未復權原始價）")

    fstate = fd.FetchState(source_order=["tencent", "eastmoney"], em_breaker=2)
    snaps_all = store.load_snapshots()

    def _one(hk: str) -> dict[str, Any]:
        out: dict[str, Any] = {
            "code": hk,
            "ok": False,
            "pending": False,
            "name": "",
            "rows": 0,
            "source": "",
            "error": "",
            "note": "",
            "stale": False,
        }
        existing = store.load_cache(hk)
        q = quotes.get(hk) or {}
        snap = snaps_all.get(hk) or {}
        prelisted = bool(q.get("prelisted") or (not q.get("name") and snap.get("prelisted")))
        name = str(q.get("name") or snap.get("name") or "").strip()
        # 新上市前（騰訊報價 [40]='U'，例如招股／待上市）未有日線：不當作失敗，標記為 pending
        if prelisted and existing is None:
            out.update(
                {
                    "pending": True,
                    "name": name or hk,
                    "note": "新上市／未開始交易（未有日線）",
                }
            )
            return out
        issued = float(q.get("total_shares") or 0)
        outstanding = float(q.get("h_shares") or 0)
        if (issued <= 0 or outstanding <= 0) and existing is not None and not existing.empty:
            last = existing.iloc[-1]
            issued = issued or float(last.get("issued_shares") or 0)
            outstanding = outstanding or float(last.get("outstanding_shares") or 0)
            if not name:
                name = str(last.get("name") or "").strip()
        if issued <= 0:
            issued = outstanding
        if outstanding <= 0:
            outstanding = issued
        if not name:
            name = hk
        out["name"] = name
        if issued <= 0:
            out["error"] = "無法取得股數（快照缺股數且無舊快取）"
            return out
        try:
            raw = fd.fetch_daily_raw(hk, fetch_start, fetch_end, state=fstate)
        except Exception as exc:  # noqa: BLE001
            out["error"] = f"日線抓取失敗：{exc}"
            if existing is not None and not existing.empty:
                out["stale"] = True
                out["rows"] = int(len(existing))
                out["source"] = "cache"
            return out
        raw = filter_completed_bars(raw, completed)
        if raw is None or raw.empty:
            out["error"] = "過濾未完成 K 線後沒有日線資料"
            return out
        cache = fd.build_cache_dataframe(raw, hk, name, issued, outstanding, fetched_at=now_iso)
        if cache.empty:
            out["error"] = "日線資料整理後為空"
            return out
        store.save_cache(hk, cache)
        out.update(
            {
                "ok": True,
                "rows": int(len(cache)),
                "source": str(cache["source"].iloc[-1]),
                "first_date": str(cache["date"].iloc[0]),
                "last_date": str(cache["date"].iloc[-1]),
                "issued_shares": int(cache["issued_shares"].iloc[-1]),
                "outstanding_shares": int(cache["outstanding_shares"].iloc[-1]),
                "name": str(cache["name"].iloc[-1]),
                "stale": str(cache["date"].iloc[-1]) < completed,
            }
        )
        return out

    results_map: dict[str, dict[str, Any]] = {}
    workers = max(1, min(int(opts.workers or 3), 6, len(watch)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(_one, hk): hk for hk in watch}
        for fut in as_completed(futs):
            hk = futs[fut]
            try:
                res = fut.result()
            except Exception as exc:  # noqa: BLE001
                res = {"code": hk, "ok": False, "name": "", "rows": 0, "source": "", "error": f"{type(exc).__name__}: {exc}"}
            results_map[hk] = res
            mark = "✓" if res.get("ok") else ("⏳" if res.get("pending") else "✗")
            say(
                f"{mark} {hk} {res.get('name') or ''} {res.get('rows') or 0} 筆 "
                f"{res.get('note') or res.get('error') or ''}".strip()
            )

    results = [results_map[hk] for hk in watch]
    success = sum(1 for r in results if r.get("ok"))
    pending = sum(1 for r in results if r.get("pending") and not r.get("ok"))
    failed = len(watch) - success - pending
    return {
        "ok": success > 0 or (pending > 0 and failed == 0),
        "total": len(watch),
        "success": success,
        "pending": pending,
        "failed": failed,
        "results": results,
        "invalid": invalid,
        "expected_last_date": completed,
        "fetched_at": now_iso,
        "history_start": fetch_start.strftime("%Y-%m-%d"),
    }
