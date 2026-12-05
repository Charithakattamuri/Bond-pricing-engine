const { JSDOM } = require("jsdom");
const base = process.argv[2];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];
function check(name, ok, detail) { results.push(ok); console.log((ok ? "PASS " : "FAIL ") + name + (ok ? "" : "  -> " + detail)); }

(async () => {
  const dom = await JSDOM.fromURL(base + "/", {
    runScripts: "dangerously", pretendToBeVisual: true,
    beforeParse(w) { w.fetch = (u, o) => fetch(new URL(u, base), o); w.URL.createObjectURL = () => "blob:x"; },
  });
  const d = dom.window.document;
  const $ = (id) => d.getElementById(id);
  const text = (id) => $(id).textContent;
  async function until(id, needle, ms = 6000) {
    const t0 = Date.now();
    while (Date.now() - t0 < ms) { if (text(id).includes(needle)) return true; await sleep(50); }
    return false;
  }
  const OUT = { "go-price": "out-price", "go-curve": "out-curve", "go-demand": "out-demand", "go-batch": "out-batch" };
  const click = (id) => { if (OUT[id]) { if ($(id).disabled) throw new Error("button still disabled: " + id); $(OUT[id]).textContent = ""; } $(id).click(); };
  async function ready(id) { const t0 = Date.now(); while ($(id).disabled && Date.now() - t0 < 6000) await sleep(30); }

  // 1. price from yield (defaults = Excel documentation example)
  click("go-price");
  check("price: ledger shows Excel value 94.634362", await until("out-price", "94.634362"), text("out-price").slice(0, 200));
  check("price: accrued 1.437500 and cash flow table", text("out-price").includes("1.437500") && text("out-price").includes("2008-05-15") && text("out-price").includes("principal"), "");
  check("price: exact path line present", text("out-price").includes("94.6343616213"), "");

  // 2. solve yield from clean price
  const r = d.querySelector("input[name=given][value=clean]"); r.checked = true; r.dispatchEvent(new dom.window.Event("change"));
  check("price: label/button switch to clean-price mode", text("given-label").includes("Clean price") && text("go-price") === "Solve the yield", text("go-price"));
  await ready("go-price"); click("go-price");
  check("price: solved yield is 6.500000 %", await until("out-price", "6.500000 %"), text("out-price").slice(0, 200));

  // 3. validation error shown in plain language (empty date)
  await ready("go-price"); $("settle").value = ""; click("go-price");
  check("error: missing date gives readable note", await until("out-price", "Fill in the issue, maturity and settlement dates"), text("out-price"));
  await ready("go-price"); $("settle").value = "2030-01-01"; click("go-price");
  check("error: settlement after maturity -> server message", await until("out-price", "settlement"), text("out-price"));
  check("error: shown as .note, buttons re-enabled", !!$("out-price").querySelector(".note") && !$("go-price").disabled, "");
  await ready("go-price"); $("settle").value = "2008-02-15";

  // 4. curve tab
  click("tab-curve"); await ready("go-price");
  check("tabs: curve panel visible, price hidden", !$("panel-curve").hidden && $("panel-price").hidden && $("tab-curve").getAttribute("aria-selected") === "true", "");
  click("go-curve");
  check("curve: dirty price + discount factors", await until("out-curve", "Dirty price on curve") && text("out-curve").includes("Discount factor"), text("out-curve").slice(0, 200));
  await ready("go-curve");
  const priced = text("out-curve").match(/Clean price on curve\.*\s*([\d.]+)/);
  $("curve-mkt").value = priced ? priced[1] : "100"; $("curve-spread").value = "0"; await ready("go-curve"); click("go-curve");
  check("curve: z-spread solved (~0 bp for the curve's own price)", await until("out-curve", "Z-spread to market price") && /Z-spread to market price\.*\s*-?0\.0\d? bp/.test(text("out-curve")), text("out-curve").slice(0, 300));
  await ready("go-curve"); $("curve-nodes").value = "5, abc"; click("go-curve");
  check("curve: malformed node line explained", await until("out-curve", "Curve line 1 should look like"), text("out-curve"));

  // 5. demand tab
  click("tab-demand"); click("go-demand");
  check("demand: constant-elasticity result (+ demand, -1.5 elasticity)", await until("out-demand", "Demand change") && /\+ ?\d/.test(text("out-demand")) && text("out-demand").includes("-1.5000"), text("out-demand").slice(0, 300));
  $("d-type").value = "logistic"; $("d-type").dispatchEvent(new dom.window.Event("change"));
  check("demand: logistic fields toggle", $("d-constant").hidden && !$("d-logistic").hidden, "");
  await ready("go-demand"); click("go-demand"); await until("out-demand", "Demand change");
  check("demand: logistic result rendered", text("out-demand").includes("Demand change") && !$("out-demand").querySelector(".note"), text("out-demand").slice(0, 200));
  await ready("go-demand"); $("d-eps").value = "-2"; $("d-type").value = "constant"; $("d-type").dispatchEvent(new dom.window.Event("change")); click("go-demand");
  check("demand: invalid elasticity -> readable error", await until("out-demand", "positive"), text("out-demand"));

  // 6. batch tab
  click("tab-batch");
  check("batch: term sheet hidden, layout widened", $("termsheet").hidden && $("layout").classList.contains("wide"), "");
  click("load-sample"); await until("batch-csv", "issue_date");
  check("batch: sample CSV loaded", $("batch-csv").value.split("\n").length >= 13, $("batch-csv").value.length);
  click("go-batch");
  check("batch: 12 priced, 2 rejected, error text visible", await until("out-batch", "12 priced") && text("out-batch").includes("2 rejected") && text("out-batch").includes("settlement"), text("out-batch").slice(0, 200));
  check("batch: download button revealed", !$("dl-batch").hidden, "");
  await ready("go-batch"); $("batch-csv").value = "id\n"; click("go-batch");
  check("batch: empty input explained", await until("out-batch", "Paste a header row"), text("out-batch"));

  const bad = results.filter((x) => !x).length;
  console.log(bad ? `\n${bad} FAILED` : `\nall ${results.length} UI checks passed`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
