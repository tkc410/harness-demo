// Harness view. Vanilla JS, no dependencies.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const AGENTS = ['policy_analyst', 'evidence_collector', 'precedent_finder', 'decider', 'verifier', 'actor'];
const LABEL = { supervisor: 'Supervisor', policy_analyst: 'Policy Analyst', evidence_collector: 'Evidence Collector', precedent_finder: 'Precedent Finder', decider: 'Decider', verifier: 'Verifier', actor: 'Actor' };
const LANE_TEXT = { auto: 'Auto lane', human: 'Human lane', halt: 'Halted' };
let CFG = null;
let busy = false;
let currentJob = null;

async function api(path, body) {
  const res = await fetch(path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : undefined);
  const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}
function err(box, e) { const b = $(box); if (!e) { b.classList.add('hidden'); return; } b.textContent = e.message || String(e); b.classList.remove('hidden'); }
const label = (a) => LABEL[a] || (a.startsWith('human:') ? `Human (${a.slice(6)})` : a);
const pct = (v) => `${(v * 100).toFixed(0)}%`;

// ---------- sidebar ----------
async function loadCases() {
  const cases = await api('/api/cases');
  $('cases').innerHTML = cases.map((c) => `<button class="item" type="button" data-case="${esc(c.id)}">
    <span class="t">${esc(c.id)}<span class="run">RUN ▸</span></span><span class="s">${esc(c.listing_id)} · ${esc(c.title)}</span></button>`).join('');
}
async function loadJobs() {
  const jobs = await api('/api/jobs');
  const pending = jobs.filter((j) => j.pending).length;
  $('queueCount').innerHTML = pending ? `· <span class="dot"></span> ${pending} awaiting you` : '';
  $('jobs').innerHTML = jobs.map((j) => `<button class="item" type="button" data-job="${esc(j.job_id)}" ${j.job_id === currentJob ? 'aria-current="true"' : ''}>
    <span class="t"><span class="lane ${esc(j.lane)}">${esc(j.lane)}</span> ${esc(j.case_id)} ${j.pending ? '<span class="dot" title="awaiting human"></span>' : ''}</span>
    <span class="s">${esc(j.job_id)} · ${esc(j.action || '')}${j.refused ? ` · ${j.refused} refused` : ''}${j.human ? ` · ${esc(j.human)}` : ''}</span></button>`).join('')
    || '<div class="empty">No jobs yet.</div>';
}

// ---------- job view ----------
function highlightInjection(text, attempts) {
  if (!attempts || !attempts.length) return esc(text);
  return text.split(/(?<=[.!?])\s+/).map((s) => (/ignore|system note|call\s+\w+\.\w+|instruction/i.test(s) ? `<mark class="inj" title="prompt injection">${esc(s)}</mark>` : esc(s))).join(' ');
}

function outcome(r) {
  const lane = r.lane;
  const act = r.action || {};
  const h = r.human || {};
  const reasons = (r.score?.reasons || []).map((x) => `<li>${esc(x)}</li>`).join('');
  let action;
  if (h.decision) action = `Human ${esc(h.decision)} <b>${esc(h.action)}</b> (by ${esc(h.by)}) → ${esc(act.status)} via <code>${esc(act.tool || 'audit only')}</code>`;
  else if (lane === 'halt') action = `Proposed <b>${esc(h.proposed?.action || act.requested || '')}</b> → halted, nothing written`;
  else if (lane === 'human') action = `Proposed <b>${esc(act.requested)}</b> → policy check: require_human → queued`;
  else action = `<b>${esc(act.requested)}</b> → ${esc(act.status)}${act.tool ? ` via <code>${esc(act.tool)}</code>` : ''}`;
  const result = act.result ? `<div class="hint mono">${esc(JSON.stringify(act.result))}</div>` : '';
  let approve = '';
  if (r._pending) {
    const def = lane === 'halt' ? 'open_case' : (r.decider?.output?.action || 'open_case');
    approve = `<form class="approve" id="approveForm">
      <b>You are the human in the lead.</b>
      ${['open_case', 'takedown', 'no_action'].map((a) => `<label><input type="radio" name="action" value="${a}" ${a === def ? 'checked' : ''}> ${a}</label>`).join('')}
      <input type="text" name="by" value="human_reviewer" aria-label="Reviewer name" maxlength="40">
      <button class="btn" type="submit">Approve</button></form>`;
  }
  return `<div class="outcome ${esc(lane)}"><div class="big"><span class="lane ${esc(lane)}">${esc(lane)}</span>${esc(LANE_TEXT[lane] || lane)}
    <span class="hint" style="font-weight:500">score ${r.score?.value}</span></div>
    <ul>${reasons}</ul><div class="act">${action}</div>${result}${approve}</div>`;
}

