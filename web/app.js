/* সংবাদচিত্র: ফ্রন্টএন্ড।
 * সব অবস্থা (সার্চ, ফিল্টার, ট্যাব) URL এর # অংশে থাকে, তাই লিংক শেয়ার করলে হুবহু একই দৃশ্য খোলে। */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const BN_DIG = "০১২৩৪৫৬৭৮৯";
const bn = (x) => String(x ?? "").replace(/[0-9]/g, (d) => BN_DIG[d]);
const num = (n, d = 0) => bn(Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: 0 }));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const MONTHS = ["জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট", "সেপ্টেম্বর", "অক্টোবর", "নভেম্বর", "ডিসেম্বর"];
const MSHORT = ["জানু", "ফেব্রু", "মার্চ", "এপ্রি", "মে", "জুন", "জুলা", "আগ", "সেপ্টে", "অক্টো", "নভে", "ডিসে"];
const PALETTE = ["#2563eb", "#dc2626", "#059669", "#d97706", "#7c3aed", "#0891b2", "#db2777", "#4b5563"];
const LABELS = {
  lang: { bn: "বাংলা", en: "ইংরেজি" },
  sentiment: { positive: "ইতিবাচক", negative: "নেতিবাচক", neutral: "নিরপেক্ষ" },
  content_type: { news: "খবর", opinion: "মতামত", editorial: "সম্পাদকীয়", interview: "সাক্ষাৎকার" },
  source_type: { print_online: "জাতীয় দৈনিক", online: "অনলাইন পোর্টাল", tv: "টিভি", agency: "সংবাদ সংস্থা", international: "আন্তর্জাতিক", regional: "আঞ্চলিক" },
  etype: { person: "ব্যক্তি", party: "দল", org: "প্রতিষ্ঠান", district: "জেলা", theme: "ইস্যু", seat: "সংসদীয় আসন" },
};

function fmtDate(iso, withTime = false) {
  if (!iso) return "";
  const d = iso.slice(0, 10).split("-");
  let s = `${bn(+d[2])} ${MONTHS[+d[1] - 1]} ${bn(d[0])}`;
  if (withTime && iso.length > 11) s += `, ${bn(iso.slice(11, 16))}`;
  return s;
}
function fmtBucket(iso, interval) {
  const [y, m, d] = iso.split("-");
  if (interval === "year") return bn(y);
  if (interval === "month") return `${MSHORT[+m - 1]} ${bn(y)}`;
  return `${bn(+d)} ${MSHORT[+m - 1]} ${bn(y.slice(2))}`;
}
const sentColor = (s) => (s == null ? "var(--neu)" : s > 0.15 ? "var(--pos)" : s < -0.15 ? "var(--neg)" : "var(--neu)");
const cssVar = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

// ------------------------------------------------------------------ অবস্থা
const DEFAULTS = {
  q: "", from: "", to: "", source: [], source_type: [], lang: "", content_type: [], sentiment: [], entity: [],
  division: "", title_only: false, expand: true, tab: "news", page: 1, sort: "relevance", group: true,
  terms: [], interval: "auto", metric: "share", events: true, etype: "person", eid: "", map_metric: "n",
  live: "",
};
const ARRAYS = ["source", "source_type", "content_type", "sentiment", "entity", "terms"];
const BOOLS = ["title_only", "expand", "group", "events"];
let S = structuredClone(DEFAULTS);
const names = {}; // entity id -> নাম (চিপে দেখানোর জন্য)
let STATS = null;

function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  S = structuredClone(DEFAULTS);
  for (const k of Object.keys(DEFAULTS)) {
    if (ARRAYS.includes(k)) S[k] = p.getAll(k);
    else if (BOOLS.includes(k)) { if (p.has(k)) S[k] = p.get(k) === "1"; }
    else if (k === "page") S[k] = Math.max(1, parseInt(p.get(k) || "1", 10));
    else if (p.has(k)) S[k] = p.get(k);
  }
}
function writeHash() {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(S)) {
    if (ARRAYS.includes(k)) v.forEach((x) => p.append(k, x));
    else if (BOOLS.includes(k)) { if (v !== DEFAULTS[k]) p.set(k, v ? "1" : "0"); }
    else if (v !== DEFAULTS[k] && v !== "") p.set(k, v);
  }
  const h = "#" + p.toString();
  if (location.hash !== h) history.replaceState(null, "", h);
}
function apiParams(extra = {}) {
  const p = new URLSearchParams();
  if (S.q) p.set("q", S.q);
  if (S.from) p.set("from", S.from);
  if (S.to) p.set("to", S.to);
  if (S.lang) p.set("lang", S.lang);
  if (S.division) p.set("division", S.division);
  if (S.live) p.set("live", S.live);
  if (S.title_only) p.set("title_only", "true");
  if (!S.expand) p.set("expand", "false");
  S.source.forEach((x) => p.append("source", x));
  S.source_type.forEach((x) => p.append("source_type", x));
  S.content_type.forEach((x) => p.append("content_type", x));
  S.sentiment.forEach((x) => p.append("sentiment", x));
  S.entity.forEach((x) => p.append("entity", x));
  for (const [k, v] of Object.entries(extra)) {
    if (Array.isArray(v)) { p.delete(k); v.forEach((x) => p.append(k, x)); }
    else if (v === null) p.delete(k);
    else p.set(k, v);
  }
  return p;
}
async function api(path, params) {
  const r = await fetch(`/api/${path}${params ? "?" + params : ""}`);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || `সার্ভারে সমস্যা (${r.status})`);
  return data;
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), 2600);
}
function highlight(text, marks) {
  if (!marks || !marks.length) return esc(text);
  let out = "", last = 0;
  for (const [a, b] of [...marks].sort((x, y) => x[0] - y[0])) {
    if (a < last) continue;
    out += esc(text.slice(last, a)) + "<mark>" + esc(text.slice(a, b)) + "</mark>";
    last = b;
  }
  return out + esc(text.slice(last));
}
function setLoading(el, on) { el && el.classList.toggle("loading", on); }
function showError(el, e) { el.innerHTML = `<div class="error">${esc(e.message || e)}</div>`; }

// ------------------------------------------------------------------ চার্ট
const charts = {};
function chart(id, cfg) {
  if (charts[id]) charts[id].destroy();
  const ctx = document.getElementById(id);
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.color = cssVar("--muted");
  Chart.defaults.borderColor = cssVar("--border");
  charts[id] = new Chart(ctx, cfg);
  return charts[id];
}
// গুরুত্বপূর্ণ ঘটনার উল্লম্ব রেখা
const eventLinesPlugin = {
  id: "eventLines",
  afterDatasetsDraw(c, _a, opts) {
    if (!opts || !opts.events || !opts.events.length) return;
    const { ctx, chartArea: area, scales: { x } } = c;
    ctx.save();
    ctx.font = `12px ${Chart.defaults.font.family}`;
    opts.events.forEach((ev) => {
      const px = x.getPixelForValue(ev.idx);
      if (px < area.left || px > area.right) return;
      ctx.strokeStyle = cssVar("--red");
      ctx.globalAlpha = 0.7;
      ctx.setLineDash([4, 4]);
      ctx.beginPath(); ctx.moveTo(px, area.top); ctx.lineTo(px, area.bottom); ctx.stroke();
      ctx.setLineDash([]);
      ctx.globalAlpha = 1;
      ctx.fillStyle = cssVar("--red");
      ctx.translate(px + 4, area.top + 4);
      ctx.rotate(Math.PI / 2);
      ctx.fillText(ev.text, 0, 0);
      ctx.rotate(-Math.PI / 2);
      ctx.translate(-(px + 4), -(area.top + 4));
    });
    ctx.restore();
  },
};
Chart.register(eventLinesPlugin);

