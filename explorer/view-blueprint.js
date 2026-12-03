// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

/// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

/// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

M// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

A// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

P// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

-// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

0// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

1// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

3// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

:// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

B// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

m// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

{// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

$// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

q// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

T// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

L// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

k// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

A// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

R// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

E// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

A// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

_// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

C// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

O// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

L// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

O// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

R// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

A// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

R// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

E// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

A// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

_// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

B// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

L// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

U// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

R// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

B// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

v// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

w// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

h// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

P// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

v// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

R// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

A// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

W// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

_// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

S// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

O// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

U// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

R// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

C// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

E// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

g// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

B// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

g// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

g// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

V// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

w// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

g// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

C// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

}// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

f// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

m// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

/// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

j// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

;// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

y// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

f// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

B// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

{// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

;// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

y// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

{// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

w// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

w// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

f// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

h// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

/// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

j// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

j// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

;// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

}// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

h// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

{// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

;// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

}// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

f// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

!// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

{// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

$// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

#// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

H// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

T// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

M// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

L// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

<// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

"// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

"// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

>// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

B// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

h// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

y// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

<// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

/// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

>// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

;// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

;// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

}// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

$// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

#// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

H// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

T// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

M// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

L// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

h// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

m// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

;// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

$// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

#// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

E// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

v// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

L// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

k// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

>// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

{// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

k// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

g// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

k// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

;// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

f// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

!// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

k// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

;// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

m// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

q// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

y// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

S// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

A// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

#// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

f// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

E// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

h// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

>// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

L// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

g// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

g// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

k// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

k// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

;// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

m// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

q// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

y// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

S// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

A// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

-// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

f// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

o// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

E// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

c// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

h// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

>// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

h// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

a// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

.// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

k// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

!// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

=// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

k// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

;// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

}// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

;// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

}// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

g// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

s// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

V// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

w// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

(// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

{// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

:// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

b// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

'// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

,// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

:// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

d// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

B// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

l// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

u// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

e// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

p// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

r// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

i// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

n// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

t// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

 // AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

}// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

)// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

;// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}


// AI-042: one file per pane (pipeline/blueprint.py), so changes to different areas of blueprint/ merge independently.
const PANES = [['overview', 'Overview'], ['core', 'Core'], ['hr', 'HR'], ['finance', 'Finance'], ['psa', 'PSA']];

async function renderBlueprint() {
  const panes = await Promise.all(PANES.map(async ([k]) => {
    try { return (await (await fetch(`data/blueprint/${k}.json`)).json()).html; } catch { return null; }
  }));
  if (panes.some(p => p == null)) { $('#bp').innerHTML = '<p class="desc">Blueprint not published yet.</p>'; return; }
  const tabs = '<div class="tabs2" id="bptabs">' + PANES.map(([k, n], i) => `<button data-k="${k}"${i ? '' : ' class="on"'}>${esc(n)}</button>`).join('') + '</div>';
  $('#bp').innerHTML = tabs + panes.join('');
  $('#bptabs').addEventListener('click', e => {
    const k = e.target.dataset.k; if (!k) return;
    document.querySelectorAll('#bptabs button').forEach(b => b.classList.toggle('on', b.dataset.k === k));
    document.querySelectorAll('.bp-pane').forEach(p => p.hidden = p.dataset.k !== k);
  });
}

