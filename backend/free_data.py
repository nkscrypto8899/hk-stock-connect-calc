# -*- coding: utf-8 -*-
"""
免費港股數據層（完全取代 Futu OpenD / futu-api）。

來源
----
1. 即時行情／股數快照：騰訊 qt.gtimg.cn/q=hk00021,hk00022,...
   - 每批最多 60 隻、GBK 解碼
   - 最新價 [3]、前收 [4]、報價時間 [30]、升跌% [32]、成交額 [37]、
     流通市值(億) [44]、總市值(億) [45]、每手 [60]、總股數 [69]、H股／流通股數 [70]、貨幣 [75]
   - 流通股數 / 總股數直接取自 [70] / [69]；缺失時用市值 ÷ 價 推算
2. 日線（未復權原始價，計市值最準確；入通價公式用實際收市價 × 流通股數）：
   - 主來源：騰訊 proxy.finance.qq.com newfqkline（raw day；每行
     [日期, 開, 收, 高, 低, 成交量(股), {}, 換手率(%), 成交額(萬港元), ...]）
   - 備援 1：騰訊 web.ifzq.gtimg.cn kline/kline（[日期, 開, 收, 高, 低, 成交量]，成交額用均價估算）
   - 備援 2：東方財富 push2his kline（fqt=0 未復權；連續失敗即由斷路器停用）
3. 最後已完成交易日：騰訊 00700 日線實際日期（HKT 16:10 後計當日），失敗用工作日推算。

快取格式（與舊 Futu CSV 前 14 欄完全兼容，另加 date/amount/source/fetched_at）
  code,name,time_key,open,close,high,low,volume,turnover,change_rate,
  issued_shares,outstanding_shares,market_val,circular_market_val,date,amount,source,fetched_at
  - turnover 沿用舊 Futu 語意 = 成交額（HKD），等於 amount
  - 股數用最新行情快照套用到全段歷史（與原 Futu 工具做法一致）
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable

import pandas as pd
from curl_cffi import requests as cffi_requests

HKT = timezone(timedelta(hours=8))
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
TENCENT_QT_API = "https://qt.gtimg.cn/q="
TENCENT_KLINE_PROXY_API = "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"
TENCENT_KLINE_WEB_API = "https://web.ifzq.gtimg.cn/appstock/app/kline/kline"
EM_API = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
EM_HEADERS = {"User-Agent": UA, "Referer": "https://quote.eastmoney.com/"}

CACHE_COLS = [
    "code", "name", "time_key", "open", "close", "high", "low", "volume",
    "turnover", "change_rate", "issued_shares", "outstanding_shares",
    "market_val", "circular_market_val", "date", "amount", "source", "fetched_at",
]
# 前端 compact kline rows 的欄位順序（與 CSV 主要欄位一致，方便實作）
KLINE_FIELDS = [
    "date", "open", "close", "high", "low", "volume", "amount",
    "change_rate", "issued_shares", "outstanding_shares",
]

_LAST_DATE_LOCK = threading.Lock()
_LAST_DATE_CACHE: dict[str, Any] = {"key": None, "ts": 0.0, "value": None}


# ==========================================================================
# 代碼 / 小工具
# ==========================================================================
def code_to_5(code: Any) -> str:
    """'HK.00021' / '00021' / '21' → '00021'；只接受港股代碼（1–5 位數字）。"""
    raw = str(code or "").strip().upper()
    if raw.startswith("HK.") or raw.startswith("HK:"):
        raw = raw[3:]
    elif raw.endswith(".HK"):
        raw = raw[:-3]
    if not re.fullmatch(r"\d{1,5}", raw):
        raise ValueError(f"無效港股代碼：{code!r}（只支援 1–5 位數字港股，例如 700 或 HK.00700）")
    return raw.zfill(5)


def code_to_hk(code: Any) -> str:
    return f"HK.{code_to_5(code)}"


def is_hk_code(code: Any) -> bool:
    try:
        code_to_5(code)
        return True
    except Exception:
        return False


def split_codes_input(raw: Any) -> list[str]:
    """接受 list 或 '01851, 700; HK.02546' 之類字串，回傳原始 token 列表（去重保留順序）。"""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple, set)):
        tokens = [str(x).strip() for x in raw]
    else:
        tokens = [t.strip() for t in re.split(r"[\s,;，、]+", str(raw))]
    out: list[str] = []
    seen: set[str] = set()
    for t in tokens:
        if not t or t in seen:
            continue
        seen.add(t)
        out.append(t)
    return out


def safe_str(val: Any) -> str:
    if val is None:
        return ""
    try:
        if pd.isna(val):
            return ""
    except Exception:
        pass
    return str(val).strip()


def _num(val: Any) -> float | None:
    s = safe_str(val).replace(",", "")
    if s in ("", "-", "--", "N/A", "nan", "None"):
        return None
    try:
        return float(s)
    except Exception:
        return None


def chunks(items: list[Any], size: int) -> Iterable[list[Any]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


# ==========================================================================
# 1) 騰訊即時行情／股數快照
# ==========================================================================
def fetch_tencent_quotes(
    codes: list[str],
    batch_size: int = 60,
    pause_sec: float = 0.15,
    retries: int = 3,
) -> tuple[dict[str, dict[str, Any]], list[tuple[str, str]]]:
    """批次抓騰訊行情（GBK）。回傳 (snapshots_by_hk_code, errors)。"""
    out: dict[str, dict[str, Any]] = {}
    errors: list[tuple[str, str]] = []
    try:
        norm = list(dict.fromkeys(code_to_hk(c) for c in codes))
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    batch_size = max(10, min(80, int(batch_size or 60)))
    batches = list(chunks(norm, batch_size))

    for batch_idx, batch in enumerate(batches):
        url = TENCENT_QT_API + ",".join("hk" + c.split(".")[1] for c in batch)
        text: str | None = None
        last_err = ""
        for attempt in range(max(1, retries)):
            try:
                r = cffi_requests.get(
                    url,
                    impersonate="chrome",
                    timeout=25,
                    headers={"Referer": "https://gu.qq.com/", "User-Agent": UA},
                )
                r.raise_for_status()
                text = r.content.decode("gbk", errors="replace")
                break
            except Exception as exc:  # noqa: BLE001
                last_err = f"{type(exc).__name__}: {exc}"
                time.sleep(1.0 * (attempt + 1))
        if text is None:
            errors.extend((c, f"騰訊行情失敗：{last_err}") for c in batch)
            continue

        for line in text.split(";"):
            m = re.search(r'v_hk(\d{5})="(.*)"', line.strip())
            if not m:
                continue
            p = m.group(2).split("~")
            if len(p) < 71:
                continue
            hk_code = f"HK.{m.group(1)}"
            price = _num(p[3])
            float_cap_yi = _num(p[44])
            total_cap_yi = _num(p[45])
            total_shares = _num(p[69]) or 0.0
            h_shares = _num(p[70]) or 0.0
            if total_shares <= 0 and total_cap_yi and price and price > 0:
                total_shares = total_cap_yi * 1e8 / price
            if h_shares <= 0 and float_cap_yi and price and price > 0:
                h_shares = float_cap_yi * 1e8 / price
            item = {
                "code": hk_code,
                "name": safe_str(p[1]),
                "eng_name": safe_str(p[46]) if len(p) > 46 else "",
                "last_price": price,
                "prev_close": _num(p[4]),
                "open": _num(p[5]),
                "volume": _num(p[6]) or 0.0,
                "quote_time": safe_str(p[30]),
                "change": _num(p[31]),
                "change_pct": _num(p[32]),
                "high": _num(p[33]),
                "low": _num(p[34]),
                "turnover": _num(p[37]) or 0.0,
                "float_market_cap": float_cap_yi * 1e8 if float_cap_yi is not None else None,
                "market_cap": total_cap_yi * 1e8 if total_cap_yi is not None else None,
                "pe": _num(p[39]),
                "lot_size": int(_num(p[60]) or 0),
                "total_shares": total_shares if total_shares > 0 else None,
                "h_shares": h_shares if h_shares > 0 else None,
                "currency": safe_str(p[75]) if len(p) > 75 else "HKD",
                # [40] = 上市狀態：'U' 代表已招股／未開始交易（新上市前）；正常交易股份為空字串
                "listing_status": safe_str(p[40]) if len(p) > 40 else "",
                "source": "tencent_quote",
            }
            item["prelisted"] = item["listing_status"] == "U"
            item["suspension"] = bool(
                item["prelisted"]
                or price is None
                or price <= 0
                or item["market_cap"] is None
                or item["market_cap"] <= 0
            )
            out[hk_code] = item

        missing = [c for c in batch if c not in out]
        errors.extend((c, "騰訊行情無返回") for c in missing)
        if batch_idx + 1 < len(batches) and pause_sec > 0:
            time.sleep(pause_sec)
    return out, errors


def snapshots_from_quotes(snaps: dict[str, dict[str, Any]], fetched_at: str) -> dict[str, dict[str, Any]]:
    """把騰訊 quote 濃縮成要寫入 data/snapshots.json 的結構。"""
    out: dict[str, dict[str, Any]] = {}
    for code, q in snaps.items():
        out[code] = {
            "code": code,
            "name": q.get("name") or "",
            "last_price": q.get("last_price"),
            "prev_close": q.get("prev_close"),
            "change_pct": q.get("change_pct"),
            "quote_time": q.get("quote_time") or "",
            "turnover": q.get("turnover"),
            "market_cap": q.get("market_cap"),
            "float_market_cap": q.get("float_market_cap"),
            "total_shares": q.get("total_shares"),
            "h_shares": q.get("h_shares"),
            "lot_size": q.get("lot_size"),
            "currency": q.get("currency") or "HKD",
            "listing_status": q.get("listing_status") or "",
            "prelisted": bool(q.get("prelisted")),
            "suspension": bool(q.get("suspension")),
            "fetched_at": fetched_at,
        }
    return out


# ==========================================================================
# 2) 日線（原始未復權價）
# ==========================================================================
@dataclass
class FetchState:
    """跨股票共用的抓取狀態（東方財富斷路器；支援多線程）。"""

    source_order: list[str] = field(default_factory=lambda: ["tencent", "eastmoney"])
    em_breaker: int = 2
    em_open: bool = True
    em_consecutive_fail: int = 0
    lock: Any = field(default_factory=threading.Lock, repr=False)


def _sanitize_ohlc(df: pd.DataFrame) -> pd.DataFrame:
    """OHLC envelope 修正（高 ≥ max(開,收)、低 ≤ min(開,收)）。"""
    if df.empty:
        return df
    d = df.reset_index(drop=True).copy()
    hi = d[["open", "close"]].max(axis=1)
    lo = d[["open", "close"]].min(axis=1)
    mask = (d["high"] < hi - 1e-9) | (d["low"] > lo + 1e-9) | (d["high"] < d["low"])
    for idx in d.index[mask]:
        r = d.loc[idx]
        d.at[idx, "high"] = round(float(max(r["open"], r["high"], r["low"], r["close"])), 4)
        d.at[idx, "low"] = round(float(min(r["open"], r["high"], r["low"], r["close"])), 4)
    return d


def _rows_to_daily_df(rows: Iterable[Any]) -> pd.DataFrame:
    """騰訊日線行 → DataFrame[date, open, close, high, low, volume, amount]（不含換手率）。"""
    recs: list[tuple[str, float, float, float, float, float, float | None]] = []
    for x in rows or []:
        if not isinstance(x, (list, tuple)) or len(x) < 6:
            continue
        try:
            ds = str(x[0])[:10]
            o, c, h, l, v = (float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5]))
        except Exception:
            continue
        if not ds or v < 0:
            continue
        amount: float | None = None
        # newfqkline：[..., 換手率%, 成交額(萬港元), ...]
        if len(x) >= 9:
            aw = _num(x[8])
            if aw is not None and aw > 0:
                amount = aw * 10000.0
        recs.append((ds, o, c, h, l, v, amount))
    if not recs:
        return pd.DataFrame(columns=["date", "open", "close", "high", "low", "volume", "amount"])
    df = pd.DataFrame(recs, columns=["date", "open", "close", "high", "low", "volume", "amount"])
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for col in ["open", "close", "high", "low", "volume", "amount"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = (
        df.dropna(subset=["date", "open", "close", "high", "low", "volume"])
        .sort_values("date")
        .drop_duplicates("date", keep="last")
        .reset_index(drop=True)
    )
    return df


def _finalize_daily(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df = df[(df["open"] > 0) & (df["close"] > 0) & (df["high"] > 0) & (df["low"] > 0)].copy()
    df = _sanitize_ohlc(df)
    # 成交額缺失 → 用均價估算
    est = df["volume"] * (df["open"] + df["close"] + df["high"] + df["low"]) / 4.0
    df["amount"] = df["amount"].where(df["amount"].notna() & (df["amount"] > 0), est)
    df["date"] = df["date"].dt.strftime("%Y-%m-%d")
    return df.reset_index(drop=True)


def _tencent_proxy_fetch(code5: str, start: date, end: date, retries: int = 3) -> pd.DataFrame:
    url = (
        f"{TENCENT_KLINE_PROXY_API}?param=hk{code5},day,{start:%Y-%m-%d},{end:%Y-%m-%d},800,"
    )
    last_err = ""
    for attempt in range(max(1, retries)):
        try:
            r = cffi_requests.get(
                url, impersonate="chrome", timeout=20,
                headers={"Referer": "https://gu.qq.com/", "User-Agent": UA},
            )
            r.raise_for_status()
            payload = r.json()
            d = ((payload or {}).get("data") or {}).get(f"hk{code5}") or {}
            rows = d.get("day") or d.get("qfqday") or []
            df = _rows_to_daily_df(rows)
            if df.empty:
                raise ValueError("no day rows")
            return _finalize_daily(df)
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt + 1 < retries:
                time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"騰訊 proxy 日線失敗：{last_err}")


def _tencent_web_fetch(code5: str, start: date, end: date, retries: int = 2) -> pd.DataFrame:
    url = f"{TENCENT_KLINE_WEB_API}?param=hk{code5},day,{start:%Y-%m-%d},{end:%Y-%m-%d},800"
    last_err = ""
    for attempt in range(max(1, retries)):
        try:
            r = cffi_requests.get(
                url, impersonate="chrome", timeout=20,
                headers={"Referer": "https://gu.qq.com/", "User-Agent": UA},
            )
            r.raise_for_status()
            payload = r.json()
            d = ((payload or {}).get("data") or {}).get(f"hk{code5}") or {}
            rows = d.get("day") or d.get("qfqday") or []
            df = _rows_to_daily_df(rows)
            if df.empty:
                raise ValueError("no day rows")
            return _finalize_daily(df)
        except Exception as exc:  # noqa: BLE001
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt + 1 < retries:
                time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"騰訊 web 日線失敗：{last_err}")


def _eastmoney_fetch(code5: str, start: date, end: date) -> pd.DataFrame:
    params = {
        "secid": f"116.{code5}",
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt": "101",
        "fqt": "0",  # 未復權原始價
        "beg": start.strftime("%Y%m%d"),
        "end": end.strftime("%Y%m%d"),
    }
    r = cffi_requests.get(EM_API, params=params, impersonate="chrome", timeout=20, headers=EM_HEADERS)
    r.raise_for_status()
    payload = r.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    if not data or not data.get("klines"):
        raise ValueError("東方財富無日線資料")
    rows = [line.split(",") for line in data["klines"] if len(line.split(",")) >= 7]
    df = pd.DataFrame(
        [x[:7] for x in rows],
        columns=["date", "open", "close", "high", "low", "volume", "amount"],
    )
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for col in ["open", "close", "high", "low", "volume", "amount"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["date", "open", "close", "high", "low"]).sort_values("date").reset_index(drop=True)
    return _finalize_daily(df)


def fetch_daily_raw(
    code: str,
    start: date,
    end: date,
    state: FetchState | None = None,
) -> pd.DataFrame:
    """抓日線原始 OHLCV＋成交額（HKD）。回傳欄位：date,open,close,high,low,volume,amount,source。"""
    code5 = code_to_5(code)
    st = state or FetchState()
    errors: list[str] = []

    if "tencent" in st.source_order:
        try:
            df = _tencent_proxy_fetch(code5, start, end)
            if not df.empty:
                df["source"] = "tencent_raw"
                return df
            errors.append("騰訊 proxy：無日線")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"騰訊 proxy：{exc}")
        try:
            df = _tencent_web_fetch(code5, start, end)
            if not df.empty:
                df["source"] = "tencent_web_raw"
                return df
            errors.append("騰訊 web：無日線")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"騰訊 web：{exc}")

    if "eastmoney" in st.source_order:
        with st.lock:
            em_open = st.em_open
        if em_open:
            try:
                df = _eastmoney_fetch(code5, start, end)
                if not df.empty:
                    with st.lock:
                        st.em_consecutive_fail = 0
                    df["source"] = "eastmoney_raw"
                    return df
                errors.append("東方財富：無日線")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"東方財富：{exc}")
                with st.lock:
                    st.em_consecutive_fail += 1
                    if st.em_consecutive_fail >= st.em_breaker:
                        st.em_open = False

    raise RuntimeError("；".join(errors) or "所有免費日線來源均失敗")


# ==========================================================================
# 3) 快取建立 / 讀取 / 匯出
# ==========================================================================
def build_cache_dataframe(
    raw: pd.DataFrame,
    code: str,
    name: str,
    issued_shares: float,
    outstanding_shares: float,
    fetched_at: str | None = None,
) -> pd.DataFrame:
    """原始日線 + 最新股數 → 快取 DataFrame（舊 Futu 14 欄 + date/amount/source/fetched_at）。"""
    hk = code_to_hk(code)
    if raw is None or raw.empty:
        return pd.DataFrame(columns=CACHE_COLS)
    if not issued_shares or issued_shares <= 0:
        issued_shares = float(outstanding_shares or 0)
    if not outstanding_shares or outstanding_shares <= 0:
        outstanding_shares = float(issued_shares or 0)
    d = raw.copy().sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    prev_close = d["close"].shift(1)
    change_rate = ((d["close"] / prev_close - 1.0) * 100.0).round(4)
    amount = pd.to_numeric(d["amount"], errors="coerce")
    est = d["volume"] * (d["open"] + d["close"] + d["high"] + d["low"]) / 4.0
    amount = amount.where(amount.notna() & (amount > 0), est).round(2)
    ts = fetched_at or datetime.now(HKT).replace(microsecond=0).isoformat()
    out = pd.DataFrame(
        {
            "code": hk,
            "name": name or hk,
            "time_key": d["date"].astype(str) + " 00:00:00",
            "open": pd.to_numeric(d["open"]).round(4),
            "close": pd.to_numeric(d["close"]).round(4),
            "high": pd.to_numeric(d["high"]).round(4),
            "low": pd.to_numeric(d["low"]).round(4),
            "volume": pd.to_numeric(d["volume"]).round().astype("int64"),
            "turnover": amount,
            "change_rate": change_rate,
            "issued_shares": int(round(issued_shares)),
            "outstanding_shares": int(round(outstanding_shares)),
            "market_val": (pd.to_numeric(d["close"]) * float(issued_shares)).round(2),
            "circular_market_val": (pd.to_numeric(d["close"]) * float(outstanding_shares)).round(2),
            "date": d["date"].astype(str),
            "amount": amount,
            "source": d["source"].astype(str) if "source" in d.columns else "unknown",
            "fetched_at": ts,
        }
    )
    return out[CACHE_COLS]


def normalize_cache_df(df: pd.DataFrame, code: str | None = None) -> pd.DataFrame:
    """把舊 Futu CSV 或新免費快取統一成 CACHE_COLS 格式。"""
    if df is None or df.empty:
        return pd.DataFrame(columns=CACHE_COLS)
    d = df.copy()
    if "date" not in d.columns:
        if "time_key" in d.columns:
            d["date"] = d["time_key"].astype(str).str.slice(0, 10)
        else:
            raise ValueError("快取缺少 date / time_key 欄位")
    d["date"] = d["date"].astype(str).str.slice(0, 10)
    for col in [
        "open", "close", "high", "low", "volume", "turnover", "change_rate",
        "issued_shares", "outstanding_shares", "market_val", "circular_market_val",
        "amount",
    ]:
        if col in d.columns:
            d[col] = pd.to_numeric(d[col], errors="coerce")
    hk = code_to_hk(code) if code else (code_to_hk(d["code"].iloc[0]) if "code" in d.columns else "")
    if "code" not in d.columns:
        d["code"] = hk
    if "name" not in d.columns:
        d["name"] = ""
    d["name"] = d["name"].fillna("").astype(str)
    if "amount" not in d.columns:
        d["amount"] = d["turnover"] if "turnover" in d.columns else pd.NA
    if "turnover" not in d.columns:
        d["turnover"] = d["amount"]
    if "change_rate" not in d.columns:
        d["change_rate"] = pd.NA
    if "source" not in d.columns:
        d["source"] = "futu_legacy"
    else:
        d["source"] = d["source"].fillna("futu_legacy").replace("", "futu_legacy")
    if "fetched_at" not in d.columns:
        d["fetched_at"] = ""
    if "time_key" not in d.columns:
        d["time_key"] = d["date"].astype(str) + " 00:00:00"
    if "issued_shares" not in d.columns:
        d["issued_shares"] = pd.NA
    if "outstanding_shares" not in d.columns:
        d["outstanding_shares"] = pd.NA
    if "market_val" not in d.columns:
        d["market_val"] = d["close"] * d["issued_shares"]
    if "circular_market_val" not in d.columns:
        d["circular_market_val"] = d["close"] * d["outstanding_shares"]
    d = (
        d.dropna(subset=["date", "open", "close", "high", "low"])
        .sort_values("date")
        .drop_duplicates("date", keep="last")
        .reset_index(drop=True)
    )
    for col in CACHE_COLS:
        if col not in d.columns:
            d[col] = pd.NA
    return d[CACHE_COLS]


def load_kline_csv(path: Any) -> pd.DataFrame:
    """讀取單一快取 CSV（兼容舊 Futu 14 欄格式）。"""
    df = pd.read_csv(path, encoding="utf-8-sig", dtype={"code": str, "name": str, "source": str})
    return normalize_cache_df(df)


def compact_rows(df: pd.DataFrame) -> list[list[Any]]:
    """快取 DataFrame → 前端 compact rows（欄位順序見 KLINE_FIELDS）。"""
    if df is None or df.empty:
        return []
    d = normalize_cache_df(df)
    out: list[list[Any]] = []
    for rec in d[KLINE_FIELDS].itertuples(index=False, name=None):
        vals: list[Any] = []
        for i, v in enumerate(rec):
            if i == 0:
                vals.append(str(v)[:10])
            elif i == 7:
                f = _num(v)
                vals.append(round(f, 4) if f is not None else None)
            elif i == 8:
                f = _num(v)
                vals.append(int(round(f)) if f is not None else 0)
            elif i == 9:
                f = _num(v)
                vals.append(int(round(f)) if f is not None else 0)
            else:
                f = _num(v)
                vals.append(f)
        out.append(vals)
    return out


# ==========================================================================
# 4) 最後已完成交易日
# ==========================================================================
def _fallback_trade_date(now_hkt: datetime | None = None) -> str:
    now_hkt = now_hkt or datetime.now(HKT)
    minutes = now_hkt.hour * 60 + now_hkt.minute
    d = now_hkt.date()
    if now_hkt.weekday() < 5 and minutes >= 16 * 60 + 10:
        return d.strftime("%Y-%m-%d")
    d = d - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.strftime("%Y-%m-%d")


def latest_completed_trade_date(ttl_sec: float = 600.0) -> str:
    """最近一個已收市港股交易日（HKT 16:10 後計當日）。用騰訊 00700 日線取實際日期，失敗用工作日推算。"""
    now_hkt = datetime.now(HKT)
    today = now_hkt.date()
    cache_key = today.strftime("%Y-%m-%d")
    now = time.time()
    with _LAST_DATE_LOCK:
        if _LAST_DATE_CACHE["key"] == cache_key and (now - _LAST_DATE_CACHE["ts"]) < ttl_sec:
            return str(_LAST_DATE_CACHE["value"])
    result: str | None = None
    try:
        df = _tencent_proxy_fetch("00700", today - timedelta(days=25), today)
        days = sorted(df["date"].astype(str).unique().tolist())
        if days:
            minutes = now_hkt.hour * 60 + now_hkt.minute
            if days[-1] == cache_key and minutes < 16 * 60 + 10 and len(days) >= 2:
                result = days[-2]
            else:
                result = days[-1]
    except Exception:  # noqa: BLE001
        result = None
    if not result:
        try:
            df = _tencent_web_fetch("00700", today - timedelta(days=25), today)
            days = sorted(df["date"].astype(str).unique().tolist())
            if days:
                result = days[-1]
        except Exception:  # noqa: BLE001
            result = None
    if not result:
        result = _fallback_trade_date(now_hkt)
    with _LAST_DATE_LOCK:
        _LAST_DATE_CACHE.update({"key": cache_key, "ts": now, "value": result})
    return result
