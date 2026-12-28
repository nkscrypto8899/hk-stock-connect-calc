# -*- coding: utf-8 -*-
"""本機 FastAPI 伺服器 + Dashboard（完全免費數據，無需 Futu OpenD）。

用法：
  python backend/app.py                  # http://127.0.0.1:8765/（自動開瀏覽器）
  python backend/app.py --port 8080
  python backend/app.py --no-browser
  python backend/app.py --no-scheduler   # 不在每個交易日 17:30 HKT 自動刷新

API：
  GET  /api/health
  GET  /api/data
  GET  /api/config          POST /api/config
  GET  /api/kline/{code}
  POST /api/add             POST|DELETE /api/remove
  POST /api/refresh         POST /api/refresh/{code}
  POST /api/export
"""
from __future__ import annotations

import argparse
import json
import logging
import threading
import time
import traceback
import webbrowser
from datetime import datetime, timedelta, timezone
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response

import export_static
import free_data as fd
import refresh as refresh_mod
import store
from config import (
    AUTO_REFRESH_ENABLED,
    AUTO_REFRESH_HOUR,
    AUTO_REFRESH_MINUTE,
    DATA_SOURCE_INFO,
    FRONTEND_DIR,
    HKT_OFFSET_HOURS,
    STATE_JSON,
    WATCHLIST_CSV,
)

HKT = timezone(timedelta(hours=HKT_OFFSET_HOURS))
VERSION = "1.1.0"
AUTO_REFRESH_CHECK_SEC = 30
AUTO_REFRESH_RETRY_MIN = 15

log = logging.getLogger("rutong")
app = FastAPI(title="入通價 · 目標流通市值計算工具", version=VERSION, docs_url="/api/docs", redoc_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

_lock = threading.RLock()
_scheduler_stop = threading.Event()


def _no_cache_headers(resp: Response) -> Response:
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp


def _err(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "error": message}, status_code=status)


def _normalize_code_input(raw: Any) -> str:
    """接受 01851 / HK.01851 / HK_01851 / 1851 → HK.01851。"""
    s = str(raw or "").strip().upper()
    if s.startswith("HK_") or s.startswith("HK-"):
        s = "HK." + s[3:]
    return fd.code_to_hk(s)


# ==========================================================================
# 頁面
# ==========================================================================
@app.get("/", response_class=HTMLResponse)
@app.get("/index.html", response_class=HTMLResponse)
def index() -> Response:
    p = FRONTEND_DIR / "index.html"
    if not p.exists():
        return PlainTextResponse("frontend/index.html 不存在", status_code=404)
    resp = HTMLResponse(p.read_text(encoding="utf-8"))
    return _no_cache_headers(resp)


@app.get("/admin", response_class=HTMLResponse)
@app.get("/admin.html", response_class=HTMLResponse)
def admin_page() -> Response:
    """股票管理 Admin 頁（以 GitHub Token 直接加減 data/watchlist.csv；本機及靜態版共用同一檔案）。"""
    p = FRONTEND_DIR / "admin.html"
    if not p.exists():
        return PlainTextResponse("frontend/admin.html 不存在", status_code=404)
    resp = HTMLResponse(p.read_text(encoding="utf-8"))
    return _no_cache_headers(resp)


@app.get("/favicon.ico")
def favicon() -> Response:
    return Response(status_code=204)


@app.get("/style.css")
def frontend_css() -> Response:
    return _frontend_asset("style.css", "text/css; charset=utf-8")


@app.get("/core.js")
def frontend_core() -> Response:
    return _frontend_asset("core.js", "application/javascript; charset=utf-8")


@app.get("/charts.js")
def frontend_charts() -> Response:
    return _frontend_asset("charts.js", "application/javascript; charset=utf-8")


@app.get("/app.js")
def frontend_app() -> Response:
    return _frontend_asset("app.js", "application/javascript; charset=utf-8")


def _frontend_asset(name: str, media_type: str) -> Response:
    p = FRONTEND_DIR / name
    if not p.exists():
        return PlainTextResponse(f"{name} 不存在", status_code=404)
    resp = Response(content=p.read_text(encoding="utf-8"), media_type=media_type)
    return _no_cache_headers(resp)


# ==========================================================================
# 健康檢查 / 資料
# ==========================================================================
@app.get("/api/health")
def api_health() -> Any:
    try:
        completed = fd.latest_completed_trade_date()
    except Exception:
        completed = ""
    return {
        "ok": True,
        "server": True,
        "mode": "local",
        "version": VERSION,
        "time": store.now_hkt_iso(),
        "watchlist": store.read_watchlist(),
        "latest_completed_trade_date": completed,
        "cache": store.cache_stats(),
        "data_source": DATA_SOURCE_INFO,
        "auto_refresh": {
            "enabled": AUTO_REFRESH_ENABLED,
            "at": f"{AUTO_REFRESH_HOUR:02d}:{AUTO_REFRESH_MINUTE:02d} HKT",
            "mode": "catch-up",
            "check_interval_sec": AUTO_REFRESH_CHECK_SEC,
            "retry_minutes": AUTO_REFRESH_RETRY_MIN,
            "description": "每 30 秒檢查最新完成交易日；如日線未更新（包括錯過 17:30 或當時未開機），會自動補跑刷新＋匯出",
        },
    }


