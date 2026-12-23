/*
 * Hero preview: an illustrated Appalachian overlook drawn on a canvas.
 * Two buttons switch between the game defaults and the Featured preset.
 * Each value is a real Fallout 76 INI key. Limits mirror site/app/data/ini_rules.json
 * and the "tuned" values mirror presets/featured_all_optimizations.ini.
 */
(function () {
  "use strict";

  const SETTINGS = {
    fov: { key: "fDefaultWorldFOV", stock: 70, tuned: 100, min: 85, max: 105 },
    shadow: { key: "fShadowDistance", stock: 120000, tuned: 65536, min: 10000, max: 66000 },
    grass: { key: "iMinGrassSize", stock: 20, tuned: 28, min: 20, max: 80 },
    fog: { key: "bVolumetricLightingEnable", stock: 1, tuned: 0, min: 0, max: 0 },
    dof: { key: "bDoDepthOfField", stock: 1, tuned: 0, min: 0, max: 0 },
  };
  const NAMES = Object.keys(SETTINGS);

  const DAY = {
    sky: "#0f2d56",
    rings: ["#17406f", "#2b6190", "#6f9fae", "#ecc873"],
    sun: "#fff0b8",
    ridges: ["#86a9b8", "#5585a3", "#336690", "#1f4c79"],
    gorge: "#173f69",
    bridge: "#b4512c",
    bridgeDark: "#8c3b20",
    field: "#d6a044",
    fieldFar: "#e3b75c",
    fieldShade: "#2a4666",
    grass: ["#c08a34", "#a9742b", "#87602e"],
    pine: "#1a4a5c",
    pineNear: "#123a50",
    leaf: ["#c4582d", "#d9792f", "#a8432a"],
    trunk: "#33344a",
    near: "#0a2142",
    eye: "#ffd45e",
    haze: "#d9dcc4",
  };

  const NIGHT = {
    sky: "#0a2142",
    rings: ["#0f2b52", "#163a68", "#23507f", "#40729c"],
    sun: "#f3eed2",
    ridges: ["#2c5479", "#214667", "#193a59", "#12304e"],
    gorge: "#0f2a48",
    bridge: "#5a3a3c",
    bridgeDark: "#3f2c36",
    field: "#234866",
    fieldFar: "#2f5877",
    fieldShade: "#132d4a",
    grass: ["#1a3a57", "#16334e", "#2b5270"],
    pine: "#0f2f47",
    pineNear: "#0b2740",
    leaf: ["#5d3f45", "#6d4d47", "#4c3541"],
    trunk: "#0b2038",
  };

  function seeded(seed) {
    let s = seed;
    return function () {
      s = (s * 16807) % 2147483647;
      return (s - 1) / 2147483646;
    };
  }

  const rand = seeded(7676);

  /* World space: metres, camera at the origin looking down +z. */
  const EYE = 2.3;
  const SLOPE = 0.085;
  const FIELD_END = 66;
  const SUN = 0.34;

  function groundY(z) {
    return -EYE - SLOPE * z;
  }

  const trees = [
    [-31, 62, "leaf", 9, 0], [-24, 60, "pine", 13, 0], [-37, 57, "pine", 14, 0], [-43, 60, "leaf", 10, 1],
    [-27, 46, "leaf", 8, 2], [-33, 42, "pine", 12, 0], [-19, 64, "leaf", 7, 1], [-49, 55, "pine", 15, 0],
    [34, 63, "pine", 14, 0], [41, 60, "leaf", 10, 0], [47, 58, "pine", 15, 0], [30, 50, "leaf", 8, 1],
    [37, 45, "pine", 13, 0], [44, 48, "leaf", 10, 2], [27, 64, "leaf", 7, 2], [53, 56, "pine", 14, 0],
    [-60, 62, "pine", 15, 0], [-55, 50, "leaf", 10, 0], [61, 62, "leaf", 11, 1], [58, 47, "pine", 14, 0],
    [31, 28, "leaf", 8, 0],
  ].sort((a, b) => b[1] - a[1]);

  const posts = [[3.4, 6.4], [1.1, 8.8], [-1.8, 12], [-5.4, 16], [-9.8, 21.5], [-15.2, 28], [-22, 36]];

  const tufts = [];
  for (let i = 0; i < 2600; i += 1) {
    const z = 2.4 + Math.pow(rand(), 1.6) * 48;
    tufts.push({ x: (rand() - 0.5) * z * 2.9, z, h: 0.3 + rand() * 0.4, lean: rand() - 0.5, order: rand(), ink: i % 3 });
  }
  tufts.sort((a, b) => b.z - a.z);

  const nearBlades = [];
  for (let i = 0; i < 420; i += 1) {
    nearBlades.push({ u: rand(), h: 0.35 + rand() * 0.65, lean: rand() - 0.5, order: rand() });
  }

  function ridgeHeight(layer, x) {
    const p = layer * 2.3 + 0.7;
    return Math.sin(x * 2.1 + p) * 0.5 + Math.sin(x * 4.7 + p * 2.1) * 0.24 + Math.sin(x * 11 + p * 3.7) * 0.07;
  }

  function createScene(canvas, palette) {
    const INK = Object.assign({}, DAY, palette);
    const ctx = canvas.getContext("2d");
    const small = document.createElement("canvas");
    const sctx = small.getContext("2d");
    let W = 0;
    let H = 0;
    let dpr = 1;
    let f = 1;
    let cx = 0;
    let hy = 0;

    const px = (x, z) => cx + (f * x) / z;
    const py = (y, z) => hy - (f * y) / z;

    function poly(points, fill) {
      ctx.beginPath();
      points.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])));
      ctx.closePath();
      ctx.fillStyle = fill;
      ctx.fill();
    }

    function drawSky() {
      ctx.fillStyle = INK.sky;
      ctx.fillRect(0, 0, W, H);
      const sx = cx + f * SUN;
      const sy = hy - f * 0.1;
      [0.43, 0.315, 0.21, 0.125].forEach((r, i) => {
        ctx.beginPath();
        ctx.arc(sx, sy, f * r, 0, Math.PI * 2);
        ctx.fillStyle = INK.rings[i];
        ctx.fill();
      });
      ctx.beginPath();
      ctx.arc(sx, sy, f * 0.062, 0, Math.PI * 2);
      ctx.fillStyle = INK.sun;
      ctx.fill();
    }

    function drawRidges() {
      const base = [0.075, 0.05, 0.022, -0.012];
      const amp = [0.05, 0.045, 0.036, 0.03];
      /* Keep the hills below the headline copy on short, wide screens. */
      const rise = Math.min(f, H * 1.15);
      for (let i = 0; i < 4; i += 1) {
        ctx.beginPath();
        ctx.moveTo(0, H);
        for (let x = 0; x <= W + 6; x += 6) {
          const u = (x - cx) / f;
          ctx.lineTo(x, hy - rise * (base[i] + amp[i] * ridgeHeight(i, u)));
        }
        ctx.lineTo(W + 6, H);
        ctx.closePath();
        ctx.fillStyle = INK.ridges[i];
        ctx.fill();
      }
    }

    function drawBridge() {
      const z = 300;
      const deck = -13;
      const left = -150;
      const right = 66;
      const mid = (left + right) / 2;
      const half = (right - left) / 2;
      const crown = deck - 4;
      const foot = -62;
      const arch = (x) => crown - (crown - foot) * Math.pow((x - mid) / half, 2);

      const thick = Math.max(1, (f * 1.3) / z);
      ctx.strokeStyle = INK.bridgeDark;
      ctx.lineWidth = thick;
      ctx.beginPath();
      for (let x = left; x <= right + 0.1; x += (right - left) / 16) {
        ctx.moveTo(px(x, z), py(deck, z));
        ctx.lineTo(px(x, z), py(arch(x), z));
      }
      ctx.stroke();
      ctx.strokeStyle = INK.bridge;
      ctx.lineWidth = thick * 2.6;
      ctx.beginPath();
      for (let i = 0; i <= 40; i += 1) {
        const x = left + ((right - left) * i) / 40;
        if (i) ctx.lineTo(px(x, z), py(arch(x), z));
        else ctx.moveTo(px(x, z), py(arch(x), z));
      }
      ctx.stroke();
      ctx.fillStyle = INK.bridge;
      ctx.fillRect(px(-230, z), py(deck + 2, z), px(150, z) - px(-230, z), Math.max(2, (f * 3.4) / z));

      /* Gorge shoulders that carry the deck. */
      poly([[px(-520, z), H], [px(-520, z), py(16, z)], [px(-330, z), py(4, z)], [px(-226, z), py(-10, z)],
        [px(-168, z), py(-20, z)], [px(-128, z), H]], INK.gorge);
      poly([[px(520, z), H], [px(520, z), py(18, z)], [px(300, z), py(6, z)], [px(140, z), py(-9, z)],
        [px(84, z), py(-20, z)], [px(46, z), H]], INK.gorge);
    }

    function drawField() {
      const edge = py(groundY(FIELD_END), FIELD_END);
      ctx.fillStyle = INK.field;
      ctx.beginPath();
      ctx.moveTo(0, H);
      for (let x = 0; x <= W + 8; x += 8) {
        const u = (x - cx) / f;
        ctx.lineTo(x, edge - f * (0.012 * u * u + 0.004 * Math.sin(u * 9)));
      }
      ctx.lineTo(W + 8, H);
      ctx.closePath();
      ctx.fill();
      ctx.save();
      ctx.clip();
      ctx.fillStyle = INK.fieldFar;
      ctx.beginPath();
      ctx.ellipse(cx + f * 0.3, edge, f * 0.95, f * 0.032, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }

    /* Shadows fall toward the viewer because the sun sits behind the ridge. */
    function castShadow(x, z, height, width, reach) {
      const fade = Math.min(1, Math.max(0, (reach - z) / 5));
      if (fade <= 0) return;
      const z2 = Math.max(3.2, z - height * 1.25);
      const x2 = x - (z - z2) * SUN;
      ctx.globalAlpha = 0.62 * fade;
      poly([
        [px(x - width * 0.25, z), py(groundY(z), z)],
        [px(x + width * 0.25, z), py(groundY(z), z)],
        [px(x2 + width * 0.5, z2), py(groundY(z2), z2)],
        [px(x2 - width * 0.5, z2), py(groundY(z2), z2)],
      ], INK.fieldShade);
      ctx.globalAlpha = 1;
    }

    function drawTree(t) {
      const [x, z, kind, h, ink] = t;
      const s = f / z;
      const bx = px(x, z);
      const by = py(groundY(z), z);
      ctx.fillStyle = INK.trunk;
      ctx.fillRect(bx - 0.2 * s, by - h * 0.4 * s, 0.4 * s, h * 0.4 * s);
      if (kind === "pine") {
        const c = z < 50 ? INK.pineNear : INK.pine;
        for (let i = 0; i < 4; i += 1) {
          const top = h * (1 - i * 0.2);
          const w = h * (0.1 + i * 0.055);
          poly([[bx, by - top * s], [bx + w * s, by - (top - h * 0.36) * s], [bx - w * s, by - (top - h * 0.36) * s]], c);
        }
      } else {
        const lobes = [[0, 0.66, 0.27], [-0.2, 0.5, 0.2], [0.21, 0.52, 0.2], [0.05, 0.84, 0.17]];
        ctx.fillStyle = INK.leaf[ink];
        lobes.forEach(([ox, oy, r]) => {
          ctx.beginPath();
          ctx.arc(bx + ox * h * s, by - oy * h * s, r * h * s, 0, Math.PI * 2);
          ctx.fill();
        });
      }
    }

    function drawHaze(amount) {
      if (amount < 0.01) return;
      const sx = cx + f * SUN;
      const sy = hy - f * 0.1;
      ctx.save();
      ctx.beginPath();
      ctx.rect(0, sy, W, H - sy);
      ctx.clip();
      ctx.fillStyle = INK.sun;
      ctx.globalAlpha = 0.17 * amount;
      [0.35, 0.72, 1.12, 1.55, 2.0, 2.42, 2.78].forEach((a, i) => {
        const w = i % 2 ? 0.075 : 0.12;
        const r = f * 1.9;
        poly([[sx, sy], [sx + Math.cos(a - w) * r, sy + Math.sin(a - w) * r], [sx + Math.cos(a + w) * r, sy + Math.sin(a + w) * r]], INK.sun);
      });
      ctx.restore();
      const g = ctx.createLinearGradient(0, hy - f * 0.13, 0, hy + f * 0.2);
      g.addColorStop(0, "rgba(217,220,196,0)");
      g.addColorStop(0.6, INK.haze);
      g.addColorStop(1, "rgba(217,220,196,0)");
      ctx.globalAlpha = 0.62 * amount;
      ctx.fillStyle = g;
      ctx.fillRect(0, hy - f * 0.13, W, f * 0.33);
      ctx.globalAlpha = 1;
    }

    /* Shrink and re-enlarge: a cheap blur that works in every browser. */
    function blurFar(amount) {
      if (amount < 0.01) return;
      const k = 9;
      small.width = Math.max(1, Math.round(W / k));
      small.height = Math.max(1, Math.round(H / k));
      sctx.imageSmoothingQuality = "high";
      sctx.drawImage(canvas, 0, 0, small.width, small.height);
      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, W, py(groundY(34), 34));
      ctx.clip();
      ctx.globalAlpha = amount;
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = "high";
      ctx.drawImage(small, 0, 0, W, H);
      ctx.restore();
    }

    function drawGrass(size) {
      const density = Math.min(1, Math.pow(20 / size, 1.6));
      INK.grass.forEach((ink, n) => {
        ctx.beginPath();
        tufts.forEach((t) => {
          if (t.ink !== n || t.order > density) return;
          const s = f / t.z;
          const x = px(t.x, t.z);
          if (x < -20 || x > W + 20) return;
          const y = py(groundY(t.z), t.z);
          const h = t.h * s;
          for (let b = -1; b <= 1; b += 1) {
            const tip = x + (b * 0.35 + t.lean * 0.4) * h;
            ctx.moveTo(x + b * 0.1 * h - 0.05 * h, y);
            ctx.lineTo(tip, y - h * (b ? 0.8 : 1));
            ctx.lineTo(x + b * 0.1 * h + 0.05 * h, y);
          }
        });
        ctx.fillStyle = ink;
        ctx.fill();
      });
    }

    function drawFence(reach) {
      posts.forEach(([x, z]) => castShadow(x, z, 1.5, 0.3, reach));
      ctx.strokeStyle = INK.near;
      [0.95, 0.5].forEach((level) => {
        ctx.beginPath();
        const all = [[7.2, 1.9]].concat(posts);
        all.forEach(([x, z], i) => {
          const X = px(x, z);
          const Y = py(groundY(z) + level, z);
          if (i) ctx.lineTo(X, Y);
          else ctx.moveTo(X, Y);
        });
        ctx.lineWidth = Math.max(1, f / 420);
        ctx.stroke();
      });
      posts.slice().reverse().forEach(([x, z]) => {
        const s = f / z;
        const y = py(groundY(z), z);
        ctx.fillStyle = INK.near;
        ctx.fillRect(px(x, z) - 0.09 * s, y - 1.45 * s, 0.18 * s, 1.49 * s);
      });
    }

    function drawOwl(worry) {
      const [x, z] = posts[0];
      const s = (f / z) * 0.94;
      const ox = px(x, z);
      const oy = py(groundY(z) + 1.45, z);
      const at = (a, b) => [ox + a * s, oy - b * s];
      ctx.fillStyle = INK.near;
      ctx.beginPath();
      ctx.moveTo(...at(-0.07, -0.16));
      ctx.bezierCurveTo(...at(-0.36, 0.1), ...at(-0.34, 0.5), ...at(-0.27, 0.68));
      ctx.lineTo(...at(-0.31, 0.98));
      ctx.quadraticCurveTo(...at(-0.16, 0.86), ...at(0, 0.86));
      ctx.quadraticCurveTo(...at(0.16, 0.86), ...at(0.31, 0.98));
      ctx.lineTo(...at(0.27, 0.68));
      ctx.bezierCurveTo(...at(0.34, 0.5), ...at(0.36, 0.1), ...at(0.07, -0.16));
      ctx.closePath();
      ctx.fill();
      [-0.125, 0.125].forEach((e) => {
        const [ex, ey] = at(e, 0.66);
        ctx.fillStyle = INK.eye;
        ctx.beginPath();
        ctx.arc(ex, ey, 0.095 * s, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = INK.near;
        ctx.beginPath();
        ctx.arc(ex, ey, 0.042 * s, 0, Math.PI * 2);
        ctx.fill();
        /* The eyelid lowers while a setting is outside its recommended range. */
        ctx.fillRect(ex - 0.11 * s, ey - 0.11 * s, 0.22 * s, 0.1 * s * worry);
      });
      poly([at(-0.035, 0.6), at(0.035, 0.6), at(0, 0.5)], INK.eye);
      ctx.strokeStyle = INK.fieldShade;
      ctx.lineWidth = Math.max(1, 0.018 * s);
      ctx.beginPath();
      [0.36, 0.26, 0.16].forEach((row, r) => {
        for (let i = -1; i <= 1; i += 1) {
          const o = i * 0.12 + (r % 2 ? 0.06 : 0);
          ctx.moveTo(...at(o - 0.045, row));
          ctx.lineTo(...at(o, row - 0.045));
          ctx.lineTo(...at(o + 0.045, row));
        }
      });
      ctx.stroke();
    }

    function drawBank(size) {
      const density = Math.min(1, Math.pow(20 / size, 1.6));
      const top = (u) => H * 0.955 - H * 0.022 * Math.sin(u * 5 + 0.6);
      const h = Math.min(56, H * 0.085);
      ctx.fillStyle = INK.near;
      ctx.beginPath();
      ctx.moveTo(0, H + 2);
      for (let i = 0; i <= 40; i += 1) ctx.lineTo((W * i) / 40, top(i / 40));
      ctx.lineTo(W, H + 2);
      ctx.closePath();
      ctx.fill();
      ctx.beginPath();
      nearBlades.forEach((b) => {
        if (b.order > density) return;
        const x = b.u * W;
        const y = top(b.u) + 4;
        ctx.moveTo(x - 2.4, y);
        ctx.lineTo(x + b.lean * h * 0.8, y - b.h * h);
        ctx.lineTo(x + 2.4, y);
      });
      ctx.fill();
    }

    function resize() {
      const r = canvas.getBoundingClientRect();
      W = Math.max(1, r.width);
      H = Math.max(1, r.height);
      dpr = Math.min(2, window.devicePixelRatio || 1);
      canvas.width = Math.round(W * dpr);
      canvas.height = Math.round(H * dpr);
    }

    function draw(v, worry) {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const span = W < 700 ? W * 1.55 : Math.min(W, H * 2.3);
      f = span / 2 / Math.tan((v.fov * Math.PI) / 360);
      f *= v.zoom || 1;
      cx = W / 2 - f * (v.pan || 0);
      hy = H * (v.horizon || (W < 700 ? 0.5 : 0.67));
      const reach = 6 + (v.shadow / 120000) * 74;

      drawSky();
      drawRidges();
      drawBridge();
      drawField();
      trees.forEach((t) => castShadow(t[0], t[1], t[3], t[3] * 0.34, reach));
      trees.filter((t) => t[1] > 34).forEach(drawTree);
      drawHaze(v.fog);
      blurFar(v.dof);
      trees.filter((t) => t[1] <= 34).forEach(drawTree);
      drawGrass(v.grass);
      drawFence(reach);
      drawOwl(worry);
      drawBank(v.grass);
    }

    return { resize, draw };
  }

  function init() {
    const canvas = document.getElementById("scene");
    const panel = document.getElementById("tuner");
    if (!canvas || !panel || !canvas.getContext) return;

    const scene = createScene(canvas);
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    const summary = document.getElementById("tuner-summary");
    const target = {};
    const shown = {};
    let frame = 0;
    let intro = 0;
    let worry = 0;

    const isFine = (n) => target[n] >= SETTINGS[n].min && target[n] <= SETTINGS[n].max;
    const warnings = () => NAMES.filter((n) => !isFine(n)).length;

    function syncPanel() {
      ["stock", "tuned"].forEach((set) => {
        const match = NAMES.every((n) => Math.round(target[n]) === SETTINGS[n][set]);
        document.getElementById(`use-${set}`).setAttribute("aria-pressed", match ? "true" : "false");
      });
      summary.textContent = warnings()
        ? window.OwlLang.t("Illustrated preview: narrower, hazier and heavier")
        : window.OwlLang.t("Illustrated preview: wider, clearer and lighter");
    }

    function tick() {
      frame = 0;
      let moving = false;
      const ease = reduced.matches ? 1 : 0.16;
      NAMES.forEach((n) => {
        const gap = target[n] - shown[n];
        const range = Math.abs(SETTINGS[n].stock - SETTINGS[n].tuned);
        if (Math.abs(gap) < range * 0.004) shown[n] = target[n];
        else {
          shown[n] += gap * ease;
          moving = true;
        }
      });
      const worryGoal = warnings() ? 1 : 0;
      if (Math.abs(worryGoal - worry) < 0.02) worry = worryGoal;
      else {
        worry += (worryGoal - worry) * ease;
        moving = true;
      }
      scene.draw(shown, worry);
      if (moving) schedule();
    }

    function schedule() {
      if (!frame) frame = window.requestAnimationFrame(tick);
    }

    function apply(values) {
      Object.assign(target, values);
      syncPanel();
      schedule();
    }

    const setOf = (which) => Object.fromEntries(NAMES.map((n) => [n, SETTINGS[n][which]]));

    function byHand(values) {
      window.clearTimeout(intro);
      apply(values);
    }

    document.getElementById("use-stock").addEventListener("click", () => byHand(setOf("stock")));
    document.getElementById("use-tuned").addEventListener("click", () => byHand(setOf("tuned")));

    const start = setOf(reduced.matches ? "tuned" : "stock");
    Object.assign(shown, start);
    Object.assign(target, start);
    worry = warnings() ? 1 : 0;
    scene.resize();
    syncPanel();
    scene.draw(shown, worry);

    /* One opening moment: the game's defaults settle into the Featured preset. */
    if (!reduced.matches) intro = window.setTimeout(() => apply(setOf("tuned")), 1100);

    if (typeof ResizeObserver === "function") {
      new ResizeObserver(() => {
        scene.resize();
        scene.draw(shown, worry);
      }).observe(canvas);
    }
  }

  /* Small scenes with one group of settings changed: game default on the left, tweak on the right. */
  const GAINS = {
    fog: { changed: ["fog"], view: { pan: SUN, zoom: 1.15, horizon: 0.52 } },
    dof: { changed: ["dof"], view: { pan: 0.79, zoom: 2.1, horizon: 0.54 } },
    load: { changed: ["shadow", "grass"], view: { pan: -0.1, zoom: 1.1, horizon: 0.2 } },
    wide: { changed: [], view: { zoom: 0.9, horizon: 0.58 } },
    night: { changed: [], view: { horizon: 0.6 }, palette: NIGHT, worry: 0.55 },
  };

  function initGains() {
    document.querySelectorAll("canvas[data-gain]").forEach((canvas) => {
      const gain = GAINS[canvas.dataset.gain];
      if (!gain || !canvas.getContext) return;
      const scene = createScene(canvas, gain.palette);
      const after = Object.fromEntries(NAMES.map((n) => [n, SETTINGS[n].tuned]));
      Object.assign(after, gain.view);
      const before = Object.assign({}, after);
      gain.changed.forEach((n) => {
        before[n] = SETTINGS[n].stock;
      });
      const keep = document.createElement("canvas");

      function paint() {
        scene.resize();
        if (!gain.changed.length) {
          scene.draw(after, gain.worry || 0);
          return;
        }
        scene.draw(before, 0);
        keep.width = Math.max(1, Math.round(canvas.width / 2));
        keep.height = canvas.height;
        keep.getContext("2d").drawImage(canvas, 0, 0);
        scene.draw(after, 0);
        const ctx = canvas.getContext("2d");
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.drawImage(keep, 0, 0);
      }

      paint();
      if (typeof ResizeObserver === "function") new ResizeObserver(paint).observe(canvas);
    });
  }

  /* The big owl watches the pointer. */
  function initLookout() {
    const owl = document.getElementById("lookout");
    const pupils = document.getElementById("lookout-pupils");
    if (!owl || !pupils) return;
    window.addEventListener("pointermove", (event) => {
      const box = owl.getBoundingClientRect();
      if (box.bottom < 0 || box.top > window.innerHeight) return;
      const dx = event.clientX - (box.left + box.width / 2);
      const dy = event.clientY - (box.top + box.height * 0.45);
      const far = Math.hypot(dx, dy) || 1;
      const reach = Math.min(1, far / 160) * 16;
      pupils.setAttribute("transform", `translate(${((dx / far) * reach).toFixed(1)} ${((dy / far) * reach).toFixed(1)})`);
    }, { passive: true });
  }

  /* Bars grow and the vault opens once, when they first come into view. */
  function initReveals() {
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (calm || typeof IntersectionObserver !== "function") return;
    const watcher = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        entry.target.classList.remove("is-waiting");
        watcher.unobserve(entry.target);
      });
    }, { threshold: 0.45 });
    document.querySelectorAll(".bars, .vault").forEach((el) => {
      el.classList.add("is-waiting");
      watcher.observe(el);
    });
  }

  function start() {
    init();
    initGains();
    initLookout();
    initReveals();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
