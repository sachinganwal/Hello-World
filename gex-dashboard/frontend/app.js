const SVGNS = "http://www.w3.org/2000/svg";

function el(tag, attrs = {}) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
}

function fmtCompact(n) {
  if (n === null || n === undefined || Number.isNaN(n)) return "–";
  const abs = Math.abs(n);
  if (abs >= 1e7) return (n / 1e7).toFixed(2) + "Cr";
  if (abs >= 1e5) return (n / 1e5).toFixed(2) + "L";
  if (abs >= 1e3) return (n / 1e3).toFixed(1) + "K";
  return n.toFixed(0);
}

function fmtPrice(n) {
  if (n === null || n === undefined) return "–";
  return n.toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

function fmtTime(ts) {
  if (!ts) return "–";
  return new Date(ts * 1000).toLocaleTimeString("en-IN", { hour12: false });
}

// ---------- state ----------
let lastGoodFetch = 0;
const POLL_MS = 4000;

// ---------- rendering: signal + tiles ----------
function renderSignal(d) {
  const badge = document.getElementById("signal-badge");
  const label = document.getElementById("signal-label");
  const expl = document.getElementById("signal-explanation");
  const side = document.getElementById("signal-side");

  if (!d.ready) {
    label.textContent = "Waiting for data…";
    expl.textContent = "The dashboard needs a few poll ticks to compute the gamma flow signal.";
    badge.className = "badge unclear";
    badge.textContent = "–";
    side.textContent = "";
    return;
  }

  const sig = d.signal;
  badge.className = "badge " + sig.bias;
  badge.textContent = sig.bias.toUpperCase();
  label.textContent = sig.label;
  expl.textContent = sig.explanation;
  side.innerHTML = `confidence: <strong>${sig.confidence}</strong><br/>regime: ${sig.regime.replace("_", " ")}`;
}

function renderTiles(d) {
  const spotEl = document.getElementById("tile-spot");
  const netEl = document.getElementById("tile-netgex");
  const flipEl = document.getElementById("tile-flip");
  const regimeEl = document.getElementById("tile-regime");
  const atmEl = document.getElementById("tile-atm");

  if (!d.ready) return;

  spotEl.textContent = fmtPrice(d.spot);

  netEl.textContent = fmtCompact(d.net_gex);
  netEl.className = "v " + (d.net_gex >= 0 ? "up" : "down");

  if (d.gamma_flip) {
    const dist = d.spot - d.gamma_flip;
    flipEl.textContent = fmtPrice(d.gamma_flip) + (dist >= 0 ? " (+" : " (") + dist.toFixed(0) + ")";
  } else {
    flipEl.textContent = "n/a";
  }

  regimeEl.textContent = d.signal.regime === "positive_gamma" ? "Positive γ" : "Negative γ";
  regimeEl.className = "v " + (d.signal.regime === "positive_gamma" ? "up" : "down");

  atmEl.textContent = fmtPrice(d.atm_strike);

  document.getElementById("expiry").textContent = d.expiry;
  document.getElementById("updated").textContent = fmtTime(d.ts);
}

// ---------- chart: GEX by strike (diverging bar) ----------
function renderStrikeChart(strikes, spot, gammaFlip, atmStrike) {
  const svg = document.getElementById("chart-strikes");
  svg.innerHTML = "";
  if (!strikes.length) return;

  const W = 1100, H = 320;
  const marginL = 60, marginR = 20, marginT = 10, marginB = 26;
  const plotW = W - marginL - marginR;
  const plotH = H - marginT - marginB;
  const midY = marginT + plotH / 2;

  const maxMag = Math.max(1, ...strikes.map((s) => Math.max(s.call_gex, s.put_gex)));
  const scaleY = (plotH / 2 - 6) / maxMag;

  const xs = strikes.map((s) => s.strike);
  const minK = Math.min(...xs), maxK = Math.max(...xs);
  const scaleX = (k) => marginL + ((k - minK) / (maxK - minK || 1)) * plotW;
  const barW = Math.max(2, (plotW / strikes.length) * 0.7);

  // gridline + zero baseline
  svg.appendChild(el("line", { class: "baseline", x1: marginL, x2: W - marginR, y1: midY, y2: midY }));

  // x-axis strike labels (sparse)
  const labelEvery = Math.max(1, Math.ceil(strikes.length / 14));
  strikes.forEach((s, i) => {
    if (i % labelEvery !== 0) return;
    const t = el("text", { x: scaleX(s.strike), y: H - 6, "text-anchor": "middle" });
    t.textContent = s.strike.toFixed(0);
    svg.appendChild(t);
  });

  const tooltip = document.getElementById("tooltip-strikes");
  const wrap = svg.closest(".chart-wrap");

  strikes.forEach((s) => {
    const x = scaleX(s.strike) - barW / 2;
    const callH = s.call_gex * scaleY;
    const putH = s.put_gex * scaleY;

    const cRect = el("rect", {
      x, y: midY - callH, width: barW, height: Math.max(callH, 0.6),
      fill: "var(--series-call)", rx: 2,
    });
    const pRect = el("rect", {
      x, y: midY, width: barW, height: Math.max(putH, 0.6),
      fill: "var(--series-put)", rx: 2,
    });

    const showTip = (evt) => {
      const r = wrap.getBoundingClientRect();
      tooltip.style.display = "block";
      tooltip.style.left = evt.clientX - r.left + 12 + "px";
      tooltip.style.top = evt.clientY - r.top - 10 + "px";
      tooltip.innerHTML = `<strong>${s.strike.toFixed(0)}</strong><br/>` +
        `Call GEX: ${fmtCompact(s.call_gex)} (OI ${fmtCompact(s.call_oi)})<br/>` +
        `Put GEX: ${fmtCompact(s.put_gex)} (OI ${fmtCompact(s.put_oi)})<br/>` +
        `Net: ${fmtCompact(s.net_gex)}`;
    };
    const hideTip = () => { tooltip.style.display = "none"; };
    [cRect, pRect].forEach((r) => {
      r.addEventListener("mousemove", showTip);
      r.addEventListener("mouseleave", hideTip);
    });

    svg.appendChild(cRect);
    svg.appendChild(pRect);
  });

  // spot marker
  if (spot >= minK && spot <= maxK) {
    const x = scaleX(spot);
    svg.appendChild(el("line", { x1: x, x2: x, y1: marginT, y2: H - marginB, class: "tooltip-line", stroke: "var(--series-spot)" }));
    const t = el("text", { x, y: marginT + 10, "text-anchor": "middle", fill: "var(--series-spot)", "font-weight": 600 });
    t.textContent = "spot";
    svg.appendChild(t);
  }

  // gamma flip marker
  if (gammaFlip && gammaFlip >= minK && gammaFlip <= maxK) {
    const x = scaleX(gammaFlip);
    svg.appendChild(el("line", { x1: x, x2: x, y1: marginT, y2: H - marginB, class: "tooltip-line", stroke: "var(--text-muted)" }));
    const t = el("text", { x, y: marginT + 22, "text-anchor": "middle", fill: "var(--text-muted)", "font-weight": 600 });
    t.textContent = "flip";
    svg.appendChild(t);
  }
}

// ---------- generic line chart (single series) ----------
function renderLineChart(svgId, tooltipId, points, opts) {
  const svg = document.getElementById(svgId);
  svg.innerHTML = "";
  if (!points.length) return;

  const W = 1100, H = 200;
  const marginL = 60, marginR = 20, marginT = 14, marginB = 22;
  const plotW = W - marginL - marginR;
  const plotH = H - marginT - marginB;

  const xs = points.map((p) => p.ts);
  const ys = points.map((p) => p.y);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const zeroFloor = opts.zeroBaseline !== false;
  const minY = zeroFloor ? Math.min(...ys, 0) : Math.min(...ys);
  const maxY = zeroFloor ? Math.max(...ys, 0) : Math.max(...ys);
  const padY = (maxY - minY) * 0.1 || 1;

  const scaleX = (x) => marginL + ((x - minX) / (maxX - minX || 1)) * plotW;
  const scaleY = (y) => marginT + plotH - ((y - (minY - padY)) / ((maxY + padY) - (minY - padY) || 1)) * plotH;

  // gridlines (4)
  for (let i = 0; i <= 3; i++) {
    const gy = marginT + (plotH / 3) * i;
    svg.appendChild(el("line", { class: "gridline", x1: marginL, x2: W - marginR, y1: gy, y2: gy }));
  }

  // zero baseline if zero is within range
  if (minY - padY < 0 && maxY + padY > 0) {
    const zy = scaleY(0);
    svg.appendChild(el("line", { class: "baseline", x1: marginL, x2: W - marginR, y1: zy, y2: zy }));
  }

  // y-axis labels
  [minY - padY, (minY + maxY) / 2, maxY + padY].forEach((v) => {
    const t = el("text", { x: marginL - 8, y: scaleY(v) + 3, "text-anchor": "end" });
    t.textContent = opts.fmtY(v);
    svg.appendChild(t);
  });

  // optional reference line (e.g. gamma flip on spot chart)
  if (opts.refLine != null) {
    const ry = scaleY(opts.refLine);
    const line = el("line", { x1: marginL, x2: W - marginR, y1: ry, y2: ry, stroke: "var(--text-muted)", "stroke-width": 1, "stroke-dasharray": "4 3" });
    svg.appendChild(line);
    const t = el("text", { x: W - marginR, y: ry - 4, "text-anchor": "end" });
    t.textContent = opts.refLabel || "";
    svg.appendChild(t);
  }

  const path = points.map((p, i) => `${i === 0 ? "M" : "L"} ${scaleX(p.ts).toFixed(1)} ${scaleY(p.y).toFixed(1)}`).join(" ");
  svg.appendChild(el("path", { d: path, fill: "none", stroke: opts.color, "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round" }));

  // hover crosshair
  const tooltip = document.getElementById(tooltipId);
  const wrap = svg.closest(".chart-wrap");
  const hitRect = el("rect", { x: marginL, y: marginT, width: plotW, height: plotH, fill: "transparent" });
  const crosshair = el("line", { class: "tooltip-line", y1: marginT, y2: H - marginB, style: "display:none" });
  svg.appendChild(crosshair);
  svg.appendChild(hitRect);

  hitRect.addEventListener("mousemove", (evt) => {
    const r = svg.getBoundingClientRect();
    const scaleFactor = W / r.width;
    const mx = (evt.clientX - r.left) * scaleFactor;
    const frac = Math.min(Math.max((mx - marginL) / plotW, 0), 1);
    const targetX = minX + frac * (maxX - minX);
    let nearest = points[0], nd = Infinity;
    for (const p of points) {
      const dd = Math.abs(p.ts - targetX);
      if (dd < nd) { nd = dd; nearest = p; }
    }
    const px = scaleX(nearest.ts);
    crosshair.setAttribute("x1", px);
    crosshair.setAttribute("x2", px);
    crosshair.style.display = "block";

    const wrapR = wrap.getBoundingClientRect();
    tooltip.style.display = "block";
    tooltip.style.left = evt.clientX - wrapR.left + 12 + "px";
    tooltip.style.top = evt.clientY - wrapR.top - 10 + "px";
    tooltip.innerHTML = `<strong>${fmtTime(nearest.ts)}</strong><br/>${opts.tooltipLabel}: ${opts.fmtY(nearest.y)}`;
  });
  hitRect.addEventListener("mouseleave", () => {
    tooltip.style.display = "none";
    crosshair.style.display = "none";
  });
}

// ---------- table ----------
function renderTable(strikes, atmStrike) {
  const tbody = document.querySelector("#strike-table tbody");
  tbody.innerHTML = "";
  strikes.forEach((s) => {
    const tr = document.createElement("tr");
    if (s.strike === atmStrike) tr.className = "atm";
    tr.innerHTML = `
      <td>${s.strike.toFixed(0)}</td>
      <td>${fmtCompact(s.call_oi)}</td>
      <td>${s.call_gamma.toFixed(4)}</td>
      <td>${fmtCompact(s.call_gex)}</td>
      <td>${fmtCompact(s.put_gex)}</td>
      <td>${s.put_gamma.toFixed(4)}</td>
      <td>${fmtCompact(s.put_oi)}</td>
      <td>${fmtCompact(s.net_gex)}</td>
    `;
    tbody.appendChild(tr);
  });
}

// ---------- polling ----------
async function tick() {
  try {
    const [latestRes, histRes] = await Promise.all([
      fetch("/api/gex/latest"),
      fetch("/api/gex/history?limit=500"),
    ]);
    const latest = await latestRes.json();
    const hist = await histRes.json();

    document.getElementById("conn-dot").className = "live";
    document.getElementById("conn-text").textContent = "live";
    lastGoodFetch = Date.now();

    renderSignal(latest);
    renderTiles(latest);

    if (latest.ready) {
      renderStrikeChart(latest.strikes, latest.spot, latest.gamma_flip, latest.atm_strike);
      renderTable(latest.strikes, latest.atm_strike);
    }

    if (hist.points && hist.points.length) {
      renderLineChart(
        "chart-netgex", "tooltip-netgex",
        hist.points.map((p) => ({ ts: p.ts, y: p.net_gex })),
        { color: "var(--series-call)", fmtY: fmtCompact, tooltipLabel: "Net GEX" }
      );
      const flip = hist.points[hist.points.length - 1].gamma_flip;
      renderLineChart(
        "chart-spot", "tooltip-spot",
        hist.points.map((p) => ({ ts: p.ts, y: p.spot })),
        { color: "var(--series-spot)", fmtY: fmtPrice, tooltipLabel: "Spot", refLine: flip, refLabel: flip ? "gamma flip " + flip.toFixed(0) : "", zeroBaseline: false }
      );
    }
  } catch (e) {
    document.getElementById("conn-dot").className = "down";
    document.getElementById("conn-text").textContent = "disconnected";
    console.error(e);
  }
}

async function checkMock() {
  try {
    const res = await fetch("/api/health");
    const h = await res.json();
    document.getElementById("mock-banner").style.display = h.use_mock_data ? "block" : "none";
  } catch (e) { /* ignore */ }
}

checkMock();
tick();
setInterval(tick, POLL_MS);
