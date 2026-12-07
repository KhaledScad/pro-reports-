"""
Excel ingestion. Ported from the original tool's `v17ReadWorkbook` /
`v17WorksheetToRows` logic: detect the real header row even if the sheet
has title/notes rows above it, by scanning for a Frame ID-looking cell
(survey files) or a Username/Password pair (Account file).
"""
from __future__ import annotations

import io
import re
from collections import Counter

from openpyxl import load_workbook

from .calc_common import clean, key_period, normalize_header, period_label
from .domain import surveys

# The header texts of a Frame ID column, from the survey registry.
FRAME_ID_TOKENS = surveys.ID_FIELDS[surveys.FRAME_ID].headers


def _is_frame_header_cell(value) -> bool:
    n = normalize_header(value)
    if not n:
        return False
    if n in FRAME_ID_TOKENS:
        return True
    return "frameid" in n or "رقمالاطار" in n


def _unique_headers(headers: list) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for i, h in enumerate(headers):
        base = str(h).strip() if h not in (None, "") else f"Column_{i + 1}"
        if base not in seen:
            seen[base] = 1
            out.append(base)
        else:
            seen[base] += 1
            out.append(f"{base}_{seen[base]}")
    return out


def _find_header_row(grid: list, is_header_cell) -> int | None:
    for i, row in enumerate(grid):
        if any(is_header_cell(c) for c in row):
            return i
    for i, row in enumerate(grid):
        non_empty = sum(1 for c in row if c is not None and str(c).strip() != "")
        if non_empty >= 2:
            return i
    return None


def _sheet_to_rows(ws, is_header_cell=_is_frame_header_cell) -> list[dict]:
    grid = list(ws.iter_rows(values_only=True))
    if not grid:
        return []
    header_index = _find_header_row(grid, is_header_cell)
    if header_index is None:
        return []
    headers = _unique_headers(list(grid[header_index]))
    rows = []
    for line in grid[header_index + 1:]:
        if not any(c is not None and str(c).strip() != "" for c in line):
            continue
        obj = {headers[c]: ("" if (c >= len(line) or line[c] is None) else line[c]) for c in range(len(headers))}
        rows.append(obj)
    return rows


def sheet_names(file_bytes: bytes) -> list[str]:
    wb = load_workbook(io.BytesIO(file_bytes), read_only=True)
    names = list(wb.sheetnames)
    wb.close()
    return names


def read_workbook(file_bytes: bytes, only_sheet: str | None = None) -> dict[str, list[dict]]:
    """Return {sheet_name: [row_dict, ...]}. If `only_sheet` is given (and
    not the sentinel "__ALL__"), restrict to that one sheet."""
    wb = load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
    names = [only_sheet] if only_sheet and only_sheet != "__ALL__" else wb.sheetnames
    sheets = {name: _sheet_to_rows(wb[name]) for name in names if name in wb.sheetnames}
    wb.close()
    return sheets


def get_frame_id(row: dict) -> str:
    for key, value in row.items():
        if _is_frame_header_cell(key):
            return _frame_id_text(value)
    if row:
        first_key = next(iter(row))
        return _frame_id_text(row[first_key])
    return ""


_MERGE_PREFIX_RE = re.compile(r"^((?:(?:left|right)_)+)", re.IGNORECASE)
_QUARTER_LABEL_RE = re.compile(r"^(Q[1-4])_(\d{4})_(?:Q?[1-4]_\d{4}_)?(.+)$", re.IGNORECASE)


