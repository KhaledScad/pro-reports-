"""The survey registry (app/domain/surveys.py): its lookups and its rules,
and that every list the app now reads from it is what it was before the
registry existed — QES, FDI, AES and FIS behave exactly as before."""
import ast
import hashlib
import unittest
from pathlib import Path
from unittest import mock

from tests import support  # noqa: F401 — the isolation, then the app
from app import app as app_module
from app import calculations_qes, db_import, excel_utils
from app import database as db
from app.domain import surveys

ALL = (1, 2, 3, 4)


class Lookups(unittest.TestCase):
    def test_codes_by_department_and_role(self):
        self.assertEqual(surveys.codes(), ["QES", "FDI", "AES", "FIS"])
        self.assertEqual(surveys.codes(role=surveys.SURVEY), ["QES", "FDI"])
        self.assertEqual(surveys.codes(role=surveys.REFERENCE), ["AES", "FIS"])
        self.assertEqual(surveys.codes(department=surveys.ECONOMIC), ["QES", "FDI", "AES", "FIS"])
        self.assertEqual(surveys.codes(department=surveys.SOCIAL), [])
        self.assertEqual(surveys.codes(surveys.ECONOMIC, surveys.SURVEY), ["QES", "FDI"])

    def test_get_and_resolve(self):
        self.assertIs(surveys.get(" qes "), surveys.get("QES"))
        self.assertIsNone(surveys.get("FISQ"))  # an earlier code is not a current one …
        self.assertEqual(surveys.resolve("fisq").code, "FDI")  # … but still resolves
        self.assertIsNone(surveys.resolve("XYZ"))
        self.assertIsNone(surveys.resolve(None))
        self.assertEqual(surveys.renamed(), {"FDI": "FISQ"})

    def test_departments(self):
        self.assertEqual(surveys.department_of("QES").code, surveys.ECONOMIC)
        self.assertEqual(surveys.department_of("fisq").code, surveys.ECONOMIC)
        self.assertIsNone(surveys.department_of("XYZ"))
        economic, social = surveys.DEPARTMENTS[surveys.ECONOMIC], surveys.DEPARTMENTS[surveys.SOCIAL]
        self.assertEqual((economic.label("en"), economic.label("ar")), ("Economic Surveys", "الاستبيانات الاقتصادية"))
        self.assertEqual((social.label("en"), social.label("ar")), ("Social Surveys", "الاستبيانات الاجتماعية"))

    def test_id_fields(self):
        frame, sample = surveys.ID_FIELDS[surveys.FRAME_ID], surveys.ID_FIELDS[surveys.SAMPLE_ID]
        self.assertEqual((frame.label("en"), frame.label("ar")), ("Frame ID", "رقم الإطار"))
        self.assertEqual((sample.label("en"), sample.label("ar")), ("Sample ID", "رقم العينة"))
        for code in ("QES", "FDI", "AES", "FIS", "FISQ"):
            self.assertIs(surveys.id_field(code), frame)
        self.assertIs(surveys.id_field("XYZ"), frame)  # as everywhere before the registry

    def test_quarters(self):
        self.assertEqual(surveys.quarters("QES"), ALL)
        self.assertEqual(surveys.quarters("fdi"), (1, 2, 3))
        self.assertEqual(surveys.quarters("AES"), ALL)  # an annual filing: no quarter list of its own
        self.assertEqual(surveys.quarters("FISQ"), ALL)  # only a current code has quarters, as before
        self.assertEqual(surveys.quarters(None), ALL)

    def test_survey_flags(self):
        qes, fdi, aes = surveys.get("QES"), surveys.get("FDI"), surveys.get("AES")
        self.assertTrue(qes.calculations and fdi.calculations and not aes.calculations)
        self.assertTrue(all(s.establishments for s in surveys.SURVEYS))  # all economic today
        self.assertEqual(qes.key_columns, surveys.LICENCE_COLUMNS)
        self.assertEqual(aes.key_columns, ())
        self.assertEqual((qes.label("en"), fdi.label("ar")), ("Quarter Economic Survey", "مسح الاستثمار الأجنبي المباشر"))


