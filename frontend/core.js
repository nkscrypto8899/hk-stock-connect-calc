/* 入通價 core.js：常數、狀態、計算公式、CSV、總覽／摘要／明細渲染 */

const YI = 100000000;
// 本機 FastAPI 伺服器位址（file:// 直接開啟 frontend/index.html 時連到 127.0.0.1:8765）
const API_BASE = window.__RT_STATIC__ || location.protocol !== "file:" ? "" : "http://127.0.0.1:8765";

let HOLIDAYS = new Set();
let allStocks = [];
let selectedCode = null;
let sortKey = "premium";
let sortAsc = true; // 溢價由小至大：已達標／最接近達標排先
let currentRequiredPrice = 0;
let inputsInitialized = false;
let currentConfig = {};
let appMeta = {};
let serverConnected = false;
let isStaticView = !!window.__RT_STATIC__;
let manualMode = false;

const $ = (id) => document.getElementById(id);

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function isNum(v) {
  return typeof v === "number" && isFinite(v);
}
function num(v) {
  const n = typeof v === "number" ? v : parseFloat(v);
  return isFinite(n) ? n : 0;
}
function fmt(v, d = 3, fallback = "—") {
  return isNum(v) ? v.toFixed(d) : fallback;
}
function fmtCompact(v, digits = 2) {
  const n = num(v);
  if (Math.abs(n) >= 1e8) return (n / 1e8).toFixed(digits) + " 億";
  if (Math.abs(n) >= 1e4) return (n / 1e4).toFixed(digits < 1 ? 0 : 1) + " 萬";
  return n.toFixed(0);
}
function toast(msg) {
  const el = $("globalToast");
  if (!el) return;
  el.textContent = msg || "";
  el.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove("show"), 2400);
}

// ============================================================
// 日期 / 假日
// ============================================================
function parseDateUTC(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(s || ""));
  if (!m) return null;
  const t = Date.UTC(+m[1], +m[2] - 1, +m[3]);
  return isFinite(t) ? t : null;
}
function utcDateStr(t) {
  const d = new Date(t);
  return d.getUTCFullYear() + "-" + String(d.getUTCMonth() + 1).padStart(2, "0") + "-" + String(d.getUTCDate()).padStart(2, "0");
}
function addDaysStr(s, n) {
  const t = parseDateUTC(s);
  if (t === null) return "";
  return utcDateStr(t + n * 86400000);
}
function parseHolidays(str) {
  return new Set(
    String(str || "")
      .split(/[;,\s]+/)
      .map((s) => s.trim())
      .filter((s) => /^\d{4}-\d{2}-\d{2}$/.test(s)),
  );
}
function networkdaysIntl(startStr, endStr, holidays) {
  const s = parseDateUTC(startStr);
  const e = parseDateUTC(endStr);
  if (s === null || e === null || s > e) return 0;
  const hol = holidays || HOLIDAYS;
  let count = 0;
  for (let t = s; t <= e; t += 86400000) {
    const wd = new Date(t).getUTCDay();
    if (wd !== 0 && wd !== 6 && !hol.has(utcDateStr(t))) count++;
  }
  return count;
}

function applyConfig(cfg, force) {
  currentConfig = cfg || {};
  if (cfg && cfg.holidays) HOLIDAYS = parseHolidays(cfg.holidays);
  if (!inputsInitialized || force) {
    if (cfg && cfg.start_date) $("startDate").value = cfg.start_date;
    if (cfg && cfg.target_date) $("targetDate").value = cfg.target_date;
    if (cfg && cfg.target_circ) $("targetCirc").value = cfg.target_circ;
    inputsInitialized = true;
  }
}

function getStartDate() {
  return $("startDate").value;
}
function getTargetDate() {
  return $("targetDate").value;
}
function getTargetCirc() {
  const v = parseFloat($("targetCirc").value);
  if (isFinite(v) && v > 0) return v;
  return num(currentConfig.target_circ) || 93;
}

// 單股參數覆寫（只存在 sessionStorage，不會改到全域設定）
function loadOverrides() {
  try {
    return JSON.parse(sessionStorage.getItem("stockOverrides") || "{}");
  } catch {
    return {};
  }
}
function saveOverrides(o) {
  try {
    sessionStorage.setItem("stockOverrides", JSON.stringify(o));
  } catch {}
}
function effectiveParams(code) {
  const ovr = loadOverrides()[code] || {};
  return {
    ovr,
    td: ovr.targetDate || getTargetDate(),
    tc: ovr.targetCirc || getTargetCirc(),
  };
}

// ============================================================
// CSV 解析 / 匯出
// ============================================================
function parseCSVLine(line) {
  const result = [];
  let current = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && i + 1 < line.length && line[i + 1] === '"') {
        current += '"';
        i++;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (ch === "," && !inQuotes) {
      result.push(current);
      current = "";
    } else {
      current += ch;
    }
  }
  result.push(current);
  if (result.length && result[0].charCodeAt(0) === 0xfeff) result[0] = result[0].slice(1);
  return result;
}

function parseCSV(text, filename) {
  const lines = String(text || "")
    .split(/\r?\n/)
    .filter((l) => l.trim());
  if (lines.length < 2) return null;
  const header = parseCSVLine(lines[0]).map((h) => h.trim().toLowerCase());
  const col = (names, fallback) => {
    for (const n of names) {
      const i = header.indexOf(n);
      if (i >= 0) return i;
    }
    return fallback;
  };
  const idx = {
    code: col(["code"], 0),
    name: col(["name"], 1),
    time_key: col(["time_key", "date"], 2),
    open: col(["open"], 3),
    close: col(["close"], 4),
    high: col(["high"], 5),
    low: col(["low"], 6),
    volume: col(["volume"], 7),
    turnover: col(["turnover", "amount"], 8),
    change_rate: col(["change_rate"], 9),
    issued_shares: col(["issued_shares", "total_shares"], 10),
    outstanding_shares: col(["outstanding_shares", "h_shares"], 11),
    market_val: col(["market_val"], 12),
    circular_market_val: col(["circular_market_val"], 13),
    amount: col(["amount"], 8),
  };
  const minCols = Math.max(idx.close, idx.time_key) + 1;
  const rows = [];
  for (let i = 1; i < lines.length; i++) {
    const v = parseCSVLine(lines[i]);
    if (v.length < minCols) continue;
    const d = String(v[idx.time_key] || "").trim().slice(0, 10);
    const close = parseFloat(v[idx.close]);
    const open = parseFloat(v[idx.open]);
    const high = parseFloat(v[idx.high]);
    const low = parseFloat(v[idx.low]);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(d) || !(close > 0)) continue;
    const issued = Math.round(parseFloat(v[idx.issued_shares]) || 0);
    const outstanding = Math.round(parseFloat(v[idx.outstanding_shares]) || 0);
    const amount = parseFloat(v[idx.amount]) || parseFloat(v[idx.turnover]) || 0;
    rows.push({
      code: String(v[idx.code] || "").trim(),
      name: String(v[idx.name] || "").trim(),
      time_key: d,
      open: open || close,
      close,
      high: high || Math.max(open || close, close),
      low: low || Math.min(open || close, close),
      volume: parseInt(v[idx.volume]) || 0,
      turnover: amount,
      amount,
      change_rate: parseFloat(v[idx.change_rate]) || 0,
      issued_shares: issued,
      outstanding_shares: outstanding,
      market_val: close * issued,
      circular_market_val: close * outstanding,
    });
  }
  if (!rows.length) return null;
  rows.sort((a, b) => a.time_key.localeCompare(b.time_key));
  const byDate = new Map();
  rows.forEach((r) => byDate.set(r.time_key, r));
  const clean = Array.from(byDate.values());
  const code = clean[0].code || clean[clean.length - 1].code || "";
  const displayCode = code.includes(".") ? code.split(".").pop() : code || (filename || "").replace(/^HK_?/, "").slice(0, 5);
  const name = clean[clean.length - 1].name || clean[0].name || code;
  return {
    code: code.includes(".") ? code.toUpperCase() : displayCode ? "HK." + String(displayCode).padStart(5, "0") : code,
    displayCode,
    name,
    rows: clean,
    filename: filename || "",
    source: "csv_import",
    fetchedAt: "",
    stats: { rows: clean.length, firstDate: clean[0].time_key, lastDate: clean[clean.length - 1].time_key, source: "csv_import" },
    live: {},
  };
}

