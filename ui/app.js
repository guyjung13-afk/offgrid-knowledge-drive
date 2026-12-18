const $ = s => document.querySelector(s), el = (t, p = {}, ...k) => { const e = Object.assign(document.createElement(t), p); e.append(...k); return e; };
let state = {}, mapStarted = false;

// Read aloud with the laptop's own voices only, so nothing is sent anywhere.
const voices = () => speechSynthesis.getVoices().filter(v => v.localService && v.lang.startsWith('en'));
function speak(text, btn) {
  if (speechSynthesis.speaking) { speechSynthesis.cancel(); if (btn) btn.textContent = 'Read aloud'; return; }
  const u = new SpeechSynthesisUtterance(text.replace(/\[[\d,\s]+\]/g, '').replace(/[•—]/g, ' ')); const v = voices()[0];
  if (v) u.voice = v; u.rate = 0.95; if (btn) { btn.textContent = 'Stop reading'; u.onend = u.onerror = () => btn.textContent = 'Read aloud'; }
  speechSynthesis.speak(u);
}
const readButton = getText => { const b = el('button', { type: 'button', className: 'read', textContent: 'Read aloud' }); b.onclick = () => speak(getText(), b); return b; };

function show(tab) {
  for (const b of document.querySelectorAll('nav button')) b.setAttribute('aria-selected', b.dataset.tab === tab);
  for (const s of document.querySelectorAll('main>section')) s.hidden = s.id !== tab;
  if (tab === 'maps' && !mapStarted) { mapStarted = true; startMap().catch(e => mapError(e)); }
}
for (const b of document.querySelectorAll('nav button')) b.onclick = () => show(b.dataset.tab);

async function cards() {
  const list = await (await fetch('/api/cards')).json(), box = $('#cardlist'), card = $('#card');
  const open = c => {
    box.hidden = true; card.hidden = false; speechSynthesis.cancel();
    const text = c.blocks.map(b => b.text).join('\n\n');
    card.replaceChildren(el('button', { type: 'button', textContent: '← All emergencies', onclick: () => { card.hidden = true; box.hidden = false; speechSynthesis.cancel(); } }),
      el('h2', { className: 'cardtitle', textContent: c.title }), readButton(() => c.title + '. ' + text),
      ...c.blocks.map(b => el('div', { className: 'block' }, ...b.text.split('\n').map(l => el(/^[•−-]/.test(l) ? 'li' : /^(WARNING|CAUTION|DANGER|Note\.)/.test(l) ? 'strong' : 'p', { textContent: l.replace(/^[•−-]\s*/, '') })),
        el('p', { className: 'fine' }, 'From ', docLink({ title: b.source, link: b.link, page: b.page })))));
    window.scrollTo(0, 0);
  };
  box.replaceChildren(...list.map(c => el('button', { type: 'button', className: 'cardbtn', textContent: c.title, onclick: () => open(c) })));
}

async function poll() {
  try {
    state = await (await fetch('/api/status')).json(); const s = state.services; $('#status').dataset.state = s.chat; $('#mic').hidden = s.voice !== 'ready';
    $('#status').textContent = s.chat === 'ready' ? 'Assistant ready' : s.chat === 'loading' ? 'Assistant is loading. Library and maps work now.' : 'Assistant is off. Library and maps still work.';
  } catch { $('#status').dataset.state = 'off'; $('#status').textContent = 'Stopped. Double-click START on the drive to open it again.'; }
  setTimeout(poll, state.services?.chat === 'ready' ? 10000 : 2000);
}

const openDoc = href => { show('library'); $('#readerhint').hidden = true; const f = $('#reader'); f.hidden = false; f.src = href; };
const docLink = p => { const a = el('a', { href: p.link, textContent: p.title + (p.section ? ': ' + p.section : '') + (p.page ? `, page ${p.page}` : '') }); a.onclick = e => { if (!e.ctrlKey && !e.metaKey) { e.preventDefault(); openDoc(p.link); } }; return a; };

