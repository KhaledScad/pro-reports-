"""The survey registry (app/domain/surveys.py): its lookups and its rules,
that every list the app now reads from it is what it was before the
registry existed — QES, FDI, AES and FIS behave exactly as before — and that
LFS is registered as a social survey but not switched on, and that its
records will read correctly once it is (F11)."""
import ast
import contextlib
import dataclasses
import hashlib
import json
import unittest
from pathlib import Path
from unittest import mock

from tests import support  # the isolation, then the app
from app import app as app_module
from app import calculations_qes, db_import, excel_utils
from app import database as db
from app.domain import surveys
from app.domain.lfs import household
from app.dummy_data import lfs_dummy_records

ALL = (1, 2, 3, 4)


class Lookups(unittest.TestCase):
    def test_codes_by_department_and_role(self):
        self.assertEqual(surveys.codes(), ["QES", "FDI", "AES", "FIS"])
        self.assertEqual(surveys.codes(role=surveys.SURVEY), ["QES", "FDI"])
        self.assertEqual(surveys.codes(role=surveys.REFERENCE), ["AES", "FIS"])
        self.assertEqual(surveys.codes(department=surveys.ECONOMIC), ["QES", "FDI", "AES", "FIS"])
        self.assertEqual(surveys.codes(department=surveys.SOCIAL), [])  # LFS is not switched on
        self.assertEqual(surveys.codes(surveys.ECONOMIC, surveys.SURVEY), ["QES", "FDI"])
        self.assertEqual(surveys.codes(include_disabled=True), ["QES", "FDI", "AES", "FIS", "LFS"])
        self.assertEqual(surveys.codes(surveys.SOCIAL, include_disabled=True), ["LFS"])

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
        self.assertEqual((frame.plural("en"), frame.plural("ar")), ("Frame IDs", "أرقام الإطار"))
        self.assertEqual((sample.plural("en"), sample.plural("ar")), ("Sample IDs", "أرقام العينة"))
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
        self.assertTrue(all(s.establishments for s in surveys.surveys(surveys.ECONOMIC, include_disabled=True)))
        self.assertFalse(any(s.establishments for s in surveys.surveys(surveys.SOCIAL, include_disabled=True)))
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
        self.refused(S("XYZ", "X", "X", surveys.SOCIAL, surveys.SAMPLE_ID, establishments=True))  # social: no establishments
        self.refused(S("XYZ", "X", "X", "cultural", surveys.FRAME_ID))  # unknown department
        self.refused(S("XYZ", "X", "X", surveys.SOCIAL, "national_id"))  # unknown ID field
        self.refused(S("XYZ", "X", "X", surveys.SOCIAL, surveys.SAMPLE_ID, role="page"))  # unknown role
        self.refused(S("QES", "X", "X", surveys.ECONOMIC, surveys.FRAME_ID))  # a code used twice
        self.refused(S("XYZ", "X", "X", surveys.ECONOMIC, surveys.FRAME_ID, old_codes=("FISQ",)))  # an old code used twice
        self.refused(S("xyz", "X", "X", surveys.SOCIAL, surveys.SAMPLE_ID))  # not upper case
        self.refused(S("XYZ", "X", "X", surveys.SOCIAL, surveys.SAMPLE_ID, quarters=(1, 5)))  # no quarter 5
        # Switched on with a detail still pending.
        self.refused(S("XYZ", "X", "X", surveys.SOCIAL, surveys.SAMPLE_ID, quarters=surveys.PENDING))
        self.refused(S("XYZ", "X", "X", surveys.SOCIAL, surveys.SAMPLE_ID, key_columns=surveys.PENDING))
        # The ISIC cross-check: establishments only, against a reference survey.
        self.refused(S("XYZ", "X", "X", surveys.SOCIAL, surveys.SAMPLE_ID, annual_isic="AES"))
        self.refused(S("XYZ", "X", "X", surveys.ECONOMIC, surveys.FRAME_ID, establishments=True, annual_isic="QES"))
        self.refused(S("XYZ", "X", "X", surveys.ECONOMIC, surveys.FRAME_ID, establishments=True, annual_isic="NONE"))

    def test_good_entries_pass(self):
        S = surveys.Survey
        for entry in (S("XYZ", "X", "X", surveys.SOCIAL, surveys.SAMPLE_ID),
                      S("XYZ", "X", "X", surveys.SOCIAL, surveys.SAMPLE_ID,  # registered, details to come
                        quarters=surveys.PENDING, key_columns=surveys.PENDING, enabled=False)):
            with mock.patch.object(surveys, "SURVEYS", surveys.SURVEYS + (entry,)):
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