def _split_header(header: str, all_headers: set[str]) -> tuple[str, str | None, str]:
    """(merge prefix, quarter label, rest) of one column name. The Left_/Right_
    prefixes a table merge adds to clashing names only count as such when the
    name without them carries a quarter label or also exists in the sheet.
    What is left of an older label after the quarter's is not part of the rest
    (QES 27-10's Q4_2025_2_2026_Total_Revenue: a Q2_2026_ block relabelled)."""
    m = _MERGE_PREFIX_RE.match(header)
    merge = m.group(1) if m else ""
    base = header[len(merge):]
    q = _QUARTER_LABEL_RE.match(base)
    if merge and not q and base not in all_headers:
        merge, base = "", header  # a real name that merely starts with Left_/Right_
    if q:
        return merge, f"{q.group(1).upper()}_{q.group(2)}", q.group(3)
    return merge, None, base


def _cell_quarter(year_value, quarter_value) -> str | None:
    """The Q#_YYYY that one record's YEAR / QUARTER cells name, if any."""
    y = re.search(r"\d{4}", str(year_value or ""))
    s = str(quarter_value or "")
    q = re.search(r"Q\s*([1-4])", s, re.IGNORECASE) or re.fullmatch(r"\s*([1-4])(?:\.0+)?\s*", s)
    return f"Q{q.group(1)}_{y.group(0)}" if y and q else None


