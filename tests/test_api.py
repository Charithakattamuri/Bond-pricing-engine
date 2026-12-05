import json
import socket
import threading
import time
import urllib.error
import urllib.request
from datetime import date

import pytest
import uvicorn

from bondengine.api import app
from bondengine.conventions import BusinessDayConvention as B, Calendar
from bondengine.instruments import Bond
from bondengine.market import YieldCurve
from bondengine.pricing import dirty_price_curve, z_spread

BOND = dict(issue_date="2007-11-15", maturity_date="2017-11-15", coupon_rate="0.0575", frequency=2,
            day_count="30/360 US", bdc="Unadjusted", stub="Short", eom=True)


@pytest.fixture(scope="module")
def server():
    """Real uvicorn server on a free port: exercises routing, validation and exception handlers."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    assert srv.started
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    t.join(timeout=5)


def call(base, path, body=None):
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.headers.get("content-type", ""), r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("content-type", ""), e.read().decode()


def post(base, path, body):
    status, _, text = call(base, path, body)
    return status, json.loads(text)


def test_index_health_and_docs_are_served(server):
    status, ctype, html = call(server, "/")
    assert status == 200 and "text/html" in ctype and "Bond pricing desk" in html
    assert json.loads(call(server, "/api/health")[2]) == {"status": "ok"}
    assert call(server, "/docs")[0] == 200 and call(server, "/openapi.json")[0] == 200


def test_price_from_yield_matches_published_excel_value(server):
    status, r = post(server, "/api/price", dict(bond=BOND, settlement_date="2008-02-15", ytm=0.065))
    assert status == 200
    assert r["clean_price"] == pytest.approx(94.63436162, abs=1e-8)
    assert r["clean_price_exact"].startswith("94.6343616213")
    assert r["accrued"] == pytest.approx(1.4375)
    assert r["dirty_price"] == pytest.approx(r["clean_price"] + r["accrued"], rel=1e-12)
    assert r["cashflows"][0]["pay_date"] == "2008-05-15" and r["cashflows"][-1]["kind"] == "principal"


def test_solve_yield_from_clean_price_round_trips(server):
    _, a = post(server, "/api/price", dict(bond=BOND, settlement_date="2008-02-15", ytm=0.0713))
    status, b = post(server, "/api/price", dict(bond=BOND, settlement_date="2008-02-15", clean_price=a["clean_price"]))
    assert status == 200 and b["ytm"] == pytest.approx(0.0713, abs=1e-10)


@pytest.mark.parametrize("patch,needle", [
    (dict(ytm=None), "exactly one"),                                   # neither supplied
    (dict(ytm=0.05, clean_price=99.0), "exactly one"),                 # both supplied
    (dict(settlement_date="2030-01-01", ytm=0.05), "settlement"),      # after maturity (engine ValueError)
    (dict(clean_price=-3.0, ytm=None), "positive"),                    # unsolvable price
])
def test_bad_requests_get_422_with_a_message_not_500(server, patch, needle):
    body = dict(bond=BOND, settlement_date="2008-02-15", ytm=0.05)
    body.update(patch)
    body = {k: v for k, v in body.items() if v is not None}
    status, r = post(server, "/api/price", body)
    assert status == 422 and needle in json.dumps(r)


def test_invalid_term_sheet_and_enum_are_rejected(server):
    bad = dict(BOND, maturity_date="2000-01-01")
    assert post(server, "/api/price", dict(bond=bad, settlement_date="2008-02-15", ytm=0.05))[0] == 422
    bad = dict(BOND, day_count="ACT/999")
    assert post(server, "/api/price", dict(bond=bad, settlement_date="2008-02-15", ytm=0.05))[0] == 422
    bad = dict(BOND, frequency=3)
    assert post(server, "/api/price", dict(bond=bad, settlement_date="2008-02-15", ytm=0.05))[0] == 422
    assert call(server, "/api/price", {"bond": BOND})[0] == 422        # missing fields


def test_curve_endpoint_matches_library_and_solves_z_spread(server):
    nodes = dict(tenors=[0.5, 1, 2, 5, 10], zero_rates=[0.065, 0.066, 0.068, 0.071, 0.074], method="loglinear_df")
    status, r = post(server, "/api/curve", dict(bond=BOND, settlement_date="2008-02-15", curve=nodes, spread=0.002))
    assert status == 200
    b = Bond(date(2007, 11, 15), date(2017, 11, 15), "0.0575", 2, bdc=B.UNADJUSTED, calendar=Calendar.india())
    c = YieldCurve(tuple(nodes["tenors"]), tuple(nodes["zero_rates"]))
    assert r["dirty_price"] == pytest.approx(dirty_price_curve(b, date(2008, 2, 15), c, 0.002), rel=1e-13)
    assert r["z_spread"] is None and r["cashflows"][0]["discount_factor"] < 1
    # market price given -> solved spread reprices to it
    mkt = r["clean_price"]
    _, r2 = post(server, "/api/curve", dict(bond=BOND, settlement_date="2008-02-15", curve=nodes, market_clean_price=mkt))
    assert r2["z_spread"] == pytest.approx(0.002, abs=1e-10)
    assert post(server, "/api/curve", dict(bond=BOND, settlement_date="2008-02-15",
                                           curve=dict(tenors=[2, 1], zero_rates=[0.05, 0.05])))[0] == 422


def test_demand_endpoint_both_models_and_nan_becomes_null(server):
    s, r = post(server, "/api/demand", dict(bond=BOND, settlement_date="2008-02-15", ytm=0.065, dy=0.001))
    assert s == 200 and r["pct_price"] < 0 < r["pct_demand"] and r["price_elasticity_point"] == -1.5
    s, r = post(server, "/api/demand", dict(bond=BOND, settlement_date="2008-02-15", ytm=0.065, dy=0.001,
                                            model=dict(type="logistic", q_max=1e6, k=0.3, p50=100)))
    assert s == 200 and r["pct_demand"] > 0
    s, r = post(server, "/api/demand", dict(bond=BOND, settlement_date="2008-02-15", ytm=0.0, dy=0.001))
    assert s == 200 and r["yield_elasticity_point"] is None             # NaN is not valid JSON
    assert post(server, "/api/demand", dict(bond=BOND, settlement_date="2008-02-15", ytm=0.065, dy=0.001,
                                            model=dict(type="constant", eps=-1)))[0] == 422


def test_batch_endpoint_isolates_bad_rows_and_enforces_limit(server, monkeypatch):
    _, _, sample = call(server, "/api/sample?n=10")
    lines = sample.strip().split("\n")
    head = lines[0].split(",")
    rows = [dict(zip(head, ln.split(","))) for ln in lines[1:]]
    s, r = post(server, "/api/batch", dict(rows=rows))
    assert s == 200 and r["ok"] == 10 and r["failed"] == 2 and len(r["results"]) == 12
    assert [x["status"] for x in r["results"]][-2:] == ["error", "error"]
    import importlib
    appmod = importlib.import_module("bondengine.api.app")  # the package re-exports `app`, shadowing the submodule name
    monkeypatch.setattr(appmod, "MAX_BATCH_ROWS", 5)
    s, r = post(server, "/api/batch", dict(rows=rows))
    assert s == 422 and "too many rows" in r["detail"]
