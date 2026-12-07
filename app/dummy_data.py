"""
Deterministic dummy QES / FDI records in the exact 20-10 upload layouts
(survey_layouts.py), for the variable reference download and the sample
upload files in sample_data/. The figures follow the tool's own checks, with
a few records deliberately off so the red flags have something to show:

  QES   F106, F115  inventory start differs from the previous quarter's end (Q2 2026)
  FDI  F104, F118  equity in form is 15,000 off the asset equation
  both  F119, F120  share one licence number (the Record card lists both Frame IDs)

And dummy LFS households (lfs_dummy_rows, LFS_HOUSEHOLDS), in the
placeholder LFS layout (domain/lfs/layout.py).
"""
from __future__ import annotations

import re

from .domain.lfs import layout as lfs_layout
from .calc_common import normalize_header
from .excel_utils import QuarterLayout, _unique_headers
from .survey_layouts import FDI_COLUMNS, QES_COLUMNS

# Quarter of each QES block in the dummy records. Blocks 2-4 of the 20-10
# layout are all labelled Q2_2026 (Q2_2026_ / Right_Q2_2026_ /
# Right_Right_Q2_2026_, merge leftovers); each record's own YEAR / QUARTER
# values in them say which quarter they hold.
QES_BLOCKS = {"Q3_2026_": "Q3_2026", "Q2_2026_": "Q2_2026",
              "Right_Q2_2026_": "Q1_2026", "Right_Right_Q2_2026_": "Q4_2025"}
CHRONOLOGICAL = {"QES": ["Q4_2025", "Q1_2026", "Q2_2026", "Q3_2026"],
                 "FDI": ["Q3_2025", "Q1_2026", "Q2_2026", "Q3_2026"]}

BUSINESS_TYPES = [
    ("Trade", "تجارة", "4610", "Wholesale trade", "تجارة الجملة"),
    ("Industry", "صناعة", "2599", "Fabricated metal products", "منتجات معدنية مشكلة"),
    ("Construction", "إنشاءات", "4290", "Construction of other civil works", "إنشاءات مدنية أخرى"),
    ("Transport", "نقل", "4923", "Freight transport by road", "نقل البضائع بالطرق البرية"),
]
AUDITORS = [("Fatima Auditor", "فاطمة المدقق"), ("Mohammed Auditor", "محمد المدقق")]
ENUMERATORS = [("Ahmed Enumerator", "أحمد الباحث"), ("Layla Enumerator", "ليلى الباحثة")]


def _grow(base: float, i: int, ci: int) -> int:
    """Deterministic, slightly wavy growth so quarter-over-quarter trend
    colouring has both ups and downs to show."""
    return round(base * (1 + i * 0.03) * [1.00, 1.08, 0.95, 1.12][ci])


def _qes_figures(i: int, ci: int) -> dict:
    stock = BUSINESS_TYPES[i % 4][0] in ("Trade", "Industry")

    def inventory_end(c: int) -> int:
        return _grow(20000, i, c) if stock else 0

    inventory_begin = (inventory_end(ci - 1) if ci else _grow(18000, i, ci)) if stock else 0
    if i in (5, 14) and ci == 2:
        inventory_begin += 5000  # breaks inventory continuity on purpose
    return {
        "totalrevenue": _grow(400000, i, ci), "totalexpenses": _grow(110000, i, ci),
        "operationscost": _grow(55000, i, ci), "employeesalary": _grow(150000, i, ci),
        "bankingcharges": _grow(2500, i, ci), "rawmaterial": _grow(28000, i, ci) if stock else 0,
        "totalfinishedgoodsbeginingofperiod": inventory_begin,
        "totalfinishedgoodsendofperiod": inventory_end(ci),
        "totalemployees": 8 + i % 10 + ci, "fundforresearch": 0,
        "ic": "", "commentrevenue": "", "commentexpense": "", "commentinventory": "",
    }


