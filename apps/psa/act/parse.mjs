// PSA-002: turn one sentence of time into entries, with no model. "4h on Acme discovery yesterday, 2h internal
// training" becomes two pieces, each with hours, a date and the words that name the work. Matching those words to
// the worker's own assignments happens in resolve.mjs, against the database.
//
// Dates are relative to `asOf` (YYYY-MM-DD). A piece with no date takes the date of the nearest piece that has one
// (the one before it, else the one after it), else asOf. Hours accept 4h, 4 hrs, 4.5 hours, 1h30, 90 minutes,
// 30m, "an hour", "half a day" and "a full day" (the worker's scheduled day).

const WEEKDAYS = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday'];
const WEEKDAY_SHORT = { sun: 0, mon: 1, tue: 2, tues: 2, wed: 3, thu: 4, thur: 4, thurs: 4, fri: 5, sat: 6 };
const MONTHS = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, sept: 9, oct: 10, nov: 11, dec: 12 };
const MONTH_WORD = '(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)';

/** Words that never name a project or task. */
export const STOPWORDS = new Set(['on', 'for', 'in', 'at', 'of', 'the', 'to', 'and', 'with', 'i', 'a', 'an', 'my', 'me', 'did',
  'doing', 'done', 'worked', 'working', 'work', 'spent', 'spend', 'logged', 'log', 'please', 'some', 'was', 'were', 'it', 'this',
  'that', 'about', 'around', 'approx', 'roughly', 'just', 'also', 'then', 'plus', 'time', 'hours', 'hour', 'hrs', 'hr', 'h',
  'minutes', 'mins', 'min', 'day', 'days', 'morning', 'afternoon', 'project', 'task', 'stuff', 'bit', 'all', 'today',
  'yesterday', 'last', 'week', 'this', 'on', 'before']);

