"""Command line interface.

    python run.py demo                      end-to-end demo + invariant self-checks (exit 1 on failure)
    python run.py price-csv IN.csv OUT.csv  price / solve a CSV of bonds (failure-isolated per row)
    python run.py make-sample OUT.csv       regenerate the sample CSV
    python run.py serve [--port 8000]       web UI at / and JSON API (docs at /docs)

CSV columns: id, issue_date, maturity_date, coupon_rate, frequency, day_count, settlement_date,
and either ytm or clean_price (ytm wins if both). Optional: bdc, stub, eom.
Dates are ISO (YYYY-MM-DD); day_count/bdc/stub use the enum labels, e.g. "30/360 US".
"""
from __future__ import annotations

import argparse
import csv
import math
import platform
import sys
import time
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

import numpy as np

from .batch import (build_portfolio, clean_price, dirty_price, has_time, risk, solve_yield,
                    solve_yield_from_clean)
from .conventions import BusinessDayConvention, Calendar, DayCount
from .instruments import Bond, StubRule
from .demand import ConstantElasticityDemand, yield_shock_demand
from .market import YieldCurve
from .pricing import (accrued_interest, clean_price_exact, clean_price_float, dirty_price_curve,
                      dirty_price_exact, risk_measures, yield_from_clean, z_spread)
from .batchio import (BDCS, DAYCOUNTS, OUT_COLS, STUBS, make_sample, make_sample_text, parse_row,  # noqa: F401
                      price_csv, price_rows)
from .sampledata import random_universe
from .schedule import build_schedule

