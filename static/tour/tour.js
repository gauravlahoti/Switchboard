/* The Switchboard tour: a recorded run, replayed through the console itself.
 *
 * Nothing here is drawn separately. The page is a pure function of run events (see onEvent in
 * index.html), so the tour feeds it the events of a REAL recorded run and the workflow graph
 * lights up exactly as it did live. A guide explains each step as it happens.
 *
 * Pieces
 *   - recordings/<slug>.json   real runs, each event stamped with t (ms since the run began)
 *   - static/tour/tour.json    the beats: what to say, and which event ends each beat
 *   - one virtual clock        releases recorded events in order; pauses with the tour
 *   - the narrator             a clip per beat if present (static/tour/audio), else a timer
 *
 * A beat plays the run forward to its `until` event while the narration plays, then holds
 * until the narration is done. Fast steps are slowed so each is seen, and a long wait for a
 * model is skipped with a visible note that says how long it was. Recorded numbers are never
 * changed: the timings on screen are the real ones from the recording.
 */
(() => {
  'use strict';

  const $ = id => document.getElementById(id);
  // ?pace=5 plays the narration timer five times faster. For checking the tour, not for visitors.
  const PACE = Math.max(1, Number(new URLSearchParams(location.search).get('pace')) || 1);
  // ?audio=draft plays the placeholder voice (static/tour/audio-draft, local only) to check timing.
  const AUDIO_DIR = new URLSearchParams(location.search).get('audio') === 'draft' ? '/static/tour/audio-draft' : '/static/tour/audio';
  const WORDS_PER_SECOND = 2.6;     // silent beats: how long a caption stays up
  const MIN_BEAT_MS = 2200;
  const SLOWEST = 0.12;             // never slow a fast step below this share of real time
  const FASTEST = 8;                // nor run a slow one (a long model wait) faster than this
  const FILL = 0.7;                 // a beat's events spread over this share of its narration
  const APPROVAL_CLICK_GAP_MS = 900;

  let tour = null;
  const recs = {};
  let manifest = {};
  let muted = false;
  try { muted = localStorage.getItem('sbTourMuted') === '1'; } catch { /* storage can be blocked */ }

  const S = {
    active: false, playing: false, beat: -1,
    cut: 'highlight', seq: [],   // which cut is playing, and its beats in order
    cur: null,                 // { slug, rec, idx, vt }
    target: -1, speed: 1, blocked: 0,
    narr: null, audio: null, hold: false, finished: false,
    last: 0, raf: 0, note: '', noteUntil: 0,
  };

  // ---------------------------------------------------------------- loading

  async function getJson(url, optional) {
    const res = await fetch(url);
    if (!res.ok) { if (optional) return null; throw new Error(url + ' ' + res.status); }
    return res.json();
  }

  // The welcome card waits on this, so nothing in it runs one after another that could run at once:
  // tour.json and the manifest are preloaded by the page head, and the recordings start as soon as
  // tour.json names them. One shared promise, so the card and a quick tap never fetch twice.
  let loading = null;
  function load() {
    if (tour) return Promise.resolve();
    if (!loading) loading = (async () => {
      const [t, m] = await Promise.all([getJson('/static/tour/tour.json'), getJson(AUDIO_DIR + '/manifest.json', true)]);
      const slugs = [...new Set(t.beats.map(b => b.run).filter(Boolean))];
      await Promise.all(slugs.map(async s => { recs[s] = await getJson('/api/recording/' + s); }));
      manifest = m || {}; tour = t;
    })().catch(err => { loading = null; throw err; });
    return loading;
  }

  // ---------------------------------------------------------------- cues

  /** Index in rec.events of the event a cue names. "start" is -1 (before anything), "end" the last. */
  function cueIndex(rec, cue) {
    if (!cue || cue === 'start') return -1;
    if (cue === 'end') return rec.events.length - 1;
    const [spec, nth] = cue.split('#');
    const [type, node] = spec.split(':');
    let want = Number(nth || 1);
    for (let i = 0; i < rec.events.length; i++) {
      const e = rec.events[i];
      if (e.type === type && (!node || e.node === node || e.name === node)) { if (--want === 0) return i; }
    }
    return rec.events.length - 1; // a cue that never fired: play to the end rather than hang
  }

  // ---------------------------------------------------------------- replaying a run

  function clearStage() {
    thread.innerHTML = '';
  }

  function beginRun(slug) {
    const rec = recs[slug];
    if (es) { es.close(); es = null; }
    replaying = true; runToken++; running = true;
    restoreMe(); clearStage();
    me = rec.profile; renderMe(); renderMenu();
    resetGraph(); resetStats();
    turn = newTurn(rec.text); t0 = Date.now(); tJev = 0; jevMs = 0; turn.runId = 'replay-' + slug;
    S.cur = { slug, rec, idx: 0, vt: 0 };
  }

  function stageApproval(ev) {
    // The recorded click, shown as it was made: switch to the approver, then approve or decline.
    const card = turn && turn.apv && turn.apv[ev.id], row = card && card.querySelector('.apv-row');
    S.blocked++;
    const done = () => { S.blocked--; };
    if (!row) return done();
    const sw = row.querySelector('.apv-btn[data-act="switch"]');
    if (sw) sw.click();
    setTimeout(() => {
      const yes = document.querySelector(`.apv-row[data-id="${ev.id}"] .apv-btn[data-act="decide"][data-a="${ev.approve ? 1 : 0}"]`);
      if (yes) yes.click();
      setTimeout(done, 300);
    }, APPROVAL_CLICK_GAP_MS);
  }

  function dispatch(ev, instant) {
    if (ev.type === 'approval_input') { if (!instant) stageApproval(ev); return; }
    if (ev.type === 'approval_refused') return;
    onEvent(ev);
  }

  /** Apply every event up to and including index `upto` at once (used to jump between beats). */
  function fastForward(upto) {
    const c = S.cur;
    while (c.idx <= upto && c.idx < c.rec.events.length) { const e = c.rec.events[c.idx++]; c.vt = e.t; dispatch(e, true); }
  }

  // ---------------------------------------------------------------- the narrator

  function wordsOf(text) { return text.trim().split(/\s+/).length; }

  function narrate(beat) {
    stopAudio();
    const ms = Math.max(MIN_BEAT_MS, (wordsOf(beat.say) / WORDS_PER_SECOND) * 1000 + 400) / PACE;
    const clip = manifest[beat.id];
    S.narr = { ms, left: ms, clip: !!clip, done: false };
    if (clip && !muted) {
      const a = new Audio(`${AUDIO_DIR}/${beat.id}.mp3?v=${clip.v || 1}`);
      S.audio = a; hear(a);
      S.narr.ms = S.narr.left = ((clip.seconds || ms / 1000) * 1000) + 250;
      a.addEventListener('ended', () => { if (S.audio === a) S.narr.done = true; });
      a.addEventListener('error', () => { if (S.audio === a) { S.audio = null; } }); // fall back to the timer
      if (S.playing) a.play().catch(() => { if (S.audio === a) S.audio = null; });
    }
  }

  // Every clip is tracked: a stale play() rejection used to null S.audio while a newer clip was
  // playing, so Exit could not find it and the voice carried on.
  const clips = new Set();
  function stopAudio() { clips.forEach(a => a.pause()); clips.clear(); if (S.audio) { S.audio.pause(); S.audio = null; } }

  // ---------------------------------------------------------------- beats

  // ---------------------------------------------------------------- the highlight
  // One thin ring round whatever is being explained: the graph node, and the Jev, Gemini or cost
  // tile when the step is about time or money. No dimming, no glow. Drawn as HTML over the page so
  // it looks the same in every browser (Safari draws no CSS filters on SVG), and followed every
  // frame, so it keeps up when a node is dragged, the graph is zoomed or the page scrolls.
  const PAD = 12;
  const rings = []; let slots = [];
  S.spotIds = null;

  function spot(ids) { S.spotIds = ids ? [].concat(ids) : null; }

  /** What to frame, and how round its corners are. A graph node is framed by its card alone: the
   *  node group also holds the timing chip and the check badge, which stick out and would pull the
   *  ring off-centre. */
  function targets() {
    const out = [];
    (S.spotIds || []).forEach(id => {
      const el = $(id); if (!el) return;
      // A tile is ringed just inside its edge: the tiles touch, so an outer ring would run into its neighbour and spill over the page below.
      const tile = el.tagName === 'OUTPUT' ? el.closest('.metric') : (el.classList && el.classList.contains('metric') ? el : null);
      if (tile) { out.push({ el: tile, r: 12, pad: -3 }); return; }
      const card = el.querySelector && el.querySelector('rect.card');
      out.push(card ? { el: card, r: 28, pad: PAD } : { el, r: 14, pad: PAD });   // the card's own corners are 16, plus the padding
    });
    return out.filter(t => t.el && t.el.isConnected);
  }

  function drawSpot(dt) {
    const ts = S.active ? targets() : [];
    const want = ts.map(t => {
      const r = t.el.getBoundingClientRect();
      return { x: r.left - t.pad, y: r.top - t.pad, w: r.width + t.pad * 2, h: r.height + t.pad * 2, r: t.r };
    });
    // Ease toward the target so the ring glides from one step to the next.
    const k = 1 - Math.exp(-Math.min(dt, 100) / 90);
    slots = want.map((w, i) => {
      const c = slots[i] || slots[0] || w;
      return { x: c.x + (w.x - c.x) * k, y: c.y + (w.y - c.y) * k, w: c.w + (w.w - c.w) * k, h: c.h + (w.h - c.h) * k, r: w.r };
    });
    while (rings.length < slots.length) { const d = document.createElement('div'); d.className = 'tour-ring'; document.body.appendChild(d); rings.push(d); }
    rings.forEach((d, i) => {
      const c = slots[i]; d.hidden = !c; if (!c) return;
      d.style.cssText = `left:${c.x}px;top:${c.y}px;width:${c.w}px;height:${c.h}px;border-radius:${c.r}px`;
    });
  }

  function clearSpot() { S.spotIds = null; slots = []; rings.forEach(d => { d.hidden = true; }); }

  // ---------------------------------------------------------------- the voice orb

  /** The orb listens to the real voice: each clip is routed through one analyser, and its
   *  frequencies shape the ring. The audio context is made on the first click (a browser allows
   *  sound only after one); without it the orb still moves, on a gentle rhythm. */
  function hear(a) {
    clips.add(a);
    try {
      if (!S.ac) { S.ac = new (window.AudioContext || window.webkitAudioContext)(); S.an = S.ac.createAnalyser(); S.an.fftSize = 128; S.an.connect(S.ac.destination); }
      if (S.ac.state === 'suspended') S.ac.resume().catch(() => {});
      S.ac.createMediaElementSource(a).connect(S.an);
    } catch { S.an = null; }
  }
  const bins = new Uint8Array(64);
  const pings = [];           // waves on their way out: when, how strong, how high the voice was
  let lastPing = 0, smooth = 0.05, slow = 0.05, lastWord = -2;
  /** A glowing orb that sends waves out as it speaks. The waves are the voice: one leaves on each
   *  rise in loudness (a syllable, a word), its strength is how loud that moment was, and its
   *  speed and tightness follow the pitch, so a stressed word goes out hard and a low, calm one
   *  rolls out slowly. In a pause nothing is sent. Muted, the same shape follows the words. */
  function drawOrb(time) {
    const cv = $('g-orb'); if (!cv) return;
    const g = cv.getContext('2d'), size = cv.width, mid = size / 2;
    const color = getComputedStyle(cv).color;
    g.clearRect(0, 0, size, size);
    const talking = S.active && S.playing && S.narr && !S.narr.done;
    let loud = 0, pitch = 0.4, heard = false;
    if (S.an && S.audio && !S.audio.paused) {
      S.an.getByteFrequencyData(bins);
      let sum = 0, wsum = 0;
      for (let i = 0; i < 28; i++) { const v = bins[i] / 255; sum += v; wsum += v * i; }
      if (sum > 0.01) { heard = true; loud = Math.min(1, (sum / 28) * 1.35); pitch = Math.min(1, (wsum / sum) / 14); }
    }
    if (!heard) {                                   // muted or blocked: follow the words instead
      if (talking && S.lit !== lastWord) { lastWord = S.lit; slow = 0.9; }
      loud = talking ? Math.max(0, slow) * (0.7 + 0.3 * Math.sin(time / 90)) : 0; slow *= 0.93;
      if (talking && S.lit >= 0 && loud > 0.3 && time - lastPing > 160) { pings.push({ t: time, s: loud, p: 0.4 }); lastPing = time; }
    } else if (loud > 0.2 && loud > smooth * 1.18 && time - lastPing > 130) {
      pings.push({ t: time, s: loud, p: pitch }); lastPing = time;    // a rise in the voice: send a wave
    }
    smooth += (loud - smooth) * 0.35;
    const idle = !talking && time - lastPing > 2600;
    if (idle) { pings.push({ t: time, s: 0.25, p: 0.3 }); lastPing = time; }
    const core = size * 0.16 + smooth * size * 0.08;
    g.shadowColor = color;
    for (let i = pings.length - 1; i >= 0; i--) {
      const w = pings[i], life = 1500 + (1 - w.p) * 1000, p = (time - w.t) / life;
      if (p >= 1) { pings.splice(i, 1); continue; }
      const e = 1 - Math.pow(1 - p, 2);
      g.globalAlpha = Math.pow(1 - p, 1.4) * Math.min(1, 0.35 + w.s);
      g.strokeStyle = color; g.lineWidth = (2 + w.s * 7) * (1 - p) + 1; g.shadowBlur = 6 + w.s * 8;
      g.beginPath(); g.arc(mid, mid, core * 1.2 + e * (mid * (0.74 + w.s * 0.2) - core * 1.2), 0, Math.PI * 2); g.stroke();
    }
    g.shadowBlur = 0;
    const halo = g.createRadialGradient(mid, mid, core * 0.8, mid, mid, Math.min(mid - 1, core * 2));
    halo.addColorStop(0, color); halo.addColorStop(1, 'rgba(0,0,0,0)');
    g.globalAlpha = 0.1 + smooth * 0.3; g.fillStyle = halo; g.beginPath(); g.arc(mid, mid, Math.min(mid - 1, core * 2), 0, Math.PI * 2); g.fill();
    g.globalAlpha = 0.92; g.shadowBlur = 12 + smooth * 18;
    const fill = g.createRadialGradient(mid - core * 0.35, mid - core * 0.4, core * 0.08, mid, mid, core);
    fill.addColorStop(0, '#ffffff'); fill.addColorStop(0.35, '#a8f0e3'); fill.addColorStop(0.8, color); fill.addColorStop(1, color);
    g.fillStyle = fill; g.beginPath(); g.arc(mid, mid, core, 0, Math.PI * 2); g.fill(); g.shadowBlur = 0;
  }

  /** On a phone the graph is bigger than its pane and the metric row scrolls sideways, so each step
   *  brings what it talks about into view: the node centred in the graph, the stat tile into the row. */
  function framePhone(ids) {
    if (!matchMedia('(max-width: 900px)').matches || !ids || (isPhone() && !document.body.classList.contains('m-graph'))) return;
    const first = $([].concat(ids)[0]); if (!first) return;
    setTimeout(() => {
      const card = first.querySelector && first.querySelector('rect.card');
      if (card) {
        const sc = document.querySelector('.graph-scroll'); if (!sc) return;
        const r = card.getBoundingClientRect(), b = sc.getBoundingClientRect();
        sc.scrollBy({ left: r.left + r.width / 2 - (b.left + b.width / 2), top: r.top + r.height / 2 - (b.top + b.height / 2), behavior: 'smooth' });
      } else {
        const tile = first.closest && first.closest('.metric');
        if (tile) tile.scrollIntoView({ block: 'nearest', inline: 'center', behavior: 'smooth' });
      }
    }, 80);
  }

  /** The caption, one span per word, so the word being spoken can be lit as the voice reaches it.
   *  `say` is what is spoken; `text` is what is shown, when they differ. */
  function renderSay(beat) {
    const el = $('g-say'); el.textContent = '';
    const box = document.createElement('span'); box.className = 'g-words';
    (beat.text || beat.say).split(/\s+/).forEach((w, k, all) => {
      const s = document.createElement('span'); s.className = 'gw'; s.textContent = w; box.appendChild(s);
      if (k < all.length - 1) box.appendChild(document.createTextNode(' '));
    });
    el.appendChild(box); S.words = box.querySelectorAll('.gw'); S.lit = -2;
  }

  /** Light the word being spoken: by the clip's own clock when it plays, else by the same share of
   *  the clip's length the timer has used. Words before it read as spoken, after it as to come. */
  function follow() {
    const beat = S.seq && S.seq[S.beat], clip = beat && manifest[beat.id], ends = clip && clip.w;
    if (!S.words || !S.words.length || !S.narr) return;
    let t;
    if (S.audio) t = S.audio.currentTime;
    else if (ends && S.narr.ms) t = (1 - S.narr.left / S.narr.ms) * (clip.seconds || 0);
    else t = (1 - S.narr.left / S.narr.ms) * (clip ? clip.seconds : 1);
    let k;
    if (S.narr.done) k = S.words.length;
    else if (ends && ends.length === S.words.length) { k = ends.findIndex(e => e > t); if (k < 0) k = S.words.length - 1; }
    else k = Math.min(S.words.length - 1, Math.floor(Math.max(0, t) / Math.max(0.1, (clip ? clip.seconds : S.narr.ms / 1000)) * S.words.length));
    if (k === S.lit) return;
    S.lit = k;
    S.words.forEach((w, j) => { w.className = j < k ? 'gw spoken' : j === k ? 'gw now' : 'gw'; });
    // On a phone the caption is a two-line strip of running titles: keep the word being said in view.
    if (isPhone() && S.words[k]) { const sc = $('g-say'), w = S.words[k]; sc.scrollTo({ top: Math.max(0, w.offsetTop - sc.clientHeight / 2 + w.offsetHeight / 2), behavior: 'smooth' }); }
  }

  function showBeat(i) {
    const beat = S.seq[i];
    $('g-title').textContent = beat.title || '';
    renderSay(beat);
    document.querySelectorAll('#g-ticks li').forEach((li, k) => { li.className = k < i ? 'done' : k === i ? 'now' : ''; });
    spot(beat.spot || null);
    framePhone(beat.spot); updateStep();
    const chip = document.querySelector('.id-btn'); if (chip) chip.classList.toggle('tour-pulse', beat.pulse === 'me');   // the header chip says who is asking
  }

  /** Make the stage look as it should at the START of beat i, then begin it. */
  function gotoBeat(i, opts = {}) {
    if (i < 0) i = 0;
    if (i >= S.seq.length) return finish();
    const beat = S.seq[i], prevSame = [];
    for (let k = 0; k < i; k++) if (S.seq[k].run === beat.run && beat.run) prevSame.push(k);
    S.finished = false; $('guide').classList.remove('g-done');
    S.beat = i;
    if (beat.run) {
      const sameRunAsNow = S.cur && S.cur.slug === beat.run && opts.sequential;
      if (!sameRunAsNow) {
        beginRun(beat.run);
        // Jump to where the previous beat of this run left off.
        if (prevSame.length) fastForward(cueIndex(S.cur.rec, S.seq[prevSame[prevSame.length - 1]].until));
      }
      S.target = cueIndex(S.cur.rec, beat.until);
      const windowMs = S.target >= S.cur.idx ? S.cur.rec.events[S.target].t - S.cur.vt : 0;
      narrate(beat);
      // Slow a fast step so it is seen; leave a long one at real speed (idle waits are skipped below).
      S.speed = windowMs > 0 ? Math.min(FASTEST, Math.max(SLOWEST, windowMs / (S.narr.ms * FILL))) : 1;
    } else {
      if (!opts.sequential || S.cur) { replaying = false; running = false; clearStage(); resetGraph(); resetStats(); $('wf').classList.remove('running'); S.cur = null; }
      S.target = -1; S.speed = 1; narrate(beat);
      if (!thread.querySelector('#welcome')) thread.appendChild(welcomeCard(S.cut));
    }
    showBeat(i);
    S.hold = false;
    if (S.playing && S.audio) { const a = S.audio; a.play().catch(() => { if (S.audio === a) S.audio = null; }); }
  }

  function finish() {
    S.finished = true; S.playing = false; stopAudio();
    $('g-title').textContent = 'That is the whole run';
    $('g-say').textContent = tour.outro || 'That is Switchboard.';
    $('guide').classList.add('g-done'); setPlayLabel(); spot(null);
  }

  // ---------------------------------------------------------------- the clock

  function tick(now) {
    S.raf = requestAnimationFrame(tick);
    const dt = Math.min(100, now - S.last); S.last = now;
    if (isPhone()) clearSpot(); else drawSpot(dt); drawOrb(now); if (isPhone() && now - (S.lastStep || 0) > 250) { S.lastStep = now; updateStep(); } if (S.active && !S.finished) follow();
    if (!S.active || !S.playing || S.finished) return;
    if (S.note && now > S.noteUntil) { S.note = ''; $('g-note').textContent = ''; }
    const c = S.cur;

    // The narration timer runs on its own (a clip ends by itself).
    if (S.narr && !S.narr.done && !S.audio) { S.narr.left -= dt; if (S.narr.left <= 0) S.narr.done = true; }
    if (S.audio && S.audio.ended) S.narr.done = true;

    let reached = true;
    if (c && S.target >= c.idx) {
      reached = false;
      if (!S.blocked) {
        c.vt += dt * S.speed;
        while (c.idx <= S.target && c.rec.events[c.idx].t <= c.vt && !S.blocked) {
          dispatch(c.rec.events[c.idx++], false);
        }
        reached = c.idx > S.target;
      }
    }
    if (reached && S.narr && S.narr.done && !S.blocked) {
      if (S.beat >= S.seq.length - 1) finish(); else gotoBeat(S.beat + 1, { sequential: true });
    }
  }

  function flash(text) { S.note = text; S.noteUntil = performance.now() + 3200; $('g-note').textContent = text; }

  // ---------------------------------------------------------------- controls

  function setPlayLabel() {
    const b = $('g-play');
    const label = S.finished ? 'Replay the tour' : S.playing ? 'Pause (space)' : 'Play (space)';
    b.setAttribute('aria-label', label); b.dataset.tip = label; b.removeAttribute('title');
    b.dataset.state = S.finished ? 'replay' : S.playing ? 'pause' : 'play';
  }

  function play() { if (S.finished) return restart(); S.playing = true; if (S.audio) S.audio.play().catch(() => {}); setPlayLabel(); }
  function pause() { S.playing = false; if (S.audio) S.audio.pause(); setPlayLabel(); }
  function toggle() { S.playing ? pause() : play(); }
  function restart() { S.finished = false; S.playing = true; setPlayLabel(); gotoBeat(0); }
  function prev() { S.playing = true; setPlayLabel(); gotoBeat(Math.max(0, S.beat - (S.narr && S.narr.left < S.narr.ms - 1500 ? 0 : 1))); }
  function next() { S.playing = true; setPlayLabel(); if (S.beat >= S.seq.length - 1) finish(); else gotoBeat(S.beat + 1); }

  function setMuted(m) {
    muted = m; try { localStorage.setItem('sbTourMuted', m ? '1' : '0'); } catch { /* ignore */ }
    $('g-mute').setAttribute('aria-pressed', String(m)); $('g-mute').dataset.tip = m ? 'Sound off, turn on (m)' : 'Sound on, mute (m)'; $('g-mute').dataset.on = m ? '0' : '1';
    if (m) stopAudio();
    else if (S.active && !S.audio && S.narr && S.narr.clip && !S.narr.done) resumeVoice();
  }

  /** Unmuting mid-line: pick the voice up from where the words are now, instead of waiting for the next step. */
  function resumeVoice() {
    const beat = S.seq && S.seq[S.beat], clip = beat && manifest[beat.id];
    if (!clip) return;
    const a = new Audio(`${AUDIO_DIR}/${beat.id}.mp3?v=${clip.v || 1}`);
    const at = Math.max(0, (S.narr.ms - S.narr.left) / 1000);
    S.audio = a; hear(a);
    a.addEventListener('ended', () => { if (S.audio === a) S.narr.done = true; });
    a.addEventListener('error', () => { if (S.audio === a) S.audio = null; });
    a.addEventListener('loadedmetadata', () => { try { a.currentTime = Math.min(at, Math.max(0, (a.duration || at) - 0.05)); } catch { /* ignore */ } }, { once: true });
    if (S.playing) a.play().catch(() => { if (S.audio === a) S.audio = null; });
  }

  async function start(cut) {
    if (S.active) return;
    document.body.classList.add('tour-live');
    try { await load(); } catch (err) { document.body.classList.remove('tour-live'); console.error(err); return; }
    // `profiles` is a script-scoped let in the page, not a window property, so test it by name.
    for (let n = 0; n < 40 && !(typeof profiles !== 'undefined' && profiles.length); n++) await new Promise(r => setTimeout(r, 100));
    S.cut = (tour.cuts && tour.cuts[cut]) ? cut : 'highlight';
    S.seq = tour.beats.filter(b => (b.cuts || ['highlight', 'full']).includes(S.cut));
    buildGuide();
    S.active = true; S.playing = true; S.finished = false; S.last = performance.now();
    setPlayLabel(); setMuted(muted);
    cancelAnimationFrame(S.raf); S.raf = requestAnimationFrame(tick);
    gotoBeat(0);
  }

  function exit() {
    S.active = false; S.playing = false; stopAudio(); cancelAnimationFrame(S.raf);
    replaying = false; running = false; restoreMe(); clearStage(); resetGraph(); resetStats(); $('wf').classList.remove('running');
    S.cur = null; document.body.classList.remove('tour-live', 'm-run', 'm-graph'); clearSpot(); document.querySelector('.id-btn')?.classList.remove('tour-pulse');
    const g = $('guide'); if (g) g.remove();
    showWelcome();
  }

  // ---------------------------------------------------------------- the guide panel

  function buildGuide() {
    if ($('guide')) $('guide').remove();
    const g = document.createElement('section');
    g.id = 'guide'; g.className = 'guide'; g.setAttribute('aria-label', 'Tour guide');
    g.innerHTML = `
      <canvas class="g-orb" id="g-orb" width="168" height="168" aria-hidden="true"></canvas>
      <div class="g-top"><span class="g-title" id="g-title"></span><span class="g-note" id="g-note" role="status"></span></div>
      <p class="g-say" id="g-say" aria-live="polite"></p>
      <div class="g-bar">
        <ol class="g-ticks" id="g-ticks">${S.seq.map((b, i) => `<li data-i="${i}" title="${(b.title || '').replace(/"/g, '&quot;')}"></li>`).join('')}</ol>
        <div class="g-btns">
          <button type="button" id="g-restart" data-tip="Start over" aria-label="Start over"><svg viewBox="0 0 24 24"><path d="M4 12a8 8 0 1 0 3-6.2M4 4v5h5"/></svg></button>
          <button type="button" id="g-prev" data-tip="Previous step (left arrow)" aria-label="Previous step"><svg viewBox="0 0 24 24"><path d="M15 6l-6 6 6 6"/></svg></button>
          <button type="button" id="g-play" class="g-main"><svg class="i-play" viewBox="0 0 24 24"><path d="M8 5l11 7-11 7z"/></svg><svg class="i-pause" viewBox="0 0 24 24"><path d="M8 5v14M16 5v14"/></svg><svg class="i-replay" viewBox="0 0 24 24"><path d="M4 12a8 8 0 1 0 3-6.2M4 4v5h5"/></svg></button>
          <button type="button" id="g-next" data-tip="Next step (right arrow)" aria-label="Next step"><svg viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg></button>
          <button type="button" id="g-mute" aria-label="Sound" aria-pressed="false" data-on="1"><svg class="i-on" viewBox="0 0 24 24"><path d="M4 9v6h4l5 4V5L8 9zM16 9a4 4 0 0 1 0 6"/></svg><svg class="i-off" viewBox="0 0 24 24"><path d="M4 9v6h4l5 4V5L8 9zM17 9l4 6M21 9l-4 6"/></svg></button>
          <button type="button" id="g-graph" class="m-only" aria-label="Show the live workflow graph"><svg viewBox="0 0 24 24"><rect x="8.5" y="3" width="7" height="5" rx="1.4"/><rect x="2.5" y="16" width="7" height="5" rx="1.4"/><rect x="14.5" y="16" width="7" height="5" rx="1.4"/><path d="M12 8v4M6 16v-4h12v4"/></svg><span>Graph</span></button>
          <button type="button" id="g-exit" data-tip="Exit the tour (Esc)" aria-label="Exit the tour"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button>
        </div>
      </div>`;
    $('dock').appendChild(g);   // the dock is a fixed-height slot under the console; nothing around it moves
    $('g-play').addEventListener('click', toggle);
    $('g-restart').addEventListener('click', restart);
    $('g-graph').addEventListener('click', () => toggleGraphSheet());
    $('g-prev').addEventListener('click', prev);
    $('g-next').addEventListener('click', next);
    $('g-mute').addEventListener('click', () => setMuted(!muted));
    $('g-exit').addEventListener('click', exit);
    $('g-ticks').addEventListener('click', e => { const li = e.target.closest('li'); if (li) { S.playing = true; setPlayLabel(); gotoBeat(Number(li.dataset.i)); } });
  }

  document.addEventListener('keydown', e => {
    if (!S.active || e.target.closest('input, textarea')) return;
    if (e.key === ' ' || e.key === 'k') { e.preventDefault(); toggle(); }
    else if (e.key === 'ArrowRight') next();
    else if (e.key === 'ArrowLeft') prev();
    else if (e.key === 'm') setMuted(!muted);
    else if (e.key === 'Escape') exit();
  });

  // ---------------------------------------------------------------- the welcome card

  /** The card in the middle of the pane: the Switchboard mark and the tour choices. It is on screen
   *  before the tour starts, during the intro, and again at the end, so a viewer can always pick
   *  (or switch) the tour. `active` is the cut now playing, or null before anything has started. */
  function welcomeCard(active) {
    const w = document.createElement('div');
    w.className = 'welcome'; w.id = 'welcome';
    // Every number on the card comes from the recorded run, so none of it can drift from what plays.
    const rec = recs['locked-out'], ev = (rec && rec.events) || [], tot = (rec && rec.totals) || {};
    const done = n => (ev.find(e => e.type === 'node_done' && e.node === n) || {}).ms;
    const jevMs = done('n-guard'), gemMs = done('n-handle');
    const jevOne = tot.jev_calls ? tot.jev_cost_usd / tot.jev_calls : 0, gemOne = tot.gemini_calls ? tot.gemini_cost_usd / tot.gemini_calls : 0;
    const usd = (v, d) => '$' + v.toFixed(d);
    const secs = ms => ms >= 1000 ? (ms / 1000).toFixed(1) + ' s' : Math.round(ms) + ' ms';
    const tile = k => {
      const c = tour.cuts[k], on = active ? k === active : k === 'highlight';
      const n = tour.beats.filter(b => (b.cuts || ['highlight', 'full']).includes(k)).length;
      return `<button type="button" class="w-tile${on ? ' primary' : ''}${active && k === active ? ' playing' : ''}" data-cut="${k}">
        <span class="wt-top"><span class="wt-name"><b class="wt-play" aria-hidden="true">&#9654;</b> ${c.label}</span><span class="wt-len">${active && k === active ? 'Playing now' : c.length.replace('About ', '').replace(' minutes', ' min')}</span></span>
        <span class="wt-blurb">${c.blurb || ''}</span>
        <span class="wt-ticks" aria-hidden="true">${'<i></i>'.repeat(n)}</span>
      </button>`;
    };
    w.innerHTML = `
      <div class="w-mark">${document.querySelector('.brand .mark')?.outerHTML || ''}</div>
      <h1>Switchboard</h1>
      <p class="w-tag"><b class="t-fast">Fast decisions.</b> <b class="t-slow">Deep reasoning.</b></p>
      <p class="w-sub">An AI agent that fixes employees' IT problems, like a locked account.</p>
      <svg class="w-lanes" viewBox="${matchMedia('(max-width:700px) and (orientation:portrait)').matches ? '82 0 466 150' : '0 0 600 150'}" role="img" aria-label="One request splits into a fast lane for Jev and a slower lane for Gemini, ">
        <path class="ln ln-jev" d="M96 75 C132 75 132 38 168 38 H372"/>
        <path class="ln ln-llm" d="M96 75 C132 75 132 112 168 112 H372"/>
        <text class="lb lb-jev" x="168" y="22">DECISION / SYSTEM 1 MODEL</text>
        <text class="lb lb-llm" x="168" y="136">LLM / SYSTEM 2 MODEL</text>
        <circle class="req" cx="96" cy="75" r="7"/>
        <circle class="dot dot-jev" r="5"/><circle class="dot dot-llm" r="5"/>
        <g class="chip chip-jev"><rect x="378" y="22" width="150" height="32" rx="16"/><text x="453" y="42">${jevMs ? secs(jevMs) : '0.4 s'} · ${usd(jevOne || 0.00003, 5)}</text></g>
        <g class="chip chip-llm"><rect x="378" y="96" width="150" height="32" rx="16"/><text x="453" y="116">${gemMs ? secs(gemMs) : '4 s'} · ${usd(gemOne || 0.0007, 4)}</text></g>
      </svg>
      ${active ? '' : '<p class="w-pick"><span>Pick a tour to begin</span><i aria-hidden="true">&darr;</i></p>'}
      <div class="w-cuts">${['highlight', 'full'].map(tile).join('')}</div>
      ${active ? '<div class="w-meta"><span class="wm-lead">Pick the other tour to switch.</span></div>' : ''}`;
    w.querySelectorAll('.w-tile').forEach(b => b.addEventListener('click', () => (S.active ? switchCut(b.dataset.cut) : start(b.dataset.cut))));
    return w;
  }

  /** On a phone the graph is wider than its pane: start with it centred, not pushed to one side. */
  function centreGraphPhone() {
    if (!matchMedia('(max-width: 900px)').matches) return;
    const sc = document.querySelector('.graph-scroll'); if (!sc) return;
    sc.scrollLeft = Math.max(0, (sc.scrollWidth - sc.clientWidth) / 2); sc.scrollTop = 0;
  }

  function showWelcome() {
    centreGraphPhone();
    if (!document.body.classList.contains('tour-only') || S.active) return;
    if (thread.children.length) return;
    thread.appendChild(welcomeCard(null));
  }

  /** Change tour from the card: the same player, a different list of steps, from the top. */
  function switchCut(cut) {
    if (!tour.cuts[cut]) return;
    S.cut = cut;
    S.seq = tour.beats.filter(b => (b.cuts || ['highlight', 'full']).includes(cut));
    buildGuide();
    S.finished = false; S.playing = true; setPlayLabel(); setMuted(muted);
    gotoBeat(0);
  }


  // ---------------------------------------------------------------- the phone presentation
  // On a phone (portrait) the same run is shown as a story: one big step card, the latest result
  // under it, captions and thumb controls in a bottom sheet. The events, the replay and the audio
  // are exactly the ones the desktop uses; only the way they are laid out changes.

  const phoneQuery = matchMedia('(max-width: 700px) and (orientation: portrait)');
  const isPhone = () => phoneQuery.matches;

  function buildPhone() {
    if (!$('m-step')) {
      const card = document.createElement('section');
      card.id = 'm-step'; card.className = 'm-step'; card.setAttribute('aria-live', 'polite');
      card.innerHTML = `
        <ol class="ms-rail" id="ms-rail" aria-hidden="true">${(typeof NODES !== 'undefined' ? NODES : []).map(n => `<li data-id="${n.id}"></li>`).join('')}</ol>
        <div class="ms-main">
          <div class="ms-head"><svg class="ms-ico" id="ms-ico" viewBox="14 14 40 40" aria-hidden="true"></svg>
            <div><span class="ms-kind" id="ms-kind"></span><b class="ms-name" id="ms-name"></b></div></div>
          <p class="ms-read" id="ms-read"></p>
          <div class="ms-nums"><div><b id="ms-time">-</b><span>this step</span></div><div><b id="ms-cost">-</b><span>cost so far</span></div></div>
          <div class="ms-split"><span class="ms-p s1">Decision <b id="ms-s1">$0</b></span><span class="ms-p s2">LLM <b id="ms-s2">$0</b></span></div>
        </div>`;
      const chat = document.querySelector('.chat'); chat.insertBefore(card, $('thread'));
      // Stories-style taps on the step card: left goes back, right goes on, the middle pauses.
      card.addEventListener('click', e => {
        if (!S.active) return;
        const x = (e.clientX - card.getBoundingClientRect().left) / card.getBoundingClientRect().width;
        if (x < 0.33) prev(); else if (x > 0.66) next(); else toggle();
      });
      const back = document.createElement('div'); back.id = 'm-backdrop'; back.className = 'm-backdrop';
      back.addEventListener('click', () => toggleGraphSheet(false)); document.body.appendChild(back);
    }
    // Keep the newest result starting at the top of the stage, not scrolled to its bottom edge.
    if (!S.mo) {
      const th0 = $('thread');
      S.mo = new MutationObserver(() => {
        if (!isPhone() || !document.body.classList.contains('m-run')) return;
        cancelAnimationFrame(S.mraf);
        S.mraf = requestAnimationFrame(() => {
          const kids = [...th0.children].filter(c => c.textContent.trim().length > 20);   // real content, whether or not it is on screen
          const last = kids[kids.length - 1]; if (!last) return;
          th0.querySelectorAll(':scope > .m-latest').forEach(e => e.classList.remove('m-latest')); last.classList.add('m-latest');
          th0.scrollTop = last.getBoundingClientRect().top - th0.getBoundingClientRect().top + th0.scrollTop - 14;
        });
      });
      S.mo.observe(th0, { childList: true, subtree: true });
    }
    // The dark switch lives in the header on a phone (the graph pane it sits in is a sheet).
    const th = $('theme'), hd = document.querySelector('header .idsw');
    if (th && hd && th.parentElement !== hd.parentElement) hd.parentElement.insertBefore(th, hd);
    // Short labels on the two cost pills.
    const ml = document.querySelectorAll('.metrics .metric .m-l');
    if (ml[0]) ml[0].lastChild.textContent = 'Decision'; if (ml[1]) ml[1].lastChild.textContent = 'LLM';
  }

  function unbuildPhone() {
    document.body.classList.remove('m-graph');
    const th = $('theme'), gw = document.querySelector('.graph-wrap');
    if (th && gw && th.parentElement !== gw) gw.appendChild(th);
    const ml = document.querySelectorAll('.metrics .metric .m-l');
    if (ml[0]) ml[0].lastChild.textContent = ' · System 1'.replace(' · System 1', 'Jev · System 1');
    if (ml[1]) ml[1].lastChild.textContent = 'Gemini · System 2';
  }

  function toggleGraphSheet(force) {
    const on = force === undefined ? !document.body.classList.contains('m-graph') : force;
    document.body.classList.toggle('m-graph', on);
    clearInterval(toggleGraphSheet.follow);
    // On very tall, narrow screens (a folded phone) the graph opens zoomed in, so keep the step in play centred.
    if (on) toggleGraphSheet.follow = setInterval(() => {
      const sc = document.querySelector('.graph-scroll'), nd = document.querySelector('.node[data-st="active"]');
      if (!sc || !nd || nd === toggleGraphSheet.last) return;
      toggleGraphSheet.last = nd;
      const a = nd.getBoundingClientRect(), b = sc.getBoundingClientRect();
      sc.scrollBy({ left: a.left + a.width / 2 - (b.left + b.width / 2), top: a.top + a.height / 2 - (b.top + b.height / 2), behavior: 'smooth' });
    }, 500);
    setTimeout(() => { window.dispatchEvent(new Event('resize')); const f = $('z-fit'); if (on && f) f.click();
      if (on) setTimeout(() => {   // open on the step in play: scroll it to the middle of the sheet
        const sc = document.querySelector('.graph-scroll'), nd = document.querySelector('.node[data-st="active"]') || document.querySelector('.node[data-st="done"]:last-of-type');
        if (!sc || !nd) return;
        const a = nd.getBoundingClientRect(), b = sc.getBoundingClientRect();
        sc.scrollLeft += a.left + a.width / 2 - (b.left + b.width / 2);
        sc.scrollTop += a.top + a.height / 2 - (b.top + b.height / 2);
      }, 60);
    }, 420);
  }

  /** Fill the step card from the node the step is about (its icon, kind, name, line and time). */
  function updateStep() {
    if (!isPhone() || !$('m-step')) return;
    const beat = S.seq && S.seq[S.beat]; if (!beat) return;
    const ids = beat.spot ? [].concat(beat.spot) : [];
    const nodeId = ids.find(id => typeof NODES !== 'undefined' && NODES.some(n => n.id === id));
    const g = nodeId && $(nodeId);
    document.body.classList.toggle('m-run', !!beat.run);
    if (g) {
      const t = q => (g.querySelector(q) || {}).textContent || '';
      $('ms-kind').textContent = t('.kind'); $('ms-name').textContent = t('.name'); $('ms-read').textContent = t('.read');
      $('ms-time').textContent = t('.tm text') || '…';
      const skip = new Set(['halo', 'card', 'live', 'kind', 'name', 'read', 'think', 'tm', 'badge']);
      $('ms-ico').innerHTML = [...g.children].filter(c => c.tagName !== 'title' && !skip.has(c.getAttribute('class') || '')).map(c => c.outerHTML).join('');
      $('ms-step-mode') && 0;
      const mode = g.getAttribute('data-mode') || '';
      $('m-step').dataset.mode = g.classList.contains('s2') ? 's2' : /rule|fixed/i.test(mode) ? 'rule' : /human|person|review/i.test(mode) ? 'human' : 's1';
    } else if (ids.some(id => /^s-/.test(id))) {
      $('ms-kind').textContent = 'THE BILL'; $('ms-name').textContent = 'Cost and time'; $('ms-read').textContent = 'Decision and LLM, side by side.';
      $('ms-time').textContent = $('s-total').textContent; $('m-step').dataset.mode = 'bill';
    }
    $('ms-cost').textContent = $('s-cost').textContent;
    const money = id => { const t = ($(id) || {}).textContent || ''; return /\$/.test(t) ? t.replace(/^.*?(\$[\d.]+).*$/, '$1') : '$0'; };
    $('ms-s1').textContent = money('s-s1n'); $('ms-s2').textContent = money('s-s2n');
    // The cost pills in the header show only the money: "$0.000072", not "2 calls · $0.000072".
    document.querySelectorAll('.metrics .metric small').forEach(sm => { const t = sm.textContent.replace(/^\d+ calls? · /, ''); if (t !== sm.textContent) sm.textContent = t; });
    document.querySelectorAll('#ms-rail li').forEach(li => li.classList.toggle('on', li.dataset.id === nodeId));
  }

  phoneQuery.addEventListener('change', () => { if (isPhone()) buildPhone(); else unbuildPhone(); window.dispatchEvent(new Event('resize')); });

  window.SBTour = { start, exit, toggle, state: S, load, showWelcome };

  document.addEventListener('DOMContentLoaded', () => {
    const go = $('tour-start'); if (go) go.addEventListener('click', () => start('highlight'));
    if (isPhone()) buildPhone();
    // The welcome card shows once the page has decided it is a tour; ?tour starts it for testing.
    // The server usually marks it already, so show the card at once and poll only as a fallback.
    const welcome = () => load().then(showWelcome).catch(() => showWelcome());
    if (document.body.classList.contains('tour-only')) welcome();
    else {
      const wait = setInterval(() => {
        if (document.body.classList.contains('tour-only')) { clearInterval(wait); welcome(); }
      }, 150);
      setTimeout(() => clearInterval(wait), 8000);
    }
    const qs = new URLSearchParams(location.search); if (qs.has('cut') || qs.has('tour')) setTimeout(() => start(qs.get('cut') || 'highlight'), 600);
  });
})();