def _fdi_figures(i: int, ci: int) -> dict:
    ca, nca = _grow(280000, i, ci), _grow(480000, i, ci)
    cl, ltl = _grow(140000, i, ci), _grow(190000, i, ci)
    equity = ca + nca - cl - ltl - (15000 if i in (3, 17) else 0)  # 2 records off on purpose
    paid_up = round(equity * 0.6)
    return {
        "totalofcurrentassets": ca, "totalofnoncurrentassets": nca,
        "totalofcurrentliabilities": cl, "totaloflongtermliabilities": ltl,
        "totalequity": equity, "72paidupcapitalstock": paid_up, "73otherequity": equity - paid_up,
        "currasq3d": round(ca * 0.35), "currasq3e": round(ca * 0.5),
        "ncurrasq4d": round(nca * 0.6), "ncurrasq4e": round(nca * 0.3),
        "currliabq5c": round(cl * 0.5), "currliabq5d": round(cl * 0.3),
        "lngliabq6c": round(ltl * 0.55), "lngliabq6d": round(ltl * 0.25),
    }


def _text(key: str, i: int) -> object:
    biz, aud, enu = BUSINESS_TYPES[i % 4], AUDITORS[i % 2], ENUMERATORS[i % 2]
    licence = f"CN-{1000101 + min(i, 18)}"  # F119 and F120 share a licence
    return {
        "frameid": f"F{101 + i}", "establishmentname": f"Establishment {i + 1} LLC",
        "licencenumber": licence, "licensenumber": licence,
        "stratum": 1 + i % 4, "regionid": 1 + i % 3, "address": f"Building {i + 1}, Abu Dhabi",
        "visitstatusen": "Active", "visitstatusar": "نشطة",
        "activitytypeen": biz[0], "activitytypear": biz[1], "isic4": biz[2],
        "isic4descen": biz[3], "isic4descar": biz[4],
        "auditorname": aud[0], "auditorname2": aud[0], "auditornameen": aud[0], "auditornamear": aud[1],
        "enumeratorname": enu[0], "enumeratornameen": enu[0], "enumeratornamear": enu[1],
        "auditorusername": "auditor1", "enumeratorusername": "enum1",
        "audsupervisorusername": "sup1", "enusupervisorusername": "sup1",
    }.get(key, "")


def dummy_rows(survey_type: str, count: int = 20) -> tuple[list[str], list[list]]:
    """The 20-10 header row for QES or FDI, exactly as in the source file, and
    `count` dummy records under it (Frame IDs F101, F102, ...)."""
    layout = QES_COLUMNS if survey_type == "QES" else FDI_COLUMNS
    headers = _unique_headers(layout)
    # Where the upload step puts each column. The Q2_2026-labelled blocks are
    # placed through their YEAR / QUARTER values, so the probe carries those.
    probe: dict = {h: None for h in headers}
    for prefix, quarter in QES_BLOCKS.items():
        if f"{prefix}YEAR" in probe:
            probe[f"{prefix}YEAR"], probe[f"{prefix}QUARTER"] = quarter[3:], quarter[:2]
    rename = QuarterLayout([probe]).renames(probe)
    order = CHRONOLOGICAL[survey_type]
    figures = _qes_figures if survey_type == "QES" else _fdi_figures

    rows = []
    for i in range(count):
        row = []
        for h in headers:
            m = re.match(r"^(Q[1-4]_\d{4})_(.+)$", rename.get(h) or h)
            quarter, var = (m.group(1), m.group(2)) if m else (None, h)
            key = normalize_header(re.sub(r"(?i)^((left|right)_)+", "", var))
            value = None
            if quarter in order:
                ci = order.index(quarter)
                numbers = figures(i, ci)
                if key == "year":
                    value = int(quarter[3:])
                elif key == "quarter":
                    value = quarter[:2]
                elif key in numbers:
                    value = numbers[key]
                elif key.endswith("prev") and key[:-4] in numbers:
                    base = key[:-4]
                    value = figures(i, ci - 1)[base] if ci else round(numbers[base] * 0.96)
            row.append(_text(key, i) if value is None else value)
        rows.append(row)
    return list(layout), rows