class QuarterLayout:
    """Which quarter each column of one sheet belongs to.

    A sheet merged from several quarterly extracts holds one block of
    Q#_YYYY_-prefixed columns per extract. Extracts that shared a label arrive
    as Q2_2026_ / Right_Q2_2026_ / Right_Right_Q2_2026_ (QES 20-10), and those
    blocks hold each establishment's latest records in turn: mostly Q2 2026,
    Q1 2026 and Q4 2025, but e.g. Q4 2025 in the first block for an
    establishment with nothing newer. So such a block is placed record by
    record from that record's own YEAR / QUARTER cells; where those are empty
    it takes a quarter the record has no figures for. A block whose label no
    other block shares (Q3_2026_) is taken as labelled.

    A run of columns labelled for another block that sits inside a block goes
    with the block around it: the file relabelled that block but missed them
    (QES 27-10: Q2_2026_Comment_Revenue … _End_of_period between Q4_2025_
    columns; the Q2_2026_ block's own copies of them, which the merge renamed
    Right_Q2_2026_Comment_Revenue …, inside that block).

    A column without a quarter label that sits inside a block (Licence_Number,
    FDI's CURR_AS_Q3_D, or a merged copy such as Right_ESTABLISHMENT_NAME,
    which belongs with the block after it) goes with that block; one between
    two blocks goes with the block before it (QES 27-10's Total_Employees,
    the Q4_2025_ block's). Columns before the first block (Frame ID,
    ESTABLISHMENT_NAME) stay plain and serve every quarter. Where two columns
    land on one name, the first filled one counts."""

    def __init__(self, rows: list[dict]):
        self.headers = list(rows[0].keys()) if rows else []
        all_headers = set(self.headers)
        parts = [_split_header(h, all_headers) for h in self.headers]
        self.rest = [rest for _, _, rest in parts]
        self.relabelled = [h for h, (merge, label, rest) in zip(self.headers, parts)
                           if label and h[len(merge):].lower() != f"{label}_{rest}".lower()]

        ids: dict[tuple[str, str], int] = {}
        self.labelled = [ids.setdefault((merge, label), len(ids)) if label else None for merge, label, _ in parts]
        self.joined = self._join_islands([label for _, label, _ in parts])
        ids = {key: b for key, b in ids.items() if b in self.labelled}
        shared = Counter(label for _, label in ids)
        self.fixed = {b: label for (merge, label), b in ids.items() if not merge and shared[label] == 1}
        self.moving = [b for b in ids.values() if b not in self.fixed]
        self.block_names = {b: f"{merge}{label}_" for (merge, label), b in ids.items()}
        self.prefixed = {b for (merge, _), b in ids.items() if merge}
        cells: dict[int, dict[str, str]] = {b: {} for b in ids.values()}
        for i, b in enumerate(self.labelled):
            if b is not None:
                cells[b].setdefault(normalize_header(self.rest[i]), self.headers[i])
        self._year_quarter = {b: (cells[b].get("year"), cells[b].get("quarter")) for b in self.moving}

        # A moving block's usual quarter: what most of its records say, else its label.
        taken = set(self.fixed.values())
        self.usual: dict[int, str] = {}
        for (_, label), b in ids.items():
            if b in self.fixed:
                continue
            votes = Counter(q for r in rows if (q := self.own_quarter(r, b)))
            q = votes.most_common(1)[0][0] if votes else label
            if q not in taken:
                taken.add(q)
                self.usual[b] = q

        def nearest(i: int, step: int) -> int | None:
            j = i + step
            while 0 <= j < len(parts):
                if self.labelled[j] is not None:
                    return self.labelled[j]
                j += step
            return None

        self.block = list(self.labelled)
        self.between: list[int] = []  # plain columns between two blocks, for the notes
        for i, (merge, label, rest) in enumerate(parts):
            if label or _is_frame_header_cell(rest):
                continue
            before, after = nearest(i, -1), nearest(i, 1)
            if merge:  # a merged table's copy belongs with the block that follows it
                self.block[i] = after if after is not None else before
            elif before is not None and after is not None:  # plain column: inside a block, or after one
                self.block[i] = before
                if before != after:
                    self.between.append(i)
        self._renames: dict[tuple, dict[str, str | None]] = {}

    def _join_islands(self, labels: list[str | None]) -> list[tuple[list[str], int]]:
        """Give each run of columns that sits between two columns of another
        block to that block (see the class doc), when the run's label also
        names columns outside it — a block of its own is never swallowed.
        `labels` is each column's quarter label. Returns each run's headers
        and the block it joined."""
        label_count = Counter(label for label in labels if label)
        joined = []
        runs: list[list[int]] = []  # consecutive labelled columns of one block each
        for i, b in enumerate(self.labelled):
            if b is None:
                continue
            if runs and self.labelled[runs[-1][0]] == b:
                runs[-1].append(i)
                continue
            if len(runs) >= 2 and self.labelled[runs[-2][0]] == b:
                island = runs[-1]
                if label_count[labels[island[0]]] > len(island):
                    runs.pop()
                    joined.append(([self.headers[n] for n in island], b))
                    for n in island:
                        self.labelled[n] = b
                    runs[-1] += island + [i]
                    continue
            runs.append([i])
        return joined

    def own_quarter(self, row: dict, b: int) -> str | None:
        year, quarter = self._year_quarter.get(b, (None, None))
        return _cell_quarter(row.get(year), row.get(quarter)) if year and quarter else None

    def placement(self, row: dict) -> tuple[str | None, ...]:
        """This record's quarter for each moving block, in block order. None:
        no quarter is free for it, e.g. its own YEAR / QUARTER names one the
        record already has."""
        taken = set(self.fixed.values())
        place: dict[int, str | None] = {}
        for b in self.moving:
            q = self.own_quarter(row, b)
            if q:
                place[b] = None if q in taken else q
                taken.add(q)
        for b in self.moving:
            if b not in place:
                place[b] = next((q for q in [self.usual.get(b), *self.usual.values()] if q and q not in taken), None)
                taken.add(place[b])
        return tuple(place[b] for b in self.moving)

    def apply(self, row: dict) -> dict:
        """`row` with its columns placed (the same dict when nothing moves)."""
        rename = self.renames(row)
        if not rename:
            return row
        out: dict = {}
        for k, v in row.items():
            n = rename.get(k, k)
            if n is not None and (n not in out or clean(out[n]) == ""):  # two columns for one name: the first filled
                out[n] = v
        return out

    def renames(self, row: dict) -> dict[str, str | None]:
        """New name of each column of `row` that moves; None drops the column."""
        key = self.placement(row) if self.moving else ()
        if key not in self._renames:
            self._renames[key] = self._renames_for(dict(zip(self.moving, key)))
        return self._renames[key]

    def _renames_for(self, place: dict[int, str | None]) -> dict[str, str | None]:
        quarter = {**self.fixed, **place}
        rename: dict[str, str | None] = {}
        spelling: dict[str, str] = {}  # one spelling per name, so two columns for it meet in apply

        def target(i: int, b: int) -> str:
            name = f"{quarter[b]}_{self.rest[i]}"
            return spelling.setdefault(normalize_header(name), name)

        for i, h in enumerate(self.headers):
            b = self.labelled[i]
            if b is None:
                continue
            if quarter[b]:
                if (t := target(i, b)) != h:
                    rename[h] = t
            elif b not in self.prefixed:
                rename[h] = None  # unplaced, and its own name would pass for its label's quarter
        for i, h in enumerate(self.headers):
            b = self.block[i]
            if self.labelled[i] is None and b is not None and quarter.get(b):
                rename[h] = target(i, b)
        return rename

    def notes(self, rows: list[dict]) -> list[str]:
        """Short notes on how columns were placed, for the upload message."""
        notes = []
        if self.relabelled:
            notes.append(f"{len(self.relabelled)} columns such as {self.relabelled[0]} read without the older label "
                         f"after the quarter's")
        for headers, b in self.joined:
            notes.append(f"{', '.join(headers)} read as {self.block_names[b]} (they sit inside that block)")
        for i in self.between:
            notes.append(f"{self.headers[i]} read as {self.block_names[self.block[i]]} (it follows that block)")
        if not self.moving:
            return notes
        differ = left_out = 0
        for row in rows:
            own = {b: self.own_quarter(row, b) for b in self.moving}
            differ += any(q and q != self.usual.get(b) for b, q in own.items())
            left_out += any(own[b] and q is None for b, q in zip(self.moving, self.placement(row)))
        names = " / ".join(self.block_names[b] for b in self.moving)
        usual = " / ".join(self.usual[b] for b in self.moving if b in self.usual)
        notes.append(f"{names} columns placed by each record's own YEAR / QUARTER (mostly {usual}"
                     + (f"; {differ} records differ)" if differ else ")"))
        if left_out:
            notes.append(f"{left_out} records: a block whose YEAR / QUARTER repeats a quarter already in the record was left out")
        return notes