// ------------------------------------------------------------------ ফিল্টার সাইডবার
function chipGroup(el, key, items, labelMap, multi = true) {
  el.innerHTML = "";
  const cur = multi ? S[key] : (S[key] ? [S[key]] : []);
  const ids = new Set(items.map((i) => i.id));
  cur.forEach((c) => { if (!ids.has(c)) items.push({ id: c, n: 0 }); });
  for (const it of items) {
    const b = document.createElement("button");
    b.className = "fchip" + (cur.includes(it.id) ? " on" : "");
    b.innerHTML = `${esc(labelMap[it.id] || it.id)}<span class="n">${num(it.n)}</span>`;
    b.onclick = () => {
      if (multi) S[key] = cur.includes(it.id) ? S[key].filter((x) => x !== it.id) : [...S[key], it.id];
      else S[key] = cur.includes(it.id) ? "" : it.id;
      S.page = 1; go();
    };
    el.appendChild(b);
  }
}
function renderFacets(f) {
  chipGroup($("#f-lang"), "lang", f.lang, LABELS.lang, false);
  chipGroup($("#f-sentiment"), "sentiment", f.sentiment, LABELS.sentiment);
  chipGroup($("#f-ctype"), "content_type", f.content_type, LABELS.content_type);
  const st = {};
  f.sources.forEach((s) => { st[s.type] = (st[s.type] || 0) + s.n; });
  chipGroup($("#f-stype"), "source_type", Object.entries(st).map(([id, n]) => ({ id, n })).sort((a, b) => b.n - a.n), LABELS.source_type);

  const sl = $("#f-sources");
  sl.innerHTML = "";
  const counts = Object.fromEntries(f.sources.map((s) => [s.id, s.n]));
  const all = (STATS?.sources || []).map((s) => ({ ...s, n: counts[s.id] || 0 })).sort((a, b) => b.n - a.n || a.name_bn.localeCompare(b.name_bn));
  for (const s of all) {
    const lab = document.createElement("label");
    lab.className = "check";
    lab.innerHTML = `<input type="checkbox" ${S.source.includes(s.id) ? "checked" : ""}> ${esc(s.name_bn)}<span class="n">${num(s.n)}</span>`;
    lab.querySelector("input").onchange = (e) => {
      S.source = e.target.checked ? [...S.source, s.id] : S.source.filter((x) => x !== s.id);
      S.page = 1; go();
    };
    sl.appendChild(lab);
  }

  const box = $("#f-entities");
  box.innerHTML = "";
  for (const t of ["person", "party", "theme", "district", "seat", "org"]) {
    const items = f[t] || [];
    items.forEach((e) => (names[e.id] = e.name_bn));
    if (!items.length) continue;
    const g = document.createElement("div");
    g.className = "fgroup";
    g.innerHTML = `<div class="ftitle">${LABELS.etype[t]}</div><div class="facet-list"></div>`;
    const list = g.querySelector(".facet-list");
    items.slice(0, t === "district" ? 12 : 10).forEach((e) => {
      const b = document.createElement("button");
      b.className = "facet-item" + (S.entity.includes(e.id) ? " on" : "");
      b.innerHTML = `<span>${esc(e.name_bn)}</span><span class="n">${num(e.n)}</span>`;
      b.onclick = () => toggleEntity(e.id, e.name_bn);
      list.appendChild(b);
    });
    box.appendChild(g);
  }
}
function toggleEntity(id, name) {
  if (name) names[id] = name;
  S.entity = S.entity.includes(id) ? S.entity.filter((x) => x !== id) : [...S.entity, id];
  S.page = 1; go();
}
function renderActiveFilters() {
  const el = $("#active-filters");
  el.innerHTML = "";
  const add = (label, onRemove) => {
    const c = document.createElement("span");
    c.className = "afchip";
    c.innerHTML = `${esc(label)} <button aria-label="মুছুন">×</button>`;
    c.querySelector("button").onclick = () => { onRemove(); S.page = 1; go(); };
    el.appendChild(c);
  };
  S.entity.forEach((id) => add(`${LABELS.etype[id.split(":")[0]] || ""}: ${names[id] || id.split(":")[1]}`, () => (S.entity = S.entity.filter((x) => x !== id))));
  S.source.forEach((id) => add(`সোর্স: ${(STATS?.sources.find((s) => s.id === id) || {}).name_bn || id}`, () => (S.source = S.source.filter((x) => x !== id))));
  S.source_type.forEach((id) => add(LABELS.source_type[id] || id, () => (S.source_type = S.source_type.filter((x) => x !== id))));
  S.sentiment.forEach((id) => add(LABELS.sentiment[id], () => (S.sentiment = S.sentiment.filter((x) => x !== id))));
  S.content_type.forEach((id) => add(LABELS.content_type[id], () => (S.content_type = S.content_type.filter((x) => x !== id))));
  if (S.lang) add(`ভাষা: ${LABELS.lang[S.lang]}`, () => (S.lang = ""));
  if (S.division) add(`বিভাগ: ${S.division}`, () => (S.division = ""));
  if (S.title_only) add("শুধু শিরোনাম", () => (S.title_only = false));
  if (S.live) add(`লাইভ সার্চ: ${liveNames[S.live] || "#" + bn(S.live)}`, () => (S.live = ""));
  const n = el.children.length;
  $("#filter-count").textContent = n ? `(${bn(n)})` : "";
}

