"""Single-page UI served at /. Self-contained: no CDN, no external fonts (works offline in Docker)."""

INDEX_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Bond pricing desk</title>
<style>
:root{
  --bg:#eef1f5; --paper:#fbfcfd; --ink:#16203a; --muted:#566077; --rule:#cdd3de; --field:#ffffff;
  --accent:#2b45c6; --accent-ink:#ffffff; --bad:#a8281f; --bad-bg:#fbeceb; --good:#1d6b45;
  --serif:"Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;
  --sans:system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",sans-serif;
}
@media (prefers-color-scheme: dark){
  :root{ --bg:#0e1424; --paper:#151d31; --ink:#e7ebf4; --muted:#9aa5bd; --rule:#2b3650; --field:#0e1424;
         --accent:#8ea2ff; --accent-ink:#0e1424; --bad:#ff9a92; --bad-bg:#2c1a1d; --good:#7fd6a5; }
}
*{box-sizing:border-box}
html{background:var(--bg)}
body{margin:0;font:15px/1.5 var(--sans);color:var(--ink);font-variant-numeric:tabular-nums}
a{color:var(--accent)}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
header{max-width:1100px;margin:0 auto;padding:28px 20px 8px}
h1{font:600 30px/1.15 var(--serif);margin:0 0 6px;letter-spacing:-.01em}
header p{margin:0;color:var(--muted);max-width:62ch}
nav[role=tablist]{max-width:1100px;margin:18px auto 0;padding:0 20px;display:flex;gap:4px;flex-wrap:wrap;border-bottom:1px solid var(--rule)}
nav button{font:inherit;background:none;border:0;border-bottom:3px solid transparent;color:var(--muted);padding:9px 14px;cursor:pointer;margin-bottom:-1px}
nav button[aria-selected=true]{color:var(--ink);border-bottom-color:var(--accent);font-weight:600}
main{max-width:1100px;margin:0 auto;padding:20px;display:grid;grid-template-columns:minmax(280px,360px) 1fr;gap:24px;align-items:start}
main.wide{grid-template-columns:1fr}
@media (max-width:860px){ main{grid-template-columns:1fr} }
section{background:var(--paper);border:1px solid var(--rule);border-radius:6px;padding:18px 20px}
h2{font:600 18px/1.2 var(--serif);margin:0 0 12px}
h3{font:600 15px/1.3 var(--serif);margin:18px 0 6px}
label{display:block;font-size:13px;color:var(--muted);margin:10px 0 3px}
input,select,textarea{width:100%;font:inherit;color:var(--ink);background:var(--field);border:1px solid var(--rule);border-radius:4px;padding:7px 9px}
textarea{min-height:120px;resize:vertical;font-variant-numeric:tabular-nums}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.check{display:flex;gap:8px;align-items:center;margin-top:12px;color:var(--ink);font-size:14px}
.check input{width:auto}
.actions{display:flex;gap:10px;margin-top:16px;flex-wrap:wrap}
button.primary{font:inherit;font-weight:600;background:var(--accent);color:var(--accent-ink);border:0;border-radius:4px;padding:9px 16px;cursor:pointer}
button.quiet{font:inherit;background:none;color:var(--accent);border:1px solid var(--rule);border-radius:4px;padding:9px 14px;cursor:pointer}
button:disabled{opacity:.55;cursor:progress}
fieldset{border:0;padding:0;margin:10px 0 0}
legend{font-size:13px;color:var(--muted);padding:0;margin-bottom:4px}
.radios{display:flex;gap:18px}
.radios label{display:flex;gap:6px;align-items:center;color:var(--ink);font-size:14px;margin:0}
.radios input{width:auto}
.note{background:var(--bad-bg);color:var(--bad);border:1px solid var(--bad);border-radius:4px;padding:10px 12px;margin-bottom:14px}
.empty{color:var(--muted);margin:0}
/* the contract-note ledger: label ..... value */
dl.ledger{margin:0}
dl.ledger div{display:flex;align-items:baseline;padding:3px 0}
dl.ledger dt{flex:1;display:flex;align-items:baseline;color:var(--muted)}
dl.ledger dt::after{content:"";flex:1;border-bottom:1px dotted var(--rule);margin:0 8px}
dl.ledger dd{margin:0;text-align:right;font-weight:500}
dl.ledger .lead dt{color:var(--ink);font:600 16px var(--serif)}
dl.ledger .lead dd{font:600 34px/1.1 var(--serif);letter-spacing:-.01em}
.tablewrap{overflow-x:auto;max-height:340px;overflow-y:auto;border:1px solid var(--rule);border-radius:4px}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{padding:6px 10px;text-align:right;border-bottom:1px solid var(--rule);white-space:nowrap}
th:first-child,td:first-child{text-align:left}
th{position:sticky;top:0;background:var(--paper);font-weight:600;color:var(--muted)}
td.err{color:var(--bad);white-space:normal;text-align:left}
.hint{font-size:13px;color:var(--muted);margin:6px 0 0}
.tag{color:var(--good);font-weight:600}
[hidden]{display:none !important}
</style>
</head>
<body>
<header>
  <h1>Bond pricing desk</h1>
  <p>Enter a term sheet, get a priced contract note: clean and dirty price, accrued interest, yield, duration, convexity and the cash flows behind them.</p>
</header>

<nav role="tablist" aria-label="Tools">
  <button role="tab" id="tab-price" aria-controls="panel-price" aria-selected="true">Price and yield</button>
  <button role="tab" id="tab-curve" aria-controls="panel-curve" aria-selected="false">Curve and z-spread</button>
  <button role="tab" id="tab-demand" aria-controls="panel-demand" aria-selected="false">Demand response</button>
  <button role="tab" id="tab-batch" aria-controls="panel-batch" aria-selected="false">Batch</button>
</nav>

<main id="layout">
  <section id="termsheet" aria-labelledby="ts-h">
    <h2 id="ts-h">Term sheet</h2>
    <div class="pair">
      <div><label for="issue">Issue date</label><input id="issue" type="date" value="2007-11-15"></div>
      <div><label for="maturity">Maturity date</label><input id="maturity" type="date" value="2017-11-15"></div>
    </div>
    <div class="pair">
      <div><label for="coupon">Coupon (% a year)</label><input id="coupon" inputmode="decimal" value="5.75"></div>
      <div><label for="freq">Coupons per year</label>
        <select id="freq"><option value="0">Zero coupon</option><option value="1">Annual</option><option value="2" selected>Semi-annual</option><option value="4">Quarterly</option><option value="12">Monthly</option></select></div>
    </div>
    <label for="dc">Day count</label>
    <select id="dc"><option>30/360 US</option><option>30/360 BOND</option><option>30E/360</option><option>ACT/360</option><option>ACT/365F</option><option>ACT/ACT ISDA</option><option>ACT/ACT ICMA</option></select>
    <div class="pair">
      <div><label for="bdc">Payment date rule</label>
        <select id="bdc"><option>Following</option><option>Modified Following</option><option>Preceding</option><option selected>Unadjusted</option></select></div>
      <div><label for="stub">First period</label><select id="stub"><option>Short</option><option>Long</option></select></div>
    </div>
    <div class="check"><input id="eom" type="checkbox" checked><label for="eom" style="margin:0;color:inherit;font-size:inherit">Month-end maturity rolls every coupon to month-end</label></div>
    <label for="settle">Settlement date</label><input id="settle" type="date" value="2008-02-15">
    <p class="hint">Holidays: India national holidays with fixed dates. Weekends always roll.</p>
  </section>

  <div>
    <!-- Price and yield -->
    <section id="panel-price" role="tabpanel" aria-labelledby="tab-price">
      <h2>Price and yield</h2>
      <fieldset><legend>You know the</legend>
        <div class="radios"><label><input type="radio" name="given" value="ytm" checked>Yield</label><label><input type="radio" name="given" value="clean">Clean price</label></div></fieldset>
      <label for="given-val" id="given-label">Yield (% a year)</label><input id="given-val" inputmode="decimal" value="6.5">
      <div class="actions"><button class="primary" id="go-price">Price this bond</button></div>
      <div id="out-price" aria-live="polite" style="margin-top:18px"><p class="empty">Results appear here.</p></div>
    </section>

    <!-- Curve -->
    <section id="panel-curve" role="tabpanel" aria-labelledby="tab-curve" hidden>
      <h2>Curve and z-spread</h2>
      <label for="curve-nodes">Zero curve: one point per line, "years, rate %"</label>
      <textarea id="curve-nodes">0.5, 6.5
1, 6.6
2, 6.8
5, 7.1
10, 7.4</textarea>
      <div class="pair">
        <div><label for="curve-method">Interpolation</label><select id="curve-method"><option value="loglinear_df">Log-linear discount factors</option><option value="linear_zero">Linear zero rates</option></select></div>
        <div><label for="curve-spread">Spread (bp)</label><input id="curve-spread" inputmode="decimal" value="0"></div>
      </div>
      <label for="curve-mkt">Market clean price (optional, solves the z-spread)</label><input id="curve-mkt" inputmode="decimal" placeholder="e.g. 98.50">
      <div class="actions"><button class="primary" id="go-curve">Price on this curve</button></div>
      <div id="out-curve" aria-live="polite" style="margin-top:18px"><p class="empty">Results appear here.</p></div>
    </section>

    <!-- Demand -->
    <section id="panel-demand" role="tabpanel" aria-labelledby="tab-demand" hidden>
      <h2>Demand response</h2>
      <p class="hint" style="margin-top:0">If yield moves, the price moves by duration, and investor demand moves with the price. Elasticity is the percent change in demand per percent change in clean price.</p>
      <div class="pair">
        <div><label for="d-y">Current yield (%)</label><input id="d-y" inputmode="decimal" value="6.5"></div>
        <div><label for="d-dy">Yield shock (bp)</label><input id="d-dy" inputmode="decimal" value="10"></div>
      </div>
      <label for="d-type">Demand model</label>
      <select id="d-type"><option value="constant">Constant elasticity</option><option value="logistic">Logistic (saturating)</option></select>
      <div id="d-constant">
        <div class="pair"><div><label for="d-q0">Demand at reference price (face)</label><input id="d-q0" inputmode="decimal" value="1000000"></div>
        <div><label for="d-p0">Reference price</label><input id="d-p0" inputmode="decimal" value="100"></div></div>
        <label for="d-eps">Elasticity (size, positive)</label><input id="d-eps" inputmode="decimal" value="1.5">
      </div>
      <div id="d-logistic" hidden>
        <div class="pair"><div><label for="d-qmax">Maximum demand (face)</label><input id="d-qmax" inputmode="decimal" value="1000000"></div>
        <div><label for="d-k">Steepness per price point</label><input id="d-k" inputmode="decimal" value="0.3"></div></div>
        <label for="d-p50">Price at half of maximum demand</label><input id="d-p50" inputmode="decimal" value="100">
      </div>
      <div class="actions"><button class="primary" id="go-demand">Show demand response</button></div>
      <div id="out-demand" aria-live="polite" style="margin-top:18px"><p class="empty">Results appear here.</p></div>
    </section>

    <!-- Batch -->
    <section id="panel-batch" role="tabpanel" aria-labelledby="tab-batch" hidden>
      <h2>Batch</h2>
      <p class="hint" style="margin-top:0">Paste CSV with a header row. Columns: id, issue_date, maturity_date, coupon_rate, frequency, day_count, settlement_date, and ytm or clean_price. A broken row reports its own error and never affects the others.</p>
      <textarea id="batch-csv" style="min-height:170px" spellcheck="false" aria-label="CSV rows"></textarea>
      <div class="actions">
        <button class="primary" id="go-batch">Price all rows</button>
        <button class="quiet" id="load-sample">Load sample rows</button>
        <button class="quiet" id="dl-batch" hidden>Download results as CSV</button>
      </div>
      <div id="out-batch" aria-live="polite" style="margin-top:18px"><p class="empty">Load the sample rows to try it.</p></div>
    </section>
  </div>
</main>

<script>
"use strict";
const $ = (id) => document.getElementById(id);
const TABS = ["price", "curve", "demand", "batch"];

function show(tab) {
  TABS.forEach((t) => {
    $("panel-" + t).hidden = t !== tab;
    $("tab-" + t).setAttribute("aria-selected", String(t === tab));
  });
  $("termsheet").hidden = tab === "batch";
  $("layout").classList.toggle("wide", tab === "batch");
}
TABS.forEach((t) => $("tab-" + t).addEventListener("click", () => show(t)));

// "7.2" percent -> 0.072 without binary-float noise (7.2/100 prints 0.07200000000000001)
const pct = (s) => parseFloat((parseFloat(s) / 100).toPrecision(12));
const num = (s, name) => {
  const v = parseFloat(s);
  if (!Number.isFinite(v)) throw new Error("Enter a number for " + name + ".");
  return v;
};

function bondBody() {
  if (!$("issue").value || !$("maturity").value || !$("settle").value) throw new Error("Fill in the issue, maturity and settlement dates.");
  return {
    issue_date: $("issue").value, maturity_date: $("maturity").value,
    coupon_rate: String(pct(num($("coupon").value, "the coupon"))), frequency: Number($("freq").value),
    day_count: $("dc").value, bdc: $("bdc").value, stub: $("stub").value, eom: $("eom").checked,
  };
}

async function post(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) {
    let msg = j.detail;
    if (Array.isArray(msg)) msg = msg.map((e) => (e.loc || []).slice(1).join(" ") + ": " + e.msg.replace(/^Value error, /, "")).join("; ");
    throw new Error(msg || "The server could not price this request (" + r.status + ").");
  }
  return j;
}

