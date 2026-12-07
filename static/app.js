// ExamPrep AI front end (plain JavaScript, no libraries).
(() => {
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const qs = new URLSearchParams(location.search);
const ids = { paperId: qs.get('paperId') || qs.get('paper') || '', subjectId: qs.get('subjectId') || qs.get('subject_id') || '' };
const S = { session: null, scope: 'this', history: [], quiz: null, cards: null, qs: null };

// ---------- helpers ----------
function toast(msg) { const t = $('#toast'); t.textContent = msg; t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), 6000); }
async function api(path, body) {
  let r;
  const ac = new AbortController(); const to = setTimeout(() => ac.abort(), 110000);
  try { r = await fetch('/api/' + path, { method: 'POST', signal: ac.signal, headers: { 'content-type': 'application/json' }, body: JSON.stringify({ ...ids, ...body }) }); }
  catch (e) { throw new Error(e.name === 'AbortError' ? 'The AI took too long. Please try again.' : 'Could not reach the AI. Check your internet connection.'); }
  finally { clearTimeout(to); }
  const data = await r.json().catch(() => ({}));
  refreshUsage();
  if (!r.ok) throw new Error(data.error || (data.detail && data.detail[0] && 'Please check your input.') || 'Something went wrong. Please try again.');
  return data;
}
async function refreshUsage() {
  try {
    const u = await (await fetch('/api/usage')).json();
    const left = Math.max(0, u.you_limit - u.you_used), dayLeft = Math.max(0, u.day_limit - u.day_used);
    const q = $('#quota'); q.hidden = false;
    q.classList.toggle('out', left === 0 || dayLeft === 0);
    q.classList.toggle('low', !q.classList.contains('out') && (left <= 5 || dayLeft <= u.day_limit * 0.1));
    $('#quotaMain').textContent = `⚡ ${left}/${u.you_limit} left`;
    const reset = new Date(u.day_resets_at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const mins = Math.ceil(u.you_resets_in / 60);
    $('#quotaPop').innerHTML = `<strong>Your usage</strong><div class="qbar"><i style="width:${u.you_used / u.you_limit * 100}%"></i></div>`
      + `${u.you_used} of ${u.you_limit} AI actions used in the last 10 minutes.${u.you_used ? ` Next slot frees in about ${mins} min.` : ''}<br><br>`
      + `<strong>Whole service today</strong><div class="qbar"><i style="width:${u.day_used / u.day_limit * 100}%"></i></div>`
      + `${u.day_used} of ${u.day_limit} used. Resets at ${reset}.<br><br><span style="opacity:.7">Chat, quiz, flashcards, heatmap, predict, mock, check and plan each count as one action. Google's own free limit may apply on top.</span>`;
  } catch {}
}
setInterval(refreshUsage, 60000);
async function busy(btn, fn) {
  const label = btn.textContent; btn.disabled = true; btn.textContent = 'Working…';
  try { return await fn(); } catch (e) { toast(e.message); } finally { btn.disabled = false; btn.textContent = label; }
}
function md(text) {                       // small, safe markdown -> HTML
  const lines = esc(text).split('\n'); let html = '', list = null, code = false;
  const inline = (s) => s.replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>').replace(/(^|[\s(])_([^_]+)_(?=[\s).,:;]|$)/g, '$1<em>$2</em>').replace(/(^|[\s(])\*([^*\s][^*]*)\*(?=[\s).,:;]|$)/g, '$1<em>$2</em>');
  const close = () => { if (list) { html += `</${list}>`; list = null; } };
  for (const raw of lines) {
    if (raw.trim().startsWith('```')) { close(); html += code ? '</code></pre>' : '<pre><code>'; code = !code; continue; }
    if (code) { html += raw + '\n'; continue; }
    let m;
    if ((m = raw.match(/^(#{1,4})\s+(.*)/))) { close(); const n = Math.min(m[1].length + 0, 3); html += `<h${n}>${inline(m[2])}</h${n}>`; }
    else if ((m = raw.match(/^\s*[-*•]\s+(.*)/))) { if (list !== 'ul') { close(); html += '<ul>'; list = 'ul'; } html += `<li>${inline(m[1])}</li>`; }
    else if ((m = raw.match(/^\s*\d+[.)]\s+(.*)/))) { if (list !== 'ol') { close(); html += '<ol>'; list = 'ol'; } html += `<li>${inline(m[1])}</li>`; }
    else if (/^\s*(-{3,}|\*{3,})\s*$/.test(raw)) { close(); html += '<hr>'; }
    else if (!raw.trim()) close();
    else { close(); html += `<p>${inline(raw)}</p>`; }
  }
  close(); if (code) html += '</code></pre>'; return html;
}
const short = (label) => { const m = String(label).match(/(Mid|End)\s*Term\s*([A-Za-z]{3})?[a-z]*\s*(\d{4})?/i); return m ? `${m[1][0].toUpperCase()}T ${(m[2] || '').slice(0, 3)} ${(m[3] || '').slice(-2)}`.trim() : String(label).slice(0, 12); };

// ---------- start ----------
async function start() {
  refreshUsage();
  if (!ids.paperId || !ids.subjectId) { return showPicker(); }
  try {
    setTimeout(() => { if (!S.session) $('#loadingText').textContent = 'Still loading… the ExamPrep server may be waking up (up to a minute).'; }, 8000);
    S.session = await api('session', {});
  } catch (e) {
    $('#loading').hidden = true; $('#fatal').hidden = false; $('#fatalText').textContent = e.message; $('#fatalPick').hidden = false;
    try { const c = await (await fetch('/config.json')).json(); if (c.site) { const a = $('#fatalLink'); a.href = c.site; a.hidden = false; } } catch {}
    return;
  }
  const { subject, doc, papers } = S.session;
  $('#subjName').textContent = subject.name;
  $('#subjMeta').textContent = ` ${subject.branch} · Sem ${subject.semester}` + (subject.credits ? ` · ${subject.credits} credits` : '');
  $('#paperChip').textContent = (doc.kind === 'notes' ? '📘 ' : '📄 ') + doc.title;
  $('#context').hidden = false;
  document.title = `${subject.name} · ExamPrep AI`;
  if (papers.length > 1) $('#scopeBox').hidden = false;
  for (const u of Object.keys(subject.units || {})) $('#quizUnit').insertAdjacentHTML('beforeend', `<option value="${esc(u)}">Unit ${esc(u)}</option>`);
  $('#loading').hidden = true; $('#workspace').hidden = false;
  addBubble('ai', `Hi! I've loaded **${doc.title}** for **${subject.name}**. Ask me anything from this paper or the syllabus, or use the tabs above for a quiz, flashcards, the topic heatmap or a paper prediction.`);
  const chips = ['Summarize this paper', 'Which topics carry the most marks?', 'Which questions are important?', 'Explain Question 1 step by step'];
  $('#chips').innerHTML = chips.map((c) => `<button type="button">${esc(c)}</button>`).join('');
}

// ---------- picker (when opened without a paper) ----------
async function getJSON(path) {
  const r = await fetch(path); const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || 'Something went wrong. Please try again.');
  return d;
}
function openPaper(paperId, subjectId) { location.search = '?' + new URLSearchParams({ paperId, subjectId }).toString(); }
async function showPicker() {
  $('#loading').hidden = true; $('#picker').hidden = false;
  const br = $('#pkBranch'), sem = $('#pkSem'), subj = $('#pkSubjects'), pap = $('#pkPapers');
  sem.innerHTML = [1, 2, 3, 4, 5, 6, 7].map((n) => `<option value="${n}"${n === 7 ? ' selected' : ''}>Semester ${n}</option>`).join('');
  try { const sv = JSON.parse(localStorage.getItem('ep_pick') || '{}'); if (sv.b) br.value = sv.b; if (sv.s) sem.value = sv.s; } catch {}
  async function loadSubjects() {
    pap.hidden = true; subj.innerHTML = '<p class="hint">Loading subjects… (the ExamPrep server may take up to a minute to wake up)</p>';
    try { localStorage.setItem('ep_pick', JSON.stringify({ b: br.value, s: sem.value })); } catch {}
    try {
      const { subjects } = await getJSON(`/api/catalog/subjects?branch=${br.value}&semester=${sem.value}`);
      subj.innerHTML = subjects.length ? subjects.map((x) => `<button type="button" data-id="${esc(x.id)}">${esc(x.name)}${x.credits ? `<span class="sub">${esc(x.credits)} credits</span>` : ''}</button>`).join('') : '<p class="hint">No subjects found for this branch and semester.</p>';
    } catch (e) { subj.innerHTML = `<p class="hint">${esc(e.message)}</p>`; }
  }
  br.onchange = sem.onchange = loadSubjects;
  subj.onclick = async (ev) => {
    const b = ev.target.closest('button'); if (!b) return;
    pap.hidden = false; pap.innerHTML = '<p class="hint">Loading papers…</p>';
    try {
      const { items } = await getJSON('/api/catalog/papers?subjectId=' + encodeURIComponent(b.dataset.id));
      if (!items.length) { pap.innerHTML = '<p class="hint">No papers or notes have been uploaded for this subject yet.</p>'; return; }
      pap.innerHTML = '<h3>Choose a paper or notes</h3>' + items.map((x) => `<button type="button" data-p="${esc(x.id)}" data-s="${esc(b.dataset.id)}">${x.kind === 'notes' ? '📘' : '📄'} ${esc(x.title || 'Paper')}${x.merged ? '<span class="sub">Best for paper prediction: all papers merged</span>' : ''}</button>`).join('');
      pap.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    } catch (e) { pap.innerHTML = `<p class="hint">${esc(e.message)}</p>`; }
  };
  pap.onclick = (ev) => { const b = ev.target.closest('button'); if (b) openPaper(b.dataset.p, b.dataset.s); };
  loadSubjects();
}

// ---------- tabs + scope ----------
$('#tabs').addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; showTab(b.dataset.tab); });
function showTab(t) { $$('#tabs button').forEach((x) => x.classList.toggle('on', x.dataset.tab === t)); $$('.panel').forEach((p) => p.classList.toggle('on', p.id === 'p-' + t)); }
$('#scopeBox').addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; S.scope = b.dataset.scope; $$('#scopeBox button').forEach((x) => x.classList.toggle('on', x === b)); });