// ------------------------------------------------------------------ খবর
async function loadNews() {
  const box = $("#results");
  setLoading(box, true);
  try {
    const r = await api("search", apiParams({ page: S.page, size: 20, sort: S.sort, group: S.group }));
    const ex = r.query.expanded || {};
    const exKeys = Object.keys(ex);
    $("#expanded-note").hidden = !exKeys.length;
    $("#expanded-note").innerHTML = exKeys.map((k) => `“${esc(k)}” খোঁজার সময় এই রূপগুলোও ধরা হয়েছে: ${ex[k].length} টি রূপ`).join("<br>");
    $("#news-summary").innerHTML = S.group
      ? `<b>${num(r.total)}</b> টি ঘটনা · <b>${num(r.total_articles)}</b> টি খবর <span class="small">(${bn(r.took_ms)} মি.সে.)</span>`
      : `<b>${num(r.total_articles)}</b> টি খবর <span class="small">(${bn(r.took_ms)} মি.সে.)</span>`;
    if (!r.items.length) { box.innerHTML = `<div class="empty">কোনো খবর পাওয়া যায়নি। অন্য শব্দ বা কম ফিল্টার দিয়ে চেষ্টা করুন।</div>`; $("#pager").innerHTML = ""; return; }
    box.innerHTML = "";
    r.items.forEach((it) => box.appendChild(resultCard(it)));
    renderPager(Math.ceil(r.total / r.size));
  } catch (e) { showError(box, e); $("#pager").innerHTML = ""; }
  finally { setLoading(box, false); }
}
function resultCard(it) {
  const d = document.createElement("article");
  d.className = "result";
  it.entities.forEach((e) => (names[e.id] = e.name_bn));
  const more = it.cluster_size > 1 ? `<button class="cluster-btn">আরও ${bn(it.cluster_size - 1)} টি সোর্সে ▾</button>` : "";
  d.innerHTML = `
    <h4><a data-open>${highlight(it.title, it.title_marks)}</a></h4>
    <div class="meta"><span class="src">${esc(it.source.name_bn)}</span><span>${fmtDate(it.published_at, true)}</span>
      <span class="badge ${it.sentiment_label}">${LABELS.sentiment[it.sentiment_label]}</span>
      ${it.content_type !== "news" ? `<span class="badge neutral">${LABELS.content_type[it.content_type]}</span>` : ""}
      ${it.is_demo ? `<span class="badge demo">নমুনা</span>` : ""}
      ${more}<a href="${esc(it.url)}" target="_blank" rel="noopener noreferrer">মূল খবর ↗</a></div>
    <p class="snip">${highlight(it.snippet.text, it.snippet.marks)}</p>
    <div class="echips">${it.entities.map((e) => `<button class="echip" data-type="${e.type}" data-id="${esc(e.id)}">${esc(e.name_bn)}</button>`).join("")}</div>`;
  d.querySelector("[data-open]").onclick = () => openArticle(it.id);
  d.querySelectorAll(".echip").forEach((b) => (b.onclick = () => toggleEntity(b.dataset.id, b.textContent)));
  const cb = d.querySelector(".cluster-btn");
  if (cb) cb.onclick = async () => {
    const ex = d.querySelector(".cluster-list");
    if (ex) { ex.remove(); return; }
    const a = await api(`articles/${it.id}`);
    const ul = document.createElement("ul");
    ul.className = "cluster-list";
    ul.innerHTML = a.cluster.map((c) => `<li><b>${esc(c.source_bn)}</b> · ${fmtDate(c.published_at, true)} · <a href="${esc(c.url)}" target="_blank" rel="noopener noreferrer">${esc(c.title)}</a></li>`).join("");
    d.appendChild(ul);
  };
  return d;
}
function renderPager(pages) {
  const el = $("#pager");
  el.innerHTML = "";
  if (pages <= 1) return;
  const mk = (label, p, dis = false, act = false) => {
    const b = document.createElement("button");
    b.textContent = label; b.disabled = dis;
    if (act) b.className = "active";
    b.onclick = () => { S.page = p; go(); window.scrollTo({ top: 0, behavior: "smooth" }); };
    el.appendChild(b);
  };
  mk("‹ আগের", S.page - 1, S.page <= 1);
  const lo = Math.max(1, S.page - 2), hi = Math.min(pages, S.page + 2);
  for (let p = lo; p <= hi; p++) mk(bn(p), p, false, p === S.page);
  mk("পরের ›", S.page + 1, S.page >= pages);
}
async function openArticle(id) {
  const m = $("#article-modal"), b = $("#article-body");
  b.innerHTML = `<div class="empty">লোড হচ্ছে…</div>`;
  m.showModal();
  try {
    const a = await api(`articles/${id}`, new URLSearchParams(S.q ? { q: S.q } : {}));
    const marks = a.body_marks || [];
    b.innerHTML = `
      <h2>${esc(a.title)}</h2>
      <div class="meta"><span class="src">${esc(a.source.name_bn)}</span><span>${fmtDate(a.published_at, true)}</span>
        ${a.author ? `<span>${esc(a.author)}</span>` : ""}
        <span class="badge ${a.sentiment_label}">${LABELS.sentiment[a.sentiment_label]} (${bn(a.sentiment.toFixed(2))})</span>
        <a href="${esc(a.url)}" target="_blank" rel="noopener noreferrer">মূল খবর ↗</a></div>
      <div class="echips" style="margin:8px 0 12px">${a.entities.map((e) => `<button class="echip" data-type="${e.type}" data-id="${esc(e.id)}">${esc(e.name_bn)}</button>`).join("")}</div>
      <div class="body">${highlight(a.body, marks)}</div>
      ${a.cluster.length ? `<h3 style="margin-top:16px">একই ঘটনা অন্য সোর্সে</h3><ul class="cluster-list">${a.cluster.map((c) => `<li><b>${esc(c.source_bn)}</b> · ${fmtDate(c.published_at, true)} · <a href="${esc(c.url)}" target="_blank" rel="noopener noreferrer">${esc(c.title)}</a></li>`).join("")}</ul>` : ""}
      <p class="muted small" style="margin-top:14px">কপিরাইটের কারণে পাবলিক সংস্করণে পূর্ণ লেখার বদলে শুধু অংশবিশেষ ও মূল লিংক দেখানো উচিত।</p>`;
    b.querySelectorAll(".echip").forEach((x) => (x.onclick = () => { m.close(); toggleEntity(x.dataset.id, x.textContent); }));
  } catch (e) { showError(b, e); }
}

