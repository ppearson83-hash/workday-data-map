// OPM-005: the role task calendar's dates. Pure functions, no DOM, so node --test can check them
// (opmodel/test/calendar.test.mjs) and the Operating model page can recompute when a reader changes an assumption.
//
// A task says when it happens relative to an anchor, never as a fixed date, so the same SOPs fit any company calendar:
//   month_end    working days from the end of the period: -1 is its last working day, +1 the first working day after it
//   close_day    working days from the day the books close (assumption close_days: the period closes on working day N)
//   pay_date     working days from payday (assumption payroll_pay_day, moved back to the working day before a weekend)
//   quarter_end  like month_end, only for the last month of each fiscal quarter
//   year_end     like month_end, only for the last month of the fiscal year
//   month        the whole of a calendar month named by an assumption (merit_month) or a list (performance_review_months)
//   weekday      one day each week, named directly (day) or by an assumption (payment_run_weekday)
//   daily, event every working day, or when something happens (no date)

export const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const iso = d => d.toISOString().slice(0, 10);
const utc = (y, m, d) => new Date(Date.UTC(y, m - 1, d));
const add = (d, n) => new Date(d.getTime() + n * 864e5);

export function isWorkingDay(d, holidays = []) {
  const w = d.getUTCDay();
  return w !== 0 && w !== 6 && !holidays.includes(iso(d));
}

/** Last working day of month m (1-12) of year y. */
export function lastWorkingDay(y, m, holidays = []) {
  let d = utc(y, m + 1, 0);
  while (!isWorkingDay(d, holidays)) d = add(d, -1);
  return d;
}

/** Move n working days from d (n > 0 forward, n < 0 back, 0 stays). */
export function shift(d, n, holidays = []) {
  const step = n < 0 ? -1 : 1;
  for (let i = 0; i < Math.abs(n);) { d = add(d, step); if (isWorkingDay(d, holidays)) i++; }
  return d;
}

/** The day that is `off` working days from the end of period (y, m): -1 is its last working day, +1 the next one. */
export function fromPeriodEnd(y, m, off, holidays = []) {
  const last = lastWorkingDay(y, m, holidays);
  if (off === 0) throw new Error('month_end offsets start at -1 or +1; 0 is not a day');
  return off < 0 ? shift(last, off + 1, holidays) : shift(last, off, holidays);
}

/** Payday in month m: the assumption's calendar day, or the last working day before it when that day is not one. */
export function payDate(y, m, a, holidays = []) {
  const days = utc(y, m + 1, 0).getUTCDate();
  let d = utc(y, m, Math.min(a.payroll_pay_day, days));
  while (!isWorkingDay(d, holidays)) d = add(d, -1);
  return d;
}

/** Fiscal quarter-end months (1-12) given the first month of the fiscal year. */
export function quarterEnds(a) {
  return [2, 5, 8, 11].map(k => ((a.fiscal_year_start_month - 1 + k) % 12) + 1);
}
export const yearEnd = a => ((a.fiscal_year_start_month + 10) % 12) + 1;

const step = (y, m, n) => { const k = y * 12 + (m - 1) + n; return [Math.floor(k / 12), (k % 12) + 1]; };
// Periods whose work can reach month m: close day is at most 15 working days after period end and payroll cut-off at
// most 15 before payday, so two periods back and one ahead cover every anchor.
const PERIODS = [-2, -1, 0, 1];
const months = (v) => (Array.isArray(v) ? v : [v]);

/**
 * Every dated occurrence of the tasks that falls (at least partly) in month m of year y.
 * Returns [{ task, start, end, period }] sorted by start; `period` is the period the work is for (YYYY-MM).
 */
export function occurrences(tasks, a, y, m) {
  const hol = a.holidays || [];
  const first = utc(y, m, 1), last = utc(y, m + 1, 0);
  const out = [];
  const keep = (task, s, e, py, pm) => {
    if (e < first || s > last) return;
    out.push({ task, start: iso(s), end: iso(e), period: `${py}-${String(pm).padStart(2, '0')}` });
  };
  for (const t of tasks) {
    const at = t.at;
    const range = (fn) => [fn(at.from), fn(at.to ?? at.from)];
    for (const [py, pm] of PERIODS.map(n => step(y, m, n))) {
      if (at.anchor === 'month_end' || (at.anchor === 'quarter_end' && quarterEnds(a).includes(pm))
          || (at.anchor === 'year_end' && yearEnd(a) === pm)) {
        const [s, e] = range(o => fromPeriodEnd(py, pm, o, hol));
        keep(t, s, e, py, pm);
      } else if (at.anchor === 'close_day') {
        const close = fromPeriodEnd(py, pm, a.close_days, hol);
        const [s, e] = range(o => shift(close, o, hol));
        keep(t, s, e, py, pm);
      } else if (at.anchor === 'pay_date') {
        const pay = payDate(py, pm, a, hol);
        const cut = (o) => shift(pay, o === 'cutoff' ? -a.payroll_input_cutoff : o, hol);
        const [s, e] = range(cut);
        keep(t, s, e, py, pm);
      }
    }
    if (at.anchor === 'month' && months(a[at.key]).includes(m)) keep(t, first, last, y, m);
    if (at.anchor === 'weekday' || at.anchor === 'daily') {
      const want = at.anchor === 'daily' ? null : DAYS.indexOf(at.day || a[at.key]);
      for (let d = first; d <= last; d = add(d, 1)) {
        if (!isWorkingDay(d, hol)) continue;
        if (want === null) { keep(t, d, d, y, m); break; } // daily: shown once, on the first working day
        if (d.getUTCDay() === want) keep(t, d, d, y, m);
      }
    }
  }
  return out.sort((p, q) => p.start.localeCompare(q.start) || p.task.id.localeCompare(q.task.id));
}