const iso = (d) => d.toISOString().slice(0, 10);
const addDays = (s, n) => { const d = new Date(`${s}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return iso(d); };
const weekday = (s) => new Date(`${s}T00:00:00Z`).getUTCDay();

/** The Monday of the week that holds date s. */
export const mondayOf = (s) => addDays(s, -((weekday(s) + 6) % 7));

function parseHours(text, scheduledDay) {
  let m;
  const t = text;
  if ((m = t.match(/\b(\d+(?:\.\d+)?)\s*h(?:ours?|rs?)?\s*(?:and\s*)?(\d{1,2})\s*m(?:in(?:ute)?s?)?\b/))) return { hours: Number(m[1]) + Number(m[2]) / 60, match: m[0] };
  if ((m = t.match(/\b(\d+)h(\d{2})\b/))) return { hours: Number(m[1]) + Number(m[2]) / 60, match: m[0] };      // 1h30, no space
  if ((m = t.match(/\b(\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hour|hours)\b/))) return { hours: Number(m[1]), match: m[0] };
  if ((m = t.match(/\b(\d+)\s*(?:m|min|mins|minute|minutes)\b/))) return { hours: Number(m[1]) / 60, match: m[0] };
  if ((m = t.match(/\bhalf\s+an?\s+hour\b/))) return { hours: 0.5, match: m[0] };           // before "an hour", which it contains
  if ((m = t.match(/\b(?:an|one)\s+hour\b/))) return { hours: 1, match: m[0] };
  if ((m = t.match(/\bhalf\s+(?:a\s+)?day\b/))) return { hours: scheduledDay / 2, match: m[0] };
  if ((m = t.match(/\b(?:a\s+)?(?:full|whole)\s+day\b|\ball\s+day\b/))) return { hours: scheduledDay, match: m[0] };
  return null;
}

/** A real calendar date as YYYY-MM-DD, or null ("2026-02-31", "24/11" read as day 24 of month 11 is fine, "11/24" is not). */
function realDate(y, mon, day) {
  if (!(mon >= 1 && mon <= 12 && day >= 1 && day <= 31)) return null;
  const s = `${y}-${String(mon).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
  const d = new Date(`${s}T00:00:00Z`);
  return !Number.isNaN(d.getTime()) && iso(d) === s ? s : null;
}

function parseDate(text, asOf) {
  let m;
  if ((m = text.match(/\b(\d{4})-(\d{2})-(\d{2})\b/))) return { date: realDate(Number(m[1]), Number(m[2]), Number(m[3])), match: m[0] };
  if ((m = text.match(/\b(?:the\s+)?day\s+before\s+yesterday\b/))) return { date: addDays(asOf, -2), match: m[0] };
  if ((m = text.match(/\byesterday\b/))) return { date: addDays(asOf, -1), match: m[0] };
  if ((m = text.match(/\btoday\b|\bthis\s+(?:morning|afternoon)\b/))) return { date: asOf, match: m[0] };
  const dm = (day, mon, raw) => {
    const y0 = Number(asOf.slice(0, 4));
    let d = realDate(y0, mon, day);
    if (d && d > asOf) d = realDate(y0 - 1, mon, day);                   // "24 Dec" in January means last year
    return { date: d, match: raw };                                      // date null: not a real date, so ask
  };
  if ((m = text.match(new RegExp(`\\b(\\d{1,2})(?:st|nd|rd|th)?\\s+${MONTH_WORD}\\b`)))) return dm(Number(m[1]), MONTHS[m[2].slice(0, 3)], m[0]);
  if ((m = text.match(new RegExp(`\\b${MONTH_WORD}\\s+(\\d{1,2})(?:st|nd|rd|th)?\\b`)))) return dm(Number(m[2]), MONTHS[m[1].slice(0, 3)], m[0]);
  if ((m = text.match(/\b(\d{1,2})\/(\d{1,2})\b/))) return dm(Number(m[1]), Number(m[2]), m[0]);   // day/month
  // Short forms only where they are not also everyday words ("sat in on", "sun"): mon, tue, wed, thu, fri.
  const wd = text.match(/\b(last\s+)?(sunday|monday|tuesday|wednesday|thursday|friday|saturday|mon|tues?|wed|thur?s?|fri)\b/);
  if (wd) {
    const target = WEEKDAYS.indexOf(wd[2]) >= 0 ? WEEKDAYS.indexOf(wd[2]) : WEEKDAY_SHORT[wd[2]];
    let back = (weekday(asOf) - target + 7) % 7;
    if (wd[1] && back === 0) back = 7;                                   // "last Wednesday" on a Wednesday is a week ago
    return { date: addDays(asOf, -back), match: wd[0] };
  }
  return null;
}

/** Significant words in what is left of a piece, lower case, light plural stripping. */
export function words(text) {
  return text.toLowerCase().replace(/[^a-z0-9\- ]+/g, ' ').split(/\s+/)
    .filter((w) => w && !STOPWORDS.has(w) && !/^\d+(\.\d+)?$/.test(w))
    .map((w) => (w.length > 4 && w.endsWith('s') && !w.endsWith('ss') ? w.slice(0, -1) : w));
}

/**
 * Split free text into pieces of time. Returns { pieces: [{ raw, hours, date, target, words }], problems: [...] }.
 * A piece with no hours is a problem the caller turns into a clarifying question.
 */
export function parseTimeText(text, { asOf, scheduledDay = 7.5 }) {
  const lower = ` ${String(text).toLowerCase().replace(/\s+/g, ' ').trim()} `;
  // Split on commas, semicolons, new lines and "and"/"then"/"plus" when the next part starts a new amount of time.
  const parts = lower.split(/[,;\n]|\s(?:and|then|plus|also)\s(?=(?:\d|an?\s+hour|half|a\s+full|full|all\s+day))/).map((p) => p.trim()).filter(Boolean);
  const pieces = [], problems = [];
  for (const raw of parts) {
    let rest = ` ${raw} `;
    const h = parseHours(rest, scheduledDay);
    if (h) rest = rest.replace(h.match, ' ');
    const d = parseDate(rest, asOf);
    if (d) rest = rest.replace(d.match, ' ');
    const target = rest.replace(/\s+/g, ' ').trim();
    if (!h && !words(target).length && d) {                              // a bare date ("on Monday") applies to the piece before it
      if (pieces.length && !pieces[pieces.length - 1].date) pieces[pieces.length - 1].date = d.date;
      continue;
    }
    if (!h) { problems.push({ raw, reason: 'no_hours', message: `How many hours was "${raw}"?` }); continue; }
    if (d && !d.date) { problems.push({ raw, reason: 'bad_date', message: `"${d.match.trim()}" is not a date I can read; use a day and month such as 24 Nov.` }); continue; }
    if (h.hours < 0.25 || h.hours > 24) { problems.push({ raw, reason: 'hours_out_of_range', message: `${Math.round(h.hours * 100) / 100} hours is outside 0.25 to 24 for one entry.` }); continue; }
    pieces.push({ raw, hours: Math.round(h.hours * 100) / 100, date: d?.date ?? null, target, words: words(target) });
  }
  // A piece with no date takes the nearest earlier piece's date, else the nearest later one, else asOf.
  for (let i = 0; i < pieces.length; i++) {
    if (pieces[i].date) continue;
    const before = pieces.slice(0, i).reverse().find((p) => p.date), after = pieces.slice(i + 1).find((p) => p.date);
    pieces[i].date = before?.date ?? after?.date ?? asOf;
  }
  return { pieces, problems };
}
