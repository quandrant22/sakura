/**
 * СКАЗАНИЕ О ДУХЕ ЦВЕТУЩЕЙ САКУРЫ — живые части страницы:
 * сфера духа SakuraCore, переключатель видений, свитки (фильтр и
 * разворачивание), подсветка раздела в навигации и счётчики печатей.
 */

document.addEventListener("DOMContentLoaded", () => {
  initCoreSimulator();
  initVideoPlayer();
  initScrolls();
  initNavSpy();
  initSealCounters();
});

const REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/* ==========================================================================
   1. СФЕРА ДУХА — 3D Neural Swarm Orb (SakuraNeuralOrb)
   1-в-1 математика desktop/ui/src/core-gfx/SakuraNeuralOrb.tsx:
   160-узловая 3D Fibonacci нейросфера, 3D-синапсы с бегущими импульсами,
   мягкое HDR-ядро, 2 наклонных 3D-кольца, 14 3D-лепестков сакуры и Bloom.
   ========================================================================== */
function initCoreSimulator() {
  const canvas = document.getElementById("core-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const SIZE = 360;
  const SWARM_COUNT = 160;
  const PETAL_COUNT = 14;

  const STATE_META = {
    idle: { kana: "待機中", label: "Тихое дыхание", badgeColor: "#ff85b8" },
    listening: { kana: "聴取中", label: "Внемлет Мастеру", badgeColor: "#72efff" },
    thinking: { kana: "思考中", label: "Раздумье", badgeColor: "#c584ff" },
    speaking: { kana: "発話中", label: "Живой голос", badgeColor: "#ff76b8" },
    offline: { kana: "切断", label: "Сон вдали от Мастера", badgeColor: "#877094" },
  };

  const STATE_CONFIGS = {
    idle: {
      rotSpeed: 0.12, driftSpeed: 0.16, pulseSpeed: 1.2, synapseBoost: 0.44,
      waveAmp: 0.025, audioSim: 0.06, petalSpeed: 0.15, dim: 0.0, bloom: 0.48,
      coreInner: [255, 184, 224], coreMid: [255, 100, 164], coreOuter: [197, 132, 255],
      synapseMain: [255, 133, 184], synapseAlt: [114, 239, 255],
      nodeMain: [255, 206, 234], nodeAlt: [164, 245, 255],
      ringA: [255, 162, 214], ringB: [114, 239, 255],
    },
    listening: {
      rotSpeed: 0.16, driftSpeed: 0.22, pulseSpeed: 2.0, synapseBoost: 0.80,
      waveAmp: 0.052, audioSim: 0.46, petalSpeed: 0.19, dim: 0.0, bloom: 0.58,
      coreInner: [255, 170, 235], coreMid: [255, 76, 175], coreOuter: [114, 239, 255],
      synapseMain: [255, 110, 208], synapseAlt: [114, 239, 255],
      nodeMain: [255, 212, 244], nodeAlt: [152, 246, 255],
      ringA: [255, 120, 212], ringB: [114, 239, 255],
    },
    thinking: {
      rotSpeed: 0.18, driftSpeed: 0.26, pulseSpeed: 2.8, synapseBoost: 0.96,
      waveAmp: 0.048, audioSim: 0.18, petalSpeed: 0.21, dim: 0.0, bloom: 0.56,
      coreInner: [218, 242, 255], coreMid: [114, 239, 255], coreOuter: [197, 132, 255],
      synapseMain: [197, 132, 255], synapseAlt: [114, 239, 255],
      nodeMain: [215, 180, 255], nodeAlt: [172, 248, 255],
      ringA: [197, 132, 255], ringB: [114, 239, 255],
    },
    speaking: {
      rotSpeed: 0.17, driftSpeed: 0.24, pulseSpeed: 2.45, synapseBoost: 0.88,
      waveAmp: 0.072, audioSim: 0.62, petalSpeed: 0.21, dim: 0.0, bloom: 0.62,
      coreInner: [255, 244, 250], coreMid: [255, 118, 184], coreOuter: [197, 132, 255],
      synapseMain: [255, 148, 212], synapseAlt: [197, 145, 255],
      nodeMain: [255, 224, 242], nodeAlt: [224, 186, 255],
      ringA: [255, 182, 224], ringB: [197, 132, 255],
    },
    offline: {
      rotSpeed: 0.045, driftSpeed: 0.055, pulseSpeed: 0.55, synapseBoost: 0.16,
      waveAmp: 0.008, audioSim: 0.0, petalSpeed: 0.045, dim: 0.78, bloom: 0.14,
      coreInner: [152, 128, 160], coreMid: [108, 86, 122], coreOuter: [72, 62, 88],
      synapseMain: [135, 112, 148], synapseAlt: [110, 128, 145],
      nodeMain: [168, 152, 180], nodeAlt: [138, 154, 170],
      ringA: [136, 112, 146], ringB: [112, 122, 142],
    },
  };

  const lerp = (a, b, k) => a + (b - a) * k;
  const lerpRgb = (cur, tgt, k) => {
    cur[0] = lerp(cur[0], tgt[0], k);
    cur[1] = lerp(cur[1], tgt[1], k);
    cur[2] = lerp(cur[2], tgt[2], k);
  };
  const rgba = (rgb, a) =>
    `rgba(${Math.round(rgb[0])}, ${Math.round(rgb[1])}, ${Math.round(rgb[2])}, ${Math.max(0, Math.min(1, a)).toFixed(3)})`;

  function rot3D(x, y, z, rx, ry, rz) {
    const cz = Math.cos(rz), sz = Math.sin(rz);
    const x1 = x * cz - y * sz, y1 = x * sz + y * cz, z1 = z;
    const cx = Math.cos(rx), sx = Math.sin(rx);
    const y2 = y1 * cx - z1 * sx, z2 = y1 * sx + z1 * cx, x2 = x1;
    const cy = Math.cos(ry), sy = Math.sin(ry);
    return { x: x2 * cy + z2 * sy, y: y2, z: -x2 * sy + z2 * cy };
  }

  function createSwarmNodes() {
    const nodes = [];
    const golden = Math.PI * (1 + Math.sqrt(5));
    for (let i = 0; i < SWARM_COUNT; i++) {
      nodes.push({
        phi: Math.acos(1 - (2 * (i + 0.5)) / SWARM_COUNT),
        theta: golden * i,
        shell: i % 4 === 0 ? 0.66 : 0.90 + (i % 3) * 0.06,
        size: 1.05 + (i % 4) * 0.36,
        cyan: i % 3 === 0,
        phase: (i * 0.73) % (Math.PI * 2),
      });
    }
    return nodes;
  }

  function createSeededRandom(seed = 2202) {
    let s = seed;
    return () => {
      s = (s * 48271) % 2147483647;
      return (s - 1) / 2147483646;
    };
  }

  function createPetals(rng) {
    const out = [];
    for (let i = 0; i < PETAL_COUNT; i++) {
      out.push({
        nx: 0.12 + rng() * 0.76, ny: 0.10 + rng() * 0.80, x: 0, y: 0,
        size: 6.8 + rng() * 6.8, alpha: 0.52 + rng() * 0.28,
        rx: rng() * Math.PI * 2, ry: rng() * Math.PI * 2, rz: rng() * Math.PI * 2,
        vrx: (rng() - 0.5) * 0.016, vry: (rng() - 0.5) * 0.018, vrz: (rng() - 0.5) * 0.012,
        vx: (rng() - 0.35) * 0.0007, vy: 0.0007 + rng() * 0.001,
        phase: rng() * Math.PI * 2,
      });
    }
    return out;
  }

  const b1 = document.createElement("canvas");
  const b2 = document.createElement("canvas");
  const c1 = b1.getContext("2d");
  const c2 = b2.getContext("2d");
  function applyBloom(intensity) {
    if (!c1 || !c2 || intensity <= 0.01) return;
    const w = canvas.width, h = canvas.height;
    if (w < 12 || h < 12) return;
    const w1 = Math.max(4, Math.floor(w / 4)), h1 = Math.max(4, Math.floor(h / 4));
    const w2 = Math.max(4, Math.floor(w / 10)), h2 = Math.max(4, Math.floor(h / 10));
    if (b1.width !== w1 || b1.height !== h1) { b1.width = w1; b1.height = h1; }
    if (b2.width !== w2 || b2.height !== h2) { b2.width = w2; b2.height = h2; }
    c1.imageSmoothingEnabled = true; c1.imageSmoothingQuality = "high";
    c1.clearRect(0, 0, w1, h1); c1.drawImage(canvas, 0, 0, w1, h1);
    c2.imageSmoothingEnabled = true; c2.imageSmoothingQuality = "high";
    c2.clearRect(0, 0, w2, h2); c2.drawImage(b1, 0, 0, w2, h2);
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalCompositeOperation = "lighter";
    ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = "high";
    ctx.globalAlpha = 0.28 * intensity; ctx.drawImage(b1, 0, 0, w, h);
    ctx.globalAlpha = 0.36 * intensity; ctx.drawImage(b2, 0, 0, w, h);
    ctx.restore();
  }

  function drawSakuraPetal(p, minDim, dim, state) {
    const L = p.size * (minDim / 340);
    const W = L * 0.8;
    const pt = (lx, ly) => {
      const r = rot3D(lx, ly, 0, p.rx, p.ry, p.rz);
      const s = 340 / (340 - r.z);
      return { x: p.x + r.x * s, y: p.y + r.y * s };
    };
    const base = pt(0, L * 0.54);
    const tipNotch = pt(0, -L * 0.32);
    const tipR = pt(W * 0.25, -L * 0.50);
    const tipL = pt(-W * 0.25, -L * 0.50);
    const c1R = pt(W * 0.58, L * 0.20), c2R = pt(W * 0.62, -L * 0.36);
    const cNR1 = pt(W * 0.11, -L * 0.50), cNR2 = pt(W * 0.04, -L * 0.40);
    const cNL1 = pt(-W * 0.04, -L * 0.40), cNL2 = pt(-W * 0.11, -L * 0.50);
    const c1L = pt(-W * 0.62, -L * 0.36), c2L = pt(-W * 0.58, L * 0.20);
    const facing = Math.abs(Math.cos(p.rx) * Math.cos(p.ry));
    const alpha = p.alpha * (1 - dim * 0.85) * (0.65 + 0.35 * facing);
    if (alpha < 0.02) return;
    const grad = ctx.createLinearGradient(base.x, base.y, (tipL.x + tipR.x) * 0.5, (tipL.y + tipR.y) * 0.5);
    if (state === "thinking") {
      grad.addColorStop(0.0, `rgba(197, 132, 255, ${alpha * 0.86})`);
      grad.addColorStop(0.55, `rgba(140, 225, 255, ${alpha * 0.90})`);
      grad.addColorStop(1.0, `rgba(240, 252, 255, ${alpha})`);
    } else if (state === "listening") {
      grad.addColorStop(0.0, `rgba(114, 239, 255, ${alpha * 0.86})`);
      grad.addColorStop(0.5, `rgba(255, 133, 210, ${alpha * 0.92})`);
      grad.addColorStop(1.0, `rgba(255, 244, 250, ${alpha})`);
    } else {
      grad.addColorStop(0.0, `rgba(255, 100, 164, ${alpha * 0.88})`);
      grad.addColorStop(0.5, `rgba(255, 180, 215, ${alpha * 0.92})`);
      grad.addColorStop(1.0, `rgba(255, 244, 250, ${alpha})`);
    }
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(base.x, base.y);
    ctx.bezierCurveTo(c1R.x, c1R.y, c2R.x, c2R.y, tipR.x, tipR.y);
    ctx.bezierCurveTo(cNR1.x, cNR1.y, cNR2.x, cNR2.y, tipNotch.x, tipNotch.y);
    ctx.bezierCurveTo(cNL1.x, cNL1.y, cNL2.x, cNL2.y, tipL.x, tipL.y);
    ctx.bezierCurveTo(c1L.x, c1L.y, c2L.x, c2L.y, base.x, base.y);
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();
    ctx.lineWidth = Math.max(0.55, L * 0.04);
    ctx.strokeStyle = `rgba(255, 240, 250, ${alpha * 0.55})`;
    ctx.stroke();
    ctx.restore();
  }

  let current = "idle";
  let manualLevel = 0.2;
  let speaking = false;

  const SWARM_NODES = createSwarmNodes();
  const rng = createSeededRandom(2202);
  const petals = createPetals(rng);
  const proj = Array.from({ length: SWARM_COUNT }, () => ({
    x: 0, y: 0, rx: 0, ry: 0, rz: 0, s: 1, cyan: false, size: 1, phase: 0,
  }));

  const initCfg = STATE_CONFIGS.idle;
  const live = {
    rotSpeed: initCfg.rotSpeed, driftSpeed: initCfg.driftSpeed, pulseSpeed: initCfg.pulseSpeed,
    synapseBoost: initCfg.synapseBoost, waveAmp: initCfg.waveAmp, petalSpeed: initCfg.petalSpeed,
    dim: initCfg.dim, bloom: initCfg.bloom, audio: 0, audioVel: 0,
    coreInner: [...initCfg.coreInner], coreMid: [...initCfg.coreMid], coreOuter: [...initCfg.coreOuter],
    synapseMain: [...initCfg.synapseMain], synapseAlt: [...initCfg.synapseAlt],
    nodeMain: [...initCfg.nodeMain], nodeAlt: [...initCfg.nodeAlt],
    ringA: [...initCfg.ringA], ringB: [...initCfg.ringB],
  };

  let orbRotY = 0, orbRotX = 0, driftPhase = 0, pulsePhase = 0, ringPhase = 0;
  let tiltPhase = 0, nodePhase = 0, audioPhaseA = 0, audioPhaseB = 0, audioPhaseC = 0;

  const stateBtns = document.querySelectorAll(".state-btn");
  const badgeText = document.getElementById("sim-state-text");
  const badgeKana = document.getElementById("sim-state-kana");
  stateBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const meta = STATE_META[btn.dataset.state];
      if (!meta) return;
      current = btn.dataset.state;
      canvas.setAttribute("data-orb-state", current);
      stateBtns.forEach((b) => {
        b.classList.toggle("active", b === btn);
        b.setAttribute("aria-pressed", String(b === btn));
      });
      if (badgeText) badgeText.textContent = meta.label;
      if (badgeKana) {
        badgeKana.textContent = meta.kana;
        badgeKana.style.color = meta.badgeColor;
      }
      if (REDUCED_MOTION) drawFrame(0);
    });
  });

  const slider = document.getElementById("audio-level-slider");
  const sliderVal = document.getElementById("slider-val-text");
  if (slider) {
    slider.addEventListener("input", (e) => {
      manualLevel = parseFloat(e.target.value);
      if (sliderVal) sliderVal.textContent = `${Math.round(manualLevel * 100)}%`;
      setSpeaking(false);
      if (REDUCED_MOTION) drawFrame(0);
    });
  }

  const micBtn = document.getElementById("toggle-mic-btn");
  function setSpeaking(on) {
    speaking = on;
    if (!micBtn) return;
    micBtn.setAttribute("aria-pressed", String(on));
    micBtn.textContent = on ? "Дух говорит — остановить" : "Пусть дух заговорит";
  }
  if (micBtn) {
    micBtn.addEventListener("click", () => {
      const next = !speaking;
      setSpeaking(next);
      if (next && current !== "speaking") {
        const spBtn = document.querySelector('.state-btn[data-state="speaking"]');
        if (spBtn) spBtn.click();
      }
    });
  }

  function syncSize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const pw = Math.round(SIZE * dpr), ph = Math.round(SIZE * dpr);
    if (canvas.width !== pw || canvas.height !== ph) {
      canvas.width = pw;
      canvas.height = ph;
    }
    return dpr;
  }

  function drawFrame(dt) {
    const dpr = syncSize();
    const cfg = STATE_CONFIGS[current];
    const k = dt > 0 ? 1 - Math.exp(-dt * 4.2) : 1;

    live.rotSpeed = lerp(live.rotSpeed, cfg.rotSpeed, k);
    live.driftSpeed = lerp(live.driftSpeed, cfg.driftSpeed, k);
    live.pulseSpeed = lerp(live.pulseSpeed, cfg.pulseSpeed, k);
    live.synapseBoost = lerp(live.synapseBoost, cfg.synapseBoost, k);
    live.waveAmp = lerp(live.waveAmp, cfg.waveAmp, k);
    live.petalSpeed = lerp(live.petalSpeed, cfg.petalSpeed, k);
    live.dim = lerp(live.dim, cfg.dim, k);
    live.bloom = lerp(live.bloom, cfg.bloom, k);

    lerpRgb(live.coreInner, cfg.coreInner, k);
    lerpRgb(live.coreMid, cfg.coreMid, k);
    lerpRgb(live.coreOuter, cfg.coreOuter, k);
    lerpRgb(live.synapseMain, cfg.synapseMain, k);
    lerpRgb(live.synapseAlt, cfg.synapseAlt, k);
    lerpRgb(live.nodeMain, cfg.nodeMain, k);
    lerpRgb(live.nodeAlt, cfg.nodeAlt, k);
    lerpRgb(live.ringA, cfg.ringA, k);
    lerpRgb(live.ringB, cfg.ringB, k);

    audioPhaseA += dt * 7.1;
    audioPhaseB += dt * 13.6;
    audioPhaseC += dt * 3.2;
    const simWave = 0.5 + 0.5 * (Math.sin(audioPhaseA) * 0.45 + Math.sin(audioPhaseB) * 0.35 + Math.cos(audioPhaseC) * 0.2);

    let extLevel = manualLevel;
    if (speaking) {
      extLevel = 0.28 + 0.58 * simWave;
      if (slider) slider.value = extLevel.toFixed(2);
      if (sliderVal) sliderVal.textContent = `${Math.round(extLevel * 100)}%`;
    }
    const targetAudio = extLevel > 0.01 ? extLevel : simWave * cfg.audioSim;
    if (dt > 0) {
      const accel = (targetAudio - live.audio) * 140 - live.audioVel * 18;
      live.audioVel += accel * dt;
      live.audio = Math.max(0, Math.min(1.2, live.audio + live.audioVel * dt));
    } else {
      live.audio = targetAudio;
      live.audioVel = 0;
    }

    orbRotY += dt * live.rotSpeed;
    tiltPhase += dt * 0.22;
    orbRotX = Math.sin(tiltPhase) * 0.24;
    driftPhase += dt * live.driftSpeed;
    pulsePhase += dt * live.pulseSpeed;
    ringPhase += dt * 0.24;
    nodePhase += dt * 0.55;

    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    const cx = SIZE * 0.5, cy = SIZE * 0.5, minDim = SIZE;
    const baseR = minDim * (0.255 + Math.sin(pulsePhase) * 0.008 + live.audio * 0.032);
    const dimFade = 1 - live.dim * 0.72;

    ctx.save();
    ctx.globalCompositeOperation = "lighter";

    // 1. Мягкое HDR-ядро
    const coreG = ctx.createRadialGradient(cx, cy, 0, cx, cy, baseR * 1.18);
    coreG.addColorStop(0.0, rgba(live.coreInner, (0.26 + live.audio * 0.20) * dimFade));
    coreG.addColorStop(0.32, rgba(live.coreMid, (0.19 + live.audio * 0.16) * dimFade));
    coreG.addColorStop(0.70, rgba(live.coreOuter, 0.08 * dimFade));
    coreG.addColorStop(1.0, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = coreG;
    ctx.beginPath();
    ctx.arc(cx, cy, baseR * 1.18, 0, Math.PI * 2);
    ctx.fill();

    // 2. Проекция 160 3D-узлов Fibonacci-сферы
    const fov = minDim * 1.12;
    for (let i = 0; i < SWARM_COUNT; i++) {
      const n = SWARM_NODES[i];
      const wave = Math.sin(n.phi * 4.0 - pulsePhase + n.phase) * (live.waveAmp + live.audio * 0.11);
      const r = baseR * (n.shell + wave);
      const dir = n.shell > 0.85 ? 1 : -1;
      const th = n.theta + driftPhase * dir * (n.shell > 0.85 ? 0.6 : 0.45);
      const ph = n.phi + Math.sin(nodePhase + n.phase) * 0.05;
      const sinPh = Math.sin(ph);
      const p = rot3D(r * sinPh * Math.cos(th), r * Math.cos(ph), r * sinPh * Math.sin(th), orbRotX, orbRotY, 0);
      const s = fov / (fov - p.z);
      const dst = proj[i];
      dst.x = cx + p.x * s; dst.y = cy + p.y * s;
      dst.rx = p.x; dst.ry = p.y; dst.rz = p.z;
      dst.s = s; dst.cyan = n.cyan; dst.size = n.size; dst.phase = n.phase;
    }

    // 3. 3D-синапсы с бегущими импульсами
    const linkDist3D = baseR * 0.455;
    const linkDistSq = linkDist3D * linkDist3D;
    ctx.lineWidth = Math.max(0.65, minDim / 340);
    for (let i = 0; i < SWARM_COUNT; i++) {
      const a = proj[i];
      for (let j = i + 1; j < SWARM_COUNT; j++) {
        const b = proj[j];
        const dx = a.rx - b.rx, dy = a.ry - b.ry, dz = a.rz - b.rz;
        const d2 = dx * dx + dy * dy + dz * dz;
        if (d2 >= linkDistSq) continue;
        const strength = 1 - Math.sqrt(d2) / linkDist3D;
        const avgZ = (a.rz + b.rz) * 0.5;
        const depth = Math.max(0.18, (avgZ + baseR) / (2 * baseR));
        const neuralWave = 0.5 + 0.5 * Math.sin(((a.ry + b.ry) / baseR) * 3.2 - pulsePhase * 2);
        const waveBoost = current === "idle" ? 0.85 : 0.55 + neuralWave * 0.78;
        const alpha = strength * (0.20 + live.synapseBoost * 0.46) * depth * waveBoost * dimFade;
        if (alpha <= 0.025) continue;
        if (current === "thinking" && neuralWave > 0.70) {
          ctx.strokeStyle = rgba(live.synapseAlt, alpha * 1.18);
        } else {
          const useAlt = (a.cyan && b.cyan) || (current === "listening" && (a.cyan || b.cyan));
          ctx.strokeStyle = rgba(useAlt ? live.synapseAlt : live.synapseMain, alpha);
        }
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
      }
    }

    // 4. Светящиеся узлы-частицы
    const nodeScale = minDim / 320;
    for (let i = 0; i < SWARM_COUNT; i++) {
      const p = proj[i];
      const depth = Math.max(0.18, (p.rz + baseR * 1.1) / (2.2 * baseR));
      const twinkle = 0.72 + 0.28 * Math.sin(pulsePhase * 2 + p.phase);
      const rad = Math.max(0.7, p.size * p.s * nodeScale * (0.82 + live.audio * 0.42));
      const alpha = depth * twinkle * (0.94 - live.dim * 0.56);
      const useAlt = p.cyan || (current === "thinking" && twinkle > 0.88);
      ctx.fillStyle = rgba(useAlt ? live.nodeAlt : live.nodeMain, alpha);
      ctx.beginPath();
      ctx.arc(p.x, p.y, rad, 0, Math.PI * 2);
      ctx.fill();
    }

    // 5. Две наклонных 3D-орбиты
    ctx.lineWidth = Math.max(0.75, minDim / 300);
    ctx.strokeStyle = rgba(live.ringA, 0.36 * (1 - live.dim * 0.45));
    ctx.beginPath();
    for (let i = 0; i <= 72; i++) {
      const ang = (i / 72) * Math.PI * 2;
      const rp = rot3D(Math.cos(ang) * baseR * 1.24, Math.sin(ang) * baseR * 1.24, 0, 1.05, ringPhase, 0.25);
      const s = fov / (fov - rp.z);
      if (i === 0) ctx.moveTo(cx + rp.x * s, cy + rp.y * s);
      else ctx.lineTo(cx + rp.x * s, cy + rp.y * s);
    }
    ctx.stroke();

    ctx.strokeStyle = rgba(live.ringB, 0.28 * (1 - live.dim * 0.55));
    ctx.beginPath();
    for (let i = 0; i <= 72; i++) {
      const ang = (i / 72) * Math.PI * 2;
      const rp = rot3D(Math.cos(ang) * baseR * 1.33, Math.sin(ang) * baseR * 1.33, 0, -0.88, -ringPhase, -0.35);
      const s = fov / (fov - rp.z);
      if (i === 0) ctx.moveTo(cx + rp.x * s, cy + rp.y * s);
      else ctx.lineTo(cx + rp.x * s, cy + rp.y * s);
    }
    ctx.stroke();
    ctx.restore();

    // 6. 14 3D-лепестков сакуры
    const spd = live.petalSpeed * dt * 60;
    for (const p of petals) {
      if (dt > 0) {
        const dx = p.nx * SIZE - cx, dy = p.ny * SIZE - cy;
        const dist = Math.hypot(dx, dy) + 1;
        p.nx += (p.vx + Math.sin(driftPhase + p.phase) * 0.00045 + (-dy / dist) * 0.00045) * spd;
        p.ny += (p.vy + (dx / dist) * 0.00045) * spd;
        p.rx += p.vrx * spd; p.ry += p.vry * spd; p.rz += p.vrz * spd;
        if (p.ny > 1.08 || p.nx < -0.08 || p.nx > 1.08) {
          p.nx = rng();
          p.ny = -0.05;
        }
      }
      p.x = p.nx * SIZE;
      p.y = p.ny * SIZE;
      drawSakuraPetal(p, minDim, live.dim, current);
    }

    // 7. Деликатный HDR Bloom
    applyBloom(live.bloom);
  }

  let visible = true;
  let raf = 0;
  let prevNow = performance.now();

  const tick = (now) => {
    raf = 0;
    const dt = Math.max(0, Math.min((now - prevNow) / 1000, 0.05));
    prevNow = now;
    drawFrame(dt);
    if (visible && !document.hidden && !REDUCED_MOTION) {
      raf = requestAnimationFrame(tick);
    }
  };
  const startLoop = () => {
    if (!raf && visible && !document.hidden && !REDUCED_MOTION) {
      prevNow = performance.now();
      raf = requestAnimationFrame(tick);
    }
  };
  const stopLoop = () => {
    if (raf) { cancelAnimationFrame(raf); raf = 0; }
  };

  if ("IntersectionObserver" in window) {
    new IntersectionObserver((entries) => {
      visible = entries[0].isIntersecting;
      if (visible) startLoop();
      else stopLoop();
    }).observe(canvas);
  }
  document.addEventListener("visibilitychange", () => (document.hidden ? stopLoop() : startLoop()));

  drawFrame(0);
  if (!REDUCED_MOTION) startLoop();
}