const f = (x, d = 6) => (x === null || x === undefined || !Number.isFinite(x) ? "n/a" : x.toFixed(d));
const el = (tag, text, cls) => { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (cls) e.className = cls; return e; };

function ledger(rows) {
  const dl = el("dl", undefined, "ledger");
  rows.forEach(([k, v, lead]) => {
    const d = el("div", undefined, lead ? "lead" : "");
    d.append(el("dt", k), el("dd", v));
    dl.append(d);
  });
  return dl;
}

function table(cols, rows, limit) {
  const wrap = el("div", undefined, "tablewrap"), t = el("table"), head = el("tr");
  cols.forEach((c) => head.append(el("th", c.h)));
  t.append(head);
  rows.slice(0, limit || rows.length).forEach((r) => {
    const tr = el("tr");
    cols.forEach((c) => { const v = c.v(r); tr.append(el("td", v === undefined ? "" : v, c.cls && c.cls(r))); });
    t.append(tr);
  });
  wrap.append(t);
  return wrap;
}

function fail(out, err) {
  out.replaceChildren(el("div", err.message, "note"));
}
async function run(btn, out, work) {
  btn.disabled = true;
  try { out.replaceChildren(await work()); } catch (e) { fail(out, e); } finally { btn.disabled = false; }
}