const COMPACT_FIELDS = ["date", "open", "close", "high", "low", "volume", "amount", "change_rate", "issued_shares", "outstanding_shares"];
function rowFromCompact(arr) {
  const r = {};
  COMPACT_FIELDS.forEach((k, i) => (r[k] = arr[i]));
  r.time_key = String(r.date || "").slice(0, 10);
  r.open = num(r.open);
  r.close = num(r.close);
  r.high = num(r.high) || Math.max(r.open, r.close);
  r.low = num(r.low) || Math.min(r.open, r.close);
  r.volume = num(r.volume);
  r.amount = num(r.amount);
  r.turnover = r.amount;
  r.change_rate = isNum(r.change_rate) ? r.change_rate : num(r.change_rate);
  r.issued_shares = Math.round(num(r.issued_shares));
  r.outstanding_shares = Math.round(num(r.outstanding_shares));
  r.market_val = r.close * r.issued_shares;
  r.circular_market_val = r.close * r.outstanding_shares;
  return r;
}

function csvCell(v) {
  const s = v == null ? "" : String(v);
  return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
}
function downloadText(filename, text, mime) {
  const blob = new Blob([text], { type: mime || "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

// ============================================================
// 核心計算（與 backend/calculator.py、Excel 模板一致）
// ============================================================
function calcStock(stock, targetDate, targetCirc, startDate) {
  const allRows = (stock && stock.rows) || [];
  const pendingListing = !!(stock && stock.stats && stock.stats.pendingListing);
  const empty = {
    N: 0, lastDate: "", latestClose: 0, avgClose: 0, avgCircMcapYi: 0, circMcapYi: 0,
    avgTurnover: 0, avgMcapYi: 0, issuedShares: 0, outstandingShares: 0, issuedYi: 0, outstandingYi: 0,
    R: 0, requiredFutCirc: 0, requiredPrice: 0, premiumPct: 0, high: 0, low: 0,
    nextDate: "", targetDate: targetDate || "", targetCirc: targetCirc || 0,
    rows: allRows, filteredRows: [], dataError: "", pendingListing,
  };
  if (!allRows.length) {
    return Object.assign(empty, {
      dataError: pendingListing ? "新上市／未開始交易（未有日線）" : "沒有日線資料",
      pendingListing,
    });
  }
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(targetDate || ""))) return Object.assign(empty, { dataError: "請設定有效的目標日期" });
  if (!(targetCirc > 0)) return Object.assign(empty, { dataError: "目標市值必須大於 0" });

  const rows = startDate ? allRows.filter((r) => r.time_key >= startDate) : allRows;
  const N = rows.length;
  const lastRow = allRows[allRows.length - 1];
  const lastDate = lastRow.time_key;
  const latestClose = lastRow.close;
  let issuedShares = lastRow.issued_shares || 0;
  const outstandingShares = lastRow.outstanding_shares || 0;
  if (!(issuedShares > 0)) issuedShares = outstandingShares;
  const nextDay = addDaysStr(lastDate, 1);
  const base = Object.assign(empty, {
    N, lastDate, latestClose, issuedShares, outstandingShares,
    issuedYi: issuedShares / YI, outstandingYi: outstandingShares / YI,
    high: Math.max(...allRows.map((r) => r.high)),
    low: Math.min(...allRows.map((r) => r.low)),
    rows: allRows, filteredRows: rows, nextDate: nextDay,
  });
  if (N === 0) return Object.assign(base, { dataError: "計算起始日之後沒有交易數據" });
  if (!(outstandingShares > 0)) return Object.assign(base, { dataError: "缺少流通股數資料" });
  if (!(issuedShares > 0)) base.issuedShares = outstandingShares;

  let sumClose = 0, sumCirc = 0, sumTurnover = 0, sumMcap = 0;
  for (const r of rows) {
    sumClose += r.close;
    sumCirc += r.close * outstandingShares;
    sumTurnover += num(r.turnover) || num(r.amount);
    sumMcap += r.close * issuedShares;
  }
  const avgClose = sumClose / N;
  const avgCircMcapYi = sumCirc / N / YI;
  const avgTurnover = sumTurnover / N;
  const avgMcapYi = sumMcap / N / YI;
  const R = networkdaysIntl(nextDay, targetDate, HOLIDAYS);
  const requiredFutCirc = R > 0 ? (targetCirc * (N + R) - avgCircMcapYi * N) / R : 0;
  const requiredPrice = (requiredFutCirc * YI) / outstandingShares;
  const premiumPct = latestClose > 0 ? (requiredPrice / latestClose - 1) * 100 : 0;
  const circMcapYi = (latestClose * outstandingShares) / YI;

  return Object.assign(base, {
    N, lastDate, latestClose, avgClose, avgCircMcapYi, circMcapYi, avgTurnover, avgMcapYi,
    issuedShares, outstandingShares, issuedYi: issuedShares / YI, outstandingYi: outstandingShares / YI,
    R, requiredFutCirc, requiredPrice, premiumPct, nextDate: nextDay, dataError: "",
  });
}

// ============================================================
// 月平均換手率
// 每日換手率(%) = volume ÷ outstanding_shares × 100
// 月平均 = 該月每日換手率算術平均（volume=0 計 0%，照計入平均）
// 完全冇日線 row 的月份略過；最新月份截至 expected_last_date；達標 = 嚴格 > 0.05%
// ============================================================
const MONTHLY_TURNOVER_THRESHOLD_PCT = 0.05;

function calcMonthlyTurnover(stock, expectedOverride) {
  const rows = (stock && stock.rows) || [];
  const out = { thresholdPct: MONTHLY_TURNOVER_THRESHOLD_PCT, latest: null, months: [] };
  if (!rows.length) return out;
  const expArg = /^\d{4}-\d{2}-\d{2}$/.test(String(expectedOverride || "")) ? String(expectedOverride).slice(0, 10) : "";
  const metaExp = String((appMeta && appMeta.expected_last_date) || "");
  const lastRow = rows[rows.length - 1] || {};
  const lastRowDate = String(lastRow.time_key || lastRow.date || "").slice(0, 10);
  const rawExpected = expArg || metaExp || lastRowDate;
  const expected = /^\d{4}-\d{2}-\d{2}$/.test(rawExpected) ? rawExpected.slice(0, 10) : "";

  let fallbackShares = 0;
  for (let i = rows.length - 1; i >= 0; i--) {
    const s = num(rows[i].outstanding_shares);
    if (s > 0) {
      fallbackShares = s;
      break;
    }
  }

  const groups = new Map();
  for (const r of rows) {
    const date = String(r.time_key || r.date || "").slice(0, 10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) continue;
    if (expected && date > expected) continue;
    const shares = num(r.outstanding_shares) > 0 ? num(r.outstanding_shares) : fallbackShares;
    const dailyPct = shares > 0 ? (num(r.volume) / shares) * 100 : 0;
    const month = date.slice(0, 7);
    if (!groups.has(month)) groups.set(month, []);
    groups.get(month).push(dailyPct);
  }
  if (!groups.size) return out;

  const hkt = new Date(Date.now() + 8 * 3600 * 1000);
  const todayMonth = hkt.getUTCFullYear() + "-" + String(hkt.getUTCMonth() + 1).padStart(2, "0");
  const expectedMonth = expected ? expected.slice(0, 7) : "";
  const months = Array.from(groups.keys())
    .sort()
    .reverse()
    .map((month) => {
      const vals = groups.get(month);
      const avg = vals.reduce((a, b) => a + b, 0) / vals.length;
      return {
        month,
        avgTurnoverPct: avg,
        tradingDays: vals.length,
        qualified: Number(avg.toFixed(10)) > MONTHLY_TURNOVER_THRESHOLD_PCT,
        incomplete: month === expectedMonth && expectedMonth === todayMonth,
        asOfDate: expected || month + "-01",
      };
    });
  out.months = months;
  out.latest = Object.assign({}, months[0]);
  return out;
}

function monthlyBadgeHtml(latest) {
  if (!latest) return "";
  return latest.qualified ? '<span class="pill ok">達標</span>' : '<span class="pill down">未達標</span>';
}

function statusOf(calc) {
  if (calc.pendingListing && !(calc.rows && calc.rows.length)) return "pending";
  if (calc.dataError) return "error";
  if (calc.premiumPct <= 0) return "reached";
  if (calc.premiumPct <= 50) return "near";
  return "far";
}
function statusEmoji(calc) {
  return { reached: "🟢", near: "🟡", far: "🔴", pending: "⏳", error: "⚠️" }[statusOf(calc)];
}
function statusText(calc) {
  return { reached: "🟢 已達標", near: "🟡 接近", far: "🔴 未達標", pending: "⏳ 新上市（未有日線）", error: "⚠️ 數據異常" }[statusOf(calc)];
}
function statusClass(calc) {
  return { reached: "status-up", near: "status-warn", far: "status-down", pending: "status-muted", error: "status-muted" }[statusOf(calc)];
}
// 以 HKT 計算「應該已有數據」的最後完成交易日（週一至五 16:10 後計當日；扣除假日表）
function expectedLastCompletedDate() {
  const hkt = new Date(Date.now() + 8 * 3600 * 1000);
  let t = Date.UTC(hkt.getUTCFullYear(), hkt.getUTCMonth(), hkt.getUTCDate());
  const wd = new Date(t).getUTCDay();
  const mins = hkt.getUTCHours() * 60 + hkt.getUTCMinutes();
  if (!(wd >= 1 && wd <= 5 && mins >= 16 * 60 + 10)) t -= 86400000;
  for (let i = 0; i < 45; i++) {
    const s = utcDateStr(t);
    const w = new Date(t).getUTCDay();
    if (w !== 0 && w !== 6 && !HOLIDAYS.has(s)) return s;
    t -= 86400000;
  }
  return "";
}

function sourceLabel(src) {
  const s = String(src || "");
  if (s === "csv_import") return "本機CSV";
  if (s === "futu_legacy") return "Futu舊檔";
  if (s.startsWith("tencent")) return "騰訊";
  if (s.startsWith("eastmoney")) return "東財";
  if (s === "cache") return "舊快取";
  return s ? s : "—";
}

// ============================================================
// 總覽列表
// ============================================================
const COL_DEFS = [
  { id: "code", label: "代碼", cls: "" },
  { id: "name", label: "名稱", cls: "left" },
  { id: "N", label: "N", cls: "num" },
  { id: "lastDate", label: "最後交易日", cls: "" },
  { id: "avgClose", label: "日均價", cls: "num" },
  { id: "avgCircMcap", label: "均流通市值(億)", cls: "num" },
  { id: "circMcap", label: "現有流通市值(億)", cls: "num" },
  { id: "R", label: "R(天)", cls: "num" },
  { id: "reqCirc", label: "所需市值(億)", cls: "num" },
  { id: "reqPrice", label: "所需股價", cls: "num" },
  { id: "latestClose", label: "現價", cls: "num" },
  { id: "premium", label: "溢價", cls: "num" },
  { id: "monthTurnover", label: "最新月均換手率", cls: "num" },
  { id: "status", label: "狀態", cls: "status-icon" },
  { id: "data", label: "數據", cls: "data-cell" },
  { id: "miniChart", label: "走勢圖", cls: "mini-chart-cell" },
];
const DEFAULT_COL_ORDER = COL_DEFS.map((d) => d.id);
const STATUS_COLS = new Set(["premium", "status"]);

function getColOrder() {
  try {
    const saved = localStorage.getItem("colOrder");
    if (saved) {
      const parsed = JSON.parse(saved);
      const allIds = COL_DEFS.map((d) => d.id);
      if (Array.isArray(parsed)) {
        const filtered = parsed.filter((id) => allIds.includes(id));
        allIds.forEach((id) => {
          if (!filtered.includes(id)) filtered.push(id);
        });
        return filtered;
      }
    }
  } catch {}
  return DEFAULT_COL_ORDER.slice();
}
function saveColOrder(order) {
  try {
    localStorage.setItem("colOrder", JSON.stringify(order));
  } catch {}
}

function showActionColumn() {
  return !isStaticView && !manualMode && serverConnected;
}

function renderCell(stock, calc, colId) {
  if (colId === "code") return esc(stock.displayCode || stock.code);
  if (colId === "name") return esc(stock.name || "");
  if (colId === "miniChart") return `<canvas class="mini-chart" data-code="${esc(stock.code)}"></canvas>`;
  if (colId === "status") return statusEmoji(calc);
  if (colId === "data") {
    const label = sourceLabel(stock.source);
    const stale = stock.stats && stock.stats.stale;
    const title = stale
      ? `快取最後日期 ${stock.stats.lastDate || "—"} 早於最後完成交易日 ${stock.stats.expectedLastDate || "—"}，請刷新`
      : `來源：${stock.source || "—"}${stock.fetchedAt ? " · 更新 " + stock.fetchedAt : ""}`;
    return `<span title="${esc(title)}">${esc(label)}</span>${stale ? ' <span class="pill warn">⏳</span>' : ""}`;
  }
  if (colId === "lastDate") return esc(calc.lastDate || "—");
  if (colId === "monthTurnover") {
    const mt = calcMonthlyTurnover(stock);
    const latest = mt.latest;
    if (!latest) return "—";
    const incTxt = latest.incomplete ? " · 未完整月份" : "";
    const title = `${latest.month} 月平均換手率${incTxt}（截至 ${latest.asOfDate || "—"}，${latest.tradingDays} 個交易日）；門檻 > ${mt.thresholdPct}%；原始值 ${latest.avgTurnoverPct.toFixed(6)}%`;
    return `<span class="month-turnover-cell" title="${esc(title)}">${latest.avgTurnoverPct.toFixed(3)}% ${monthlyBadgeHtml(latest)}${latest.incomplete ? ' <span class="pill info">未完整</span>' : ""}</span>`;
  }
  if (calc.dataError) return "—";
  switch (colId) {
    case "N": return calc.N;
    case "latestClose": return calc.latestClose.toFixed(3);
    case "avgClose": return calc.avgClose.toFixed(3);
    case "avgCircMcap": return calc.avgCircMcapYi.toFixed(2);
    case "circMcap": return calc.circMcapYi.toFixed(2);
    case "R": return calc.R;
    case "reqCirc": return calc.requiredFutCirc.toFixed(2);
    case "reqPrice": return calc.requiredPrice.toFixed(3);
    case "premium": return `${calc.premiumPct >= 0 ? "+" : ""}${calc.premiumPct.toFixed(1)}%`;
    default: return "";
  }
}
function renderCellClass(calc, colId) {
  const def = COL_DEFS.find((d) => d.id === colId);
  if (!def) return "";
  const sc = STATUS_COLS.has(colId) && !calc.dataError ? " " + statusClass(calc) : "";
  return def.cls + sc;
}

function renderOverview() {
  renderOverviewHeaders();
  renderOverviewBody();
}

function computeAll() {
  const startDate = getStartDate();
  const targetDate = getTargetDate();
  const targetCirc = getTargetCirc();
  return allStocks.map((stock) => {
    const p = effectiveParams(stock.code);
    return { stock, calc: calcStock(stock, p.td, p.tc, startDate), ovr: p.ovr };
  });
}

function renderOverviewHeaders() {
  const row = $("overviewHeader");
  const order = getColOrder();
  row.innerHTML =
    order
      .map((id) => {
        const def = COL_DEFS.find((d) => d.id === id);
        const arrow = id === sortKey ? (sortAsc ? "▲" : "▼") : "▽";
        const act = id === sortKey ? "active" : "";
        return `<th draggable="true" data-col="${id}" data-sort="${id}" class="sortable">${def ? def.label : id} <span class="sort-arrow ${act}">${arrow}</span></th>`;
      })
      .join("") + (showActionColumn() ? '<th class="action-col" draggable="false">操作</th>' : "");
  setupColumnDrag();
}

function setupColumnDrag() {
  let dragCol = null;
  let realDrag = false;
  document.querySelectorAll("#overviewHeader th").forEach((th) => {
    if (!th.dataset.col) return;
    th.addEventListener("dragstart", (e) => {
      realDrag = false;
      dragCol = th.dataset.col;
      th.classList.add("dragging");
      e.dataTransfer.effectAllowed = "move";
    });
    th.addEventListener("drag", () => {
      realDrag = true;
    });
    th.addEventListener("dragover", (e) => {
      e.preventDefault();
      e.dataTransfer.dropEffect = "move";
      if (th.dataset.col === dragCol) return;
      const rect = th.getBoundingClientRect();
      const side = e.clientX - rect.left < rect.width / 2 ? "before" : "after";
      document.querySelectorAll("#overviewHeader th").forEach((h) => h.classList.remove("drop-target", "drop-before", "drop-after"));
      th.classList.add("drop-target", "drop-" + side);
    });
    th.addEventListener("dragleave", () => th.classList.remove("drop-target", "drop-before", "drop-after"));
    th.addEventListener("drop", (e) => {
      e.preventDefault();
      document.querySelectorAll("#overviewHeader th").forEach((h) => h.classList.remove("drop-target", "dragging", "drop-before", "drop-after"));
      if (!dragCol || th.dataset.col === dragCol) return;
      const order = getColOrder();
      const fromIdx = order.indexOf(dragCol);
      if (fromIdx === -1 || order.indexOf(th.dataset.col) === -1) return;
      const rect = th.getBoundingClientRect();
      const insertAfter = e.clientX - rect.left >= rect.width / 2;
      order.splice(fromIdx, 1);
      let toIdx = order.indexOf(th.dataset.col);
      if (insertAfter) toIdx++;
      order.splice(toIdx, 0, dragCol);
      saveColOrder(order);
      renderOverviewHeaders();
      renderOverviewBody();
    });
    th.addEventListener("dragend", () => {
      document.querySelectorAll("#overviewHeader th").forEach((h) => h.classList.remove("drop-target", "dragging", "drop-before", "drop-after"));
      realDrag = false;
    });
    th.addEventListener("click", () => {
      if (realDrag) return;
      const id = th.dataset.sort;
      if (!id) return;
      if (sortKey === id) sortAsc = !sortAsc;
      else {
        sortKey = id;
        sortAsc = true;
      }
      renderOverviewHeaders();
      renderOverviewBody();
    });
  });
}

function getSortValue(stock, calc, colId) {
  switch (colId) {
    case "code": return stock.displayCode || "";
    case "name": return stock.name || "";
    case "data": return sourceLabel(stock.source);
    case "lastDate": return calc.lastDate || "";
    case "N": return calc.N;
    case "latestClose": return calc.latestClose;
    case "avgClose": return calc.avgClose;
    case "avgCircMcap": return calc.avgCircMcapYi;
    case "circMcap": return calc.circMcapYi;
    case "R": return calc.R;
    case "reqCirc": return calc.requiredFutCirc;
    case "reqPrice": return calc.requiredPrice;
    case "premium":
    case "status": return calc.premiumPct;
    case "monthTurnover": {
      const mt = calcMonthlyTurnover(stock);
      return mt.latest ? mt.latest.avgTurnoverPct : -1;
    }
    default: return "";
  }
}

function renderOverviewBody() {
  const tbody = $("overviewBody");
  const order = getColOrder();
  const withCalc = computeAll();

  withCalc.sort((a, b) => {
    if (!!a.calc.dataError !== !!b.calc.dataError) return a.calc.dataError ? 1 : -1;
    const va = getSortValue(a.stock, a.calc, sortKey);
    const vb = getSortValue(b.stock, b.calc, sortKey);
    if (typeof va === "string" || typeof vb === "string") {
      const sa = String(va), sb = String(vb);
      return sortAsc ? sa.localeCompare(sb) : sb.localeCompare(sa);
    }
    return sortAsc ? va - vb : vb - va;
  });

  const showActions = showActionColumn();
  tbody.innerHTML = "";
  withCalc.forEach(({ stock, calc }) => {
    const tr = document.createElement("tr");
    tr.dataset.code = stock.code;
    if (selectedCode === stock.code) tr.className = "active";
    tr.innerHTML =
      order.map((colId) => `<td class="${renderCellClass(calc, colId)}">${renderCell(stock, calc, colId)}</td>`).join("") +
      (showActions ? '<td class="action-cell"><button class="row-del" title="刪除股票（同時移除快取及 watchlist）">刪除</button></td>' : "");
    tr.addEventListener("click", () => {
      if (selectedCode === stock.code) clearSelection();
      else selectStock(stock.code);
    });
    const delBtn = tr.querySelector(".row-del");
    if (delBtn) {
      delBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        deleteStock(stock);
      });
    }
    tbody.appendChild(tr);
  });

  $("stockCount").textContent = `(共 ${allStocks.length} 隻${sortKey ? " · 按「" + (COL_DEFS.find((d) => d.id === sortKey) || {}).label + "」排序" : ""})`;
  renderSummaryCards(withCalc);
  renderInfoStrip();
  requestAnimationFrame(() => renderMiniCharts());
}

