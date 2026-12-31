/* 入通價 app.js：資料載入（本機 API／靜態）、API 操作、事件綁定 */

function stockFromPayload(s) {
  const rows = (s.rows || [])
    .map(rowFromCompact)
    .filter((r) => r.time_key && r.close > 0)
    .sort((a, b) => a.time_key.localeCompare(b.time_key));
  const code = String(s.code || "").toUpperCase();
  const displayCode = s.displayCode || (code.includes(".") ? code.split(".").pop() : code);
  const stats = Object.assign(
    {
      rows: rows.length,
      firstDate: rows.length ? rows[0].time_key : "",
      lastDate: rows.length ? rows[rows.length - 1].time_key : "",
      source: s.source || "",
    },
    s.stats || {},
  );
  return {
    code,
    displayCode,
    name: s.name || code,
    filename: s.filename || code.replace(".", "_") + ".csv",
    rows,
    source: s.source || stats.source || "",
    fetchedAt: s.fetchedAt || stats.fetchedAt || "",
    stats,
    live: s.live || {},
    serverResult: s.serverResult || null,
  };
}

function setModeBadge(kind) {
  const el = $("modeBadge");
  if (!el) return;
  el.className = "mode-badge " + kind;
  el.textContent =
    {
      live: "本機模式 · 騰訊免費數據",
      static: "GitHub Pages 唯讀",
      manual: "本機 CSV 模式",
      offline: "未連線本機伺服器",
    }[kind] || kind;
}

function applyViewMode() {
  const staticView = isStaticView;
  $("localTools").style.display = staticView ? "none" : "flex";
  $("staticTools").style.display = staticView ? "flex" : "none";
  $("saveDefaultsBtn").style.display = staticView ? "none" : "inline-block";
}

function applyPayload(payload, opts) {
  opts = opts || {};
  const staticData = payload.static === true;
  isStaticView = staticData || !!window.__RT_STATIC__;
  manualMode = false;
  const stocks = (payload.stocks || []).map(stockFromPayload);
  appMeta = {
    generated_at: payload.generated_at || "",
    generated_at_hkt: payload.generated_at_hkt || "",
    expected_last_date: payload.expected_last_date || payload.latest_completed_trade_date || "",
    data_source: payload.data_source || {},
    static: staticData,
    watchlist_count: stocks.length,
    cached_count: stocks.filter((s) => s.rows.length > 0).length,
  };
  applyConfig(payload.config || {}, !inputsInitialized || opts.forceConfig === true);
  allStocks = stocks;
  if (selectedCode && !allStocks.some((s) => s.code === selectedCode)) clearSelection();
  applyViewMode();
  $("dropZone").style.display = allStocks.length ? "none" : "block";
  $("overviewCard").style.display = allStocks.length ? "block" : "none";
  renderOverview();
  if (selectedCode) {
    $("detailPanel").classList.add("show");
    $("chartCard").style.display = "block";
    const st = allStocks.find((s) => s.code === selectedCode);
    if (st) {
      $("chartTitle").textContent = `${st.displayCode || ""} ${st.name || ""}`;
      renderDetail();
      updateSelectedChart();
    }
  }
}

function applyStaticPayload(payload, opts) {
  serverConnected = false;
  applyPayload(Object.assign({}, payload, { static: true }), opts || {});
  setModeBadge("static");
}

async function loadStaticData(opts) {
  opts = opts || {};
  serverConnected = false;
  if (window.__RT_STATIC_DATA__) {
    applyStaticPayload(window.__RT_STATIC_DATA__, { forceConfig: opts.forceConfig === true || !inputsInitialized });
    return;
  }
  let payload = null;
  try {
    const metaResp = await fetch("data/meta.json", { cache: "no-store" });
    if (!metaResp.ok) throw new Error("HTTP " + metaResp.status);
    const meta = await metaResp.json();
    const files = meta.stock_files || [];
    const payloads = await Promise.all(
      files.map((f) =>
        fetch(f.url, { cache: "no-store" })
          .then((r) => {
            if (!r.ok) throw new Error("HTTP " + r.status);
            return r.json();
          })
          .catch(() => ({ code: f.code, rows: [] })),
      ),
    );
    const resultByCode = {};
    (meta.results || []).forEach((r) => (resultByCode[r.code] = r));
    const stocks = payloads.map((k) => Object.assign({}, k, { serverResult: resultByCode[k.code] || k.serverResult || {} }));
    payload = Object.assign({}, meta, { stocks, static: true });
  } catch (e) {
    payload = null;
  }
  if (!payload) {
    setModeBadge("offline");
    $("infoStrip").innerHTML =
      "⚠️ 未能載入靜態資料（找不到 data/site.js 或 data/meta.json）。請確認 docs/ 已由 export_static.py 產生，或雙擊 start.bat 啟動本機伺服器。";
    if (!allStocks.length) {
      $("dropZone").style.display = "block";
      renderSummaryCards([]);
    }
    return;
  }
  try {
    applyStaticPayload(payload, { forceConfig: opts.forceConfig === true || !inputsInitialized });
  } catch (e) {
    console.error("render static data failed", e);
  }
}

