# -*- coding: utf-8 -*-
"""資料儲存層：config.csv、watchlist.csv、日線快取、snapshots.json、計算結果組裝。"""
from __future__ import annotations

import csv
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

import calculator as calc_mod
import free_data as fd
from config import CACHE_DIR, CONFIG_CSV, HKT_OFFSET_HOURS, SNAPSHOTS_JSON, WATCHLIST_CSV

HKT = timezone(__import__("datetime").timedelta(hours=HKT_OFFSET_HOURS))
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

CONFIG_DEFAULTS: dict[str, Any] = {
    "start_date": "",
    "target_date": "",
    "target_circ": 93.0,
    "holidays": "",
    "default_days": 365,
}
CONFIG_KEYS = ("start_date", "target_date", "target_circ", "holidays", "default_days")


def atomic_replace(tmp: Path, dst: Path, retries: int = 6, delay: float = 0.12) -> None:
    """Windows 上 dst 可能被防毒／索引／其他執行緒短暫鎖住 → PermissionError 時自動重試。"""
    last: Exception | None = None
    for i in range(max(1, retries)):
        try:
            tmp.replace(dst)
            return
        except PermissionError as exc:
            last = exc
            time.sleep(delay * (i + 1))
    if last is not None:
        raise last


def now_hkt_iso() -> str:
    return datetime.now(HKT).replace(microsecond=0).isoformat()


def now_hkt_str() -> str:
    return datetime.now(HKT).strftime("%Y-%m-%d %H:%M HKT")


def _valid_date(s: Any) -> str | None:
    t = str(s or "").strip()
    if not DATE_RE.match(t):
        return None
    try:
        datetime.strptime(t, "%Y-%m-%d")
        return t
    except ValueError:
        return None


# ==========================================================================
# config.csv
# ==========================================================================
def _read_config_pairs() -> list[list[str]]:
    pairs: list[list[str]] = []
    if CONFIG_CSV.exists():
        with open(CONFIG_CSV, "r", encoding="utf-8-sig", newline="") as f:
            for row in csv.reader(f):
                if not row:
                    continue
                key = str(row[0]).strip()
                if not key or key.lower() == "key":
                    continue
                val = str(row[1]).strip() if len(row) > 1 else ""
                pairs.append([key, val])
    return pairs


def load_config() -> dict[str, Any]:
    cfg = dict(CONFIG_DEFAULTS)
    for key, val in _read_config_pairs():
        if key == "start_date":
            v = _valid_date(val)
            if v:
                cfg["start_date"] = v
        elif key == "target_date":
            v = _valid_date(val)
            if v:
                cfg["target_date"] = v
        elif key == "target_circ":
            try:
                f = float(val)
                if f > 0:
                    cfg["target_circ"] = f
            except Exception:
                pass
        elif key == "holidays":
            cfg["holidays"] = calc_mod.holidays_to_string(val)
        elif key == "default_days":
            try:
                n = int(float(val))
                if 1 <= n <= 3650:
                    cfg["default_days"] = n
            except Exception:
                pass
    # 如 config 檔不存在或欄位缺漏，寫回完整預設（方便新安裝）
    if not CONFIG_CSV.exists():
        try:
            save_config({})
        except Exception:
            pass
    return cfg


