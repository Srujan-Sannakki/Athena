"""Minimal two-sheet Excel export. Source strings are always literal inline cells."""
import csv
from io import BytesIO,StringIO
from xml.sax.saxutils import escape
from zipfile import ZipFile,ZIP_DEFLATED

SHEET = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships"


def export(files):
    stream = BytesIO()
    with ZipFile(stream,"w",ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in (1,2))+"</Types>")
        z.writestr("_rels/.rels",f'<Relationships xmlns="{PACKAGE}"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml",f'<workbook xmlns="{SHEET}" xmlns:r="{REL}"><sheets><sheet name="Totals" sheetId="1" r:id="rId1"/><sheet name="Records" sheetId="2" r:id="rId2"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",f'<Relationships xmlns="{PACKAGE}">'+
                   "".join(f'<Relationship Id="rId{i}" Type="{REL}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in (1,2))+"</Relationships>")
        for sheet,name in enumerate(("totals.csv","records.csv"),1):
            with z.open(f"xl/worksheets/sheet{sheet}.xml","w") as f:
                f.write(f'<worksheet xmlns="{SHEET}"><cols><col min="1" max="4" width="24" customWidth="1"/></cols><sheetData>'.encode())
                for i,row in enumerate(csv.reader(StringIO(files[name])),1):
                    cells = []
                    for col,value in enumerate(row):
                        ref = chr(65+col)+str(i)
                        if i>1 and value and col in ({1} if sheet==1 else {0,2}):
                            cells.append(f'<c r="{ref}"><v>{value.lstrip("+")}</v></c>')
                        else:
                            literal = escape("".join(c for c in value if c>=" " or c in "\r\n\t"))
                            cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{literal}</t></is></c>')
                    f.write((f'<row r="{i}">'+"".join(cells)+"</row>").encode())
                f.write(b'</sheetData></worksheet>')
    return stream.getvalue()