# ---------------------------------------------------------------------------- demo
def demo(n: int = 5000, seed: int = 42, out_path: str | None = "output/priced_sample.csv") -> int:
    import os
    import scipy
    print("=" * 72)
    print("Bond Pricing Engine - end-to-end demo")
    print(f"python {platform.python_version()} | numpy {np.__version__} | scipy {scipy.__version__} "
          f"| {platform.system()} | cores {os.cpu_count()}")
    print("=" * 72)

    # 1. single bond walkthrough: the published Excel PRICE() documentation example
    b = Bond(date(2007, 11, 15), date(2017, 11, 15), "0.0575", 2, day_count=DayCount.THIRTY_360_US,
             bdc=BusinessDayConvention.UNADJUSTED, calendar=Calendar.weekends_only())
    s = date(2008, 2, 15)
    print("\n[1] Single bond: 5.75% semi-annual, 15-Nov-2017, settle 15-Feb-2008, yield 6.5%, 30/360")
    print(f"    clean (exact Decimal) : {clean_price_exact(b, s, '0.065'):.10f}   (Excel PRICE doc: 94.63436162)")
    print(f"    clean (float64)       : {clean_price_float(b, s, 0.065):.10f}")
    print(f"    accrued interest      : {accrued_interest(b, s):.6f}")
    print(f"    yield from 94.63436162: {yield_from_clean(b, s, 94.63436162):.8%}")
    r = risk_measures(b, s, 0.065)
    print(f"    Macaulay {r.macaulay:.4f}y | modified {r.modified:.4f} | convexity {r.convexity:.3f} | DV01 {r.dv01:.5f}")
    print("    next cash flows (pay date, amount per 100):")
    for cf in build_schedule(b).future_cashflows(s)[:3]:
        print(f"      {cf.pay_date}  {cf.amount:>10.4f}  {cf.kind}")

    # 2. batch run
    bonds, sett, ys = random_universe(n, seed)
    t0 = time.perf_counter()
    pf = build_portfolio(bonds, sett)
    t_build = time.perf_counter() - t0
    t0 = time.perf_counter(); dp = dirty_price(pf, ys); t_price = time.perf_counter() - t0
    t0 = time.perf_counter(); rk = risk(pf, ys); t_risk = time.perf_counter() - t0
    t0 = time.perf_counter(); sol = solve_yield(pf, dp); t_solve = time.perf_counter() - t0
    print(f"\n[2] Batch: {n:,} synthetic bonds (seed {seed}; mixed day-counts, frequencies, stubs, EOM)")
    print(f"    build cash-flow timelines : {t_build:7.3f}s  ({t_build / n * 1e6:6.0f} us/bond, cold)")
    print(f"    price all                 : {t_price * 1e3:7.2f}ms ({n / t_price:12,.0f} bonds/s)")
    print(f"    duration/convexity/DV01   : {t_risk * 1e3:7.2f}ms")
    print(f"    solve yields from prices  : {t_solve * 1e3:7.2f}ms")

    # 3. invariants
    print("\n[3] Invariant self-checks")
    checks = []
    k = min(300, n)
    exact = np.array([float(dirty_price_exact(b_, s_, float(y_))) for b_, s_, y_ in zip(bonds[:k], sett[:k], ys[:k])])
    parity = float(np.max(np.abs(dp[:k] / exact - 1)))
    checks.append(("batch == exact Decimal path (max rel err)", parity < 1e-12, f"{parity:.2e}"))
    t = has_time(pf)  # rows with zero remaining time (30 vs 31 March in 30/360) are yield-independent
    rt = float(np.nanmax(np.abs(sol - ys)[t]))
    checks.append(("yield(price(y)) == y round trip (max abs err)", rt < 1e-9, f"{rt:.2e}"))
    checks.append(("price strictly decreasing in yield", bool((dirty_price(pf, ys + 0.001) < dp)[t].all()), ""))
    checks.append(("clean + accrued == dirty", bool(np.allclose(clean_price(pf, ys) + pf.accrued, dp, rtol=1e-13, atol=0)), ""))
    checks.append(("convexity > 0 and duration > 0", bool((rk.convexity[t] > 0).all() and (rk.macaulay[t] > 0).all()), ""))
    checks.append(("no NaN/inf in valid rows", bool(np.isfinite(dp[pf.valid]).all()), f"{int(pf.valid.sum())}/{n} valid"))
    z = Bond(date(2024, 1, 1), date(2029, 1, 1), 0, 0, day_count=DayCount.ACT_ACT_ISDA, calendar=Calendar.weekends_only())
    mac0 = risk_measures(z, date(2024, 1, 1), 0.07).macaulay
    checks.append(("zero-coupon Macaulay duration == maturity", abs(mac0 - 5.0) < 1e-12, f"{mac0:.12f}"))
    ok = True
    for name, passed, detail in checks:
        ok &= passed
        print(f"    [{'PASS' if passed else 'FAIL'}] {name} {detail}")

    # 4. curve pricing, z-spread and demand response
    curve = YieldCurve((0.5, 1, 2, 5, 10), (0.065, 0.066, 0.068, 0.071, 0.074))
    cb = Bond(date(2024, 6, 15), date(2034, 6, 15), "0.0725", 2, calendar=Calendar.india())
    cs = date(2025, 3, 3)
    model = dirty_price_curve(cb, cs, curve)
    zs = z_spread(cb, cs, curve, model - 1.0)                 # market quote 1.00 below curve value
    shock = yield_shock_demand(cb, cs, 0.07, 0.001, ConstantElasticityDemand(1e6, 100.0, 1.5))
    print(f"\n[4] Curve pricing + demand response (7.25% 2034 on a 5-node zero curve, loglinear DF)")
    print(f"    curve (model) dirty price : {model:.6f}")
    print(f"    z-spread for market {model - 1.0:.6f}: {zs * 1e4:.2f} bp")
    print(f"    +10bp yield shock         : price {shock.pct_price:+.4%}, demand {shock.pct_demand:+.4%} "
          f"(elasticity {shock.price_elasticity_point:.2f}, yield-elasticity {shock.yield_elasticity_point:.2f})")
    for name, passed, detail in [
        ("z-spread reprices to the market quote", abs(dirty_price_curve(cb, cs, curve, zs) - (model - 1.0)) < 1e-9, ""),
        ("yield up => price down and demand up", shock.pct_price < 0 < shock.pct_demand, ""),
    ]:
        ok &= passed
        print(f"    [{'PASS' if passed else 'FAIL'}] {name} {detail}")

    # 5. CSV path with deliberately broken rows
    sample = "data/sample_bonds.csv"
    if out_path and os.path.exists(sample):
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        n_ok, n_bad = price_csv(sample, out_path)
        print(f"\n[5] CSV pricer: {sample} -> {out_path}: {n_ok} priced, {n_bad} rejected "
              f"(2 broken rows are intentional; others unaffected)")
        ok &= (n_bad == 2)
    print("\nRESULT:", "ALL CHECKS PASSED" if ok else "FAILURES DETECTED")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="bondengine", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    d = sub.add_parser("demo"); d.add_argument("-n", type=int, default=5000); d.add_argument("--seed", type=int, default=42)
    p = sub.add_parser("price-csv"); p.add_argument("input"); p.add_argument("output")
    sv = sub.add_parser("serve"); sv.add_argument("--host", default="127.0.0.1"); sv.add_argument("--port", type=int, default=8000)
    m = sub.add_parser("make-sample"); m.add_argument("output", nargs="?", default="data/sample_bonds.csv")
    a = ap.parse_args(argv)
    if a.cmd == "price-csv":
        ok, bad = price_csv(a.input, a.output)
        print(f"{ok} priced, {bad} rejected -> {a.output}")
        return 0
    if a.cmd == "serve":
        import uvicorn
        from .api import app
        print(f"Bond pricing desk: http://{a.host}:{a.port}   (API docs: /docs)")
        uvicorn.run(app, host=a.host, port=a.port, log_level="info")
        return 0
    if a.cmd == "make-sample":
        make_sample(a.output); print("wrote", a.output); return 0
    return demo(getattr(a, "n", 5000), getattr(a, "seed", 42))


if __name__ == "__main__":
    sys.exit(main())
