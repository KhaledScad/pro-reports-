"""Reading uploaded Excel files: survey sheets (whole file and one quarter),
the Account sheet, the auditor list and the Frame ID map — all dummy or
made up."""
from tests import support
from app import excel_utils
from app.calc_common import get_periods


def summary(records: list[dict], notes: list[str]) -> dict:
    """What an upload made of a sheet: its Frame IDs, quarters and columns."""
    keys = dict.fromkeys(k for r in records for k in r["data"])
    return {"count": len(records), "frames": [r["frame_id"] for r in records], "periods": get_periods(keys),
            "columns": sorted(keys), "notes": notes}


def attempt(fn, *args):
    try:
        return fn(*args)
    except ValueError as exc:
        return f"error: {exc}"


class SurveySheets(support.GoldenTestCase):
    def test_dummy_workbooks(self):
        out = {}
        for survey in ("QES", "FDI"):
            content = support.dummy_workbook(survey)
            out[survey] = {"sheets": excel_utils.sheet_names(content),
                           **summary(*excel_utils.rows_for_survey(content))}
        self.assertGolden("excel_dummy_workbooks", out)

    def test_sample_data_files(self):
        out = {}
        for path in sorted(support.SAMPLE_DIR.glob("*.xlsx")):
            if path.name == "Account.xlsx":
                continue  # accounts are covered with made-up rows below
            out[path.name] = summary(*excel_utils.rows_for_survey(path.read_bytes()))
        self.assertEqual(len(out), 4)
        self.assertGolden("excel_sample_files", out)

    def test_one_quarter_upload(self):
        qes, fdi = support.dummy_workbook("QES"), support.dummy_workbook("FDI")
        out = {"QES as Q2_2026": summary(*excel_utils.rows_for_quarter(qes, None, "Q2_2026")),
               "FDI as Q3_2026": summary(*excel_utils.rows_for_quarter(fdi, None, "Q3_2026")),
               "QES as Q2_2027 (not in the file)": attempt(excel_utils.rows_for_quarter, qes, None, "Q2_2027")}
        plain_sheet = support.workbook_bytes("Q", ["FRAME_ID", "Total_Revenue", "Licence_Number"],
                                             [["F101", 1000, "CN-1"], ["F102", 2000, "CN-2"]])
        out["plain columns as Q1_2026"] = summary(*excel_utils.rows_for_quarter(plain_sheet, None, "Q1_2026"))
        self.assertGolden("excel_one_quarter", out)


class AdminSheets(support.GoldenTestCase):
    def test_account_sheet(self):
        content = support.workbook_bytes("Account", [
            "Username", "Password", "Authorization", "Name", "Job", "Location", "Employees", "Status"], [
            ["admin2", "pw-1", "ADMIN", "Second Admin", "Administrator", "Test City", "", "Active"],
            ["ctl", "pw-2", "controller", "A Controller", "Controller", "Test City", "u1, u2;u3", "Active"],
            ["u1", "pw-3", "auditor", "", "Auditor", "", "", ""],
            ["susp", "pw-4", "USER", "Was Here", "Auditor", "", "", "Suspended"],
            ["nopass", "", "USER", "No Password", "", "", "", ""],
        ])
        no_columns = support.workbook_bytes("Other", ["A", "B"], [[1, 2]])
        self.assertGolden("excel_account_sheet", {
            "users": excel_utils.parse_account_sheet(content),
            "without username column": attempt(excel_utils.parse_account_sheet, no_columns),
        })

    def test_auditor_list(self):
        content = support.workbook_bytes("List", [
            "Concat_Frame ID", "Auditor Name", "Auditor_User_Name", "Concat_Establishment Name"], [
            ["F101, F102;F103", "Fatima Auditor", "fatima", "Establishment 1 LLC"],
            [104, "Mohammed Auditor", "", "Establishment 4 LLC"],
            ["", "Nobody", "nobody", ""],
        ])
        no_columns = support.workbook_bytes("List", ["Something"], [["x"]])
        self.assertGolden("excel_auditor_list", {
            "entries": excel_utils.parse_assignment_sheet(content),
            "without columns": attempt(excel_utils.parse_assignment_sheet, no_columns),
        })

    def test_frame_id_map(self):
        content = support.workbook_bytes("Map", ["NEW_FRAME_ID", "OLD FRAME_ID", "ENTERPRISE_NAME_EN"], [
            ["N101", "F101", "Establishment 1 LLC"],
            ["N102", "F102", ""],
            ["N999", "F101", "listed twice"],
            ["F104", "F104", "same on both sides"],
            [1206003918.0, 105.0, "numbers"],
        ])
        no_columns = support.workbook_bytes("Map", ["A"], [["x"]])
        self.assertGolden("excel_frame_id_map", {
            "pairs_and_conflicts": excel_utils.parse_frame_map_sheet(content),
            "without columns": attempt(excel_utils.parse_frame_map_sheet, no_columns),
        })
