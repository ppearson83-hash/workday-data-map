// MAP-013: Blueprint tab.
import { $, esc, q, dataTable, tableLink, AREA_COLOR, AREA_BLURB, prov, withProv, RAW_SOURCE, gradeBadge, registerView, getConn } from './core.js';

async function renderBlueprint() {
  let bp;
  try { bp = await (await fetch('data/blueprint.json')).json(); } catch { bp = null; }
  if (!bp) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  $('#bp').innerHTML = bp.html;
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

registerView({ id: 'blueprint', init: renderBlueprint });