async function loadData(opts) {
  opts = opts || {};
  if (window.__RT_STATIC__) {
    await loadStaticData(opts);
    return;
  }
  let payload = null;
  try {
    const r = await fetch(API_BASE + "/api/data", { cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    const d = await r.json();
    if (!d.ok) throw new Error(d.error || "讀取失敗");
    payload = d;
  } catch (e) {
    payload = null;
  }
  if (payload) {
    serverConnected = true;
    try {
      applyPayload(payload, { forceConfig: opts.forceConfig === true });
      setModeBadge("live");
      checkServer();
    } catch (e) {
      console.error("render local data failed", e);
      setAddStatus("✗ 畫面渲染錯誤：" + (e && e.message ? e.message : e), "err");
    }
    return;
  }
  // 後端未連線 → 嘗試靜態資料（若存在）
  serverConnected = false;
  if (window.__RT_STATIC_DATA__) {
    applyStaticPayload(window.__RT_STATIC_DATA__, { forceConfig: opts.forceConfig === true || !inputsInitialized });
    return;
  }
  setModeBadge("offline");
  applyViewMode();
  renderInfoStrip();
  if (!allStocks.length) {
    $("dropZone").style.display = "block";
    renderSummaryCards([]);
  }
}

async function checkServer() {
  if (isStaticView) return;
  const badge = $("serverBadge");
  if (!badge) return;
  try {
    const r = await fetch(API_BASE + "/api/health", { cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    const d = await r.json();
    const cache = d.cache || {};
    badge.className = "server-badge ok";
    badge.textContent = `● 伺服器已連線 · 騰訊免費數據 · 已快取 ${cache.cached || 0}/${cache.watchlist || 0}`;
    badge.title =
      `最後完成交易日 ${d.latest_completed_trade_date || "—"} · ` +
      (d.auto_refresh && d.auto_refresh.enabled ? `每個交易日 ${d.auto_refresh.at} 自動刷新` : "自動刷新已停用");
  } catch (e) {
    badge.className = "server-badge err";
    badge.textContent = "○ 伺服器未連線";
  }
}

// ============================================================
// API 操作
// ============================================================
async function apiFetch(path, options) {
  const r = await fetch(API_BASE + path, options || {});
  const d = await r.json().catch(() => ({}));
  if (!r.ok || d.ok === false) throw new Error(d.error || "HTTP " + r.status);
  return d;
}

function apiError(e) {
  const msg = e && e.message ? e.message : String(e);
  if (/failed to fetch|networkerror|load failed|fetch/i.test(msg)) {
    return "無法連線本機伺服器，請先執行 start.bat 或 python backend/app.py。";
  }
  return msg;
}

function setAddStatus(msg, type) {
  const el = $("addStatus");
  if (!el) return;
  el.textContent = msg || "";
  el.className = "add-status" + (type ? " " + type : "");
}

async function addStock() {
  const codeEl = $("newCode");
  const raw = codeEl.value.trim();
  if (!raw) {
    setAddStatus("請輸入股票代碼", "err");
    codeEl.focus();
    return;
  }
  const btn = $("addStockBtn");
  btn.disabled = true;
  setAddStatus("下載中，請稍候…（騰訊快照＋未復權日線）", "");
  try {
    const d = await apiFetch("/api/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: raw }),
    });
    codeEl.value = "";
    await loadData({ forceConfig: false });
    const added = (d.added || []).join("、");
    const failures = (d.results || []).filter((r) => !r.ok && !r.pending);
    const pend = (d.results || []).filter((r) => r.pending);
    let msg = added ? `✓ 已新增 ${added}` : "✓ 已下載（已在 watchlist）";
    if (d.invalid && d.invalid.length) msg += ` · 忽略無效：${d.invalid.join("、")}`;
    if (pend.length) msg += ` · ⏳ 新上市未有日線：${pend.map((r) => r.code.replace(/^HK\./, "")).join("、")}（上市後自動下載）`;
    if (failures.length) msg += ` · 失敗：${failures.map((r) => `${r.code} ${r.error || ""}`).join("；")}`;
    setAddStatus(msg, failures.length ? "err" : "ok");
    if (!isStaticView) checkServer();
  } catch (e) {
    setAddStatus("✗ " + apiError(e), "err");
  } finally {
    btn.disabled = false;
  }
}

async function refreshAll() {
  const btn = $("refreshAllBtn");
  btn.disabled = true;
  setAddStatus("刷新全部中，請稍候…（騰訊免費數據）", "");
  try {
    const d = await apiFetch("/api/refresh", { method: "POST" });
    await loadData({ forceConfig: false });
    const fails = (d.results || []).filter((r) => !r.ok && !r.pending);
    const pend = (d.results || []).filter((r) => r.pending);
    let msg = `✓ 已刷新 ${d.success}/${d.total} 隻（最後完成交易日 ${d.expected_last_date || "—"}）`;
    if (pend.length) msg += ` · ⏳ 新上市未有日線：${pend.map((r) => r.code.replace(/^HK\./, "")).join("、")}（上市後自動下載）`;
    if (fails.length) msg += ` · 失敗：${fails.map((r) => `${r.code} ${r.error || ""}`).join("；")}`;
    setAddStatus(msg, fails.length ? "err" : "ok");
    checkServer();
  } catch (e) {
    setAddStatus("✗ " + apiError(e), "err");
  } finally {
    btn.disabled = false;
  }
}

async function refreshStock() {
  if (!selectedCode) return;
  const code = selectedCode;
  const btn = $("refreshBtn");
  if (btn) btn.disabled = true;
  setAddStatus(`刷新 ${code} 中…`, "");
  try {
    const d = await apiFetch(`/api/refresh/${encodeURIComponent(code)}`, { method: "POST" });
    await loadData({ forceConfig: false });
    const r = d.result || {};
    if (d.pending) {
      setAddStatus(`⏳ ${code}：${r.note || "新上市／未開始交易（未有日線）"}，上市後會自動下載`, "ok");
    } else {
      setAddStatus(`✓ 已刷新 ${code}：${r.rows || 0} 筆（${r.first_date || "—"} → ${r.last_date || "—"}）`, "ok");
    }
    if (selectedCode === code) {
      renderDetail();
      updateSelectedChart();
    }
    checkServer();
  } catch (e) {
    setAddStatus("✗ " + apiError(e), "err");
  } finally {
    const b = $("refreshBtn");
    if (b && !isStaticView) b.disabled = false;
  }
}

async function deleteStock(stock) {
  if (!stock) return;
  if (
    !confirm(
      `確定刪除 ${stock.displayCode} ${stock.name}？\n將同時移除 watchlist 記錄及該股快取日線 CSV（不影響其他股票）。`,
    )
  )
    return;
  setAddStatus("刪除中…", "");
  try {
    const d = await apiFetch("/api/remove", {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: stock.code }),
    });
    if (selectedCode === stock.code) clearSelection();
    const o = loadOverrides();
    if (o[stock.code]) {
      delete o[stock.code];
      saveOverrides(o);
    }
    await loadData({ forceConfig: false });
    setAddStatus(`✓ 已刪除 ${stock.code}（快取 ${d.removedFiles || 0} 個）`, "ok");
    checkServer();
  } catch (e) {
    setAddStatus("✗ " + apiError(e), "err");
  }
}

async function saveDefaults() {
  if (isStaticView) return;
  const start_date = getStartDate();
  const target_date = getTargetDate();
  const target_circ = getTargetCirc();
  if (!start_date || !target_date) {
    setAddStatus("請先填寫開始日期與目標日期", "err");
    return;
  }
  if (start_date > target_date) {
    setAddStatus("開始日期不可晚於目標日期", "err");
    return;
  }
  const btn = $("saveDefaultsBtn");
  btn.disabled = true;
  setAddStatus("儲存預設值中…", "");
  try {
    const d = await apiFetch("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ start_date, target_date, target_circ }),
    });
    currentConfig = Object.assign({}, currentConfig, d.config || {});
    setAddStatus("✓ 已儲存為預設（data/config.csv）", "ok");
  } catch (e) {
    setAddStatus("✗ " + apiError(e), "err");
  } finally {
    btn.disabled = false;
  }
}