// ------------------------------------------------------------------ ট্রেন্ড
function trendTerms() { return S.terms.length ? S.terms : (S.q ? [S.q] : []); }
function renderTermChips() {
  const box = $("#term-chips");
  box.innerHTML = "";
  trendTerms().forEach((t, i) => {
    const c = document.createElement("span");
    c.className = "tchip";
    c.style.background = PALETTE[i % PALETTE.length];
    c.innerHTML = `${esc(t)} <button aria-label="মুছুন">×</button>`;
    c.querySelector("button").onclick = () => { S.terms = trendTerms().filter((x, j) => j !== i); go(); };
    box.appendChild(c);
  });
}
async function loadTrends() {
  renderTermChips();
  const terms = trendTerms();
  const card = $("#trend-chart").closest(".card");
  if (!terms.length) {
    ["trend-chart", "trend-sent-chart"].forEach((k) => charts[k] && charts[k].destroy());
    $("#spikes").innerHTML = $("#trend-summary").innerHTML = `<div class="empty">উপরে কিওয়ার্ড লিখে Enter চাপুন। একাধিক কিওয়ার্ড দিয়ে তুলনা করা যায়।</div>`;
    return;
  }
  setLoading(card, true);
  try {
    // সার্চ বক্সের কোয়েরি যদি কিওয়ার্ড হিসেবেই ব্যবহার হয়, তাহলে আলাদা ফিল্টার হিসেবে পাঠানো হয় না
    const qAsFilter = S.terms.length ? S.q : "";
    const r = await api("trends", apiParams({ q: qAsFilter || null, term: terms, interval: S.interval, normalize: S.metric === "share" }));
    const labels = r.labels.map((l) => fmtBucket(l, r.interval));
    const useShare = S.metric === "share";
    const ds = r.series.map((s, i) => ({
      label: s.term, data: useShare ? s.share : s.counts, borderColor: PALETTE[i % PALETTE.length],
      backgroundColor: PALETTE[i % PALETTE.length] + "22", tension: 0.25, pointRadius: r.labels.length > 60 ? 0 : 2, borderWidth: 2, fill: r.series.length === 1,
    }));
    const evIdx = (S.events ? r.events : []).map((e) => {
      let idx = r.labels.findIndex((l) => l > e.date) - 1;
      if (idx < 0) idx = r.labels[r.labels.length - 1] <= e.date ? r.labels.length - 1 : 0;
      return { idx, text: e.title_bn };
    });
    chart("trend-chart", {
      type: "line", data: { labels, datasets: ds },
      options: {
        responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: { y: { beginAtZero: true, title: { display: true, text: useShare ? "মোট খবরের %" : "খবরের সংখ্যা" }, ticks: { callback: (v) => bn(v) } },
          x: { ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 12 } } },
        plugins: {
          eventLines: { events: evIdx },
          tooltip: { callbacks: { label: (c) => {
            const s = r.series[c.datasetIndex];
            return ` ${s.term}: ${bn(s.counts[c.dataIndex])} টি খবর (${bn(s.share[c.dataIndex].toFixed(2))}%)`;
          } } },
          legend: { position: "bottom" },
        },
        onClick: (_e, els) => {
          if (!els.length) return;
          const i = els[0].index, s = r.series[els[0].datasetIndex];
          drillToBucket(s.term, r.labels[i], r.interval);
        },
      },
    });
    chart("trend-sent-chart", {
      type: "line",
      data: { labels, datasets: r.series.map((s, i) => ({ label: s.term, data: s.sentiment, borderColor: PALETTE[i % PALETTE.length], spanGaps: true, pointRadius: 0, borderWidth: 2, tension: 0.3 })) },
      options: { responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: { y: { suggestedMin: -1, suggestedMax: 1, title: { display: true, text: "গড় সেন্টিমেন্ট (−১ থেকে +১)" }, ticks: { callback: (v) => bn(v) } },
          x: { ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 8 } } },
        plugins: { legend: { position: "bottom" } } },
    });
    $("#trend-summary").innerHTML = `<table class="data"><tr><th>কিওয়ার্ড</th><th class="num">মোট খবর</th><th class="num">সর্বোচ্চ</th></tr>${r.series.map((s, i) => {
      const mx = s.counts.indexOf(Math.max(...s.counts));
      return `<tr><td><span class="sdot" style="background:${PALETTE[i % PALETTE.length]}"></span>${esc(s.term)}${s.error ? ` <span class="error">${esc(s.error)}</span>` : ""}</td><td class="num">${num(s.total)}</td><td class="num">${s.total ? fmtBucket(r.labels[mx], r.interval) : "—"}</td></tr>`;
    }).join("")}</table><p class="muted small">সময়কাল: ${fmtDate(r.date_from)} থেকে ${fmtDate(r.date_to)}। চার্টে ক্লিক করলে ওই সময়ের খবর দেখা যাবে।</p>`;
    const sp = r.series.flatMap((s, i) => (s.spikes || []).map((x) => ({ ...x, term: s.term, color: PALETTE[i % PALETTE.length] })));
    sp.sort((a, b) => b.z - a.z);
    $("#spikes").innerHTML = sp.length ? sp.slice(0, 10).map((x) => `
      <div class="spike" style="border-color:${x.color}">
        <div class="spike-head">${esc(x.term)} · ${fmtBucket(x.bucket, r.interval)}: ${bn(x.count)} টি খবর <span class="muted small">(স্বাভাবিকের ${bn((x.z).toFixed(1))} গুণ বিচ্যুতি)</span></div>
        <ul>${x.headlines.map((h) => `<li><a href="#" data-aid="${h.id}">${esc(h.title)}</a> <span class="muted small">${esc(h.source)}${h.cluster_size > 1 ? `, ${bn(h.cluster_size)} সোর্সে` : ""}</span></li>`).join("")}</ul>
      </div>`).join("") : `<div class="empty">এই সময়ে অস্বাভাবিক বৃদ্ধি পাওয়া যায়নি।</div>`;
    $$("#spikes a[data-aid]").forEach((a) => (a.onclick = (e) => { e.preventDefault(); openArticle(+a.dataset.aid); }));
  } catch (e) { showError($("#spikes"), e); }
  finally { setLoading(card, false); }
}
function drillToBucket(term, start, interval) {
  const d = new Date(start + "T00:00:00Z");
  const e = new Date(d);
  if (interval === "week") e.setUTCDate(e.getUTCDate() + 6);
  else if (interval === "month") { e.setUTCMonth(e.getUTCMonth() + 1); e.setUTCDate(0); }
  else if (interval === "year") { e.setUTCMonth(11); e.setUTCDate(31); }
  S.q = S.terms.length && S.q ? `(${term}) (${S.q})` : term;
  S.terms = [];
  S.from = start; S.to = e.toISOString().slice(0, 10);
  S.tab = "news"; S.page = 1; S.sort = "relevance";
  syncInputs(); go();
}

// ------------------------------------------------------------------ ম্যাপ
let map, mapLayer;
async function loadMap() {
  if (!map) {
    map = L.map("map", { zoomSnap: 0.25, attributionControl: true }).setView([23.7, 90.3], 6.75);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 12, attribution: "© OpenStreetMap" }).addTo(map);
  }
  setTimeout(() => map.invalidateSize(), 50);
  const card = $("#district-table").closest(".card");
  setLoading(card, true);
  try {
    const r = await api("map", apiParams());
    const key = S.map_metric;
    const max = Math.max(1, ...r.districts.map((d) => d[key]));
    if (mapLayer) mapLayer.remove();
    mapLayer = L.layerGroup().addTo(map);
    const accent = cssVar("--red");
    r.districts.forEach((d) => {
      names[d.id] = d.name_bn;
      if (!d.lat) return;
      const v = d[key];
      const radius = v ? 5 + 26 * Math.sqrt(v / max) : 3;
      L.circleMarker([d.lat, d.lon], { radius, color: accent, weight: 1, fillColor: accent, fillOpacity: v ? 0.25 + 0.5 * (v / max) : 0.08 })
        .bindTooltip(`<div class="map-tip"><b>${esc(d.name_bn)}</b><br>${bn(d.n)} টি খবর<br>জেলার মোট খবরের ${bn(d.share.toFixed(1))}%</div>`)
        .on("click", () => { if (!S.entity.includes(d.id)) toggleEntity(d.id, d.name_bn); S.tab = "news"; go(); })
        .addTo(mapLayer);
    });
    const dmax = Math.max(1, ...r.divisions.map((x) => x.n));
    $("#div-bars").innerHTML = r.divisions.map((x) => `<div class="bar-row"><span>${esc(x.name_bn)}</span><div class="bar-track"><div class="bar" style="width:${(100 * x.n) / dmax}%"></div></div><span class="num">${num(x.n)}</span></div>`).join("");
    const rows = [...r.districts].sort((a, b) => b[key] - a[key]);
    $("#district-table").innerHTML = `<table class="data"><tr><th>#</th><th>জেলা</th><th class="num">খবর</th><th class="num">%</th></tr>${rows.map((d, i) => `<tr class="click" data-id="${d.id}"><td>${bn(i + 1)}</td><td>${esc(d.name_bn)}</td><td class="num">${num(d.n)}</td><td class="num">${bn(d.share.toFixed(1))}</td></tr>`).join("")}</table>`;
    $$("#district-table tr[data-id]").forEach((tr) => (tr.onclick = () => { toggleEntity(tr.dataset.id); S.tab = "news"; go(); }));
  } catch (e) { showError($("#district-table"), e); }
  finally { setLoading(card, false); }
}

