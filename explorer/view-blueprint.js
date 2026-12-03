// MAP-013: Blueprint tab.
import { $, esc, registerView } from './core.js';

// AI-042: one file per pane (pipeline/blueprint.py), so changes to different parts of blueprint/ merge independently.
const BP_PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(BP_PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">'
    + BP_PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

registerView({ id: 'blueprint', init: renderBlueprint });
