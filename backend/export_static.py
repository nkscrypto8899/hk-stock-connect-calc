# -*- coding: utf-8 -*-
"""把 Dashboard 匯出成唯讀靜態網站（GitHub Pages／任何靜態主機用）。

輸出（預設 docs/）：
  index.html                 frontend/index.html + 注入 window.__RT_STATIC__
  admin.html                 frontend/admin.html（以 GitHub Token 加減 watchlist 的管理頁）
  data/site.js               window.__RT_STATIC_DATA__ = {設定、結果、各股日線 rows}（file:// 亦可運作）
  data/meta.json             不含 rows 的公開摘要（最後交易日、設定、summary、各股統計）
  data/kline/HK_xxxxx.json   每隻股票日線（compact rows）
  .nojekyll                  避免 GitHub Pages 以 Jekyll 處理
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import free_data as fd
import store
from config import DATA_SOURCE_INFO, DOCS_DIR, FRONTEND_DIR

STATIC_INJECT_MARKER = "<!--RT_STATIC_INJECT-->"
STATIC_TITLE = "入通價 · 目標流通市值計算工具"


def compact_rows_from_df(df: Any) -> list[list[Any]]:
    if df is None or getattr(df, "empty", True):
        return []
    return fd.compact_rows(df)


def build_site_data(
    expected_last_date: str | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """組裝靜態網站所需完整資料（含每隻股票 compact rows）。"""
    cfg = config or store.load_config()
    completed = expected_last_date or fd.latest_completed_trade_date()
    br = store.build_results(cfg, expected_last_date=completed)
    result_by_code = {r["code"]: r for r in br["results"]}
    stocks: list[dict[str, Any]] = []
    for meta in br["stock_list"]:
        code = meta["code"]
        df = store.load_cache(code)
        rows = compact_rows_from_df(df)
        stocks.append(
            {
                "code": code,
                "displayCode": meta.get("displayCode") or code.split(".")[-1],
                "name": meta.get("name") or code,
                "filename": code.replace(".", "_") + ".csv",
                "rows": rows,
                "source": (meta.get("stats") or {}).get("source") or "",
                "fetchedAt": (meta.get("stats") or {}).get("fetchedAt") or "",
                "stats": meta.get("stats") or {},
                "live": meta.get("live") or {},
                "serverResult": result_by_code.get(code) or {},
            }
        )
    return {
        "ok": True,
        "static": True,
        "site_title": STATIC_TITLE,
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
    }


def _meta_from_site(site: dict[str, Any]) -> dict[str, Any]:
    """去掉 rows 的公開摘要，另列 kline 檔案路徑。"""
    meta = {k: v for k, v in site.items() if k != "stocks"}
    files: list[dict[str, Any]] = []
    for s in site.get("stocks") or []:
        files.append(
            {
                "code": s.get("code"),
                "displayCode": s.get("displayCode"),
                "name": s.get("name"),
                "filename": s.get("filename"),
                "rows": len(s.get("rows") or []),
                "source": s.get("source") or "",
                "fetchedAt": s.get("fetchedAt") or "",
                "url": f"data/kline/{str(s.get('code', '')).replace('.', '_')}.json",
            }
        )
    meta["stock_files"] = files
    return meta


def _site_js(site: dict[str, Any]) -> str:
    raw = json.dumps(site, ensure_ascii=False, separators=(",", ":"))
    raw = raw.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return "window.__RT_STATIC__ = true;\nwindow.__RT_STATIC_DATA__ = " + raw + ";\n"


def render_index_html(frontend_html: str, frontend_dir: Path | None = None) -> str:
    """把 style.css／core.js／charts.js／app.js 內嵌成單一 HTML，並注入靜態資料。

    內嵌後 docs/index.html 唔需要任何相對資源（除 data/site.js），GitHub Pages 及 file:// 均可直接運作。
    """
    fdir = Path(frontend_dir) if frontend_dir else FRONTEND_DIR
    html = frontend_html

    def _read(name: str) -> str:
        p = fdir / name
        return p.read_text(encoding="utf-8") if p.exists() else ""

    css = _read("style.css")
    if css:
        link_re = re.compile(r'<link\s+rel="stylesheet"\s+href="style\.css"\s*/?>', re.IGNORECASE)
        html = link_re.sub(lambda _m: "<style>\n" + css + "\n</style>", html, count=1)

    for js_name in ("core.js", "charts.js", "app.js"):
        js = _read(js_name)
        if not js:
            continue
        # 避免 JS 內出現 </script> 令 HTML parser 提早結束
        js_safe = js.replace("</script", "<\\/script")
        script_re = re.compile(r'<script\s+src="' + re.escape(js_name) + r'"></script>', re.IGNORECASE)
        html = script_re.sub(lambda _m, _js=js_safe: "<script>\n" + _js + "\n</script>", html, count=1)

    inject = (
        "<script>window.__RT_STATIC__ = true;</script>\n"
        '<script src="data/site.js"></script>'
    )
    if STATIC_INJECT_MARKER in html:
        return html.replace(STATIC_INJECT_MARKER, inject, 1)
    m = re.search(r"<body[^>]*>", html, flags=re.IGNORECASE)
    if m:
        return html[: m.end()] + "\n" + inject + html[m.end() :]
    return inject + html


def write_static(site: dict[str, Any] | None = None, docs_dir: Any = None) -> dict[str, Any]:
    """寫出 docs/ 靜態網站，回傳摘要統計。"""
    docs = Path(docs_dir) if docs_dir else DOCS_DIR
    data_dir = docs / "data"
    kline_dir = data_dir / "kline"
    kline_dir.mkdir(parents=True, exist_ok=True)

    data = site or build_site_data()
    # 保留上一輪多餘的 kline 檔？為免目錄膨脹，先清掉 kline 目錄再寫
    for old in kline_dir.glob("HK_*.json"):
        try:
            old.unlink()
        except OSError:
            pass

    meta = _meta_from_site(data)
    (data_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (data_dir / "site.js").write_text(_site_js(data), encoding="utf-8")

    total_rows = 0
    for s in data.get("stocks") or []:
        code = str(s.get("code") or "")
        fname = code.replace(".", "_") + ".json"
        payload = {
            "code": code,
            "displayCode": s.get("displayCode"),
            "name": s.get("name"),
            "filename": s.get("filename"),
            "source": s.get("source") or "",
            "fetchedAt": s.get("fetchedAt") or "",
            "stats": s.get("stats") or {},
            "live": s.get("live") or {},
            "serverResult": s.get("serverResult") or {},
            "rows": s.get("rows") or [],
        }
        (kline_dir / fname).write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        total_rows += len(payload["rows"])

    frontend_html_path = FRONTEND_DIR / "index.html"
    html = frontend_html_path.read_text(encoding="utf-8")
    out_html = render_index_html(html)
    (docs / "index.html").write_text(out_html, encoding="utf-8")

    # Admin 管理頁（獨立單檔 HTML；以 GitHub Token 直接加減 data/watchlist.csv 並觸發 Actions）
    admin_html_path = FRONTEND_DIR / "admin.html"
    if admin_html_path.exists():
        (docs / "admin.html").write_text(admin_html_path.read_text(encoding="utf-8"), encoding="utf-8")

    (docs / ".nojekyll").write_text("", encoding="utf-8")

    return {
        "docs_dir": str(docs),
        "generated_at": data.get("generated_at"),
        "generated_at_hkt": data.get("generated_at_hkt"),
        "stocks": len(data.get("stocks") or []),
        "rows": total_rows,
        "expected_last_date": data.get("expected_last_date") or "",
        "summary": data.get("summary") or {},
    }


def main() -> int:
    site = build_site_data()
    info = write_static(site)
    print(f"已匯出靜態網站：{info['docs_dir']}")
    print(
        f"股票 {info['stocks']} 隻、日線 {info['rows']} 筆、"
        f"最後交易日 {info['expected_last_date']}、產生時間 {info['generated_at_hkt']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