// ---------- chat ----------
function addBubble(role, text, cls = '') {
  const d = document.createElement('div'); d.className = `bubble ${role} ${cls}`; d.innerHTML = role === 'me' ? esc(text).replace(/\n/g, '<br>') : md(text);
  $('#chatLog').appendChild(d); $('#chatLog').scrollTop = 1e9; return d;
}
async function send(text) {
  text = text.trim(); if (!text) return;
  addBubble('me', text); $('#msg').value = ''; autoGrow();
  const wait = addBubble('ai', ''); wait.innerHTML = '<span class="typing"><i></i><i></i><i></i></span>';
  $('#sendBtn').disabled = true;
  try {
    const r = await api('chat', { message: text, history: S.history.slice(-10), scope: S.scope });
    wait.remove(); addBubble('ai', r.answer, r.in_scope ? '' : 'warn');
    S.history.push({ role: 'user', text }, { role: 'assistant', text: r.in_scope ? r.answer : 'That was outside the syllabus.' });
  } catch (e) { wait.remove(); addBubble('ai', e.message, 'err'); }
  finally { $('#sendBtn').disabled = false; $('#msg').focus(); }
}
$('#composer').addEventListener('submit', (e) => { e.preventDefault(); send($('#msg').value); });
$('#msg').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send($('#msg').value); } });
const autoGrow = () => { const m = $('#msg'); m.style.height = 'auto'; m.style.height = Math.min(m.scrollHeight, 140) + 'px'; };
$('#msg').addEventListener('input', autoGrow);
$('#chips').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) send(b.textContent); });
$('#clearChat').onclick = () => { S.history = []; $('#chatLog').innerHTML = ''; addBubble('ai', 'Chat cleared. What would you like to know?'); };
$('#exportChat').onclick = () => {
  const lines = $$('#chatLog .bubble').map((b) => (b.classList.contains('me') ? '**You:** ' : '**AI:** ') + b.innerText);
  const blob = new Blob([`# ExamPrep AI chat: ${S.session.subject.name}\n\n` + lines.join('\n\n')], { type: 'text/markdown' });
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'examprep-chat.md'; a.click();
};