def build_data_payload() -> dict[str, Any]:
    cfg = store.load_config()
    completed = fd.latest_completed_trade_date()
    br = store.build_results(cfg, expected_last_date=completed)
    result_by_code = {r["code"]: r for r in br["results"]}
    stocks: list[dict[str, Any]] = []
    for meta in br["stock_list"]:
        code = meta["code"]
        df = store.load_cache(code)
        stats = meta.get("stats") or {}
        stocks.append(
            {
                "code": code,
                "displayCode": meta.get("displayCode") or code.split(".")[-1],
                "name": meta.get("name") or code,
                "filename": code.replace(".", "_") + ".csv",
                "rows": fd.compact_rows(df) if df is not None else [],
                "source": stats.get("source") or "",
                "fetchedAt": stats.get("fetchedAt") or "",
                "stats": stats,
                "live": meta.get("live") or {},
                "serverResult": result_by_code.get(code) or {},
            }
        )
    return {
        "ok": True,
        "static": False,
        "mode": "local",
        "version": VERSION,
        "generated_at": br.get("generated_at") or store.now_hkt_iso(),
        "generated_at_hkt": br.get("generated_at_hkt") or store.now_hkt_str(),
        "expected_last_date": completed,
        "latest_completed_trade_date": completed,
        "config": cfg,
        "summary": br.get("summary") or {},
        "stock_list": br.get("stock_list") or [],
        "results": br.get("results") or [],
        "stocks": stocks,
        "data_source": DATA_SOURCE_INFO,
        "watchlist_path": WATCHLIST_CSV.name,
    }


@app.get("/api/data")
def api_data() -> Any:
    try:
        with _lock:
            return build_data_payload()
    except Exception as exc:  # noqa: BLE001
        log.exception("api_data failed")
        return _err(f"讀取資料失敗：{exc}", 500)


@app.get("/api/stocks")
def api_stocks() -> Any:
    try:
        with _lock:
            payload = build_data_payload()
    except Exception as exc:  # noqa: BLE001
        return _err(f"讀取資料失敗：{exc}", 500)
    payload.pop("stocks", None)
    return payload


# ==========================================================================
# 設定
# ==========================================================================
@app.get("/api/config")
def api_config_get() -> Any:
    return {"ok": True, "config": store.load_config()}


@app.post("/api/config")
async def api_config_post(request: Request) -> Any:
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        return _err("請求格式錯誤")
    updates = {k: payload[k] for k in ("start_date", "target_date", "target_circ", "holidays", "default_days") if k in payload}
    try:
        with _lock:
            cfg = store.save_config(updates)
    except ValueError as exc:
        return _err(str(exc), 400)
    except Exception as exc:  # noqa: BLE001
        log.exception("save config failed")
        return _err(f"儲存設定失敗：{exc}", 500)
    return {"ok": True, "config": cfg}


# ==========================================================================
# 日線明細
# ==========================================================================
@app.get("/api/kline/{code}")
def api_kline(code: str) -> Any:
    try:
        hk = _normalize_code_input(code)
    except ValueError as exc:
        return _err(str(exc), 400)
    with _lock:
        df = store.load_cache(hk)
        if df is None or df.empty:
            return _err(f"{hk} 尚未快取日線資料", 404)
        snaps = store.load_snapshots()
        meta = store.stock_meta(hk, snaps, None)
        rows = fd.compact_rows(df)
    return {
        "ok": True,
        "code": hk,
        "displayCode": meta["displayCode"],
        "name": meta["name"],
        "filename": hk.replace(".", "_") + ".csv",
        "rows": rows,
        "source": meta["stats"].get("source") or "",
        "fetchedAt": meta["stats"].get("fetchedAt") or "",
        "stats": meta["stats"],
        "live": meta["live"],
    }


