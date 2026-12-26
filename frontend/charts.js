/* 入通價 charts.js：陰陽燭＋成交量＋所需股價線＋起始日標記 */
let _chartCache = null;

function renderChart(rows, requiredPrice, startDate, lastDate) {
  const canvas = $("chartCanvas");
  const wrap = $("chartWrap");
  const dpr = window.devicePixelRatio || 1;
  const cssW = Math.max((wrap ? wrap.clientWidth : 800) - 32, 300);
  const h = window.innerWidth < 700 ? 300 : 380;
  canvas.style.width = cssW + "px";
  canvas.style.height = h + "px";
  canvas.width = Math.round(cssW * dpr);
  canvas.height = Math.round(h * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  if (!rows || rows.length < 2) {
    ctx.fillStyle = isDark ? "#707088" : "#999";
    ctx.font = '14px "Microsoft JhengHei"';
    ctx.textAlign = "center";
    ctx.fillText("資料不足，無法繪製圖表", cssW / 2, h / 2);
    _chartCache = null;
    canvas.onmousemove = null;
    canvas.onmouseleave = null;
    return;
  }

  const sorted = [...rows].sort((a, b) => a.time_key.localeCompare(b.time_key));
  const pad = { top: 24, right: 68, bottom: 40, left: 56 };
  const w = cssW;
  const pw = w - pad.left - pad.right;
  const ph = h - pad.top - pad.bottom;

  let minP = Math.min(...sorted.map((r) => r.low));
  let maxP = Math.max(...sorted.map((r) => r.high));
  // 如所需股價在合理範圍內，一併納入 y 軸，令目標價線可見
  if (requiredPrice > 0 && requiredPrice >= minP * 0.5 && requiredPrice <= maxP * 2.5) {
    minP = Math.min(minP, requiredPrice);
    maxP = Math.max(maxP, requiredPrice);
  }
  const rawRange = maxP - minP || Math.max(Math.abs(maxP) * 0.1, 1);
  minP -= rawRange * 0.05;
  maxP += rawRange * 0.05;
  const pRange = maxP - minP || 1;
  const maxVol = Math.max(...sorted.map((r) => r.volume), 1);

  const upColor = isDark ? "#4caf50" : "#2e7d32";
  const downColor = isDark ? "#f44336" : "#c62828";
  const gridColor = isDark ? "#2a2a48" : "#e8e8e8";
  const textColor = isDark ? "#8080a0" : "#666";
  const bgColor = isDark ? "#16162a" : "#fafafa";
  const targetColor = isDark ? "#ffb74d" : "#e65100";
  const startColor = isDark ? "#64b5f6" : "#1565c0";

  const candleW = Math.max((pw / sorted.length) * 0.7, 2);
  const halfCandle = candleW / 2;
  const xPos = (i) => pad.left + (i / (sorted.length - 1)) * pw;
  const yPrice = (v) => pad.top + ph - ((v - minP) / pRange) * ph;
  const yVol = (v) => pad.top + ph - (v / maxVol) * ph;

  _chartCache = {
    ctx, w, h, sorted, pad, pw, ph, minP, maxP, pRange, maxVol, candleW, halfCandle,
    xPos, yPrice, yVol, upColor, downColor, gridColor, textColor, bgColor, isDark,
    requiredPrice, targetColor, startColor, startDate: startDate || "", lastDate: lastDate || "",
  };

  function drawBase() {
    const c = _chartCache;
    c.ctx.fillStyle = c.bgColor;
    c.ctx.fillRect(0, 0, c.w, c.h);
    // Grid
    c.ctx.strokeStyle = c.gridColor;
    c.ctx.lineWidth = 1;
    for (let i = 0; i <= 4; i++) {
      const y = c.pad.top + (i / 4) * c.ph;
      c.ctx.beginPath();
      c.ctx.moveTo(c.pad.left, y);
      c.ctx.lineTo(c.w - c.pad.right, y);
      c.ctx.stroke();
    }
    // Candles & volumes
    for (let i = 0; i < c.sorted.length; i++) {
      const d = c.sorted[i];
      const x = c.xPos(i);
      const isUp = d.close >= d.open;
      const color = isUp ? c.upColor : c.downColor;
      const vx = x - c.halfCandle * 0.6;
      const vw = Math.max(c.candleW * 0.6, 1);
      const vh = c.yVol(0) - c.yVol(d.volume);
      c.ctx.fillStyle = isUp ? "rgba(76,175,80,0.15)" : "rgba(244,67,54,0.15)";
      c.ctx.fillRect(vx, c.yVol(d.volume), vw, vh);
      c.ctx.strokeStyle = color;
      c.ctx.lineWidth = 1;
      c.ctx.beginPath();
      c.ctx.moveTo(x, c.yPrice(d.high));
      c.ctx.lineTo(x, c.yPrice(d.low));
      c.ctx.stroke();
      const bodyTop = c.yPrice(Math.max(d.open, d.close));
      const bodyBot = c.yPrice(Math.min(d.open, d.close));
      const bodyH = Math.max(bodyBot - bodyTop, 1);
      c.ctx.fillStyle = color;
      c.ctx.fillRect(x - c.halfCandle, bodyTop, Math.max(c.candleW, 1), bodyH);
    }
    // X labels
    c.ctx.fillStyle = c.textColor;
    c.ctx.font = '10px "Microsoft JhengHei"';
    c.ctx.textAlign = "center";
    c.ctx.textBaseline = "top";
    const labelStep = Math.max(1, Math.floor(c.sorted.length / 8));
    for (let i = 0; i < c.sorted.length; i += labelStep) {
      c.ctx.fillText(c.sorted[i].time_key.slice(5), c.xPos(i), c.h - c.pad.bottom + 16);
    }
    // Y price (left)
    c.ctx.fillStyle = c.textColor;
    c.ctx.textAlign = "right";
    c.ctx.textBaseline = "middle";
    for (let i = 0; i <= 4; i++) {
      const v = c.minP + c.pRange * (1 - i / 4);
      c.ctx.fillText(v.toFixed(v >= 100 ? 1 : 2), c.pad.left - 6, c.pad.top + (i / 4) * c.ph);
    }
    c.ctx.fillText("股價", c.pad.left - 6, c.pad.top - 10);
    // Y volume (right)
    c.ctx.fillStyle = c.textColor;
    c.ctx.textAlign = "left";
    for (let i = 0; i <= 3; i++) {
      const v = c.maxVol * (1 - i / 3);
      const label = v >= 1e8 ? (v / 1e8).toFixed(1) + "億" : v >= 10000 ? (v / 10000).toFixed(0) + "萬" : v.toFixed(0);
      c.ctx.fillText(label, c.w - c.pad.right + 6, c.pad.top + (i / 3) * c.ph);
    }
    c.ctx.fillText("成交量", c.w - c.pad.right + 6, c.pad.top - 10);

    // 起始日 vertical marker
    if (c.startDate) {
      const si = c.sorted.findIndex((r) => r.time_key >= c.startDate);
      if (si > 0 && si < c.sorted.length) {
        const sx = c.xPos(si);
        c.ctx.beginPath();
        c.ctx.strokeStyle = c.startColor;
        c.ctx.lineWidth = 1.2;
        c.ctx.setLineDash([4, 3]);
        c.ctx.moveTo(sx, c.pad.top);
        c.ctx.lineTo(sx, c.pad.top + c.ph);
        c.ctx.stroke();
        c.ctx.setLineDash([]);
        c.ctx.fillStyle = c.startColor;
        c.ctx.font = 'bold 11px "Microsoft JhengHei"';
        c.ctx.textAlign = "left";
        c.ctx.textBaseline = "top";
        c.ctx.fillText("起始日 " + c.sorted[si].time_key, sx + 4, c.pad.top + 2);
      }
    }

    // Required price line
    if (c.requiredPrice > 0) {
      const rpY = c.yPrice(c.requiredPrice);
      if (rpY >= c.pad.top && rpY <= c.pad.top + c.ph) {
        c.ctx.beginPath();
        c.ctx.strokeStyle = c.targetColor;
        c.ctx.lineWidth = 1.6;
        c.ctx.setLineDash([6, 4]);
        c.ctx.moveTo(c.pad.left, rpY);
        c.ctx.lineTo(c.w - c.pad.right, rpY);
        c.ctx.stroke();
        c.ctx.setLineDash([]);
        c.ctx.fillStyle = c.targetColor;
        c.ctx.font = 'bold 11px "Microsoft JhengHei"';
        c.ctx.textAlign = "right";
        c.ctx.textBaseline = "bottom";
        c.ctx.fillText("所需股價 " + c.requiredPrice.toFixed(3), c.w - c.pad.right - 4, rpY - 3);
      }
    }
  }

  function drawTooltip(idx) {
    const c = _chartCache;
    if (!c || idx < 0 || idx >= c.sorted.length) return;
    const d = c.sorted[idx];
    const cx = c.xPos(idx);
    const isUp = d.close >= d.open;
    c.ctx.beginPath();
    c.ctx.strokeStyle = c.isDark ? "rgba(255,255,255,0.18)" : "rgba(0,0,0,0.18)";
    c.ctx.lineWidth = 1;
    c.ctx.setLineDash([3, 3]);
    c.ctx.moveTo(cx, c.pad.top);
    c.ctx.lineTo(cx, c.pad.top + c.ph);
    c.ctx.stroke();
    c.ctx.setLineDash([]);

    const tw = 182, th = 104;
    const isRightSide = cx > c.w / 2 + 20;
    const tx = Math.min(Math.max(isRightSide ? cx - tw - 10 : cx + 10, 4), c.w - tw - 4);
    const ty = c.pad.top + 8;
    c.ctx.fillStyle = c.isDark ? "rgba(20,20,48,0.96)" : "rgba(0,0,0,0.86)";
    c.ctx.beginPath();
    if (c.ctx.roundRect) c.ctx.roundRect(tx, ty, tw, th, 4);
    else c.ctx.rect(tx, ty, tw, th);
    c.ctx.fill();

    c.ctx.fillStyle = "#fff";
    c.ctx.font = 'bold 11px "Microsoft JhengHei"';
    c.ctx.textAlign = "left";
    c.ctx.textBaseline = "top";
    c.ctx.fillText(d.time_key, tx + 8, ty + 6);
    c.ctx.font = '11px "Microsoft JhengHei"';
    c.ctx.fillStyle = isUp ? "#81c784" : "#e57373";
    c.ctx.fillText("開 " + d.open.toFixed(3) + "   收 " + d.close.toFixed(3), tx + 8, ty + 23);
    c.ctx.fillStyle = "#ddd";
    c.ctx.fillText("高 " + d.high.toFixed(3) + "   低 " + d.low.toFixed(3), tx + 8, ty + 39);
    c.ctx.fillText("量 " + fmtCompact(d.volume, 1), tx + 8, ty + 55);
    c.ctx.fillText("額 " + fmtCompact(d.turnover || d.amount, 1) + " HKD", tx + 8, ty + 71);
    c.ctx.fillStyle = "#ffcc80";
    c.ctx.fillText("升跌 " + (isNum(d.change_rate) ? (d.change_rate >= 0 ? "+" : "") + d.change_rate.toFixed(2) + "%" : "—"), tx + 8, ty + 87);

    // Highlight candle
    c.ctx.strokeStyle = "rgba(255,255,255,0.55)";
    c.ctx.lineWidth = 1;
    const topY = c.yPrice(Math.max(d.open, d.close, d.high));
    const botY = c.yPrice(Math.min(d.open, d.close, d.low));
    c.ctx.strokeRect(cx - c.halfCandle - 1, topY - 1, Math.max(c.candleW + 2, 3), botY - topY + 2);
  }

  drawBase();

  canvas.onmousemove = function (e) {
    const c = _chartCache;
    if (!c) return;
    const r = canvas.getBoundingClientRect();
    const mx = e.clientX - r.left;
    const idx = Math.round(((mx - c.pad.left) / c.pw) * (c.sorted.length - 1));
    drawBase();
    if (idx < 0 || idx >= c.sorted.length) return;
    drawTooltip(idx);
  };
  canvas.onmouseleave = function () {
    if (_chartCache) drawBase();
  };
}