// ---------- summary / mock / plan ----------
$('#goSummary').onclick = (e) => busy(e.target, async () => { $('#outSummary').innerHTML = md((await api('summary', {})).text); });
$('#goMock').onclick = (e) => busy(e.target, async () => { $('#outMock').innerHTML = md((await api('mock', {})).text); $('#printMock').hidden = false; });
$('#printMock').onclick = () => window.print();
$('#goPlan').onclick = (e) => busy(e.target, async () => { $('#outPlan').innerHTML = md((await api('plan', { days: +$('#planDays').value })).text); });

// ---------- quiz ----------
$('#goQuiz').onclick = (e) => busy(e.target, async () => {
  const r = await api('quiz', { n: +$('#quizN').value, unit: $('#quizUnit').value });
  S.quiz = { qs: r.questions, i: 0, score: 0, wrong: [] }; renderQuiz();
});
function renderQuiz() {
  const z = S.quiz, body = $('#quizBody');
  if (z.i >= z.qs.length) {
    const pct = Math.round((100 * z.score) / z.qs.length);
    body.innerHTML = `<div class="center"><div class="ring" style="--p:${pct}"><span>${z.score}/${z.qs.length}</span></div>
      <p>${pct >= 80 ? 'Excellent! 🎉' : pct >= 50 ? 'Good going. Review the ones you missed.' : 'Keep practising. Read the explanations below.'}</p>
      <button class="btn primary" id="again">New quiz</button></div>` +
      (z.wrong.length ? `<div class="sub">To review</div>` + z.wrong.map((q) => `<div class="pcard"><p>${esc(q.question)}</p><div class="good">✔ ${esc(q.options[q.answer_index])}</div><div class="hint">${esc(q.explanation)}</div></div>`).join('') : '');
    $('#again').onclick = () => { $('#quizBody').innerHTML = '<p class="hint">Press “Start quiz” for a fresh set.</p>'; };
    return;
  }
  const q = z.qs[z.i];
  body.innerHTML = `<div class="qprog"><i style="width:${(100 * z.i) / z.qs.length}%"></i></div>
    <div class="qnum">Question ${z.i + 1} of ${z.qs.length} · Unit ${esc(q.unit)} · Score ${z.score}</div>
    <div class="qtext">${esc(q.question)}</div>
    ${q.options.map((o, k) => `<button class="opt" data-k="${k}"><b>${'ABCD'[k]}</b><span>${esc(o)}</span></button>`).join('')}
    <div id="qfeed"></div>`;
  $$('.opt', body).forEach((b) => (b.onclick = () => {
    const k = +b.dataset.k, ok = k === q.answer_index;
    $$('.opt', body).forEach((x) => { x.disabled = true; if (+x.dataset.k === q.answer_index) x.classList.add('right'); });
    if (!ok) { b.classList.add('wrong'); z.wrong.push(q); } else z.score++;
    $('#qfeed').innerHTML = `<div class="explain"><strong>${ok ? 'Correct!' : 'Not quite.'}</strong> ${esc(q.explanation)}</div><button class="btn primary" id="nextQ">${z.i + 1 === z.qs.length ? 'See result' : 'Next question'}</button>`;
    $('#nextQ').onclick = () => { z.i++; renderQuiz(); };
  }));
}