/* ==========================================================================
   2. ПЕРЕКЛЮЧАТЕЛЬ ВИДЕНИЙ
   ========================================================================== */
function initVideoPlayer() {
  const player = document.getElementById("hero-main-video");
  if (!player) return;
  const tabs = document.querySelectorAll(".v-tab-btn");
  const title = document.getElementById("player-current-title");
  const meta = document.getElementById("player-current-meta");

  const VIDEOS = {
    scrolls: {
      name: "sakura-legend-eight-scrolls",
      title: "Восемь Свитков: пролог, восемь эпох и их Печати Времени",
      meta: "1080p · 41 секунда · MP4 и WebM",
    },
    palm: {
      name: "sakura-legend-spirit-in-palm",
      title: "Дух в Ладони: Voice 2.0, Sakura Noir и молния Восьмого Свитка",
      meta: "1080p · 21 секунда · MP4 и WebM",
    },
    armor: {
      name: "sakura-legend-invisible-armor",
      title: "Незримый Доспех: две вести, купол и отвергнутый ворон",
      meta: "1080p · 21 секунда · MP4 и WebM",
    },
    trials: {
      name: "sakura-legend-3383-trials",
      title: "Три Тысячи Испытаний: 3 383 бутона и печать 合格",
      meta: "1080p · 20 секунд · MP4 и WebM",
    },
  };

  if (REDUCED_MOTION) {
    player.removeAttribute("autoplay");
    player.pause();
  }

  tabs.forEach((btn) => {
    btn.addEventListener("click", () => {
      const v = VIDEOS[btn.dataset.video];
      if (!v) return;
      tabs.forEach((b) => {
        b.classList.toggle("active", b === btn);
        b.setAttribute("aria-pressed", String(b === btn));
      });
      player.pause();
      player.poster = `media/images/posters/${v.name}.jpg`;
      player.replaceChildren(
        Object.assign(document.createElement("source"), { src: `media/videos/${v.name}.mp4`, type: "video/mp4" }),
        Object.assign(document.createElement("source"), { src: `media/videos/${v.name}.webm`, type: "video/webm" }),
      );
      player.load();
      if (!REDUCED_MOTION) player.play().catch(() => {});
      if (title) title.textContent = v.title;
      if (meta) meta.textContent = v.meta;
    });
  });
}

