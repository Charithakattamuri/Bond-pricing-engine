"""Generate tests/data/ql_reference.json from QuantLib (independent oracle).

NOT a project dependency. Run in a scratch venv:
    uv venv /tmp/qlenv && uv pip install --python /tmp/qlenv/bin/python QuantLib==1.44
    /tmp/qlenv/bin/python tools/gen_quantlib_reference.py
The committed JSON is what the test-suite reads; QuantLib is never needed to run tests.
"""
import json
import random
from datetime import date, timedelta

import QuantLib as ql

random.seed(20241)
FREQ = {1: ql.Annual, 2: ql.Semiannual, 4: ql.Quarterly}
cases = []


def qd(d): return ql.Date(d.day, d.month, d.year)


for i in range(120):
    freq = random.choice([1, 2, 4])
    dc_name = random.choice(["30/360 US", "30E/360", "ACT/ACT ICMA"])
    issue = date(2015, 1, 1) + timedelta(days=random.randint(0, 3000))
    tenor_y = random.randint(1, 15)
    mat = date(issue.year + tenor_y, issue.month, min(issue.day, 28)) + timedelta(days=random.choice([0, 0, 0, 17, 45]))
    if random.random() < 0.15:  # month-end maturities
        mat = date(mat.year, mat.month, 28) + timedelta(days=4); mat = mat - timedelta(days=mat.day)
    if mat <= issue + timedelta(days=60):
        continue
    settle = issue + timedelta(days=random.randint(0, (mat - issue).days - 1))
    coupon = round(random.uniform(0.01, 0.12), 4)
    y = round(random.uniform(0.005, 0.15), 5)
    cal = ql.NullCalendar()
    eom = (mat + timedelta(days=1)).day == 1  # maturity is a month-end
    sched = ql.Schedule(qd(issue), qd(mat), ql.Period(FREQ[freq]), cal, ql.Unadjusted, ql.Unadjusted,
                        ql.DateGeneration.Backward, eom)
    dc = {"30/360 US": ql.Thirty360(ql.Thirty360.USA), "30E/360": ql.Thirty360(ql.Thirty360.European),
          "ACT/ACT ICMA": ql.ActualActual(ql.ActualActual.ISMA, sched)}[dc_name]
    bond = ql.FixedRateBond(0, 100.0, sched, [coupon], dc)
    ir = ql.InterestRate(y, dc, ql.Compounded, FREQ[freq])
    sd = qd(settle)
    clean = ql.BondFunctions.cleanPrice(bond, ir, sd)
    accr = ql.BondFunctions.accruedAmount(bond, sd)
    cases.append(dict(issue=issue.isoformat(), maturity=mat.isoformat(), settle=settle.isoformat(),
                      freq=freq, dc=dc_name, coupon=coupon, ytm=y, eom=eom,
                      clean=clean, accrued=accr,
                      mod_dur=ql.BondFunctions.duration(bond, ir, ql.Duration.Modified, sd),
                      mac_dur=ql.BondFunctions.duration(bond, ir, ql.Duration.Macaulay, sd),
                      convexity=ql.BondFunctions.convexity(bond, ir, sd),
                      n_flows=len([c for c in bond.cashflows() if c.date() > sd])))
json.dump(cases, open("tests/data/ql_reference.json", "w"), indent=1)
print(len(cases), "cases")