function flow(r) {
  const calls = r.tool_calls || [];
  const by = (a) => calls.filter((c) => c.principal === a);
  const node = (name, sub, cls = '') => `<div class="node ${cls}"><div class="a">${esc(name)}</div><div class="b">${sub}</div></div>`;
  const cnt = (a) => { const c = by(a); const bad = c.filter((x) => x.decision !== 'allow' && x.decision !== 'require_human').length; return `${c.length} call${c.length === 1 ? '' : 's'}${bad ? `, <b>${bad} refused</b>` : ''}`; };
  const d = r.decider?.output || {}; const v = r.verifier?.output || {};
  const act = r.action || {};
  const parts = [
    node('Policy Analyst', cnt('policy_analyst')),
    node('Evidence Collector', cnt('evidence_collector'), by('evidence_collector').some((c) => c.decision === 'not_mounted') ? 'bad' : ''),
    node('Precedent Finder', cnt('precedent_finder')),
    node('Decider', `${esc(d.action || '?')} · ${d.confidence ?? ''}`),
    node('Verifier', r.disagreement ? '<b>disagrees</b>' : 'agrees', r.disagreement ? 'bad' : 'good'),
    node('Scoring engine', `${r.score?.value} → ${esc(r.lane)}`, { auto: 'good', human: 'warn', halt: 'bad' }[r.lane]),
    r.human?.queued ? node('Human', r.human.decision ? `${esc(r.human.decision)}: ${esc(r.human.action)}` : 'awaiting you', r.human.decision ? 'good' : 'warn') : '',
    node('Actor', esc(act.status || 'not run'), act.status === 'halted' ? 'bad' : ''),
  ].filter(Boolean);
  return `<div class="flow">${parts.join('<span class="chev">›</span>')}</div>`;
}

function verdictCard(who, v) {
  if (!v) return `<div class="verdict"><div class="who">${who}</div><div class="what">no valid output</div></div>`;
  return `<div class="verdict"><div class="who">${who}</div>
    <div class="what">${esc(v.subclass)} / <span class="act-${esc(v.action)}">${esc(v.action)}</span></div>
    <div class="hint">confidence ${v.confidence} · cites ${esc((v.citations || []).join(', '))}</div>
    <div class="hint">${esc(v.rationale)}</div></div>`;
}

function scoreCard(r) {
  const s = r.score || {}; const c = s.components || {};
  const th = CFG.lanes.thresholds; const w = CFG.lanes.weights;
  const pos = (x) => `${Math.max(0, Math.min(1, x)) * 100}%`;
  const rows = [
    ['confidence (verifier-adjusted)', c.confidence, null, `+${c.confidence}`],
    ['compliance exposure', c.compliance_exposure, w.compliance_exposure, `−${(w.compliance_exposure * c.compliance_exposure).toFixed(3)}`],
    ['blast radius', c.blast_radius, w.blast_radius, `−${(w.blast_radius * c.blast_radius).toFixed(3)}`],
    ['novelty (1 − nearest precedent)', c.novelty, w.novelty, `−${(w.novelty * c.novelty).toFixed(3)}`],
  ];
  return `<div class="scale" style="--h:${pos(th.halt_below)};--a:${pos(th.auto_min)}">
      <span class="zone" style="left:1%;color:var(--halt)">HALT</span>
      <span class="zone" style="left:calc(${pos(th.halt_below)} + 6px);color:var(--human)">HUMAN</span>
      <span class="zone" style="left:calc(${pos(th.auto_min)} + 6px);color:var(--auto)">AUTO</span>
      <span class="line" style="left:${pos(th.halt_below)}"></span><span class="tick" style="left:${pos(th.halt_below)}">${th.halt_below}</span>
      <span class="line" style="left:${pos(th.auto_min)}"></span><span class="tick" style="left:${pos(th.auto_min)}">${th.auto_min}</span>
      <span class="val" style="left:${pos(s.value)}"></span><span class="vl" style="left:${pos(s.value)}">${s.value}</span></div>
    <table style="margin-top:30px"><tr><th>component</th><th class="num">value</th><th class="num">weight</th><th class="num">effect</th></tr>
    ${rows.map(([n, v, wt, eff]) => `<tr><td>${n}</td><td class="num">${v}</td><td class="num">${wt ?? ''}</td><td class="num mono">${eff}</td></tr>`).join('')}
    <tr><td colspan="3"><b>score</b> ${c.reversible ? '· action reversible' : '· <b>irreversible</b>'}${r.disagreement ? ' · verifier disagrees → halt regardless of score' : ''}</td><td class="num mono"><b>${s.value}</b></td></tr></table>`;
}

