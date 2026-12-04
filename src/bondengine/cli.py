"""Command line interface.

    python run.py demo                      end-to-end demo + invariant self-checks (exit 1 on failure)
    python run.py price-csv IN.csv OUT.csv  price / solve a CSV of bonds (failure-isolated per row)
    python run.py make-sample OUT.csv       regenerate the sample CSV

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

from .batch import (build_portfolio, clean_price, dirty_price, risk, solve_yield,
                    solve_yield_from_clean)
from .conventions import BusinessDayConvention, Calendar, DayCount
from .instruments import Bond, StubRule
from .pricing import (accrued_interest, clean_price_exact, clean_price_float, dirty_price_exact,
                      risk_measures, yield_from_clean)
from .sampledata import random_universe
from .schedule import build_schedule

DAYCOUNTS = {d.value: d for d in DayCount}
BDCS = {b.value: b for b in BusinessDayConvention}
STUBS = {s.value: s for s in StubRule}
OUT_COLS = ["id", "status", "error", "settlement_date", "ytm", "clean_price", "dirty_price",
            "accrued", "macaulay", "modified", "convexity", "dv01"]


def _lookup(table, label, what):
    try:
        return table[label.strip()]
    except KeyError:
        raise ValueError(f"unknown {what} {label!r}; expected one of {sorted(table)}") from None


def parse_row(row: dict):
    """CSV row -> (Bond, settlement, ytm | None, clean | None). Raises ValueError with a clear message."""
    try:
        bond = Bond(
            date.fromisoformat(row["issue_date"].strip()),
            date.fromisoformat(row["maturity_date"].strip()),
            row["coupon_rate"].strip(), int(row["frequency"]),
            day_count=_lookup(DAYCOUNTS, row["day_count"], "day_count"),
            bdc=_lookup(BDCS, row.get("bdc") or "Following", "bdc"),
            stub=_lookup(STUBS, row.get("stub") or "Short", "stub"),
            eom=(row.get("eom") or "true").strip().lower() in ("1", "true", "yes"),
            calendar=Calendar.india(),
        )
        settle = date.fromisoformat(row["settlement_date"].strip())
    except KeyError as e:
        raise ValueError(f"missing column {e}") from None
    except InvalidOperation:
        raise ValueError("coupon_rate is not a number") from None
    ytm = float(row["ytm"]) if (row.get("ytm") or "").strip() else None
    clean = float(row["clean_price"]) if (row.get("clean_price") or "").strip() else None
    if ytm is None and clean is None:
        raise ValueError("row needs ytm or clean_price")
    return bond, settle, ytm, clean


def price_csv(src: str, dst: str) -> tuple[int, int]:
    """Returns (rows_ok, rows_failed). One bad row never affects the others."""
    with open(src, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    parsed, results = [], [None] * len(rows)
    for i, r in enumerate(rows):
        try:
            parsed.append((i, *parse_row(r)))
        except (ValueError, TypeError) as e:
            results[i] = dict(id=r.get("id", i), status="error", error=str(e),
                              settlement_date=r.get("settlement_date", ""))
    if parsed:
        idx, bonds, settles, ytms, cleans = zip(*parsed)
        pf = build_portfolio(list(bonds), list(settles))
        y = np.array([np.nan if v is None else v for v in ytms])
        need = np.isnan(y)
        if need.any():
            c = np.array([0.0 if v is None else v for v in cleans])
            y = np.where(need, solve_yield_from_clean(pf, c), y)
        rk, cp = risk(pf, y), clean_price(pf, y)
        for k, i in enumerate(idx):
            err = pf.errors[k] or (None if math.isfinite(y[k]) and math.isfinite(cp[k])
                                   else "price/yield not solvable")
            base = dict(id=rows[i].get("id", i), settlement_date=settles[k].isoformat())
            if err:
                results[i] = dict(base, status="error", error=err)
            else:
                results[i] = dict(base, status="ok", error="", ytm=repr(float(y[k])),
                                  clean_price=repr(float(cp[k])), dirty_price=repr(float(rk.dirty[k])),
                                  accrued=repr(float(pf.accrued[k])), macaulay=repr(float(rk.macaulay[k])),
                                  modified=repr(float(rk.modified[k])),
                                  convexity=repr(float(rk.convexity[k])), dv01=repr(float(rk.dv01[k])))
    with open(dst, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=OUT_COLS)
        w.writeheader()
        w.writerows(results)
    ok = sum(r["status"] == "ok" for r in results)
    return ok, len(results) - ok


def make_sample(dst: str, n: int = 200, seed: int = 11) -> None:
    bonds, sett, ys = random_universe(n, seed)
    with open(dst, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "issue_date", "maturity_date", "coupon_rate", "frequency", "day_count",
                    "settlement_date", "ytm", "clean_price", "bdc", "stub", "eom"])
        pf = build_portfolio(bonds, sett)
        yy = np.round(np.clip(ys, 0.005, 0.20), 6)
        cp = clean_price(pf, yy)
        for i, (b, s) in enumerate(zip(bonds, sett)):
            by_price = i % 2 == 1  # odd rows: give the clean price, ask the engine for the yield
            w.writerow([f"B{i:04d}", b.issue_date, b.maturity_date, b.coupon_rate, b.frequency,
                        b.day_count.value, s, "" if by_price else yy[i],
                        f"{cp[i]:.10f}" if by_price else "", "Following", b.stub.value, str(b.eom).lower()])
        b0 = bonds[0]  # two deliberately broken rows: failure isolation demo
        w.writerow(["BAD_SETTLEMENT", b0.issue_date, b0.maturity_date, b0.coupon_rate, b0.frequency,
                    b0.day_count.value, b0.maturity_date + timedelta(days=5), 0.07, "", "Following", "Short", "true"])
        w.writerow(["BAD_FREQUENCY", b0.issue_date, b0.maturity_date, b0.coupon_rate, 3,
                    b0.day_count.value, sett[0], 0.07, "", "Following", "Short", "true"])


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
    rt = float(np.nanmax(np.abs(sol - ys)))
    checks.append(("yield(price(y)) == y round trip (max abs err)", rt < 1e-9, f"{rt:.2e}"))
    checks.append(("price strictly decreasing in yield", bool((dirty_price(pf, ys + 0.001) < dp).all()), ""))
    checks.append(("clean + accrued == dirty", bool(np.allclose(clean_price(pf, ys) + pf.accrued, dp, rtol=1e-13, atol=0)), ""))
    checks.append(("convexity > 0 and duration > 0", bool((rk.convexity > 0).all() and (rk.macaulay > 0).all()), ""))
    checks.append(("no NaN/inf in valid rows", bool(np.isfinite(dp[pf.valid]).all()), f"{int(pf.valid.sum())}/{n} valid"))
    z = Bond(date(2024, 1, 1), date(2029, 1, 1), 0, 0, day_count=DayCount.ACT_ACT_ISDA, calendar=Calendar.weekends_only())
    mac0 = risk_measures(z, date(2024, 1, 1), 0.07).macaulay
    checks.append(("zero-coupon Macaulay duration == maturity", abs(mac0 - 5.0) < 1e-12, f"{mac0:.12f}"))
    ok = True
    for name, passed, detail in checks:
        ok &= passed
        print(f"    [{'PASS' if passed else 'FAIL'}] {name} {detail}")

    # 4. CSV path with deliberately broken rows
    sample = "data/sample_bonds.csv"
    if out_path and os.path.exists(sample):
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        n_ok, n_bad = price_csv(sample, out_path)
        print(f"\n[4] CSV pricer: {sample} -> {out_path}: {n_ok} priced, {n_bad} rejected "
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
    m = sub.add_parser("make-sample"); m.add_argument("output", nargs="?", default="data/sample_bonds.csv")
    a = ap.parse_args(argv)
    if a.cmd == "price-csv":
        ok, bad = price_csv(a.input, a.output)
        print(f"{ok} priced, {bad} rejected -> {a.output}")
        return 0
    if a.cmd == "make-sample":
        make_sample(a.output); print("wrote", a.output); return 0
    return demo(getattr(a, "n", 5000), getattr(a, "seed", 42))


if __name__ == "__main__":
    sys.exit(main())