/* ---- Price and yield ---- */
document.querySelectorAll("input[name=given]").forEach((r) => r.addEventListener("change", () => {
  const y = document.querySelector("input[name=given]:checked").value === "ytm";
  $("given-label").textContent = y ? "Yield (% a year)" : "Clean price (per 100 face)";
  $("given-val").value = y ? "6.5" : "94.63436162";
  $("go-price").textContent = y ? "Price this bond" : "Solve the yield";
}));
$("go-price").addEventListener("click", () => run($("go-price"), $("out-price"), async () => {
  const given = document.querySelector("input[name=given]:checked").value, v = num($("given-val").value, "the quote");
  const body = { bond: bondBody(), settlement_date: $("settle").value };
  if (given === "ytm") body.ytm = pct(v); else body.clean_price = v;
  const r = await post("/api/price", body), box = el("div");
  box.append(ledger([
    ["Clean price", f(r.clean_price, 6), true], ["Accrued interest", f(r.accrued, 6)], ["Dirty price", f(r.dirty_price, 6)],
    ["Yield", f(r.ytm * 100, 6) + " %"], ["Macaulay duration", f(r.macaulay, 4) + " years"], ["Modified duration", f(r.modified, 4)],
    ["Convexity", f(r.convexity, 3)], ["Price change per 1 bp (per 100 face)", f(r.dv01, 5)],
    ["Clean price, 50-digit exact path", r.clean_price_exact],
  ]));
  box.append(el("h3", "Cash flows you receive"));
  box.append(table([{ h: "Pay date", v: (x) => x.pay_date }, { h: "Amount per 100", v: (x) => f(x.amount, 4) }, { h: "Type", v: (x) => x.kind }], r.cashflows));
  return box;
}));