// ============================================================
// 明細底部操作（core.js renderDetail 呼叫）
// ============================================================
function setupDetailActions(stock, calc) {
  $("csvFilename").textContent = stock.filename || (stock.code || "").replace(".", "_") + ".csv";
  const btn = $("refreshBtn");
  if (isStaticView || manualMode) {
    btn.style.display = "none";
  } else {
    btn.style.display = "inline-block";
    btn.disabled = false;
    btn.textContent = "🔄 刷新此股";
  }
  $("downloadStockBtn").style.display = "inline-block";
  $("copyCmdBtn").style.display = isStaticView ? "none" : "inline-block";
  const cmd = isStaticView
    ? "資料由 GitHub Actions 每日收市後自動更新 docs/（唯讀模式無需手動刷新）"
    : `python backend/refresh_cli.py --codes ${stock.displayCode || stock.code}`;
  $("cmdBox").textContent = cmd;
  $("copyToast").textContent = "";
}

function copyCommand() {
  const cmd = $("cmdBox").textContent;
  if (!cmd || cmd === "—") return;
  const done = () => {
    $("copyToast").textContent = "✓ 已複製命令";
    toast("已複製命令");
    setTimeout(() => {
      if ($("copyToast")) $("copyToast").textContent = "";
    }, 2000);
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(cmd).then(done).catch(fallbackCopy);
  } else {
    fallbackCopy();
  }
  function fallbackCopy() {
    const box = $("cmdBox");
    const r = document.createRange();
    r.selectNodeContents(box);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(r);
    done();
  }
}

