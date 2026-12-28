# -*- coding: utf-8 -*-
"""每日 job（GitHub Actions 用；本機亦可執行）：
  refresh（騰訊免費快照＋未復權日線）→ 計算入通價 → 匯出唯讀靜態 Dashboard（docs/）
  → 以「結果指紋」去重後 Telegram 通知（可選）→ 寫 data/state.json

常用：
  python backend/daily_job.py --dry-run                 # 完整刷新＋匯出，但唔發送 Telegram（印出訊息預覽）
  python backend/daily_job.py --skip-refresh --dry-run  # 不抓網，只用現有快取重新計算＋匯出
  python backend/daily_job.py --export-only             # 只匯出 docs/（不刷新、不通知）
  python backend/daily_job.py --test-send               # 測試 Telegram 設定
  python backend/daily_job.py                           # 正式每日流程
  python backend/daily_job.py --force-send              # 忽略去重強制再發一次通知
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import config as cfg_mod
import export_static
import free_data as fd
import notify
import refresh as refresh_mod
import store
from config import STATE_JSON

STATE_DEFAULTS: dict[str, Any] = {
    "last_run_at": "",
    "last_run_hkt": "",
    "last_run_date": "",
    "last_completed_trade_date": "",
    "last_watchlist": [],
    "last_summary": {},
    "last_refresh": {},
    "last_export": {},
    "notify": {},
}


def load_state() -> dict[str, Any]:
    state = dict(STATE_DEFAULTS)
    if STATE_JSON.exists():
        try:
            raw = json.loads(STATE_JSON.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                state.update(raw)
        except Exception:
            pass
    return state


def save_state(state: dict[str, Any]) -> None:
    STATE_JSON.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_JSON.with_name(STATE_JSON.name + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    store.atomic_replace(tmp, STATE_JSON)


def _norm_codes(codes: Any) -> list[str]:
    out: list[str] = []
    for c in codes or []:
        s = str(c or "").strip().upper()
        if s and s not in out:
            out.append(s)
    return sorted(out)


def is_already_fresh(state: dict[str, Any], watch: list[str], completed: str) -> bool:
    """今日（HKT）是否已成功更新到最新完成交易日，且 watchlist 無變更。

    用於 GitHub Actions 多重排程：第一次成功後，同日之後的排程／重複觸發會快速略過，
    避免重複 commit 及重複 Telegram；如 watchlist 有加減、上次有失敗或 docs 不存在則會再跑。
    """
    if not completed:
        return False
    today = store.now_hkt_str()[:10]
    if state.get("last_run_date") != today:
        return False
    if str(state.get("last_completed_trade_date") or "") != str(completed):
        return False
    if _norm_codes(state.get("last_watchlist")) != _norm_codes(watch):
        return False
    lr = state.get("last_refresh") or {}
    if not lr or int(lr.get("failed") or 0) != 0:
        return False
    le = state.get("last_export") or {}
    if not le:
        return False
    meta = Path(cfg_mod.DOCS_DIR) / "data" / "meta.json"
    if not meta.exists():
        return False
    if notify.notify_configured():
        nt = state.get("notify") or {}
        if nt.get("last_ok") is False:
            return False
    return True


def notify_fingerprint(site: dict[str, Any]) -> str:
    """以最後交易日＋設定＋各股計算結果產生指紋，用於通知去重。"""
    cfg = site.get("config") or {}
    payload = {
        "last": site.get("expected_last_date") or "",
        "start": cfg.get("start_date"),
        "target": cfg.get("target_date"),
        "circ": cfg.get("target_circ"),
        "results": [
            [
                r.get("code"),
                r.get("lastDate"),
                round(float(r.get("requiredPrice") or 0.0), 3),
                round(float(r.get("premiumPct") or 0.0), 2),
                r.get("status"),
            ]
            for r in site.get("results") or []
        ],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _print_summary(site: dict[str, Any]) -> None:
    s = site.get("summary") or {}
    print("")
    pending_txt = f"｜⏳ 新上市 {s.get('pending', 0)}" if s.get("pending") else ""
    print(
        f"📊 入通價摘要：共 {s.get('total', 0)} 隻｜🟢 已達標 {s.get('reached', 0)}｜"
        f"🟡 接近 {s.get('near', 0)}｜🔴 未達標 {s.get('far', 0)}｜⚠️ 數據異常 {s.get('error', 0)}{pending_txt}"
    )
    print(f"最後交易日：{site.get('expected_last_date') or '—'}｜產生時間：{site.get('generated_at_hkt') or '—'}")
    for r in site.get("results") or []:
        if r.get("status") == "pending":
            print(f"  ⏳ {r.get('code')} {r.get('name') or ''}：{r.get('dataError') or '新上市／未開始交易（未有日線）'}")
            continue
        if r.get("status") == "error" or r.get("dataError"):
            print(f"  ⚠️ {r.get('code')} {r.get('name') or ''}：{r.get('dataError') or '數據異常'}")
            continue
        prem = float(r.get("premiumPct") or 0.0)
        sign = "+" if prem >= 0 else ""
        stale = " ⏳" if r.get("stale") else ""
        print(
            f"  {notify.STATUS_EMOJI.get(r.get('status'), '⚪')} {r.get('code')} {r.get('name') or ''}"
            f"｜N={r.get('N')} R={r.get('R')}｜現價 {float(r.get('latestClose') or 0):.3f}"
            f"｜所需 {float(r.get('requiredPrice') or 0):.3f}｜溢價 {sign}{prem:.1f}%{stale}"
        )


def run(args: argparse.Namespace) -> int:
    # 測試 Telegram
    if getattr(args, "test_send", False):
        nt = notify.get_notifier()
        if nt is None:
            print("未設定 Telegram（TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID），無法發送測試。")
            return 2
        res = nt.send("✅ 入通價 Telegram 通知測試成功（hk-stock-connect-calc）")
        print(f"Telegram 測試：{'成功' if res.ok else '失敗'} {res}")
        return 0 if res.ok else 1

    dry_run = bool(getattr(args, "dry_run", False))
    export_only = bool(getattr(args, "export_only", False))
    skip_refresh = bool(getattr(args, "skip_refresh", False)) or export_only
    do_export = not bool(getattr(args, "no_export", False))

    cfg = store.load_config()
    watch = store.read_watchlist()
    codes_raw = str(getattr(args, "codes", "") or "").strip()
    if codes_raw:
        watch = fd.split_codes_input(codes_raw)
    state = load_state()

    # GitHub Actions 多重排程防重：今日已更新到最新完成交易日就快速略過
    if getattr(args, "skip_if_fresh", False) and not codes_raw and watch:
        completed_probe = ""
        try:
            completed_probe = fd.latest_completed_trade_date()
        except Exception:  # noqa: BLE001
            completed_probe = ""
        if is_already_fresh(state, watch, completed_probe):
            print(
                f"✅ 今日資料已是最新（最後完成交易日 {completed_probe}，"
                f"上次更新 {state.get('last_run_hkt') or state.get('last_run_at') or '—'}，"
                f"watchlist {len(watch)} 隻無變更），略過重複執行。"
            )
            return 0

    print(f"▶ 入通價每日 job 開始（{'DRY-RUN' if dry_run else '正式'}）")
    print(f"  設定：start={cfg.get('start_date')} target={cfg.get('target_date')} circ={cfg.get('target_circ')}")
    print(f"  watchlist：{len(watch)} 隻")

    refreshed: dict[str, Any] | None = None
    if not skip_refresh and watch:
        refreshed = refresh_mod.refresh_codes(
            watch,
            cfg=cfg,
            options=refresh_mod.RefreshOptions(workers=3),
            progress=lambda m: print("  " + m),
        )
        state["last_refresh"] = {
            "at": refreshed.get("fetched_at"),
            "total": refreshed.get("total"),
            "success": refreshed.get("success"),
            "pending": refreshed.get("pending", 0),
            "failed": refreshed.get("failed"),
            "history_start": refreshed.get("history_start"),
            "pending_codes": [
                r.get("code") for r in refreshed.get("results") or [] if r.get("pending") and not r.get("ok")
            ],
            "errors": [
                {"code": r.get("code"), "error": r.get("error")}
                for r in refreshed.get("results") or []
                if not r.get("ok") and not r.get("pending")
            ],
        }
    elif not watch:
        print("  ⚠ watchlist 為空，將只匯出空結果。")

    completed = ""
    if refreshed and refreshed.get("expected_last_date"):
        completed = str(refreshed["expected_last_date"])
    else:
        completed = fd.latest_completed_trade_date()

    site = export_static.build_site_data(expected_last_date=completed, config=cfg)
    _print_summary(site)

    info: dict[str, Any] = {}
    if do_export:
        info = export_static.write_static(site)
        print(
            f"✅ 已匯出 docs/：{info.get('stocks')} 隻、{info.get('rows')} 筆日線"
            f"（{info.get('docs_dir')}）"
        )
        docs_dir_txt = str(info.get("docs_dir") or "")
        try:
            docs_dir_txt = str(Path(docs_dir_txt).resolve().relative_to(cfg_mod.BASE_DIR)).replace("\\", "/")
        except Exception:  # noqa: BLE001
            pass
        state["last_export"] = {
            "at": site.get("generated_at"),
            "stocks": info.get("stocks"),
            "rows": info.get("rows"),
            "docs_dir": docs_dir_txt,
        }
    else:
        print("（--no-export：略過匯出 docs/）")

    # 通知（可選）
    message = notify.format_daily_message(site)
    fp = notify_fingerprint(site)
    prev_notify = state.get("notify") or {}
    if dry_run:
        print("\n──── Telegram 訊息預覽（--dry-run 不發送）────")
        print(message)
        print("──────────────────────────────────────────")
    elif not do_export and not notify.notify_configured():
        pass
    else:
        nt = notify.get_notifier()
        if nt is None:
            print("ℹ️ 未設定 Telegram（TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID），略過通知。")
        elif prev_notify.get("last_sent_key") == fp and not getattr(args, "force_send", False):
            print(f"ℹ️ 相同結果已於 {prev_notify.get('last_sent_at') or '之前'} 通知過，略過重複發送。")
        else:
            res = nt.send(message)
            state["notify"] = {
                "last_sent_key": fp if res.ok else prev_notify.get("last_sent_key", ""),
                "last_sent_at": store.now_hkt_iso() if res.ok else prev_notify.get("last_sent_at", ""),
                "last_ok": bool(res.ok),
                "last_error": res.error,
                "last_message_id": (res.message_ids or [""])[0] if res.message_ids else "",
            }
            print(f"📨 Telegram 通知：{'成功' if res.ok else '失敗'} {res.error or ''}".strip())

    run_hkt_iso = store.now_hkt_iso()
    state.update(
        {
            "last_run_at": run_hkt_iso,
            "last_run_hkt": store.now_hkt_str(),
            "last_run_date": run_hkt_iso[:10],
            "last_completed_trade_date": completed,
            "last_summary": site.get("summary") or {},
        }
    )
    if not codes_raw:
        state["last_watchlist"] = _norm_codes(watch)
    save_state(state)

    # 退出碼：全部刷新失敗且完全沒有任何日線資料才算失敗（新上市 pending 唔算失敗）
    total_rows = sum(len(s.get("rows") or []) for s in site.get("stocks") or [])
    if (
        refreshed
        and refreshed.get("total")
        and refreshed.get("success") == 0
        and int(refreshed.get("pending") or 0) != int(refreshed.get("total") or 0)
        and total_rows == 0
    ):
        print("❌ 所有股票刷新失敗且無舊快取可用。")
        return 2
    if refreshed and refreshed.get("pending"):
        print(f"⏳ 有 {refreshed.get('pending')} 隻新上市／未開始交易（未有日線），上市後會自動下載。")
    if refreshed and refreshed.get("failed"):
        print(f"⚠ 有 {refreshed.get('failed')} 隻刷新失敗（已保留舊快取，詳見上方訊息）。")
    print("✔ 完成")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="入通價每日 job：刷新免費數據、匯出 docs/、可選 Telegram 通知")
    p.add_argument("--dry-run", action="store_true", help="完整流程但唔發送 Telegram（會印出訊息預覽）")
    p.add_argument("--skip-refresh", action="store_true", help="不抓網，只用現有快取重新計算")
    p.add_argument("--export-only", action="store_true", help="只匯出 docs/（等於 --skip-refresh 且不發通知）")
    p.add_argument("--no-export", action="store_true", help="不寫出 docs/（只刷新＋通知）")
    p.add_argument("--force-send", action="store_true", help="忽略去重，強制再發 Telegram")
    p.add_argument(
        "--skip-if-fresh",
        action="store_true",
        help="如今日已成功更新到最新完成交易日（且 watchlist 無變更）就即刻略過（GitHub Actions 多重排程用）",
    )
    p.add_argument("--test-send", action="store_true", help="發送 Telegram 測試訊息")
    p.add_argument("--codes", default="", help="只處理指定代碼（逗號分隔），預設用 watchlist")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
