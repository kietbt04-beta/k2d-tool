"""Nhập / Xuất danh sách tài khoản ra Excel (.xlsx) và CSV (.csv) thuần Python (zero-dependency)."""
from __future__ import annotations

import csv
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape


EXPORT_COLUMNS: list[tuple[str, str]] = [
    ("profile_name", "Tên hồ sơ"),
    ("username", "ID TikTok"),
    ("logged", "Logged"),
    ("proxy", "Proxy"),
    ("ptype", "Loại Proxy"),
    ("views_30d", "Views (30d)"),
    ("followers", "Followers"),
    ("views_total", "Tổng Views"),
    ("likes", "Tổng Like"),
    ("posts", "Tổng Video"),
    ("earned", "$Earned"),
    ("balance", "$Balance"),
    ("cs", "BKT (CS)"),
    ("rpm", "RPM"),
    ("country", "Quốc gia"),
    ("kyc", "KYC"),
    ("vat", "VAT"),
    ("vvp", "VVP"),
    ("paypal", "PayPal"),
    ("privacy", "Privacy"),
    ("reapply", "Re.Apply"),
    ("email", "Email"),
    ("password", "Mật khẩu TikTok"),
    ("totp_secret", "2FA Secret"),
    ("passmail", "Pass Mail"),
    ("mail_kp", "Mail khôi phục"),
    ("passmail_kp", "Pass Mail KP"),
    ("cookie", "Cookie"),
    ("project", "Dự án"),
    ("upload_dir", "Thư mục upload"),
    ("music_query", "Nhạc upload"),
    ("status", "Tình trạng"),
    ("note", "Ghi chú"),
]

NUMERIC_FIELDS = {"views_30d", "followers", "views_total", "likes", "posts", "earned", "balance", "vvp"}

# Map tiêu đề cột linh hoạt (tiếng Việt / tiếng Anh / viết tắt) -> cột DB
IMPORT_HEADER_MAP: dict[str, str] = {
    "profile_name": "profile_name", "tên hồ sơ": "profile_name", "ten ho so": "profile_name",
    "profile": "profile_name", "name": "profile_name", "tên": "profile_name",
    "username": "username", "id tiktok": "username", "tiktok": "username", "user": "username",
    "uore": "username", "username_on_tiktok": "username",
    "password": "password", "pass": "password", "mật khẩu": "password", "mật khẩu tiktok": "password",
    "totp_secret": "totp_secret", "2fa": "totp_secret", "2fa secret": "totp_secret", "auth_2fa": "totp_secret",
    "email": "email", "mail": "email",
    "passmail": "passmail", "pass mail": "passmail", "password_email": "passmail",
    "mail_kp": "mail_kp", "mail khôi phục": "mail_kp", "recovery mail": "mail_kp",
    "passmail_kp": "passmail_kp", "pass mail kp": "passmail_kp",
    "proxy": "proxy",
    "ptype": "ptype", "loại proxy": "ptype", "type": "ptype", "proxy_type": "ptype",
    "cookie": "cookie", "cookies": "cookie", "cookies_browser": "cookie",
    "project": "project", "dự án": "project", "du an": "project",
    "upload_dir": "upload_dir", "thư mục upload": "upload_dir", "folder_upload": "upload_dir",
    "music_query": "music_query", "nhạc upload": "music_query", "music_bypass": "music_query",
    "note": "note", "ghi chú": "note", "ghi chu": "note",
    "country": "country", "quốc gia": "country", "qg": "country",
    "paypal": "paypal",
    "refresh_token": "refresh_token",
    "client_id": "client_id",
}


def _col_letter(idx: int) -> str:
    """Chuyển chỉ số cột 0-based thành tên cột Excel (A, B, ..., Z, AA, AB...)."""
    res = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def _col_index(ref: str) -> int:
    """Chuyển tham chiếu ô Excel (vd 'AB12') thành chỉ số cột 0-based."""
    m = re.match(r"([A-Za-z]+)", ref or "")
    if not m:
        return 0
    val = 0
    for ch in m.group(1).upper():
        val = val * 26 + (ord(ch) - 64)
    return val - 1


def _sanitize_xml(val: object) -> str:
    s = "" if val is None else str(val)
    # Loại bỏ ký tự điều khiển XML không hợp lệ
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)
    return xml_escape(s)


