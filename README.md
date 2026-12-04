# High-Precision Bond Pricing Engine

Deterministic, high-throughput fixed-rate bond pricing: term-sheet conventions, day-count
fractions, cash-flow schedules, clean/dirty price, yield solving, duration/convexity/DV01 and a
vectorized batch engine. Two numerical paths share one cash-flow timeline: an **exact** path
(50-digit `Decimal` over exact `Fraction` timings) for audit, and a **float64/NumPy** path for speed.

## Run (one command)

```bash
make run          # docker build + run: end-to-end demo and invariant self-checks (~5 s run time)
```

No `make`? Use the raw commands:

```bash
docker build -t bondengine . && docker run --rm bondengine      # same as `make run`
docker run --rm bondengine pytest -q                            # full test suite
```

Without Docker (needs [uv](https://docs.astral.sh/uv/)):

```bash
uv sync --frozen
uv run --no-sync python run.py demo
uv run --no-sync pytest -q
uv run --no-sync python benchmarks/bench_batch.py               # throughput / latency benchmark
```

The demo exits non-zero if any invariant fails. Dependencies are pinned in `pyproject.toml` and
locked in `uv.lock`; the image uses a pinned base image and `uv sync --frozen`.

### Price your own bonds (CSV)

```bash
python run.py price-csv data/sample_bonds.csv output/priced.csv
```

Columns: `id, issue_date, maturity_date, coupon_rate, frequency, day_count, settlement_date` plus
`ytm` **or** `clean_price` (ytm wins if both); optional `bdc, stub, eom`. Dates are ISO.
`day_count` is one of `30/360 US`, `30/360 BOND`, `30E/360`, `ACT/360`, `ACT/365F`,
`ACT/ACT ISDA`, `ACT/ACT ICMA`. A bad row yields a row-level error message; it never affects the
other rows. `frequency` is 0 (zero-coupon), 1, 2, 4 or 12.

## Execution flow

```
Bond (frozen, validated term sheet)
  -> build_schedule      backward from maturity, short/long stub, EOM roll, ICMA segments  [cached per term sheet]
  -> build_timeline      (bond, settlement) -> exact tau_j (Fraction), cash_j (Decimal), accrued
  -> scalar paths        price_exact (Decimal) | price_float | yield (Brent) | risk (analytic)
  -> batch engine        CSR flat arrays -> price / risk / yield for 10^5..10^6 quotes in NumPy
```

## Layout

| Path | Purpose |
|---|---|
| `src/bondengine/conventions/` | day-counts (exact `Fraction`), calendars + business-day rules, month arithmetic |
| `src/bondengine/instruments/` | immutable, validated `Bond` term sheet |
| `src/bondengine/schedule/` | schedule generation, stubs, coupon amounts |
| `src/bondengine/pricing/` | timeline, price (exact/float), Brent yield solver, risk |
| `src/bondengine/batch/` | CSR portfolio, vectorized price/risk/yield |
| `src/bondengine/cli.py`, `run.py` | demo, CSV pricer |
| `tests/` | unit, edge-case, property (Hypothesis) and oracle tests |
| `tools/gen_quantlib_reference.py` | regenerates the QuantLib oracle data (QuantLib is *not* a dependency) |
| `benchmarks/` | benchmark script and results |

## Conventions and decisions (the ones worth knowing)

* **Price convention:** street/ISMA style, identical to Excel `PRICE`/`YIELD` for regular periods:
  discount factor `(1 + y/m)^(-m*tau)`, `m` = coupon frequency (zero-coupon: annual unless given).
  `w = 1 - accrued/period` is the remaining fraction of the current period, so price is
  continuous across coupon dates and `clean + accrued = dirty` always holds.
* **Uniform periods:** after the first coupon each period counts as exactly one period. QuantLib
  instead accumulates raw 30/360 day fractions, which differ in Feb / month-end quirk periods;
  the test-suite documents and bounds this (4 of 120 oracle cases).
* **Accrual dates are unadjusted; only payment dates are business-day adjusted.** A coupon whose
  accrual period ended on or before settlement belongs to the seller.
* **Holidays:** the India calendar knows fixed-date national holidays only. Festival holidays follow
  lunar calendars; pass them via `Calendar.india(extra_holidays=...)`.
* **Yield solver:** Brent on an expanding bracket (never leaves the domain `1 + y/m > 0`); the batch
  solver is a bracketed, safeguarded Newton with active-set compaction.
* **Float vs exact:** float64 is used for speed; parity with the Decimal path is asserted at 1e-12.
  Batch vs scalar is *not* bitwise (summation order), but batch is bitwise deterministic and
  order-invariant.

## Validation

* Published Excel `PRICE`/`YIELD` documentation examples.
* 120 random bonds against QuantLib 1.44 (accrued, clean price, Macaulay/modified duration, convexity).
* Hypothesis property tests: monotonic price, round trip `yield(price(y)) = y`, schedule structure,
  batch-vs-exact parity, failure isolation, zero-length 30/360 periods, extreme yields.