def normalize_quarter_columns(rows: list[dict]) -> tuple[list[dict], list[str]]:
    """Give each quarter's columns a plain Q#_YYYY_ prefix, record by record
    (see QuarterLayout). `rows` are one sheet's records, all with the same
    columns. Returns the renamed rows and short notes for the upload message."""
    if not rows:
        return rows, []
    layout = QuarterLayout(rows)
    return [layout.apply(row) for row in rows], layout.notes(rows)


def long_rows_to_wide(rows: list[dict]) -> list[dict] | None:
    """The long layout — one row per Frame ID per quarter, with YEAR and
    QUARTER columns and no Q#_YYYY_ prefixes, as a database view usually
    returns it — in the wide layout: each row's columns get the prefix of its
    own quarter (the Frame ID column stays plain), so one Frame ID's rows add
    up to one record like a wide sheet's. None when `rows` are not long."""
    headers = list(rows[0]) if rows else []
    all_headers = set(headers)
    if any(_split_header(h, all_headers)[1] for h in headers):
        return None
    year = next((h for h in headers if normalize_header(h) == "year"), None)
    quarter = next((h for h in headers if normalize_header(h) == "quarter"), None)
    if not (year and quarter):
        return None
    out = []
    for row in rows:
        q = _cell_quarter(row.get(year), row.get(quarter))
        out.append({k if _is_frame_header_cell(k) else f"{q}_{k}": v for k, v in row.items()} if q else row)
    return out