# ------------------------------------------------------------------- LFS ---
# Made-up LFS households in the placeholder layout (domain/lfs/layout.py):
# one row per person line per quarter of 2026. Each household shows a case:
LFS_HOUSEHOLDS = {
    "S1001": "a normal family (no rule hit)",
    "S1002": "a family with a parent of the head and two domestic workers (no rule hit)",
    "S1003": "no household head (LFS-H01); its auditor changes in Q4",
    "S1004": "two household heads (LFS-H02)",
    "S1005": "a head and a spouse under 15, a domestic worker under 18, relationship codes missing or unknown "
             "(LFS-A02, LFS-A03, LFS-A04, LFS-R03)",
    "S1006": "a son older than the head and a daughter 8 years younger (LFS-R01), a parent 8 years older (LFS-R02), "
             "an age missing and an age of 120 (LFS-A01)",
    "S1007": "no record in Q3 (a missing quarter)",
    "S1008": "members change: a baby joins in Q2, a son leaves in Q3, a domestic worker joins in Q4",
    "S1009": "across quarters: an age goes down (LFS-Q01), an age rises by 3 (LFS-Q02), a sex changes (LFS-Q03), "
             "the head changes in Q3 (LFS-Q04)",
}
LFS_YEAR = 2026
# Columns a real file may also hold and the pages must never show (layout.read_person
# leaves them out): made-up values with a marker the privacy tests look for.
LFS_PRIVATE_MARKER, LFS_PRIVATE_MARKER_AR = "ZZPRIV", "سريخاص"
LFS_PRIVATE_COLUMNS = ("Name", "الاسم", "Phone", "Emirates_ID", "Address")

# Relationship codes (layout.RELATIONSHIPS, placeholders), sexes and nationality groups.
_HEAD, _SPOUSE, _CHILD, _PARENT, _SIBLING, _RELATIVE, _WORKER, _OTHER = "1", "2", "3", "4", "5", "6", "7", "8"
_M, _F = "1", "2"
_UAE, _OTHERS = "1", "2"
_ALL = (1, 2, 3, 4)


def _members(*people) -> dict[int, list[tuple]]:
    """The same members in every quarter: (line, relationship, sex, nationality group, age)."""
    return {q: list(people) for q in _ALL}


