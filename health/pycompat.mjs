// Python semantics that health/runner.py and backlog/health/score.py rely on, for their JS twins.
// Python equality and membership, float()/int()/str() conversions, round() and '{:.0%}' (half-even on the
// exact binary value), sum() of floats (Neumaier compensated, Python 3.12+), date.fromisoformat (3.11+).
// Errors carry Python's exception class name in .name, because a check's error detail is that name.
// Limits: JSON 2.0 and 2 are the same JS number, so str()/repr() of an integral float and of integers
// above 2**53 can differ from Python; ids in packs and fixtures are strings, so this does not arise there.

export function pyErr(name, msg) { const e = new Error(msg); e.name = name; return e; }

const isNum = (x) => typeof x === 'number' || typeof x === 'boolean';
const isDict = (x) => x !== null && typeof x === 'object' && !Array.isArray(x);

export function pyEq(a, b) {
  if (a === null || b === null || a === undefined || b === undefined) return (a ?? null) === (b ?? null);
  if (isNum(a) && isNum(b)) return Number(a) === Number(b);
  if (typeof a === 'string' || typeof b === 'string') return a === b;
  if (Array.isArray(a) || Array.isArray(b)) return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((x, i) => pyEq(x, b[i]));
  if (isDict(a) && isDict(b)) {
    const ka = Object.keys(a), kb = Object.keys(b);
    return ka.length === kb.length && ka.every((k) => Object.hasOwn(b, k) && pyEq(a[k], b[k]));
  }
  return false;
}

// `v in want`
export function pyIn(v, want) {
  if (Array.isArray(want)) return want.some((x) => pyEq(v, x));
  if (typeof want === 'string') {
    if (typeof v !== 'string') throw pyErr('TypeError', "'in <string>' requires string as left operand");
    return want.includes(v);
  }
  if (isDict(want)) {
    if (Array.isArray(v) || isDict(v)) throw pyErr('TypeError', 'unhashable type');
    return typeof v === 'string' && Object.hasOwn(want, v);
  }
  throw pyErr('TypeError', 'argument is not iterable');
}

export function pyTruthy(v) {
  if (v === null || v === undefined || v === false || v === 0 || v === '') return false;
  if (Array.isArray(v)) return v.length > 0;
  if (isDict(v)) return Object.keys(v).length > 0;
  return true;
}

const FLOAT_RE = /^[+-]?(?:(?:\d(?:_?\d)*(?:\.(?:\d(?:_?\d)*)?)?|\.\d(?:_?\d)*)(?:[eE][+-]?\d(?:_?\d)*)?|inf|infinity|nan)$/i;
const PY_WS = /^[\s\u001c-\u001f\u0085]+|[\s\u001c-\u001f\u0085]+$/g;
export function pyFloat(v) {
  if (typeof v === 'number') return v;
  if (typeof v === 'boolean') return Number(v);
  if (typeof v === 'string') {
    const s = v.replace(PY_WS, '');
    if (!FLOAT_RE.test(s)) throw pyErr('ValueError', `could not convert string to float: '${v}'`);
    const t = s.replace(/_/g, '').toLowerCase();
    if (/inf/.test(t)) return t.startsWith('-') ? -Infinity : Infinity;
    if (/nan/.test(t)) return NaN;
    return Number(t);
  }
  throw pyErr('TypeError', 'float() argument must be a string or a real number');
}

export function pyInt(v) {
  if (typeof v === 'boolean') return Number(v);
  if (typeof v === 'number') {
    if (Number.isNaN(v)) throw pyErr('ValueError', 'cannot convert float NaN to integer');
    if (!Number.isFinite(v)) throw pyErr('OverflowError', 'cannot convert float infinity to integer');
    return Math.trunc(v) + 0;
  }
  if (typeof v === 'string') {
    const s = v.replace(PY_WS, '');
    if (!/^[+-]?\d(?:_?\d)*$/.test(s)) throw pyErr('ValueError', `invalid literal for int() with base 10: '${v}'`);
    return Number(s.replace(/_/g, ''));
  }
  throw pyErr('TypeError', 'int() argument must be a string or a real number');
}

