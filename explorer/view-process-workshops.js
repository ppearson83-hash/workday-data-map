// A read-only workshop layer. The published process catalogue supplies the hierarchy and step cards.
const esc = value => String(value ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const url = (chain, bp, step) => '#flows/workshop' + [chain, bp, step].filter(Boolean).map(x => ':' + encodeURIComponent(x)).join('');
const link = (href, label) => `<a href="${esc(href)}">${esc(label)}</a>`;
const provenance = {docs: 'Documented process', pattern: 'Reference pattern', inferred: 'Inferred process'};
const modelLinkNames = {subprocess: 'Subprocess', triggers: 'Trigger', data: 'Shared data'};

export function workshopPage(rooms, model, chainId, bpId, selectedStep) {
  const processes = new Map(model.bps.map(b => [b.id, b]));
  const chains = new Map(model.l1.map(c => [c.id, c]));
  const room = rooms.find(w => w.chain === chainId);
  const bp = processes.get(bpId);
  const connections = rooms.flatMap(w => w.handoffs);
  const remark = '<p class="ds-meta">Simulated role workshop. Proposed decisions require process-owner validation against a real case.</p>';
  function endpoint([id, stepId]) {
    const b = processes.get(id);
    const step = b.steps.find(s => s.id === stepId);
    return link(url(b.l1, id, stepId), b.name + ' · ' + step.name);
  }
  function handoffs(edges) {
    if (!edges.length) return '';
    return `<div class="ws-handoffs">${edges.map(e => `<details class="ds-reference"><summary>${esc(e.object)}</summary>
      <dl class="ws-fields"><dt>From</dt><dd>${endpoint(e.from)}</dd><dt>To</dt><dd>${endpoint(e.to)}</dd>
      <dt>Receiver accepts when</dt><dd>${esc(e.accept)}</dd><dt>If it fails</dt><dd>${esc(e.exception)}</dd></dl></details>`).join('')}</div>`;
  }
  if (!room) {
    const totalGaps = rooms.reduce((n,r) => n + r.gaps.length, 0);
    const cards = rooms.map(r => {
      const local = model.bps.filter(b => b.l1 === r.chain);
      return `<article class="ds-card"><h3>${link(url(r.chain),chains.get(r.chain).name)}</h3><p>${esc(chains.get(r.chain).why)}</p>
        <small>${Object.keys(r.groups).length} groups · ${local.length} processes · ${local.reduce((n,b)=>n+b.steps.length,0)} steps</small></article>`;
    }).join('');
    return `<header class="ds-page-intro"><h2>Process workshops</h2><p>Choose a value chain. Hear the roles challenge a case, follow the work to its receiving team, then open the individual instructions.</p>${remark}</header>
      <div class="ds-grid ds-grid--2">${cards}</div><p>${totalGaps} proposed additions are listed in the workshops. Catalogue triggers, shared data and proposed operational hand-offs are identified separately.</p>`;
  }
  const groupEntries = Object.entries(room.groups);
  if (!bp || bp.l1 !== chainId) {
    const peer = room.peer;
    const touching = connections.filter(e => processes.get(e.from[0]).l1 === chainId || processes.get(e.to[0]).l1 === chainId);
    const beyond = touching.filter(e => processes.get(e.from[0]).l1 !== processes.get(e.to[0]).l1);
    return `<header class="ds-page-intro"><p>${link(url(),'‹ All workshops')}</p><h2>${esc(chains.get(chainId).name)} workshop</h2><p>${esc(chains.get(chainId).why)}</p>${remark}</header>
      <section class="ds-card"><h3>Walk one case through the chain</h3><p>${esc(room.case)}</p><ol>${room.walk.map(([label,id,step])=>`<li>${link(url(processes.get(id).l1,id,step),label)}</li>`).join('')}</ol></section>
      <details class="ds-reference"><summary>Who took part in the simulation</summary><p>${room.roles.map(esc).join(' · ')}</p></details>
      <h3>Workshop by process group</h3><p>Open a group to see the discussion and every process reviewed. Each process leads to its swimlane and L5 instructions.</p>
      ${groupEntries.map(([id,g]) => {
        const group = model.l2.find(x => x.id === id);
        const members = model.bps.filter(b => b.l2 === id);
        return `<details class="ds-card ws-group"><summary><strong>${esc(group.name)}</strong> · ${members.length} processes</summary>
          <p>${esc(g.scope)}</p><dl class="ws-fields">${g.voices.map(([role,voice])=>`<dt>${esc(role)}</dt><dd>${esc(voice)}</dd>`).join('')}</dl>
          <div class="ds-callout"><b>BA challenge</b><p>${esc(g.challenge)}</p><b>Proposed resolution</b><p>${esc(g.decision)}</p><b>Evidence to request</b><p>${esc(g.evidence)}</p></div>
          <details class="ds-reference"><summary>Walk through the case</summary><p>These selected anchors include alternative paths. Confirm sequence and branching with the people doing the work.</p>
          <ul>${g.path.map(([b,s,action])=>`<li>${endpoint([b,s])} · ${esc(action)}</li>`).join('')}</ul></details>
          <h4>Processes in this group</h4><ul class="ws-process-list">${members.map(b=>`<li>${link(url(chainId,b.id),b.name)}</li>`).join('')}</ul></details>`;
      }).join('')}
      <h3>Independent receiving-role challenge</h3><div class="ds-card"><b>${esc(peer[0])}</b><p>${esc(peer[1])}</p><p>${esc(peer[2])}</p></div>
      <h3>Hand-offs across value chains</h3><p>Inspect either end of a proposed hand-off to continue the walkthrough.</p>${handoffs(beyond)}
      <h3>Missing steps to validate</h3><p>Proposed L5 instructions for work the catalogue does not fully describe.</p>
      ${room.gaps.map(([gap,action,owner])=>`<details class="ds-reference"><summary>${esc(gap)}</summary><p><b>Proposed instruction</b> · ${esc(action)}</p><p><b>Who should confirm it</b> · ${esc(owner)}</p></details>`).join('')}
      <p>${link('#flows/l1:'+chainId,'Open the catalogue value chain')}</p>`;
  }
  const group = model.l2.find(x=>x.id===bp.l2);
  const {step: anchor, owner, test, boundary} = room.processes.find(p => p.id === bpId);
  const notes = room.groups[bp.l2].path.filter(([id]) => id === bpId);
  const connected = connections.filter(e=>e.from[0]===bpId || e.to[0]===bpId);
  const flow = model.edges.filter(e => e.s===bpId || e.t===bpId);
  const connectionsList = edges => edges.map(e=>{
    const other = processes.get(e.s===bpId ? e.t : e.s);
    return `<li>${esc(modelLinkNames[e.kind])} · ${e.s === bpId ? 'To' : 'From'} ${link(url(other.l1,other.id),other.name)}${e.via.length ? ' · '+esc(e.via.join(', ')) : ''}</li>`;
  }).join('');
  return `<header class="ds-page-intro"><p>${link(url(chainId),'‹ '+chains.get(chainId).name+' workshop')} · ${esc(group.name)}</p><h2>${esc(bp.name)}</h2>
    <p>${esc(bp.purpose)}</p><p class="ds-meta">${esc(provenance[bp.provenance] || bp.provenance)} · Simulated workshop review</p></header>
    <section class="ds-card"><h3>Decision to test with ${esc(owner)}</h3><p>${esc(test)}</p>
    <p>${endpoint([bpId,anchor])}</p>
    ${bpId === 'project_resource_request' ? '<p><a href="#opmodel/journey:delivery:risk">Walk through staffing an engagement before signature</a></p>' : ''}
    <small>Catalogue lanes · ${[...new Set(bp.steps.map(s=>s.lane || 'Role to confirm'))].map(esc).join(' · ')}</small></section>
    <h3>Follow the work</h3><p>${link('#flows/bp:'+bpId,'Open L4 swimlane by role')} · Open each step for its L5 work instruction and control.</p>
    ${bp.steps.map(s=>{
      const discussed = notes.filter(([,key])=>key===s.id);
      return `<details class="ds-reference ws-step" id="ws-step-${esc(s.id)}"${s.id===selectedStep ? ' open' : ''}><summary>${esc(s.name)} · ${esc(s.lane || 'Role to confirm')}</summary>
        <p><b>Catalogue instruction</b> · ${esc(s.l5.wi)}</p><p><b>Catalogue control</b> · ${esc(s.l5.control)}</p>
        ${discussed.map(([,,a])=>`<p><b>Workshop proposal</b> · ${esc(a)}</p>`).join('')}
        ${s.id===anchor ? `<p><b>BA acceptance test</b> · ${esc(test)}</p>` : ''}
        ${link('#flows/bp:'+bpId+':'+s.id,'Open the catalogue step and system details')}</details>`;
    }).join('')}
    <h3>Where the work comes from and goes next</h3>
    ${boundary ? `<div class="ds-card"><h4>Operating boundary to confirm</h4><p><b>Trigger</b> · ${esc(boundary[0])}</p><p><b>Receiver and proof</b> · ${esc(boundary[1])}</p></div>` : ''}
    ${connected.length ? `<h4>Proposed workshop hand-offs</h4>${handoffs(connected)}` : ''}
    ${flow.some(e=>e.kind!=='data') ? `<h4>Catalogue process links</h4><ul>${connectionsList(flow.filter(e=>e.kind!=='data'))}</ul>` : ''}
    ${flow.some(e=>e.kind==='data') ? `<details class="ds-reference"><summary>Shared data dependencies</summary><p>Sharing a data object does not establish a sequence or prove receipt.</p><ul>${connectionsList(flow.filter(e=>e.kind==='data'))}</ul></details>` : ''}`;
}
