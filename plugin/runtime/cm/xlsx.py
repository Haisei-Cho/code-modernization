"""Write a workbook a person opens in a spreadsheet program, with the standard library only: sheets of text with a bold,
frozen first row and a filter on it, wrapped cells, column widths, and lists to choose from in some columns. Reading
one back is ``sources._xlsx_rows``."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships"
CELL_TEXT = 32767  # the most a cell holds
NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
STYLES = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="{MAIN}">
<fonts count="2"><font><sz val="10"/><name val="Meiryo UI"/></font><font><b/><sz val="10"/><name val="Meiryo UI"/></font></fonts>
<fills count="4"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFE8ECF2"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFFF6D6"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>
<border><left/><right/><top/><bottom style="thin"><color rgb="FFB8C0CC"/></bottom><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="4">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="3" borderId="0" xfId="0" applyFill="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""
HEAD, PLAIN, ANSWER = 1, 2, 3  # the styles above: the first row, a cell, a cell a person writes in


def column(n: int) -> str:
    """The letters of a column, from 0 (``A``)."""
    out = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def _text(value) -> str:
    return NOT_XML.sub("", "" if value is None else str(value))[:CELL_TEXT]


def _sheet(sheet: dict) -> str:
    rows = sheet["rows"]
    width = max((len(r) for r in rows), default=1)
    answers = set(sheet.get("answers") or [])
    out = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="{MAIN}" xmlns:r="{RELS}">']
    if len(rows) > 1 and sheet.get("header", True):
        out.append('<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                   "</sheetView></sheetViews>")
    if sheet.get("widths"):
        out.append("<cols>" + "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(sheet["widths"])) + "</cols>")
    out.append("<sheetData>")
    for n, row in enumerate(rows, 1):
        cells = []
        for i, value in enumerate(row):
            style = HEAD if n == 1 and sheet.get("header", True) else ANSWER if i in answers else PLAIN
            text = _text(value)
            if text:
                cells.append(f'<c r="{column(i)}{n}" t="inlineStr" s="{style}"><is><t xml:space="preserve">{escape(text)}</t></is></c>')
            elif i in answers or style == HEAD:
                cells.append(f'<c r="{column(i)}{n}" s="{style}"/>')
        out.append(f'<row r="{n}">' + "".join(cells) + "</row>")
    out.append("</sheetData>")
    if len(rows) > 1 and sheet.get("header", True):
        out.append(f'<autoFilter ref="A1:{column(width - 1)}{len(rows)}"/>')
    choices = sheet.get("choices") or {}
    if choices and len(rows) > 1:
        out.append(f'<dataValidations count="{len(choices)}">')
        for i, values in choices.items():
            listed = escape('"' + ",".join(values) + '"')
            out.append(f'<dataValidation type="list" allowBlank="1" showErrorMessage="1" sqref="{column(i)}2:{column(i)}{len(rows)}">'
                       f"<formula1>{listed}</formula1></dataValidation>")
        out.append("</dataValidations>")
    out.append("</worksheet>")
    return "".join(out)


def write(path: Path, sheets: list[dict]) -> None:
    """Each sheet: ``name``, ``rows`` (the first is the header), and optionally ``widths`` (characters per column),
    ``answers`` (the columns a person writes in, shaded), ``choices`` ({column: [values]}), ``header`` (False: the
    first row is not a header) and ``hidden``."""
    names = [escape(s["name"][:31], {'"': "&quot;"}) for s in sheets]
    types = "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                    for i in range(1, len(sheets) + 1))
    filters = "".join(f'<definedName name="_xlnm._FilterDatabase" localSheetId="{i}" hidden="1">\'{n}\'!$A$1:${column(max(len(r) for r in s["rows"]) - 1)}${len(s["rows"])}</definedName>'
                      for i, (s, n) in enumerate(zip(sheets, names)) if len(s["rows"]) > 1 and s.get("header", True))
    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                               '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                               '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                               '<Default Extension="xml" ContentType="application/xml"/>'
                               '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                               '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                               + types + "</Types>",
        "_rels/.rels": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{PACKAGE}">'
                       f'<Relationship Id="rId1" Type="{RELS}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<workbook xmlns="{MAIN}" xmlns:r="{RELS}"><sheets>'
                           + "".join(f'<sheet name="{n}" sheetId="{i}"{" state=\"hidden\"" if s.get("hidden") else ""} r:id="rId{i}"/>'
                                   for i, (n, s) in enumerate(zip(names, sheets), 1)) + "</sheets>"
                           + (f"<definedNames>{filters}</definedNames>" if filters else "") + "</workbook>",
        "xl/_rels/workbook.xml.rels": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{PACKAGE}">'
                                      + "".join(f'<Relationship Id="rId{i}" Type="{RELS}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                                                for i in range(1, len(sheets) + 1))
                                      + f'<Relationship Id="rId{len(sheets) + 1}" Type="{RELS}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": STYLES,
        **{f"xl/worksheets/sheet{i}.xml": _sheet(s) for i, s in enumerate(sheets, 1)},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text)
    try:
        temp.replace(path)
    except OSError:  # open in a spreadsheet program
        temp.unlink(missing_ok=True)
        raise