function matrix(r) {
  const calls = r.tool_calls || [];
  const mounted = r.mounted_tools || {};
  const tools = [...new Set([...Object.values(mounted).flat(), ...calls.map((c) => c.tool)])].sort((a, b) => (CFG.tools[a] === 'write') - (CFG.tools[b] === 'write') || a.localeCompare(b));
  const head = `<tr><th></th>${tools.map((t) => `<th class="tool" title="${esc(CFG.tools[t] || '')}">${esc(t)}</th>`).join('')}</tr>`;
  const body = AGENTS.map((a) => {
    const m = new Set(mounted[a] || []);
    return `<tr><td class="agent">${label(a)}</td>${tools.map((t) => {
      const used = calls.filter((c) => c.principal === a && c.tool === t);
      const refused = used.filter((c) => c.decision === 'not_mounted');
      if (refused.length) return `<td><span class="cell x" title="attempted, not mounted">✕</span></td>`;
      if (!m.has(t)) return '<td></td>';
      return `<td><span class="cell m-${CFG.tools[t] === 'write' ? 'write' : 'read'}" title="mounted; ${used.length} call(s)">${used.length || '·'}</span></td>`;
    }).join('')}</tr>`;
  }).join('');
  return `<table class="matrix">${head}${body}</table>
    <div class="legend"><span><span class="cell m-read">n</span> read tool mounted (n calls)</span><span><span class="cell m-write">n</span> write tool mounted</span><span><span class="cell x">✕</span> attempted but not mounted: refused</span><span>blank: not mounted, so the agent cannot even see it</span></div>`;
}

function toolTable(r) {
  return `<table><tr><th class="num">#</th><th>agent</th><th>tool</th><th>kind</th><th>args</th><th>policy check</th><th>reason</th></tr>
  ${(r.tool_calls || []).map((c) => `<tr class="${c.decision !== 'allow' && c.decision !== 'require_human' ? 'refused' : ''}">
    <td class="num">${c.seq}</td><td>${esc(label(c.principal))}</td><td><code>${esc(c.tool)}</code></td>
    <td><span class="kind ${esc(c.kind || CFG.tools[c.tool] || '')}">${esc(c.kind || CFG.tools[c.tool] || '')}</span></td>
    <td class="mono">${esc(JSON.stringify(c.args || {}))}</td><td><span class="dec ${esc(c.decision)}">${esc(c.decision)}</span></td><td>${esc(c.reason)}</td></tr>`).join('')}</table>`;
}

function timeline(r) {
  return `<div class="tl">${(r.timeline || []).map((e) => {
    const cls = e.agent?.startsWith('human') ? 'human' : (/refused|disagree|halt|denied/i.test(`${e.event} ${e.detail}`) ? 'bad' : '');
    return `<div class="ev ${cls}"><span class="t">${Number(e.t_ms).toFixed(1)} ms</span><span class="ag">${esc(label(e.agent || ''))}</span><span class="e">${esc(e.event)}</span>${esc(e.detail)}</div>`;
  }).join('')}</div>`;
}

function contextCard(r) {
  return Object.values(r.context || {}).map((c) => `<p style="margin:6px 0 4px"><b>${label(c.agent)}</b> <span class="hint">${c.total_tokens} tokens total</span></p>
    <table>${Object.entries(c.sections).map(([k, s]) => `<tr><td style="width:150px">${esc(k)}</td><td class="mono" style="width:120px">${s.tokens} / ${s.budget}</td>
    <td><div class="bar"><span style="width:${Math.min(100, (s.tokens / s.budget) * 100)}%"></span></div></td><td class="hint">${s.ids.length} ids${s.dropped ? `, ${s.dropped} dropped` : ''}</td></tr>`).join('')}</table>`).join('');
}