// ---------- flashcards ----------
$('#goCards').onclick = (e) => busy(e.target, async () => {
  const r = await api('flashcards', { n: +$('#cardsN').value }); S.cards = { cards: r.cards, i: 0, known: new Set() }; renderCards();
});
function renderCards() {
  const c = S.cards, k = c.cards[c.i], body = $('#cardsBody');
  body.innerHTML = `<div class="fc-wrap"><div class="fc" id="fc" tabindex="0"><div class="front"><small>Card ${c.i + 1} of ${c.cards.length} · Unit ${esc(k.unit)}</small><h3>${esc(k.front)}</h3><span class="hint">Click to flip</span></div><div class="back"><small>Answer</small><p>${esc(k.back)}</p></div></div></div>
    <div class="fc-nav"><button class="btn" id="cPrev">←</button><button class="btn" id="cAgain">Again</button><button class="btn primary" id="cKnow">Got it ✓</button><button class="btn" id="cNext">→</button><button class="btn" id="cShuf">Shuffle</button></div>
    <p class="center hint">Known: ${c.known.size} / ${c.cards.length}</p>`;
  const fc = $('#fc'); fc.onclick = () => fc.classList.toggle('flip');
  const go = (d) => { c.i = (c.i + d + c.cards.length) % c.cards.length; renderCards(); };
  $('#cPrev').onclick = () => go(-1); $('#cNext').onclick = () => go(1);
  $('#cAgain').onclick = () => { c.known.delete(c.i); go(1); }; $('#cKnow').onclick = () => { c.known.add(c.i); go(1); };
  $('#cShuf').onclick = () => { c.cards.sort(() => Math.random() - 0.5); c.known.clear(); c.i = 0; renderCards(); };
}
document.addEventListener('keydown', (e) => {
  if (!$('#p-cards').classList.contains('on') || !S.cards || /TEXTAREA|SELECT/.test(e.target.tagName)) return;
  if (e.key === ' ') { e.preventDefault(); $('#fc')?.classList.toggle('flip'); }
  if (e.key === 'ArrowRight') $('#cNext')?.click(); if (e.key === 'ArrowLeft') $('#cPrev')?.click();
});