# ==========================================================================
# 新增 / 移除 / 刷新
# ==========================================================================
@app.post("/api/add")
async def api_add(request: Request) -> Any:
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    tokens = fd.split_codes_input(payload.get("code"))
    if not tokens:
        return _err("請輸入股票代碼")
    valid: list[str] = []
    invalid: list[str] = []
    for t in tokens:
        try:
            valid.append(fd.code_to_hk(t))
        except ValueError:
            invalid.append(str(t))
    if not valid:
        return _err(f"無效港股代碼：{', '.join(invalid)}（只支援 1–5 位數字港股，例如 700 / HK.00700）")
    days_raw = payload.get("days")
    try:
        days = int(days_raw) if days_raw not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        days = None

    try:
        with _lock:
            res = refresh_mod.refresh_codes(
                valid,
                options=refresh_mod.RefreshOptions(workers=min(3, len(valid)), days=days),
            )
            # 新上市前（pending）未有日線都加入 watchlist，上市後會自動下載
            ok_codes = [r["code"] for r in res.get("results") or [] if r.get("ok") or r.get("pending")]
            added, existing, _ = store.add_to_watchlist(ok_codes) if ok_codes else ([], [], [])
            # 已存在 watchlist 但刷新成功的代碼也算 existing
            existing = list(dict.fromkeys(list(existing) + [c for c in ok_codes if c not in added]))
    except Exception as exc:  # noqa: BLE001
        log.exception("add failed")
        return _err(f"新增失敗：{exc}", 500)

    if not res.get("ok"):
        errs = [
            f"{r.get('code')}: {r.get('error')}"
            for r in res.get("results") or []
            if r.get("error") and not r.get("pending")
        ]
        body = {
            "ok": False,
            "error": "下載失敗：" + ("；".join(errs) or "未知錯誤"),
            "results": res.get("results") or [],
            "invalid": invalid,
        }
        return JSONResponse(body, status_code=400)

    results = res.get("results") or []
    return {
        "ok": True,
        "added": added,
        "existing": existing,
        "invalid": invalid,
        "results": results,
        "success": res.get("success"),
        "pending": res.get("pending", 0),
        "total": res.get("total"),
        "watchlist": store.read_watchlist(),
        "expected_last_date": res.get("expected_last_date") or "",
        "latest_completed_trade_date": res.get("expected_last_date") or "",
    }


async def _remove_impl(request: Request) -> Any:
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    raw = str(payload.get("code", "")).strip()
    if not raw:
        return _err("缺少股票代碼")
    try:
        hk = _normalize_code_input(raw)
    except ValueError as exc:
        return _err(str(exc))
    with _lock:
        removed_files = 1 if store.delete_cache(hk) else 0
        try:
            removed_watch = store.remove_from_watchlist(hk)
        except ValueError:
            removed_watch = False
        store.remove_snapshot(hk)
    return {
        "ok": True,
        "code": hk,
        "removedFiles": removed_files,
        "removedFromWatchlist": bool(removed_watch),
    }


@app.post("/api/remove")
async def api_remove_post(request: Request) -> Any:
    return await _remove_impl(request)


@app.delete("/api/remove")
async def api_remove_delete(request: Request) -> Any:
    return await _remove_impl(request)


@app.post("/api/refresh")
def api_refresh() -> Any:
    codes = store.read_watchlist()
    if not codes:
        return _err("watchlist 為空")
    try:
        with _lock:
            res = refresh_mod.refresh_codes(codes, options=refresh_mod.RefreshOptions(workers=3))
    except Exception as exc:  # noqa: BLE001
        log.exception("refresh failed")
        return _err(f"刷新失敗：{exc}", 500)
    body = {
        "ok": bool(res.get("ok")),
        "total": res.get("total"),
        "success": res.get("success"),
        "pending": res.get("pending", 0),
        "failed": res.get("failed"),
        "results": res.get("results") or [],
        "expected_last_date": res.get("expected_last_date") or "",
        "latest_completed_trade_date": res.get("expected_last_date") or "",
        "fetched_at": res.get("fetched_at") or "",
    }
    if not res.get("ok"):
        errs = [
            f"{r.get('code')}: {r.get('error')}"
            for r in res.get("results") or []
            if r.get("error") and not r.get("pending")
        ]
        body["error"] = "全部刷新失敗：" + ("；".join(errs[:3]) or "未知錯誤")
    return body


@app.post("/api/refresh/{code}")
def api_refresh_one(code: str) -> Any:
    try:
        hk = _normalize_code_input(code)
    except ValueError as exc:
        return _err(str(exc))
    try:
        with _lock:
            res = refresh_mod.refresh_codes([hk], options=refresh_mod.RefreshOptions(workers=1))
    except Exception as exc:  # noqa: BLE001
        log.exception("refresh one failed")
        return _err(f"刷新失敗：{exc}", 500)
    one = (res.get("results") or [{}])[0]
    if not one.get("ok") and not one.get("pending"):
        return JSONResponse(
            {
                "ok": False,
                "error": one.get("error") or "刷新失敗",
                "code": hk,
                "result": one,
                "expected_last_date": res.get("expected_last_date") or "",
            },
            status_code=400,
        )
    return {
        "ok": True,
        "pending": bool(one.get("pending")),
        "code": hk,
        "result": one,
        "results": res.get("results") or [],
        "expected_last_date": res.get("expected_last_date") or "",
        "latest_completed_trade_date": res.get("expected_last_date") or "",
        "fetched_at": res.get("fetched_at") or "",
    }


