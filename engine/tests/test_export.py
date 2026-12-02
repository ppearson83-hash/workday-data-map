"""INT-008: one step exports the FDD, TDD, disclosure record and staff sheet to editable Word documents."""
import os, re, shutil, sys, zipfile
from lxml import etree
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ie import export

EX = os.path.join(os.path.dirname(__file__), '..', 'examples')
NS = {'w': export.W}


def md_tables(md):
    blocks, cur = [], []
    for l in md.splitlines() + ['']:
        if l.lstrip().startswith('|'):
            cur.append(l)
        elif cur:
            blocks.append([export.cells(x) for x in cur if not re.match(r'^\s*\|?\s*:?-{2,}', x)])
            cur = []
    return blocks


def plain(cell_md):
    out = re.sub(r'\*\*(.+?)\*\*|`([^`]+)`', lambda m: m.group(1) or m.group(2), cell_md)
    return re.sub(r'(?<![*\w])\*([^*\s][^*]*?)\*(?!\*)', r'\1', out)


def exported(tmp_path):
    d = tmp_path / 'papdis'
    shutil.copytree(os.path.join(EX, 'papdis'), d, ignore=shutil.ignore_patterns('export'))
    return str(d), export.export(str(d))


def test_papdis_exports_all_four_documents_with_headings_and_tables_intact(tmp_path):
    d, paths = exported(tmp_path)
    assert [os.path.basename(p) for p in paths] == ['FDD.docx', 'TDD.docx', 'DISCLOSURE.docx', 'STAFF_SHEET.docx']
    for p in paths:
        md = open(os.path.join(d, 'out', os.path.basename(p).replace('.docx', '.md')), encoding='utf-8').read()
        with zipfile.ZipFile(p) as z:
            assert z.testzip() is None and {'[Content_Types].xml', 'word/document.xml', 'word/styles.xml'} <= set(z.namelist())
            doc = etree.fromstring(z.read('word/document.xml'))
        heads = [''.join(p.itertext()) for p in doc.iterfind('.//w:p', NS)
                 if p.find('w:pPr/w:pStyle', NS) is not None and p.find('w:pPr/w:pStyle', NS).get(f'{{{export.W}}}val').startswith('Heading')]
        want = [plain(m.group(2)) for m in re.finditer(r'^(#{1,3})\s+(.*)$', md, re.M)]
        assert heads == want, p
        tbls = doc.findall('.//w:tbl', NS)
        mdt = md_tables(md)
        assert len(tbls) == len(mdt), p
        for t, rows in zip(tbls, mdt):
            got = [[''.join(c.itertext()) for c in tr.findall('w:tc', NS)] for tr in t.findall('w:tr', NS)]
            assert got == [[plain(c) for c in r] + [''] * (len(got[0]) - len(r)) for r in rows]


def test_export_is_reproducible(tmp_path):
    d, paths = exported(tmp_path)
    first = [open(p, 'rb').read() for p in paths]
    assert [open(p, 'rb').read() for p in export.export(d)] == first


def test_export_before_build_says_what_to_do(tmp_path):
    os.makedirs(tmp_path / 'x' / 'out')
    try:
        export.export(str(tmp_path / 'x'))
        assert False
    except FileNotFoundError as e:
        assert 'python -m ie build' in str(e)


def _doc(md):
    return etree.fromstring(export.to_docx_xml(md).encode())       # also proves the XML is well formed


def _texts(doc, xpath):
    return [''.join(e.itertext()) for e in doc.iterfind(xpath, NS)]


def test_tricky_markdown_with_hand_written_expectations():
    md = "# A\n#### Deep\n```\n# not a heading\n| a | b |\n```\n- top\n  - nested\n\n" \
         "| `code` | b \\| c |\n|---|:---:|\n| --dry-run | x |\n\nName: O\x1bBrien\n"
    doc = _doc(md)
    styles = [(e.get(f'{{{export.W}}}val'), ''.join(e.getparent().getparent().itertext())) for e in doc.iterfind('.//w:pStyle', NS)]
    assert ('Heading1', 'A') in styles and ('Heading3', 'Deep') in styles
    assert not any(t == 'not a heading' for st, t in styles)          # fenced text is never parsed
    assert '# not a heading' in _texts(doc, './/w:p') and '| a | b |' in _texts(doc, './/w:p')
    assert len(doc.findall('.//w:tbl', NS)) == 1
    rows = [[''.join(c.itertext()) for c in tr.findall('w:tc', NS)] for tr in doc.iterfind('.//w:tr', NS)]
    assert rows == [['code', 'b | c'], ['--dry-run', 'x']]             # a data row starting with -- is kept
    assert 'Name: OBrien' in _texts(doc, './/w:p')                    # control character dropped, XML stays legal
    nested = [p for p in doc.iterfind('.//w:p', NS) if ''.join(p.itertext()) == '• nested'][0]
    assert nested.find('w:pPr/w:ind', NS) is not None


def test_a_table_of_only_dash_rows_does_not_crash():
    rows = [[''.join(c.itertext()) for c in tr.findall('w:tc', NS)] for tr in _doc("| --verbose | flag |\n|---|---|\n").iterfind('.//w:tr', NS)]
    assert rows == [['--verbose', 'flag']]


def test_run_and_paragraph_properties_follow_schema_order():
    order_rpr = ['rFonts', 'b', 'i', 'sz']
    order_ppr = ['pStyle', 'keepNext', 'spacing', 'ind', 'outlineLvl']
    doc = _doc("| `code` | *x* |\n|---|---|\n| a | b |\n\n- a\n  - b\n")
    styles = etree.fromstring(export.STYLES.encode())
    for root in (doc, styles):
        for rpr in root.iterfind('.//w:rPr', NS):
            names = [etree.QName(c).localname for c in rpr]
            assert names == sorted(names, key=order_rpr.index), names
        for ppr in root.iterfind('.//w:pPr', NS):
            names = [etree.QName(c).localname for c in ppr]
            assert names == sorted(names, key=order_ppr.index), names
