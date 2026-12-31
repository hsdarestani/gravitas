(globalThis.GQPages?.define || ((name, mount) => mount()))('home-fields', function (pageLife) {
  const { requestAnimationFrame, IntersectionObserver, ResizeObserver } = pageLife || globalThis;
  const listen = pageLife?.listen || ((target, ...args) => target.addEventListener(...args));
// Home hero: one figure, many fields.
//
// The home hero showed one figure, the two-body orbit in hero.js. Next to the
// name and the grid it told people in user testing (December 2026) that the
// site was about physics and astronomy only; one reader asked to see their own
// field. So the orbit is now the first of several, and this file owns the
// others, on a second canvas laid over it. The same 246 bodies take the shape
// of each field, and in each the pointer does the thing that field is about:
//
//   Physics      , hero.js's orbit, and here the dust around it.
//   Biology      , a double helix. It unzips where you point, strands apart
//                  and base pairs split, as it does when a cell copies it.
//   Artificial Intelligence , a neural network. The node you touch lights the
//                  ones that listen to it, layer after layer.
//   Ecology      , a tree. The pointer is light: what the crown catches runs
//                  down the wood into the roots.
//   Chemistry    , a molecule of caffeine. The pointer is heat, and heat is
//                  motion: the atoms near it shake, and settle when it leaves.
//   Neuroscience , a brain. The place you touch fires, and the signal runs
//                  outwards over its folds, fading as it goes.
//
// These are drawings of an idea, not Labs, and no Topic is implied by them.
//
// There is no list of fields to press. Five named chips stood here for a day:
// readers did not like them, and five names read as the only five. Now one name
// is shown between two arrows, a swipe does the same on touch, and until the
// reader steers, the figure moves on by itself every TURN seconds, never while
// the pointer is on it. While another field is up, hero.js rests the orbit
// ([data-resting]), so two figures are computed only while one becomes the other.
//
// It reads the same --g-canvas-* channels as hero.js, so the light theme is ink
// on paper here too, and it stops whenever the canvas is off screen or the tab
// is hidden. Under reduced motion each field is one still, and the arrows
// still switch between them.
(function () {
  var canvas = document.getElementById('lp-fields');
  if (!canvas) return;
  var ctx = canvas.getContext('2d');
  var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // ---- Theme ink -----------------------------------------------------------
  var INK = { line: '241,239,236', core: '255,255,255', body: [] }, blend = 'lighter';
  function readInk() {
    var cs = getComputedStyle(document.documentElement);
    function ch(name, fallback) {
      var v = cs.getPropertyValue('--g-canvas-' + name).trim();
      return v ? v.replace(/\s+/g, ',') : fallback;
    }
    INK.line = ch('line', '241,239,236');
    INK.core = ch('core', '255,255,255');
    INK.body = [ch('body-a', '241,239,236'), ch('body-b', '127,182,220'), ch('body-c', '111,169,206')];
    blend = document.documentElement.getAttribute('data-theme') === 'light' ? 'source-over' : 'lighter';
  }
  var SPRITE = 48, sprites = [];
  function sprite(rgb) {
    var c = document.createElement('canvas');
    c.width = c.height = SPRITE;
    var g = c.getContext('2d'), h = SPRITE / 2;
    var grad = g.createRadialGradient(h, h, 0, h, h, h);
    grad.addColorStop(0, 'rgba(' + rgb + ',0.8)');
    grad.addColorStop(0.32, 'rgba(' + rgb + ',0.2)');
    grad.addColorStop(1, 'rgba(' + rgb + ',0)');
    g.fillStyle = grad; g.fillRect(0, 0, SPRITE, SPRITE);
    g.fillStyle = 'rgba(' + rgb + ',0.95)';
    g.beginPath(); g.arc(h, h, 5, 0, 6.28318); g.fill();
    return c;
  }
  function buildSprites() { sprites = INK.body.map(sprite); }
  readInk(); buildSprites();

  // ---- The bodies ----------------------------------------------------------
  var SPAN = 3.0;
  var BEADS = 73, RUNGS = 25;             // the helix sets the number of bodies
  var N = BEADS * 2 + RUNGS * 4;
  var X = new Float32Array(N), Y = new Float32Array(N), VX = new Float32Array(N), VY = new Float32Array(N);
  var TX = new Float32Array(N), TY = new Float32Array(N);
  var SZ = new Float32Array(N), AL = new Float32Array(N), CO = new Uint8Array(N);

  // Seeded, so every visit draws the same figures.
  var seedState = 11;
  function rand() { seedState = (seedState * 16807) % 2147483647; return (seedState - 1) / 2147483646; }
  // A second stream for the fine points, so that how many there are does not
  // change the shape they lie on.
  var grainState = 5;
  function grain() { grainState = (grainState * 48271) % 2147483647; return (grainState - 1) / 2147483646; }
  function clamp01(v) { return v < 0 ? 0 : v > 1 ? 1 : v; }

  var infl = 0, mX = 0, mY = 0, clock = 0, links = 0;
  var W = 0, H = 0, dpr = 1, scale = 1, cx = 0, cy = 0;
  function px(x) { return cx + x * scale; }
  function py(y) { return cy + y * scale; }

  function spring(i, k, c, dt) {
    VX[i] += (k * (TX[i] - X[i]) - c * VX[i]) * dt;
    VY[i] += (k * (TY[i] - Y[i]) - c * VY[i]) * dt;
    X[i] += VX[i] * dt; Y[i] += VY[i] * dt;
  }
  function springAll(dt) { for (var i = 0; i < N; i++) spring(i, 60, 15, dt); }
  function line(a, b, rgb, alpha) {
    if (alpha < 0.02) return;
    ctx.strokeStyle = 'rgba(' + rgb + ',' + alpha.toFixed(3) + ')';
    ctx.beginPath(); ctx.moveTo(px(X[a]), py(Y[a])); ctx.lineTo(px(X[b]), py(Y[b])); ctx.stroke();
  }
  function bodies() {
    for (var i = 0; i < N; i++) {
      var s = SZ[i] * scale;
      ctx.globalAlpha = clamp01(AL[i]);
      ctx.drawImage(sprites[CO[i]], px(X[i]) - s, py(Y[i]) - s, s * 2, s * 2);
    }
    ctx.globalAlpha = 1;
  }

  // ---- Biology: the double helix -------------------------------------------
  var helix = (function () {
    var TILT = 0.38, ca = Math.cos(TILT), sa = Math.sin(TILT), R = 0.36, LEN = 1.28;
    var OPEN = new Float32Array(BEADS);
    var q = [0, 0, 0, 0];                  // across and depth, strand one then two
    function strands(s, o) {
      var ph = s * 4.2 + clock * 0.55;
      q[0] = R * Math.cos(ph) * (1 - o) + 0.56 * o; q[1] = Math.sin(ph) * (1 - o);
      q[2] = R * Math.cos(ph + 2.5) * (1 - o) - 0.56 * o; q[3] = Math.sin(ph + 2.5) * (1 - o);
    }
    function put(i, u, s, z, size, colour) {
      TX[i] = u * ca - s * sa; TY[i] = u * sa + s * ca;
      SZ[i] = size * (1 + 0.28 * z); AL[i] = 0.68 + 0.3 * z; CO[i] = colour;
    }
    return {
      step: function (dt) {
        // The pointer, along the axis and across it.
        var along = -mX * sa + mY * ca, across = mX * ca + mY * sa;
        var near = infl * Math.exp(-across * across / 0.72);
        for (var b = 0; b < BEADS; b++) {
          var s = -LEN + 2 * LEN * b / (BEADS - 1), d = s - along;
          var o = OPEN[b] = near * Math.exp(-d * d / 0.13);
          strands(s, o);
          put(b, q[0], s, q[1], 0.055, 0);
          put(BEADS + b, q[2], s, q[3], 0.055, 1);
          if (b % 3) continue;
          var at = BEADS * 2 + b / 3 * 4;
          for (var k = 0; k < 4; k++) {
            // Two bases belong to each strand and stay with it when it opens.
            var f = k < 2 ? (k + 1) * 0.2 * (1 - 0.45 * o) : 1 - (4 - k) * 0.2 * (1 - 0.45 * o);
            put(at + k, q[0] + (q[2] - q[0]) * f, s, q[1] + (q[3] - q[1]) * f, 0.036, k < 2 ? 0 : 1);
          }
        }
        springAll(dt);
      },
      draw: function () {
        ctx.lineWidth = 1.75;
        for (var b = 1; b < BEADS; b++) {
          line(b - 1, b, INK.body[0], links * AL[b] * 0.6);
          line(BEADS + b - 1, BEADS + b, INK.body[1], links * AL[BEADS + b] * 0.75);
        }
        ctx.lineWidth = 1.25;
        for (var r = 0; r < RUNGS; r++) {
          var at = BEADS * 2 + r * 4;
          line(r * 3, at + 1, INK.body[0], links * 0.42);
          line(BEADS + r * 3, at + 2, INK.body[1], links * 0.5);
          line(at + 1, at + 2, INK.line, links * 0.4 * clamp01(1 - OPEN[r * 3] * 3));
        }
        bodies();
      }
    };
  })();

  // ---- Solid figures: the brain and the tree ----------------------------------
  // Both were drawn in lines first, several ways, and looked like diagrams or
  // like a child's drawing beside the helix, which has depth. So these two are
  // solids, scanned in fine points: every point has a place in space and a
  // surface that faces somewhere, one light falls on them, and they turn a
  // little. The 246 bodies are points of the same surface. The fine ones come
  // out of the nearest body as the figure forms and fold back into it when it
  // leaves, so the change from field to field is still the bodies' journey.
  //
  // They are kept plain on purpose, few folds and few limbs, because the other
  // three are plain. Cut the forms to calm them, not the points: with too few
  // points the folds go and the tree looks starved.
  function solid(spec) {
    var P = null, M = 0, HOST, SX, SY, SZ3, FX, FY, FZ, heat, tone, bins = [];
    var LX = -0.5, LY = -0.66, LZ = 0.56, CELL = 0.055, GRID = 64, deep = new Float32Array(GRID * GRID);
    function build() {
      if (P) return;
      P = spec.points(scale < 125 ? 0.8 : 1); M = P.length;
      // Shuffled, so that the first N are bodies spread over the whole figure and
      // a small screen can draw only the first part of the rest.
      for (var i = 0; i < M; i++) { var o = i + Math.floor(rand() * (M - i)), t = P[i]; P[i] = P[o]; P[o] = t; }
      HOST = new Uint8Array(M); SX = new Float32Array(M); SY = new Float32Array(M); SZ3 = new Float32Array(M);
      FX = new Float32Array(M); FY = new Float32Array(M); FZ = new Float32Array(M);
      heat = new Float32Array(M); tone = new Float32Array(M);
      for (var a = 0; a < M; a++) {
        var bd = 99;
        for (var b = 0; b < N; b++) {
          var dx = P[a].x - P[b].x, dy = P[a].y - P[b].y, dz = P[a].z - P[b].z, d = dx * dx + dy * dy + dz * dz;
          if (d < bd) { bd = d; HOST[a] = b; }
        }
      }
      for (var c = 0; c < 24; c++) bins.push([]);
    }
    // How many points are drawn: fewer when the device cannot keep up.
    var share = 1, pace = 0.016;
    function few() { return Math.round(M * share); }
    var view = { x: 0, y: 0, z: 0 }, moved = [0, 0, 0];
    function project(x, y, z, yaw, pitch) {
      var ca = Math.cos(yaw), sa = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
      var x1 = x * ca + z * sa, z1 = z * ca - x * sa, y1 = y * cp + z1 * sp, z2 = z1 * cp - y * sp, f = 5 / (5 - z2);
      view.x = x1 * f; view.y = y1 * f; view.z = z2;
    }
    var self = {
      build: build, yaw: 0, pitch: 0,
      project: function (p) { project(p.x, p.y, p.z, self.yaw, self.pitch); return view; },
      // The point of the figure under the pointer, if there is one.
      under: function (x, y, reach) {
        var best = -1, bd = reach * reach;
        for (var i = 0; i < few(); i++) {
          if (tone[i] <= 0) continue;
          var d = (SX[i] - x) * (SX[i] - x) + (SY[i] - y) * (SY[i] - y);
          if (d < bd) { bd = d; best = i; }
        }
        return best < 0 ? null : P[best];
      },
      enter: function () { build(); heat.fill(0); if (spec.enter) spec.enter(self); },
      step: function (dt) {
        pace += (dt - pace) * 0.05;
        if (pace > 0.027 && share > (spec.opaque ? 0.75 : 0.5)) { share *= 0.88; pace = 0.016; }
        var turn = spec.turn(clock), ca, sa, cp, sp;
        self.yaw = turn[0]; self.pitch = turn[1];
        if (spec.act) spec.act(self, dt);
        ca = Math.cos(turn[0]); sa = Math.sin(turn[0]); cp = Math.cos(turn[1]); sp = Math.sin(turn[1]);
        var paper = blend === 'source-over', i, p, g;
        deep.fill(-9);
        for (i = 0; i < few(); i++) {
          p = P[i];
          var sway = spec.sway ? spec.sway(p) : 0;
          var x = p.x + sway, y = p.y, z = p.z;
          if (spec.move) { spec.move(p, moved); x += moved[0]; y += moved[1]; z += moved[2]; }
          var x1 = x * ca + z * sa, z1 = z * ca - x * sa, y1 = y * cp + z1 * sp, z2 = z1 * cp - y * sp, f = 5 / (5 - z2);
          SX[i] = x1 * f; SY[i] = y1 * f; SZ3[i] = z2;
          var n1 = p.nz * ca - p.nx * sa;
          FX[i] = p.nx * ca + p.nz * sa; FY[i] = p.ny * cp + n1 * sp; FZ[i] = n1 * cp - p.ny * sp;
          if (spec.opaque && FZ[i] > 0) {
            g = (Math.floor(SX[i] / CELL) + 32) + GRID * (Math.floor(SY[i] / CELL) + 32);
            if (z2 > deep[g]) deep[g] = z2;
          }
        }
        for (i = 0; i < few(); i++) {
          p = P[i];
          var s, h;
          if (spec.opaque) {
            g = (Math.floor(SX[i] / CELL) + 32) + GRID * (Math.floor(SY[i] / CELL) + 32);
            if (FZ[i] < 0.02 || SZ3[i] < deep[g] - (spec.depth || 0.2)) { tone[i] = heat[i] = 0; continue; }
          }
          h = heat[i] = Math.max(spec.heat(p, SX[i], SY[i]), heat[i] - dt * 1.7);
          var lamp = Math.max(0, FX[i] * LX + FY[i] * LY + FZ[i] * LZ);
          var rim = 1 - FZ[i];
          s = p.t * (0.16 + 0.84 * lamp);
          if (spec.opaque) s = 1.3 * s + 0.35 * p.t * rim * rim * rim;      // the edge catches light
          else s *= clamp01(0.72 + 0.42 * SZ3[i]);                       // what is far is fainter
          // On paper the figure is ink, so it is the shade that is drawn.
          if (paper) s = spec.opaque ? 0.3 + 0.7 * (1 - clamp01(s * 0.85)) : 0.3 + 0.6 * p.t * (1 - 0.7 * lamp);
          tone[i] = clamp01(Math.max(0.03, s) + h);
        }
        for (i = 0; i < N; i++) {
          TX[i] = SX[i]; TY[i] = SY[i];
          SZ[i] = 0.034 - 0.014 * links + 0.05 * heat[i];
          AL[i] = 0.75 * (1 - links) + links * (tone[i] ? 0.28 * tone[i] + 0.7 * heat[i] : 0);
          CO[i] = heat[i] > 0.25 || i % 3 === 0 ? 0 : 1;
        }
        springAll(dt);
      },
      draw: function () {
        var i, b, open = links * links * (3 - 2 * links), dot = Math.max(1.2, scale * 0.0102);
        for (b = 0; b < 24; b++) bins[b].length = 0;
        for (i = 0; i < few(); i++) {
          if (tone[i] <= 0) continue;
          var bright = heat[i] > 0.22 || tone[i] * (0.8 + 0.4 * P[i].c) > 0.62;
          bins[(bright ? 0 : 12) + Math.min(11, Math.floor(tone[i] * 12))].push(i);
        }
        for (b = 0; b < 24; b++) {
          if (!bins[b].length) continue;
          ctx.fillStyle = 'rgba(' + INK.body[b < 12 ? 0 : 1] + ',' + (open * (b % 12 + 1) / 12).toFixed(3) + ')';
          for (var k = 0; k < bins[b].length; k++) {
            i = bins[b][k];
            var q = HOST[i], w = dot * P[i].w * (1 + 0.7 * heat[i]);
            ctx.fillRect(px(X[q] + (SX[i] - TX[q]) * open) - w / 2, py(Y[q] + (SY[i] - TY[q]) * open) - w / 2, w, w);
          }
        }
        bodies();
        if (spec.over) spec.over(self);
      },
      still: function () { for (var i = 0; i < 40; i++) { clock += 0.03; this.step(0.03); } }
    };
    return self;
  }
  function dir(from) {
    var z = 2 * from() - 1, a = from() * 6.28318, r = Math.sqrt(1 - z * z);
    return [r * Math.cos(a), r * Math.sin(a), z];
  }

  // ---- Neuroscience: a brain that fires --------------------------------------
  // The folds are the zero lines of a field of equal waves in random directions,
  // which wander and fork as real ones do.
  var brain = (function () {
    var waves = [], next = 0, last = null;
    function field(k, count) {
      var w = [];
      for (var i = 0; i < count; i++) { var d = dir(rand); w.push([d[0] * k, d[1] * k, d[2] * k, rand() * 6.28318]); }
      return function (x, y, z) {
        for (var i = 0, s = 0; i < count; i++) s += Math.cos(w[i][0] * x + w[i][1] * y + w[i][2] * z + w[i][3]);
        return s / Math.sqrt(count / 2);
      };
    }
    function points(dense) {
      seedState = 300;                        // chosen for its folds
      var folds = field(13, 20), out = [];
      function ridge(g) { g = clamp01(Math.abs(g) / 0.6); return g * g * (3 - 2 * g); }
      // Each part is a distance from its own centre in every direction.
      function egg(a, up, down, c, deepness, pattern, gap) {
        return function (u) {
          var b = u[1] < 0 ? up : down;
          var r = 1 / Math.sqrt(u[0] * u[0] / (a * a) + u[1] * u[1] / (b * b) + u[2] * u[2] / (c * c));
          var h = pattern(u[0] * r, u[1] * r, u[2] * r);
          if (gap) { var m = Math.exp(-Math.pow(u[2] * r / 0.055, 2)) * clamp01(0.6 - u[1] * 2); h *= 1 - m; r *= 1 - 0.12 * m; }
          return [r * (1 - deepness * (1 - h)), h];
        };
      }
      var parts = [
        { at: [0, 0, 0], lean: 0, n: 11500, r: egg(1.14, 0.84, 0.46, 0.86, 0.07, function (x, y, z) { return ridge(folds(x, y, z)); }, true) },
        { at: [-0.2, 0.3, 0.46], lean: -0.2, n: 3000, r: egg(0.66, 0.25, 0.27, 0.34, 0.1, function (x, y, z) { return ridge(folds(x + 3, y, z)); }) },
        { at: [-0.2, 0.3, -0.46], lean: -0.2, n: 3000, r: egg(0.66, 0.25, 0.27, 0.34, 0.1, function (x, y, z) { return ridge(folds(x + 7, y, z)); }) },
        { at: [0.7, 0.44, 0], lean: 0.25, n: 3400, r: egg(0.42, 0.28, 0.3, 0.6, 0.09, function (x, y, z) { return Math.abs(Math.sin((y + 0.25 * x * x) * 26)); }) },
        { at: [0.3, 0.72, 0], lean: 0.24, n: 900, r: egg(0.145, 0.5, 0.52, 0.15, 0, function () { return 0.75; }) }
      ];
      function inside(p, part) {
        var c = Math.cos(part.lean), s = Math.sin(part.lean), x = p[0] - part.at[0], y = p[1] - part.at[1], z = p[2] - part.at[2];
        var q = [x * c + y * s, y * c - x * s, z], d = Math.hypot(q[0], q[1], q[2]) || 1;
        return d < part.r([q[0] / d, q[1] / d, q[2] / d])[0] * 0.985;
      }
      parts.forEach(function (part) {
        var c = Math.cos(part.lean), s = Math.sin(part.lean);
        function spot(u) { var r = part.r(u)[0]; return [u[0] * r, u[1] * r, u[2] * r]; }
        function norm(v) { var d = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / d, v[1] / d, v[2] / d]; }
        function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
        for (var i = 0, many = Math.round(part.n * dense); i < many; i++) {
          // Evenly spaced, not thrown at random: chance clumps hid the folds.
          var lat = 1 - 2 * (i + 0.5) / many, ring = Math.sqrt(1 - lat * lat), turn = i * 2.39996;
          var u = norm([ring * Math.cos(turn) + 0.012 * grain(), lat + 0.012 * grain(), ring * Math.sin(turn)]), here = spot(u), side = norm(cross(u, Math.abs(u[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0])), other = cross(u, side), E = 0.012;
          var a = spot(norm([u[0] + side[0] * E, u[1] + side[1] * E, u[2] + side[2] * E])), b = spot(norm([u[0] + other[0] * E, u[1] + other[1] * E, u[2] + other[2] * E]));
          var m = norm(cross([a[0] - here[0], a[1] - here[1], a[2] - here[2]], [b[0] - here[0], b[1] - here[1], b[2] - here[2]]));
          if (m[0] * u[0] + m[1] * u[1] + m[2] * u[2] < 0) m = [-m[0], -m[1], -m[2]];
          var p = [here[0] * c - here[1] * s + part.at[0], here[1] * c + here[0] * s + part.at[1], here[2] + part.at[2]];
          if (parts.some(function (o) { return o !== part && inside(p, o); })) continue;
          var h = part.r(u)[1];
          if (h < 0.36) continue;                                    // the furrows stay dark
          out.push({ x: p[0] - 0.05, y: p[1] - 0.12, z: p[2], nx: m[0] * c - m[1] * s, ny: m[1] * c + m[0] * s, nz: m[2], t: 0.1 + 1.0 * h * h, c: 0.5, w: 1 + 0.15 * grain() });
        }
      });
      return out;
    }
    function fire(p, power) { if (p && waves.length < 5) waves.push({ x: p.x, y: p.y, z: p.z, t: 0, power: power }); }
    return solid({
      points: points, opaque: true,
      enter: function () { waves.length = 0; last = null; next = clock + 1.1; },
      // Never far from the side view, which is the one people know.
      turn: function (t) { return [0.2 + 0.36 * Math.sin(t * 0.32), 0.1]; },
      act: function (me, dt) {
        for (var w = waves.length - 1; w >= 0; w--) { waves[w].t += dt; if (waves[w].t > 1.7) waves.splice(w, 1); }
        var on = infl > 0.3, moved = !last || Math.hypot(mX - last[0], mY - last[1]) > 0.3;
        if (on && (moved || clock > next)) {
          var p = me.under(mX, mY, 0.14);
          if (p) { fire(p, 0.9); last = [mX, mY]; next = clock + 1.2; }
        } else if (!on && clock > next) {
          last = null; next = clock + 2.4;
          fire(me.under(-0.7 + 1.4 * rand(), -0.7 + 0.8 * rand(), 0.2), 0.6);
        }
      },
      heat: function (p) {
        for (var v = 0, h = 0; v < waves.length; v++) {
          var u = waves[v], ex = p.x - u.x, ey = p.y - u.y, ez = p.z - u.z;
          var off = (Math.sqrt(ex * ex + ey * ey + ez * ez) - u.t * 1.05) / 0.085;
          if (off > -2.5 && off < 2.5) h = Math.max(h, u.power * (1 - u.t / 1.7) * Math.exp(-off * off) * p.t);
        }
        return h;
      }
    });
  })();

  // ---- Ecology: a tree and its roots ------------------------------------------
  // It was a flock, a tree in lines and a leaf before this. Light caught in the
  // crown runs down the wood and feeds what lives below.
  var tree = (function () {
    var GROUND = 0.52, nodes = [], tips = [], ends = [], drops = [], next = 0, sunX = 0, sunY = 0;
    function points(dense) {
      seedState = 77;                         // chosen for a full, even crown
      var out = [];
      function norm(v) { var d = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / d, v[1] / d, v[2] / d]; }
      function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
      function limb(from, d, len, r, depth, last, below) {
        var at = from, STEPS = 5;
        for (var s = 0; s < STEPS; s++) {
          var a = nodes[at], side = norm(cross(d, [0.3, 0.1, 1])), other = cross(d, side);
          var r0 = r * (1 - 0.34 * s / STEPS), l = len / STEPS;
          // Bark: points around the limb, thrown into shallow ridges.
          var many = Math.ceil(l * (110 + 7000 * r0 + 170000 * r0 * r0) * (below ? 0.8 : 1) * dense);
          for (var i = 0; i < many; i++) {
            var g = grain() * 6.28318, f = grain(), h = (a.y - GROUND) * (below ? -1 : -1) + f * l;
            var flare = depth ? 1 : 1 + 1.1 * Math.exp(-Math.max(0, h) / 0.055), groove = 0.5 + 0.5 * Math.cos(g * 7 + h * 9);
            var nx = side[0] * Math.cos(g) + other[0] * Math.sin(g), ny = side[1] * Math.cos(g) + other[1] * Math.sin(g), nz = side[2] * Math.cos(g) + other[2] * Math.sin(g);
            var R = r0 * flare * (0.86 + 0.14 * groove);
            out.push({ x: a.x + d[0] * l * f + nx * R, y: a.y + d[1] * l * f + ny * R, z: a.z + d[2] * l * f + nz * R, nx: nx, ny: ny, nz: nz,
              t: (below ? 0.85 : 1.1) * (0.5 + 0.5 * (r0 > 0.02 ? groove : 0.8)), c: 0.2, w: 0.8 + 0.3 * grain(), k: 0 });
          }
          nodes.push({ x: a.x + d[0] * l, y: a.y + d[1] * l, z: a.z + d[2] * l, up: at });
          at = nodes.length - 1;
          d = norm([d[0] + 0.16 * (rand() - 0.5), d[1] + (below ? 0.035 : -0.05) + 0.12 * (rand() - 0.5), d[2] + 0.16 * (rand() - 0.5)]);
        }
        if (depth === last) { (below ? ends : tips).push(at); return; }
        var kids = below ? 2 : depth === 0 ? 5 : rand() < 0.35 ? 3 : 2, roll = rand() * 6.28318;
        var u = norm(cross(d, [0.2, 0.1, 1])), v = cross(d, u);
        for (var k = 0; k < kids; k++) {
          var q = roll + 6.28318 * k / kids + 0.3 * (rand() - 0.5), open = (depth === 0 ? 0.76 : 0.5) + 0.12 * rand();
          var c = Math.cos(open), z = Math.sin(open);
          limb(at, norm([d[0] * c + (u[0] * Math.cos(q) + v[0] * Math.sin(q)) * z, d[1] * c + (u[1] * Math.cos(q) + v[1] * Math.sin(q)) * z, d[2] * c + (u[2] * Math.cos(q) + v[2] * Math.sin(q)) * z]),
            len * (below ? 0.78 : depth ? 0.8 : 0.84) * (0.92 + 0.16 * rand()), r * (kids > 2 ? 0.55 : 0.62), depth + 1, last, below);
        }
      }
      nodes.push({ x: 0, y: GROUND, z: 0, up: -1 });
      limb(0, norm([0.05, -1, 0]), 0.47, 0.07, 0, 4, false);
      for (var r = 0; r < 5; r++) {
        var g = 6.28318 * r / 5 + 0.4 * rand();
        limb(0, norm([Math.cos(g), 0.42 + 0.5 * rand(), Math.sin(g)]), 0.36, 0.028, 1, 2, true);
      }
      // Leaves in small clouds around every twig.
      tips.forEach(function (tip) {
        var t = nodes[tip], size = 0.115 + 0.05 * rand();
        for (var i = 0; i < 52 * dense; i++) {
          var d = dir(grain), q = size * Math.pow(grain(), 0.4), x = t.x + d[0] * q * 1.2, y = t.y + d[1] * q * 0.8, z = t.z + d[2] * q * 1.2;
          // Lit as part of its own cloud and of the whole crown.
          var n = norm([d[0] * 0.45 + x, d[1] * 0.45 + (y + 0.3) * 1.2, d[2] * 0.45 + z]);
          out.push({ x: x, y: y, z: z, nx: n[0], ny: n[1], nz: n[2], t: 0.92 + 0.08 * grain(), c: 0.4, w: 1 + 0.25 * grain(), k: 1 });
        }
      });
      return out;
    }
    function drop(power) {
      // From a lit twig to the foot of the trunk and out along one root.
      var best = -1, bd = 9;
      for (var i = 0; i < 14; i++) {
        var tip = tips[Math.floor(rand() * tips.length)], v = tree.project(nodes[tip]);
        var d = Math.hypot(v.x - (infl > 0.3 ? mX : sunX), v.y - (infl > 0.3 ? mY : sunY));
        if (d < bd) { bd = d; best = tip; }
      }
      if (bd > 0.45 || drops.length > 24) return;
      for (var path = [], a = best; a >= 0; a = nodes[a].up) path.push(a);
      for (var root = [], b = ends[Math.floor(rand() * ends.length)]; b > 0; b = nodes[b].up) root.push(b);
      drops.push({ path: path.concat(root.reverse()), t: 0, power: power });
    }
    return solid({
      points: points,
      enter: function () { drops.length = 0; next = clock + 1.1; },
      turn: function (t) { return [t * 0.16, 0.1]; },
      sway: function (p) { var h = Math.max(0, GROUND - p.y); return 0.011 * h * h * Math.sin(clock * 1.1 + p.z * 1.5 + p.y); },
      act: function (me, dt) {
        sunX = 0.55 * Math.sin(clock * 0.45); sunY = -0.62 + 0.3 * sunX * sunX;
        if (clock > next) { drop(0.65 + 0.35 * infl); next = clock + (infl > 0.3 ? 0.12 : 0.45); }
        for (var p = drops.length - 1; p >= 0; p--) { drops[p].t += dt * 21; if (drops[p].t >= drops[p].path.length - 1) drops.splice(p, 1); }
      },
      heat: function (p, x, y) {
        if (!p.k) return 0;
        var h = 0, dx, dy;
        if (infl > 0) { dx = x - mX; dy = y - mY; h = 0.75 * infl * Math.exp(-(dx * dx + dy * dy) / 0.075); }
        dx = x - sunX; dy = y - sunY;
        return Math.max(h, 0.22 * (1 - infl) * Math.exp(-(dx * dx + dy * dy) / 0.09)) * (0.4 + 0.6 * p.c);
      },
      over: function (me) {
        ctx.lineCap = 'round';
        drops.forEach(function (u) {
          function spot(t) {
            t = Math.max(0, Math.min(u.path.length - 1.001, t));
            var k = Math.floor(t), f = t - k, a = nodes[u.path[k]], b = nodes[u.path[k + 1]];
            var v = me.project({ x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f, z: a.z + (b.z - a.z) * f });
            return [px(v.x), py(v.y)];
          }
          var a = spot(u.t), r = 0.036 * scale;
          ctx.globalAlpha = links * u.power;
          ctx.drawImage(sprites[0], a[0] - r, a[1] - r, r * 2, r * 2);
          ctx.globalAlpha = 1; ctx.lineWidth = 1.5;
          for (var q = 1; q < 7; q++) {
            var b = spot(u.t - q * 0.8);
            ctx.strokeStyle = 'rgba(' + INK.body[0] + ',' + (links * u.power * 0.8 * (1 - q / 7)).toFixed(3) + ')';
            ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
            a = b;
          }
        });
        ctx.lineCap = 'butt';
      }
    });
  })();

  // Fine points in a few steps of brightness, white or blue: put() then flush().
  var specks = [];
  for (var sb = 0; sb < 24; sb++) specks.push([]);
  function speck(x, y, size, tone, white) {
    if (tone > 0.02) specks[(white ? 0 : 12) + Math.min(11, Math.floor(tone * 12))].push(x, y, size);
  }
  function flush(alpha) {
    var dot = Math.max(1.2, scale * 0.0102);
    for (var b = 0; b < 24; b++) {
      var list = specks[b];
      if (list.length && alpha > 0.01) {
        ctx.fillStyle = 'rgba(' + INK.body[b < 12 ? 0 : 1] + ',' + (alpha * (b % 12 + 1) / 12).toFixed(3) + ')';
        for (var i = 0; i < list.length; i += 3) {
          var w = dot * list[i + 2];
          ctx.fillRect(px(list[i]) - w / 2, py(list[i + 1]) - w / 2, w, w);
        }
      }
      list.length = 0;
    }
  }

  // A small ball of points under the light the solids share: an atom, a node.
  var SKIN = [];
  for (var sk = 0; sk < 130; sk++) { var skY = 1 - 2 * (sk + 0.5) / 130, skR = Math.sqrt(1 - skY * skY); SKIN.push([skR * Math.cos(sk * 2.39996), skY, skR * Math.sin(sk * 2.39996)]); }
  function ball(x, y, r, near, glow) {
    var paper = blend === 'source-over', every = r * scale < 9 ? 3 : r * scale < 14 ? 2 : 1;
    for (var s = 0; s < SKIN.length; s += every) {
      var p = SKIN[s];
      if (p[2] < 0) continue;
      var lamp = Math.max(0, -0.5 * p[0] - 0.66 * p[1] + 0.56 * p[2]), tone = paper ? 0.95 - 0.6 * lamp : 0.2 + 0.95 * lamp * lamp + 0.25 * (1 - p[2]);
      speck(x + p[0] * r, y + p[1] * r, 1, clamp01(near * tone + glow), glow > 0.2 || lamp > 0.75);
    }
  }

  // ---- Artificial Intelligence: a neural network -----------------------------
  // Layers of nodes, each joined to the ones it listens to in the layer before.
  // Activity is worked out layer by layer from the first, so touching a node
  // lights what depends on it and nothing else.
  var network = (function () {
    // Drawn the way everyone draws one, in columns, but two deep, so it can turn.
    var ROWS = [4, 6, 7, 6, 4, 2], GX = [], GY = [], GZ = [], layer = [], starts = [], act = [], A = [], B = [], WT = [], out = [], into = [];
    ROWS.forEach(function (rows, l) {
      starts.push(GX.length);
      for (var i = 0; i < rows * 2; i++) { GX.push(-1.15 + l * 0.46); GY.push(((i >> 1) - (rows - 1) / 2) * 0.3); GZ.push(i & 1 ? 0.3 : -0.3); layer.push(l); }
    });
    starts.push(GX.length);
    var NODES = GX.length;
    for (var n = 0; n < NODES; n++) { act.push(0); out.push([]); into.push([]); }
    for (var b = starts[1]; b < NODES; b++) {
      var from = [], l = layer[b] - 1;
      for (var a = starts[l]; a < starts[l + 1]; a++) from.push(a);
      from.sort(function (p, q) { return Math.hypot(GY[p] - GY[b], GZ[p] - GZ[b]) - Math.hypot(GY[q] - GY[b], GZ[q] - GZ[b]); });
      from.slice(0, 6).forEach(function (a) { out[a].push(A.length); into[b].push(A.length); A.push(a); B.push(b); WT.push(0.25 + 0.75 * rand()); });
    }
    // The other bodies are signals on the links.
    var ON = [], AT = [];
    for (var s = NODES; s < N; s++) { ON.push(Math.floor(rand() * A.length)); AT.push(rand()); }
    var PXN = new Float32Array(NODES), PYN = new Float32Array(NODES), PZN = new Float32Array(NODES);
    return {
      enter: function () { for (var i = 0; i < NODES; i++) act[i] = 0; },
      step: function (dt) {
        var yaw = 0.34 * Math.sin(clock * 0.4) + 0.12, ca = Math.cos(yaw), sa = Math.sin(yaw), cp = Math.cos(0.16), sp = Math.sin(0.16);
        var by = 0.42 * Math.sin(clock * 0.9), i;
        for (i = 0; i < NODES; i++) {
          var x1 = GX[i] * ca + GZ[i] * sa, z1 = GZ[i] * ca - GX[i] * sa, y1 = GY[i] * cp + z1 * sp, z2 = z1 * cp - GY[i] * sp, f = 5 / (5 - z2);
          PXN[i] = x1 * f; PYN[i] = y1 * f; PZN[i] = z2;
          var want = 0;
          if (!layer[i]) want = (1 - infl) * 0.85 * Math.exp(-Math.pow(GY[i] - by, 2) / 0.05);
          else {
            var sum = 0, all = 0;
            for (var k = 0; k < into[i].length; k++) { var e = into[i][k]; sum += act[A[e]] * WT[e]; all += WT[e]; }
            want = Math.min(0.85, Math.max(0, 1.9 * sum / all - 0.3));
          }
          if (infl > 0) want = Math.max(want, infl * clamp01(1.4 * Math.exp(-(Math.pow(PXN[i] - mX, 2) + Math.pow(PYN[i] - mY, 2)) / 0.03)));
          act[i] += (want - act[i]) * Math.min(1, dt * (want > act[i] ? 7 : 2.6));
          TX[i] = PXN[i]; TY[i] = PYN[i];
          SZ[i] = (0.06 + 0.07 * act[i]) * f; AL[i] = (1 - links) * 0.7 + links * 0.8 * act[i]; CO[i] = act[i] > 0.3 ? 0 : 1;
          spring(i, 60, 15, dt);
        }
        for (i = NODES; i < N; i++) {
          var q = i - NODES, fresh = false;
          AT[q] += dt * 0.85;
          if (AT[q] >= 1) {
            var next = out[B[ON[q]]];
            AT[q] = 0;
            if (next.length) ON[q] = next[Math.floor(rand() * next.length)];
            else { ON[q] = Math.floor(rand() * into[starts[1]].length * (starts[2] - starts[1])); fresh = true; }
          }
          var g = ON[q], t = AT[q], live = act[A[g]] * WT[g];
          TX[i] = PXN[A[g]] + (PXN[B[g]] - PXN[A[g]]) * t; TY[i] = PYN[A[g]] + (PYN[B[g]] - PYN[A[g]]) * t;
          if (fresh) { X[i] = TX[i]; Y[i] = TY[i]; VX[i] = VY[i] = 0; }
          spring(i, 60 + 240 * links, 15 + 20 * links, dt);
          SZ[i] = 0.024 + 0.022 * live;
          AL[i] = (1 - links) * 0.6 + links * Math.sin(Math.PI * t) * (0.22 + 0.9 * live); CO[i] = live > 0.2 ? 0 : 1;
        }
      },
      still: function () { for (var i = 0; i < 60; i++) { clock += 0.03; this.step(0.03); } },
      draw: function () {
        for (var l = 0; l < A.length; l++) {
          var live = act[A[l]] * WT[l];
          ctx.lineWidth = 0.8 + 0.9 * live;
          line(A[l], B[l], INK.body[live > 0.3 ? 0 : 1], links * (0.17 + 0.6 * live));
        }
        for (var i = 0; i < NODES; i++) ball(X[i], Y[i], 0.062 * 5 / (5 - PZN[i]), clamp01(0.85 + 0.5 * PZN[i]), 0.55 * act[i]);
        flush(links);
        bodies();
      }
    };
  })();

  // ---- Chemistry: a molecule that trembles --------------------------------------
  // A flat sheet of hexagons and then a hollow cage stood here, and both looked
  // empty beside the solids. This is caffeine, at its real angles and lengths:
  // few atoms, each a round body with weight. Heat is motion, so warmth shakes it.
  var molecule = (function () {
    var K = 0.315, ATOMS = [], shake = [], BONDS = [];
    ('O .47 2.569 0|O -3.127 -.444 0|N -.969 -1.313 0|N 2.218 .141 0|N -1.348 1.08 0|N 1.412 -1.937 0|C .858 .259 0|C .39 -1.026 0|C .031 1.422 0|C -1.906 -.25 0|' +
     'C 2.503 -1.2 0|C -1.428 -2.696 0|C 3.193 1.206 0|C -2.297 2.188 0|H 3.516 -1.579 0|H -1.045 -3.197 -.894|H -2.519 -2.76 0|H -1.045 -3.196 .896|H 4.199 .78 0|' +
     'H 3.047 1.809 -.899|H 3.047 1.808 .9|H -1.809 3.165 0|H -2.932 2.103 .888|H -2.935 2.102 -.885').split('|').forEach(function (row) {
      var v = row.split(' ');
      ATOMS.push({ el: v[0], x: (+v[1] - 0.3) * K, y: -(+v[2]) * K, z: +v[3] * K, r: { O: 0.158, N: 0.15, C: 0.138, H: 0.088 }[v[0]], warm: 0 });
      shake.push([0, 0, 0]);
    });
    function far(a, b) { return Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z); }
    ATOMS.forEach(function (a, i) {
      for (var j = i + 1; j < ATOMS.length; j++) if (far(a, ATOMS[j]) < (a.el === 'H' || ATOMS[j].el === 'H' ? 1.25 : 1.65) * K) BONDS.push([i, j]);
    });
    function points(dense) {
      var out = [];
      ATOMS.forEach(function (a, i) {
        var many = Math.round(4 * Math.PI * a.r * a.r * 1900 * dense);
        for (var s = 0; s < many; s++) {
          var lat = 1 - 2 * (s + 0.5) / many, ring = Math.sqrt(1 - lat * lat), n = [ring * Math.cos(s * 2.39996), lat, ring * Math.sin(s * 2.39996)];
          var p = { x: a.x + n[0] * a.r, y: a.y + n[1] * a.r, z: a.z + n[2] * a.r };
          if (ATOMS.some(function (b) { return b !== a && far(p, b) < b.r; })) continue;
          p.nx = n[0]; p.ny = n[1]; p.nz = n[2]; p.a = p.b = i; p.u = 0;
          p.t = 1; p.c = a.el === 'C' ? -1 : 1; p.w = 1;
          out.push(p);
        }
      });
      BONDS.forEach(function (pair) {
        var a = ATOMS[pair[0]], b = ATOMS[pair[1]], len = far(a, b), d = [(b.x - a.x) / len, (b.y - a.y) / len, (b.z - a.z) / len], R = 0.042;
        var s = Math.abs(d[2]) < 0.9 ? [d[1], -d[0], 0] : [0, d[2], -d[1]], sl = Math.hypot(s[0], s[1], s[2]);
        s = [s[0] / sl, s[1] / sl, s[2] / sl];
        var o = [d[1] * s[2] - d[2] * s[1], d[2] * s[0] - d[0] * s[2], d[0] * s[1] - d[1] * s[0]], many = Math.round(6.28 * R * len * 1900 * dense);
        for (var i = 0; i < many; i++) {
          var u = (i + 0.5) / many, g = i * 2.39996, c = Math.cos(g), q = Math.sin(g), n = [s[0] * c + o[0] * q, s[1] * c + o[1] * q, s[2] * c + o[2] * q];
          var p = { x: a.x + (b.x - a.x) * u + n[0] * R, y: a.y + (b.y - a.y) * u + n[1] * R, z: a.z + (b.z - a.z) * u + n[2] * R };
          if (far(p, a) < a.r || far(p, b) < b.r) continue;
          p.nx = n[0]; p.ny = n[1]; p.nz = n[2]; p.a = pair[0]; p.b = pair[1]; p.u = u; p.t = 0.95; p.c = -0.6; p.w = 0.9;
          out.push(p);
        }
      });
      return out;
    }
    return solid({
      points: points, opaque: true, depth: 0.09,
      enter: function () { ATOMS.forEach(function (a) { a.warm = 0; }); },
      // Flat enough to read, turned enough to be round.
      turn: function (t) { return [0.75 * Math.sin(t * 0.38), 0.3 + 0.14 * Math.sin(t * 0.27)]; },
      act: function (me, dt) {
        ATOMS.forEach(function (a, i) {
          var v = me.project(a), dx = v.x - mX, dy = v.y - mY, want = infl * clamp01(1.3 * Math.exp(-(dx * dx + dy * dy) / 0.12));
          a.warm += (want - a.warm) * Math.min(1, dt * (want > a.warm ? 5 : 1.6));
          for (var c = 0; c < 3; c++) shake[i][c] = (0.006 + 0.05 * a.warm) * Math.sin(clock * (c * 2.3 + 15 + i % 5) * (a.warm > 0.02 ? 1 : 0.14) + i * 2.1 + c * 1.7);
        });
      },
      move: function (p, to) {
        var a = shake[p.a], b = shake[p.b], u = p.u;
        to[0] = a[0] + (b[0] - a[0]) * u; to[1] = a[1] + (b[1] - a[1]) * u; to[2] = a[2] + (b[2] - a[2]) * u;
      },
      heat: function (p) { return 0.5 * (ATOMS[p.a].warm * (1 - p.u) + ATOMS[p.b].warm * p.u); }
    });
  })();

  // ---- Physics: the way in and out of the orbit ------------------------------
  // The orbit itself is hero.js's. Here the bodies only settle onto its live
  // trail, so it forms out of them, and lift off it again for the next field.
  // Without this, the four new figures turned into one another and Physics was
  // a cut. The hand-over is slow on purpose: the bodies crowd as they arrive,
  // and so many glows on one line are far brighter than the trail they become.
  // Swapped at the end, that read as a stutter, bright and then suddenly dim. So
  // each body gives its light up on the way in, while the orbit rises under it.
  var orbit = document.getElementById('lp-3body');
  var RIDE = 1.7, rode = RIDE, spot = [0, 0];
  var fromSZ = new Float32Array(N), fromAL = new Float32Array(N), fromCO = new Uint8Array(N);
  function ease(v) { v = clamp01(v); return v * v * (3 - 2 * v); }
  var ride = {
    enter: function () { rode = 0; fromSZ.set(SZ); fromAL.set(AL); fromCO.set(CO); },
    aim: function () {
      for (var i = 0; i < N; i++) {
        var f = (i >> 1) / (N / 2 - 1);                            // tail to head
        if (orbit.trailPoint) orbit.trailPoint(i % 2, f, spot);
        TX[i] = spot[0] * SPAN; TY[i] = spot[1] * SPAN; CO[i] = i % 2;
      }
    },
    step: function (dt) {
      rode += dt;
      this.aim();
      // Stiffer as they arrive, or they would trail behind a moving orbit.
      var k = 60 + 240 * clamp01(rode / 0.85), c = 2 * Math.sqrt(k);
      var turn = ease(rode / 0.5), dim = 1 - 0.62 * ease((rode - 0.1) / 0.6), gone = 1 - ease((rode - 0.55) / 0.85);
      for (var i = 0; i < N; i++) {
        var f = (i >> 1) / (N / 2 - 1);
        spring(i, k, c, dt);
        SZ[i] = fromSZ[i] + (0.026 + 0.012 * f - fromSZ[i]) * turn;
        AL[i] = (fromAL[i] + (0.25 + 0.75 * f - fromAL[i]) * turn) * dim * gone;
      }
      if (rode > 0.35) orbit.classList.remove('is-away');
      if (rode >= RIDE) cover(false);
    },
    draw: function () {
      // Colours cross as well; half the bodies would otherwise blink white.
      var turn = ease(rode / 0.5);
      for (var i = 0; i < N; i++) {
        var s = SZ[i] * scale, x = px(X[i]) - s, y = py(Y[i]) - s;
        ctx.globalAlpha = clamp01(AL[i] * turn); ctx.drawImage(sprites[CO[i]], x, y, s * 2, s * 2);
        if (turn < 1) { ctx.globalAlpha = clamp01(AL[i] * (1 - turn)); ctx.drawImage(sprites[fromCO[i]], x, y, s * 2, s * 2); }
      }
      ctx.globalAlpha = 1;
    }
  };
  // A little dust around the orbit. Every grain circles at the speed its
  // distance gives it, the two bodies light what they pass, and the pointer
  // pulls on the dust as it does on them. How much there is was settled by eye:
  // 4200 grains out to the edge were far too busy for the first thing a reader
  // sees, grains on the trails alone left the orbit bare beside the other
  // fields, and turning the bodies into globes made it another figure.
  var dust = (function () {
    var MOST = 1500, GR = new Float32Array(MOST), GA = new Float32Array(MOST), GB = new Float32Array(MOST), GT = new Float32Array(MOST);
    var OX = new Float32Array(MOST), OY = new Float32Array(MOST), UX = new Float32Array(MOST), UY = new Float32Array(MOST), seen = 0, two = [[0, 0], [0, 0]];
    for (var i = 0; i < MOST; i++) {
      // One in five keeps close to a body; the rest are the wide disc.
      var own = i % 5 === 0;
      GB[i] = own ? 1 + (i / 5 | 0) % 2 : 0;
      GR[i] = own ? 0.05 + 0.15 * Math.sqrt(grain()) : 0.34 + 0.86 * Math.pow(grain(), 0.9);
      GA[i] = grain() * 6.28318; GT[i] = 0.6 + 0.4 * grain();
    }
    return {
      run: function (dt, on) {
        seen = clamp01(seen + dt * (on ? 1 / 1.1 : -1 / 0.3));
        if (!seen || !orbit.trailPoint) return;
        for (var b = 0; b < 2; b++) { orbit.trailPoint(b, 1, spot); two[b][0] = spot[0] * SPAN; two[b][1] = spot[1] * SPAN; }
        var lead = Math.atan2(two[0][1], two[0][0]), many = scale < 125 ? 1000 : MOST, soft = seen * seen * (3 - 2 * seen), paper = blend === 'source-over';
        for (var i = 0; i < many; i++) {
          var r = GR[i], c = GB[i] ? two[GB[i] - 1] : null;
          GA[i] += dt * (c ? 0.16 / Math.pow(r, 1.1) : 1.05 * Math.pow(r, -1.5));
          var x = r * Math.cos(GA[i]) + (c ? c[0] : 0), y = r * Math.sin(GA[i]) + (c ? c[1] : 0);
          var gx = x + OX[i], gy = y + OY[i];
          if (infl > 0 || OX[i] || OY[i]) {
            var ex = mX - gx, ey = mY - gy, pull = infl * 1.5 / (ex * ex + ey * ey + 0.09);
            UX[i] += (ex * pull - 14 * OX[i] - 5 * UX[i]) * dt; UY[i] += (ey * pull - 14 * OY[i] - 5 * UY[i]) * dt;
            OX[i] += UX[i] * dt; OY[i] += UY[i] * dt;
          }
          var d0 = (gx - two[0][0]) * (gx - two[0][0]) + (gy - two[0][1]) * (gy - two[0][1]), d1 = (gx - two[1][0]) * (gx - two[1][0]) + (gy - two[1][1]) * (gy - two[1][1]);
          // Two arms trail behind the pair, wound tighter further out.
          var arm = c ? 0 : Math.pow(0.5 + 0.5 * Math.cos(2 * (GA[i] - lead) + 4.4 * Math.log(r + 0.2)), 2.4);
          var lit = 0.075 / (0.075 + d0) + 0.075 / (0.075 + d1);
          var tone = GT[i] * (0.08 + 0.4 * arm + 0.55 * lit) * clamp01((1.24 - r) / 0.4 + (c ? 1 : 0));
          speck(gx, gy, 1, clamp01(tone * (paper ? 1.15 : 1)), lit > 0.5 ? d0 < d1 : arm > 0.86);
        }
        flush(soft);
      }
    };
  })();
  // Whether the orbit is seen. This canvas always is: under it when the dust
  // is up, alone for every other field.
  function cover(own) {
    orbit.classList.toggle('is-away', own);
  }

  var FIELDS = {
    physics: { fig: ride, name: 'Physics' },
    biology: { fig: helix, name: 'Biology', say: 'point at the helix and it unzips' },
    ai: { fig: network, name: 'Artificial Intelligence', say: 'touch a node and the network answers' },
    ecology: { fig: tree, name: 'Ecology', say: 'light the leaves and the roots are fed' },
    chemistry: { fig: molecule, name: 'Chemistry', say: 'warm the molecule and its atoms tremble' },
    neuroscience: { fig: brain, name: 'Neuroscience', say: 'touch a fold and the signal spreads' }
  };
  var ORDER = Object.keys(FIELDS), TURN = 7;
  var shown = ORDER[0], wanted = ORDER[0], since = 0, chosen = false;

  // ---- Choosing a field ----------------------------------------------------
  // The orbit writes its own caption, so each figure keeps its own line and
  // only one of the two is shown.
  var orbitCap = document.getElementById('lp-orbit-cap');
  var cap = document.getElementById('lp-fields-cap');
  var nameEl = document.getElementById('lp-fields-name');
  var subEl = document.getElementById('lp-fields-sub');
  var buttons = Array.prototype.slice.call(document.querySelectorAll('[data-lp-turn]'));
  function show(key) {
    if (!FIELDS[key]) return;
    wanted = key; since = 0;
    var own = key !== 'physics';
    nameEl.textContent = FIELDS[key].name;
    if (own) subEl.textContent = FIELDS[key].say;
    cap.hidden = !own; orbitCap.hidden = own;
    // On the way to Physics the orbit wakes at once but stays unseen until the
    // bodies are on it (ride.step).
    if (own || reduce) cover(own);
    orbit.toggleAttribute('data-resting', own);
    canvas.setAttribute('aria-hidden', own ? 'false' : 'true');
    orbit.setAttribute('aria-hidden', own ? 'true' : 'false');
    if (reduce && own) { swap(); settle(); }
    if (reduce) { if (!own) shown = wanted; render(); }
  }
  function swap() {
    // The orbit at rest has no bodies of its own here: they start on its trail.
    if (shown === 'physics' && rode >= RIDE) {
      ride.aim();
      X.set(TX); Y.set(TY); VX.fill(0); VY.fill(0);
      links = 0;
    }
    shown = wanted;
    if (FIELDS[shown].fig.enter) FIELDS[shown].fig.enter();
  }
  // A finished still, for reduced motion.
  function settle() {
    var fig = FIELDS[shown].fig;
    fig.step(0);
    X.set(TX); Y.set(TY); VX.fill(0); VY.fill(0);
    links = 1;
    if (reduce && fig.still) fig.still();
  }
  function turn(by) {
    // From here on the reader is steering: the figure stops moving on by itself,
    // and the name is read out when it changes.
    chosen = true;
    nameEl.setAttribute('aria-live', 'polite');
    show(ORDER[(ORDER.indexOf(wanted) + by + ORDER.length) % ORDER.length]);
  }
  buttons.forEach(function (b) {
    b.addEventListener('click', function () { turn(+b.getAttribute('data-lp-turn')); });
  });
  // A quick sideways swipe turns too. A finger that rests first is playing with
  // the figure (hero.js, HOLD_MS), and a vertical one is scrolling the page.
  var area = document.getElementById('lp-orbit-hit'), swipe = null;
  if (area) {
    area.addEventListener('pointerdown', function (e) {
      swipe = e.pointerType === 'touch' && e.isPrimary ? { x: e.clientX, y: e.clientY, at: e.timeStamp, moved: 0 } : null;
    }, { passive: true });
    area.addEventListener('pointermove', function (e) {
      if (swipe && !swipe.moved && Math.hypot(e.clientX - swipe.x, e.clientY - swipe.y) > 10) swipe.moved = e.timeStamp - swipe.at;
    }, { passive: true });
    area.addEventListener('pointerup', function (e) {
      var s = swipe; swipe = null;
      if (!s || !s.moved || s.moved > 190 || e.timeStamp - s.at > 700) return;
      var dx = e.clientX - s.x, dy = e.clientY - s.y;
      if (Math.abs(dx) > 40 && Math.abs(dx) > 1.6 * Math.abs(dy)) turn(dx < 0 ? 1 : -1);
    }, { passive: true });
    area.addEventListener('pointercancel', function () { swipe = null; }, { passive: true });
  }

  // ---- Pointer -------------------------------------------------------------
  var R_NEAR = 1.3, R_FAR = 1.75;
  var curX = 0, curY = 0, curOn = false;
  function pointerTo(x, y) {
    if (!W) return;
    var r = canvas.getBoundingClientRect();
    curX = (x - r.left - cx) / scale;
    curY = (y - r.top - cy) / scale;
    if (!curOn) { mX = curX; mY = curY; }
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

  // ---- Drawing and loop ----------------------------------------------------
  var running = false, visible = true, lastT = 0, step = 0;
  function render() {
    if (!W) return;
    ctx.clearRect(0, 0, W, H);
    ctx.globalCompositeOperation = blend;
    dust.run(reduce ? 9 : step, wanted === 'physics' && (shown === 'physics' && rode > 0.3));
    if (shown !== 'physics' || rode < RIDE) FIELDS[shown].fig.draw();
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
  function frame(now) {
    if (!visible || document.hidden) { running = false; return; }
    if (!W) size();
    var dt = lastT ? Math.min(0.033, (now - lastT) / 1000) : 0.016;
    lastT = now; clock += dt; since += dt; step = dt;
    var target = 0;
    if (curOn) {
      target = clamp01((R_FAR - Math.sqrt(curX * curX + curY * curY)) / (R_FAR - R_NEAR));
      mX += (curX - mX) * 0.25; mY += (curY - mY) * 0.25;
    }
    infl += (target - infl) * (target > infl ? 0.14 : 0.07);
    if (infl < 0.002) infl = 0;
    if (infl > 0.1) since = Math.min(since, TURN - 4);   // stay a while after the pointer leaves
    if (!chosen && since > TURN) show(ORDER[(ORDER.indexOf(wanted) + 1) % ORDER.length]);
    // Links fade out, the bodies travel, the new links fade in.
    if (wanted !== shown && shown === 'physics') swap();
    else if (wanted !== shown) {
      links -= dt / 0.2;
      if (links <= 0) { links = 0; swap(); }
    } else if (since > 0.4) links = Math.min(1, links + dt / 0.6);
    if (shown !== 'physics' || rode < RIDE) FIELDS[shown].fig.step(dt);
    render();
    requestAnimationFrame(frame);
  }
  function start() {
    if (running || reduce || !visible || document.hidden) return;
    running = true; lastT = 0;
    requestAnimationFrame(frame);
  }

  size();
  listen(window, 'resize', size);
  if (window.ResizeObserver) new ResizeObserver(size).observe(canvas);
  listen(window, 'gravitas:theme', function () {
    readInk(); buildSprites();
    if (reduce || !running) render();
  });
  if (reduce) return;
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(function (entries) {
      visible = entries[0].isIntersecting;
      start();
    }).observe(canvas);
  }
  listen(document, 'visibilitychange', start);
  start();
  // The solids take a moment to work out; done early, no press waits for it.
  setTimeout(function () { brain.build(); }, 1500);
  setTimeout(function () { tree.build(); }, 2500);
  setTimeout(function () { molecule.build(); }, 3500);
})();
});
