"""What a person reads on the main pages — for several roles, both
languages and the dummy Frame IDs that show the special cases (inventory
break F106, unbalanced FDI F104, shared licence F119/F120)."""
from tests import support

# (golden name, signed-in user or None, path)
PAGES = [
    ("login", None, "/login"),
    ("root_signed_out", None, "/"),
    ("dashboard_signed_out", None, "/dashboard"),
    ("dashboard_admin", "admin", "/dashboard"),
    ("dashboard_sup", "sup", "/dashboard"),
    ("dashboard_fatima", "fatima", "/dashboard"),
    ("dashboard_ctrl", "ctrl", "/dashboard"),
    ("dashboard_nobody", "nobody", "/dashboard"),
    ("surveys_economic_admin", "admin", "/surveys/economic"),
    ("surveys_economic_fatima", "fatima", "/surveys/economic"),
    ("surveys_economic_nobody", "nobody", "/surveys/economic"),
    ("surveys_social_admin", "admin", "/surveys/social"),
    ("surveys_social_fatima", "fatima", "/surveys/social"),
    ("surveys_unknown", "admin", "/surveys/xyz"),
    ("guide_qes", "fatima", "/guide"),
    ("guide_fdi", "fatima", "/guide?tab=fdi"),
    ("guide_old_name", "fatima", "/guide?tab=fisq"),
    ("survey_qes_F101", "admin", "/survey/qes?frame_id=F101"),
    ("survey_qes_F106_single_Q2", "admin", "/survey/qes?frame_id=F106&mode=single&quarter=Q2_2026"),
    ("survey_qes_F119_shared_licence", "admin", "/survey/qes?frame_id=F119"),
    ("survey_qes_by_licence", "admin", "/survey/qes?license=CN-1000119"),
    ("survey_qes_two_quarters", "admin", "/survey/qes?frame_id=F102&mode=compare&quarters=Q1_2026&quarters=Q3_2026"),
    ("survey_qes_unknown_frame", "admin", "/survey/qes?frame_id=NOPE"),
    ("survey_qes_no_search", "admin", "/survey/qes"),
    ("survey_fdi_F104_not_balanced", "admin", "/survey/fdi?frame_id=F104"),
    ("survey_fdi_F119_shared_licence", "admin", "/survey/fdi?frame_id=F119"),
    ("survey_qes_F101_fatima", "fatima", "/survey/qes?frame_id=F101"),
    ("survey_qes_F102_fatima", "fatima", "/survey/qes?frame_id=F102"),
    ("survey_qes_F101_nobody", "nobody", "/survey/qes?frame_id=F101"),
    ("survey_qes_F101_ctrl", "ctrl", "/survey/qes?frame_id=F101"),
    ("survey_old_name_redirect", "admin", "/survey/fisq?frame_id=F101"),
    ("survey_unknown_type", "admin", "/survey/xyz"),
    ("survey_signed_out", None, "/survey/qes?frame_id=F101"),
    ("compare_qes_F101", "admin", "/compare/qes?frame_id=F101"),
    ("compare_qes_F106_inventory_break", "admin", "/compare/qes?frame_id=F106"),
    ("compare_qes_F119_shared_licence", "admin", "/compare/qes?frame_id=F119"),
    ("compare_qes_two_periods", "admin", "/compare/qes?frame_id=F101&periods=Q1_2026&periods=Q3_2026"),
    ("compare_fdi_F104", "admin", "/compare/fdi?frame_id=F104"),
    ("compare_fdi_F119", "admin", "/compare/fdi?frame_id=F119"),
    ("compare_fdi_F101_sup", "sup", "/compare/fdi?frame_id=F101"),
    ("compare_qes_F102_fatima", "fatima", "/compare/qes?frame_id=F102"),
    ("compare_old_name_redirect", "admin", "/compare/fisq?frame_id=F101"),
    ("feedback_form", "fatima", "/feedback"),
    ("import_history_empty", "admin", "/admin/import-history"),
]
ARABIC_PAGES = [
    ("ar_dashboard_admin", "/dashboard"),
    ("ar_survey_qes_F101", "/survey/qes?frame_id=F101"),
    ("ar_survey_fdi_F104", "/survey/fdi?frame_id=F104"),
    ("ar_compare_qes_F106", "/compare/qes?frame_id=F106"),
    ("ar_compare_fdi_F104", "/compare/fdi?frame_id=F104"),
    ("ar_guide", "/guide"),
    ("ar_surveys_economic", "/surveys/economic"),
    ("ar_surveys_social", "/surveys/social"),
]


def snapshot(c, path: str) -> dict:
    r = c.get(path)
    out = support.answer(r)
    if path.startswith("/compare/") and r.status_code == 200:
        out["scripts"] = support.inline_scripts(r.text)  # the trend charts' figures
    return out


class Pages(support.GoldenTestCase):
    @classmethod
    def setUpClass(cls):
        support.reset_data()

    def test_pages(self):
        for name, username, path in PAGES:
            with self.subTest(page=name):
                self.assertGolden(f"page_{name}", snapshot(support.client(username), path))

    def test_arabic_pages(self):
        for name, path in ARABIC_PAGES:
            with self.subTest(page=name):
                self.assertGolden(f"page_{name}", snapshot(support.client("admin", lang="ar"), path))

    def test_remembered_frame_id(self):
        # Opened without a search, a survey page reopens the last Frame ID searched.
        c = support.client("admin")
        c.get("/survey/qes?frame_id=F105")
        self.assertGolden("page_remembered_frame", {"qes": snapshot(c, "/survey/qes"), "fdi": snapshot(c, "/compare/fdi")})

    def test_admin_page(self):
        c = support.client("admin")
        support.clear_logs()  # so the Action logs card shows only this page's own entry
        self.assertGolden("page_admin", support.page(c, "/admin"))
        support.clear_logs()
        self.assertGolden("page_admin_system_logs", support.page(c, "/admin?log_tab=system"))

    def test_admin_page_refused(self):
        self.assertGolden("page_admin_refused", {who: support.page(support.client(who), "/admin")
                                                 for who in ("fatima", "sup", "ctrl")})