def write_xlsx(path: str | Path, headers: list[str], rows: list[list[object]], sheet_name: str = "K2D Accounts") -> Path:
    """Ghi file .xlsx chuẩn OOXML với dòng tiêu đề tô màu đậm, đóng băng dòng 1 và tự căn độ rộng cột."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    safe_sheet = re.sub(r"[\\/*?:\[\]]+", "", sheet_name)[:31] or "Sheet1"

    # Tính độ rộng cột tối ưu
    col_widths = [max(10, len(str(h)) + 3) for h in headers]
    for r in rows[:300]:
        for c, v in enumerate(r):
            if c < len(col_widths):
                ln = min(42, len(str("" if v is None else v)) + 2)
                if ln > col_widths[c]:
                    col_widths[c] = ln

    cols_xml = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>'
        for i, w in enumerate(col_widths)
    )

    sheet_rows: list[str] = []
    # Header row (style s="1")
    h_cells = []
    for c, h in enumerate(headers):
        ref = f"{_col_letter(c)}1"
        h_cells.append(f'<c r="{ref}" t="inlineStr" s="1"><is><t>{_sanitize_xml(h)}</t></is></c>')
    sheet_rows.append(f'<row r="1" ht="24" customHeight="1">{"".join(h_cells)}</row>')

    # Data rows (style s="2" for regular, s="3" for striped even rows)
    for r_idx, row in enumerate(rows, start=2):
        st = "3" if r_idx % 2 == 0 else "2"
        cells = []
        for c, val in enumerate(row):
            ref = f"{_col_letter(c)}{r_idx}"
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                cells.append(f'<c r="{ref}" s="{st}"><v>{val}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr" s="{st}"><is><t>{_sanitize_xml(val)}</t></is></c>')
        sheet_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    last_ref = f"{_col_letter(max(0, len(headers) - 1))}{len(rows) + 1}"
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        '</sheetView></sheetViews>'
        f'<cols>{cols_xml}</cols>'
        f'<sheetData>{"".join(sheet_rows)}</sheetData>'
        f'<autoFilter ref="A1:{last_ref}"/>'
        '</worksheet>'
    )

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2">'
        '<font><sz val="10"/><name val="Segoe UI"/></font>'
        '<font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Segoe UI"/></font>'
        '</fonts>'
        '<fills count="4">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF1A1E33"/></patternFill></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFF4F6FB"/></patternFill></fill>'
        '</fills>'
        '<borders count="2">'
        '<border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border>'
        '<left style="thin"><color rgb="FFD8DEEB"/></left>'
        '<right style="thin"><color rgb="FFD8DEEB"/></right>'
        '<top style="thin"><color rgb="FFD8DEEB"/></top>'
        '<bottom style="thin"><color rgb="FFD8DEEB"/></bottom>'
        '</border>'
        '</borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="4">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">'
        '<alignment horizontal="center" vertical="center"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1"/>'
        '<xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFill="1" applyBorder="1"/>'
        '</cellXfs>'
        '</styleSheet>'
    )

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '</Types>'
    )

    rels_root = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )

    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{_sanitize_xml(safe_sheet)}" sheetId="1" r:id="rId1"/></sheets>'
        '</workbook>'
    )

    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '</Relationships>'
    )

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels_root)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/styles.xml", styles_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return out


_MAX_XLSX_XML_BYTES = 25 * 1024 * 1024  # 25 MB limit chống zip-bomb


def _safe_xml_from_zip(zf: zipfile.ZipFile, member: str) -> ET.Element:
    info = zf.getinfo(member)
    if info.file_size > _MAX_XLSX_XML_BYTES:
        raise ValueError(f"File XML trong Excel quá lớn ({info.file_size} bytes)")
    raw = zf.read(member)
    head = raw[:2048].upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        raise ValueError("File XML chứa thực thể DOCTYPE/ENTITY không an toàn")
    return ET.fromstring(raw)


def read_xlsx(path: str | Path) -> list[list[str]]:
    """Đọc toàn bộ dòng của sheet đầu tiên trong file .xlsx thuần Python (an toàn với file hỏng/XML độc hại)."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    try:
        zf_ctx = zipfile.ZipFile(path, "r")
    except (zipfile.BadZipFile, OSError) as e:
        raise ValueError(f"File Excel (.xlsx) không hợp lệ hoặc bị hỏng: {e}") from e
    with zf_ctx as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            try:
                root = _safe_xml_from_zip(zf, "xl/sharedStrings.xml")
            except ET.ParseError as e:
                raise ValueError(f"File Excel bị hỏng cấu trúc XML: {e}") from e
            for si in root.findall(f"{ns}si"):
                parts = [t.text or "" for t in si.iter(f"{ns}t")]
                shared.append("".join(parts))

        # Tìm sheet đầu tiên
        sheet_names = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        if not sheet_names:
            return []
        try:
            sroot = _safe_xml_from_zip(zf, sheet_names[0])
        except ET.ParseError as e:
            raise ValueError(f"Sheet Excel bị hỏng cấu trúc XML: {e}") from e
        rows: list[list[str]] = []
        for row_el in sroot.findall(f".//{ns}sheetData/{ns}row"):
            cells: dict[int, str] = {}
            max_c = -1
            for c_el in row_el.findall(f"{ns}c"):
                ref = c_el.attrib.get("r", "")
                c_idx = _col_index(ref) if ref else (max_c + 1)
                max_c = max(max_c, c_idx)
                ctype = c_el.attrib.get("t", "")
                val = ""
                if ctype == "s":
                    v_el = c_el.find(f"{ns}v")
                    if v_el is not None and v_el.text:
                        try:
                            idx = int(v_el.text)
                            val = shared[idx] if 0 <= idx < len(shared) else ""
                        except ValueError:
                            val = ""
                elif ctype == "inlineStr":
                    val = "".join(t.text or "" for t in c_el.iter(f"{ns}t"))
                else:
                    v_el = c_el.find(f"{ns}v")
                    if v_el is not None and v_el.text is not None:
                        val = v_el.text
                cells[c_idx] = val.strip()
            if max_c >= 0:
                row_list = [cells.get(i, "") for i in range(max_c + 1)]
                if any(row_list):
                    rows.append(row_list)
        return rows