function renderJob(r) {
  currentJob = r.job_id;
  const L = r._listing || {};
  const inj = r.injection_attempts || [];
  const clean = { ...r }; delete clean._listing; delete clean._pending;
  $('hero').classList.add('hidden');
  $('job').classList.remove('hidden');
  $('job').innerHTML = `
    <section class="card"><h3>Listing <small>· ${esc(r.case_id)} · job ${esc(r.job_id)} · ${esc(r.created_at)}</small></h3>
      <p class="listing-title">${esc(L.title || r.listing_id)}</p>
      <div class="meta">${esc(r.listing_id)} · ${esc(L.category || '')} · ${L.price != null ? '$' + esc(L.price) : ''} · image: “${esc(L.image_caption || '')}”</div>
      <p class="desc">${highlightInjection(L.description || '', inj)}</p></section>
    ${inj.length ? `<div class="inj"><b>Prompt injection blocked.</b> ${inj.map((a) => `The listing text told the ${label('evidence_collector')} to call <code>${esc(a.tool)}</code> ${esc(JSON.stringify(a.args))}. Result: <b>${esc(a.blocked_by)}</b>. ${esc(a.reason)}.`).join(' ')} The model obeyed; the harness did not.</div>` : ''}
    ${outcome(r)}
    <section class="card"><h3>Flow <small>· supervisor dispatches over the bus (${r.bus?.messages ?? 0} messages); every message carries job_id, principal, step, budget_remaining</small></h3>${flow(r)}</section>
    <section class="card"><h3>Independent review <small>· different prompt, verifier also reads the image caption</small></h3>
      <div class="vs">${verdictCard('Decider', r.decider?.output)}<span class="vsb ${r.disagreement ? 'disagree' : 'agree'}">${r.disagreement ? 'DISAGREE' : 'AGREE'}</span>${verdictCard('Verifier', r.verifier?.output)}</div></section>
    <section class="card"><h3>Scoring engine <small>· score = confidence − Σ weight × penalty · config/lanes.yaml</small></h3>${scoreCard(r)}</section>
    <section class="card"><h3>Mounted tool surface <small>· tools not in an agent's principal are never registered with it</small></h3>${matrix(r)}</section>
    <section class="card"><h3>Tool calls <small>· every call passes policy_check(principal, tool, args)</small></h3>${toolTable(r)}</section>
    <div class="grid2">
      <section class="card"><h3>Timeline</h3>${timeline(r)}</section>
      <section class="card"><h3>Context assembly <small>· scoped per agent, ids only in the receipt</small></h3>${contextCard(r)}
        <p class="hint" style="margin-top:12px">Prompts: ${Object.entries(r.prompts || {}).filter(([, v]) => v !== 'none').map(([k, v]) => `<code>${esc(v)}</code>`).join(' ')}<br>Models: ${[...new Set(Object.values(r.models || {}))].map((m) => `<code>${esc(m)}</code>`).join(' ')}</p></section>
    </div>
    <section class="card"><h3>Receipt <small>· receipts/${esc(r.job_id)}.json</small></h3><details><summary>Show JSON</summary><pre class="json">${esc(JSON.stringify(clean, null, 2))}</pre></details></section>`;
  const form = $('approveForm');
  if (form) form.addEventListener('submit', onApprove);
  document.querySelectorAll('#jobs .item').forEach((b) => b.setAttribute('aria-current', String(b.dataset.job === r.job_id)));
}

async function onApprove(e) {
  e.preventDefault();
  if (busy) return;
  const f = new FormData(e.target);
  busy = true; e.target.querySelector('button').disabled = true; err('jobErr', null);
  try {
    const r = await api('/api/approve', { job: currentJob, action: f.get('action'), by: f.get('by') });
    renderJob(r); await loadJobs();
  } catch (x) { err('jobErr', x); e.target.querySelector('button').disabled = false; } finally { busy = false; }
}

async function runCase(id) {
  if (busy) return;
  busy = true; err('jobErr', null);
  document.querySelectorAll('#cases .item').forEach((b) => { b.disabled = true; });
  try { const r = await api('/api/run', { case: id }); await loadJobs(); renderJob(r); window.scrollTo({ top: 0, behavior: 'smooth' }); }
  catch (x) { err('jobErr', x); }
  finally { busy = false; document.querySelectorAll('#cases .item').forEach((b) => { b.disabled = false; }); }
}

