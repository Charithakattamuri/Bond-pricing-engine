"""HTTP API + single-page UI.

    python run.py serve            ->  http://127.0.0.1:8000   (UI at /, interactive docs at /docs)

Every endpoint is a thin wrapper over the library: no pricing logic lives here. Engine
``ValueError``s (bad term sheet, settlement outside the bond's life, unsolvable price) become
HTTP 422 with a plain-language message, never a 500.
"""
from __future__ import annotations

import math
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field, model_validator

from ..batchio import make_sample_text, price_rows
from ..conventions import BusinessDayConvention, Calendar, DayCount
from ..demand import ConstantElasticityDemand, LogisticDemand, yield_shock_demand
from ..instruments import Bond, StubRule
from ..market import YieldCurve
from ..pricing import (accrued_interest, clean_price_exact, clean_price_float, dirty_price_curve,
                       risk_measures, yield_from_clean, z_spread)
from ..schedule import build_schedule
from .ui import INDEX_HTML

MAX_BATCH_ROWS = 100_000

app = FastAPI(title="Bond Pricing Engine", version="0.1.0",
              description="Deterministic bond pricing: yield/price, curve + z-spread, demand response, batch.")


@app.exception_handler(ValueError)
async def _value_error(_: Request, exc: ValueError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


# ------------------------------------------------------------------ request models
class BondIn(BaseModel):
    issue_date: date
    maturity_date: date
    coupon_rate: Decimal = Field(description="annual rate as a fraction, e.g. 0.0575 for 5.75%")
    frequency: Literal[0, 1, 2, 4, 12] = 2
    day_count: DayCount = DayCount.THIRTY_360_US
    bdc: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    stub: StubRule = StubRule.SHORT
    eom: bool = True

    def to_bond(self) -> Bond:
        return Bond(self.issue_date, self.maturity_date, self.coupon_rate, self.frequency,
                    day_count=self.day_count, bdc=self.bdc, stub=self.stub, eom=self.eom,
                    calendar=Calendar.india())


class PriceIn(BaseModel):
    bond: BondIn
    settlement_date: date
    ytm: float | None = Field(None, description="yield as a fraction, e.g. 0.065")
    clean_price: float | None = None

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.ytm is None) == (self.clean_price is None):
            raise ValueError("provide exactly one of ytm or clean_price")
        return self


class CurveIn(BaseModel):
    tenors: list[float]
    zero_rates: list[float] = Field(description="continuously compounded, as fractions")
    method: Literal["loglinear_df", "linear_zero"] = "loglinear_df"


class CurvePriceIn(BaseModel):
    bond: BondIn
    settlement_date: date
    curve: CurveIn
    spread: float = Field(0.0, description="parallel z-spread as a fraction (0.01 = 100 bp)")
    market_clean_price: float | None = Field(None, description="if given, the z-spread to this price is solved")


class DemandModelIn(BaseModel):
    type: Literal["constant", "logistic"] = "constant"
    q0: float = 1_000_000.0
    p0: float = 100.0
    eps: float = 1.5
    q_max: float = 1_000_000.0
    k: float = 0.3
    p50: float = 100.0

    def build(self):
        if self.type == "constant":
            return ConstantElasticityDemand(self.q0, self.p0, self.eps)
        return LogisticDemand(self.q_max, self.k, self.p50)


class DemandIn(BaseModel):
    bond: BondIn
    settlement_date: date
    ytm: float
    dy: float = Field(description="yield shock as a fraction, e.g. 0.001 for +10 bp")
    model: DemandModelIn = DemandModelIn()


class BatchIn(BaseModel):
    rows: list[dict[str, str]]


def _finite(d: dict) -> dict:
    """JSON has no NaN/inf: report them as null."""
    return {k: (None if isinstance(v, float) and not math.isfinite(v) else v) for k, v in d.items()}


# ------------------------------------------------------------------ routes
@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def index():
    return INDEX_HTML


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/sample", response_class=PlainTextResponse)
def sample(n: int = 12):
    return make_sample_text(max(1, min(n, 500)), with_bad_rows=True)


@app.post("/api/price")
def price(req: PriceIn):
    bond, s = req.bond.to_bond(), req.settlement_date
    y = req.ytm if req.ytm is not None else yield_from_clean(bond, s, req.clean_price)
    r = risk_measures(bond, s, y)
    accrued = accrued_interest(bond, s)
    flows = build_schedule(bond).future_cashflows(s)
    return {
        "ytm": y,
        "clean_price": clean_price_float(bond, s, y),
        "clean_price_exact": f"{clean_price_exact(bond, s, y):.10f}",
        "dirty_price": r.dirty,
        "accrued": float(accrued),
        "macaulay": r.macaulay, "modified": r.modified, "convexity": r.convexity, "dv01": r.dv01,
        "cashflows": [{"pay_date": f.pay_date.isoformat(), "amount": float(f.amount * 100 / bond.face),
                       "kind": f.kind} for f in flows],
    }


@app.post("/api/curve")
def curve_price(req: CurvePriceIn):
    bond, s = req.bond.to_bond(), req.settlement_date
    curve = YieldCurve(tuple(req.curve.tenors), tuple(req.curve.zero_rates), req.curve.method)
    accrued = float(accrued_interest(bond, s))
    dirty = dirty_price_curve(bond, s, curve, req.spread)
    flows = build_schedule(bond).future_cashflows(s)
    rows = []
    for f in flows:
        t = max(0, (f.pay_date - s).days) / 365.0
        rows.append({"pay_date": f.pay_date.isoformat(), "t": t, "kind": f.kind,
                     "amount": float(f.amount * 100 / bond.face),
                     "discount_factor": float(curve.discount_factor(t, req.spread))})
    out = {"dirty_price": dirty, "clean_price": dirty - accrued, "accrued": accrued, "cashflows": rows,
           "z_spread": None}
    if req.market_clean_price is not None:
        out["z_spread"] = z_spread(bond, s, curve, req.market_clean_price + accrued)
    return out


@app.post("/api/demand")
def demand(req: DemandIn):
    res = yield_shock_demand(req.bond.to_bond(), req.settlement_date, req.ytm, req.dy, req.model.build())
    return _finite(asdict(res))


@app.post("/api/batch")
def batch(req: BatchIn):
    if len(req.rows) > MAX_BATCH_ROWS:
        raise ValueError(f"too many rows ({len(req.rows)}); the limit is {MAX_BATCH_ROWS}")
    results = price_rows(req.rows)
    ok = sum(r["status"] == "ok" for r in results)
    return {"ok": ok, "failed": len(results) - ok, "results": results}