// ============================================================
// 總覽 / 單股 CSV 匯出
// ============================================================
function buildOverviewRows() {
  const withCalc = computeAll();
  const header = [
    "代碼", "名稱", "N", "最後交易日", "現價", "總股數", "流通股數", "日均價",
    "日均流通市值(億)", "現有流通市值(億)", "R(天)", "所需未來日均流通市值(億)",
    "所需未來日均股價", "溢價(%)", "最新月份", "最新月均換手率(%)", "最新月份交易日數",
    "最新月份達標", "未完整月份", "狀態", "目標日期", "目標市值(億)", "資料來源", "快取更新時間",
  ];
  const rows = withCalc.map(({ stock, calc }) => {
    const p = effectiveParams(stock.code);
    const st = statusOf(calc);
    const stText = { reached: "已達標", near: "接近", far: "未達標", pending: "新上市（未有日線）" }[st] || st;
    const mt = calcMonthlyTurnover(stock);
    const lm = mt.latest;
    return [
      stock.displayCode, stock.name, calc.N, calc.lastDate,
      calc.dataError ? "" : calc.latestClose.toFixed(3),
      calc.issuedShares, calc.outstandingShares,
      calc.dataError ? "" : calc.avgClose.toFixed(3),
      calc.dataError ? "" : calc.avgCircMcapYi.toFixed(4),
      calc.dataError ? "" : calc.circMcapYi.toFixed(4),
      calc.R,
      calc.dataError ? "" : calc.requiredFutCirc.toFixed(4),
      calc.dataError ? "" : calc.requiredPrice.toFixed(4),
      calc.dataError ? "" : calc.premiumPct.toFixed(2),
      lm ? lm.month : "",
      lm ? lm.avgTurnoverPct.toFixed(3) : "",
      lm ? lm.tradingDays : "",
      lm ? (lm.qualified ? "達標" : "未達標") : "",
      lm ? (lm.incomplete ? "是" : "否") : "",
      calc.dataError ? (st === "pending" ? stText : "數據異常：" + calc.dataError) : stText,
      p.td, p.tc,

      sourceLabel(stock.source),
      stock.fetchedAt || (stock.stats && stock.stats.fetchedAt) || "",
    ];
  });
  return { header, rows };
}

