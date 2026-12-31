// Data-over-sound wrapper around ggwave (MIT). Same approach that passed the spike (spike/sound-test).
// One ggwave instance per page: two instances crashed the WASM module in the spike.
const Sound = (() => {
  let ggwave = null, instance = null, ctx = null;
  // Without the library (blocked network, or a page that needs no sound) the rest of the page must still work.
  const ready = (typeof ggwave_factory === "function" ? ggwave_factory()
    : Promise.reject(new Error("The sound engine did not load"))).then(m => { ggwave = m; });
  ready.catch(() => {});

  function ensureAudio() {
    if (!ggwave) throw new Error("Sound engine is still loading — try again in a second");
    if (!ctx) {
      ctx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 48000 });
      const p = ggwave.getDefaultParameters();
      p.sampleRateInp = ctx.sampleRate;
      p.sampleRateOut = ctx.sampleRate;
      instance = ggwave.init(p);
    }
    if (ctx.state === "suspended") ctx.resume(); // iOS needs a user gesture
  }

  // ggwave works on raw bytes; reinterpret the same memory as another typed array
  function convert(src, Type) {
    const buf = new ArrayBuffer(src.byteLength);
    new src.constructor(buf).set(src);
    return new Type(buf);
  }

  // Plays `token` through the speakers. Returns the duration in seconds.
  function broadcast(token, protocol = "GGWAVE_PROTOCOL_AUDIBLE_NORMAL", volume = 50) {
    ensureAudio();
    const wave = ggwave.encode(instance, token, ggwave.ProtocolId[protocol], volume);
    const samples = convert(wave, Float32Array);
    const buffer = ctx.createBuffer(1, samples.length, ctx.sampleRate);
    buffer.getChannelData(0).set(samples);
    const src = ctx.createBufferSource();
    src.buffer = buffer;
    src.connect(ctx.destination);
    src.start(0);
    return samples.length / ctx.sampleRate;
  }

  // Opens the microphone and calls onToken(text) for every plausible decoded token.
  // Returns stop(): the caller closes the mic as soon as check-in succeeds (SRS NFR-4).
  async function listen(onToken) {
    ensureAudio();
    if (!window.isSecureContext) throw new Error("The microphone needs HTTPS — open the https:// link.");
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: false, autoGainControl: false, noiseSuppression: false }
    });
    const input = ctx.createMediaStreamSource(stream);
    const proc = ctx.createScriptProcessor(1024, 1, 1);
    proc.onaudioprocess = e => {
      const chunk = new Float32Array(e.inputBuffer.getChannelData(0));
      const res = ggwave.decode(instance, convert(chunk, Int8Array));
      if (res && res.length > 0) {
        const text = new TextDecoder("utf-8").decode(res);
        // Spike finding: ggwave can return corrupted bytes without an error, so check the shape first.
        // The server is still the judge — it rejects any token it did not just issue.
        if (/^[A-Z0-9]{4,12}$/.test(text)) onToken(text);
      }
    };
    input.connect(proc);
    proc.connect(ctx.destination);
    return function stop() {
      proc.onaudioprocess = null;
      try { input.disconnect(); proc.disconnect(); } catch {}
      stream.getTracks().forEach(t => t.stop()); // the browser's "mic in use" indicator turns off
    };
  }

  // Browsers only allow audio after a user gesture; call this from a click handler.
  const unlock = () => { try { ensureAudio(); } catch {} };

  return { ready, broadcast, listen, unlock };
})();