def export_accounts_excel(path: str | Path, accounts: list, columns: list[tuple[str, str]] | None = None) -> Path:
    cols = columns or EXPORT_COLUMNS
    headers = [lbl for _, lbl in cols]
    rows: list[list[object]] = []
    for a in accounts:
        d = dict(a)
        r: list[object] = []
        for k, _ in cols:
            v = d.get(k, "")
            if k in NUMERIC_FIELDS:
                try:
                    num = float(v or 0)
                    r.append(int(num) if k not in ("earned", "balance") else round(num, 2))
                except (ValueError, TypeError):
                    r.append(0)
            else:
                r.append("" if v is None else str(v))
        rows.append(r)
    return write_xlsx(path, headers, rows, sheet_name="K2D Accounts")


def export_accounts_csv(path: str | Path, accounts: list, columns: list[tuple[str, str]] | None = None) -> Path:
    cols = columns or EXPORT_COLUMNS
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow([lbl for _, lbl in cols])
        for a in accounts:
            d = dict(a)
            w.writerow(["" if d.get(k) is None else d.get(k) for k, _ in cols])
    return out


def import_accounts_spreadsheet(path: str | Path) -> list[dict[str, str]]:
    """Đọc file .xlsx hoặc .csv và trả về danh sách dict trường tài khoản đã map chuẩn."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext == ".xlsx":
        raw_rows = read_xlsx(p)
    else:
        with open(p, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
            sample = f.read(2048)
            f.seek(0)
            delim = ";" if sample.count(";") > sample.count(",") else ","
            raw_rows = [r for r in csv.reader(f, delimiter=delim) if any(c.strip() for c in r)]

    if not raw_rows:
        return []

    first = [c.strip().lower() for c in raw_rows[0]]
    col_map: dict[int, str] = {}
    for idx, h in enumerate(first):
        if h in IMPORT_HEADER_MAP:
            col_map[idx] = IMPORT_HEADER_MAP[h]

    # Nếu dòng 1 là tiêu đề hợp lệ -> đọc từ dòng 2; ngược lại mặc định theo thứ tự phổ biến
    if col_map:
        data_rows = raw_rows[1:]
    else:
        default_order = ["profile_name", "username", "password", "email", "passmail", "proxy", "cookie", "note"]
        col_map = {i: k for i, k in enumerate(default_order)}
        data_rows = raw_rows

    out: list[dict[str, str]] = []
    for row in data_rows:
        item: dict[str, str] = {}
        for idx, field in col_map.items():
            if idx < len(row) and row[idx].strip():
                item[field] = row[idx].strip()
        if any(item.values()):
            out.append(item)
    return out
