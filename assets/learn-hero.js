(globalThis.GQPages?.define || ((name, mount) => mount()))('learn-hero', function (pageLife) {
  const { requestAnimationFrame, IntersectionObserver, ResizeObserver } = pageLife || globalThis;
  const listen = pageLife?.listen || ((target, ...args) => target.addEventListener(...args));
// Learn hero: find your way through the archive.
//
// The headline is "Find your trajectory through the archive", and the figure
// is that sentence. It drew the same idea before, but the route was fixed and
// the pointer only bent it by a few pixels, so in user testing (December 2026)
// it read as a picture that ignored the hand. Now the hand chooses the route.
//
//   The archive  , a scatter of small sources, each on its own slow loop.
//                  Nothing joins them.
//   The route    , eight numbered steps from a fixed start to a fixed goal.
//                  Every step stands on a real source, never between two.
//   The pointer  , where the reader wants to go through. The step nearest to
//                  it takes the source under it, and the steps before and
//                  after find sources on the way there and on the way out. So
//                  every move gives a whole route at once: the way changes,
//                  the start, the goal and the order do not.
//   The traveller, one pulse that walks the route from the first step to the
//                  last once the hand is gone, lighting each as it passes.
//
// The route stays where the reader left it. Until somebody has touched it, it
// tries another way by itself after each walk, which is also the hint that it
// can change.
//
// hero.js runs the grid, the starfield and the comet on this page as it does
// on the home page; this file owns only the canvas in the right column. It
// reads the same --g-canvas-* channels, so the light theme is ink on paper
// here too, and it stops drawing whenever the canvas is off screen or the tab
// is hidden.
(function () {
  var canvas = document.getElementById('ln-path');
  if (!canvas) return;
  var ctx = canvas.getContext('2d');
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // ---- Theme ink -----------------------------------------------------------
  var INK = { line: '241,239,236', core: '255,255,255', body: [] }, blend = 'lighter', MONO = 'monospace';
  function readInk() {
    var cs = getComputedStyle(document.documentElement);
    function ch(name, fallback) {
      var v = cs.getPropertyValue('--g-canvas-' + name).trim();
      return v ? v.replace(/\s+/g, ',') : fallback;
    }
    INK.line = ch('line', '241,239,236');
    INK.core = ch('core', '255,255,255');
    INK.body = [ch('body-a', '241,239,236'), ch('body-b', '127,182,220'), ch('body-c', '111,169,206')];
    MONO = cs.getPropertyValue('--g-font-mono').trim() || 'monospace';
    blend = document.documentElement.getAttribute('data-theme') === 'light' ? 'source-over' : 'lighter';
  }
  var SPRITE = 48, sprites = [], coreSprite = null;
  function sprite(rgb, coreA, coreR) {
    var c = document.createElement('canvas');
    c.width = c.height = SPRITE;
    var g = c.getContext('2d'), h = SPRITE / 2;
    var grad = g.createRadialGradient(h, h, 0, h, h, h);
    grad.addColorStop(0, 'rgba(' + rgb + ',0.8)');
    grad.addColorStop(0.32, 'rgba(' + rgb + ',0.2)');
    grad.addColorStop(1, 'rgba(' + rgb + ',0)');
    g.fillStyle = grad; g.fillRect(0, 0, SPRITE, SPRITE);
    g.fillStyle = 'rgba(' + INK.core + ',' + coreA + ')';
    g.beginPath(); g.arc(h, h, coreR, 0, 6.28318); g.fill();
    return c;
  }
  function buildSprites() {
    sprites = INK.body.map(function (rgb) { return sprite(rgb, 0.92, 2.2); });
    coreSprite = sprite(INK.line, 0.95, 3.2);
  }
  readInk(); buildSprites();

  // ---- The archive, in model units -----------------------------------------
  var SPAN = 3.0;
  var N = 120, S = 8, SEG = 22, M = (S - 1) * SEG + 1;
  var AX0 = new Float32Array(N), AY0 = new Float32Array(N), APH = new Float32Array(N), AW = new Float32Array(N);
  var AX = new Float32Array(N), AY = new Float32Array(N), AK = new Uint8Array(N), AS = new Float32Array(N);

  // Seeded, so every visit draws the same archive.
  var seedState = 11;
  function rand() { seedState = (seedState * 16807) % 2147483647; return (seedState - 1) / 2147483646; }
  // The first two sources are the start and the goal.
  AX0[0] = -1.12; AY0[0] = 0.78; AX0[1] = 1.12; AY0[1] = -0.78;
  (function () {
    var placed = 2, guard = 0, gap = 0.19;
    while (placed < N) {
      if (++guard % 800 === 0) gap *= 0.94;      // loosen until all fit
      var r = 1.38 * Math.sqrt(rand()), a = rand() * Math.PI * 2;
      var x = r * Math.cos(a), y = r * Math.sin(a), ok = true;
      for (var i = 0; i < placed && ok; i++) if (Math.hypot(x - AX0[i], y - AY0[i]) < gap) ok = false;
      if (ok) { AX0[placed] = x; AY0[placed] = y; placed++; }
    }
    for (var k = 0; k < N; k++) {
      APH[k] = rand() * Math.PI * 2; AW[k] = 0.18 + rand() * 0.22;
      AK[k] = rand() < 0.6 ? 0 : (rand() < 0.55 ? 1 : 2);
      AS[k] = rand() < 0.12 ? 1.05 : 0.55 + rand() * 0.3;
    }
  })();

  // ---- The route -----------------------------------------------------------
  var AT = new Int16Array(S).fill(-1);           // the source each step stands on
  var SX = new Float32Array(S), SY = new Float32Array(S), SVX = new Float32Array(S), SVY = new Float32Array(S);
  var CX = new Float32Array(M), CY = new Float32Array(M);
  var KEEP = 0.06;                               // how much nearer a source must be to take over
  var lead = 0;                                  // the step under the pointer

  function nearest(x, y, step) {
    var best = -1, bd = 1e9;
    for (var i = 2; i < N; i++) {
      var taken = false;
      for (var s = 1; s < S - 1; s++) if (s !== step && AT[s] === i) taken = true;
      if (taken) continue;
      var d = Math.hypot(AX0[i] - x, AY0[i] - y) - (AT[step] === i ? KEEP : 0);
      if (d < bd) { bd = d; best = i; }
    }
    return best;
  }
  // Lead the whole route through (x, y).
  function route(x, y) {
    var r = Math.hypot(x, y);
    if (r > 1.3) { x *= 1.3 / r; y *= 1.3 / r; }
    var ax = AX0[0], ay = AY0[0], zx = AX0[1], zy = AY0[1];
    var before = Math.hypot(x - ax, y - ay), after = Math.hypot(zx - x, zy - y);
    var at = Math.max(1, Math.min(S - 2, (S - 1) * before / (before + after)));
    // Hold the leading step until the pointer is clearly in the next one's
    // share, or the numbers swap back and forth on the border.
    if (!lead || Math.abs(at - lead) > 0.65) lead = Math.round(at);
    AT[0] = 0; AT[S - 1] = 1;
    AT[lead] = nearest(x, y, lead);
    for (var s = 1; s < S - 1; s++) {
      if (s === lead) continue;
      var way = s < lead, u = way ? s / lead : (s - lead) / (S - 1 - lead);
      var fx = way ? ax : x, fy = way ? ay : y, tx = way ? x : zx, ty = way ? y : zy;
      // A slight bow on each half, opposite ways, so it reads as a path and
      // not as two ruled lines.
      var bow = (way ? 0.16 : -0.16) * Math.sin(u * Math.PI);
      AT[s] = nearest(fx + (tx - fx) * u - (ty - fy) * bow, fy + (ty - fy) * u + (tx - fx) * bow, s);
    }
  }

  function place(time, dt) {
    for (var i = 0; i < N; i++) {
      var w = AW[i] * time + APH[i];
      AX[i] = AX0[i] + 0.02 * Math.cos(w); AY[i] = AY0[i] + 0.016 * Math.sin(w * 1.3);
    }
    // Each step glides from its old source to its new one.
    for (var s = 0; s < S; s++) {
      SVX[s] += (150 * (AX[AT[s]] - SX[s]) - 21 * SVX[s]) * dt;
      SVY[s] += (150 * (AY[AT[s]] - SY[s]) - 21 * SVY[s]) * dt;
      SX[s] += SVX[s] * dt; SY[s] += SVY[s] * dt;
    }
    // Catmull-Rom through the steps, ends clamped.
    var m = 0;
    for (var k = 0; k < S - 1; k++) {
      var p0 = k > 0 ? k - 1 : 0, p3 = k + 2 < S ? k + 2 : S - 1;
      for (var j = 0; j < SEG; j++) {
        var t = j / SEG, t2 = t * t, t3 = t2 * t;
        CX[m] = 0.5 * (2 * SX[k] + (-SX[p0] + SX[k + 1]) * t + (2 * SX[p0] - 5 * SX[k] + 4 * SX[k + 1] - SX[p3]) * t2 + (-SX[p0] + 3 * SX[k] - 3 * SX[k + 1] + SX[p3]) * t3);
        CY[m] = 0.5 * (2 * SY[k] + (-SY[p0] + SY[k + 1]) * t + (2 * SY[p0] - 5 * SY[k] + 4 * SY[k + 1] - SY[p3]) * t2 + (-SY[p0] + 3 * SY[k] - 3 * SY[k + 1] + SY[p3]) * t3);
        m++;
      }
    }
    CX[m] = SX[S - 1]; CY[m] = SY[S - 1];
  }
  function standStill(time) {
    for (var s = 0; s < S; s++) { SX[s] = AX0[AT[s]]; SY[s] = AY0[AT[s]]; SVX[s] = SVY[s] = 0; }
    place(time, 0);
  }

  // ---- Pointer -------------------------------------------------------------
  var REACH = 1.6;
  var curX = 0, curY = 0, curOn = false, held = 0;
  var W = 0, H = 0, dpr = 1, scale = 1, cx = 0, cy = 0;
  function pointerTo(x, y) {
    if (!W) return;
    var r = canvas.getBoundingClientRect();
    curX = (x - r.left - cx) / scale;
    curY = (y - r.top - cy) / scale;
    curOn = true;
  }
  var hero = document.getElementById('top');
  if (hero && !reduce) {
    hero.addEventListener('pointermove', function (e) {
      if (e.pointerType === 'touch' && !curOn) return;
      pointerTo(e.clientX, e.clientY);
    }, { passive: true });
    hero.addEventListener('pointerdown', function (e) {
      if (e.pointerType === 'touch') pointerTo(e.clientX, e.clientY);
    }, { passive: true });
    hero.addEventListener('pointerleave', function (e) {
      if (e.pointerType !== 'touch') curOn = false;
    }, { passive: true });
    ['pointerup', 'pointercancel'].forEach(function (ev) {
      hero.addEventListener(ev, function (e) {
        if (e.pointerType === 'touch') curOn = false;
      }, { passive: true });
    });
  }

  // ---- Drawing -------------------------------------------------------------
  var TRIP = 7, REST = 2.2, trip = 0, clock = 0;  // seconds walking, seconds lit at the goal
  var LABELS = ['01', '02', '03', '04', '05', '06', '07', '08'];
  function trace(from, to) {
    ctx.beginPath();
    ctx.moveTo(cx + CX[from] * scale, cy + CY[from] * scale);
    for (var m = from + 1; m <= to; m++) ctx.lineTo(cx + CX[m] * scale, cy + CY[m] * scale);
    ctx.stroke();
  }
  // A number sits on the outside of its bend, or square to a straight run, so
  // the route never crosses it. It eases to a new side instead of jumping.
  var NX = new Float32Array(S), NY = new Float32Array(S), seated = false;
  function seatLabels() {
    for (var k = 0; k < S; k++) {
      var a = Math.max(0, k - 1), b = Math.min(S - 1, k + 1);
      var ax = SX[a] - SX[k], ay = SY[a] - SY[k], bx = SX[b] - SX[k], by = SY[b] - SY[k];
      var al = Math.hypot(ax, ay) || 1, bl = Math.hypot(bx, by) || 1;
      var x = -(ax / al + bx / bl), y = -(ay / al + by / bl), l = Math.hypot(x, y);
      if (l < 0.35 || a === k || b === k) {
        x = by / bl - ay / al; y = ax / al - bx / bl; l = Math.hypot(x, y) || 1;
        if (y > 0) { x = -x; y = -y; }
      }
      NX[k] += (x / l - NX[k]) * (seated ? 0.12 : 1); NY[k] += (y / l - NY[k]) * (seated ? 0.12 : 1);
    }
    seated = true;
  }
  function render() {
    if (!W) return;
    seatLabels();
    var prog = reduce ? 1 : Math.min(1, trip / TRIP);
    prog = prog < 0.5 ? 2 * prog * prog : 1 - Math.pow(-2 * prog + 2, 2) / 2;
    var fade = !reduce && trip > TRIP + REST - 0.6 ? Math.max(0, (TRIP + REST - trip) / 0.6) : 1;
    var head = Math.floor(prog * (M - 1));

    ctx.clearRect(0, 0, W, H);
    ctx.globalCompositeOperation = blend;

    for (var i = 0; i < N; i++) {
      var s = 9 * AS[i];
      ctx.globalAlpha = 0.5;
      ctx.drawImage(sprites[AK[i]], cx + AX[i] * scale - s, cy + AY[i] * scale - s, s * 2, s * 2);
    }
    ctx.globalAlpha = 1;

    // The route ahead, dashed; the route walked, solid; all of it solid while
    // the reader is choosing it.
    ctx.lineJoin = 'round';
    ctx.lineWidth = 1.25;
    ctx.setLineDash([2, 5]);
    ctx.strokeStyle = 'rgba(' + INK.line + ',0.42)';
    trace(0, M - 1);
    ctx.setLineDash([]);
    ctx.lineWidth = 2;
    if (head > 0) {
      ctx.strokeStyle = 'rgba(' + INK.body[1] + ',' + (0.85 * fade * (1 - held)).toFixed(3) + ')';
      trace(0, head);
    }
    if (held > 0.01) {
      ctx.strokeStyle = 'rgba(' + INK.body[1] + ',' + (0.9 * held).toFixed(3) + ')';
      trace(0, M - 1);
    }

    ctx.font = '500 ' + Math.max(11, Math.round(scale * 0.078)) + 'px ' + MONO;
    ctx.textBaseline = 'middle'; ctx.textAlign = 'center';
    for (var k = 0; k < S; k++) {
      var x = cx + SX[k] * scale, y = cy + SY[k] * scale;
      var lit = Math.max(head >= k * SEG ? fade : 0, held);
      var r = 13 + 6 * lit + (k === lead ? 12 * held : 0);
      if (lit > 0.02) {
        ctx.globalAlpha = lit;
        ctx.drawImage(sprites[1], x - r, y - r, r * 2, r * 2);
        ctx.globalAlpha = 1;
      }
      ctx.globalCompositeOperation = 'source-over';
      ctx.lineWidth = 1.4;
      ctx.strokeStyle = 'rgba(' + INK.body[1] + ',' + (0.65 + 0.35 * lit).toFixed(3) + ')';
      ctx.beginPath(); ctx.arc(x, y, 5.5, 0, 6.28318); ctx.stroke();
      ctx.fillStyle = 'rgba(' + INK.line + ',' + (0.65 + 0.35 * lit).toFixed(3) + ')';
      ctx.fillText(LABELS[k], x + NX[k] * 20, y + NY[k] * 18);
      ctx.globalCompositeOperation = blend;
    }

    if (!reduce && held < 1 && fade > 0) {
      ctx.globalAlpha = fade * (1 - held);
      ctx.drawImage(coreSprite, cx + CX[head] * scale - 16, cy + CY[head] * scale - 16, 32, 32);
      ctx.globalAlpha = 1;
    }
    ctx.globalCompositeOperation = 'source-over';
  }
  function size() {
    var r = canvas.getBoundingClientRect();
    if (!r.width) return;
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    W = r.width; H = r.height; cx = W / 2; cy = H / 2;
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    scale = Math.min(W, H) / SPAN;
    if (reduce || !running) render();
  }

  // ---- Loop ----------------------------------------------------------------
  var nameEl = document.getElementById('ln-path-name');
  var subEl = document.getElementById('ln-path-sub');
  var WAYS = [[-0.35, -0.55], [0.45, 0.6], [0.05, 0.1]], way = 2, yours = false;
  var running = false, visible = true, lastT = 0;
  function frame(now) {
    if (!visible || document.hidden) { running = false; return; }
    if (!W) size();
    var dt = lastT ? Math.min(0.033, (now - lastT) / 1000) : 0.016;
    lastT = now; clock += dt;
    var on = curOn && Math.hypot(curX, curY) < REACH;
    held += ((on ? 1 : 0) - held) * Math.min(1, dt * (on ? 12 : 4));
    if (held < 0.004) held = 0;
    if (on) {
      route(curX, curY);
      trip = 0;                                  // the walk begins when they let go
      if (!yours) {
        yours = true;
        if (nameEl) nameEl.textContent = 'Your route';
        if (subEl) subEl.textContent = 'same start, same goal, your way through';
      }
    } else {
      trip += dt;
      if (trip > TRIP + REST) {
        trip = 0;
        if (!yours) { way = (way + 1) % WAYS.length; route(WAYS[way][0], WAYS[way][1]); }
      }
    }
    place(clock, dt);
    render();
    requestAnimationFrame(frame);
  }
  function start() {
    if (running || reduce || !visible || document.hidden) return;
    running = true; lastT = 0;
    requestAnimationFrame(frame);
  }

  route(WAYS[way][0], WAYS[way][1]);
  standStill(0);
  size();
  listen(window, 'resize', size);
  if (window.ResizeObserver) new ResizeObserver(size).observe(canvas);
  listen(window, 'gravitas:theme', function () {
    readInk(); buildSprites();
    if (reduce || !running) render();
  });
  if (reduce) return;                            // no motion: the whole route walked
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(function (entries) {
      visible = entries[0].isIntersecting;
      start();
    }).observe(canvas);
  }
  listen(document, 'visibilitychange', start);
  start();
})();
});