@contextlib.contextmanager
def lfs_switched_on():
    """The registry as if LFS were switched on. Its quarters and key columns
    here are made up for this test alone — the real ones are still pending."""
    lfs = dataclasses.replace(surveys.get("LFS"), enabled=True, quarters=(1,), key_columns=("TEST_ONLY",))
    with mock.patch.object(surveys, "SURVEYS", tuple(lfs if s.code == "LFS" else s for s in surveys.SURVEYS)), \
            mock.patch.dict(surveys._BY_CODE, {"LFS": lfs}):
        surveys._check()
        yield lfs


class LabourForceSurvey(unittest.TestCase):
    """LFS: the first social survey, registered but not switched on yet."""

    @classmethod
    def setUpClass(cls):
        support.reset_data(surveys=False)

    def test_registered_as_a_social_survey(self):
        lfs = surveys.get("lfs")
        self.assertEqual((lfs.label("en"), lfs.label("ar")), ("Labour Force Survey", "مسح القوى العاملة"))
        self.assertEqual(lfs.role, surveys.SURVEY)
        self.assertEqual(surveys.department_of("LFS").code, surveys.SOCIAL)
        self.assertEqual(surveys.department_of("LFS").label("en"), "Social Surveys")
        self.assertEqual(lfs.db_file, "lfs.db")
        self.assertEqual(db._local_path("LFS").name, lfs.db_file)  # the file name rule of qes.db
        self.assertFalse(lfs.establishments or lfs.calculations or lfs.old_codes or lfs.annual_isic)
        # Not given yet: never guessed.
        self.assertIs(lfs.quarters, surveys.PENDING)
        self.assertIs(lfs.key_columns, surveys.PENDING)
        # Its pages, built on placeholders, open to admins before it is switched on.
        self.assertEqual((lfs.pages, lfs.admin_pages), (("lfs_validation", "comparison"), True))
        self.assertEqual({(s.pages, s.admin_pages) for s in surveys.SURVEYS if s.code != "LFS"},
                         {(("calculations", "comparison"), False)})

    def test_sample_id_label(self):
        field = surveys.id_field("LFS")
        self.assertEqual(field.code, surveys.SAMPLE_ID)
        self.assertEqual((field.label("en"), field.label("ar")), ("Sample ID", "رقم العينة"))
        self.assertNotIn("Frame", field.label("en"))
        self.assertNotEqual(field.label("ar"), surveys.ID_FIELDS[surveys.FRAME_ID].label("ar"))

    def test_hidden_from_non_admins(self):
        lfs = surveys.get("LFS")
        self.assertFalse(lfs.enabled)
        self.assertEqual(surveys.for_department(surveys.SOCIAL), ())
        self.assertEqual(surveys.for_department(surveys.SOCIAL, admin=False), ())
        self.assertEqual(surveys.for_department(surveys.SOCIAL, admin=True), (lfs,))
        economic = (surveys.get("QES"), surveys.get("FDI"))  # no reference surveys on a department's page
        self.assertEqual(surveys.for_department(surveys.ECONOMIC), economic)
        self.assertEqual(surveys.for_department(surveys.ECONOMIC, admin=True), economic)
        with lfs_switched_on() as on:
            self.assertEqual(surveys.for_department(surveys.SOCIAL), (on,))

    def test_no_upload_or_import_slot(self):
        for listed in (db.SURVEY_TYPES, db.ANNUAL_ISIC_SOURCES, db.ALL_DB_NAMES, db_import.DATASETS,
                       app_module.SURVEY_LABELS, app_module.CALCULATED_TYPES, app_module.FRAME_MAP_TYPES):
            self.assertNotIn("LFS", listed)
        self.assertEqual([k for k in app_module.UPLOAD_KINDS if "LFS" in k], [])

    def test_pages_for_admins_only(self):
        # Built on placeholders (step 7): an admin opens them, with no data; nobody else does.
        admin = support.client("admin")
        for path in ("/survey/lfs", "/compare/lfs"):
            r = admin.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertIn("No LFS data yet.", r.text)
            self.assertEqual(support.client("fatima").get(path).location, "/dashboard")
        self.assertFalse((Path(db.LOCAL_DATA_DIR) / "lfs.db").exists())

    def test_no_database_file(self):
        db.init_db()
        for folder in (db.LOCAL_DATA_DIR, db.DURABLE_DATA_DIR):
            self.assertFalse((Path(folder) / "lfs.db").exists(), folder)
        self.assertTrue((Path(db.LOCAL_DATA_DIR) / "qes.db").exists())  # the check looks in the right folder

    def test_no_frame_map_name_alignment_or_annual_isic(self):
        # Establishment data only: QES and FDI as before …
        for code, source in (("QES", "AES"), ("FDI", "FIS")):
            self.assertTrue(surveys.uses_frame_map(code), code)
            self.assertTrue(surveys.aligns_column_names(code), code)
            self.assertEqual(surveys.annual_isic_source(code), source)
        self.assertTrue(surveys.aligns_column_names("AES"))  # read through the same path as before
        # … never LFS: not now, and not once it is switched on.
        for state in (contextlib.nullcontext(), lfs_switched_on()):
            with state:
                self.assertFalse(surveys.uses_frame_map("LFS"))
                self.assertFalse(surveys.aligns_column_names("LFS"))
                self.assertIsNone(surveys.annual_isic_source("LFS"))

    def test_records_skip_frame_map_and_name_alignment(self):
        # Reading records (database.all_records), with LFS switched on: its
        # records go through none of the establishment steps — the Frame ID
        # map, the name alignment and the three that place quarters by column
        # name (F11) —; QES's go through all five, as before. Nothing is read
        # or written: the database connection is a stand-in.
        with lfs_switched_on(), \
                mock.patch.object(db, "SURVEY_TYPES", db.SURVEY_TYPES + ["LFS"]), \
                mock.patch.object(db, "get_conn", mock.MagicMock()), \
                mock.patch.object(db, "_file_stamp", lambda path: ("test",)), \
                mock.patch.object(db, "_normalize_stored_columns") as normalize, \
                mock.patch.object(db, "_quarter_uploads_first") as quarter_uploads, \
                mock.patch.object(db, "_database_quarters_only") as database_quarters, \
                mock.patch.object(db, "_apply_frame_map") as frame_map, \
                mock.patch.object(db, "_align_database_names") as align, \
                mock.patch.dict(db._records_cache, clear=True):
            steps = (normalize, quarter_uploads, database_quarters, frame_map, align)
            db.all_records("LFS")
            for step in steps:
                step.assert_not_called()
            db.all_records("QES")
            for step in steps:
                step.assert_called_once()

    def test_quarters_in_column_names(self):
        # Establishment data keeps each quarter in Q#_YYYY_ column names; LFS
        # person rows carry it as a value (Quarter, Year), on or off.
        for code in ("QES", "FDI"):
            self.assertTrue(surveys.quarters_in_column_names(code), code)
        for state in (contextlib.nullcontext(), lfs_switched_on()):
            with state:
                self.assertFalse(surveys.quarters_in_column_names("LFS"))
        self.assertFalse(surveys.quarters_in_column_names("NOPE"))

    def test_records_keep_a_database_import(self):
        # F11: once LFS is switched on, reading its records keeps every row,
        # the database import's as well as the Excel upload's, unchanged. Its
        # rows give the quarter as a value, so a database row with no Q#_YYYY_
        # column is not "a row with no quarter". Dummy households only, in the
        # temporary lfs.db.
        records = lfs_dummy_records()
        half = len(records) // 2
        excel, database = records[:half], records[half:]

        def kept(rows):
            return sorted((r["frame_id"], json.dumps(r["data"], sort_keys=True, ensure_ascii=False)) for r in rows)

        try:
            with lfs_switched_on(), mock.patch.object(db, "SURVEY_TYPES", db.SURVEY_TYPES + ["LFS"]):
                db.create_records_table("LFS")
                db.replace_records("LFS", excel, "LFS_dummy_households.xlsx")
                db.replace_records("LFS", database, db.DATABASE_SOURCE + "LFS view")
                support.clear_caches()
                read = db.all_records("LFS")
                self.assertEqual(sum(1 for r in read if db.from_database(r)), len(database))
                self.assertEqual(kept(read), kept(records))
                self.assertEqual(len(household.people(read)), len(records))  # the LFS pages read them all
        finally:
            support.reset_data(surveys=False)  # no lfs.db left behind for the other tests