function summarize(withCalc) {
  const s = {
    total: withCalc.length, reached: 0, near: 0, far: 0, pending: 0, error: 0, stale: 0, latestLastDate: "",
    monthlyQualified: 0, monthlyNotQualified: 0, monthlyNoData: 0,
  };
  for (const { stock, calc } of withCalc) {
    const st = statusOf(calc);
    s[st] = (s[st] || 0) + 1;
    if (stock.stats && stock.stats.stale) s.stale++;
    const ld = calc.lastDate || "";
    if (ld > s.latestLastDate) s.latestLastDate = ld;
    const mt = calcMonthlyTurnover(stock);
    if (!mt.latest) s.monthlyNoData++;
    else if (mt.latest.qualified) s.monthlyQualified++;
    else s.monthlyNotQualified++;
  }
  return s;
}

function renderSummaryCards(withCalc) {
  const wrap = $("summaryCards");
  if (!wrap) return;
  const s = summarize(withCalc || []);
  const targetDate = getTargetDate();
  const startDate = getStartDate();
  const targetCirc = getTargetCirc();
  let base = appMeta.expected_last_date || s.latestLastDate || "";
  if (!base) {
    for (const x of withCalc || []) if (x.calc.lastDate && x.calc.lastDate > base) base = x.calc.lastDate;
  }
  const R = base ? networkdaysIntl(addDaysStr(base, 1), targetDate, HOLIDAYS) : 0;
  const cards = [
    { label: "股票總數", value: s.total, sub: `最後交易日 ${base || "—"}`, cls: "info" },
    { label: "🟢 已達標", value: s.reached, sub: "溢價 ≤ 0%", cls: "up" },
    { label: "🟡 接近", value: s.near, sub: "溢價 0% – 50%", cls: "warn" },
    { label: "🔴 未達標", value: s.far, sub: "溢價 > 50%", cls: "down" },
    {
      label: "⚠️ 數據異常",
      value: s.error,
      sub: s.error ? "請刷新或檢查快取" : s.pending ? `另有 ${s.pending} 隻新上市（未有日線）` : "全部正常",
      cls: "err",
    },
    { label: "⏳ 未更新", value: s.stale, sub: s.stale ? "落後最後完成交易日" : "全部最新", cls: s.stale ? "warn" : "info" },
    {
      label: "📊 最新月均換手達標",
      value: `${s.monthlyQualified}/${s.monthlyQualified + s.monthlyNotQualified}`,
      sub: `門檻 > 0.05%${s.monthlyNoData ? ` · ${s.monthlyNoData} 隻無數據` : ""}`,
      cls: "info",
    },
    { label: "🎯 剩餘交易日 R", value: R + " 天", sub: `目標日 ${targetDate || "—"}（由 ${base || "—"} 起）`, cls: "info" },
    { label: "目標日均流通市值", value: fmt(targetCirc, 1) + " 億", sub: `起始日 ${startDate || "—"}`, cls: "info" },
  ];
  wrap.innerHTML = cards
    .map(
      (c) =>
        `<div class="stat-card ${c.cls}"><div class="stat-label">${esc(c.label)}</div><div class="stat-value">${esc(String(c.value))}</div><div class="stat-sub" title="${esc(c.sub)}">${esc(c.sub)}</div></div>`,
    )
    .join("");
}

