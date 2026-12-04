"""Compile mapping.yaml to an XSLT 1.0 stylesheet for Workday Document Transformation (or any XSLT engine).
Input: the custom report's RaaS XML (wd:Report_Data/wd:Report_Entry). Output: the supplier's csv/fixed file.
XSLT 1.0 on purpose: libxslt can test it here, and Workday's Saxon runs 1.0 stylesheets unchanged."""
from html import escape
from .transforms import date_parts, UP, LO, ACCENTED, PLAIN
from .runtime import layout, record_rows


def lit(s):
    s = str(s)
    if "'" not in s:
        return f"'{s}'"
    if '"' not in s:
        return f'"{s}"'
    return 'concat(' + ", \"'\", ".join(f"'{p}'" for p in s.split("'")) + ')'


def a(x):  # attribute-safe; attributes are double-quoted, so apostrophes can stay readable
    return escape(x, quote=False).replace('"', '&quot;')


def ops_xml(row, ind):
    s, out = row['source'], []
    if s['kind'] == 'workday':
        al = f"wd:{row['alias']}"
        out.append(f'<xsl:variable name="v0" select="{a(f"string(({al}/@wd:Descriptor | {al}[not(@wd:Descriptor)])[1])")}"/>')
    elif s['kind'] == 'parameter':
        out.append(f'<xsl:variable name="v0" select="string($p_{s["name"]})"/>')
    elif s['kind'] == 'aggregate' and s['fn'] == 'count':
        out.append('<xsl:variable name="v0" select="string(count(/wd:Report_Data/wd:Report_Entry))"/>')
    elif s['kind'] == 'aggregate' and s['fn'] == 'sum':
        out.append(f'<xsl:variable name="v0"><xsl:call-template name="sum_{s["of"]}">'
                   f'<xsl:with-param name="nodes" select="/wd:Report_Data/wd:Report_Entry"/></xsl:call-template></xsl:variable>')
    elif s['kind'] == 'constant':
        out.append(f'<xsl:variable name="v0" select="{a(lit(s.get("value", "")))}"/>')
    else:
        out.append('<xsl:variable name="v0" select="\'\'"/>')
    for i, o in enumerate(row['transform'], 1):
        p, op, n = f'$v{i-1}', o['op'], f'v{i}'
        if op == 'trim':
            out.append(f'<xsl:variable name="{n}" select="normalize-space({p})"/>')
        elif op in ('upper', 'lower'):
            f, t = (LO, UP) if op == 'upper' else (UP, LO)
            out.append(f'<xsl:variable name="{n}" select="translate({p}, \'{f}\', \'{t}\')"/>')
        elif op == 'unaccent':
            out.append(f'<xsl:variable name="{n}" select="{a(f"translate({p}, {lit(ACCENTED)}, {lit(PLAIN)})")}"/>')
        elif op == 'remove_chars':
            out.append(f'<xsl:variable name="{n}" select="{a(f"translate({p}, {lit(o["chars"])}, {lit("")})")}"/>')
        elif op == 'truncate':
            out.append(f'<xsl:variable name="{n}" select="substring({p}, 1, {int(o["len"])})"/>')
        elif op == 'default':
            out.append(f'<xsl:variable name="{n}"><xsl:choose><xsl:when test="string({p}) = \'\'">'
                       f'<xsl:value-of select="{a(lit(o["value"]))}"/></xsl:when>'
                       f'<xsl:otherwise><xsl:value-of select="{p}"/></xsl:otherwise></xsl:choose></xsl:variable>')
        elif op == 'map':
            whens = ''.join(f'<xsl:when test="{a(f"string({p}) = {lit(k)}")}"><xsl:value-of select="{a(lit(v))}"/></xsl:when>'
                            for k, v in o['values'].items())
            other = f'<xsl:value-of select="{a(lit(o["else"]))}"/>' if 'else' in o else f'<xsl:value-of select="{p}"/>'
            out.append(f'<xsl:variable name="{n}"><xsl:choose>{whens}<xsl:otherwise>{other}</xsl:otherwise></xsl:choose></xsl:variable>')
        elif op == 'date':
            pos = {'YYYY': (1, 4), 'CCYY': (1, 4), 'YY': (3, 2), 'MM': (6, 2), 'DD': (9, 2)}
            parts = [f'substring({p}, {pos[t][0]}, {pos[t][1]})' if t in pos else lit(t) for t in date_parts(o['to'])]
            expr = parts[0] if len(parts) == 1 else f"concat({', '.join(parts)})"
            out.append(f'<xsl:variable name="{n}"><xsl:if test="string({p}) != \'\'"><xsl:value-of select="{a(expr)}"/></xsl:if></xsl:variable>')
        elif op == 'number':
            # INT-027: same rule as transforms.number, on the decimal text (no doubles until the integer is exact)
            dd = int(o['decimals'])
            z = '0' * 16
            s_ = f'normalize-space({p})'
            t_ = f"concat(substring({s_}, 2, string-length({s_}) * number(starts-with({s_}, '+'))), substring({s_}, 1, string-length({s_}) * number(not(starts-with({s_}, '+')))))"
            T = f'$t{i}'
            # significant whole digits: leading zeros do not count (libxml2's string() of a big number uses an exponent)
            valid = (f"string-length(translate({T}, '0123456789', '')) < string-length({T}) and contains('|.|-|-.||', concat('|', translate({T}, '0123456789', ''), '|')) "
                     f"and (starts-with({T}, '-') or not(contains({T}, '-'))) and not(starts-with({s_}, '+-')) "
                     f"and (string-length(substring-before(concat($a{i}, '.'), '.')) - string-length(substring-before(substring-before(concat($a{i}, '.'), '.'), substring(translate(substring-before(concat($a{i}, '.'), '.'), '0', ''), 1, 1)))) * number(translate(substring-before(concat($a{i}, '.'), '.'), '0', '') != '') + {dd} <= 15")
            body = [f'<xsl:variable name="t{i}" select="{a(t_)}"/>',
                    f'<xsl:variable name="g{i}" select="starts-with({T}, \'-\')"/>',
                    f'<xsl:variable name="a{i}" select="substring({T}, 1 + number($g{i}))"/>',
                    f'<xsl:if test="{a(valid)}">',
                    f'<xsl:variable name="f{i}" select="substring-after($a{i}, \'.\')"/>',
                    f'<xsl:variable name="n{i}" select="{a(f"number(concat(0, substring-before(concat($a{i}, {lit(chr(46))}), {lit(chr(46))}), substring(concat($f{i}, {lit(z)}), 1, {dd}))) + number(number(substring(concat($f{i}, {lit(z)}), {dd + 1}, 1)) >= 5)")}"/>',
                    f'<xsl:variable name="d{i}" select="format-number($n{i}, \'0\')"/>',
                    f'<xsl:variable name="q{i}" select="{a(f"concat(substring({lit(z)}, 1, {dd + 1} - string-length($d{i})), $d{i})")}"/>',
                    f'<xsl:value-of select="{a(f"concat(substring({lit(chr(45))}, 1, number($g{i} and $n{i} != 0)), substring($q{i}, 1, string-length($q{i}) - {dd}))")}"/>']
            if dd:
                body.append(f'<xsl:value-of select="{a(f"concat({lit(chr(46))}, substring($q{i}, string-length($q{i}) - {dd - 1}))")}"/>')
            body.append('</xsl:if>')
            out.append(f'<xsl:variable name="{n}">' + ''.join(body) + '</xsl:variable>')
        else:
            raise ValueError(op)
    last = f'$v{len(row["transform"])}'
    return ind + f'\n{ind}'.join(out), last