/* ---- Curve ---- */
function parseCurve() {
  const lines = $("curve-nodes").value.split("\n").map((l) => l.trim()).filter(Boolean);
  if (!lines.length) throw new Error("Add at least one curve point, such as 5, 7.1.");
  const tenors = [], zeros = [];
  lines.forEach((l, i) => {
    const p = l.split(/[,\s]+/);
    if (p.length !== 2 || !Number.isFinite(+p[0]) || !Number.isFinite(+p[1])) throw new Error("Curve line " + (i + 1) + " should look like: 5, 7.1");
    tenors.push(+p[0]); zeros.push(pct(p[1]));
  });
  return { tenors, zero_rates: zeros, method: $("curve-method").value };
}
$("go-curve").addEventListener("click", () => run($("go-curve"), $("out-curve"), async () => {
  const body = { bond: bondBody(), settlement_date: $("settle").value, curve: parseCurve(), spread: num($("curve-spread").value, "the spread") / 10000 };
  if ($("curve-mkt").value.trim()) body.market_clean_price = num($("curve-mkt").value, "the market price");
  const r = await post("/api/curve", body), box = el("div");
  const rows = [["Clean price on curve", f(r.clean_price, 6), true], ["Accrued interest", f(r.accrued, 6)], ["Dirty price on curve", f(r.dirty_price, 6)]];
  if (r.z_spread !== null) rows.push(["Z-spread to market price", f(r.z_spread * 10000, 2) + " bp"]);
  box.append(ledger(rows), el("h3", "Discounting"));
  box.append(table([{ h: "Pay date", v: (x) => x.pay_date }, { h: "Years", v: (x) => f(x.t, 4) }, { h: "Amount per 100", v: (x) => f(x.amount, 4) }, { h: "Discount factor", v: (x) => f(x.discount_factor, 6) }], r.cashflows));
  return box;
}));