function renderInfoStrip() {
  const el = $("infoStrip");
  if (!el) return;
  const parts = [];
  const meta = appMeta || {};
  const ds = meta.data_source || {};
  if (manualMode) {
    parts.push(`<b>📂 本機 CSV 模式</b>：已載入 ${allStocks.length} 隻股票（只在本機瀏覽器計算，唔會寫入伺服器）`);
    parts.push("起始日／目標日／目標市值可自由修改即時重算");
  } else if (isStaticView) {
    parts.push(`<b>📦 唯讀靜態版（GitHub Pages）</b>：由 GitHub Actions 每個交易日收市後自動更新`);
    parts.push(`資料時間 <b>${esc(meta.generated_at_hkt || "—")}</b>`);
    parts.push(`最後完成交易日 <b>${esc(meta.expected_last_date || "—")}</b>`);
    parts.push(`免費數據：${esc(ds.name || "騰訊財經")}（未復權原始日線）`);
    parts.push("新增／刪除股票請更新 repo 的 data/watchlist.csv");
  } else if (serverConnected) {
    parts.push(`<b>🟢 本機模式</b>：免費數據 = ${esc(ds.name || "騰訊財經")}（快照＋未復權日線，無需 Futu OpenD）`);
    parts.push(`資料時間 <b>${esc(meta.generated_at_hkt || "—")}</b>`);
    parts.push(`最後完成交易日 <b>${esc(meta.expected_last_date || "—")}</b>`);
    if (meta.watchlist_count) parts.push(`已快取 ${meta.cached_count || 0}/${meta.watchlist_count} 隻`);
  } else {
    parts.push(`<b>⚪ 未能連線本機伺服器</b>：可按「匯入 CSV」離線計算${window.__RT_STATIC_DATA__ ? "" : "；或執行 start.bat 啟動本機伺服器"}`);
  }
  // 過期／異常提示
  if (!manualMode && allStocks.length) {
    const pendingList = allStocks.filter((s) => s.stats && s.stats.pendingListing).map((s) => s.displayCode);
    const stale = allStocks.filter((s) => s.stats && s.stats.stale).map((s) => s.displayCode);
    const errs = allStocks
      .filter((s) => (!s.rows || !s.rows.length) && !(s.stats && s.stats.pendingListing))
      .map((s) => s.displayCode);
    if (errs.length) parts.push(`<span class="err-text">⚠️ 未快取：${esc(errs.join("、"))}</span>`);
    if (pendingList.length) parts.push(`<span class="warn-text">⏳ 新上市（未有日線）：${esc(pendingList.join("、"))}</span>`);
    if (stale.length) parts.push(`<span class="warn-text">⏳ 快取未更新：${esc(stale.join("、"))}</span>`);
    // 對照「應該已有數據」的最新完成交易日：抓出 GitHub Actions／排程未更新的情況
    const expected = expectedLastCompletedDate();
    const have = String(meta.expected_last_date || "");
    if (expected && have && expected > have) {
      parts.push(
        `<span class="err-text">🚨 資料未更新：應有 ${esc(expected)} 收市數據，但頁面只到 ${esc(have)}（${isStaticView ? "GitHub Actions 可能延遲／未觸發；可到 Actions 手動 Run workflow 或稍後重新整理" : "請按「⟳ 刷新全部」"}）</span>`,
      );
    }
  }
  el.innerHTML = parts.join('<span class="sep">·</span>');
}

