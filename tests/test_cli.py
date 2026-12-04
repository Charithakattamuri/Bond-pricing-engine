import csv
from datetime import date
from pathlib import Path

import pytest

from bondengine import cli
from bondengine.instruments import Bond
from bondengine.pricing import clean_price_float

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "data" / "sample_bonds.csv"


def read(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_demo_passes_all_checks():
    assert cli.demo(n=300, out_path=None) == 0


def test_sample_csv_failure_isolation_and_round_trip(tmp_path):
    out = tmp_path / "o.csv"
    ok, bad = cli.price_csv(str(SAMPLE), str(out))
    assert (ok, bad) == (200, 2)
    src, res = read(SAMPLE), read(out)
    assert [r["id"] for r in res] == [r["id"] for r in src]            # order preserved
    by_id = {r["id"]: r for r in res}
    assert "settlement" in by_id["BAD_SETTLEMENT"]["error"] and "frequency" in by_id["BAD_FREQUENCY"]["error"]
    for s, r in zip(src, res):
        if r["status"] != "ok":
            continue
        bond, settle, ytm, clean = cli.parse_row(s)
        got_y = float(r["ytm"])
        # whichever of ytm/clean the row supplied, the other must be consistent with the scalar path
        assert clean_price_float(bond, settle, got_y) == pytest.approx(float(r["clean_price"]), abs=1e-9)
        if ytm is not None:
            assert got_y == ytm
        else:
            assert float(r["clean_price"]) == pytest.approx(clean, abs=1e-7)
        assert float(r["dirty_price"]) == pytest.approx(float(r["clean_price"]) + float(r["accrued"]), rel=1e-12)


def _row(**kw):
    r = dict(id="X", issue_date="2024-01-15", maturity_date="2030-01-15", coupon_rate="0.07",
             frequency="2", day_count="30/360 US", settlement_date="2025-03-01", ytm="0.065",
             clean_price="", bdc="Following", stub="Short", eom="true")
    r.update(kw)
    return r


def write(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)


def test_row_level_errors_are_specific_and_isolated(tmp_path):
    rows = [_row(id="good"), _row(id="dc", day_count="ACT/999"), _row(id="date", issue_date="2024-13-01"),
            _row(id="nums", coupon_rate="abc"), _row(id="none", ytm="", clean_price=""),
            _row(id="neg_price", ytm="", clean_price="-5"), _row(id="good2", ytm="", clean_price="97.5")]
    write(tmp_path / "i.csv", rows)
    ok, bad = cli.price_csv(str(tmp_path / "i.csv"), str(tmp_path / "o.csv"))
    res = {r["id"]: r for r in read(tmp_path / "o.csv")}
    assert (ok, bad) == (2, 5)
    assert res["good"]["status"] == "ok" and res["good2"]["status"] == "ok"
    assert "unknown day_count" in res["dc"]["error"]
    assert "ytm or clean_price" in res["none"]["error"]
    assert res["neg_price"]["status"] == "error"


def test_missing_column_reported_and_all_bad_file_ok(tmp_path):
    r = _row(); del r["day_count"]
    write(tmp_path / "i.csv", [r])
    assert cli.price_csv(str(tmp_path / "i.csv"), str(tmp_path / "o.csv")) == (0, 1)
    assert "missing column" in read(tmp_path / "o.csv")[0]["error"]


def test_main_dispatch(tmp_path, capsys):
    assert cli.main(["make-sample", str(tmp_path / "s.csv")]) == 0
    assert cli.main(["price-csv", str(tmp_path / "s.csv"), str(tmp_path / "o.csv")]) == 0
    assert "priced" in capsys.readouterr().out
