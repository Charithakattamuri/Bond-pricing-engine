# Problem 1 – High-Precision Bond Pricing Engine

**Candidate Name:** [FULL NAME]
**Institution & Roll Identifier:** [COLLEGE NAME | ROLL NUMBER]
**GitHub Repository Link:** https://github.com/Charithakattamuri/Bond-pricing-engine
**Target Commit Hash:** [SHA]

## 1. Problem Definition
A deterministic engine turning a term sheet plus market data (yield, price or zero curve) into schedules, prices, yields, risk and demand response, correct under day-count, business-day and stub conventions, and fast in batch. The brief leaves "price elasticity of demand" undefined, so I define it: Q(P) is the face value investors want at clean price P; e = (dQ/dP)(P/Q).

## 2. Solution Approach
1. Describe a bond (dates, coupon, frequency, day-count, business-day rule, stub, month-end) or supply a CSV.
2. The engine builds the schedule, then prices from a yield or curve, or solves yield/z-spread from a quote.
3. Output: clean, dirty, accrued, Macaulay/modified duration, convexity, DV01. A bad row returns its own error; the rest are unaffected.
4. A yield shock is repriced exactly and mapped to a demand change.

Trade-offs: exact Decimal path for audit plus float64 for speed (parity asserted at 1e-12); Excel-style uniform-period timing instead of accumulated 30/360 fractions; Brent for scalar yields, bracketed Newton for batch (vectorizable).

## 3. User Interface
Single-page web UI (`python run.py serve`): term-sheet form with tabs for price/yield, curve/z-spread, demand response and batch CSV, shown as a contract-note ledger. JSON API at `/api/*`; CLI also available.

## 4. System Architecture & Technical Approach
- Price: DF_j = (1+y/m)^(−m·τ_j), dirty = Σ CF_j·DF_j, clean = dirty − accrued. With w = 1 − accrued/period, τ_1 = w·n/f and τ_j = τ_1 + (j−1)/f (matches Excel PRICE/YIELD).
- Risk is analytic: D_mod = D_mac/(1+y/m); DV01 = D_mod·P·1e-4.
- Curve: DF = exp(−z(t)·t), log-linear DF interpolation, on adjusted payment dates; z-spread by Brent.
- Demand: dQ/Q = e·dP/P with dP = −D_mod·P_dirty·dy; constant-elasticity and logistic models; log-log OLS calibration with standard error.
- Data structures: frozen hashable `Bond` (schedules cached per term sheet); exact `Fraction` day-counts; batch CSR flat arrays with `np.add.reduceat` (no Python loop per bond).

## 5. Invariants, Concurrency & Edge Conditions
Guaranteed: par at yield = coupon on a coupon date (to 1e-40); price strictly decreasing in yield; yield(price(y)) = y (observed 6e-14); clean + accrued = dirty; continuity across coupon dates; convexity > 0; batch bitwise deterministic and order-invariant; an invalid row never poisons a batch. When 30/360 leaves zero time, yield is reported unidentified.

Edge cases tested: leap years, Feb/month-end 30/360, EOM roll, short/long stubs, maturity under one period, zero-coupon, settlement on a coupon date, weekend/holiday payments, yields −20% to 900%, zero-time 30/360 periods, NaN input, empty batch. 266 tests: Hypothesis properties, Excel PRICE/YIELD documentation examples, and 120 QuantLib cases (116 agree to ~3e-13; 4 differ by a documented Feb/month-end 30/360 convention).

## 6. Empirical Benchmarks
Environment: 1-vCPU Linux (Xeon 2.1 GHz), Python 3.12.3, NumPy 2.1.3, SciPy 1.14.1. Seeded synthetic universe: 5,000 distinct bonds, 1M quotes, mixed conventions, 30.8 cash flows each.

| Metric | Result |
|:--|--:|
| Price 1M quotes | 0.47 s (2.14M/s) |
| Risk 1M quotes | 1.19 s |
| Yield solve 1M quotes | 10.0 s |
| Scalar latency p50/p95/p99 (warm) | 4.6 / 5.2 / 11.1 µs |
| Batch vs scalar loop | 12.6× |
| Cold timeline build | 464 µs per distinct bond |
| Max yield round-trip error | 6.2e-14 |

## 7. Trade-Off Analysis & Scalability Limits
Trade-offs: memory for speed (about 0.75 KB per quote); flat curve extrapolation; fixed-date Indian holidays only (caller supplies festival holidays).

Bottleneck at 10×: timeline construction, 464 µs per distinct bond versus 0.5 µs per quote in the kernel; 1M distinct bonds take about 8 minutes on one core. Remedy: shard by term sheet across processes, cache per (bond, settlement), port schedules to Numba/Rust. Next: yield solve (warm-start); memory (about 7 GB at 10M quotes; chunk).

## 8. AI Assistance Audit Log
Tools: Claude (Anthropic) for design, code, tests; QuantLib 1.44 as external oracle only.
1. **Vacuous tests:** AI-written assertions ended in `or True` and could never fail. Found in review; replaced with exact Fraction/Decimal expectations.
2. **"Exact" path not exact:** accrued and clean price ran under Python's default 28-digit context while dirty used 50, so clean + accrued differed from dirty by 1e-26. A property test exposed it; all exact-path functions now share one 50-digit context decorator.
3. **Zero-time edge cases:** Hypothesis found 30 Jan to 31 Jan (0 days in 30/360) giving division by zero, and a bond one day from maturity whose 30/360 time is 0: yield is unidentifiable, yet the solver silently returned an arbitrary value. Fixed with an actual-day fallback and an explicit error (NaN in batch).
