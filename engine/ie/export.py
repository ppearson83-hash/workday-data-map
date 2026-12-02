"""INT-008: export the generated documents to Word (.docx) in one step, so a customer can edit and sign them.

    python -m ie export <integration folder> [...]

Writes out/export/{FDD,TDD,DISCLOSURE,STAFF_SHEET}.docx from the Markdown the build wrote. Standard library only (a
.docx is a zip of XML parts), so nothing new enters the pinned engine requirements. Headings, paragraphs, bullet and
numbered lists, tables, bold, italic and inline code carry over. The .docx opens in Word and imports into Google Docs
or Claude Docs as an editable document. Files are byte-for-byte reproducible (fixed zip timestamps).
"""
import os, re, sys, zipfile
from xml.sax.saxutils import escape

DOCS = ('FDD', 'TDD', 'DISCLOSURE', 'STAFF_SHEET')
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
STAMP = (2026, 1, 1, 0, 0, 0)

CONTENT_TYPES = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>'''
RELS = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>'''
DOC_RELS = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>'''


def _style(sid, name, size, bold=True, based='Normal'):
    return (f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/><w:basedOn w:val="{based}"/>'
            f'<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="240" w:after="80"/>'
            f'<w:outlineLvl w:val="{int(sid[-1]) - 1}"/></w:pPr><w:rPr>{"<w:b/>" if bold else ""}<w:sz w:val="{size}"/></w:rPr></w:style>')


STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          f'<w:styles xmlns:w="{W}"><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>'
          '<w:sz w:val="21"/></w:rPr></w:rPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:pPr><w:spacing w:after="100"/></w:pPr></w:style>'
          + _style('Heading1', 'heading 1', 32) + _style('Heading2', 'heading 2', 26) + _style('Heading3', 'heading 3', 23)
          + '<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/>'
          '<w:pPr><w:spacing w:after="40"/><w:ind w:left="360" w:hanging="240"/></w:pPr></w:style>'
          '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders>'
          + ''.join(f'<w:{b} w:val="single" w:sz="4" w:space="0" w:color="A0A0A0"/>' for b in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'))
          + '</w:tblBorders><w:tblCellMar><w:left w:w="80" w:type="dxa"/><w:right w:w="80" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
          '</w:styles>')

ILLEGAL = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]')
SEPARATOR = re.compile(r'^\s*\|?(\s*:?-{3,}:?\s*\|)*\s*:?-{3,}:?\s*\|?\s*$')   # |---|:--:| and nothing else


def xml_text(t):
    """Text that is legal inside XML 1.0 (control characters dropped), escaped."""
    return escape(ILLEGAL.sub('', t))


INLINE = re.compile(r'(\*\*.+?\*\*|`[^`]+`|(?<![*\w])\*[^*\s][^*]*?\*(?!\*))')


def runs(text, bold=False):
    out = []
    for part in INLINE.split(text):
        if not part:
            continue
        b, i, code, t = bold, False, False, part
        if part.startswith('**') and part.endswith('**') and len(part) > 4:
            b, t = True, part[2:-2]
        elif part.startswith('`') and part.endswith('`'):
            code, t = True, part[1:-1]
        elif part.startswith('*') and part.endswith('*') and len(part) > 2:
            i, t = True, part[1:-1]
        # CT_RPr child order: rFonts, b, i, ..., sz
        rpr = ('<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/>' if code else '') + ('<w:b/>' if b else '') + \
              ('<w:i/>' if i else '') + ('<w:sz w:val="19"/>' if code else '')
        out.append(f'<w:r>{"<w:rPr>" + rpr + "</w:rPr>" if rpr else ""}<w:t xml:space="preserve">{xml_text(t)}</w:t></w:r>')
    return ''.join(out)


def para(text, style=None, bold=False, indent=0, code=False):
    ind = f'<w:ind w:left="{360 + 360 * indent}" w:hanging="240"/>' if indent else ''
    ppr = f'<w:pPr>{f"<w:pStyle w:val=\"{style}\"/>" if style else ""}{ind}</w:pPr>' if (style or ind) else ''
    body = runs(text, bold) if not code else \
        f'<w:r><w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/><w:sz w:val="19"/></w:rPr><w:t xml:space="preserve">{xml_text(text)}</w:t></w:r>'
    return f'<w:p>{ppr}{body}</w:p>'


def cells(line):
    s = line.strip()
    s = s[1:] if s.startswith('|') else s
    s = s[:-1] if s.endswith('|') and not s.endswith('\\|') else s
    return [c.strip().replace('\x00', '|') for c in s.replace('\\|', '\x00').split('|')]


def table(lines):
    rows = [cells(l) for l in lines if not SEPARATOR.match(l)]
    if not rows:
        return ''
    n = max(len(r) for r in rows)
    xml = ['<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="5000" w:type="pct"/></w:tblPr>',
           '<w:tblGrid>' + '<w:gridCol/>' * n + '</w:tblGrid>']
    for k, r in enumerate(rows):
        xml.append('<w:tr>' + ('<w:trPr><w:tblHeader/></w:trPr>' if k == 0 else ''))
        for c in r + [''] * (n - len(r)):
            xml.append(f'<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/></w:tcPr>{para(c, bold=(k == 0))}</w:tc>')
        xml.append('</w:tr>')
    xml.append('</w:tbl>')
    return ''.join(xml)


def to_docx_xml(md):
    """Markdown as the engine writes it -> word/document.xml body."""
    body, lines, i = [], md.splitlines(), 0
    while i < len(lines):
        l = lines[i]
        if l.strip().startswith('```'):                    # code block: kept verbatim, monospace, never parsed
            i += 1
            while i < len(lines) and not lines[i].strip().startswith('```'):
                body.append(para(lines[i], code=True))
                i += 1
            i += 1
            continue
        if l.lstrip().startswith('|'):
            j = i
            while j < len(lines) and lines[j].lstrip().startswith('|'):
                j += 1
            body.append(table(lines[i:j]))
            body.append('<w:p/>')
            i = j
            continue
        m = re.match(r'^(#{1,6})\s+(.*)', l)
        lead = (len(l) - len(l.lstrip(' '))) // 2              # nested list level, two spaces per level
        if m:
            body.append(para(m.group(2), f'Heading{min(len(m.group(1)), 3)}'))   # #### and deeper read as level 3
        elif re.match(r'^\s*[-*]\s+', l):
            body.append(para('• ' + re.sub(r'^\s*[-*]\s+', '', l), 'ListParagraph', indent=lead))
        elif re.match(r'^\s*\d+\.\s+', l):
            body.append(para(l.strip(), 'ListParagraph', indent=lead))
        elif l.strip():
            body.append(para(l.strip()))
        i += 1
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}"><w:body>'
            + ''.join(body) + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="0" w:footer="0" w:gutter="0"/></w:sectPr>'
            '</w:body></w:document>')


def write_docx(md, path):
    parts = [('[Content_Types].xml', CONTENT_TYPES), ('_rels/.rels', RELS), ('word/_rels/document.xml.rels', DOC_RELS),
             ('word/styles.xml', STYLES), ('word/document.xml', to_docx_xml(md))]
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in parts:
            z.writestr(zipfile.ZipInfo(name, STAMP), data)


def export(folder):
    """Every generated document of one built integration -> out/export/*.docx. Returns the paths written."""
    out = os.path.join(folder, 'out')
    dest = os.path.join(out, 'export')
    os.makedirs(dest, exist_ok=True)
    written = []
    for name in DOCS:
        src = os.path.join(out, f'{name}.md')
        if os.path.exists(src):
            p = os.path.join(dest, f'{name}.docx')
            write_docx(open(src, encoding='utf-8').read(), p)
            written.append(p)
    if not written:
        raise FileNotFoundError(f'{folder}: nothing to export; run `python -m ie build {folder}` first')
    return written


if __name__ == '__main__':
    for f in sys.argv[1:]:
        print('\n'.join(export(f)))