// ------------------------------------------------------------------ ব্যক্তি ও দল
async function loadEntities() {
  $$("#etype button").forEach((b) => b.classList.toggle("active", b.dataset.v === S.etype));
  const box = $("#entity-list");
  setLoading(box, true);
  try {
    const list = await api("entities", apiParams({ type: S.etype, name: $("#ename").value.trim(), limit: 200 }));
    box.innerHTML = list.length ? "" : `<div class="empty">কিছু পাওয়া যায়নি</div>`;
    list.forEach((e) => {
      names[e.id] = e.name_bn;
      const row = document.createElement("div");
      row.className = "ent-row" + (S.eid === e.id ? " on" : "");
      row.innerHTML = `<span><span class="sdot" style="background:${sentColor(e.avg_sentiment)}"></span>${esc(e.name_bn)}${e.meta && e.meta.demo ? ' <span class="badge demo">নমুনা</span>' : ""}</span><span class="n">${num(e.n)} খবর</span>`;
      row.onclick = () => { S.eid = e.id; writeHash(); $$(".ent-row", box).forEach((x) => x.classList.remove("on")); row.classList.add("on"); loadProfile(); };
      box.appendChild(row);
    });
  } catch (e) { showError(box, e); }
  finally { setLoading(box, false); }
  if (S.eid) loadProfile();
}
async function loadProfile() {
  const el = $("#entity-profile");
  setLoading(el, true);
  try {
    const p = await api(`entities/${encodeURIComponent(S.eid)}`, apiParams());
    const e = p.entity;
    names[e.id] = e.name_bn;
    const sd = p.sentiment || {};
    const tot = (sd.positive || 0) + (sd.negative || 0) + (sd.neutral || 0) || 1;
    const meta = e.meta || {};
    const partyName = meta.party ? (names[`party:${meta.party}`] || meta.party) : "";
    el.innerHTML = `
      <div class="profile-head">
        <div><div class="muted small">${LABELS.etype[e.type]}${meta.division_bn ? ` · ${esc(meta.division_bn)} বিভাগ` : ""}${partyName ? ` · ${esc(partyName)}` : ""}</div>
          <h2>${esc(e.name_bn)}</h2><div class="muted small">${esc(e.name_en)}</div></div>
        <div class="toolbar-right"><button class="btn small" id="p-filter">${S.entity.includes(e.id) ? "ফিল্টার থেকে সরান" : "ফিল্টারে যোগ করুন"}</button>
          <button class="btn small" id="p-trend">ট্রেন্ডে তুলনা</button></div>
      </div>
      <div class="kpis">
        <div class="kpi"><b>${num(p.total)}</b><span>মোট খবর</span></div>
        <div class="kpi"><b style="color:var(--pos)">${bn(Math.round((100 * (sd.positive || 0)) / tot))}%</b><span>ইতিবাচক</span></div>
        <div class="kpi"><b style="color:var(--neg)">${bn(Math.round((100 * (sd.negative || 0)) / tot))}%</b><span>নেতিবাচক</span></div>
        <div class="kpi"><b>${num(p.quotes.length)}${p.quotes.length >= 30 ? "+" : ""}</b><span>উক্তি</span></div>
      </div>
      <div class="chart-box"><canvas id="profile-chart"></canvas></div>
      <div class="grid2" style="margin-top:14px">
        <div><h3>সংশ্লিষ্ট</h3><div id="p-related"></div></div>
        <div><h3>কোন মিডিয়ায় কতটা</h3><div id="p-sources"></div></div>
      </div>
      ${p.quotes.length ? `<h3 style="margin-top:14px">উক্তি</h3><div>${p.quotes.slice(0, 10).map((q) => `<div class="quote">${esc(q.text)}<small>${esc(q.source)} · ${fmtDate(q.published_at)} · <a href="#" data-aid="${q.article_id}">খবর</a></small></div>`).join("")}</div>` : ""}
      <h3 style="margin-top:14px">সাম্প্রতিক খবর</h3><div id="p-recent"></div>`;
    $("#p-filter").onclick = () => toggleEntity(e.id, e.name_bn);
    $("#p-trend").onclick = () => { const nm = e.name_bn.replace(/\s*\(নমুনা\)$/, ""); S.terms = [...new Set([...S.terms, `"${nm}"`])]; S.tab = "trends"; go(); };
    const tl = p.timeline;
    chart("profile-chart", {
      data: { labels: tl.labels.map((l) => fmtBucket(l, tl.interval)), datasets: [
        { type: "bar", label: "খবরের সংখ্যা", data: tl.counts, backgroundColor: cssVar("--accent") + "99", yAxisID: "y" },
        { type: "line", label: "গড় সেন্টিমেন্ট", data: tl.sentiment, borderColor: cssVar("--red"), pointRadius: 0, borderWidth: 2, spanGaps: true, tension: 0.3, yAxisID: "y1" },
      ] },
      options: { responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: { y: { beginAtZero: true, ticks: { callback: (v) => bn(v) } }, y1: { position: "right", min: -1, max: 1, grid: { drawOnChartArea: false }, ticks: { callback: (v) => bn(v) } },
          x: { ticks: { maxRotation: 0, autoSkip: true, maxTicksLimit: 10 } } },
        plugins: { legend: { position: "bottom" } } },
    });
    const rel = p.related || {};
    $("#p-related").innerHTML = ["person", "party", "theme", "district", "seat", "org"].filter((t) => rel[t] && rel[t].length).map((t) =>
      `<div class="cooc-group"><h4>${LABELS.etype[t]}</h4><div class="echips">${rel[t].slice(0, 8).map((x) => { names[x.id] = x.name_bn; return `<button class="echip" data-type="${t}" data-id="${esc(x.id)}">${esc(x.name_bn)} · ${bn(x.n)}</button>`; }).join("")}</div></div>`).join("");
    $$("#p-related .echip").forEach((b) => (b.onclick = () => { S.eid = b.dataset.id; S.etype = b.dataset.type; go(); }));
    const smax = Math.max(1, ...p.sources.map((s) => s.n));
    $("#p-sources").innerHTML = p.sources.slice(0, 10).map((s) => `<div class="bar-row"><span>${esc(s.name_bn)}</span><div class="bar-track"><div class="bar" style="width:${(100 * s.n) / smax}%;background:${sentColor(s.avg_sentiment)}"></div></div><span class="num">${num(s.n)}</span></div>`).join("") + `<p class="muted small">বারের রং: গড় সেন্টিমেন্ট (সবুজ ইতিবাচক, লাল নেতিবাচক)</p>`;
    const rec = $("#p-recent");
    p.recent.forEach((it) => rec.appendChild(resultCard(it)));
    $$("#entity-profile a[data-aid]").forEach((a) => (a.onclick = (ev) => { ev.preventDefault(); openArticle(+a.dataset.aid); }));
  } catch (e) { showError(el, e); }
  finally { setLoading(el, false); }
}

// ------------------------------------------------------------------ মিডিয়া তুলনা
async function loadMedia() {
  const box = $("#media-table");
  setLoading(box, true);
  try {
    const r = await api("sources/compare", apiParams());
    const rows = r.sources.filter((s) => s.total > 0);
    const hasQ = !!S.q || S.entity.length > 0;
    const top = rows.slice(0, 25);
    chart("media-chart", {
      type: "bar",
      data: { labels: top.map((s) => s.name_bn), datasets: [{ label: hasQ ? "মোট খবরের %" : "খবরের সংখ্যা", data: top.map((s) => (hasQ ? s.share : s.n)), backgroundColor: cssVar("--accent") }] },
      options: { indexAxis: "y", responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false },
        tooltip: { callbacks: { label: (c) => { const s = top[c.dataIndex]; return ` ${bn(s.n)} / ${bn(s.total)} টি খবর (${bn(s.share.toFixed(2))}%)`; } } } },
        scales: { x: { ticks: { callback: (v) => bn(v) } } } },
    });
    const withN = rows.filter((s) => s.n > 0).slice(0, 25);
    chart("media-sent-chart", {
      type: "bar",
      data: { labels: withN.map((s) => s.name_bn), datasets: [
        { label: "ইতিবাচক", data: withN.map((s) => (100 * s.pos) / s.n), backgroundColor: cssVar("--pos") },
        { label: "নিরপেক্ষ", data: withN.map((s) => (100 * s.neu) / s.n), backgroundColor: cssVar("--neu") },
        { label: "নেতিবাচক", data: withN.map((s) => (100 * s.neg) / s.n), backgroundColor: cssVar("--neg") },
      ] },
      options: { indexAxis: "y", responsive: true, maintainAspectRatio: false, scales: { x: { stacked: true, max: 100, ticks: { callback: (v) => bn(v) + "%" } }, y: { stacked: true } },
        plugins: { legend: { position: "bottom" }, tooltip: { callbacks: { label: (c) => ` ${c.dataset.label}: ${bn(c.raw.toFixed(1))}%` } } } },
    });
    box.innerHTML = `<table class="data"><tr><th>সোর্স</th><th>ধরন</th><th class="num">মিলেছে</th><th class="num">মোট</th><th class="num">%</th><th class="num">গড় সেন্টিমেন্ট</th><th class="num">মতামত</th><th>প্রথম খবর</th></tr>${rows.map((s) => `
      <tr class="click" data-id="${esc(s.id)}"><td>${esc(s.name_bn)}</td><td>${LABELS.source_type[s.type] || ""}</td><td class="num">${num(s.n)}</td><td class="num">${num(s.total)}</td><td class="num">${bn(s.share.toFixed(2))}</td>
      <td class="num" style="color:${sentColor(s.avg_sentiment)}">${s.avg_sentiment == null ? "—" : bn(s.avg_sentiment.toFixed(2))}</td><td class="num">${num(s.opinion)}</td><td>${s.first_at ? fmtDate(s.first_at) : "—"}</td></tr>`).join("")}</table>
      <p class="muted small">“প্রথম খবর”: এই বিষয়ে কোন সোর্স কবে প্রথম লিখেছে। সারিতে ক্লিক করলে সেই সোর্সের খবর দেখা যাবে।</p>`;
    $$("#media-table tr[data-id]").forEach((tr) => (tr.onclick = () => { S.source = [tr.dataset.id]; S.tab = "news"; S.page = 1; go(); }));
  } catch (e) { showError(box, e); }
  finally { setLoading(box, false); }
}