// ============================================================
// 選取 / 明細
// ============================================================
function clearSelection() {
  selectedCode = null;
  currentRequiredPrice = 0;
  $("detailPanel").classList.remove("show");
  $("chartCard").style.display = "none";
  document.querySelectorAll("#overviewBody tr").forEach((el) => el.classList.remove("active"));
}

function selectStock(code) {
  const stock = allStocks.find((s) => s.code === code);
  if (!stock) return clearSelection();
  selectedCode = code;
  $("detailPanel").classList.add("show");
  $("chartCard").style.display = "block";
  $("chartTitle").textContent = `${stock.displayCode || ""} ${stock.name || ""}`;
  renderDetail();
  updateSelectedChart();
  document.querySelectorAll("#overviewBody tr").forEach((el) => {
    el.className = el.dataset.code === code ? "active" : "";
  });
  setTimeout(() => {
    const p = $("chartCard");
    if (p) p.scrollIntoView({ behavior: "smooth", block: "start" });
  }, 40);
}

function updateSelectedChart() {
  if (!selectedCode) return;
  const stock = allStocks.find((s) => s.code === selectedCode);
  if (!stock) return;
  const p = effectiveParams(stock.code);
  const calc = calcStock(stock, p.td, p.tc, getStartDate());
  currentRequiredPrice = calc.dataError ? 0 : calc.requiredPrice;
  if (typeof renderChart === "function") renderChart(stock.rows, currentRequiredPrice, getStartDate(), calc.lastDate);
}