/* ---- Demand ---- */
$("d-type").addEventListener("change", () => {
  const c = $("d-type").value === "constant";
  $("d-constant").hidden = !c; $("d-logistic").hidden = c;
});
$("go-demand").addEventListener("click", () => run($("go-demand"), $("out-demand"), async () => {
  const model = $("d-type").value === "constant"
    ? { type: "constant", q0: num($("d-q0").value, "demand"), p0: num($("d-p0").value, "the reference price"), eps: num($("d-eps").value, "elasticity") }
    : { type: "logistic", q_max: num($("d-qmax").value, "maximum demand"), k: num($("d-k").value, "steepness"), p50: num($("d-p50").value, "the half-demand price") };
  const body = { bond: bondBody(), settlement_date: $("settle").value, ytm: pct(num($("d-y").value, "the yield")), dy: num($("d-dy").value, "the shock") / 10000, model };
  const r = await post("/api/demand", body), p = (x) => (x >= 0 ? "+" : "") + f(x * 100, 4) + " %";
  const box = el("div");
  box.append(ledger([
    ["Demand change", p(r.pct_demand), true], ["Price change (exact repricing)", p(r.pct_price)], ["Price change (duration and convexity)", p(r.pct_price_duration_approx)],
    ["Clean price before", f(r.clean0, 4)], ["Clean price after", f(r.clean1, 4)], ["Demand before (face)", f(r.q0, 0)], ["Demand after (face)", f(r.q1, 0)],
    ["Price elasticity at current price", f(r.price_elasticity_point, 4)], ["Price elasticity over the shock", f(r.price_elasticity_arc, 4)],
    ["Yield elasticity", f(r.yield_elasticity_point, 4)], ["Modified duration", f(r.modified_duration, 4)],
  ]));
  return box;
}));