// Small safe renderer: builds DOM nodes, never HTML strings, so document text can't inject markup.
function inline(text, sources) {
  return text.split(/(\*\*[^*]+\*\*|\[[\d,\s]+\])/).map(t => {
    if (/^\*\*/.test(t)) return el('strong', { textContent: t.slice(2, -2) });
    if (!/^\[[\d,\s]+\]$/.test(t)) return t;
    const s = el('span'); t.match(/\d+/g).forEach(n => { const p = sources[n - 1]; if (!p) return s.append(`[${n}]`); const a = docLink(p); a.textContent = `[${n}]`; a.title = p.title; s.append(a); }); return s;
  });
}
function render(text, sources) {
  const box = document.createDocumentFragment(); let list = null;
  for (const line of text.split('\n')) {
    const m = line.match(/^\s*(?:(\d+)[.)]|[-*•])\s+(.*)/);
    if (m) { const tag = m[1] ? 'OL' : 'UL'; if (list?.tagName !== tag) { list = el(tag); if (m[1]) list.start = +m[1]; box.append(list); } list.append(el('li', {}, ...inline(m[2], sources))); }
    else if (line.trim()) { list = null; box.append(el('p', {}, ...inline(line.replace(/^#+\s*/, ''), sources))); }
  }
  return box;
}

async function ask(q) {
  let sources = [], text = ''; const note = $('#note'), out = $('#text');
  $('#answer').hidden = false; $('#go').disabled = true; note.className = ''; note.textContent = 'Searching the library…'; out.replaceChildren(); $('#sources').replaceChildren();
  const on = {
    sources: d => { sources = d.passages; $('#sources').replaceChildren(...sources.map(p => el('li', {}, docLink(p), el('p', { textContent: p.text })))); note.textContent = sources.length ? 'Sources found. Writing an answer, which can take a minute. You can open a source now.' : ''; },
    token: d => { text += d.t; out.replaceChildren(render(text, sources)); },
    picked: d => { note.textContent = `Reading source${d.cards.length > 1 ? 's' : ''} ${d.cards.join(', ')}…`; [...$('#sources').children].forEach((li, i) => li.classList.toggle('unused', !d.cards.includes(i + 1))); },
    done: d => {
      out.replaceChildren(render(d.text, sources)); note.className = d.grounded ? '' : 'warn';
      note.textContent = !d.grounded ? 'No source on this drive answers that. The closest pages found are listed below.' : 'Every line below was matched to the source it cites. Open the source to confirm before you act.' + (d.removed ? ` ${d.removed} line${d.removed > 1 ? 's were' : ' was'} left out because the source didn't back ${d.removed > 1 ? 'them' : 'it'} up, so check the source for the full steps.` : '');
      const quotes = d.lines.filter(l => l.ok && l.quote);
      if (d.grounded) out.prepend(readButton(() => d.text));
      const send = (verdict, msg) => fetch('/api/feedback', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ q, verdict, answer: d.text, cited: d.cited, sources: sources.map(s => `${s.title} ${s.page || s.section || ''}`) }) })
        .then(r => r.json()).then(r => fb.replaceChildren(r.saved ? msg : 'Could not save that note.')).catch(() => fb.replaceChildren('Could not save that note.'));
      const fb = el('p', { className: 'fine' }, 'Was this useful? ', el('button', { type: 'button', textContent: 'Yes', onclick: () => send('good', 'Thanks, noted.') }), ' ',
        el('button', { type: 'button', textContent: 'No, wrong or missing', onclick: () => send('bad', 'Noted. This question goes on the list to fix.') }));
      out.append(fb);
      if (quotes.length) out.append(el('details', {}, el('summary', { textContent: 'Show the source wording' }), ...quotes.map(l => el('blockquote', { textContent: `[${l.quote_source}] ${l.quote}` }))));
      [...$('#sources').children].forEach((li, i) => li.classList.toggle('unused', !d.cited.includes(i + 1)));
    },
    error: d => { note.className = 'warn'; note.textContent = d.text; }
  };
  try {
    const r = await fetch('/api/ask', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ q }) });
    const rd = r.body.pipeThrough(new TextDecoderStream()).getReader(); let buf = '', finished = false;
    for (;;) {
      const { value, done } = await rd.read(); if (done) break; buf += value;
      for (let i; (i = buf.indexOf('\n\n')) >= 0; buf = buf.slice(i + 2)) { const [, ev, data] = buf.slice(0, i).match(/^event: (\w+)\ndata: (.*)$/s); on[ev](JSON.parse(data)); finished ||= ev === 'done' || ev === 'error'; }
    }
    if (!finished) throw 0;
  } catch { on.error({ text: 'The answer was cut off. Ask again, or open a source below.' }); }
  $('#go').disabled = false;
}
$('#askform').onsubmit = e => { e.preventDefault(); const q = $('#q').value.trim(); if (q) ask(q); };
$('#q').onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); if (!$('#go').disabled) $('#askform').requestSubmit(); } };
// Speak a question: record from the microphone on this laptop, turn it into 16 kHz WAV here, and send it only to the drive's own voice model.
let rec = null;
async function startRec() {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
  const ctx = new AudioContext(), src = ctx.createMediaStreamSource(stream), node = ctx.createScriptProcessor(4096, 1, 1), chunks = [];
  node.onaudioprocess = e => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  src.connect(node); node.connect(ctx.destination);
  rec = { stream, ctx, node, chunks, rate: ctx.sampleRate, t: Date.now() };
}
function wav(chunks, rate) {
  const all = new Float32Array(chunks.reduce((n, c) => n + c.length, 0)); let o = 0; for (const c of chunks) { all.set(c, o); o += c.length; }
  const step = rate / 16000, n = Math.floor(all.length / step), buf = new DataView(new ArrayBuffer(44 + n * 2));
  const str = (i, t) => [...t].forEach((ch, k) => buf.setUint8(i + k, ch.charCodeAt(0)));
  str(0, 'RIFF'); buf.setUint32(4, 36 + n * 2, true); str(8, 'WAVEfmt '); buf.setUint32(16, 16, true); buf.setUint16(20, 1, true); buf.setUint16(22, 1, true);
  buf.setUint32(24, 16000, true); buf.setUint32(28, 32000, true); buf.setUint16(32, 2, true); buf.setUint16(34, 16, true); str(36, 'data'); buf.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) buf.setInt16(44 + i * 2, Math.max(-1, Math.min(1, all[Math.floor(i * step)])) * 0x7fff, true);
  let bin = ''; const bytes = new Uint8Array(buf.buffer); for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000)); return btoa(bin);
}
$('#mic').onclick = async () => {
  const mic = $('#mic'), note = $('#micnote'); note.hidden = false;
  if (!rec) {
    try { await startRec(); mic.textContent = 'Stop'; mic.setAttribute('aria-pressed', 'true'); note.textContent = 'Listening… press Stop when you are done.'; }
    catch { note.textContent = 'The microphone is not available. Check that the browser may use it, or type your question.'; }
    return;
  }
  const { stream, ctx, node, chunks, rate } = rec; rec = null; node.disconnect(); stream.getTracks().forEach(t => t.stop()); ctx.close();
  mic.textContent = 'Speak'; mic.setAttribute('aria-pressed', 'false'); mic.disabled = true; note.textContent = 'Writing down what you said…';
  try {
    const r = await (await fetch('/api/transcribe', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ wav: wav(chunks, rate) }) })).json();
    if (r.text) { $('#q').value = r.text; note.textContent = 'Check the words, then press Ask.'; $('#q').focus(); } else note.textContent = 'Could not make that out. Try again, or type your question.';
  } catch { note.textContent = 'Could not make that out. Try again, or type your question.'; }
  mic.disabled = false;
};