// ---------- heatmap ----------
let heatScope = 'this';
$('#heatScope').onclick = (e) => { const b = e.target.closest('button'); if (!b) return; heatScope = b.dataset.s; $$('#heatScope button').forEach((x) => x.classList.toggle('on', x === b)); };
$('#goHeat').onclick = (e) => busy(e.target, async () => { renderHeat(await api('heatmap', { scope: heatScope })); });
function renderHeat(h) {
  if (!h.total_marks) { $('#outHeat').innerHTML = '<p class="hint">The AI could not find marks in this paper. Try “All papers”.</p>'; return; }
  const maxT = Math.max(...h.topics.map((t) => t.marks), 1);
  let html = `<div class="stat"><div><b>${h.total_marks}</b><span>Marks counted</span></div><div><b>${h.papers_used}</b><span>${h.papers_used > 1 ? 'Papers' : 'Paper'}</span></div><div><b>${h.topics.length}</b><span>Topics</span></div></div>`;
  html += '<div class="sub">Marks by unit</div>' + h.units.map((u) => `<div class="bar"><span>Unit ${esc(u.unit)}</span><div class="t"><i style="width:0" data-w="${u.pct}"></i></div><em>${u.pct}% · ${u.marks}</em></div>`).join('');
  html += '<div class="sub">Topics ranked by marks (darker = more weight)</div><div class="topics">' +
    h.topics.slice(0, 18).map((t) => `<div class="tile" style="--a:${(0.06 + 0.4 * t.marks / maxT).toFixed(2)}"><b>${esc(t.topic)}</b><span>Unit ${esc(t.unit)} · ${t.marks} marks · ${t.pct}%</span></div>`).join('') + '</div>';
  if (h.exams.length > 1) {
    const top = h.topics.slice(0, 14), maxC = Math.max(...top.flatMap((t) => Object.values(t.by_exam)), 1);
    html += '<div class="sub">Topic × exam (marks)</div><div class="matrix"><table><tr><th>Topic</th>' + h.exams.map((x) => `<th title="${esc(x)}">${esc(short(x))}</th>`).join('') + '</tr>' +
      top.map((t) => `<tr><td>${esc(t.topic)}</td>` + h.exams.map((x) => { const v = t.by_exam[x]; return v ? `<td class="c" style="--a:${(0.15 + 0.7 * v / maxC).toFixed(2)}">${v}</td>` : '<td></td>'; }).join('') + '</tr>').join('') + '</table></div>';
  }
  $('#outHeat').innerHTML = html;
  requestAnimationFrame(() => $$('#outHeat .bar i').forEach((i) => (i.style.width = i.dataset.w + '%')));
}