def save_config(updates: dict[str, Any] | None = None) -> dict[str, Any]:
    updates = dict(updates or {})
    pairs = _read_config_pairs()
    current = {k: v for k, v in pairs}

    if "start_date" in updates and updates["start_date"] not in (None, ""):
        v = _valid_date(updates["start_date"])
        if not v:
            raise ValueError(f"開始日期格式錯誤：{updates['start_date']}（應為 YYYY-MM-DD）")
        current["start_date"] = v
    if "target_date" in updates and updates["target_date"] not in (None, ""):
        v = _valid_date(updates["target_date"])
        if not v:
            raise ValueError(f"目標日期格式錯誤：{updates['target_date']}（應為 YYYY-MM-DD）")
        current["target_date"] = v
    if "target_circ" in updates and updates["target_circ"] not in (None, ""):
        try:
            f = float(updates["target_circ"])
        except (TypeError, ValueError):
            raise ValueError(f"目標市值格式錯誤：{updates['target_circ']}")
        if not (f > 0):
            raise ValueError("目標市值必須大於 0")
        current["target_circ"] = str(f)
    if "holidays" in updates and updates["holidays"] is not None:
        raw = str(updates["holidays"])
        tokens = [t for t in re.split(r"[;,\s]+", raw) if t]
        bad = [t for t in tokens if not _valid_date(t)]
        if bad:
            raise ValueError(f"假日日期格式錯誤：{', '.join(bad[:5])}（應為 YYYY-MM-DD）")
        current["holidays"] = ";".join(sorted(set(tokens)))
    if "default_days" in updates and updates["default_days"] not in (None, ""):
        try:
            n = int(float(updates["default_days"]))
        except (TypeError, ValueError):
            raise ValueError("default_days 格式錯誤")
        if not (1 <= n <= 3650):
            raise ValueError("default_days 必須界乎 1–3650")
        current["default_days"] = str(n)

    sd = current.get("start_date") or CONFIG_DEFAULTS["start_date"]
    td = current.get("target_date") or CONFIG_DEFAULTS["target_date"]
    if sd and td and sd > td:
        raise ValueError("開始日期不可晚於目標日期")

    merged = dict(CONFIG_DEFAULTS)
    merged.update({k: v for k, v in current.items() if k in CONFIG_KEYS})
    merged["holidays"] = calc_mod.holidays_to_string(current.get("holidays", ""))
    if not merged.get("target_circ"):
        merged["target_circ"] = CONFIG_DEFAULTS["target_circ"]
    # 保留未知 key
    out_pairs: list[list[str]] = []
    written: set[str] = set()
    for k in CONFIG_KEYS:
        out_pairs.append([k, str(merged.get(k, ""))])
        written.add(k)
    for k, v in current.items():
        if k not in written:
            out_pairs.append([k, v])

    CONFIG_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_CSV, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["key", "value"])
        writer.writerows(out_pairs)
    return load_config()


