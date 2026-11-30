// Lets the LLM Visualizer frontend (github.com/Magicyu93/LLM-visualizer, static/) replay traces with no server,
// e.g. on GitHub Pages. It answers the few /api/ calls app.js makes. The traces are static files under traces/,
// listed in traces/manifest.json. Live mode needs the real server and is refused here.
(() => {
  window.STATIC_REPLAY = true;
  const realFetch = window.fetch.bind(window);
  const DELAYS = { instant: 0, fast: 30, normal: 120 };   // ms between events, as in server.py
  const replays = {};                                    // run id -> {paused, speed, stopped}
  const json = (obj, status = 200) =>
    new Response(JSON.stringify(obj), { status, headers: { 'Content-Type': 'application/json' } });
  const ev = (subtype, fields) => JSON.stringify({ type: '_server', subtype, ...fields }) + '\n';
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  let manifest;
  const traces = () => manifest ||= realFetch('traces/manifest.json').then(r => (r.ok ? r.json() : [])).catch(() => []);

  async function readTrace(req) {
    if (req.replay_text != null) return req.replay_text;
    if (!(await traces()).includes(req.replay)) throw new Error(`no such trace: ${req.replay}`);
    const r = await realFetch('traces/' + req.replay.split('/').map(encodeURIComponent).join('/'));
    if (!r.ok) throw new Error(`could not load ${req.replay}: ${r.status}`);
    return r.text();
  }

  function run(req) {
    const id = Math.random().toString(16).slice(2, 14), enc = new TextEncoder();
    return new ReadableStream({
      async start(ctl) {
        const put = s => s && ctl.enqueue(enc.encode(s));
        const replaying = !!req.replay || req.replay_text != null;
        put(ev('start', { run_id: id, cwd: null, resume: null, replay: replaying }));
        if (!replaying) {
          put(ev('error', { message: 'Live mode needs the local server (python server.py). This copy only replays traces.' }));
          return ctl.close();
        }
        let text;
        try { text = await readTrace(req); }
        catch (e) { put(ev('error', { message: e.message })); return ctl.close(); }
        const st = replays[id] = { paused: false, speed: req.replay_speed || 'normal', stopped: false };
        let batch = '';
        for (const raw of text.split('\n')) {   // not a line-break regex: JSON may hold a raw U+2028
          while (st.paused && !st.stopped) { put(batch); batch = ''; await sleep(100); }
          if (st.stopped) break;
          const line = raw.trim();
          if (!line) continue;
          const delay = DELAYS[st.speed] ?? DELAYS.normal;
          if (delay) { put(batch + line + '\n'); batch = ''; await sleep(delay); }
          else if ((batch += line + '\n').length > 1 << 20) { put(batch); batch = ''; }
        }
        put(batch);
        put(ev('exit', { code: st.stopped ? -15 : 0, stderr: '', stopped: st.stopped }));
        delete replays[id];
        ctl.close();
      },
    });
  }

  window.fetch = async (input, init = {}) => {
    const url = new URL(typeof input === 'string' ? input : input.url, location.href);
    const m = url.pathname.match(/\/api\/(.+)$/);
    if (!m) return realFetch(input, init);
    const body = init.body ? JSON.parse(init.body) : {};
    if (m[1] === 'config')
      return json({ default_cwd: '', fixtures: await traces(), traces_dir: 'the published traces', examples: false });
    if (m[1] === 'run') return new Response(run(body), { headers: { 'Content-Type': 'application/x-ndjson' } });
    const c = m[1].match(/^runs\/([^/]+)\/(replay|stop)$/);
    if (c) {
      const st = replays[c[1]];
      if (st && c[2] === 'stop') st.stopped = true;
      if (st && c[2] === 'replay') {
        if (body.paused != null) st.paused = body.paused;
        if (body.speed) st.speed = body.speed;
      }
      return json({ ok: !!st });
    }
    return json({ detail: 'not available in the static copy' }, 404);
  };
})();