// ---------- small helpers shared by both pages ----------
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtTime = ts => ts ? new Date(ts * 1000).toLocaleString([], { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "";

// Asks for a line of text in a small window of the page: some browsers block the built-in prompt().
// Gives null if it was cancelled. `must` = the button works only when exactly this text is typed.
function askText(question, { value = "", must = null, button = "Save" } = {}) {
  return new Promise(done => {
    const box = document.createElement("dialog");
    box.className = "ask";
    box.innerHTML = `<form method="dialog"><label for="askInput"><bdi>${esc(question)}</bdi></label>
      <input id="askInput" dir="auto" autocomplete="off" maxlength="200" value="${esc(value)}">
      <div class="ask-buttons"><button type="button" class="small-btn">Cancel</button>
      <button value="ok" class="small-btn primary">${esc(button)}</button></div></form>`;
    const input = box.querySelector("input"), ok = box.querySelector("[value=ok]");
    const check = () => { ok.disabled = must === null ? !input.value.trim() : input.value.trim() !== must.trim(); };
    input.oninput = check; check();
    box.querySelector("[type=button]").onclick = () => box.close("");
    box.onclose = () => { box.remove(); done(box.returnValue === "ok" ? input.value.trim() : null); };
    document.body.append(box); box.showModal(); input.select();
  });
}

// Both pages refresh every few seconds. A list is drawn again only if its data changed: `if (!changed(name, data)) return;`
const drawn = {};
function changed(name, data) {
  const now = JSON.stringify(data);
  if (drawn[name] === now) return false;
  drawn[name] = now;
  return true;
}

// Minimal, safe Markdown for AI reports: escape first, then headings, bold and bullets.
function md(text) {
  let html = "", inList = false;
  for (const raw of esc(text).split("\n")) {
    const line = raw.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
    const item = line.match(/^\s*(?:[-*]|\d+\.)\s+(.*)$/);
    if (item && !inList) { html += '<ul dir="auto">'; inList = true; }
    if (!item && inList) { html += "</ul>"; inList = false; }
    if (item) html += `<li>${item[1]}</li>`;
    else if (/^#{1,4}\s+/.test(line)) html += `<h3>${line.replace(/^#{1,4}\s+/, "")}</h3>`;
    else if (line.trim()) html += `<p>${line}</p>`;
  }
  return html + (inList ? "</ul>" : "");
}

// One line of the course materials: the kind of file, its name and its size. A note opens in place.
function materialMain(m, url) {
  const type = m.file_name ? m.file_name.split(".").pop().toUpperCase() : "NOTE", opens = /^(PDF|PNG|JPE?G)$/.test(type);
  const size = m.size ? (m.size >= 1048576 ? (m.size / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(m.size / 1024)) + " KB") : "";
  const label = `<span class="ftype" data-type="${esc(type)}">${esc(type)}</span><span class="grow"><bdi>${esc(m.title)}</bdi> <span class="muted small">${size}</span></span>`;
  return m.file_name ? `<a class="mat-main" href="${esc(url)}" ${opens ? 'target="_blank" rel="noopener"' : ""}>${label}</a>`
    + (opens ? `<a class="btn small-btn" href="${esc(url)}?download=1" title="Download" aria-label="Download ${esc(m.title)}">⬇</a>` : "")
    : `<details class="mat-main" data-note="${m.id}"><summary>${label}</summary><div class="md small">${md(m.content)}</div></details>`;
}

// PDFs and pictures open in a new tab; every file can be downloaded.
function fileButtons(url, name) {
  const mark = url.includes("?") ? "&" : "?";
  return `<p class="toolbar">${/\.(pdf|png|jpe?g)$/i.test(name) ? `<a class="btn small-btn" href="${esc(url)}" target="_blank" rel="noopener">📄 Open</a>` : ""}
    <a class="btn small-btn" href="${esc(url + mark)}download=1">⬇ Download <bdi dir="ltr">${esc(name)}</bdi></a></p>`;
}

async function api(url, body) {
  const opts = body === undefined ? {} :
    body instanceof FormData ? { method: "POST", body } :
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok && data.ok === undefined) data.ok = false;
  return data;
}

function toast(text) {
  const t = document.createElement("div");
  t.className = "toast"; t.textContent = text;
  document.body.appendChild(t); setTimeout(() => t.remove(), 3000);
}