// ------------------------------------------------------------------ প্রেক্ষাপট
async function loadContext() {
  const kw = $("#kwic"), cloud = $("#sig-terms"), cooc = $("#cooc");
  if (!S.q && !S.entity.length) {
    const msg = `<div class="empty">প্রেক্ষাপট দেখতে উপরে একটা কিওয়ার্ড খুঁজুন বা কোনো ব্যক্তি/দল ফিল্টার করুন।</div>`;
    kw.innerHTML = cloud.innerHTML = cooc.innerHTML = msg;
    return;
  }
  [kw, cloud, cooc].forEach((x) => setLoading(x, true));
  try {
    const c = await api("cooccurrence", apiParams());
    // ক্রম অনুযায়ী আকার: প্রথম কয়েকটি বড়, বাকিগুলো ধীরে ধীরে ছোট
    const L = c.terms.length || 1;
    cloud.innerHTML = c.terms.length ? c.terms.map((t, i) => `<button style="font-size:${(0.85 + 1.15 * Math.pow(1 - i / L, 2)).toFixed(2)}rem" title="${bn(t.share)}% খবরে · সাধারণের ${bn(t.lift)} গুণ" data-t="${esc(t.term)}">${esc(t.term)}</button>`).join("") : `<div class="empty">যথেষ্ট খবর নেই</div>`;
    $$("button", cloud).forEach((b) => (b.onclick = () => { S.q = S.q ? `${S.q} ${b.dataset.t}` : b.dataset.t; syncInputs(); S.page = 1; go(); }));
    cooc.innerHTML = `<p class="muted small">${num(c.n)} টি খবরের ভিত্তিতে। “গুণ” মানে সাধারণ খবরের তুলনায় এখানে কত গুণ বেশি আসে।</p>` +
      ["person", "party", "theme", "district", "org", "seat"].filter((t) => c.entities[t] && c.entities[t].length).map((t) =>
        `<div class="cooc-group"><h4>${LABELS.etype[t]}</h4><div class="echips">${c.entities[t].slice(0, 10).map((x) => { names[x.id] = x.name_bn; return `<button class="echip" data-type="${t}" data-id="${esc(x.id)}" title="${bn(x.share)}% খবরে">${esc(x.name_bn)} · ${bn(x.lift)}×</button>`; }).join("")}</div></div>`).join("");
    $$(".echip", cooc).forEach((b) => (b.onclick = () => toggleEntity(b.dataset.id)));
  } catch (e) { showError(cooc, e); cloud.innerHTML = ""; }
  try {
    if (!S.q) { kw.innerHTML = `<div class="empty">শব্দের প্রেক্ষাপট দেখতে একটা কিওয়ার্ড খুঁজুন।</div>`; }
    else {
      const k = await api("kwic", apiParams({ limit: 150 }));
      kw.innerHTML = k.lines.length ? k.lines.map((l) => `<div class="kwic-row" data-aid="${l.article_id}"><div class="kwic-l"><span>${esc(l.left)}</span></div><div class="kwic-m">${esc(l.match)}</div><div class="kwic-r">${esc(l.right)}</div><div class="kwic-src">${esc(l.source)} · ${fmtDate(l.published_at)}${l.in_title ? " · শিরোনাম" : ""}</div></div>`).join("") : `<div class="empty">কিছু পাওয়া যায়নি</div>`;
      $$(".kwic-row", kw).forEach((r) => (r.onclick = () => openArticle(+r.dataset.aid)));
    }
  } catch (e) { showError(kw, e); }
  [kw, cloud, cooc].forEach((x) => setLoading(x, false));
}

// ------------------------------------------------------------------ সেভ করা
async function loadSaved() {
  const box = $("#saved-list");
  try {
    const list = await api("saved");
    box.innerHTML = list.length ? `<table class="data"><tr><th>নাম</th><th>সার্চ</th><th>ইমেইল</th><th>শেষ যাচাই</th><th></th></tr>${list.map((s) => `
      <tr><td><a href="#" data-open="${s.id}">${esc(s.name)}</a></td><td><code>${esc(s.params.q || "—")}</code>${(s.params.entities || []).length ? ` + ${bn(s.params.entities.length)} ফিল্টার` : ""}</td>
      <td>${esc(s.email || "—")}</td><td>${s.last_checked_at ? fmtDate(s.last_checked_at, true) : "—"}</td><td><button class="btn ghost small" data-del="${s.id}">মুছুন</button></td></tr>`).join("")}</table>`
      : `<div class="empty">এখনো কোনো সার্চ সেভ করা হয়নি। “খবর” ট্যাবে “সার্চ সেভ” চাপুন।</div>`;
    $$("[data-open]", box).forEach((a) => (a.onclick = (e) => {
      e.preventDefault();
      const s = list.find((x) => x.id === +a.dataset.open), p = s.params;
      Object.assign(S, { q: p.q || "", from: p.date_from || "", to: p.date_to || "", source: p.sources || [], source_type: p.source_types || [],
        lang: p.lang || "", content_type: p.content_types || [], sentiment: p.sentiment || [], entity: p.entities || [], division: p.division || "",
        title_only: !!p.title_only, tab: "news", page: 1 });
      syncInputs(); go();
    }));
    $$("[data-del]", box).forEach((b) => (b.onclick = async () => {
      if (!confirm("এই সেভ করা সার্চ মুছে ফেলবেন?")) return;
      await fetch(`/api/saved/${b.dataset.del}`, { method: "DELETE" });
      loadSaved();
    }));
  } catch (e) { showError(box, e); }
}
function currentFilterObject() {
  return { q: S.q, date_from: S.from || null, date_to: S.to || null, sources: S.source, source_types: S.source_type, lang: S.lang || null,
    content_types: S.content_type, sentiment: S.sentiment, entities: S.entity, division: S.division || null, title_only: S.title_only, expand_aliases: S.expand };
}