function renderDetail() {
  const stock = allStocks.find((s) => s.code === selectedCode);
  if (!stock) return;
  const startDate = getStartDate();
  const p = effectiveParams(stock.code);
  const ovr = p.ovr, td = p.td, tc = p.tc;
  const calc = calcStock(stock, td, tc, startDate);
  const st = statusOf(calc);

  $("detailTitle").innerHTML =
    `📈 ${esc(stock.displayCode || stock.code)} ${esc(stock.name || "")} ` +
    `<span class="pill ${st === "reached" ? "ok" : st === "near" ? "warn" : st === "far" ? "down" : "info"}">${statusText(calc)}</span>` +
    (stock.stats && stock.stats.stale ? ' <span class="pill warn">⏳ 快取未更新</span>' : "") +
    (ovr && (ovr.targetDate || ovr.targetCirc) ? ' <span class="pill warn">✎ 已套用單股覆寫</span>' : "");

  const grid = $("detailGrid");
  grid.innerHTML = "";

  function addItem(col, label, value, extraClass) {
    const div = document.createElement("div");
    div.className = "detail-item" + (extraClass ? " " + extraClass : "");
    div.innerHTML = `<span class="lbl">${esc(label)}</span><span class="val">${value}</span>`;
    col.appendChild(div);
  }
  function addVerifyItem(col, label, code) {
    const div = document.createElement("div");
    div.className = "detail-item verify";
    div.innerHTML = `<span class="vfy-label">${esc(label)}</span><span class="vfy-code">${esc(code)}</span>`;
    col.appendChild(div);
  }
  function addSectionTitle(col, text) {
    const t = document.createElement("div");
    t.className = "detail-col-title";
    t.textContent = text;
    col.appendChild(t);
  }

  // === LEFT: 計算結果 ===
  const left = document.createElement("div");
  left.className = "detail-col";
  addSectionTitle(left, "計算結果");
  const leftBody = document.createElement("div");
  left.appendChild(leftBody);
  if (calc.dataError) {
    const er = document.createElement("div");
    er.className = "detail-item error-row";
    er.textContent = (st === "pending" ? "⏳ " : "⚠️ ") + calc.dataError;
    leftBody.appendChild(er);
  }
  addItem(leftBody, "資料筆數 (N)", calc.N.toLocaleString() + " 筆");
  addItem(leftBody, "最後交易日", esc(calc.lastDate || "—"));
  addItem(leftBody, "現價", fmt(calc.latestClose, 3) + " 元");
  addItem(leftBody, "總股數", fmt(calc.issuedYi, 4) + " 億");
  addItem(leftBody, "流通股數", fmt(calc.outstandingYi, 4) + " 億");
  addItem(leftBody, "日均價", fmt(calc.avgClose, 3) + " 元");
  addItem(leftBody, "日均流通市值", fmt(calc.avgCircMcapYi, 2) + " 億");
  addItem(leftBody, "淨餘交易日 (R)", calc.R + " 天", "result");
  addItem(leftBody, "現有日均流通市值", fmt(calc.avgCircMcapYi, 2) + " 億", "result");
  addItem(leftBody, "所需未來日均流通市值", fmt(calc.requiredFutCirc, 2) + " 億", "result2");
  addItem(leftBody, "所需未來日均股價", fmt(calc.requiredPrice, 3) + " 元", "result2");
  addItem(
    leftBody,
    "溢價（所需 ÷ 現價 − 1）",
    calc.dataError ? "—" : `<span class="${statusClass(calc)}">${calc.premiumPct >= 0 ? "+" : ""}${calc.premiumPct.toFixed(1)}%</span>`,
    "result2",
  );
  grid.appendChild(left);

  // === CENTER: 資料摘要 + 數據來源 + 參數設定 ===
  const center = document.createElement("div");
  center.className = "detail-col";
  addSectionTitle(center, "資料摘要");
  const centerBody = document.createElement("div");
  center.appendChild(centerBody);
  addItem(centerBody, "股票代碼", esc(stock.code));
  addItem(centerBody, "股票名稱", esc(stock.name || "—"));
  addItem(centerBody, "日均成交額", fmtCompact(calc.avgTurnover));
  addItem(centerBody, "日均總市值", fmt(calc.avgMcapYi, 2) + " 億");
  addItem(centerBody, "現有流通市值", fmt(calc.circMcapYi, 2) + " 億");
  addItem(centerBody, "區間高／低", `${fmt(calc.high, 3)} ／ ${fmt(calc.low, 3)}`);

  addSectionTitle(center, "數據來源");
  const srcBody = document.createElement("div");
  center.appendChild(srcBody);
  addItem(srcBody, "日線來源", `<span class="pill info">${esc(sourceLabel(stock.source))}</span> <span style="font-weight:normal;color:var(--text-muted);font-size:11px">${esc(stock.source || "—")}</span>`);
  const stats = stock.stats || {};
  const rowsN = (stock.rows || []).length;
  addItem(srcBody, "快取日線", `${rowsN} 筆${stats.firstDate && stats.lastDate ? "（" + esc(stats.firstDate) + " → " + esc(stats.lastDate) + "）" : ""}`);
  addItem(srcBody, "快取更新時間", esc(stock.fetchedAt || stats.fetchedAt || "—"));
  const live = stock.live || {};
  if (isNum(live.lastPrice)) {
    const chg = isNum(live.changePct) ? ` (${live.changePct >= 0 ? "+" : ""}${live.changePct.toFixed(2)}%)` : "";
    addItem(srcBody, "最新行情（快照）", `${live.lastPrice.toFixed(3)}${chg} <span style="font-weight:normal;color:var(--text-muted);font-size:11px">${esc(live.quoteTime || "")}</span>`);
  } else {
    addItem(srcBody, "最新行情（快照）", "—");
  }
  addItem(srcBody, "每手／貨幣", `${isNum(live.lotSize) && live.lotSize > 0 ? live.lotSize.toLocaleString() + " 股" : "—"} ／ ${esc(live.currency || "HKD")}`);
  addItem(srcBody, "最後完成交易日", esc((stats && stats.expectedLastDate) || appMeta.expected_last_date || "—"));

  addSectionTitle(center, "參數設定 (點擊修改 · 只影響此股)");
  const paramBody = document.createElement("div");
  center.appendChild(paramBody);

  const dateRow = document.createElement("div");
  dateRow.className = "detail-item input-row";
  dateRow.innerHTML = `<span class="lbl">目標日期</span>
    <span><input type="date" class="ovr-date" value="${esc(td)}" data-code="${esc(stock.code)}">
    ${ovr.targetDate ? '<span class="override-badge">✎</span>' : ""}</span>`;
  paramBody.appendChild(dateRow);

  const circRow = document.createElement("div");
  circRow.className = "detail-item input-row";
  circRow.innerHTML = `<span class="lbl">目標日均流通市值</span>
    <span><input type="number" class="ovr-circ" value="${esc(tc)}" step="0.1" min="0" data-code="${esc(stock.code)}" style="width:90px"> 億
    ${ovr.targetCirc ? '<span class="override-badge">✎</span>' : ""}</span>`;
  paramBody.appendChild(circRow);

  const resetRow = document.createElement("div");
  resetRow.className = "detail-item";
  resetRow.style.justifyContent = "center";
  resetRow.innerHTML = `<button class="btn ovr-reset" data-code="${esc(stock.code)}" style="font-size:11px;padding:3px 10px;background:var(--verify-bg);color:var(--text)">↺ 恢復全域預設</button>`;
  paramBody.appendChild(resetRow);
  grid.appendChild(center);

  // === RIGHT: 計算驗證 ===
  const right = document.createElement("div");
  right.className = "detail-col";
  addSectionTitle(right, "計算驗證");
  const rightBody = document.createElement("div");
  right.appendChild(rightBody);

  const stepTitle = (col, text) => {
    const d = document.createElement("div");
    d.className = "detail-item";
    d.innerHTML = `<b>${text}</b><span></span>`;
    col.appendChild(d);
  };

  stepTitle(rightBody, "① 淨餘交易日 (R)");
  addVerifyItem(rightBody, "公式", "NETWORKDAYS.INTL(最後日+1, 目標日, 週末, 假日表)");
  addVerifyItem(rightBody, "代入", `NETWORKDAYS.INTL(${calc.lastDate || "?"}+1, ${td}, 週末, 假日表)`);
  addItem(rightBody, "結果", calc.R + " 天", "verify");

  stepTitle(rightBody, "② 現有日均流通市值");
  addVerifyItem(rightBody, "公式", "AVERAGE(每日收市價 × 流通股數) ÷ 1億");
  addVerifyItem(rightBody, "代入", `AVERAGE(${calc.N} 日 × ${calc.outstandingShares.toLocaleString()} 股) ÷ 100,000,000`);
  addItem(rightBody, "結果", fmt(calc.avgCircMcapYi, 2) + " 億", "verify");

  stepTitle(rightBody, "③ 目標日均流通市值");
  addVerifyItem(rightBody, "公式", "用戶輸入");
  addVerifyItem(rightBody, "代入", `${fmt(tc, 2)} 億 = 用戶輸入值`);
  addItem(rightBody, "結果", fmt(tc, 2) + " 億", "verify");

  stepTitle(rightBody, "④ 所需未來日均流通市值");
  addVerifyItem(rightBody, "公式", "(目標 × (N+R) − 現有 × N) ÷ R");
  addVerifyItem(rightBody, "代入", `(${fmt(tc, 2)} × (${calc.N}+${calc.R}) − ${fmt(calc.avgCircMcapYi, 2)} × ${calc.N}) ÷ ${calc.R}`);
  addItem(rightBody, "結果", fmt(calc.requiredFutCirc, 2) + " 億", "verify");

  stepTitle(rightBody, "⑤ 所需未來日均股價");
  addVerifyItem(rightBody, "公式", "所需未來日均流通市值 × 1億 ÷ 流通股數");
  addVerifyItem(rightBody, "代入", `${fmt(calc.requiredFutCirc, 2)} × 100,000,000 ÷ ${calc.outstandingShares.toLocaleString()}`);
  addItem(rightBody, "結果", fmt(calc.requiredPrice, 3) + " 元", "verify");

  stepTitle(rightBody, "⑥ 溢價");
  addVerifyItem(rightBody, "公式", "(所需未來日均股價 ÷ 最新收市價 − 1) × 100%");
  addVerifyItem(rightBody, "代入", `(${fmt(calc.requiredPrice, 3)} ÷ ${fmt(calc.latestClose, 3)} − 1) × 100%`);
  addItem(rightBody, "結果", calc.dataError ? "—" : `${calc.premiumPct >= 0 ? "+" : ""}${calc.premiumPct.toFixed(1)}%`, "verify");
  grid.appendChild(right);

  renderMonthlyTurnoverDetail(stock);

  // === 覆寫事件 ===
  paramBody.querySelectorAll(".ovr-date").forEach((inp) => {
    inp.addEventListener("change", function () {
      const code = this.dataset.code;
      const val = this.value;
      if (!/^\d{4}-\d{2}-\d{2}$/.test(val)) return;
      const o = loadOverrides();
      if (!o[code]) o[code] = {};
      o[code].targetDate = val;
      saveOverrides(o);
      afterParamsChanged();
    });
  });
  paramBody.querySelectorAll(".ovr-circ").forEach((inp) => {
    inp.addEventListener("change", function () {
      const code = this.dataset.code;
      const val = parseFloat(this.value) || 0;
      const o = loadOverrides();
      if (!o[code]) o[code] = {};
      o[code].targetCirc = val;
      saveOverrides(o);
      afterParamsChanged();
    });
  });
  paramBody.querySelectorAll(".ovr-reset").forEach((btn) => {
    btn.addEventListener("click", function () {
      const code = this.dataset.code;
      const o = loadOverrides();
      delete o[code];
      saveOverrides(o);
      afterParamsChanged();
    });
  });

  if (typeof setupDetailActions === "function") setupDetailActions(stock, calc);
}