$('#examples').append(...['How do I treat a burn?', 'How do I make water safe to drink?', 'Which parts of a cattail can I eat?', 'How long do I process canned green beans?'].map(t => el('button', { type: 'button', textContent: t, onclick: () => { if ($('#go').disabled) return; $('#q').value = t; ask(t); } })));

$('#libform').onsubmit = async e => {
  e.preventDefault(); const q = $('#lq').value.trim(), hits = $('#hits'); if (!q) { hits.replaceChildren(); return; }
  hits.textContent = 'Searching…';
  try { const r = await (await fetch('/api/search?q=' + encodeURIComponent(q))).json(); hits.replaceChildren(el('h2', { textContent: r.length ? `Results for “${q}”` : `Nothing found for “${q}”` }), ...r.map(p => el('div', { className: 'hit' }, docLink(p), el('p', { textContent: p.text })))); }
  catch { hits.textContent = 'Search failed. Try again.'; }
};
async function shelf() {
  const s = await (await fetch('/api/shelf')).json(), kiwix = (state.kiwix || 'http://127.0.0.1:8461') + '/content/', names = { encyclopedia: 'Encyclopedias', medical: 'Medical', survival: 'Survival', plants: 'Plants, harvest and canning', reference: 'Radio and reference' };
  for (const [c, n] of Object.entries(names)) { const it = s.filter(x => x.category === c); if (it.length) $('#shelf').append(el('h2', { textContent: n }), el('ul', {}, ...it.map(x => el('li', {}, docLink({ title: x.title, link: x.zim ? kiwix + x.zim : x.link }))))); }
}