def record_xml(rec, rows, fields, t, d, ind):
    """One output line for one record (header, detail or trailer): every field, then the line ending."""
    L = []
    for i, r in enumerate(rows):
        body, last = ops_xml(r, ind + '    ')
        L.append(f'{ind}<!-- {r["seq"]} {r["name"]} <- {r["source"].get("raas_field") or r["source"]["kind"]} -->')
        if t == 'csv':
            L.append(f'{ind}<xsl:call-template name="cell"><xsl:with-param name="v">\n{body}\n{ind}    <xsl:value-of select="{last}"/>\n{ind}  </xsl:with-param></xsl:call-template>')
            if i < len(rows) - 1:
                L.append(f'{ind}<xsl:value-of select="{a(lit(d))}"/>')
        else:
            f = fields[(rec['id'], r['field_id'])]
            n = f['position']['length']
            tpl = 'padzero' if f.get('pad') == 'zero' else 'padright'
            L.append(f'{ind}<xsl:call-template name="{tpl}"><xsl:with-param name="n" select="{n}"/><xsl:with-param name="v">\n{body}\n{ind}    <xsl:value-of select="{last}"/>\n{ind}  </xsl:with-param></xsl:call-template>')
    L.append(f'{ind}<xsl:value-of select="$NL"/>')
    return L


def sum_template(row):
    """Control total over the detail rows (INT-004): each row's value is computed with the detail field's own
    transform, as written to the file; blanks and non-numbers are skipped, exactly like runtime.aggregates.
    Divide and conquer, so recursion depth is log2(rows) and large files stay far below libxslt's depth limit."""
    name, (body, last) = f"sum_{row['field_id']}", ops_xml(row, '          ')
    return [f'  <xsl:template name="{name}"><xsl:param name="nodes"/>',
            '    <xsl:variable name="n" select="count($nodes)"/>',
            '    <xsl:choose>',
            '      <xsl:when test="$n = 0">0</xsl:when>',
            '      <xsl:when test="$n = 1">',
            '        <xsl:variable name="one"><xsl:for-each select="$nodes">', body,
            f'          <xsl:value-of select="{last}"/>', '        </xsl:for-each></xsl:variable>',
            "        <xsl:choose><xsl:when test=\"string(number($one)) = 'NaN'\">0</xsl:when>"
            '<xsl:otherwise><xsl:value-of select="number($one)"/></xsl:otherwise></xsl:choose>',
            '      </xsl:when>',
            '      <xsl:otherwise>',
            '        <xsl:variable name="h" select="floor($n div 2)"/>',
            f'        <xsl:variable name="a"><xsl:call-template name="{name}"><xsl:with-param name="nodes" select="$nodes[position() &lt;= $h]"/></xsl:call-template></xsl:variable>',
            f'        <xsl:variable name="b"><xsl:call-template name="{name}"><xsl:with-param name="nodes" select="$nodes[position() &gt; $h]"/></xsl:call-template></xsl:variable>',
            '        <xsl:value-of select="number($a) + number($b)"/>',
            '      </xsl:otherwise>',
            '    </xsl:choose>',
            '  </xsl:template>']