function renderMonthlyTurnoverDetail(stock) {
  const wrap = $("monthlyTurnoverSection");
  if (!wrap) return;
  const mt = calcMonthlyTurnover(stock);
  if (!mt.months.length) {
    wrap.innerHTML =
      '<div class="card-title">📊 月平均換手率</div><div class="monthly-empty">未有日線資料，未能計算月平均換手率。</div>';
    return;
  }
  const rowsHtml = mt.months
    .map((m) => {
      const note = m.incomplete ? `未完整月份${m.asOfDate ? " · 截至 " + esc(m.asOfDate) : ""}` : "";
      return (
        `<tr class="${m.incomplete ? "current-month" : ""}">` +
        `<td>${esc(m.month)}</td>` +
        `<td class="num">${m.tradingDays}</td>` +
        `<td class="num" title="原始值 ${m.avgTurnoverPct.toFixed(6)}%">${m.avgTurnoverPct.toFixed(3)}%</td>` +
        `<td>${monthlyBadgeHtml(m)}</td>` +
        `<td>${esc(note)}</td>` +
        `</tr>`
      );
    })
    .join("");
  wrap.innerHTML =
    `<div class="card-title">📊 月平均換手率 <span class="hint">每日換手率＝volume ÷ 流通股數 × 100%；月平均＝當月每日算術平均；volume=0 計 0%；門檻 &gt; 0.05%</span></div>` +
    `<div class="monthly-table-wrap"><table class="monthly-table">` +
    `<thead><tr><th>月份</th><th class="num">交易日數</th><th class="num">月均換手率</th><th>狀態</th><th>備註</th></tr></thead>` +
    `<tbody>${rowsHtml}</tbody></table></div>`;
}

