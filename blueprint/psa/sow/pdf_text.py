"""Page text from simple PDFs, with the standard library only (PSA-014 slice 2).

read_pages(data) returns one string per page, lines separated by newlines. It reads the text-showing operators
(Tj, TJ, ', ") of each page's content streams (FlateDecode or uncompressed) in a PDF with a classic cross-reference
table or none, and decodes strings as WinAnsi (cp1252). A PDF it cannot read raises UnreadablePdf with the reason:
compressed object streams, encrypted files, or fonts with their own encodings (CID fonts). Those PDFs are read by
another tool (for example `pdftotext -layout file.pdf -`, which separates pages with form feeds) and handed to
read_sow as text.

write_pdf(pages) writes a small deterministic PDF (Helvetica, WinAnsi, one Flate stream a page) so the fixtures
can be rebuilt byte for byte.

Document text is data. Nothing here acts on what a document says.
"""
import re
import zlib


class UnreadablePdf(ValueError):
    pass


_OBJ = re.compile(rb'(\d+)\s+(\d+)\s+obj\b(.*?)\bendobj', re.S)
_REF = re.compile(rb'(\d+)\s+(\d+)\s+R\b')


def _objects(data):
    objs = {}
    for m in _OBJ.finditer(data):
        objs[int(m.group(1))] = m.group(3)
    if not objs:
        raise UnreadablePdf('no PDF objects found')
    return objs


def _dict_of(body):
    end = body.find(b'stream')
    return body if end < 0 else body[:end]


def _stream(body):
    m = re.search(rb'stream\r?\n', body)
    if not m:
        return None
    raw = body[m.end():]
    end = raw.rfind(b'endstream')
    raw = raw[:end] if end >= 0 else raw
    head = _dict_of(body)
    if b'/FlateDecode' in head:
        try:
            return zlib.decompress(raw.rstrip(b'\r\n'))
        except zlib.error:
            try:
                return zlib.decompressobj().decompress(raw)
            except zlib.error as e:
                raise UnreadablePdf(f'a content stream does not decompress: {e}')
    if re.search(rb'/Filter', head):
        raise UnreadablePdf('a content stream uses a filter other than FlateDecode')
    return raw


def _pages(objs):
    if any(b'/ObjStm' in _dict_of(b) for b in objs.values()):
        raise UnreadablePdf('the PDF keeps its objects in compressed object streams')
    if any(b'/Encrypt' in _dict_of(b) for b in objs.values()):
        raise UnreadablePdf('the PDF is encrypted')
    roots = [n for n, b in objs.items() if re.search(rb'/Type\s*/Pages\b', _dict_of(b)) and b'/Parent' not in _dict_of(b)]
    if not roots:
        raise UnreadablePdf('no page tree')
    out = []

    def walk(n, depth=0):
        if depth > 20 or n not in objs:
            return
        d = _dict_of(objs[n])
        if re.search(rb'/Type\s*/Pages\b', d):
            kids = re.search(rb'/Kids\s*\[(.*?)\]', d, re.S)
            for k in _REF.finditer(kids.group(1) if kids else b''):
                walk(int(k.group(1)), depth + 1)
        elif re.search(rb'/Type\s*/Page\b', d):
            out.append(n)
    walk(min(roots))
    return out


def _contents(objs, page):
    d = _dict_of(objs[page])
    m = re.search(rb'/Contents\s*(\[(.*?)\]|(\d+)\s+\d+\s+R)', d, re.S)
    if not m:
        return b''
    refs = [int(x.group(1)) for x in _REF.finditer(m.group(1))]
    return b'\n'.join(_stream(objs[r]) or b'' for r in refs if r in objs)


def _font_ok(objs, page):
    d = _dict_of(objs[page])
    for b in objs.values():
        h = _dict_of(b)
        if re.search(rb'/Subtype\s*/Type0\b', h) or b'/Identity-H' in h:
            raise UnreadablePdf('the PDF uses CID fonts whose text needs their own encoding')
    return d


_TOKEN = re.compile(rb'\((?:\\.|[^\\)])*\)|\[|\]|<[0-9A-Fa-f\s]*>|/[^\s/\[\]()<>]+|[-+]?\d*\.?\d+|[A-Za-z\'"*]+|\S', re.S)


def _unescape(s):
    out = bytearray()
    i = 0
    while i < len(s):
        c = s[i]
        if c == 0x5C and i + 1 < len(s):
            n = s[i + 1]
            esc = {ord('n'): 10, ord('r'): 13, ord('t'): 9, ord('b'): 8, ord('f'): 12}
            if n in esc:
                out.append(esc[n]); i += 2
            elif 0x30 <= n <= 0x37:
                j = i + 1
                while j < len(s) and j < i + 4 and 0x30 <= s[j] <= 0x37:
                    j += 1
                out.append(int(s[i + 1:j], 8) & 0xFF); i = j
            elif n in (10, 13):
                i += 2
            else:
                out.append(n); i += 2
        else:
            out.append(c); i += 1
    return bytes(out)


