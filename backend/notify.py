# -*- coding: utf-8 -*-
"""通知層：每日入通價摘要格式化 + Telegram 發送（可選）。

環境變數（GitHub Actions secrets 或本機 .env 設定）：
  TELEGRAM_BOT_TOKEN  BotFather 取得嘅 bot token
  TELEGRAM_CHAT_ID    接收訊息嘅 chat id（多個可用逗號分隔）
  RT_SITE_URL         訊息底部連結（例如 GitHub Pages 網址，可省）
  RT_DISABLE_NOTIFY   設 1/true 可強制停用發送

未設定 token / chat id 時 get_notifier() 回傳 None，daily_job 會自動跳過發送。
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TELEGRAM_API = "https://api.telegram.org"
MAX_MESSAGE_CHARS = 4000

STATUS_EMOJI = {"reached": "🟢", "near": "🟡", "far": "🔴", "pending": "⏳", "error": "⚠️"}
STATUS_TEXT = {"reached": "已達標", "near": "接近", "far": "未達標", "pending": "新上市", "error": "數據異常"}
WEEKDAY_ZH = ["一", "二", "三", "四", "五", "六", "日"]


class NotifyError(RuntimeError):
    """通知層錯誤。"""


class _HttpPostError(Exception):
    def __init__(self, status: int | None, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.retry_after = retry_after


@dataclass
class SendResult:
    ok: bool
    channel: str = "telegram"
    sent_chunks: int = 0
    message_ids: list[int] = field(default_factory=list)
    error: str = ""
    skipped: bool = False


# ==========================================================================
# 訊息格式化
# ==========================================================================
def _fmt_weekday(date_str: str) -> str:
    try:
        d = datetime.strptime(str(date_str)[:10], "%Y-%m-%d")
        return f"（{WEEKDAY_ZH[d.weekday()]}）"
    except Exception:
        return ""


def _remaining_days(site: dict[str, Any]) -> int:
    try:
        import calculator as calc_mod

        cfg = site.get("config") or {}
        last = str(site.get("expected_last_date") or "")[:10]
        target = str(cfg.get("target_date") or "")[:10]
        if not last or not target:
            return 0
        nxt = (datetime.strptime(last, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        return calc_mod.networkdays_intl(nxt, target, calc_mod.parse_holidays(cfg.get("holidays")))
    except Exception:
        return 0


def _fmt_num(v: Any, digits: int = 3) -> str:
    try:
        return f"{float(v):.{digits}f}"
    except Exception:
        return "—"


def format_daily_message(site: dict[str, Any], site_url: str | None = None) -> str:
    """把 build_site_data() 結果格式化成 Telegram 文字摘要。"""
    cfg = site.get("config") or {}
    summary = site.get("summary") or {}
    results = site.get("results") or []
    last = str(site.get("expected_last_date") or "")
    target = str(cfg.get("target_date") or "")
    circ = cfg.get("target_circ")
    r_days = _remaining_days(site)
    gen_hkt = site.get("generated_at_hkt") or ""

    lines: list[str] = []
    lines.append("📈 入通價每日更新")
    lines.append(f"📅 最後交易日：{last}{_fmt_weekday(last)} · 資料時間 {gen_hkt}")
    try:
        circ_txt = f"{float(circ):g} 億"
    except Exception:
        circ_txt = "—"
    lines.append(f"🎯 目標日：{target} · 目標日均流通市值：{circ_txt} · 剩餘 R = {r_days} 日")
    lines.append("━━━━━━━━━━━━━━")
    summary_line = "🟢 已達標 {reached} · 🟡 接近 {near} · 🔴 未達標 {far} · ⚠️ 數據異常 {error}".format(
        reached=summary.get("reached", 0),
        near=summary.get("near", 0),
        far=summary.get("far", 0),
        error=summary.get("error", 0),
    )
    if summary.get("pending"):
        summary_line += f" · ⏳ 新上市 {summary.get('pending')}"
    lines.append(summary_line)
    if summary.get("stale"):
        lines.append(f"⏳ 快取未更新：{summary.get('stale')} 隻")

    if not results:
        lines.append("")
        lines.append("（watchlist 沒有股票）")
    else:
        lines.append("")
        for r in results:
            st = r.get("status") or "error"
            emoji = STATUS_EMOJI.get(st, "⚪")
            code = r.get("displayCode") or str(r.get("code") or "").split(".")[-1]
            name = r.get("name") or r.get("code") or ""
            if st == "pending":
                lines.append(f"{emoji} {code} {name}：{r.get('dataError') or '新上市／未開始交易（未有日線）'}")
                continue
            if st == "error" or r.get("dataError"):
                lines.append(f"{emoji} {code} {name}：{r.get('dataError') or '數據異常'}")
                continue
            prem = float(r.get("premiumPct") or 0.0)
            sign = "+" if prem >= 0 else ""
            extra = ""
            if r.get("stale"):
                extra = f" · ⏳未更新（{r.get('lastDate') or ''}）"
            lines.append(f"{emoji} {code} {name}")
            lines.append(
                f"   所需 {_fmt_num(r.get('requiredPrice'))} · 現價 {_fmt_num(r.get('latestClose'))}"
                f" · 溢價 {sign}{prem:.1f}%{extra}"
            )

    lines.append("")
    lines.append("📊 免費數據：騰訊行情＋未復權日線（無需 Futu OpenD）· 僅供研究參考")
    url = (site_url or os.getenv("RT_SITE_URL") or "").strip()
    if url:
        lines.append(f"🔗 {url}")
    return "\n".join(lines)


def chunk_message(text: str, limit: int = MAX_MESSAGE_CHARS) -> list[str]:
    """按行切分訊息，每段不超過 limit 字元。"""
    limit = max(200, int(limit))
    text = str(text or "").strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for line in text.split("\n"):
        add = len(line) + (1 if cur else 0)
        if cur and cur_len + add > limit:
            chunks.append("\n".join(cur))
            cur = [line]
            cur_len = len(line)
        else:
            cur.append(line)
            cur_len += add
    if cur:
        chunks.append("\n".join(cur))
    # 單行超長時硬切
    out: list[str] = []
    for c in chunks:
        while len(c) > limit:
            out.append(c[:limit])
            c = c[limit:]
        if c:
            out.append(c)
    return out


# ==========================================================================
# Telegram 發送
# ==========================================================================
def _telegram_credentials() -> tuple[str, list[str]]:
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    raw_chat = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    chats = [c.strip() for c in raw_chat.replace(";", ",").split(",") if c.strip()]
    return token, chats


def notify_configured() -> bool:
    if str(os.getenv("RT_DISABLE_NOTIFY") or "").strip().lower() in ("1", "true", "yes", "on"):
        return False
    token, chats = _telegram_credentials()
    return bool(token and chats)


def _post_json(url: str, payload: dict[str, Any], timeout: float = 20.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        retry_after = None
        try:
            parsed = json.loads(body) if body else {}
            retry_after = (parsed.get("parameters") or {}).get("retry_after")
        except Exception:
            parsed = {}
        raise _HttpPostError(exc.code, f"HTTP {exc.code}: {body[:300] or exc.reason}", retry_after) from exc
    except urllib.error.URLError as exc:
        raise _HttpPostError(None, f"網絡錯誤：{exc.reason}") from exc


class TelegramNotifier:
    channel = "telegram"

    def __init__(self, token: str | None = None, chat_ids: list[str] | None = None, timeout: float = 20.0):
        env_token, env_chats = _telegram_credentials()
        self.token = (token if token is not None else env_token).strip()
        self.chat_ids = [str(c).strip() for c in (chat_ids if chat_ids is not None else env_chats) if str(c).strip()]
        self.timeout = timeout
        if not self.token or not self.chat_ids:
            raise NotifyError("未設定 TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID")

    def _send_chunk(self, chat_id: str, text: str, retries: int = 3) -> int:
        url = f"{TELEGRAM_API}/bot{self.token}/sendMessage"
        payload = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        last_err: Exception | None = None
        for attempt in range(max(1, retries)):
            try:
                res = _post_json(url, payload, timeout=self.timeout)
                if not res.get("ok"):
                    raise NotifyError(f"Telegram 回應失敗：{str(res)[:200]}")
                return int((res.get("result") or {}).get("message_id") or 0)
            except _HttpPostError as exc:
                last_err = exc
                if exc.status == 429:
                    wait = float(exc.retry_after or 3)
                    time.sleep(min(wait, 30))
                    continue
                if exc.status and 400 <= exc.status < 500:
                    break  # token／chat id 錯誤等，重試無用
                time.sleep(1.5 * (attempt + 1))
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                time.sleep(1.5 * (attempt + 1))
        raise NotifyError(str(last_err) if last_err else "Telegram 發送失敗")

    def send(self, text: str) -> SendResult:
        chunks = chunk_message(text)
        if not chunks:
            return SendResult(ok=False, error="訊息為空", skipped=True)
        ids: list[int] = []
        sent = 0
        errors: list[str] = []
        for chat_id in self.chat_ids:
            for chunk in chunks:
                try:
                    mid = self._send_chunk(chat_id, chunk)
                    ids.append(mid)
                    sent += 1
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{chat_id}: {exc}")
        ok = sent > 0 and not errors
        return SendResult(ok=ok, sent_chunks=sent, message_ids=ids, error="；".join(errors))


def get_notifier() -> TelegramNotifier | None:
    if not notify_configured():
        return None
    try:
        return TelegramNotifier()
    except NotifyError:
        return None


def send_text(text: str, notifier: Any = None) -> SendResult:
    nt = notifier if notifier is not None else get_notifier()
    if nt is None:
        return SendResult(ok=False, error="未設定 Telegram（TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID）", skipped=True)
    return nt.send(text)


def main() -> int:
    if "--test" in sys.argv:
        nt = get_notifier()
        if nt is None:
            print("未設定 Telegram（TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID），無法測試。")
            return 2
        res = nt.send("✅ 入通價 Telegram 通知測試成功（hk-stock-connect-calc）")
        print(f"發送{'成功' if res.ok else '失敗'}：{res}")
        return 0 if res.ok else 1
    print("用法：python backend/notify.py --test")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
