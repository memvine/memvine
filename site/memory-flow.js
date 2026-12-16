// The hero's picture: how memory works, drawn live.
// Sessions stream in from several agents as lines of conversation. At the gate most of it is
// dropped; the little that stays true flies into the store and lights a cell. Now and then a
// memory is replaced by a newer one. On the right, a new session asks; the few memories its
// question needs light up and travel out to it.
(() => {
  const canvas = document.getElementById("memory-flow");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const INK = "244,244,245", ACCENT = "143,184,255";
  const LANES = ["Claude Code · you", "Codex · you", "Claude Code · teammate", "Any MCP client"];
  const ASKERS = ["Codex · your next session", "Claude Code · a teammate", "Any MCP client"];
  const COLS = 13, ROWS = 9;

  let W = 0, H = 0, small = false, geo = null;
  let lines = [], kept = [], cells = [], asks = [], links = [], glow = [];
  let last = 0, sinceAsk = 1.2, sinceSwap = 0, nextAsker = 0, running = false;

  const rand = (a, b) => a + Math.random() * (b - a);
  const ease = (t) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
  const bez = (p0, p1, p2, p3, t) => {
    const u = 1 - t;
    return [u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
            u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]];
  };

  function layout() {
    const box = canvas.getBoundingClientRect();
    const ratio = Math.min(devicePixelRatio || 1, 2);
    W = box.width; H = box.height; small = W < 640;
    canvas.width = Math.round(W * ratio); canvas.height = Math.round(H * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    const pad = small ? 10 : 24;
    const cell = small ? 8 : 16, gap = small ? 4 : 8;
    const gridW = COLS * cell + (COLS - 1) * gap, gridH = ROWS * cell + (ROWS - 1) * gap;
    const gridX = small ? W * 0.52 - gridW / 2 : W * 0.585 - gridW / 2;
    const gridY = (H - gridH) / 2;
    const top = small ? 30 : 46, bottom = H - (small ? 30 : 46);
    geo = {
      pad, cell, gap, gridX, gridY, gridW, gridH,
      gate: gridX - (small ? 22 : 64),
      laneY: LANES.map((_, i) => top + (i + 0.5) * (bottom - top) / LANES.length),
      askX: W - pad - (small ? 6 : 12),
      askY: ASKERS.map((_, i) => top + (i + 0.5) * (bottom - top) / ASKERS.length),
    };
    cells = [];
    for (let r = 0; r < ROWS; r++) for (let c = 0; c < COLS; c++) {
      cells.push({ x: gridX + c * (cell + gap), y: gridY + r * (cell + gap), level: Math.random() < 0.34 ? rand(0.3, 0.55) : 0,
                   flash: 0, ring: 0, old: false });
    }
    lines = []; kept = []; asks = []; links = [];
    glow = ASKERS.map(() => 0);
    for (let i = 0; i < (small ? 60 : 190); i++) spawn(rand(0, geo.gate));
  }

  function spawn(x) {
    const lane = Math.floor(Math.random() * LANES.length);
    lines.push({ lane, x: x ?? -40, y: geo.laneY[lane] + (Math.floor(rand(0, 7)) - 3) * (small ? 4 : 6.5),
                 len: rand(small ? 6 : 12, small ? 22 : 58), speed: rand(30, 70), keep: Math.random() < 0.05, fade: 1 });
  }

  const centre = (c) => [c.x + geo.cell / 2, c.y + geo.cell / 2];
  const filled = () => cells.filter((c) => c.level > 0 && !c.old);

  function keep(line) {
    const empty = cells.filter((c) => c.level === 0);
    const target = empty.length > 6 ? empty[Math.floor(Math.random() * empty.length)] : cells[Math.floor(Math.random() * cells.length)];
    const from = [geo.gate, line.y], to = centre(target);
    kept.push({ from, to, c1: [from[0] + 30, from[1]], c2: [to[0] - 40, to[1]], t: 0, target });
  }

  function ask() {
    const who = nextAsker; nextAsker = (nextAsker + 1) % ASKERS.length;
    const pool = filled();
    if (pool.length < 3) return;
    const picks = [];
    while (picks.length < 3) { const c = pool[Math.floor(Math.random() * pool.length)]; if (!picks.includes(c)) picks.push(c); }
    asks.push({ who, picks, t: 0, stage: "question" });
  }

  function swap() {
    const pool = filled();
    if (!pool.length) return;
    const old = pool[Math.floor(Math.random() * pool.length)];
    const i = cells.indexOf(old), near = [i - 1, i + 1, i - COLS, i + COLS].map((n) => cells[n])
      .filter((c) => c && Math.abs(c.x - old.x) + Math.abs(c.y - old.y) <= geo.cell + geo.gap + 1);
    const fresh = near[Math.floor(Math.random() * near.length)];
    if (!fresh) return;
    old.old = true; fresh.old = false; fresh.level = 0.9; fresh.flash = 1;
    links.push({ a: old, b: fresh, life: 2.6 });
  }

  function step(dt) {
    for (let n = 0; n < 2; n++) if (Math.random() < dt * (small ? 7 : 19)) spawn();
    for (const l of lines) {
      if (l.x + l.len < geo.gate) { l.x += l.speed * dt; continue; }
      if (l.keep && !l.sent) { l.sent = true; keep(l); l.fade = 0; continue; }
      l.x += l.speed * dt * 0.5; l.fade -= dt * 2.4;                       // dropped at the gate
    }
    lines = lines.filter((l) => l.fade > 0);
    for (const k of kept) {
      k.t += dt / 1.1;
      if (k.t >= 1 && !k.done) { k.done = true; k.target.level = 0.95; k.target.flash = 1; k.target.old = false; }
    }
    kept = kept.filter((k) => k.t < 1);
    for (const c of cells) {
      c.flash = Math.max(0, c.flash - dt * 0.9); c.ring = Math.max(0, c.ring - dt * 0.5);
      if (c.level > 0.45) c.level = Math.max(0.45, c.level - dt * 0.05);
      if (c.old) { c.level -= dt * 0.12; if (c.level <= 0) { c.level = 0; c.old = false; } }
    }
    for (const l of links) l.life -= dt;
    links = links.filter((l) => l.life > 0);
    sinceAsk += dt; sinceSwap += dt;
    if (sinceAsk > 2.6) { sinceAsk = 0; ask(); }
    if (sinceSwap > 3.7) { sinceSwap = 0; swap(); }
    for (const a of asks) {
      a.t += dt / (a.stage === "question" ? 0.9 : 1.2);
      if (a.t >= 1 && a.stage === "question") { a.stage = "answer"; a.t = 0; for (const c of a.picks) c.ring = 1; }
      else if (a.t >= 1) { a.done = true; glow[a.who] = 1; }
    }
    asks = asks.filter((a) => !a.done);
    glow = glow.map((g) => Math.max(0, g - dt * 0.55));
  }

  function label(text, x, y, align, alpha) {
    ctx.font = `${small ? 10.5 : 13}px "IBM Plex Sans", system-ui, sans-serif`;
    ctx.textAlign = align; ctx.textBaseline = "middle";
    ctx.fillStyle = `rgba(${INK},${alpha})`;
    ctx.fillText(text, x, y);
  }

  function draw() {
    ctx.clearRect(0, 0, W, H);
    const g = geo, labelW = small ? 0 : 176;

    // lanes: a faint rail for each agent, its name, and its conversation moving along it
    g.laneY.forEach((y, i) => {
      ctx.strokeStyle = `rgba(${INK},0.07)`; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(g.pad + labelW, y); ctx.lineTo(g.gate, y); ctx.stroke();
      if (!small) label(LANES[i], g.pad, y, "left", 0.62);
    });
    ctx.lineCap = "round";
    for (const l of lines) {
      const x0 = Math.max(l.x, g.pad + labelW), x1 = Math.min(l.x + l.len, g.gate + 26);
      if (x1 <= x0) continue;
      ctx.strokeStyle = l.keep ? `rgba(${ACCENT},${0.95 * l.fade})` : `rgba(${INK},${0.42 * l.fade})`;
      ctx.lineWidth = l.keep ? 2.6 : 2;
      ctx.beginPath(); ctx.moveTo(x0, l.y); ctx.lineTo(x1, l.y); ctx.stroke();
    }

    // the gate: where most of a session is let go
    ctx.setLineDash([2, 5]); ctx.strokeStyle = `rgba(${INK},0.3)`; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(g.gate, g.gridY - 22); ctx.lineTo(g.gate, g.gridY + g.gridH + 22); ctx.stroke();
    ctx.setLineDash([]);

    // the store
    ctx.strokeStyle = `rgba(${INK},0.14)`;
    ctx.strokeRect(g.gridX - 14.5, g.gridY - 14.5, g.gridW + 29, g.gridH + 29);
    for (const l of links) {
      const a = centre(l.a), b = centre(l.b);
      ctx.strokeStyle = `rgba(${ACCENT},${Math.min(1, l.life) * 0.9})`; ctx.lineWidth = 1.4;
      ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
    }
    for (const c of cells) {
      if (c.level <= 0) { ctx.fillStyle = `rgba(${INK},0.06)`; ctx.fillRect(c.x, c.y, g.cell, g.cell); continue; }
      if (c.old) {
        ctx.strokeStyle = `rgba(${INK},${0.25 + c.level * 0.3})`; ctx.lineWidth = 1;
        ctx.strokeRect(c.x + 0.5, c.y + 0.5, g.cell - 1, g.cell - 1);
      } else {
        ctx.fillStyle = `rgba(${INK},${c.level})`; ctx.fillRect(c.x, c.y, g.cell, g.cell);
        if (c.flash > 0) { ctx.fillStyle = `rgba(${ACCENT},${c.flash})`; ctx.fillRect(c.x, c.y, g.cell, g.cell); }
      }
      if (c.ring > 0) {
        ctx.strokeStyle = `rgba(${ACCENT},${c.ring})`; ctx.lineWidth = 1.6;
        ctx.strokeRect(c.x - 3.5, c.y - 3.5, g.cell + 7, g.cell + 7);
      }
    }

    // what was kept, on its way in
    for (const k of kept) {
      const t = ease(Math.min(1, k.t));
      for (let i = 0; i < 6; i++) {
        const p = bez(k.from, k.c1, k.c2, k.to, Math.max(0, t - i * 0.03));
        ctx.fillStyle = `rgba(${ACCENT},${(1 - i / 6) * 0.95})`;
        ctx.beginPath(); ctx.arc(p[0], p[1], 2.6 - i * 0.3, 0, 7); ctx.fill();
      }
    }

    // the sessions that ask, and what they are given
    const edge = g.gridX + g.gridW + 15;
    g.askY.forEach((y, i) => {
      const x = g.askX;
      ctx.strokeStyle = `rgba(${INK},0.07)`; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(edge, g.gridY + g.gridH / 2); ctx.bezierCurveTo(edge + 60, g.gridY + g.gridH / 2, x - 120, y, x - (small ? 8 : 12), y); ctx.stroke();
      ctx.fillStyle = `rgba(${glow[i] > 0 ? ACCENT : INK},${0.3 + glow[i] * 0.7})`;
      ctx.beginPath(); ctx.arc(x, y, small ? 3.5 : 4.5, 0, 7); ctx.fill();
      if (glow[i] > 0) { ctx.strokeStyle = `rgba(${ACCENT},${glow[i] * 0.6})`; ctx.beginPath(); ctx.arc(x, y, 5 + (1 - glow[i]) * 12, 0, 7); ctx.stroke(); }
      if (!small) label(ASKERS[i], x - 16, y - 16, "right", 0.5 + glow[i] * 0.5);
    });
    for (const a of asks) {
      const end = [g.askX, g.askY[a.who]], mid = [edge, g.gridY + g.gridH / 2];
      if (a.stage === "question") {
        const p = bez(end, [end[0] - 120, end[1]], [mid[0] + 60, mid[1]], mid, ease(a.t));
        ctx.strokeStyle = `rgba(${INK},0.9)`; ctx.lineWidth = 1.4;
        ctx.beginPath(); ctx.arc(p[0], p[1], 4, 0, 7); ctx.stroke();
      } else {
        a.picks.forEach((c, n) => {
          const from = centre(c), t = ease(Math.max(0, Math.min(1, a.t * 1.25 - n * 0.12)));
          for (let i = 0; i < 5; i++) {
            const p = bez(from, [from[0] + 70, from[1]], [end[0] - 120, end[1]], end, Math.max(0, t - i * 0.035));
            ctx.fillStyle = `rgba(${ACCENT},${(1 - i / 5) * (t >= 1 ? 0 : 1)})`;
            ctx.beginPath(); ctx.arc(p[0], p[1], 2.8 - i * 0.35, 0, 7); ctx.fill();
          }
        });
      }
    }
  }

  function frame(now) {
    if (!running) return;
    const dt = Math.min(0.05, (now - last) / 1000 || 0); last = now;
    step(dt); draw();
    requestAnimationFrame(frame);
  }
  const start = () => { if (!running && !still) { running = true; last = performance.now(); requestAnimationFrame(frame); } };
  const stop = () => { running = false; };

  layout();
  if (still) { for (let i = 0; i < 240; i++) step(1 / 30); draw(); }
  new ResizeObserver(() => { layout(); if (still) { for (let i = 0; i < 240; i++) step(1 / 30); } draw(); }).observe(canvas);
  new IntersectionObserver(([entry]) => (entry.isIntersecting ? start() : stop())).observe(canvas);
  document.addEventListener("visibilitychange", () => (document.hidden ? stop() : start()));
  if (document.fonts) document.fonts.ready.then(() => draw());
})();