class Rules(unittest.TestCase):
    """A registry entry the rest of the app could not handle is refused when the module loads."""

    def refused(self, *entries):
        with mock.patch.object(surveys, "SURVEYS", surveys.SURVEYS + entries):
            with self.assertRaises(ValueError):
                surveys._check()

    def test_bad_entries(self):
        S = surveys.Survey
        self.refused(S("LFS", "L", "L", surveys.SOCIAL, surveys.SAMPLE_ID, establishments=True))  # social: no establishments
        self.refused(S("XYZ", "X", "X", "cultural", surveys.FRAME_ID))  # unknown department
        self.refused(S("XYZ", "X", "X", surveys.SOCIAL, "national_id"))  # unknown ID field
        self.refused(S("XYZ", "X", "X", surveys.SOCIAL, surveys.SAMPLE_ID, role="page"))  # unknown role
        self.refused(S("QES", "X", "X", surveys.ECONOMIC, surveys.FRAME_ID))  # a code used twice
        self.refused(S("XYZ", "X", "X", surveys.ECONOMIC, surveys.FRAME_ID, old_codes=("FISQ",)))  # an old code used twice
        self.refused(S("lfs", "L", "L", surveys.SOCIAL, surveys.SAMPLE_ID))  # not upper case
        self.refused(S("XYZ", "X", "X", surveys.SOCIAL, surveys.SAMPLE_ID, quarters=(1, 5)))  # no quarter 5

    def test_good_entry_passes(self):
        lfs = surveys.Survey("LFS", "Labour Force Survey", "مسح القوى العاملة", surveys.SOCIAL, surveys.SAMPLE_ID)
        with mock.patch.object(surveys, "SURVEYS", surveys.SURVEYS + (lfs,)):
            surveys._check()

    def test_imports_nothing_from_the_app(self):
        tree = ast.parse(Path(surveys.__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0, "no relative import")
                self.assertIn(node.module, ("__future__", "dataclasses"))
            elif isinstance(node, ast.Import):
                self.fail("no plain import expected")


class SameAsBefore(unittest.TestCase):
    """What the app read before the registry, unchanged."""

    def test_lists(self):
        self.assertEqual(db.SURVEY_TYPES, ["QES", "FDI"])
        self.assertEqual(db.ANNUAL_ISIC_SOURCES, ["AES", "FIS"])
        self.assertEqual(db.RENAMED_DBS, {"FDI": "FISQ"})
        self.assertEqual(db.ALL_DB_NAMES, ["main", "QES", "FDI", "AES", "FIS", "history", "feedback"])
        self.assertEqual(db_import.DATASETS, ["QES", "FDI", "AES", "FIS"])
        self.assertEqual(app_module.SURVEY_LABELS, {"QES": "Quarter Economic Survey", "FDI": "Foreign Direct Investment Survey"})
        self.assertEqual(app_module.CALCULATED_TYPES, {"QES", "FDI"})
        self.assertEqual(app_module.RENAMED_TYPES, {"FISQ": "FDI"})
        self.assertEqual(app_module.FRAME_MAP_TYPES, ["QES", "FDI"])
        self.assertEqual(app_module.UPLOAD_KINDS, {"QES", "FDI", "AES", "FIS", "ACCOUNTS", "ASSIGN_QES", "ASSIGN_FDI",
                                                  "MAP_QES", "MAP_FDI"})
        self.assertEqual(calculations_qes.LICENSE_NUMBER, ["Licence_Number", "License_Number", "LIC_NO"])

    def test_quarters(self):
        for kind, want in (("QES", ALL), ("fdi", (1, 2, 3)), ("FDI", (1, 2, 3)), ("AES", ALL), ("FIS", ALL),
                           ("FISQ", ALL), (None, ALL), ("", ALL)):
            self.assertEqual(db_import.survey_quarters(kind), want, kind)
        self.assertEqual(db_import.ALL_QUARTERS, ALL)
        self.assertEqual(db_import.fit_quarter("FDI", "Q4_2026"), "Q3_2026")
        self.assertEqual(db_import.fit_quarter("QES", "Q4_2026"), "Q4_2026")

    def test_frame_id_headers(self):
        # The nine header texts the Excel reader recognised before, byte for byte
        # (a fingerprint of the original set, Arabic spellings included).
        tokens = excel_utils.FRAME_ID_TOKENS
        self.assertEqual(len(tokens), 9)
        fingerprint = hashlib.sha256("\n".join(sorted(tokens)).encode("utf-8")).hexdigest()
        self.assertEqual(fingerprint, FRAME_HEADERS_SHA256)
        for header in ("Frame_ID", "FRAME ID", "Frame", "ID", "Establishment_ID", "Establishment Number"):
            self.assertTrue(excel_utils._is_frame_header_cell(header), header)
        self.assertFalse(excel_utils._is_frame_header_cell("Licence_Number"))


FRAME_HEADERS_SHA256 = "151968153a31bdd11ad388cda42a682ade3636d514820354b748c5b8b4501797"  # of the set in excel_utils.py before the registry