function afterParamsChanged() {
  renderOverview();
  if (selectedCode) {
    renderDetail();
    updateSelectedChart();
  }
}

function recalcAll() {
  if (!allStocks.length) {
    renderSummaryCards([]);
    renderInfoStrip();
    return;
  }
  renderOverview();
  if (selectedCode) {
    renderDetail();
    updateSelectedChart();
  }
}

// ============================================================
// 走勢小圖（總覽列表）
// ============================================================
function renderMiniCharts() {
  const canvases = document.querySelectorAll("canvas.mini-chart");
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  const lineColor = isDark ? "#5090d0" : "#1a6fb5";
  const fillColor = isDark ? "rgba(80,144,208,0.15)" : "rgba(26,111,181,0.12)";
  const targetColor = isDark ? "#ff9800" : "#e65100";
  const bgColor = isDark ? "#16162a" : "#fafafa";
  const textColor = isDark ? "#707088" : "#999";
  const startDate = getStartDate();

  canvases.forEach((canvas) => {
    const code = canvas.dataset.code;
    const stock = allStocks.find((s) => s.code === code);
    if (!stock || !stock.rows || !stock.rows.length) return;
    const parentRect = canvas.parentElement.getBoundingClientRect();
    const w = Math.max(Math.floor(parentRect.width) - 8, 100);
    if (parentRect.width <= 0) return;
    const h = 40;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    canvas.style.width = w + "px";
    canvas.style.height = h + "px";
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = bgColor;
    ctx.fillRect(0, 0, w, h);

    const p = effectiveParams(stock.code);
    const calc = calcStock(stock, p.td, p.tc, startDate);
    let rows = calc.filteredRows && calc.filteredRows.length >= 2 ? calc.filteredRows : stock.rows;
    rows = [...rows].sort((a, b) => a.time_key.localeCompare(b.time_key));
    if (rows.length < 2) {
      ctx.fillStyle = textColor;
      ctx.font = '10px "Microsoft JhengHei"';
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("N/A", w / 2, h / 2);
      return;
    }
    const closes = rows.map((r) => r.close);
    let minP = Math.min(...closes);
    let maxP = Math.max(...closes);
    const rp = calc.dataError ? 0 : calc.requiredPrice;
    if (rp > 0 && rp >= minP * 0.5 && rp <= maxP * 2.5) {
      minP = Math.min(minP, rp);
      maxP = Math.max(maxP, rp);
    }
    const pRange = maxP - minP || 1;
    const pad = { top: 4, bottom: 4, left: 1, right: 1 };
    const pw = w - pad.left - pad.right;
    const ph = h - pad.top - pad.bottom;
    const xPos = (i) => pad.left + (i / (rows.length - 1)) * pw;
    const yPrice = (v) => pad.top + ph - ((v - minP) / pRange) * ph;

    ctx.beginPath();
    ctx.moveTo(xPos(0), yPrice(closes[0]));
    for (let i = 1; i < closes.length; i++) ctx.lineTo(xPos(i), yPrice(closes[i]));
    ctx.lineTo(xPos(closes.length - 1), pad.top + ph);
    ctx.lineTo(xPos(0), pad.top + ph);
    ctx.closePath();
    ctx.fillStyle = fillColor;
    ctx.fill();

    ctx.beginPath();
    ctx.moveTo(xPos(0), yPrice(closes[0]));
    for (let i = 1; i < closes.length; i++) ctx.lineTo(xPos(i), yPrice(closes[i]));
    ctx.strokeStyle = lineColor;
    ctx.lineWidth = 1.2;
    ctx.stroke();

    const lastX = xPos(closes.length - 1);
    const lastY = yPrice(closes[closes.length - 1]);
    ctx.beginPath();
    ctx.arc(lastX, lastY, 2.5, 0, Math.PI * 2);
    ctx.fillStyle = closes[closes.length - 1] >= closes[0] ? (isDark ? "#4caf50" : "#2e7d32") : isDark ? "#f44336" : "#c62828";
    ctx.fill();

    if (rp > 0 && rp >= minP && rp <= maxP) {
      const rpY = yPrice(rp);
      ctx.beginPath();
      ctx.strokeStyle = targetColor;
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 2]);
      ctx.moveTo(pad.left, rpY);
      ctx.lineTo(w - pad.right, rpY);
      ctx.stroke();
      ctx.setLineDash([]);
    }
  });
}