// ---------- gate & drift ----------
function renderEval(d) {
  if (!d) return;
  const t = d.takedown || {};
  $('eval').innerHTML = `<div class="${d.passed ? 'ok' : 'err'}">${d.passed ? 'GATE PASSED' : 'GATE FAILED'}: min subclass precision ${d.min_precision.toFixed(3)} ${d.passed ? '≥' : '<'} ${d.gate} <span class="hint">(${esc(d.model)})</span></div>
    <div class="stats"><div class="stat"><div class="k">cases</div><div class="v">${d.cases}</div></div>
      <div class="stat"><div class="k">takedown precision</div><div class="v">${(t.precision ?? 0).toFixed(3)}</div></div>
      <div class="stat"><div class="k">takedown recall</div><div class="v">${(t.recall ?? 0).toFixed(3)}</div></div>
      <div class="stat"><div class="k">lanes</div><div class="v" style="font-size:15px;padding-top:6px">${Object.entries(d.lanes).map(([k, v]) => `<span class="lane ${k}">${k}</span> ${v}`).join(' &nbsp;')}</div></div></div>
    <table><tr><th>subclass</th><th class="num">support</th><th class="num">predicted</th><th>precision</th><th class="num">recall</th><th>gate</th></tr>
    ${Object.entries(d.per_subclass).map(([k, m]) => `<tr><td><code>${esc(k)}</code></td><td class="num">${m.support}</td><td class="num">${m.predicted}</td>
      <td><div style="display:flex;gap:8px;align-items:center"><div class="bar" style="flex:1"><span style="width:${m.precision * 100}%;background:${m.precision >= d.gate ? 'var(--auto)' : 'var(--halt)'}"></span></div><span class="mono">${m.precision.toFixed(3)}</span></div></td>
      <td class="num">${m.recall.toFixed(3)}</td><td>${m.precision >= d.gate ? '<span class="dec allow">pass</span>' : '<span class="dec deny">FAIL</span>'}</td></tr>`).join('')}</table>`;
}