# ==========================================================================
# 匯出靜態網站
# ==========================================================================
@app.post("/api/export")
def api_export() -> Any:
    try:
        with _lock:
            site = export_static.build_site_data()
            info = export_static.write_static(site)
    except Exception as exc:  # noqa: BLE001
        log.exception("export failed")
        return _err(f"匯出失敗：{exc}", 500)
    return {"ok": True, **info}


# ==========================================================================
# 本機自動刷新（補跑式：對照最新完成交易日，任何時間開機都會補回最新）
# ==========================================================================
def _read_state_file() -> dict[str, Any]:
    if not STATE_JSON.exists():
        return {}
    try:
        raw = json.loads(STATE_JSON.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _auto_refresh_loop(stop_event: threading.Event) -> None:
    """每 30 秒檢查一次：
    - 騰訊 00700 日線的最新已完成交易日 > state.last_completed_trade_date，或
    - watchlist 有加減（與 state.last_watchlist 不同），或
    - 上次有股票刷新失敗（15 分鐘後重試）
    就會自動執行 daily_job（刷新＋計算＋匯出 docs/）。即使錯過 17:30、当时未開機、
    或隔日才開機，下一個檢查週期都會補跑；週末／假日因交易日未變不會重複刷新。
    """
    last_attempt_ts = 0.0
    last_attempt_date = ""
    log.info(
        "本機自動刷新已啟用（補跑式；每 %ss 檢查，失敗後 %s 分鐘重試）", AUTO_REFRESH_CHECK_SEC, AUTO_REFRESH_RETRY_MIN
    )
    while not stop_event.is_set():
        try:
            if AUTO_REFRESH_ENABLED:
                now = datetime.now(HKT)
                watch = store.read_watchlist()
                if watch:
                    state = _read_state_file()
                    latest = fd.latest_completed_trade_date(ttl_sec=300)
                    state_done = str(state.get("last_completed_trade_date") or "")
                    state_codes = sorted(str(c).upper() for c in (state.get("last_watchlist") or []))
                    watch_codes = sorted(str(c).upper() for c in watch)
                    lr = state.get("last_refresh") or {}
                    try:
                        failed = int(lr.get("failed") or 0)
                    except Exception:  # noqa: BLE001
                        failed = 0
                    needs = (
                        (not state_done)
                        or state_done < latest
                        or state_codes != watch_codes
                        or failed > 0
                    )
                    today_key = now.strftime("%Y-%m-%d")
                    retry_ok = today_key != last_attempt_date or (time.time() - last_attempt_ts) >= (AUTO_REFRESH_RETRY_MIN * 60)
                    if needs and retry_ok:
                        last_attempt_ts = time.time()
                        last_attempt_date = today_key
                        import daily_job

                        log.info(
                            "自動刷新開始（最新完成交易日 %s；上次 %s；watchlist %d 隻；上次失敗 %d）",
                            latest, state_done or "—", len(watch), failed,
                        )
                        args = daily_job.build_parser().parse_args([])
                        with _lock:
                            rc = daily_job.run(args)
                        if rc == 0:
                            log.info("自動刷新完成（最新完成交易日 %s）", latest)
                        else:
                            log.warning("自動刷新退出碼 %s，稍後會重試", rc)
        except Exception:  # noqa: BLE001
            log.exception("自動刷新失敗")
        stop_event.wait(AUTO_REFRESH_CHECK_SEC)


def main() -> None:
    parser = argparse.ArgumentParser(description="入通價 Dashboard 本機伺服器（FastAPI，免費數據）")
    parser.add_argument("--port", type=int, default=8765, help="監聽埠（預設 8765）")
    parser.add_argument("--host", default="127.0.0.1", help="監聽位址（預設 127.0.0.1）")
    parser.add_argument("--no-browser", action="store_true", help="不要自動開瀏覽器")
    parser.add_argument("--no-scheduler", action="store_true", help="停用每個交易日自動刷新")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    url = f"http://{args.host}:{args.port}/"
    print(f"入通價 Dashboard 伺服器：{url}")
    print("免費數據：騰訊行情＋未復權日線（無需 Futu OpenD）· 按 Ctrl+C 停止")
    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    if not args.no_scheduler:
        threading.Thread(target=_auto_refresh_loop, args=(_scheduler_stop,), daemon=True).start()
    try:
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    finally:
        _scheduler_stop.set()


if __name__ == "__main__":
    main()