// ------------------------------------------------------------------ নিয়ন্ত্রণ
// ------------------------------------------------------------------ লাইভ সার্চ
const liveNames = {};
let liveSources = null, livePoll = null, liveDays = "7";
const LIVE_SEL_KEY = "newsbd-live-sources";
function liveSelected() {
  try { const v = JSON.parse(localStorage.getItem(LIVE_SEL_KEY) || "null"); if (Array.isArray(v)) return v; } catch (_) { /* ignore */ }
  return null;
}
function saveLiveSelected() {
  const ids = $$("#live-sources input:checked").map((i) => i.value);
  try { localStorage.setItem(LIVE_SEL_KEY, JSON.stringify(ids)); } catch (_) { /* ignore */ }
  $("#live-src-count").textContent = `(${bn(ids.length)} / ${bn(liveSources.length)} টি বাছাই)`;
}
async function loadLive() {
  if (!$("#live-kw").value && S.q) $("#live-kw").value = S.q;
  if (!liveSources) {
    try { liveSources = await api("live/sources"); } catch (e) { showError($("#live-sources"), e); return; }
    const sel = liveSelected();
    const box = $("#live-sources");
    box.innerHTML = "";
    for (const [lang, label] of [["bn", "বাংলা"], ["en", "ইংরেজি"]]) {
      const list = liveSources.filter((x) => x.lang === lang);
      if (!list.length) continue;
      const g = document.createElement("div");
      g.className = "grp";
      g.innerHTML = `${label} <button type="button" data-all>সব</button><button type="button" data-none>কোনোটি না</button>`;
      g.querySelector("[data-all]").onclick = () => { $$(`#live-sources input[data-lang=${lang}]`).forEach((i) => (i.checked = true)); saveLiveSelected(); };
      g.querySelector("[data-none]").onclick = () => { $$(`#live-sources input[data-lang=${lang}]`).forEach((i) => (i.checked = false)); saveLiveSelected(); };
      box.appendChild(g);
      for (const src of list) {
        const l = document.createElement("label");
        l.className = "check";
        l.title = src.site;
        l.innerHTML = `<input type="checkbox" value="${esc(src.id)}" data-lang="${lang}" ${!sel || sel.includes(src.id) ? "checked" : ""}> ${esc(src.name_bn)}`;
        l.querySelector("input").onchange = saveLiveSelected;
        box.appendChild(l);
      }
    }
    saveLiveSelected();
  }
  loadLiveHistory();
  if (S.live) showLiveProgress(+S.live, false);
}
async function loadLiveHistory() {
  const box = $("#live-history");
  try {
    const list = await api("live");
    list.forEach((x) => (liveNames[x.id] = x.keyword));
    renderActiveFilters();
    box.innerHTML = list.length ? `<table class="data"><tr><th>কিওয়ার্ড</th><th>সময়</th><th class="num">মিডিয়া</th><th>অবস্থা</th><th class="num">খবর</th><th>কবে</th><th></th></tr>${list.map((x) => `
      <tr><td><b>${esc(x.keyword)}</b></td><td>${fmtDate(x.params.date_from)} – ${fmtDate(x.params.date_to)}</td>
      <td class="num">${x.params.sources.length ? bn(x.params.sources.length) : "সব"}</td><td>${liveStatusLabel(x.status)}</td>
      <td class="num">${num(x.linked)}</td><td>${fmtDate(x.created_at, true)}</td>
      <td><button class="btn ghost small" data-view="${x.id}">দেখুন</button></td></tr>`).join("")}</table>`
      : `<div class="empty">এখনো কোনো লাইভ সার্চ করা হয়নি।</div>`;
    $$("[data-view]", box).forEach((b) => (b.onclick = () => { S.live = b.dataset.view; S.q = ""; syncInputs(); S.tab = "news"; S.page = 1; go(); }));
  } catch (e) { showError(box, e); }
}
function liveStatusLabel(st) {
  return { queued: "অপেক্ষায়", running: "চলছে…", done: "সম্পন্ন ✓", error: "সমস্যা", cancelled: "থামানো হয়েছে" }[st] || st;
}
async function startLive(e) {
  e.preventDefault();
  const kw = $("#live-kw").value.trim();
  if (!kw) return;
  const sources = $$("#live-sources input:checked").map((i) => i.value);
  if (!sources.length) { toast("অন্তত একটি মিডিয়া বাছাই করুন"); return; }
  const providers = [];
  if ($("#live-google").checked) providers.push("google");
  if ($("#live-gdelt").checked) providers.push("gdelt");
  if (!providers.length) { toast("Google News বা GDELT, অন্তত একটি বাছাই করুন"); return; }
  const body = { keyword: kw, sources: sources.length === liveSources.length ? [] : sources, providers, fetch_full: $("#live-full").checked };
  if (liveDays === "custom") {
    body.date_from = $("#live-from").value; body.date_to = $("#live-to").value;
    if (!body.date_from || !body.date_to) { toast("শুরু ও শেষের তারিখ দিন"); return; }
  } else body.days = +liveDays;
  $("#live-start").disabled = true;
  try {
    const r = await fetch("/api/live", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || "শুরু করা যায়নি");
    liveNames[d.id] = kw;
    S.live = String(d.id);
    writeHash();
    showLiveProgress(d.id, true);
  } catch (err) { toast(err.message); }
  finally { $("#live-start").disabled = false; }
}
async function showLiveProgress(id, scroll) {
  const box = $("#live-progress");
  box.hidden = false;
  clearTimeout(livePoll);
  let d;
  try { d = await api(`live/${id}`); } catch (e) { showError(box, e); return; }
  liveNames[id] = d.keyword;
  const running = d.status === "queued" || d.status === "running";
  const total = Math.max(1, d.found - d.existing);
  const done = d.added + d.failed;
  const pct = d.stage === "fetch" || d.stage === "done" ? Math.min(100, (100 * done) / total) : 0;
  const stage = d.stage === "search" || d.status === "queued" ? "খবর খোঁজা হচ্ছে…" : d.stage === "fetch" ? "খবরের লেখা আনা ও বিশ্লেষণ হচ্ছে…" : liveStatusLabel(d.status);
  box.innerHTML = `
    <h3>“${esc(d.keyword)}”: ${stage}</h3>
    <div class="progress ${running && d.stage !== "fetch" ? "indeterminate" : ""}"><div style="width:${d.status === "done" ? 100 : pct}%"></div></div>
    <div class="kpis">
      <div class="kpi"><b>${num(d.found)}</b><span>খবর পাওয়া গেছে</span></div>
      <div class="kpi"><b>${num(d.added)}</b><span>নতুন যোগ হয়েছে</span></div>
      <div class="kpi"><b>${num(d.existing)}</b><span>আগেই ছিল</span></div>
      <div class="kpi"><b>${num(d.failed)}</b><span>আনা যায়নি</span></div>
    </div>
    <div class="live-log">${esc(d.log.slice(-12).join("\n"))}</div>
    ${d.error ? `<div class="error">${esc(d.error)}</div>` : ""}
    <div class="live-actions">
      ${running ? `<button class="btn" id="live-cancel">থামান</button>` : ""}
      ${d.linked ? `<button class="btn primary" data-go="news">খবরগুলো দেখুন (${bn(d.linked)})</button>
        <button class="btn" data-go="trends">ট্রেন্ড</button><button class="btn" data-go="media">মিডিয়া তুলনা</button>
        <button class="btn" data-go="entities">ব্যক্তি ও দল</button><button class="btn" data-go="context">প্রেক্ষাপট</button>` : ""}
    </div>
    ${!running && !d.linked && d.status === "done" ? `<p class="muted">কোনো খবর পাওয়া যায়নি। অন্য বানান, বেশি সময় বা বেশি মিডিয়া দিয়ে চেষ্টা করুন। Google News এ প্রবেশ করা না গেলে “আরও অপশন” থেকে GDELT চালু করে দেখুন।</p>` : ""}`;
  const c = $("#live-cancel");
  if (c) c.onclick = async () => { await fetch(`/api/live/${id}/cancel`, { method: "POST" }); showLiveProgress(id, false); };
  $$("[data-go]", box).forEach((b) => (b.onclick = () => {
    S.live = String(id); S.q = ""; S.page = 1; S.tab = b.dataset.go;
    if (b.dataset.go === "trends") S.terms = [d.keyword];
    syncInputs(); go();
  }));
  if (scroll) box.scrollIntoView({ behavior: "smooth", block: "start" });
  if (running && S.tab === "live") livePoll = setTimeout(() => showLiveProgress(id, false), 1500);
  else if (!running) { facetsKey = ""; loadLiveHistory(); refreshStats(); }
}