function floatRepr(x) {
  if (Number.isNaN(x)) return 'nan';
  if (!Number.isFinite(x)) return x > 0 ? 'inf' : '-inf';
  if (x === 0) return Object.is(x, -0) ? '-0.0' : '0.0';
  const [mant, ex] = x.toExponential().split('e');
  const exp = Number(ex), neg = mant.startsWith('-'), digits = mant.replace(/^-/, '').replace('.', '');
  let out;
  if (exp >= -5 && exp < 16) {
    if (exp < 0) out = '0.' + '0'.repeat(-exp - 1) + digits;
    else if (digits.length > exp + 1) out = digits.slice(0, exp + 1) + '.' + digits.slice(exp + 1);
    else out = digits + '0'.repeat(exp + 1 - digits.length) + '.0';
  } else out = digits[0] + (digits.length > 1 ? '.' + digits.slice(1) : '') + 'e' + (exp < 0 ? '-' : '+') + String(Math.abs(exp)).padStart(2, '0');
  return (neg ? '-' : '') + out;
}
function strRepr(s) {
  const q = s.includes("'") && !s.includes('"') ? '"' : "'";
  return q + s.replace(/\\/g, '\\\\').replace(q === "'" ? /'/g : /"/g, '\\' + q).replace(/\n/g, '\\n').replace(/\r/g, '\\r').replace(/\t/g, '\\t') + q;
}
export function pyRepr(v) {
  if (typeof v === 'string') return strRepr(v);
  if (Array.isArray(v)) return '[' + v.map(pyRepr).join(', ') + ']';
  if (isDict(v)) return '{' + Object.entries(v).map(([k, x]) => strRepr(k) + ': ' + pyRepr(x)).join(', ') + '}';
  return pyStr(v);
}
export function pyStr(v) {
  if (v === null || v === undefined) return 'None';
  if (v === true) return 'True';
  if (v === false) return 'False';
  if (typeof v === 'string') return v;
  if (typeof v === 'number') return Number.isInteger(v) && Math.abs(v) < 2 ** 53 ? String(v) : floatRepr(v);
  return pyRepr(v);
}

// exact value of a finite double as digits / 10**scale
function exactParts(x) {
  const dv = new DataView(new ArrayBuffer(8)); dv.setFloat64(0, x);
  const hi = dv.getUint32(0), lo = dv.getUint32(4);
  const e = (hi >>> 20) & 0x7ff;
  let m = (BigInt(hi & 0xfffff) << 32n) | BigInt(lo), exp;
  if (e === 0) exp = -1074; else { m |= 1n << 52n; exp = e - 1075; }
  if (exp >= 0) return { neg: hi >>> 31 === 1, digits: m << BigInt(exp), scale: 0 };
  return { neg: hi >>> 31 === 1, digits: m * 5n ** BigInt(-exp), scale: -exp };
}
// x rounded to nd decimals, half-even on the exact binary value, as a fixed-point string (Python's '%.{nd}f')
export function pyFixed(x, nd) {
  if (!Number.isFinite(x)) return floatRepr(x);
  const { neg, digits, scale } = exactParts(x);
  let q;
  if (scale <= nd) q = digits * 10n ** BigInt(nd - scale);
  else {
    const div = 10n ** BigInt(scale - nd), r = digits % div;
    q = digits / div;
    if (2n * r > div || (2n * r === div && q % 2n === 1n)) q += 1n;
  }
  let s = q.toString();
  if (nd > 0) { s = s.padStart(nd + 1, '0'); s = s.slice(0, -nd) + '.' + s.slice(-nd); }
  return (neg ? '-' : '') + s;
}
// round(x, nd); round(x) with nd omitted returns an int (no negative zero)
export function pyRound(x, nd) {
  if (typeof x === 'boolean') x = Number(x);
  if (nd === undefined) return Number(pyFixed(x, 0)) + 0;
  if (Number.isInteger(x) && Math.abs(x) < 2 ** 53) return x;
  return Number(pyFixed(x, nd));
}
export const pyPercent0 = (x) => pyFixed(x * 100, 0) + '%';

// sum(): ints add plainly; once the running total is a float, floats are added with Neumaier compensation
export function pySum(xs) {
  let f = 0, c = 0;
  for (const x of xs) {
    const t = f + x;
    if (Math.abs(f) >= Math.abs(x)) c += (f - t) + x; else c += (x - t) + f;
    f = t;
  }
  if (c && Number.isFinite(c)) f += c;
  return f;
}

// ---------------------------------------------------------------- dates (proleptic Gregorian ordinals, as datetime.date)
const isLeap = (y) => y % 4 === 0 && (y % 100 !== 0 || y % 400 === 0);
const DIM = [0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
const daysBeforeYear = (y) => { const z = y - 1; return z * 365 + Math.floor(z / 4) - Math.floor(z / 100) + Math.floor(z / 400); };
function ymdToOrd(y, m, d) {
  let n = daysBeforeYear(y) + d;
  for (let i = 1; i < m; i++) n += DIM[i] + (i === 2 && isLeap(y) ? 1 : 0);
  return n;
}
function ordToYear(n) { let y = Math.floor((n - 1) / 365.2425) + 1; while (daysBeforeYear(y + 1) < n) y++; while (daysBeforeYear(y) >= n) y--; return y; }
function checkDate(y, m, d) {
  if (y < 1 || y > 9999) throw pyErr('ValueError', `year ${y} is out of range`);
  if (m < 1 || m > 12) throw pyErr('ValueError', 'month must be in 1..12');
  if (d < 1 || d > DIM[m] + (m === 2 && isLeap(y) ? 1 : 0)) throw pyErr('ValueError', 'day is out of range for month');
  return ymdToOrd(y, m, d);
}
// datetime.date.fromisoformat(s) as a day ordinal (CPython 3.13 C parser: length 7, 8 or 10 in UTF-8 bytes)
export function isoDateOrdinal(s) {
  const b = Buffer.from(String(s), 'utf8'), len = b.length;
  const bad = () => pyErr('ValueError', `Invalid isoformat string: '${s}'`);
  if (![7, 8, 10].includes(len)) throw bad();
  let p = 0;
  const digits = (n) => { let v = 0; for (let i = 0; i < n; i++) { const c = b[p + i]; if (c === undefined || c < 48 || c > 57) return null; v = v * 10 + c - 48; } p += n; return v; };
  const year = digits(4); if (year === null) throw bad();
  const sep = b[p] === 45; if (sep) p++;
  if (b[p] === 87) { // 'W'
    p++;
    const week = digits(2); if (week === null) throw bad();
    let day = 1;
    if (p < len) { if (sep && b[p++] !== 45) throw bad(); day = digits(1); if (day === null) throw bad(); }
    if (week <= 0 || week >= 53) {
      const first = year >= 1 ? (ymdToOrd(year, 1, 1) + 6) % 7 : -1;
      if (!(week === 53 && (first === 3 || (first === 2 && isLeap(year))))) throw bad();
    }
    if (day <= 0 || day >= 8) throw bad();
    if (year < 1) throw pyErr('ValueError', `year ${year} is out of range`);
    const jan4 = ymdToOrd(year, 1, 4), monday1 = jan4 - ((jan4 + 6) % 7);
    const ord = monday1 + (week - 1) * 7 + day - 1;
    const y = ordToYear(ord);
    if (y < 1 || y > 9999) throw pyErr('ValueError', `year ${y} is out of range`);
    return ord;
  }
  const month = digits(2); if (month === null) throw bad();
  if (sep && b[p++] !== 45) throw bad();
  const day = digits(2); if (day === null) throw bad();
  return checkDate(year, month, day);
}

// date.fromordinal(n).isoformat(); OverflowError outside year 1..9999, as datetime arithmetic raises
export function isoFromOrdinal(n) {
  if (!Number.isFinite(n) || n < 1 || n > 3652059) throw pyErr('OverflowError', 'date value out of range');
  const y = ordToYear(n);
  let d = n - daysBeforeYear(y), m = 1;
  for (;;) { const dim = DIM[m] + (m === 2 && isLeap(y) ? 1 : 0); if (d <= dim) break; d -= dim; m++; }
  return `${String(y).padStart(4, '0')}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
}
// int() of a run of Unicode decimal digits (re's \d is Unicode-aware in Python)
export function unicodeDigitsInt(s) {
  let v = 0;
  for (const ch of s) {
    let cp = ch.codePointAt(0), start = cp;
    while (start > 0 && /\p{Nd}/u.test(String.fromCodePoint(start - 1)) && cp - start < 60) start--;
    v = v * 10 + ((cp - start) % 10);
  }
  return v;
}
