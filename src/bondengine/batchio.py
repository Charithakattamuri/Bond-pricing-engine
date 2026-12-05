"""Row-level batch pricing shared by the CSV command and the HTTP API (one implementation)."""
from __future__ import annotations

import csv
import io
import math
from datetime import date, timedelta
from decimal import InvalidOperation

import numpy as np

from .batch import build_portfolio, clean_price, risk, solve_yield_from_clean
from .conventions import BusinessDayConvention, Calendar, DayCount
from .instruments import Bond, StubRule
from .sampledata import random_universe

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


def price_rows(rows: list[dict]) -> list[dict]:
    """Price / solve each row dict. One bad row never affects the others; output order == input order."""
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
    return results


def price_csv(src: str, dst: str) -> tuple[int, int]:
    """Returns (rows_ok, rows_failed)."""
    with open(src, newline="", encoding="utf-8") as fh:
        results = price_rows(list(csv.DictReader(fh)))
    with open(dst, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=OUT_COLS)
        w.writeheader()
        w.writerows(results)
    ok = sum(r["status"] == "ok" for r in results)
    return ok, len(results) - ok


SAMPLE_HEADER = ["id", "issue_date", "maturity_date", "coupon_rate", "frequency", "day_count",
                 "settlement_date", "ytm", "clean_price", "bdc", "stub", "eom"]


def make_sample_text(n: int = 200, seed: int = 11, with_bad_rows: bool = True) -> str:
    """Synthetic CSV. Even rows give a yield, odd rows give a clean price (engine solves the yield).
    Optionally appends two deliberately broken rows to demonstrate failure isolation."""
    bonds, sett, ys = random_universe(n, seed)
    pf = build_portfolio(bonds, sett)
    yy = np.round(np.clip(ys, 0.005, 0.20), 6)
    cp = clean_price(pf, yy)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(SAMPLE_HEADER)
    for i, (b, s) in enumerate(zip(bonds, sett)):
        by_price = i % 2 == 1
        w.writerow([f"B{i:04d}", b.issue_date, b.maturity_date, b.coupon_rate, b.frequency,
                    b.day_count.value, s, "" if by_price else yy[i],
                    f"{cp[i]:.10f}" if by_price else "", "Following", b.stub.value, str(b.eom).lower()])
    if with_bad_rows:
        b0 = bonds[0]
        w.writerow(["BAD_SETTLEMENT", b0.issue_date, b0.maturity_date, b0.coupon_rate, b0.frequency,
                    b0.day_count.value, b0.maturity_date + timedelta(days=5), 0.07, "", "Following", "Short", "true"])
        w.writerow(["BAD_FREQUENCY", b0.issue_date, b0.maturity_date, b0.coupon_rate, 3,
                    b0.day_count.value, sett[0], 0.07, "", "Following", "Short", "true"])
    return buf.getvalue()


def make_sample(dst: str, n: int = 200, seed: int = 11) -> None:
    with open(dst, "w", newline="", encoding="utf-8") as fh:
        fh.write(make_sample_text(n, seed))