# ==========================================================================
# watchlist.csv
# ==========================================================================
def read_watchlist() -> list[str]:
    if not WATCHLIST_CSV.exists():
        return []
    codes: list[str] = []
    try:
        with open(WATCHLIST_CSV, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames and "code" in [c.strip() for c in reader.fieldnames]:
                raw_vals = [ (row.get("code") or "").strip() for row in reader ]
            else:
                f.seek(0)
                raw_vals = [row[0].strip() for row in csv.reader(f) if row]
    except Exception:
        return []
    for raw in raw_vals:
        if not raw or raw.lower() == "code":
            continue
        try:
            hk = fd.code_to_hk(raw)
        except ValueError:
            continue
        if hk not in codes:
            codes.append(hk)
    return codes


def write_watchlist(codes: list[str]) -> list[str]:
    norm: list[str] = []
    for c in codes:
        try:
            hk = fd.code_to_hk(c)
        except ValueError:
            continue
        if hk not in norm:
            norm.append(hk)
    WATCHLIST_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(WATCHLIST_CSV, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["code"])
        for c in norm:
            writer.writerow([c])
    return norm


def add_to_watchlist(codes: list[str]) -> tuple[list[str], list[str], list[str]]:
    """回傳 (added, existing, invalid_tokens)。codes 可為已 normalize 或原始 token。"""
    current = read_watchlist()
    added: list[str] = []
    existing: list[str] = []
    invalid: list[str] = []
    for raw in codes:
        try:
            hk = fd.code_to_hk(raw)
        except ValueError:
            invalid.append(str(raw))
            continue
        if hk in current:
            existing.append(hk)
        else:
            current.append(hk)
            added.append(hk)
    if added:
        write_watchlist(current)
    return added, existing, invalid


def remove_from_watchlist(code: str) -> bool:
    hk = fd.code_to_hk(code)
    current = read_watchlist()
    new_codes = [c for c in current if c != hk]
    if len(new_codes) == len(current):
        return False
    write_watchlist(new_codes)
    return True


# ==========================================================================
# 快取
# ==========================================================================
def cache_path(code: str) -> Path:
    hk = fd.code_to_hk(code)
    return CACHE_DIR / f"{hk.replace('.', '_')}.csv"


def load_cache(code: str) -> pd.DataFrame | None:
    p = cache_path(code)
    if not p.exists():
        return None
    try:
        df = fd.load_kline_csv(p)
    except Exception:
        return None
    if df is None or df.empty:
        return None
    return df


def save_cache(code: str, df: pd.DataFrame) -> str:
    p = cache_path(code)
    p.parent.mkdir(parents=True, exist_ok=True)
    out = fd.normalize_cache_df(df, code=code)
    tmp = p.with_name(p.name + ".tmp")
    out.to_csv(tmp, index=False, encoding="utf-8-sig")
    atomic_replace(tmp, p)
    return str(p)


def delete_cache(code: str) -> bool:
    p = cache_path(code)
    try:
        if p.exists():
            p.unlink()
            return True
    except OSError:
        pass
    return False


# ==========================================================================
# snapshots.json
# ==========================================================================
def load_snapshots() -> dict[str, dict[str, Any]]:
    if not SNAPSHOTS_JSON.exists():
        return {}
    try:
        data = json.loads(SNAPSHOTS_JSON.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_snapshots(data: dict[str, dict[str, Any]]) -> None:
    SNAPSHOTS_JSON.parent.mkdir(parents=True, exist_ok=True)
    tmp = SNAPSHOTS_JSON.with_name(SNAPSHOTS_JSON.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    atomic_replace(tmp, SNAPSHOTS_JSON)


def upsert_snapshots(updates: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    data = load_snapshots()
    data.update(updates or {})
    save_snapshots(data)
    return data


def remove_snapshot(code: str) -> None:
    data = load_snapshots()
    if code in data:
        data.pop(code, None)
        save_snapshots(data)


# ==========================================================================
# 股票清單 / 計算結果
# ==========================================================================
def _display_code(code: str) -> str:
    return code.split(".")[-1]


def _live_from_snapshot(snap: dict[str, Any] | None) -> dict[str, Any]:
    s = snap or {}
    return {
        "lastPrice": s.get("last_price"),
        "prevClose": s.get("prev_close"),
        "changePct": s.get("change_pct"),
        "quoteTime": s.get("quote_time") or "",
        "turnover": s.get("turnover"),
        "marketCap": s.get("market_cap"),
        "floatMarketCap": s.get("float_market_cap"),
        "totalShares": s.get("total_shares"),
        "hShares": s.get("h_shares"),
        "lotSize": s.get("lot_size"),
        "currency": s.get("currency") or "HKD",
        "listingStatus": s.get("listing_status") or "",
        "prelisted": bool(s.get("prelisted")),
        "suspension": bool(s.get("suspension")),
        "fetchedAt": s.get("fetched_at") or "",
    }


def stock_meta(
    code: str,
    snaps: dict[str, dict[str, Any]],
    expected_last_date: str | None = None,
) -> dict[str, Any]:
    hk = fd.code_to_hk(code)
    snap = snaps.get(hk) or {}
    df = load_cache(hk)
    prelisted = bool(snap.get("prelisted") or snap.get("listing_status") == "U")
    error = ""
    stats: dict[str, Any] = {
        "rows": 0,
        "firstDate": "",
        "lastDate": "",
        "source": "",
        "fetchedAt": "",
        "stale": False,
        "expectedLastDate": expected_last_date or "",
        "error": "",
        "usedFutuCache": False,
        "pendingListing": False,
        "pendingListingText": "",
    }
    name = str(snap.get("name") or "")
    if df is not None and not df.empty:
        stats["rows"] = int(len(df))
        stats["firstDate"] = str(df["date"].iloc[0])[:10]
        stats["lastDate"] = str(df["date"].iloc[-1])[:10]
        stats["source"] = str(df["source"].iloc[-1] or "")
        stats["fetchedAt"] = str(df["fetched_at"].iloc[-1] or "") if "fetched_at" in df.columns else ""
        stats["usedFutuCache"] = stats["source"] == "futu_legacy"
        if not name:
            name = str(df["name"].iloc[-1] or "")
        if expected_last_date and stats["lastDate"] < expected_last_date:
            stats["stale"] = True
    elif prelisted:
        # 新上市前（騰訊報價 status 'U'）：未有日線屬正常，唔算數據異常
        stats["pendingListing"] = True
        stats["pendingListingText"] = "新上市／未開始交易（未有日線）"
    else:
        error = "未快取日線資料"
        stats["error"] = error
    return {
        "code": hk,
        "displayCode": _display_code(hk),
        "name": name or hk,
        "stats": stats,
        "live": _live_from_snapshot(snap),
        "pendingListing": bool(stats["pendingListing"]),
    }


def build_stock_list(
    expected_last_date: str | None = None,
    codes: list[str] | None = None,
) -> list[dict[str, Any]]:
    snaps = load_snapshots()
    watchlist = list(codes) if codes is not None else read_watchlist()
    return [stock_meta(c, snaps, expected_last_date) for c in watchlist]


def compute_result(
    meta: dict[str, Any],
    config: dict[str, Any],
    df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    code = meta["code"]
    calc = calc_mod.calc_stock(
        df if df is not None else [],
        target_date=config.get("target_date", ""),
        target_circ=float(config.get("target_circ") or 0),
        start_date=config.get("start_date", ""),
        holidays=config.get("holidays", ""),
    )
    data_error = calc.get("dataError") or ""
    live = meta.get("live") or {}
    stats = meta.get("stats") or {}
    pending_listing = bool(meta.get("pendingListing") or stats.get("pendingListing"))
    if df is None:
        data_error = "新上市／未開始交易（未有日線）" if pending_listing else "未快取日線資料"
    if pending_listing and df is None:
        status = "pending"
    else:
        status = calc_mod.classify(calc.get("premiumPct"), data_error or None)
    expected_last = str(stats.get("expectedLastDate") or "")
    monthly_turnover = calc_mod.calc_monthly_turnover(
        df if df is not None else [],
        expected_last_date=expected_last,
    )
    result = dict(calc)
    result.update(
        {
            "monthlyTurnover": monthly_turnover,
            "code": code,
            "displayCode": meta.get("displayCode") or _display_code(code),
            "name": meta.get("name") or code,
            "status": status,
            "statusLabel": calc_mod.status_label(status),
            "pendingListing": pending_listing,
            "stale": bool(stats.get("stale")),
            "livePrice": live.get("lastPrice"),
            "liveChangePct": live.get("changePct"),
            "quoteTime": live.get("quoteTime") or "",
            "source": stats.get("source") or "",
            "fetchedAt": stats.get("fetchedAt") or "",
            "cacheRows": stats.get("rows") or 0,
            "dataError": data_error,
            "live": live,
            "stats": stats,
        }
    )
    return result


def summary_from_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    out = {
        "total": len(results),
        "reached": 0,
        "near": 0,
        "far": 0,
        "pending": 0,
        "error": 0,
        "stale": 0,
        "latestLastDate": "",
        "monthlyQualified": 0,
        "monthlyNotQualified": 0,
        "monthlyNoData": 0,
    }
    for r in results:
        st = r.get("status") or "error"
        out[st] = out.get(st, 0) + 1
        if r.get("stale"):
            out["stale"] += 1
        ld = str(r.get("lastDate") or "")
        if ld > out["latestLastDate"]:
            out["latestLastDate"] = ld
        latest_month = (r.get("monthlyTurnover") or {}).get("latest")
        if not latest_month:
            out["monthlyNoData"] += 1
        elif latest_month.get("qualified"):
            out["monthlyQualified"] += 1
        else:
            out["monthlyNotQualified"] += 1
    return out


def build_results(
    config: dict[str, Any] | None = None,
    expected_last_date: str | None = None,
    codes: list[str] | None = None,
) -> dict[str, Any]:
    """組裝完整結果：{stock_list, results, summary, expected_last_date, generated_at}。"""
    cfg = config or load_config()
    watchlist = list(codes) if codes is not None else read_watchlist()
    snaps = load_snapshots()
    stock_list = [stock_meta(c, snaps, expected_last_date) for c in watchlist]
    results: list[dict[str, Any]] = []
    for meta in stock_list:
        df = load_cache(meta["code"])
        results.append(compute_result(meta, cfg, df))
    def _sort_group(r: dict[str, Any]) -> int:
        st = r.get("status")
        if st == "pending":
            return 1
        if st == "error":
            return 2
        return 0

    results_sorted = sorted(
        results,
        key=lambda r: (
            _sort_group(r),
            float(r.get("premiumPct") or 0.0),
            r["code"],
        ),
    )
    return {
        "stock_list": stock_list,
        "results": results_sorted,
        "summary": summary_from_results(results),
        "expected_last_date": expected_last_date or "",
        "generated_at": now_hkt_iso(),
        "generated_at_hkt": now_hkt_str(),
    }


def cache_stats() -> dict[str, Any]:
    files = sorted(CACHE_DIR.glob("HK_*.csv"))
    watch = read_watchlist()
    cached = [c for c in watch if cache_path(c).exists()]
    latest = ""
    sources: dict[str, int] = {}
    for c in cached:
        df = load_cache(c)
        if df is None or df.empty:
            continue
        ld = str(df["date"].iloc[-1])[:10]
        if ld > latest:
            latest = ld
        src = str(df["source"].iloc[-1] or "unknown")
        sources[src] = sources.get(src, 0) + 1
    return {
        "files": len(files),
        "watchlist": len(watch),
        "cached": len(cached),
        "latest_date": latest,
        "by_source": sources,
    }