def label_plain_rows(rows: list[dict], quarter: str) -> tuple[list[dict], list[str]] | None:
    """`rows` with every column but the Frame ID under a Q#_YYYY_ prefix — a
    database view that returns one quarter's figures under plain names
    (LIC_NO -> Q3_2026_LIC_NO). Every row is `quarter`'s — the quarter the
    admin set for the query — whatever its own YEAR / QUARTER cells say: the
    QES view holds Q3 2026 although its rows say Q1. Also returns notes for
    the import message. None when some column already carries a quarter
    label: those rows are placed as a sheet's are."""
    headers = list(rows[0]) if rows else []
    all_headers = set(headers)
    if not headers or any(_split_header(h, all_headers)[1] for h in headers):
        return None
    out = [{k if _is_frame_header_cell(k) else f"{quarter}_{k}": v for k, v in row.items()} for row in rows]
    notes = [f"{len(out)} rows read as {period_label(quarter)} ({quarter}_)"]
    frames = Counter(get_frame_id(row) for row in out)
    frames.pop("", None)  # rows without a Frame ID are left out anyway
    repeated = sum(1 for n in frames.values() if n > 1)
    if repeated:
        notes.append(f"{repeated} Frame IDs are on more than one row (their last row counts)")
    return out, notes


def records_from_rows(rows: list[dict], source: str, quarter: str | None = None) -> tuple[list[dict], list[str]]:
    """One sheet's (or one query's) rows as {frame_id, data} records, with
    each quarter's columns under their Q#_YYYY_ prefix, skipping rows without
    a Frame ID. Also returns notes on how quarter blocks were placed. With
    `quarter` (Q#_YYYY), rows whose columns carry no quarter label are all
    that quarter's (label_plain_rows)."""
    labelled = label_plain_rows(rows, quarter) if quarter else None
    wide = long_rows_to_wide(rows) if labelled is None else None
    if labelled is not None:
        rows, notes = labelled
    elif wide is not None:
        rows, notes = wide, [f"{len(wide)} rows read as one row per quarter (YEAR / QUARTER columns)"]
    else:
        rows, notes = normalize_quarter_columns(rows)
    out = []
    for row in rows:
        if not row:
            continue
        frame_id = get_frame_id(row)
        if not frame_id:
            continue
        data = dict(row)
        data["__sheet"] = source
        out.append({"frame_id": frame_id, "data": data})
    return out, notes


def rows_for_survey(file_bytes: bytes, sheet_name: str | None = None) -> tuple[list[dict], list[str]]:
    """Flatten sheet(s) into a list of {frame_id, data} dicts, skipping rows
    without a Frame ID. Also returns notes on how merged quarter blocks were
    placed (see QuarterLayout)."""
    out = []
    notes = []
    for sname, rows in read_workbook(file_bytes, sheet_name).items():
        records, sheet_notes = records_from_rows(rows, sname)
        out += records
        notes += sheet_notes
    return out, notes