def _lfs_households() -> dict[str, dict]:
    """Sample ID -> {staff: quarter -> (auditor, enumerator), quarters: quarter -> member rows}."""
    fatima, mohammed = ("fatima", "enum1"), ("mohammed", "enum2")
    households = {
        "S1001": _members((1, _HEAD, _M, _UAE, 45), (2, _SPOUSE, _F, _UAE, 41), (3, _CHILD, _M, _UAE, 16),
                          (4, _CHILD, _F, _UAE, 12)),
        "S1002": _members((1, _HEAD, _M, _OTHERS, 52), (2, _SPOUSE, _F, _OTHERS, 48), (3, _CHILD, _F, _OTHERS, 20),
                          (4, _PARENT, _M, _OTHERS, 78), (5, _WORKER, _F, _OTHERS, 34), (6, _WORKER, _M, _OTHERS, 29)),
        "S1003": _members((1, _SIBLING, _M, _OTHERS, 30), (2, _SIBLING, _F, _OTHERS, 27), (3, _RELATIVE, _M, _OTHERS, 22)),
        "S1004": _members((1, _HEAD, _M, _UAE, 40), (2, _HEAD, _F, _UAE, 38), (3, _CHILD, _M, _UAE, 10)),
        "S1005": _members((1, _HEAD, _M, _OTHERS, 14), (2, _SPOUSE, _F, _OTHERS, 13), (3, _WORKER, _F, _OTHERS, 16),
                          (4, "", _M, _OTHERS, 30), (5, "99", _F, _OTHERS, 25)),
        "S1006": _members((1, _HEAD, _F, _UAE, 40), (2, _CHILD, _M, _UAE, 45), (3, _CHILD, _F, _UAE, 32),
                          (4, _CHILD, _M, _UAE, 20), (5, _PARENT, _F, _UAE, 48), (6, _RELATIVE, _M, _UAE, ""),
                          (7, _OTHER, _M, _UAE, 120)),
        "S1007": {q: [(1, _HEAD, _M, _UAE, 60), (2, _SPOUSE, _F, _UAE, 58), (3, _CHILD, _M, _UAE, 25)] for q in (1, 2, 4)},
        "S1008": {
            1: [(1, _HEAD, _M, _OTHERS, 35), (2, _SPOUSE, _F, _OTHERS, 33), (3, _CHILD, _M, _OTHERS, 18)],
            2: [(1, _HEAD, _M, _OTHERS, 35), (2, _SPOUSE, _F, _OTHERS, 33), (3, _CHILD, _M, _OTHERS, 18),
                (4, _CHILD, _F, _OTHERS, 0)],
            3: [(1, _HEAD, _M, _OTHERS, 35), (2, _SPOUSE, _F, _OTHERS, 33), (4, _CHILD, _F, _OTHERS, 0)],
            4: [(1, _HEAD, _M, _OTHERS, 36), (2, _SPOUSE, _F, _OTHERS, 33), (4, _CHILD, _F, _OTHERS, 0),
                (5, _WORKER, _F, _OTHERS, 30)],
        },
        "S1009": {
            1: [(1, _HEAD, _M, _UAE, 50), (2, _SPOUSE, _F, _UAE, 47), (3, _CHILD, _M, _UAE, 20), (4, _CHILD, _F, _UAE, 15)],
            2: [(1, _HEAD, _M, _UAE, 50), (2, _SPOUSE, _F, _UAE, 45), (3, _CHILD, _F, _UAE, 20), (4, _CHILD, _F, _UAE, 15)],
            3: [(1, _SPOUSE, _M, _UAE, 50), (2, _HEAD, _F, _UAE, 45), (3, _CHILD, _F, _UAE, 20), (4, _CHILD, _F, _UAE, 15)],
            4: [(1, _SPOUSE, _M, _UAE, 50), (2, _HEAD, _F, _UAE, 45), (3, _CHILD, _F, _UAE, 20), (4, _CHILD, _F, _UAE, 18)],
        },
    }
    # S1001's son turns 17 in Q3 (a birthday: no hit).
    for q in (3, 4):
        households["S1001"][q] = [m if m[0] != 3 else (3, _CHILD, _M, _UAE, 17) for m in households["S1001"][q]]
    staff = {sid: {q: fatima for q in _ALL} for sid in ("S1001", "S1002", "S1003", "S1004", "S1005")}
    staff |= {sid: {q: mohammed for q in _ALL} for sid in ("S1006", "S1007", "S1008", "S1009")}
    staff["S1003"][4] = mohammed  # handed over in the current quarter
    return {sid: {"staff": staff[sid], "quarters": quarters} for sid, quarters in households.items()}


def lfs_dummy_rows() -> tuple[list[str], list[list]]:
    """The dummy LFS households as an upload sheet: the placeholder layout's
    English headers, then the private columns a real file may hold (names,
    phone, Emirates ID, address — made up, with LFS_PRIVATE_MARKER), and one
    row per person line per quarter."""
    headers = [c.header_en for c in lfs_layout.COLUMNS] + list(LFS_PRIVATE_COLUMNS)
    rows = []
    for sid, household in _lfs_households().items():
        for q, members in household["quarters"].items():
            auditor, enumerator = household["staff"][q]
            for line, relationship, sex, nationality, age in members:
                values = {"sample_id": sid, "person_line": line, "relationship_to_head": relationship, "age": age,
                          "sex": sex, "nationality_group": nationality, "quarter": f"Q{q}", "year": LFS_YEAR,
                          "auditor_username": auditor, "enumerator_username": enumerator,
                          "supervisor_username": "sup1"}
                private = [f"Person {sid}-{line} {LFS_PRIVATE_MARKER}", f"شخص {LFS_PRIVATE_MARKER_AR} {line}",
                           f"0500{LFS_PRIVATE_MARKER}{line}", f"784-{LFS_PRIVATE_MARKER}-{sid}-{line}",
                           f"Villa {line}, {LFS_PRIVATE_MARKER} Street"]
                rows.append([values[c.name] for c in lfs_layout.COLUMNS] + private)
    return headers, rows


def lfs_dummy_records() -> list[dict]:
    """The dummy LFS rows as lfs.db keeps them: {frame_id: Sample ID, data}."""
    headers, rows = lfs_dummy_rows()
    return [{"frame_id": row[0], "data": dict(zip(headers, row))} for row in rows]