/** A short plain-English 'when' for a task under the given assumptions, for the SOP table. */
export function when(t, a) {
  const at = t.at, wd = o => (o < 0 ? `WD${o}` : `WD+${o}`);
  const span = f => (at.to !== undefined && at.to !== at.from ? `${f(at.from)} to ${f(at.to)}` : f(at.from));
  const mn = m => new Date(Date.UTC(2000, m - 1, 1)).toLocaleString('en-GB', { month: 'long', timeZone: 'UTC' });
  switch (at.anchor) {
    case 'month_end': return `${span(wd)} of each period`;
    case 'quarter_end': return `${span(wd)} after each fiscal quarter end (${quarterEnds(a).map(mn).join(', ')})`;
    case 'year_end': return `${span(wd)} around fiscal year end (${mn(yearEnd(a))})`;
    case 'close_day': return `${span(o => (o === 0 ? `close day (WD+${a.close_days})` : `${o > 0 ? '+' : ''}${o} WD from close day (WD+${a.close_days})`))}`;
    case 'pay_date': return span(o => (o === 'cutoff' ? `payroll input cut-off (${a.payroll_input_cutoff} WD before payday)` : o === 0 ? `payday (day ${a.payroll_pay_day})` : `${o} WD from payday`));
    case 'month': return `In ${months(a[at.key]).map(mn).join(' and ')}`;
    case 'weekday': return `Every ${at.day || a[at.key]}`;
    case 'daily': return 'Every working day';
    default: return `When ${at.event}`;
  }
}

// ---- OPM-006: end-to-end cycles ----
const xe = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' }[c]));

/** Lines of at most n characters, at most max lines (the last one cut with an ellipsis). */
export function wrap(text, n, max) {
  const out = [];
  let line = '';
  const words = String(text).split(/\s+/).flatMap(w => (w.length > n ? w.match(new RegExp(`.{1,${n - 1}}`, 'g')).map((p, i, a) => (i < a.length - 1 ? p + '-' : p)) : [w]));
  for (const w of words) {
    if ((line + ' ' + w).trim().length > n && line) { out.push(line); line = w; } else line = (line + ' ' + w).trim();
  }
  if (line) out.push(line);
  if (out.length > max) { out.length = max; out[max - 1] = out[max - 1].slice(0, n - 1).trimEnd() + '…'; }
  return out;
}

/** Layout of a cycle as a swimlane: one lane per team in order of first appearance, one column per task. */
export function cycleLayout(cycle, tasksById, { LW = 190, CW = 156, LH = 96, BW = 140, BH = 74 } = {}) {
  const ts = cycle.tasks.map(id => tasksById[id]);
  const lanes = [...new Set(ts.map(t => t.team))];
  const boxes = ts.map((t, i) => ({ t, x: LW + i * CW + (CW - BW) / 2, y: lanes.indexOf(t.team) * LH + (LH - BH) / 2, w: BW, h: BH }));
  const edges = boxes.slice(1).map((b, i) => ({ a: boxes[i], b, handoff: boxes[i].t.team !== b.t.team }));
  return { lanes, boxes, edges, W: LW + ts.length * CW + 20, H: lanes.length * LH, LW, LH };
}

/** Waypoints for each sequence flow: start event to the first task, task to task (elbow), last task to the end event. */
export function flowGeometry(L) {
  const first = L.boxes[0], last = L.boxes[L.boxes.length - 1];
  const mid = b => b.y + b.h / 2;
  const elbow = (x1, y1, x2, y2) => { const mx = (x1 + x2) / 2; return y1 === y2 ? [[x1, y1], [x2, y2]] : [[x1, y1], [mx, y1], [mx, y2], [x2, y2]]; };
  return [[[L.LW - 14, mid(first)], [first.x, mid(first)]],
    ...L.boxes.slice(1).map((b, i) => elbow(L.boxes[i].x + L.boxes[i].w, mid(L.boxes[i]), b.x, mid(b))),
    [[last.x + last.w, mid(last)], [last.x + last.w + 30, mid(last)]]];
}