def quarter_records(rows: list[dict], source: str, quarter: str) -> tuple[list[dict], list[str]]:
    """One sheet uploaded as `quarter` alone (Admin → upload, a quarter
    picked): {frame_id, data} records with every column but the Frame ID
    under `quarter`'s prefix — plain names (Total_Revenue), the file's own
    label whatever it says (Q2_2026_…, Q4_2025_2_2026_…), merged copies
    (Right_Licence_Number). A sheet with several quarters' blocks gives only
    `quarter`'s (ValueError when it has none). Also returns notes for the
    upload message."""
    placed, notes = normalize_quarter_columns(rows) if rows else ([], [])
    present = {key_period(k) for r in placed for k in r} - {None}
    if len(present) > 1 and quarter not in present:
        raise ValueError(f"{source}: no {period_label(quarter)} columns — it holds "
                         f"{', '.join(period_label(q) for q in sorted(present, key=lambda q: (q[3:], q[1])))}. "
                         "Pick one of those, or upload it for every quarter in it.")
    if len(present) > 1:
        notes.append(f"only its {quarter}_ columns are read")
    else:
        notes = [f"its {next(iter(present))}_ columns read as {quarter}"] if present and quarter not in present else []
    out, own = [], Counter()
    for row in placed:
        frame_id = get_frame_id(row)
        if not frame_id:
            continue
        main = next((k for k in row if _is_frame_header_cell(k)), next(iter(row)))
        data = {main: row[main]}
        for k, v in row.items():
            p = key_period(k)
            if k == main or (len(present) > 1 and p not in (quarter, None)):
                continue
            name = f"{quarter}_{k[len(p) + 1:] if p else k}"
            if name not in data or clean(data[name]) == "":  # two columns for one name: the first filled
                data[name] = v
        if (q := _cell_quarter(data.get(f"{quarter}_YEAR"), data.get(f"{quarter}_QUARTER"))) and q != quarter:
            own[q] += 1
        data["__sheet"] = source
        out.append({"frame_id": frame_id, "data": data})
    if own:
        notes.append(f"{sum(own.values())} rows' own YEAR / QUARTER name another quarter "
                     f"(mostly {own.most_common(1)[0][0]}); read as {quarter}, the quarter picked")
    repeated = sum(1 for n in Counter(r["frame_id"] for r in out).values() if n > 1)
    if repeated:
        notes.append(f"{repeated} Frame IDs are on more than one row")
    return out, notes


def rows_for_quarter(file_bytes: bytes, sheet_name: str | None, quarter: str) -> tuple[list[dict], list[str]]:
    """rows_for_survey for a file uploaded as one quarter (quarter_records)."""
    out, notes = [], []
    for sname, rows in read_workbook(file_bytes, sheet_name).items():
        records, sheet_notes = quarter_records(rows, sname, quarter)
        out += records
        notes += sheet_notes
    return out, notes


def _frame_id_text(value) -> str:
    """A Frame ID as text — Excel may hand a number over as 1206003918.0, and
    an earlier upload may have stored it that way."""
    return re.sub(r"^(\d+)\.0+$", r"\1", clean(value))


def parse_assignment_sheet(file_bytes: bytes, sheet_name: str | None = None) -> list[dict]:
    """The auditor list (Admin -> Auditor assignments): one row per auditor
    with their Frame IDs in one cell, separated by commas — the columns
    Concat_Frame ID, Auditor Name and Auditor_User_Name (Concat_Establishment
    Name is not needed). Returns [{username, name, frame_ids}]."""
    entries = []
    for rows in read_workbook(file_bytes, sheet_name).values():
        headers = list(rows[0]) if rows else []
        norm = {h: normalize_header(h) for h in headers}
        frame_col = next((h for h in headers if "frameid" in norm[h]), None)
        user_col = next((h for h in headers if "username" in norm[h]), None)
        name_col = next((h for h in headers if norm[h].endswith("name") and "username" not in norm[h]
                         and "establishment" not in norm[h]), None)
        if not frame_col or not (user_col or name_col):
            continue
        for row in rows:
            frame_ids = [f for f in (_frame_id_text(x) for x in
                                     (re.split(r"[,;\n]+", str(row[frame_col])) if isinstance(row[frame_col], str)
                                      else [row[frame_col]])) if f and f.lower() != "none"]
            username = str(row.get(user_col) or "").strip() if user_col else ""
            name = str(row.get(name_col) or "").strip() if name_col else ""
            if frame_ids and (username or name):
                entries.append({"username": username or name, "name": name, "frame_ids": frame_ids})
    if not entries:
        raise ValueError("No auditor list found: the sheet needs a Frame ID column (e.g. Concat_Frame ID) "
                         "and an Auditor_User_Name or Auditor Name column.")
    return entries