// ---------- predict ----------
$('#goPredict').onclick = (e) => busy(e.target, async () => {
  const r = await api('predict', {});
  $('#outPredict').innerHTML = `<p class="hint">Based on ${r.papers_used} past paper${r.papers_used > 1 ? 's' : ''}${r.exams.length ? ' (' + r.exams.map((x) => esc(short(x))).join(', ') + ')' : ''}. A guide, not a promise.</p>
    <div class="sub">Chance a topic appears</div>` +
    r.stats.map((t) => `<div class="chance"><span>${esc(t.topic)} <span class="tag">Unit ${esc(t.unit)}</span></span><div class="t"><i style="width:${t.chance}%"></i></div><b>${t.chance}%</b></div>`).join('') +
    '<div class="sub">Likely questions</div>' +
    r.predictions.map((p, i) => `<div class="pcard"><p>${i + 1}. ${esc(p.question)}</p><span class="tag">Unit ${esc(p.unit)}</span><span class="tag">${esc(p.marks)} marks</span><span class="hint">${esc(p.why)}</span></div>`).join('');
});

// ---------- check answer ----------
$('#loadQs').onclick = (e) => busy(e.target, async () => {
  S.qs = (await api('questions', {})).questions; const box = $('#qList'); box.hidden = false;
  box.innerHTML = S.qs.length ? S.qs.map((q, i) => `<div><span><b>${esc(q.qno)}</b> ${esc(q.text)} <em class="hint">(${q.marks} marks)</em></span><button class="btn" data-a="use" data-i="${i}">Answer it</button><button class="btn" data-a="explain" data-i="${i}">Explain</button></div>`).join('') : '<div>No questions found.</div>';
});
$('#qList').onclick = (e) => {
  const b = e.target.closest('button'); if (!b) return; const q = S.qs[+b.dataset.i];
  if (b.dataset.a === 'use') { $('#chkQ').value = `${q.qno}: ${q.text}`; $('#chkA').focus(); }
  else { showTab('chat'); send(`Explain ${q.qno} (${q.text}) step by step and show how to answer it for full marks.`); }
};
$('#goCheck').onclick = (e) => busy(e.target, async () => {
  const q = $('#chkQ').value.trim(), a = $('#chkA').value.trim();
  if (q.length < 3 || a.length < 3) throw new Error('Please write both the question and your answer.');
  const r = await api('check', { question: q, answer: a });
  $('#outCheck').innerHTML = `<div class="ring" style="--p:${r.score * 10}"><span>${r.score}/10</span></div>
    <div class="sub">What you did well</div><ul class="list good">${r.strengths.map((s) => `<li>${esc(s)}</li>`).join('')}</ul>
    <div class="sub">What is missing</div><ul class="list bad">${r.missing.map((s) => `<li>${esc(s)}</li>`).join('')}</ul>
    <div class="sub">Model answer</div><div class="md">${md(r.model_answer)}</div>`;
});

start();
})();