const mapError = e => { console.error(e); $('#maperr').hidden = false; $('#maperr').textContent = 'The map could not load. The rest of the drive still works.'; };
async function startMap() {
  const ml = await import('/ui/vendor/maplibre-gl.mjs'); ml.setWorkerUrl('/ui/vendor/maplibre-gl-worker.mjs');
  const load = src => new Promise((ok, no) => document.head.append(el('script', { src, onload: ok, onerror: no })));
  await load('/ui/vendor/pmtiles.js'); await load('/ui/vendor/basemaps.js');
  const region = new pmtiles.PMTiles(location.origin + '/maps/region-z10.pmtiles'), texas = new pmtiles.PMTiles(location.origin + '/maps/texas-z15.pmtiles');
  // Up to zoom 10 tiles come from the regional file, above that from the Texas file. A missing tile is an
  // error, which makes MapLibre keep showing the enlarged highway-level tile outside Texas.
  ml.addProtocol('offgrid', async (req, abort) => {
    const [z, x, y] = req.url.match(/(\d+)\/(\d+)\/(\d+)$/).slice(1).map(Number);
    const t = await (z <= 10 ? region : texas).getZxy(z, x, y, abort.signal); if (!t) throw new Error('outside map area'); return { data: t.data };
  });
  const flavor = 'light';  // always light: labels stay readable on a dim screen
  const map = new ml.Map({ container: 'map', center: [-98.5, 31.2], zoom: 5.4, minZoom: 4, maxZoom: 18, maxBounds: [[-114, 21], [-84, 40]], attributionControl: { compact: false }, style: {
    version: 8, glyphs: location.origin + '/ui/vendor/fonts/{fontstack}/{range}.pbf', sprite: `${location.origin}/ui/vendor/sprites/v4/${flavor}`,
    sources: { protomaps: { type: 'vector', tiles: ['offgrid://{z}/{x}/{y}'], maxzoom: 15, attribution: '© OpenStreetMap contributors, Protomaps' } },
    layers: basemaps.layers('protomaps', basemaps.namedFlavor(flavor), { lang: 'en' }) } });
  map.addControl(new ml.NavigationControl(), 'bottom-right'); map.addControl(new ml.ScaleControl({ unit: 'imperial' }));
  $('#jump').append(...[['Houston', -95.37, 29.76, 13], ['Austin', -97.74, 30.27, 13], ['San Antonio', -98.49, 29.42, 13], ['Dallas', -96.8, 32.78, 13], ['El Paso', -106.49, 31.76, 13], ['All Texas', -98.5, 31.2, 5.4]].map(([n, x, y, z]) => el('button', { textContent: n, onclick: () => map.jumpTo({ center: [x, y], zoom: z }) })));
  window.offgridMap = map;
}
poll(); shelf().catch(() => {}); cards().catch(() => { $('#cardlist').textContent = 'The emergency cards could not load. The Library tab still works.'; });