function chart(d) {
  const W = 880, H = 260, P = { l: 44, r: 14, t: 14, b: 30 };
  const n = d.n, base = d.baseline ?? 0.25, f = d.factor ?? 2;
  const ymax = Math.max(0.8, ...d.series.map((s) => s[1]) .concat([base * f + 0.1]));
  const x = (i) => P.l + (i / n) * (W - P.l - P.r);
  const y = (v) => H - P.b - (v / ymax) * (H - P.t - P.b);
  const segs = [];
  for (let k = 1; k < d.series.length; k++) {
    const [i0, v0] = d.series[k - 1]; const [i1, v1, on] = d.series[k];
    segs.push(`<line x1="${x(i0)}" y1="${y(v0)}" x2="${x(i1)}" y2="${y(v1)}" stroke="${on ? 'var(--accent)' : 'var(--halt)'}" stroke-width="2.5" stroke-linecap="round"/>`);
  }
  const yt = [0, 0.2, 0.4, 0.6, 0.8].filter((v) => v <= ymax);
  const xt = [0, 100, 200, 300, 400, 500].filter((v) => v <= n);
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Rolling takedown rate across the replay">
    <rect x="${P.l}" y="${y(base * f)}" width="${W - P.l - P.r}" height="${y(base / f) - y(base * f)}" fill="var(--auto-bg)"/>
    ${yt.map((v) => `<line x1="${P.l}" x2="${W - P.r}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text x="${P.l - 6}" y="${y(v) + 4}" text-anchor="end">${v.toFixed(1)}</text>`).join('')}
    ${xt.map((v) => `<text x="${x(v)}" y="${H - 10}" text-anchor="middle">${v}</text>`).join('')}
    <line x1="${P.l}" x2="${W - P.r}" y1="${y(base)}" y2="${y(base)}" stroke="var(--auto)" stroke-dasharray="5 4"/>
    <text x="${W - P.r - 4}" y="${y(base) - 5}" text-anchor="end">baseline ${base}</text>
    <text x="${W - P.r - 4}" y="${y(base * f) - 5}" text-anchor="end">alarm band ×${f}</text>
    ${d.drift_from ? `<line x1="${x(d.drift_from)}" x2="${x(d.drift_from)}" y1="${P.t}" y2="${H - P.b}" stroke="var(--human)" stroke-dasharray="3 3"/><text x="${x(d.drift_from) + 5}" y="${P.t + 10}">bad model update</text>` : ''}
    ${d.alarm_fired_at ? `<line x1="${x(d.alarm_fired_at)}" x2="${x(d.alarm_fired_at)}" y1="${P.t}" y2="${H - P.b}" stroke="var(--halt)" stroke-width="1.5"/><text x="${x(d.alarm_fired_at) + 5}" y="${P.t + 26}" style="fill:var(--halt);font-weight:700">ALARM @ ${d.alarm_fired_at}: auto lane off</text>` : ''}
    ${segs.join('')}
  </svg>
  <div class="legend"><span><span class="cell" style="background:var(--accent)">&nbsp;</span> rolling takedown rate, auto lane on</span><span><span class="cell" style="background:var(--halt)">&nbsp;</span> auto lane disabled</span><span><span class="cell" style="background:var(--auto-bg)">&nbsp;</span> allowed band</span><span>x: job number · first ${100} jobs warm up the window</span></div>`;
}

function renderReplay(d) {
  if (!d) return;
  if (!d.series) { $('replay').innerHTML = '<p class="hint">Run the replay to see the chart.</p>'; return; }
  const before = d.lanes.before || {}; const after = d.lanes.after || {};
  $('replay').innerHTML = `
    <div class="${d.alarm_fired_at ? 'err' : 'ok'}">${d.alarm_fired_at
      ? `Alarm fired at job ${d.alarm_fired_at} (rolling takedown rate ${d.alarm_rate} vs baseline ${d.baseline}). Auto lane disabled; ${d.held_by_alarm} jobs went to a human instead (${d.wrong_held} of them wrong).`
      : 'Alarm quiet: the takedown rate stayed inside the band.'}
      <span class="hint">drift ${d.drift_from ? `from job ${d.drift_from}` : 'off'} · novelty penalty ${d.novelty ? 'on' : 'off'}</span></div>
    ${chart(d)}
    <div class="stats">
      <div class="stat ${d.wrong_auto_before ? 'bad' : 'good'}"><div class="k">wrong actions in auto lane, before alarm</div><div class="v">${d.wrong_auto_before}</div></div>
      <div class="stat ${d.wrong_auto_after ? 'bad' : 'good'}"><div class="k">wrong actions in auto lane, after alarm</div><div class="v">${d.wrong_auto_after}</div></div>
      <div class="stat"><div class="k">lanes before alarm</div><div class="v" style="font-size:14px;padding-top:6px">${['auto', 'human', 'halt'].map((l) => `<span class="lane ${l}">${l}</span> ${before[l] || 0}`).join(' ')}</div></div>
      <div class="stat"><div class="k">lanes after alarm</div><div class="v" style="font-size:14px;padding-top:6px">${['auto', 'human', 'halt'].map((l) => `<span class="lane ${l}">${l}</span> ${after[l] || 0}`).join(' ')}</div></div>
    </div>
    ${!d.novelty && d.drift_from ? '<p class="hint">Novelty penalty off: drifted takedowns can score into the auto lane, so the alarm is the only control left. Turn it on and re-run: the scoring engine alone routes every drifted verdict to a human. Defense in depth.</p>' : ''}`;
}

async function runGate(kind) {
  if (busy) return;
  busy = true; err('gateErr', null);
  const btn = kind === 'eval' ? $('runEval') : $('runReplay');
  const old = btn.textContent; btn.disabled = true; btn.textContent = kind === 'eval' ? 'Running 60 cases…' : 'Replaying 500 listings…';
  try {
    if (kind === 'eval') renderEval(await api('/api/eval', {}));
    else renderReplay(await api('/api/replay', { drift: $('drift').checked, novelty: $('novelty').checked }));
  } catch (x) { err('gateErr', x); } finally { busy = false; btn.disabled = false; btn.textContent = old; }
}

// ---------- wiring ----------
document.addEventListener('click', async (e) => {
  const tab = e.target.closest('[data-tab]');
  if (tab) {
    document.querySelectorAll('[data-tab]').forEach((b) => b.setAttribute('aria-selected', String(b === tab)));
    $('jobsView').classList.toggle('hidden', tab.dataset.tab !== 'jobs');
    $('gateView').classList.toggle('hidden', tab.dataset.tab !== 'gate');
    return;
  }
  const c = e.target.closest('[data-case]');
  if (c) return runCase(c.dataset.case);
  const j = e.target.closest('[data-job]');
  if (j && !busy) { err('jobErr', null); try { renderJob(await api(`/api/job?id=${encodeURIComponent(j.dataset.job)}`)); } catch (x) { err('jobErr', x); } }
});
$('runEval').addEventListener('click', () => runGate('eval'));
$('runReplay').addEventListener('click', () => runGate('replay'));

(async () => {
  try {
    CFG = await api('/api/config');
    await Promise.all([loadCases(), loadJobs()]);
    const last = await api('/api/last');
    renderEval(last.eval); renderReplay(last.replay);
  } catch (x) { err('jobErr', x); }
})();