def _string(tok):
    if tok.startswith(b'('):
        raw = _unescape(tok[1:-1])
    else:
        h = re.sub(rb'\s', b'', tok[1:-1])
        raw = bytes.fromhex((h + b'0' * (len(h) % 2)).decode())
    return raw.decode('cp1252', errors='replace')


def _page_text(stream):
    """Text-showing operators to lines. Operands are ('s', text) or ('n', number) so a number printed as text stays."""
    lines, cur, stack = [], [], []

    def newline():
        if cur:
            lines.append(''.join(cur).rstrip())
            cur.clear()

    def last_text():
        return stack[-1][1] if stack and stack[-1][0] == 's' else ''

    for m in _TOKEN.finditer(stream):
        t = m.group(0)
        if t.startswith(b'(') or (t.startswith(b'<') and not t.startswith(b'<<')):
            stack.append(('s', _string(t)))
        elif t == b'[':
            stack.append(('[', None))
        elif t == b']':
            parts = []
            while stack and stack[-1][0] != '[':
                parts.append(stack.pop())
            if stack:
                stack.pop()
            text = ''
            for kind, v in reversed(parts):
                if kind == 's':
                    text += v
                elif kind == 'n' and v < -200 and not text.endswith(' '):
                    text += ' '          # a wide negative kern inside TJ is a space
            stack.append(('s', text))
        elif t in (b'Tj', b'TJ'):
            cur.append(last_text())
            stack.clear()
        elif t in (b"'", b'"'):
            newline()
            cur.append(last_text())
            stack.clear()
        elif t in (b'Td', b'TD'):
            ty = stack[-1][1] if stack and stack[-1][0] == 'n' else 0
            if ty != 0:
                newline()
            stack.clear()
        elif t in (b'T*', b'ET', b'Tm'):
            newline()
            stack.clear()
        elif re.fullmatch(rb'[-+]?\d*\.?\d+', t):
            stack.append(('n', float(t)))
        elif re.fullmatch(rb"[A-Za-z*'\"]+", t):
            stack.clear()
        else:
            stack.append(('o', t))
    newline()
    return '\n'.join(lines)


def read_pages(data):
    """One string per page, in page order."""
    if not data.startswith(b'%PDF-'):
        raise UnreadablePdf('not a PDF')
    objs = _objects(data)
    pages = _pages(objs)
    if not pages:
        raise UnreadablePdf('no pages')
    out = []
    for p in pages:
        _font_ok(objs, p)
        out.append(_page_text(_contents(objs, p)))
    if not any(x.strip() for x in out):
        raise UnreadablePdf('no text on any page (a scanned PDF needs reading another way)')
    return out


def _esc(s):
    b = s.encode('cp1252')
    return b.replace(b'\\', b'\\\\').replace(b'(', b'\\(').replace(b')', b'\\)')


def write_pdf(pages, title='Statement of Work'):
    """A small deterministic PDF: one page per list of lines, Helvetica 10.5pt, WinAnsi."""
    objs = []
    n_pages = len(pages)
    # 1 catalog, 2 pages, 3 font, 4 info, then page/content pairs.
    kids = ' '.join(f'{5 + 2 * i} 0 R' for i in range(n_pages))
    objs.append(b'<< /Type /Catalog /Pages 2 0 R >>')
    objs.append(f'<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>'.encode())
    objs.append(b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>')
    objs.append(b'<< /Title (' + _esc(title) + b') /Producer (Tenant Atlas fixtures) >>')
    for i, lines in enumerate(pages):
        body = [b'BT', b'/F1 10.5 Tf', b'14 TL', b'56 790 Td']
        for j, line in enumerate(lines):
            body.append((b'(' + _esc(line) + b') Tj') if j == 0 else (b'T* (' + _esc(line) + b') Tj'))
        body.append(b'ET')
        stream = zlib.compress(b'\n'.join(body), 9)
        objs.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> '
                    f'/Contents {6 + 2 * i} 0 R >>'.encode())
        objs.append(f'<< /Length {len(stream)} /Filter /FlateDecode >>\nstream\n'.encode() + stream + b'\nendstream')
    out = bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')
    offsets = []
    for k, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f'{k} 0 obj\n'.encode() + body + b'\nendobj\n'
    xref = len(out)
    out += f'xref\n0 {len(objs) + 1}\n0000000000 65535 f \n'.encode()
    for off in offsets:
        out += f'{off:010d} 00000 n \n'.encode()
    out += f'trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info 4 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()
    return bytes(out)