def compile_xslt(spec, mapping, report_name):
    fmt = spec['format']
    t = fmt['type']
    if t not in ('csv', 'fixed'):
        return None  # json / xml specs run on the generic runtime instead
    heads, det, tails = layout(spec)
    rows = record_rows(mapping, det['id'])
    fields = {(rec['id'], f['id']): f for rec in spec['records'] for f in rec['fields']}
    nl = '&#13;&#10;' if fmt.get('line_ending', 'crlf') == 'crlf' else '&#10;'
    d, q = fmt.get('delimiter', ','), fmt.get('quote', '"')
    params = sorted({r['source']['name'] for r in mapping['fields'] if r['source']['kind'] == 'parameter'})
    L = ['<?xml version="1.0" encoding="UTF-8"?>',
         f'<!-- Generated by the spec-to-integration engine from {spec["spec_id"]}. Do not hand-edit: change mapping/decisions and regenerate. -->',
         f'<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform" xmlns:wd="urn:com.workday.report/{report_name}">',
         '  <xsl:output method="text" encoding="UTF-8"/>']
    L += [f'  <xsl:param name="p_{p}" select="\'\'"/>' for p in params]
    L += [f'  <xsl:variable name="NL" select="\'{nl}\'"/>', '  <xsl:template match="/">']
    if t == 'csv' and fmt.get('header_row'):
        hdr = d.join(r['name'] for r in rows)
        L.append(f'    <xsl:value-of select="{a(lit(hdr))}"/><xsl:value-of select="$NL"/>')
    for h in heads:
        L += [f'    <!-- header record {h["id"]} -->'] + record_xml(h, record_rows(mapping, h['id']), fields, t, d, '    ')
    L.append('    <xsl:for-each select="wd:Report_Data/wd:Report_Entry">')
    L += record_xml(det, rows, fields, t, d, '      ')
    L.append('    </xsl:for-each>')
    for tr in tails:
        L += [f'    <!-- trailer record {tr["id"]} -->'] + record_xml(tr, record_rows(mapping, tr['id']), fields, t, d, '    ')
    L.append('  </xsl:template>')
    drows = {r['field_id']: r for r in rows}
    for of in sorted({r['source']['of'] for r in mapping['fields'] if r['source']['kind'] == 'aggregate' and r['source']['fn'] == 'sum'}):
        L += sum_template(drows[of])
    # csv quoting identical to runtime.csv_cell: quote when the value holds delimiter, quote, CR or LF; double inner quotes
    L += [f'''  <xsl:template name="cell"><xsl:param name="v"/>
    <xsl:choose>
      <xsl:when test="{a(f"contains($v, {lit(d)}) or contains($v, {lit(q)}) or contains($v, '&#13;') or contains($v, '&#10;')")}">
        <xsl:value-of select="{a(lit(q))}"/><xsl:call-template name="dq"><xsl:with-param name="s" select="string($v)"/></xsl:call-template><xsl:value-of select="{a(lit(q))}"/>
      </xsl:when>
      <xsl:otherwise><xsl:value-of select="$v"/></xsl:otherwise>
    </xsl:choose>
  </xsl:template>
  <xsl:template name="dq"><xsl:param name="s"/>
    <xsl:choose>
      <xsl:when test="{a(f"contains($s, {lit(q)})")}"><xsl:value-of select="{a(f"substring-before($s, {lit(q)})")}"/><xsl:value-of select="{a(lit(q + q))}"/>
        <xsl:call-template name="dq"><xsl:with-param name="s" select="{a(f"substring-after($s, {lit(q)})")}"/></xsl:call-template></xsl:when>
      <xsl:otherwise><xsl:value-of select="$s"/></xsl:otherwise>
    </xsl:choose>
  </xsl:template>
  <xsl:template name="padright"><xsl:param name="v"/><xsl:param name="n"/>
    <xsl:value-of select="substring(concat($v, '{' ' * 200}'), 1, $n)"/>
  </xsl:template>
  <xsl:template name="padzero"><xsl:param name="v"/><xsl:param name="n"/>
    <xsl:value-of select="substring(concat('{'0' * 200}', $v), string-length($v) + 201 - $n)"/>
  </xsl:template>''']
    L.append('</xsl:stylesheet>')
    return '\n'.join(L) + '\n'
