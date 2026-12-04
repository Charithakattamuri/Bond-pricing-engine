"""Throughput / latency benchmark. Prints a markdown table and writes benchmarks/results.json.

    uv run python benchmarks/bench_batch.py
Deterministic inputs (seeded). Reports median-of-N wall time via perf_counter.
"""
from __future__ import annotations

import json
import os
import platform
import statistics as stats
import sys
import time
from datetime import date

import pathlib

import numpy as np
import scipy

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from bondengine.batch import build_portfolio, dirty_price, risk, solve_yield
from bondengine.pricing import clean_price_float, yield_from_clean
from bondengine.pricing.timeline import build_timeline
from bondengine.sampledata import random_universe


def timed(fn, repeat=5):
    ts = []
    for _ in range(repeat):
        t = time.perf_counter(); fn(); ts.append(time.perf_counter() - t)
    return stats.median(ts)


def main(n_universe=5_000, n_quotes=1_000_000, n_cold=20_000):
    res = {"env": {"python": platform.python_version(), "numpy": np.__version__,
                   "scipy": scipy.__version__, "cpu": platform.processor() or platform.machine(),
                   "cores": os.cpu_count(), "os": platform.platform()},
           "assumptions": {"universe": "seeded synthetic, mixed day-counts/frequencies/stubs",
                           "n_universe": n_universe, "n_quotes": n_quotes, "n_cold": n_cold}}

    # 1) cold path: timeline construction for DISTINCT (bond, settlement) pairs -- the bottleneck
    bonds, sett, ys = random_universe(n_cold, seed=1)
    build_timeline.cache_clear()
    t = time.perf_counter(); pf_cold = build_portfolio(bonds, sett); t_cold = time.perf_counter() - t
    res["cold_build_us_per_bond"] = t_cold / n_cold * 1e6
    t_k = timed(lambda: dirty_price(pf_cold, ys))
    res["cold_100k_equiv"] = {"build_s_per_100k": t_cold / n_cold * 1e5}
    res["kernel_20k_distinct_rows_per_s"] = n_cold / t_k

    # 2) hot path: U distinct bonds re-priced against Q quotes (ticking yields)
    ub, us, _ = random_universe(n_universe, seed=2)
    pf_u = build_portfolio(ub, us)
    idx = np.random.default_rng(3).integers(0, n_universe, n_quotes)
    pf_q = pf_u.take(idx)
    yq = np.random.default_rng(4).uniform(0.01, 0.15, n_quotes)
    p = dirty_price(pf_q, yq)
    res["flows_per_quote_mean"] = len(pf_q.tau) / n_quotes
    res["price_1M_s"] = timed(lambda: dirty_price(pf_q, yq))
    res["price_bonds_per_s"] = n_quotes / res["price_1M_s"]
    res["risk_1M_s"] = timed(lambda: risk(pf_q, yq), 3)
    res["yield_solve_1M_s"] = timed(lambda: solve_yield(pf_q, p), 3)
    res["take_1M_s"] = timed(lambda: pf_u.take(idx), 3)
    sol = solve_yield(pf_q, p)
    res["yield_roundtrip_max_abs_err"] = float(np.nanmax(np.abs(sol - yq)))

    # 3) scalar baselines on a subset
    k = 2_000
    sb, ss, sy = ub[:k], us[:k], yq[:k]
    res["scalar_price_us_per_bond"] = timed(lambda: [clean_price_float(b, s, float(y)) for b, s, y in zip(sb, ss, sy)], 3) / k * 1e6
    res["batch_vs_scalar_speedup_hot"] = res["scalar_price_us_per_bond"] * 1e-6 * res["price_bonds_per_s"]

    # 4) single-quote latency percentiles (scalar API, warm timeline cache)
    b0, s0 = ub[0], us[0]
    clean_price_float(b0, s0, 0.07)
    lat = []
    for _ in range(20_000):
        t = time.perf_counter_ns(); clean_price_float(b0, s0, 0.07); lat.append(time.perf_counter_ns() - t)
    lat = np.array(lat) / 1e3
    res["scalar_latency_us"] = {f"p{q}": float(np.percentile(lat, q)) for q in (50, 95, 99)}
    # cold single quote (timeline + schedule not cached)
    cold = []
    for b, s in zip(*random_universe(300, seed=9)[:2]):
        t = time.perf_counter_ns(); clean_price_float(b, s, 0.07); cold.append(time.perf_counter_ns() - t)
    cold = np.array(cold) / 1e3
    res["scalar_cold_latency_us"] = {f"p{q}": float(np.percentile(cold, q)) for q in (50, 95, 99)}

    json.dump(res, open(os.path.join(os.path.dirname(__file__), "results.json"), "w"), indent=2)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main(*(int(a) for a in sys.argv[1:]))