const LOADERS = { live: loadLive, news: loadNews, trends: loadTrends, map: loadMap, entities: loadEntities, media: loadMedia, context: loadContext, saved: loadSaved };
let facetsKey = "";
async function go() {
  writeHash();
  renderActiveFilters();
  $$(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === S.tab));
  $$(".view").forEach((v) => (v.hidden = v.id !== `view-${S.tab}`));
  $("#f-title").checked = S.title_only;
  $("#f-expand").checked = S.expand;
  $("#f-division").value = S.division;
  $("#sort").value = S.sort;
  $("#group").checked = S.group;
  $$("#interval button").forEach((b) => b.classList.toggle("active", b.dataset.v === S.interval));
  $$("#metric button").forEach((b) => b.classList.toggle("active", b.dataset.v === S.metric));
  $$("#map-metric button").forEach((b) => b.classList.toggle("active", b.dataset.v === S.map_metric));
  $("#show-events").checked = S.events;
  const key = apiParams().toString();
  if (key !== facetsKey) {
    facetsKey = key;
    api("facets", apiParams()).then(renderFacets).catch(() => {});
  }
  LOADERS[S.tab]();
}
function syncInputs() { $("#q").value = S.q; $("#from").value = S.from; $("#to").value = S.to; }

function bind() {
  $("#search-form").onsubmit = (e) => {
    e.preventDefault();
    S.q = $("#q").value.trim(); S.from = $("#from").value; S.to = $("#to").value; S.page = 1;
    if (S.tab === "trends") S.terms = [];
    if (S.tab === "saved") S.tab = "news";
    go();
  };
  $("#help-btn").onclick = () => ($("#help").hidden = !$("#help").hidden);
  $$(".presets button").forEach((b) => (b.onclick = () => {
    const days = +b.dataset.days;
    if (!days) { S.from = S.to = ""; }
    else {
      const end = STATS?.date_to ? new Date(STATS.date_to + "T00:00:00Z") : new Date();
      const st = new Date(end); st.setUTCDate(st.getUTCDate() - days + 1);
      S.from = st.toISOString().slice(0, 10); S.to = end.toISOString().slice(0, 10);
    }
    syncInputs(); S.page = 1; go();
  }));
  $$(".tabs button").forEach((b) => (b.onclick = () => { S.tab = b.dataset.tab; go(); }));
  $("#filters-toggle").onclick = () => $("#sidebar").classList.toggle("open");
  $("#clear-filters").onclick = () => {
    Object.assign(S, { source: [], source_type: [], lang: "", content_type: [], sentiment: [], entity: [], division: "", title_only: false, expand: true, page: 1 });
    go();
  };
  $("#f-title").onchange = (e) => { S.title_only = e.target.checked; S.page = 1; go(); };
  $("#f-expand").onchange = (e) => { S.expand = e.target.checked; S.page = 1; go(); };
  $("#f-division").onchange = (e) => { S.division = e.target.value; S.page = 1; go(); };
  $("#sort").onchange = (e) => { S.sort = e.target.value; S.page = 1; go(); };
  $("#group").onchange = (e) => { S.group = e.target.checked; S.page = 1; go(); };
  $("#export-btn").onclick = () => { location.href = "/api/export.csv?" + apiParams({ max_rows: 10000 }); };
  $("#save-btn").onclick = () => { $("#save-name").value = S.q || ""; $("#save-modal").showModal(); };
  $("#save-cancel").onclick = () => $("#save-modal").close();
  $("#save-form").onsubmit = async (e) => {
    e.preventDefault();
    const r = await fetch("/api/saved", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: $("#save-name").value, email: $("#save-email").value || null, params: currentFilterObject() }) });
    $("#save-modal").close();
    toast(r.ok ? "সার্চ সেভ হয়েছে" : "সেভ করা যায়নি");
  };
  $("#term-add").onkeydown = (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const v = e.target.value.trim();
    if (!v) return;
    const cur = trendTerms();
    if (cur.length >= 8) { toast("সর্বোচ্চ ৮টি কিওয়ার্ড তুলনা করা যায়"); return; }
    // সার্চ বক্সের কোয়েরিটি কিওয়ার্ড হিসেবে ছিল; এখন থেকে সেটা তালিকার অংশ, ফিল্টার নয়
    if (!S.terms.length && S.q) { S.terms = [S.q]; S.q = ""; syncInputs(); }
    S.terms = [...new Set([...S.terms, v])];
    e.target.value = "";
    go();
  };
  const seg = (id, key) => $$(`#${id} button`).forEach((b) => (b.onclick = () => { S[key] = b.dataset.v; go(); }));
  seg("interval", "interval"); seg("metric", "metric"); seg("map-metric", "map_metric");
  $$("#etype button").forEach((b) => (b.onclick = () => { S.etype = b.dataset.v; $("#ename").value = ""; go(); }));
  $("#show-events").onchange = (e) => { S.events = e.target.checked; go(); };
  let t;
  $("#ename").oninput = () => { clearTimeout(t); t = setTimeout(loadEntities, 250); };
  $("#theme-btn").onclick = () => {
    const root = document.documentElement;
    const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
    root.dataset.theme = dark ? "light" : "dark";
    try { localStorage.setItem("newsbd-theme", root.dataset.theme); } catch (_) { /* ব্যক্তিগত মোড */ }
    go();
  };
  $("#live-form").onsubmit = startLive;
  $$("#live-days button").forEach((b) => (b.onclick = () => {
    liveDays = b.dataset.v;
    $$("#live-days button").forEach((x) => x.classList.toggle("active", x === b));
    $("#live-custom").hidden = liveDays !== "custom";
  }));
  window.addEventListener("hashchange", () => { readHash(); syncInputs(); go(); });
}

async function refreshStats() {
  try {
    STATS = await api("stats");
    $("#stats-line").textContent = STATS.articles
      ? `${num(STATS.articles)} টি খবর · ${bn(STATS.sources.filter((s) => s.n).length)} টি সোর্স · ${fmtDate(STATS.date_from)} থেকে ${fmtDate(STATS.date_to)}`
      : "এখনো কোনো খবর নেই";
    $("#demo-banner").hidden = !STATS.demo_articles;
  } catch (_) { /* ignore */ }
}

async function init() {
  try { const th = localStorage.getItem("newsbd-theme"); if (th) document.documentElement.dataset.theme = th; } catch (_) { /* ignore */ }
  readHash();
  syncInputs();
  bind();
  try {
    STATS = await api("stats");
    $("#stats-line").textContent = STATS.articles
      ? `${num(STATS.articles)} টি খবর · ${bn(STATS.sources.filter((s) => s.n).length)} টি সোর্স · ${fmtDate(STATS.date_from)} থেকে ${fmtDate(STATS.date_to)}`
      : "এখনো কোনো খবর নেই";
    $("#demo-banner").hidden = !STATS.demo_articles;
    const sel = $("#f-division");
    STATS.divisions.forEach((d) => { const o = document.createElement("option"); o.value = d; o.textContent = d; sel.appendChild(o); });
  } catch (e) { $("#stats-line").textContent = "সার্ভারের সঙ্গে সংযোগ হয়নি"; }
  go();
}
init();