def parse_frame_map_sheet(file_bytes: bytes, sheet_name: str | None = None) -> tuple[list[dict], list[str]]:
    """The old -> new Frame ID list (Admin -> Frame ID map): one row per
    establishment with a new and an old Frame ID column (NEW_FRAME_ID,
    OLD FRAME_ID) and, if there, its name (ENTERPRISE_NAME_EN). Returns
    ([{old, new, name}], the old Frame IDs listed with more than one new one —
    their first row counts)."""
    for rows in read_workbook(file_bytes, sheet_name).values():
        headers = list(rows[0]) if rows else []
        norm = {h: normalize_header(h) for h in headers}
        new_col = next((h for h in headers if "new" in norm[h] and "frame" in norm[h]), None)
        old_col = next((h for h in headers if "old" in norm[h] and "frame" in norm[h]), None)
        if not (new_col and old_col):
            continue
        names = [h for h in headers if "name" in norm[h]]
        name_col = next((h for h in names if norm[h].endswith("en")), names[0] if names else None)
        pairs, seen, conflicts = [], {}, []
        for row in rows:
            old, new = _frame_id_text(row[old_col]), _frame_id_text(row[new_col])
            if not old or not new or old == new or old.lower() == "none" or new.lower() == "none":
                continue
            if old.lower() in seen:
                if seen[old.lower()] != new and old not in conflicts:
                    conflicts.append(old)
                continue
            seen[old.lower()] = new
            pairs.append({"old": old, "new": new, "name": str(row.get(name_col) or "").strip() if name_col else ""})
        if pairs:
            return pairs, conflicts
    raise ValueError("No Frame ID map found: the sheet needs a new Frame ID column (e.g. NEW_FRAME_ID) "
                     "and an old one (e.g. OLD_FRAME_ID).")


def _is_account_header_cell(value) -> bool:
    n = normalize_header(value)
    return n in ("username", "password")


def parse_account_sheet(file_bytes: bytes, sheet_name: str | None = None) -> list[dict]:
    """Parse the Account sheet used to seed users. If `sheet_name` is not
    given, uses a sheet literally named 'Account' if present, otherwise the
    first sheet that contains Username/Password columns anywhere in it."""
    wb = load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
    try:
        if sheet_name and sheet_name != "__ALL__":
            candidates = [sheet_name] if sheet_name in wb.sheetnames else []
        else:
            named = next((n for n in wb.sheetnames if n.strip().lower() == "account"), None)
            candidates = [named] + list(wb.sheetnames) if named else list(wb.sheetnames)

        rows = []
        for name in candidates:
            if name is None:
                continue
            rows = _sheet_to_rows(wb[name], _is_account_header_cell)
            if rows and any(normalize_header(k) in ("username", "password") for k in rows[0]):
                break
        else:
            rows = []
    finally:
        wb.close()

    if not rows:
        raise ValueError("Could not find Username/Password columns in this file. "
                          "Use the sheet-selection option to pick the correct sheet.")

    users = []
    for row in rows:
        norm = {normalize_header(k): v for k, v in row.items()}
        username = str(norm.get("username", "") or "").strip()
        password = str(norm.get("password", "") or "").strip()
        role_raw = str(norm.get("authorization", "") or "").strip().upper()
        role = role_raw if role_raw in ("ADMIN", "SUPERVISOR", "CONTROLLER") else "USER"
        name = str(norm.get("name", "") or username).strip()
        job = str(norm.get("job", "") or "").strip()
        location = str(norm.get("location", "") or "").strip()
        # Optional Employees column (a CONTROLLER's team, as the users export
        # writes it); None when the sheet has no such column, so teams set on
        # the Admin page are kept.
        employees = ([e for e in re.split(r"[,;\n]+", str(norm.get("employees") or "")) if e.strip()]
                     if "employees" in norm else None)
        # Optional Status column (Active / Suspended, as the users export
        # writes it); None without one, so suspensions set on the Admin page are kept.
        suspended = "suspend" in str(norm.get("status") or "").lower() if "status" in norm else None
        if username and password:
            users.append({
                "username": username, "password": password, "authorization": role,
                "name": name, "job": job, "location": location, "employees": employees,
                "suspended": suspended,
            })
    return users
