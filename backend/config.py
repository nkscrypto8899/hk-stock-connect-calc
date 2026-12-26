# -*- coding: utf-8 -*-
"""路徑與常數設定（可用環境變數覆寫，方便測試／GitHub Actions）。"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"

# RT_DATA_DIR / RT_DOCS_DIR 可指向其他資料夾（測試、多資料集）
DATA_DIR = Path(os.getenv("RT_DATA_DIR") or (BASE_DIR / "data")).resolve()
CACHE_DIR = DATA_DIR / "cache"
CONFIG_CSV = DATA_DIR / "config.csv"
WATCHLIST_CSV = DATA_DIR / "watchlist.csv"
SNAPSHOTS_JSON = DATA_DIR / "snapshots.json"
STATE_JSON = DATA_DIR / "state.json"
DOCS_DIR = Path(os.getenv("RT_DOCS_DIR") or (BASE_DIR / "docs")).resolve()

HKT_OFFSET_HOURS = 8

# 新下載日線的歷史深度（曆日）：2 年約 490 個交易日；如計算起始日更早會自動加長（上限約 800 根）
HISTORY_CALENDAR_DAYS = 730
HISTORY_MAX_CALENDAR_DAYS = 1090

# 每個交易日自動刷新時間（HKT）／通知去重狀態
AUTO_REFRESH_HOUR = int(os.getenv("RT_AUTO_REFRESH_HOUR", "17") or 17)
AUTO_REFRESH_MINUTE = int(os.getenv("RT_AUTO_REFRESH_MINUTE", "30") or 30)
AUTO_REFRESH_ENABLED = str(os.getenv("RT_AUTO_REFRESH", "1")).strip().lower() in ("1", "true", "yes", "on")

DATA_SOURCE_INFO = {
    "name": "騰訊財經（免費）",
    "quote": "qt.gtimg.cn 即時快照（名稱、總股數、流通股數、每手）",
    "kline": "proxy.finance.qq.com newfqkline（未復權原始日線）",
    "backup": "web.ifzq.gtimg.cn、東方財富 push2his",
    "note": "完全不再使用 Futu API／OpenD；日線為未復權原始價，與舊版 QFQ 數據結果可能略有差異。",
}

for _p in (DATA_DIR, CACHE_DIR):
    _p.mkdir(parents=True, exist_ok=True)
