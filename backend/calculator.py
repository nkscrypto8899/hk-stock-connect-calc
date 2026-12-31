# -*- coding: utf-8 -*-
"""
入通價核心計算（與原 index.html 公式及 Excel 模板一致，前後端共用同一套定義）。

公式
----
N  = 計算起始日 至 最後交易日 的交易日數（只計該期間內的日線）
R  = NETWORKDAYS.INTL(最後交易日 + 1, 目標日, 周末, 假日表)
現有日均流通市值(億) = AVERAGE(每日收市價 × 流通股數) ÷ 1億
所需未來日均流通市值(億) = (目標市值 × (N + R) − 現有日均流通市值 × N) ÷ R
所需未來日均股價 = 所需未來日均流通市值 × 1億 ÷ 流通股數
溢價 = (所需股價 ÷ 現價 − 1) × 100%

狀態：溢價 <= 0 → reached（🟢 已達標）；<= 50% → near（🟡 接近）；> 50% → far（🔴 未達標）
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

import pandas as pd

YI = 100_000_000.0
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NEAR_PREMIUM_PCT = 50.0
MONTHLY_TURNOVER_THRESHOLD_PCT = 0.05
HKT = timezone(timedelta(hours=8))


def parse_holidays(value: Any) -> set[str]:
    """'2026-01-01;2026-02-17' 或 list → set[str]。"""
    if value is None:
        return set()
    if isinstance(value, str):
        parts = re.split(r"[;,\s]+", value)
    elif isinstance(value, (list, tuple, set)):
        parts = [str(x) for x in value]
    else:
        parts = [str(value)]
    return {p.strip() for p in parts if DATE_RE.match(p.strip())}


def holidays_to_string(value: Any) -> str:
    return ";".join(sorted(parse_holidays(value)))


def networkdays_intl(start_str: str, end_str: str, holidays: Iterable[str] | None = None) -> int:
    """計 start_str 至 end_str（含頭尾）的週一至週五日數，扣除假日表。"""
    try:
        d = datetime.strptime(str(start_str)[:10], "%Y-%m-%d").date()
        end = datetime.strptime(str(end_str)[:10], "%Y-%m-%d").date()
    except Exception:
        return 0
    if d > end:
        return 0
    hol = set(holidays or [])
    count = 0
    while d <= end:
        if d.weekday() < 5 and d.strftime("%Y-%m-%d") not in hol:
            count += 1
        d += timedelta(days=1)
    return count


def _to_date(s: Any) -> date:
    return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()


def _f(v: Any, default: float = 0.0) -> float:
    try:
        if v is None:
            return default
        f = float(v)
        return f if f == f else default
    except Exception:
        return default


def normalize_rows(rows: Any) -> list[dict[str, Any]]:
    """接受 DataFrame 或 list[dict]，輸出排序後、欄位齊全的 row dict list。"""
    if rows is None:
        return []
    if isinstance(rows, pd.DataFrame):
        recs = rows.to_dict(orient="records")
    else:
        recs = [dict(r) for r in rows if isinstance(r, dict)]
    out: list[dict[str, Any]] = []
    for r in recs:
        ds = str(r.get("date") or r.get("time_key") or "")[:10]
        if not DATE_RE.match(ds):
            continue
        close = _f(r.get("close"))
        if close <= 0:
            continue
        issued = int(round(_f(r.get("issued_shares"))))
        outstanding = int(round(_f(r.get("outstanding_shares"))))
        out.append(
            {
                "date": ds,
                "open": _f(r.get("open")),
                "close": close,
                "high": _f(r.get("high")),
                "low": _f(r.get("low")),
                "volume": _f(r.get("volume")),
                "amount": _f(r.get("amount"), _f(r.get("turnover"))),
                "change_rate": _f(r.get("change_rate")),
                "issued_shares": issued,
                "outstanding_shares": outstanding,
            }
        )
    # 同日重複取最後一條，按日期排序
    by_date: dict[str, dict[str, Any]] = {}
    for r in out:
        by_date[r["date"]] = r
    return [by_date[d] for d in sorted(by_date)]


def calc_monthly_turnover(
    rows: Any,
    expected_last_date: str | None = None,
    threshold_pct: float = MONTHLY_TURNOVER_THRESHOLD_PCT,
    today_hkt: str | None = None,
) -> dict[str, Any]:
    """計每月平均換手率。

    每日換手率(%) = volume ÷ outstanding_shares × 100
    月平均 = 該月每日換手率算術平均（volume=0 的日子計 0%，照計入平均）
    完全冇日線 row 的月份略過；最新月份截至 expected_last_date，若該月未完結標 incomplete。
    達標標準：月平均 > threshold_pct（嚴格大於，用未四捨五入原始值比較）。
    """
    all_rows = normalize_rows(rows)
    exp = str(expected_last_date or "")[:10]
    if not DATE_RE.match(exp):
        exp = all_rows[-1]["date"] if all_rows else ""
    filtered = [r for r in all_rows if r["date"] <= exp] if exp else all_rows
    out: dict[str, Any] = {
        "thresholdPct": float(threshold_pct),
        "latest": None,
        "months": [],
    }
    if not filtered:
        return out

    fallback_shares = 0.0
    for r in reversed(filtered):
        if r["outstanding_shares"] > 0:
            fallback_shares = float(r["outstanding_shares"])
            break

    groups: dict[str, list[float]] = {}
    for r in filtered:
        shares = float(r["outstanding_shares"]) if r["outstanding_shares"] > 0 else fallback_shares
        daily_pct = (float(r["volume"]) / shares * 100.0) if shares > 0 else 0.0
        groups.setdefault(r["date"][:7], []).append(daily_pct)

    today_month = str(today_hkt or datetime.now(HKT).strftime("%Y-%m-%d"))[:7]
    expected_month = exp[:7]
    months: list[dict[str, Any]] = []
    for month in sorted(groups.keys(), reverse=True):
        vals = groups[month]
        avg = sum(vals) / len(vals)
        # round 到 10 位小數避免浮點誤差令「剛好 0.05%」誤判為大於 0.05%
        months.append(
            {
                "month": month,
                "avgTurnoverPct": avg,
                "tradingDays": len(vals),
                "qualified": bool(round(avg, 10) > threshold_pct),
                "incomplete": bool(month == expected_month and expected_month == today_month),
            }
        )
    out["months"] = months
    if months:
        latest = dict(months[0])
        latest["asOfDate"] = exp
        out["latest"] = latest
    return out


def classify(premium_pct: Any, data_error: str | None = None) -> str:
    if data_error:
        return "error"
    p = _f(premium_pct, 0.0)
    if p <= 0:
        return "reached"
    if p <= NEAR_PREMIUM_PCT:
        return "near"
    return "far"


def status_label(status: str) -> str:
    return {
        "reached": "🟢 已達標",
        "near": "🟡 接近",
        "far": "🔴 未達標",
        "pending": "⏳ 新上市",
        "error": "⚠️ 數據異常",
    }.get(status, status)


def calc_stock(
    rows: Any,
    target_date: str,
    target_circ: float,
    start_date: str | None = None,
    holidays: Any = None,
    current_shares: float | None = None,
) -> dict[str, Any]:
    """計算單隻股票。回傳欄位名與原 index.html calcStock() 一致（camelCase）。"""
    all_rows = normalize_rows(rows)
    target_date = str(target_date or "")[:10]
    start_date = str(start_date or "")[:10] or None
    target_circ = _f(target_circ)

    base: dict[str, Any] = {
        "N": 0, "lastDate": "", "latestClose": 0.0, "avgClose": 0.0,
        "avgCircMcapYi": 0.0, "circMcapYi": 0.0, "avgTurnover": 0.0, "avgMcapYi": 0.0,
        "issuedShares": 0, "outstandingShares": 0, "issuedYi": 0.0, "outstandingYi": 0.0,
        "R": 0, "requiredFutCirc": 0.0, "requiredPrice": 0.0, "premiumPct": 0.0,
        "high": 0.0, "low": 0.0, "firstDate": "", "startDate": start_date or "",
        "targetDate": target_date, "targetCirc": target_circ, "nextDate": "",
        "dataError": "",
    }
    if not all_rows:
        base["dataError"] = "沒有日線資料"
        return base
    if not DATE_RE.match(target_date):
        base["dataError"] = "目標日期格式錯誤"
        return base
    if target_circ <= 0:
        base["dataError"] = "目標市值必須大於 0"
        return base

    hol = parse_holidays(holidays)
    filtered = [r for r in all_rows if (not start_date or r["date"] >= start_date)]
    last_row = all_rows[-1]
    last_date = last_row["date"]
    latest_close = last_row["close"]
    base.update(
        {
            "lastDate": last_date,
            "latestClose": latest_close,
            "firstDate": all_rows[0]["date"],
            "high": max(r["high"] for r in all_rows),
            "low": min(r["low"] for r in all_rows),
            "issuedShares": last_row["issued_shares"],
            "outstandingShares": last_row["outstanding_shares"],
        }
    )
    N = len(filtered)
    if N == 0:
        base["dataError"] = "計算起始日之後沒有交易數據"
        return base

    issued_shares = last_row["issued_shares"]
    outstanding_shares = last_row["outstanding_shares"]
    if outstanding_shares <= 0 and current_shares:
        outstanding_shares = int(round(_f(current_shares)))
    if issued_shares <= 0 and outstanding_shares > 0:
        issued_shares = outstanding_shares
    if issued_shares <= 0 and outstanding_shares <= 0:
        base["dataError"] = "缺少股數資料"
        base["N"] = N
        return base

    sum_close = 0.0
    sum_circ = 0.0
    sum_turnover = 0.0
    sum_mcap = 0.0
    for r in filtered:
        close = r["close"]
        sum_close += close
        sum_circ += close * outstanding_shares
        sum_turnover += r["amount"]
        sum_mcap += close * issued_shares
    avg_close = sum_close / N
    avg_circ_yi = sum_circ / N / YI
    avg_turnover = sum_turnover / N
    avg_mcap_yi = sum_mcap / N / YI
    circ_mcap_yi = latest_close * outstanding_shares / YI

    next_day = (_to_date(last_date) + timedelta(days=1)).strftime("%Y-%m-%d")
    R = networkdays_intl(next_day, target_date, hol)
    if R > 0:
        required_fut_circ = (target_circ * (N + R) - avg_circ_yi * N) / R
        required_price = (required_fut_circ * YI) / outstanding_shares if outstanding_shares > 0 else 0.0
    else:
        required_fut_circ = 0.0
        required_price = 0.0
    premium_pct = (required_price / latest_close - 1.0) * 100.0 if latest_close > 0 else 0.0

    base.update(
        {
            "N": N,
            "avgClose": avg_close,
            "avgCircMcapYi": avg_circ_yi,
            "circMcapYi": circ_mcap_yi,
            "avgTurnover": avg_turnover,
            "avgMcapYi": avg_mcap_yi,
            "issuedShares": int(issued_shares),
            "outstandingShares": int(outstanding_shares),
            "issuedYi": issued_shares / YI,
            "outstandingYi": outstanding_shares / YI,
            "R": R,
            "requiredFutCirc": required_fut_circ,
            "requiredPrice": required_price,
            "premiumPct": premium_pct,
            "nextDate": next_day,
        }
    )
    return base