/** The cycle as a BPMN 2.0 collaboration (one pool, a lane per team), for Camunda, Signavio, bpmn.io and the like. */
export function cycleBpmn(cycle, tasksById, teamName) {
  const L = cycleLayout(cycle, tasksById);
  const tag = t => (t.mode === 'automate' ? 'serviceTask' : (!t.processes.length && !t.workday.length) ? 'manualTask' : 'userTask');
  const ids = L.boxes.map(b => `t_${b.t.id}`);
  const doc = t => [t.why, `Role: ${t.role}.`, `Security groups: ${t.groups.map(g => g.name).join(', ')}.`,
    t.processes.length ? `Workday business processes: ${t.processes.map(p => p.name).join(', ')}.` : '',
    t.workday.length ? `Workday tasks and reports: ${t.workday.map(w => (typeof w === 'string' ? w : w.name)).join(', ')}.` : '',
    t.manual.length ? `Outside Workday: ${t.manual.join('; ')}.` : '', `Agent fit: ${t.mode.replace('_', ' ')}.`].filter(Boolean).join(' ');
  const first = L.boxes[0], last = L.boxes[L.boxes.length - 1];
  return `<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL" xmlns:bpmndi="http://www.omg.org/spec/BPMN/20100524/DI" xmlns:dc="http://www.omg.org/spec/DD/20100524/DC" xmlns:di="http://www.omg.org/spec/DD/20100524/DI" id="defs_${xe(cycle.id)}" targetNamespace="https://workday-data-map/opmodel" exporter="Tenant Atlas operating model" exporterVersion="1">
  <collaboration id="collab"><participant id="pool" name="${xe(cycle.name)}" processRef="proc"/></collaboration>
  <process id="proc" name="${xe(cycle.name)}" isExecutable="false">
    <documentation>${xe(cycle.trigger)} to ${xe(cycle.outcome)}. ${xe(cycle.apqc)}. Invented, role-level design.</documentation>
    <laneSet id="ls">${L.lanes.map((tm, i) => `
      <lane id="lane${i}" name="${xe(teamName(tm))}">${[...(i === L.lanes.indexOf(first.t.team) ? ['start'] : []), ...L.boxes.filter(b => b.t.team === tm).map(b => `t_${b.t.id}`), ...(i === L.lanes.indexOf(last.t.team) ? ['end'] : [])].map(id => `<flowNodeRef>${id}</flowNodeRef>`).join('')}</lane>`).join('')}
    </laneSet>
    <startEvent id="start" name="${xe(cycle.trigger)}"/>
    ${L.boxes.map(b => `<${tag(b.t)} id="t_${b.t.id}" name="${xe(b.t.title)}"><documentation>${xe(doc(b.t))}</documentation></${tag(b.t)}>`).join('\n    ')}
    <endEvent id="end" name="${xe(cycle.outcome)}"/>
    ${['start', ...ids, 'end'].slice(1).map((t, i, a) => `<sequenceFlow id="f${i}" sourceRef="${i ? a[i - 1] : 'start'}" targetRef="${t}"/>`).join('\n    ')}
  </process>
  <bpmndi:BPMNDiagram id="dia"><bpmndi:BPMNPlane id="plane" bpmnElement="collab">
    <bpmndi:BPMNShape id="pool_di" bpmnElement="pool" isHorizontal="true"><dc:Bounds x="0" y="0" width="${L.W + 80}" height="${L.H}"/></bpmndi:BPMNShape>
    ${L.lanes.map((_, i) => `<bpmndi:BPMNShape id="lane${i}_di" bpmnElement="lane${i}" isHorizontal="true"><dc:Bounds x="30" y="${i * L.LH}" width="${L.W + 50}" height="${L.LH}"/></bpmndi:BPMNShape>`).join('\n    ')}
    <bpmndi:BPMNShape id="start_di" bpmnElement="start"><dc:Bounds x="${L.LW - 50}" y="${first.y + first.h / 2 - 18}" width="36" height="36"/></bpmndi:BPMNShape>
    ${L.boxes.map(b => `<bpmndi:BPMNShape id="t_${b.t.id}_di" bpmnElement="t_${b.t.id}"><dc:Bounds x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}"/></bpmndi:BPMNShape>`).join('\n    ')}
    <bpmndi:BPMNShape id="end_di" bpmnElement="end"><dc:Bounds x="${last.x + last.w + 30}" y="${last.y + last.h / 2 - 18}" width="36" height="36"/></bpmndi:BPMNShape>
    ${flowGeometry(L).map((pts, i) => `<bpmndi:BPMNEdge id="f${i}_di" bpmnElement="f${i}">${pts.map(([x, y]) => `<di:waypoint x="${x}" y="${y}"/>`).join('')}</bpmndi:BPMNEdge>`).join('\n    ')}
  </bpmndi:BPMNPlane></bpmndi:BPMNDiagram>
</definitions>
`;
}