function exportOverviewCSV() {
  if (!allStocks.length) {
    toast("沒有資料可匯出");
    return;
  }
  const { header, rows } = buildOverviewRows();
  const lines = [header.map(csvCell).join(",")].concat(rows.map((r) => r.map(csvCell).join(",")));
  const d = new Date();
  const stamp = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, "0")}${String(d.getDate()).padStart(2, "0")}`;
  downloadText(`入通價總覽_${stamp}.csv`, "\ufeff" + lines.join("\r\n"), "text/csv;charset=utf-8");
  toast(`已匯出總覽 CSV（${rows.length} 隻）`);
}

function downloadStockCSV() {
  const stock = allStocks.find((s) => s.code === selectedCode);
  if (!stock) return;
  if (stock._rawText) {
    downloadText(stock.filename || "stock.csv", stock._rawText, "text/csv;charset=utf-8");
    toast(`已下載 ${stock.filename || "CSV"}`);
    return;
  }
  const header = [
    "code", "name", "time_key", "open", "close", "high", "low", "volume", "turnover",
    "change_rate", "issued_shares", "outstanding_shares", "market_val",
    "circular_market_val", "date", "amount", "source", "fetched_at",
  ];
  const src = stock.source || "tencent_raw";
  const fa = stock.fetchedAt || "";
  const lines = [header.join(",")];
  for (const r of stock.rows) {
    lines.push(
      [
        stock.code, stock.name, r.time_key + " 00:00:00", r.open, r.close, r.high, r.low, r.volume,
        r.turnover, isNum(r.change_rate) ? r.change_rate : "", r.issued_shares, r.outstanding_shares,
        r.market_val, r.circular_market_val, r.time_key, r.turnover, src, fa,
      ]
        .map(csvCell)
        .join(","),
    );
  }
  const filename = stock.filename || (stock.code || "stock").replace(".", "_") + ".csv";
  downloadText(filename, "\ufeff" + lines.join("\r\n"), "text/csv;charset=utf-8");
  toast(`已下載 ${stock.displayCode} 日線 CSV（${stock.rows.length} 筆）`);
}

// ============================================================
// 本機 CSV 匯入（離線計算 / 兼容舊版 Futu CSV）
// ============================================================
function loadFiles(fileList) {
  const files = Array.from(fileList || []).filter((f) => /\.csv$/i.test(f.name || ""));
  if (!files.length) {
    setAddStatus("未找到 CSV 檔案", "err");
    return;
  }
  setAddStatus(`讀取 ${files.length} 個 CSV…`, "");
  Promise.all(
    files.map(
      (f) =>
        new Promise((resolve, reject) => {
          const r = new FileReader();
          r.onload = () => resolve({ text: r.result, name: f.name });
          r.onerror = reject;
          r.readAsText(f);
        }),
    ),
  )
    .then((results) => {
      const stocks = [];
      results.forEach((x) => {
        const s = parseCSV(x.text, x.name);
        if (s) {
          s._rawText = x.text;
          stocks.push(s);
        }
      });
      if (!stocks.length) throw new Error("CSV 格式不完整（需要 code/name/date/open/close/high/low/volume/issued_shares/outstanding_shares 欄）");
      allStocks = stocks;
      manualMode = true;
      selectedCode = null;
      clearSelection();
      setModeBadge("manual");
      applyViewMode();
      $("dropZone").style.display = "none";
      $("overviewCard").style.display = "block";
      renderOverview();
      setAddStatus(`✓ 已本機載入 ${allStocks.length} 隻 CSV 股票（只在本機計算，未寫入伺服器）`, "ok");
    })
    .catch((e) => {
      setAddStatus("✗ 讀取失敗：" + e.message, "err");
    });
}

function readDirectoryEntry(entry, callback) {
  const allFiles = [];
  const reader = entry.createReader();
  function readEntries() {
    reader.readEntries((entries) => {
      if (entries.length === 0) {
        callback(allFiles);
        return;
      }
      let pending = entries.length;
      for (const e of entries) {
        if (e.isFile) {
          e.file((f) => {
            Object.defineProperty(f, "webkitRelativePath", { value: entry.name + "/" + e.name });
            allFiles.push(f);
            pending--;
            if (pending === 0) readEntries();
          });
        } else if (e.isDirectory) {
          readDirectoryEntry(e, (subFiles) => {
            allFiles.push(...subFiles);
            pending--;
            if (pending === 0) readEntries();
          });
        } else {
          pending--;
          if (pending === 0) readEntries();
        }
      }
    });
  }
  readEntries();
}

// ============================================================
// 主題
// ============================================================
function applyThemeBtn() {
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  const btn = $("themeToggle");
  if (btn) btn.textContent = isDark ? "☀️ 淺色" : "🌙 深色";
}
function initTheme() {
  let dark = true;
  try {
    dark = localStorage.getItem("darkMode") !== "0";
  } catch {}
  if (dark) document.documentElement.setAttribute("data-theme", "dark");
  else document.documentElement.removeAttribute("data-theme");
  applyThemeBtn();
}

// ============================================================
// 事件綁定 / 初始化
// ============================================================
function bindEvents() {
  document.querySelectorAll("#startDate, #targetDate").forEach((el) => {
    el.addEventListener("change", () => recalcAll());
  });
  $("targetCirc").addEventListener("input", () => recalcAll());
  $("recalcBtn").addEventListener("click", () => recalcAll());

  $("themeToggle").addEventListener("click", () => {
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    if (isDark) {
      document.documentElement.removeAttribute("data-theme");
      try { localStorage.setItem("darkMode", "0"); } catch {}
    } else {
      document.documentElement.setAttribute("data-theme", "dark");
      try { localStorage.setItem("darkMode", "1"); } catch {}
    }
    applyThemeBtn();
    if (selectedCode) updateSelectedChart();
    requestAnimationFrame(() => renderMiniCharts());
  });

  $("saveDefaultsBtn").addEventListener("click", saveDefaults);
  $("addStockBtn").addEventListener("click", addStock);
  $("newCode").addEventListener("keydown", (e) => {
    if (e.key === "Enter") addStock();
  });
  $("refreshAllBtn").addEventListener("click", refreshAll);
  $("refreshBtn").addEventListener("click", refreshStock);
  $("downloadStockBtn").addEventListener("click", downloadStockCSV);
  $("copyCmdBtn").addEventListener("click", copyCommand);
  $("exportOverviewBtn").addEventListener("click", exportOverviewCSV);
  $("exportOverviewBtnStatic").addEventListener("click", exportOverviewCSV);

  $("fileInput").addEventListener("change", function () {
    if (this.files && this.files.length) loadFiles(this.files);
    this.value = "";
  });
  const dropZone = $("dropZone");
  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    const items = e.dataTransfer.items;
    if (items && items.length) {
      for (const item of items) {
        const entry = item.webkitGetAsEntry ? item.webkitGetAsEntry() : null;
        if (entry && entry.isDirectory) {
          readDirectoryEntry(entry, (files) => loadFiles(files));
          return;
        }
      }
    }
    if (e.dataTransfer.files && e.dataTransfer.files.length) loadFiles(e.dataTransfer.files);
  });
  dropZone.addEventListener("click", () => $("fileInput").click());

  // 防止拖到非 drop zone 時瀏覽器直接開檔
  window.addEventListener("dragover", (e) => {
    if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files")) e.preventDefault();
  });
  window.addEventListener("drop", (e) => {
    if (dropZone.contains(e.target)) return;
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
      e.preventDefault();
      loadFiles(e.dataTransfer.files);
    }
  });

  let resizeTimer = null;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      if (selectedCode) updateSelectedChart();
      renderMiniCharts();
    }, 160);
  });
}

function init() {
  initTheme();
  bindEvents();
  applyViewMode();
  setModeBadge("offline");
  renderSummaryCards([]);
  loadData({ forceConfig: true });
  // 供測試／除錯使用
  window.__RT_DEBUG__ = {
    calcStock,
    networkdaysIntl,
    parseCSV,
    computeAll,
    summary: () => summarize(computeAll()),
    state: () => ({ allStocks, selectedCode, isStaticView, manualMode, serverConnected, appMeta }),
  };
}

init();