/* ---- Batch ---- */
function parseCsv(text) {
  const rows = []; let row = [], cell = "", q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) { if (c === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else q = false; } else cell += c; }
    else if (c === '"') q = true;
    else if (c === ",") { row.push(cell); cell = ""; }
    else if (c === "\n" || c === "\r") { if (c === "\r" && text[i + 1] === "\n") i++; row.push(cell); cell = ""; if (row.some((x) => x !== "")) rows.push(row); row = []; }
    else cell += c;
  }
  row.push(cell); if (row.some((x) => x !== "")) rows.push(row);
  return rows;
}
let lastBatch = [];
$("load-sample").addEventListener("click", async () => {
  const r = await fetch("/api/sample?n=12"); $("batch-csv").value = await r.text();
});
$("go-batch").addEventListener("click", () => run($("go-batch"), $("out-batch"), async () => {
  const grid = parseCsv($("batch-csv").value);
  if (grid.length < 2) throw new Error("Paste a header row and at least one bond, or load the sample rows.");
  const head = grid[0].map((h) => h.trim());
  const rows = grid.slice(1).map((r) => Object.fromEntries(head.map((h, i) => [h, (r[i] || "").trim()])));
  const r = await post("/api/batch", { rows }), box = el("div");
  lastBatch = r.results;
  const ok = el("p"); ok.append(el("span", r.ok + " priced", "tag"), document.createTextNode(", " + r.failed + " rejected."));
  box.append(ok, table([
    { h: "Id", v: (x) => x.id }, { h: "Yield %", v: (x) => (x.status === "ok" ? f(parseFloat(x.ytm) * 100, 4) : "") },
    { h: "Clean", v: (x) => (x.status === "ok" ? f(parseFloat(x.clean_price), 4) : "") }, { h: "Accrued", v: (x) => (x.status === "ok" ? f(parseFloat(x.accrued), 4) : "") },
    { h: "Mod. duration", v: (x) => (x.status === "ok" ? f(parseFloat(x.modified), 3) : "") }, { h: "Note", v: (x) => x.error || "", cls: (x) => (x.error ? "err" : "") },
  ], r.results, 300));
  $("dl-batch").hidden = false;
  return box;
}));
$("dl-batch").addEventListener("click", () => {
  const cols = ["id", "status", "error", "settlement_date", "ytm", "clean_price", "dirty_price", "accrued", "macaulay", "modified", "convexity", "dv01"];
  const q = (v) => '"' + String(v === undefined ? "" : v).replace(/"/g, '""') + '"';
  const csv = [cols.join(",")].concat(lastBatch.map((r) => cols.map((c) => q(r[c])).join(","))).join("\n");
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" })); a.download = "priced.csv"; a.click();
});
</script>
</body>
</html>
"""