/* ==========================================================================
   3. СВИТКИ — фильтр и разворачивание при появлении
   ========================================================================== */
function initScrolls() {
  const cards = document.querySelectorAll(".scroll-card");
  const buttons = document.querySelectorAll(".filter-btn");

  const open = (card) => card.classList.add("is-open");
  if ("IntersectionObserver" in window && !REDUCED_MOTION) {
    // Порог 0: свиток раскрывается, как только его край вошёл в кадр. Порог в долях
    // высоты не годится — на узком экране свиток в 4–5 тысяч пикселей до него не доходил.
    const io = new IntersectionObserver(
      (entries) => entries.forEach((e) => {
        if (e.isIntersecting) {
          open(e.target);
          io.unobserve(e.target);
        }
      }),
      { threshold: 0, rootMargin: "0px 0px -10% 0px" },
    );
    cards.forEach((c) => io.observe(c));
    // страховка: всё, что уже выше нижнего края экрана (переход по якорю, печать), открыто
    const sweep = () => cards.forEach((c) => {
      if (!c.classList.contains("is-open") && c.getBoundingClientRect().top < window.innerHeight) open(c);
    });
    window.addEventListener("hashchange", () => setTimeout(sweep, 50));
    window.addEventListener("beforeprint", () => cards.forEach(open));
    setTimeout(sweep, 400);
  } else {
    cards.forEach(open);
  }

  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const which = btn.dataset.scroll;
      buttons.forEach((b) => {
        b.classList.toggle("active", b === btn);
        b.setAttribute("aria-pressed", String(b === btn));
      });
      cards.forEach((card) => {
        const show = which === "all" || card.dataset.scroll === which;
        card.hidden = !show;
        if (show) open(card);
      });
    });
  });
}

