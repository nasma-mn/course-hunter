"""Build the Hebrew Word SOP from SOP.md.

    python build_sop.py

Reads SOP.md and flowchart.png (next to this file), writes ../SOP.docx.
Uses only the standard library.
"""

import re
import struct
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "SOP.md"
FLOWCHART = HERE / "flowchart.png"
OUTPUT = HERE.parent / "SOP.docx"

FONT = "Segoe UI"
FONTS = f'<w:rFonts w:ascii="{FONT}" w:hAnsi="{FONT}" w:cs="{FONT}"/>'
INK = "1C1F1E"
ACCENT = "1E5B4A"
MUTED = "5F6B66"
QUOTE_FILL = "F0F3F1"
HAIRLINE = "C5CDC9"
TEXT_WIDTH = 9638  # A4 minus 2 cm margins, in twentieths of a point
NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

# Latin words, file names, times and numbers stay left-to-right inside Hebrew text,
# otherwise Word shows "MEMORY.md" as "md.MEMORY".
LTR = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._:/\-]*[A-Za-z0-9])?")


def run(text, bold=False, rtl=True, color=None):
    props = (("<w:b/><w:bCs/>" if bold else "") + (f'<w:color w:val="{color}"/>' if color else "")
             + ("<w:rtl/>" if rtl else ""))
    return (f"<w:r>{f'<w:rPr>{props}</w:rPr>' if props else ''}"
            f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r>')


def runs(text, bold=False):
    out = []
    for index, part in enumerate(text.replace("`", "").split("**")):
        is_bold = bold or index % 2 == 1
        position = 0
        for match in LTR.finditer(part):
            if match.start() > position:
                out.append(run(part[position:match.start()], is_bold))
            out.append(run(match.group(), is_bold, rtl=False))
            position = match.end()
        if position < len(part):
            out.append(run(part[position:], is_bold))
    return "".join(out)


def paragraph(text, style=None, bold=False, extra=""):
    style_xml = f'<w:pStyle w:val="{style}"/>' if style else ""
    return f"<w:p><w:pPr>{style_xml}{extra}</w:pPr>{runs(text, bold)}</w:p>"


def heading(text, style, extra=""):
    """The section number stands out in color, the title stays black."""
    number, title = re.fullmatch(r"([\d.]+?)\.? (.+)", text).groups()
    return (f'<w:p><w:pPr><w:pStyle w:val="{style}"/>{extra}</w:pPr>'
            f'{run(number, rtl=False, color=ACCENT)}{run("   ")}{runs(title)}</w:p>')


def edge(side, size, color):
    return f'<w:{side} w:val="single" w:sz="{size}" w:space="0" w:color="{color}"/>'


def table(rows, shares, control=False):
    """Horizontal lines only. control=True is the document details box under the title."""
    widths = [round(TEXT_WIDTH * share / sum(shares)) for share in shares]
    widths[-1] += TEXT_WIDTH - sum(widths)
    edges = (edge("top", 12, ACCENT) + edge("bottom", 12, ACCENT) if control
             else edge("bottom", 4, HAIRLINE) + edge("insideH", 4, HAIRLINE))
    xml = [f'<w:tbl><w:tblPr><w:bidiVisual/><w:tblW w:w="{TEXT_WIDTH}" w:type="dxa"/>'
           f"<w:tblBorders>{edges}</w:tblBorders><w:tblLayout w:type='fixed'/><w:tblCellMar>"
           '<w:top w:w="60" w:type="dxa"/><w:left w:w="100" w:type="dxa"/>'
           '<w:bottom w:w="60" w:type="dxa"/><w:right w:w="100" w:type="dxa"/>'
           "</w:tblCellMar></w:tblPr><w:tblGrid>"
           + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>"]
    for index, cells in enumerate(rows):
        head = index == 0
        xml.append(f"<w:tr><w:trPr><w:cantSplit/>{'<w:tblHeader/>' if head else ''}</w:trPr>")
        for width, cell in zip(widths, cells, strict=True):
            rule = f"<w:tcBorders>{edge('bottom', 12, ACCENT)}</w:tcBorders>" if head and not control else ""
            cell_style = ("ControlLabel" if head else "ControlValue") if control else "TableText"
            # Short tables stay on one page; long ones may break, repeating the header.
            keep = "<w:keepNext/>" if head or (len(rows) <= 9 and index < len(rows) - 1) else ""
            xml.append(f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{rule}</w:tcPr>'
                       f"{paragraph(cell, cell_style, bold=head and not control, extra=keep)}</w:tc>")
        xml.append("</w:tr>")
    xml.append("</w:tbl>")
    return "".join(xml) + paragraph("", "AfterTable")


def picture(path, max_width_cm=16.5, max_height_cm=18.6):
    width, height = struct.unpack(">II", path.read_bytes()[16:24])
    scale = min(max_width_cm / width, max_height_cm / height) * 360000
    cx, cy = int(width * scale), int(height * scale)
    alt = "תרשים זרימה של הריצה היומית, מקריאת הזיכרון ועד הסיכום"
    return (
        # Normal text has a fixed line height, which would crop a picture to one line.
        '<w:p><w:pPr><w:bidi/><w:spacing w:line="240" w:lineRule="auto"/><w:jc w:val="center"/></w:pPr><w:r><w:drawing>'
        '<wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
        f'distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/>'
        f'<wp:docPr id="1" name="flowchart" descr="{alt}"/>'
        '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        '<pic:nvPicPr><pic:cNvPr id="1" name="flowchart.png"/><pic:cNvPicPr/></pic:nvPicPr>'
        '<pic:blipFill><a:blip r:embed="rIdFlow"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
        "</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>")


def convert(markdown):
    lines, out, shares, control, index = markdown.splitlines(), [], None, False, 0
    while index < len(lines):
        line = lines[index]
        if line.startswith("<!-- widths:"):
            shares = [int(n) for n in re.findall(r"\d+", line)]
        elif line == "<!-- control -->":
            control = True
        elif line.startswith("|"):
            rows = []
            while index < len(lines) and lines[index].startswith("|"):
                rows.append([cell.strip() for cell in lines[index].strip("|").split("|")])
                index += 1
            del rows[1]  # the |---| line
            out.append(table(rows, shares or [1] * len(rows[0]), control))
            shares, control = None, False
            continue
        elif line.startswith("```mermaid"):
            while not lines[index + 1].startswith("```"):
                index += 1
            index += 1
            out.append(picture(FLOWCHART))
        elif line.startswith("### "):
            out.append(heading(line[4:], "Heading2"))
        elif line.startswith("## "):
            new_page = "<w:pageBreakBefore/>" if "תרשים זרימה" in line else ""
            out.append(heading(line[3:], "Heading1", new_page))
        elif line.startswith("# "):
            out.append(paragraph(line[2:], "Title"))
        elif line.startswith("- "):
            out.append(paragraph(line[2:], "ListBullet"))
        elif line.startswith("> "):
            last = index + 1 == len(lines) or not lines[index + 1].startswith("> ")
            gap = '<w:spacing w:before="0" w:after="160" w:line="300" w:lineRule="exact"/>' if last else "<w:keepNext/>"
            out.append(paragraph(line[2:], "Template", extra=gap))
        elif line.strip():
            # A bold-only line, or a line right before a table, stays with what follows it.
            following = next((x for x in lines[index + 1:] if x.strip()), "")
            introduces = re.fullmatch(r"\*\*[^*]+\*\*", line) or following.startswith(("<!--", "|"))
            lead = "<w:keepNext/>" if introduces else ""
            out.append(paragraph(line, extra=lead))
        index += 1
    return "".join(out)


def style(style_id, name, size, before, after, *, bold=False, color="",
          ppr_start="", ppr_end="", default=False, exact=None):
    """One paragraph style. ppr_start/ppr_end go before/after <w:bidi/>, as the schema orders them.

    exact: fixed line height, so every line is evenly spaced.
    """
    line = f'w:line="{exact}" w:lineRule="exact"' if exact else 'w:line="264" w:lineRule="auto"'
    default_attr = ' w:default="1"' if default else ""
    based_on = "" if default else '<w:basedOn w:val="Normal"/>'
    bold_xml = "<w:b/><w:bCs/>" if bold else ""
    color_xml = f'<w:color w:val="{color}"/>' if color else ""
    return (
        f'<w:style w:type="paragraph" w:styleId="{style_id}"{default_attr}>'
        f'<w:name w:val="{name}"/>{based_on}<w:qFormat/><w:pPr>{ppr_start}<w:bidi/>'
        f'<w:spacing w:before="{before}" w:after="{after}" {line}/>{ppr_end}</w:pPr>'
        f'<w:rPr>{FONTS}{bold_xml}{color_xml}'
        f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/></w:rPr></w:style>')


STYLES = XML + f"<w:styles {NS}>" + (
    '<w:docDefaults><w:rPrDefault><w:rPr>'
    f'{FONTS}<w:sz w:val="21"/><w:szCs w:val="21"/>'
    '<w:lang w:val="en-US" w:bidi="he-IL"/></w:rPr></w:rPrDefault></w:docDefaults>') + "".join([
        style("Normal", "Normal", 21, 0, 110, color=INK, default=True, exact=310),
        style("Title", "Title", 52, 0, 60, bold=True, color=INK, ppr_start="<w:keepNext/>"),
        style("Heading1", "heading 1", 29, 300, 110, bold=True, color=INK,
              ppr_start="<w:keepNext/>", ppr_end='<w:outlineLvl w:val="0"/>'),
        style("Heading2", "heading 2", 23, 190, 90, bold=True, color=INK,
              ppr_start="<w:keepNext/>", ppr_end='<w:outlineLvl w:val="1"/>'),
        style("ListBullet", "List Bullet", 21, 0, 50, exact=310,
              ppr_start='<w:numPr><w:numId w:val="1"/></w:numPr>'),
        style("TableText", "Table Text", 19, 0, 0, exact=265),
        style("ControlLabel", "Control Label", 17, 20, 0, color=MUTED, exact=260),
        style("ControlValue", "Control Value", 23, 0, 20, bold=True, exact=320),
        style("AfterTable", "After Table", 8, 0, 100),
        style("Template", "Message Template", 20, 0, 0, exact=300,
              ppr_start=f'<w:keepLines/><w:shd w:val="clear" w:color="auto" w:fill="{QUOTE_FILL}"/>',
              ppr_end='<w:ind w:left="400" w:right="400"/>'),
        style("Header", "header", 17, 0, 0, color=MUTED,
              ppr_start=f'<w:tabs><w:tab w:val="right" w:pos="{TEXT_WIDTH}"/></w:tabs>'),
    ]) + "</w:styles>"

NUMBERING = XML + (
    f'<w:numbering {NS}><w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>'
    '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/>'
    '<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="400" w:hanging="260"/></w:pPr></w:lvl></w:abstractNum>'
    '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>')



def field(name):
    return ('<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            f'<w:r><w:instrText xml:space="preserve"> {name} </w:instrText></w:r>'
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r>'
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>')


HEADER = XML + (
    f'<w:hdr {NS}><w:p><w:pPr><w:pStyle w:val="Header"/></w:pPr>{runs("צייד הקורסים, נוהל עבודה")}'
    f'<w:r><w:tab/></w:r>{run("עמוד ")}{field("PAGE")}{run(" מתוך ")}{field("NUMPAGES")}</w:p></w:hdr>')

OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WORD_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml"
CONTENT_TYPES = XML + (
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
    f'<Override PartName="/word/document.xml" ContentType="{WORD_TYPE}.document.main+xml"/>'
    f'<Override PartName="/word/styles.xml" ContentType="{WORD_TYPE}.styles+xml"/>'
    f'<Override PartName="/word/numbering.xml" ContentType="{WORD_TYPE}.numbering+xml"/>'
    f'<Override PartName="/word/header1.xml" ContentType="{WORD_TYPE}.header+xml"/></Types>')
RELS_NS = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'
ROOT_RELS = XML + (f'<Relationships {RELS_NS}><Relationship Id="rId1" Type="{OFFICE}/officeDocument" '
                   'Target="word/document.xml"/></Relationships>')
DOC_RELS = XML + (
    f"<Relationships {RELS_NS}>"
    f'<Relationship Id="rIdStyles" Type="{OFFICE}/styles" Target="styles.xml"/>'
    f'<Relationship Id="rIdNum" Type="{OFFICE}/numbering" Target="numbering.xml"/>'
    f'<Relationship Id="rIdHeader" Type="{OFFICE}/header" Target="header1.xml"/>'
    f'<Relationship Id="rIdFlow" Type="{OFFICE}/image" Target="media/flowchart.png"/></Relationships>')


def main():
    body = convert(SOURCE.read_text(encoding="utf-8"))
    document = XML + (
        f'<w:document {NS}><w:body>{body}<w:sectPr><w:headerReference w:type="default" r:id="rIdHeader"/>'
        '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1304" w:right="1134" w:bottom="1134" '
        'w:left="1134" w:header="567" w:footer="567" w:gutter="0"/><w:bidi/></w:sectPr></w:body></w:document>')
    with zipfile.ZipFile(OUTPUT, "w", zipfile.ZIP_DEFLATED) as docx:
        docx.writestr("[Content_Types].xml", CONTENT_TYPES)
        docx.writestr("_rels/.rels", ROOT_RELS)
        docx.writestr("word/document.xml", document)
        docx.writestr("word/styles.xml", STYLES)
        docx.writestr("word/numbering.xml", NUMBERING)
        docx.writestr("word/header1.xml", HEADER)
        docx.writestr("word/_rels/document.xml.rels", DOC_RELS)
        docx.write(FLOWCHART, "word/media/flowchart.png")
    print("built", OUTPUT.name)


if __name__ == "__main__":
    main()
