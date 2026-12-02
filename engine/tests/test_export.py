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
