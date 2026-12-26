# -*- coding: utf-8 -*-
"""命令列刷新工具（不需開伺服器）。

用法：
  python backend/refresh_cli.py                          # 刷新 watchlist 全部
  python backend/refresh_cli.py --codes 01851,700,09621  # 刷新指定股票（會自動加入 watchlist 用 --add）
  python backend/refresh_cli.py --codes 01851 --add      # 同時加入 watchlist
  python backend/refresh_cli.py --days 1090              # 指定抓取曆日數（越長歷史越深，上限 ~1090 日）
  python backend/refresh_cli.py --export                 # 刷新後順便匯出 docs/ 靜態網站
"""
from __future__ import annotations

import argparse
import sys
import time
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import free_data as fd
import refresh as refresh_mod
import store


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="入通價免費數據刷新（騰訊行情＋未復權日線）")
    p.add_argument("--codes", default="", help="指定代碼，逗號分隔（預設：watchlist 全部）")
    p.add_argument("--add", action="store_true", help="把 --codes 加入 watchlist")
    p.add_argument("--days", type=int, default=0, help="抓取曆日數（0 = 自動：2 年或依 start_date 加長）")
    p.add_argument("--workers", type=int, default=3, help="並行抓取數（預設 3）")
    p.add_argument("--export", action="store_true", help="刷新後匯出 docs/ 靜態網站")
    p.add_argument("--quiet", action="store_true", help="只輸出結果摘要")
    args = p.parse_args(argv)

    cfg = store.load_config()
    tokens = fd.split_codes_input(args.codes) if args.codes else []
    codes: list[str] = []
    if tokens:
        invalid: list[str] = []
        for t in tokens:
            try:
                codes.append(fd.code_to_hk(t))
            except ValueError:
                invalid.append(t)
        if invalid:
            print(f"⚠ 忽略無效代碼：{', '.join(invalid)}")
        if args.add and codes:
            added, existing, _ = store.add_to_watchlist(codes)
            if added:
                print(f"➕ 已加入 watchlist：{', '.join(added)}")
    else:
        codes = store.read_watchlist()

    if not codes:
        print("watchlist 為空，請先用 --codes 指定股票。")
        return 1

    t0 = time.time()
    say = None if args.quiet else (lambda m: print("  " + m))
    res = refresh_mod.refresh_codes(
        codes,
        cfg=cfg,
        options=refresh_mod.RefreshOptions(workers=args.workers, days=args.days or None),
        progress=say,
    )
    elapsed = time.time() - t0
    print(
        f"刷新完成：{res.get('success')}/{res.get('total')} 成功、{res.get('failed')} 失敗"
        f"（最後完成交易日 {res.get('expected_last_date') or '—'}，{elapsed:.1f} 秒）"
    )
    for r in res.get("results") or []:
        if not r.get("ok"):
            print(f"  ✗ {r.get('code')} {r.get('name') or ''}：{r.get('error')}")
        elif not args.quiet:
            print(
                f"  ✓ {r.get('code')} {r.get('name') or ''}：{r.get('rows')} 筆"
                f"（{r.get('first_date')} → {r.get('last_date')}，{r.get('source')}）"
            )

    if args.export:
        import daily_job

        rc = daily_job.main(["--skip-refresh", "--dry-run"])
        if rc != 0:
            return rc
    return 0 if res.get("success", 0) > 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
