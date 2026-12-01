"""QES and FDI results for every dummy Frame ID, and the small rules and
helpers they rest on, pinned to what the code gives today."""
from datetime import date

from tests import support
from app import app as app_module
from app import database as db
from app import db_import
from app.calc_common import fmt, get_periods, key_period, normalize_header, pct, period_label, to_num
from app.calculations_fdi import calc_fdi, calc_fdi_period_movement, fdi_component_groups
from app.calculations_qes import calc_qes, qes_detail_groups


def merged_rows(survey: str) -> dict[str, dict]:
    """Each Frame ID's records as one row, the way the pages combine them."""
    by_frame: dict[str, list] = {}
    for r in db.all_records(survey):
        by_frame.setdefault(r["frame_id"], []).append(r)
    return {fid: app_module.merged_row(records) for fid, records in sorted(by_frame.items())}


def attempt(fn, *args):
    """fn(*args), or the error it raises, as text."""
    try:
        return fn(*args)
    except Exception as exc:  # noqa: BLE001 — the error itself is the result
        return f"error: {type(exc).__name__}: {exc}"


class DummyCalculations(support.GoldenTestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()

    def test_qes_every_dummy_frame(self):
        out = {}
        for fid, row in merged_rows("QES").items():
            periods = get_periods(row)
            out[fid] = {"periods": periods, "calc": calc_qes(row, periods, "compare", "en"),
                        "details": {p: qes_detail_groups(row, p, "en") for p in periods}}
        self.assertEqual(len(out), 20)
        self.assertGolden("calc_qes", out)

    def test_qes_arabic_labels(self):
        rows = merged_rows("QES")
        out = {}
        for fid in ("F101", "F102", "F103", "F104"):  # one of each business type
            periods = get_periods(rows[fid])
            out[fid] = {"calc": calc_qes(rows[fid], periods[-1:], "single", "ar")["first"],
                        "details": qes_detail_groups(rows[fid], periods[-1], "ar")}
        self.assertGolden("calc_qes_ar", out)

    def test_fdi_every_dummy_frame(self):
        out = {}
        for fid, row in merged_rows("FDI").items():
            periods = get_periods(row)
            out[fid] = {"periods": periods, "calc": calc_fdi(row, periods, "compare"),
                        "movement": {p: calc_fdi_period_movement(row, p) for p in periods},
                        "components": {p: fdi_component_groups(row, p, "en") for p in periods}}
        self.assertEqual(len(out), 20)
        self.assertGolden("calc_fdi", out)

    def test_fdi_arabic_labels(self):
        row = merged_rows("FDI")["F101"]
        self.assertGolden("calc_fdi_ar", fdi_component_groups(row, get_periods(row)[-1], "ar"))


class SmallRules(support.GoldenTestCase):
    def test_growth_flag_as_today(self):
        # The Asset equation table's ±30 % flag: exactly 30 % IS flagged today.
        self.assertEqual(app_module.growth_flag(100, 130), 30.0)
        self.assertEqual(app_module.growth_flag(100, 70), -30.0)
        self.assertEqual(app_module.growth_flag(-200, -100), 50.0)
        self.assertIsNone(app_module.growth_flag(100, 129.99))
        self.assertIsNone(app_module.growth_flag(0, 500))
        self.assertIsNone(app_module.growth_flag(None, 500))

    def test_trend_colour(self):
        self.assertEqual(app_module.trend_cls(None, 5), "")
        self.assertEqual(app_module.trend_cls(1, 2), "trend-up")
        self.assertEqual(app_module.trend_cls(2, 1), "trend-down")
        self.assertEqual(app_module.trend_cls(2, 2), "trend-same")

    def test_number_and_text_helpers(self):
        numbers = [0, 1, -1, 1234.5, -1234567.891, 0.005, 1e9, None, "", "abc", "1,234"]
        texts = ["1,234.50", "(1,234.5)", "-12", " 7 ", "", None, "abc", "AED 1,000", 12, 12.5, "1.2.3"]
        headers = ["Total_Revenue", " Q3_2026_Total-Revenue ", "إسم المنشأة", "Licence.Number(1)",
                   "﻿FRAME_ID", "Total of (Non) Current/Assets", None]
        keys = ["Q3_2026_Total_Revenue", "q1_2025_x", "Right_Q2_2026_Total", "Total", "Q5_2026_X", "Q4_2025_"]
        self.assertGolden("helpers_numbers_text", {
            "fmt": [[repr(n), attempt(fmt, n)] for n in numbers],
            "pct": [[repr(n), attempt(pct, n)] for n in numbers],
            "to_num": [[repr(t), attempt(to_num, t)] for t in texts],
            "normalize_header": [[repr(h), attempt(normalize_header, h)] for h in headers],
            "key_period": [[k, attempt(key_period, k)] for k in keys],
            "get_periods": get_periods(dict.fromkeys(["Q3_2026_A", "Q4_2025_B", "Q1_2026_C", "Plain", "Q2_2026_D"])),
            "period_label": [[p, lang, attempt(period_label, p, lang)]
                             for p in ("Q3_2026", "Q1_2025", "bad") for lang in ("en", "ar")],
        })

    def test_quarter_helpers(self):
        self.assertGolden("helpers_quarters", {
            "fit_quarter": [[k, q, db_import.fit_quarter(k, q)]
                            for k, q in (("FDI", "Q4_2026"), ("QES", "Q4_2026"), ("FDI", "Q1_2026"), ("FDI", "x"))],
            "latest_quarter": [[str(d), k, db_import.latest_quarter(d, k)]
                               for d, k in ((date(2026, 12, 1), None), (date(2027, 2, 1), None),
                                            (date(2027, 2, 1), "FDI"), (date(2026, 2, 15), "QES"))],
            "quarter_choices": {"default": db_import.quarter_choices(), "fdi": db_import.quarter_choices(kind="FDI"),
                                "older_saved": db_import.quarter_choices("Q1_2020")},
            "clean_quarter": [[v, attempt(db_import.clean_quarter, v)] for v in ("Q3_2026", "rows", "bad", "")],
            "survey_quarters": {k: db_import.survey_quarters(k) for k in ("QES", "FDI", "AES", None)},
        })