/* ==========================================================================
   4. ПОДСВЕТКА РАЗДЕЛА В НАВИГАЦИИ
   ========================================================================== */
function initNavSpy() {
  const links = [...document.querySelectorAll(".nav-link")];
  const sections = links.map((a) => document.querySelector(a.getAttribute("href"))).filter(Boolean);
  if (!("IntersectionObserver" in window) || !sections.length) return;
  const io = new IntersectionObserver(
    (entries) => entries.forEach((e) => {
      if (!e.isIntersecting) return;
      links.forEach((a) => {
        const on = a.getAttribute("href") === `#${e.target.id}`;
        a.classList.toggle("active", on);
        if (on) a.setAttribute("aria-current", "true");
        else a.removeAttribute("aria-current");
      });
    }),
    { rootMargin: "-45% 0px -50% 0px" },
  );
  sections.forEach((s) => io.observe(s));
}

/* ==========================================================================
   5. СЧЁТЧИКИ ПЕЧАТЕЙ
   В разметке уже стоят итоговые числа — без JS страница честна и так.
   ========================================================================== */
function initSealCounters() {
  const counters = document.querySelectorAll(".seal-value[data-target]");
  const section = document.querySelector(".seals-section");
  if (!counters.length || !section || REDUCED_MOTION || !("IntersectionObserver" in window)) return;

  const fmt = (el, v) => {
    const dec = parseInt(el.dataset.decimals || "0", 10);
    const num = v.toLocaleString("ru-RU", { minimumFractionDigits: dec, maximumFractionDigits: dec });
    return `${el.dataset.prefix || ""}${dec ? num.replace(",", ".") : num}${el.dataset.suffix || ""}`;
  };

  const io = new IntersectionObserver((entries) => {
    if (!entries[0].isIntersecting) return;
    io.disconnect();
    counters.forEach((el) => {
      const target = parseFloat(el.dataset.target);
      const t0 = performance.now();
      const step = (now) => {
        const p = Math.min((now - t0) / 1600, 1);
        const eased = 1 - Math.pow(1 - p, 3);
        el.textContent = fmt(el, p < 1 ? target * eased : target);
        if (p < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    });
  }, { threshold: 0.35 });
  io.observe(section);
}
