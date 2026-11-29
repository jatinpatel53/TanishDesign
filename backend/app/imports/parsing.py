"""Read an uploaded CSV or XLSX file into a header list and text rows.

Every cell becomes a stripped string ('' = blank). Limits keep one import inside a request:
at most MAX_ROWS data rows, MAX_COLUMNS columns and MAX_CELL characters per cell. XLSX files
are checked for zip bombs before they are opened, and XML is parsed with defusedxml."""

import csv
import io
import re
import zipfile
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal

MAX_ROWS = 5000
MAX_COLUMNS = 200
MAX_CELL = 1000
MAX_XLSX_UNCOMPRESSED = 100 * 1024 * 1024
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

Row = tuple[int, dict[str, str]]  # (spreadsheet row number, header -> value)


class ImportFileError(Exception):
    """The file as a whole cannot be imported. The message is shown to the user."""


def normalize_header(h: str) -> str:
    """'Pmax W ' -> 'pmax_w'; 'Country of origin' -> 'country_of_origin'."""
    return re.sub(r"[^a-z0-9]+", "_", h.strip().lower()).strip("_")


def _cell(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if v.is_integer() and abs(v) < 1e15:
            return str(int(v))
        return format(Decimal(repr(v)).normalize(), "f")
    if isinstance(v, datetime | date):
        return v.isoformat()
    return str(v).strip()


def _table(
    header_raw: list[str] | None, body: Iterable[tuple[int, list[str]]]
) -> tuple[list[str], list[Row]]:
    if header_raw is None:
        raise ImportFileError("The file is empty")
    while header_raw and not header_raw[-1].strip():
        header_raw = header_raw[:-1]
    if not header_raw:
        raise ImportFileError("The first row must hold the column names")
    if len(header_raw) > MAX_COLUMNS:
        raise ImportFileError(f"The file has more than {MAX_COLUMNS} columns")
    headers = [normalize_header(h) for h in header_raw]
    if "" in headers:
        pos = headers.index("") + 1
        raise ImportFileError(f"Column {pos} has no name")
    dupes = sorted({h for h in headers if headers.count(h) > 1})
    if dupes:
        raise ImportFileError(f"These columns appear more than once: {', '.join(dupes)}")

    out: list[Row] = []
    for i, cells in body:
        values = [c.strip() for c in cells]
        if not any(values):
            continue  # blank lines are skipped
        if any(values[len(headers) :]):
            raise ImportFileError(f"Row {i} has more values than there are columns")
        if len(out) >= MAX_ROWS:
            raise ImportFileError(f"The file has more than {MAX_ROWS} rows. Split it into parts.")
        rec = {h: (values[j] if j < len(values) else "") for j, h in enumerate(headers)}
        if any(len(v) > MAX_CELL for v in rec.values()):
            raise ImportFileError(f"Row {i} has a value longer than {MAX_CELL} characters")
        out.append((i, rec))
    if not out:
        raise ImportFileError("The file has column names but no rows")
    return headers, out


def read_csv(data: bytes) -> tuple[list[str], list[Row]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        msg = "The CSV file is not UTF-8. Save it as 'CSV UTF-8' and try again."
        raise ImportFileError(msg) from exc
    first = text.split("\n", 1)[0]
    delimiter = ";" if first.count(";") > first.count(",") else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        header = next(reader, None)
        return _table(header, ((i, cells) for i, cells in enumerate(reader, start=2)))
    except csv.Error as exc:
        raise ImportFileError(f"The CSV file could not be read: {exc}") from exc


def read_xlsx(data: bytes) -> tuple[list[str], list[Row]]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_XLSX_UNCOMPRESSED:
                raise ImportFileError("The Excel file is too large once unpacked")
    except zipfile.BadZipFile as exc:
        raise ImportFileError("The Excel file could not be opened") from exc

    import openpyxl

    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - any parser failure means an unreadable file
        raise ImportFileError("The Excel file could not be opened") from exc
    try:
        it = wb.worksheets[0].iter_rows(values_only=True)
        first = next(it, None)
        header = [_cell(v) for v in first[: MAX_COLUMNS + 1]] if first else None
        body = ((i, [_cell(v) for v in raw]) for i, raw in enumerate(it, start=2))
        return _table(header, body)
    finally:
        wb.close()


def read_table(data: bytes, content_type: str) -> tuple[list[str], list[Row]]:
    if content_type == XLSX:
        return read_xlsx(data)
    return read_csv(data)
