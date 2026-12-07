import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { workshopPage } from '../../explorer/view-process-workshops.js';

const read = path => JSON.parse(readFileSync(new URL(path, import.meta.url)));
const rooms = read('../../architecture/process-workshops.json');
const model = read('../../data/process_model.json');
const bps = new Map(model.bps.map(b => [b.id, b]));
const handoffs = rooms.flatMap(r => r.handoffs);
const linked = new Set([
  ...model.edges.filter(e => e.kind !== 'data').flatMap(e => [e.s, e.t]),
  ...handoffs.flatMap(e => [e.from[0], e.to[0]]),
]);

function checkAnchor([id, step]) {
  assert.ok(bps.get(id)?.steps.some(s => s.id === step), `${id}:${step}`);
}

test('every proposed hand-off has two real step endpoints, receipt criteria and an exception path', () => {
  for (const edge of handoffs) {
    checkAnchor(edge.from);
    checkAnchor(edge.to);
    for (const k of ['object', 'accept', 'exception']) assert.ok(edge[k]?.trim());
  }
});

test('each catalogue process has a workshop test, working L5 links, and a neighbouring process or external boundary', () => {
  assert.deepEqual(rooms.map(r => r.chain).sort(), model.l1.map(c => c.id).sort());
  for (const room of rooms) {
    const local = model.bps.filter(b => b.l1 === room.chain);
    assert.deepEqual(room.processes.map(p=>p.id).sort(), local.map(b=>b.id).sort());
    assert.deepEqual(Object.keys(room.groups).sort(), model.l2.filter(g=>g.l1===room.chain).map(g=>g.id).sort());
    for (const [,id,step] of room.walk) checkAnchor([id,step]);
    for (const [groupId,g] of Object.entries(room.groups)) {
      assert.ok(g.voices.length >= 2 && g.challenge && g.decision && g.evidence);
      for (const [id,step] of g.path) {
        checkAnchor([id,step]);
        assert.equal(bps.get(id).l2,groupId);
      }
    }
    for (const b of local) {
      const {step,owner,test:challenge,boundary} = room.processes.find(p => p.id === b.id);
      checkAnchor([b.id,step]);
      assert.ok(owner && challenge);
      assert.ok(linked.has(b.id) || boundary?.length === 2, b.id);
      const page = workshopPage(rooms,model,room.chain,b.id,step);
      assert.ok(page.includes('id="ws-step-'+step+'" open'));
      for (const s of b.steps) assert.ok(page.includes('#flows/bp:'+b.id+':'+s.id+'"'));
    }
  }
});
