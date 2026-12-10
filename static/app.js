(() => {
  const heroPage = document.getElementById("heroPage");
  const ragPage = document.getElementById("ragPage");
  const heroCanvas = document.getElementById("heroCanvas");
  const heroCtx = heroCanvas.getContext("2d");
  const ragBgCanvas = document.getElementById("ragBgCanvas");
  const ragCtx = ragBgCanvas.getContext("2d");

  const heroMotionBtn = document.getElementById("heroMotionBtn");
  const scrollDownBtn = document.getElementById("scrollDownBtn");
  const scrollUpBtn = document.getElementById("scrollUpBtn");
  const odometerBar = document.getElementById("odometerBar");

  let motionPaused = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (motionPaused) heroMotionBtn.textContent = "Resume Animation";

  scrollDownBtn.addEventListener("click", () => {
    ragPage.scrollIntoView({ behavior: "smooth" });
  });
  scrollUpBtn.addEventListener("click", () => {
    heroPage.scrollIntoView({ behavior: "smooth" });
  });

  // ==================== BUILD ROLLING 0-9 ODOMETER ====================
  const odoReels = [];
  for (let i = 0; i < 10; i++) {
    const slot = document.createElement("div");
    slot.className = "odo-slot";
    const reel = document.createElement("div");
    reel.className = "odo-reel";
    for (let d = 0; d <= 9; d++) {
      const span = document.createElement("span");
      span.textContent = String(d);
      reel.appendChild(span);
    }
    reel.style.transform = `translateY(-${i * 44}px)`;
    slot.appendChild(reel);
    odometerBar.appendChild(slot);
    odoReels.push({ reel, val: i });
  }

  // ==================== LIVE MATH CARDS ROTATION ====================
  const cardData = {
    cardArithmetic: [
      "8 × 9 = 72  •  96 ÷ 8 = 12",
      "15 + 27 = 42  •  81 − 34 = 47",
      "14 × 6 = 84  •  144 ÷ 12 = 12",
      "25 + 75 = 100  •  99 ÷ 9 = 11",
    ],
    cardFactors: [
      "36 = 2² × 3²  •  Find x: 2x+4=14 ⇒ x=5",
      "x² − 9 = (x − 3)(x + 3)",
      "60 = 2² × 3 × 5  •  3x − 7 = 11 ⇒ x = 6",
      "x² + 5x + 6 = (x + 2)(x + 3)",
    ],
    cardIntegration: [
      "∫ x² dx = x³/3 + C",
      "∫ sin x dx = −cos x + C",
      "∫ eˣ dx = eˣ + C",
      "∫₁² 2x dx = [x²]₁² = 3",
    ],
    cardPnC: [
      "⁵C₂ = 10  •  ⁵P₂ = 20",
      "ⁿCᵣ = n! / (r!(n − r)!)",
      "⁶P₃ = 120  •  ⁶C₃ = 20",
      "⁴P₄ = 4! = 24",
    ],
    cardSquares: [
      "12² = 144  •  5³ = 125",
      "Perfect Squares: 1, 4, 9, 16, 25, 36",
      "Perfect Cubes: 1, 8, 27, 64, 125, 216",
      "15² = 225  •  √169 = 13",
    ],
    cardHappy: [
      "19 → 1²+9²=82 → 8²+2²=68 → 100 → 1 ✓",
      "7 → 49 → 97 → 130 → 10 → 1 ✓",
      "23 → 2²+3²=13 → 1²+3²=10 → 1 ✓",
      "Happy Nos: 1, 7, 10, 13, 19, 23, 28, 31",
    ],
  };

  let cardStep = 0;
  function cycleHeroMath() {
    if (motionPaused) return;
    cardStep += 1;

    odoReels.forEach((item, idx) => {
      item.val = (item.val + (idx % 2 === 0 ? 1 : 3)) % 10;
      item.reel.style.transform = `translateY(-${item.val * 44}px)`;
    });

    Object.entries(cardData).forEach(([id, list], idx) => {
      const card = document.getElementById(id);
      if (!card) return;
      const exprEl = card.querySelector(".card-expr");
      exprEl.textContent = list[(cardStep + idx) % list.length];
      card.classList.add("flash");
      setTimeout(() => card.classList.remove("flash"), 380);
    });
  }
  setInterval(cycleHeroMath, 2200);

  // ==================== HERO CANVAS: GOLD FIBONACCI SNAIL + ROLLING MATH ====================
  function resizeCanvases() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    heroCanvas.width = Math.floor(heroPage.clientWidth * dpr);
    heroCanvas.height = Math.floor(heroPage.clientHeight * dpr);
    heroCtx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ragBgCanvas.width = Math.floor(ragPage.clientWidth * dpr);
    ragBgCanvas.height = Math.floor(ragPage.clientHeight * dpr);
    ragCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  resizeCanvases();
  window.addEventListener("resize", resizeCanvases);

  const OPS = ["+", "−", "×", "÷"];
  const SNAIL_TOKENS = [
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
    "1²=1", "2²=4", "3²=9", "4³=64", "∫x dx", "ⁿCᵣ", "ⁿPᵣ",
    "Happy:19→1", "x²−4=(x−2)(x+2)", "φ≈1.618", "√144=12", "5!=120",
  ];

  function rand(min, max) {
    return Math.random() * (max - min) + min;
  }

  const heroDigits = Array.from({ length: 34 }, (_, i) => ({
    val: i % 10,
    x: rand(30, window.innerWidth - 30),
    y: rand(40, window.innerHeight - 40),
    vx: rand(-0.65, 0.65) || 0.3,
    vy: rand(-0.65, 0.65) || -0.3,
    size: rand(18, 32),
    rot: rand(0, Math.PI * 2),
    vrot: rand(-0.02, 0.02),
    cooldown: 0,
  }));

  const snailTrail = [];
  const heroBursts = [];
  const snail = {
    x: 90,
    y: 0,
    speed: 1.45,
    trailTick: 0,
  };

  function drawFibonacciSnail(ctx, x, y, angle, time) {
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(angle);
    ctx.scale(2.05, 2.05);

    const glow = ctx.createRadialGradient(-6, -12, 4, -6, -12, 48);
    glow.addColorStop(0, "rgba(255, 215, 0, 0.58)");
    glow.addColorStop(0.55, "rgba(218, 165, 32, 0.25)");
    glow.addColorStop(1, "rgba(212, 175, 55, 0)");
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(-6, -12, 48, 0, Math.PI * 2);
    ctx.fill();

    const bodyGrad = ctx.createLinearGradient(-34, 0, 36, 10);
    bodyGrad.addColorStop(0, "#b8860b");
    bodyGrad.addColorStop(0.5, "#ffd700");
    bodyGrad.addColorStop(1, "#ffe57f");
    ctx.fillStyle = bodyGrad;
    ctx.beginPath();
    ctx.moveTo(-34, 8);
    ctx.quadraticCurveTo(0, 14, 32, 6);
    ctx.quadraticCurveTo(38, 1, 30, -3);
    ctx.quadraticCurveTo(10, -2, -28, 2);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "#fff6cc";
    ctx.lineWidth = 0.8;
    ctx.stroke();

    const bob = Math.sin(time * 0.08) * 2.5;
    ctx.strokeStyle = "#ffd700";
    ctx.lineWidth = 2.1;
    ctx.beginPath();
    ctx.moveTo(28, -1);
    ctx.quadraticCurveTo(36, -12 + bob, 41, -15 + bob);
    ctx.moveTo(25, 0);
    ctx.quadraticCurveTo(32, -9 - bob, 37, -11 - bob);
    ctx.stroke();

    ctx.fillStyle = "#fffbe6";
    ctx.beginPath();
    ctx.arc(41, -15 + bob, 2.4, 0, Math.PI * 2);
    ctx.arc(37, -11 - bob, 2.4, 0, Math.PI * 2);
    ctx.fill();

    ctx.save();
    ctx.translate(-6, -12);
    const shellGrad = ctx.createRadialGradient(-5, -6, 2, 0, 0, 21);
    shellGrad.addColorStop(0, "#fff3b0");
    shellGrad.addColorStop(0.45, "#ffd700");
    shellGrad.addColorStop(0.85, "#d4af37");
    shellGrad.addColorStop(1, "#996515");
    ctx.fillStyle = shellGrad;
    ctx.beginPath();
    ctx.arc(0, 0, 20.5, 0, Math.PI * 2);
    ctx.fill();

    ctx.strokeStyle = "#fff8dc";
    ctx.lineWidth = 2;
    ctx.beginPath();
    for (let a = 0; a < Math.PI * 4.4; a += 0.15) {
      const r = 1.15 * a + 1.2;
      const sx = Math.cos(a - time * 0.03) * r;
      const sy = Math.sin(a - time * 0.03) * r;
      if (a === 0) ctx.moveTo(sx, sy);
      else ctx.lineTo(sx, sy);
    }
    ctx.stroke();
    ctx.restore();

    ctx.restore();
  }

  let frameTime = 0;
  function animateHero() {
    const w = heroPage.clientWidth;
    const h = heroPage.clientHeight;
    heroCtx.clearRect(0, 0, w, h);

    heroCtx.strokeStyle = "rgba(220, 38, 38, 0.065)";
    heroCtx.lineWidth = 1;
    for (let gx = 0; gx < w; gx += 48) {
      heroCtx.beginPath();
      heroCtx.moveTo(gx, 0);
      heroCtx.lineTo(gx, h);
      heroCtx.stroke();
    }
    for (let gy = 0; gy < h; gy += 48) {
      heroCtx.beginPath();
      heroCtx.moveTo(0, gy);
      heroCtx.lineTo(w, gy);
      heroCtx.stroke();
    }

    for (let i = 0; i < heroDigits.length; i++) {
      const d = heroDigits[i];
      if (!motionPaused) {
        d.x += d.vx;
        d.y += d.vy;
        d.rot += d.vrot;
        if (d.x < 20 || d.x > w - 20) d.vx *= -1;
        if (d.y < 30 || d.y > h - 20) d.vy *= -1;
        if (d.cooldown > 0) d.cooldown -= 1;
      }

      heroCtx.save();
      heroCtx.translate(d.x, d.y);
      heroCtx.rotate(Math.sin(d.rot) * 0.18);
      heroCtx.font = `800 ${d.size}px "JetBrains Mono", Consolas, monospace`;
      heroCtx.fillStyle = i % 2 === 0 ? "rgba(239, 68, 68, 0.30)" : "rgba(220, 38, 38, 0.22)";
      heroCtx.fillText(String(d.val), -d.size * 0.3, d.size * 0.35);
      heroCtx.restore();
    }

    if (!motionPaused) {
      for (let i = 0; i < heroDigits.length; i++) {
        const a = heroDigits[i];
        if (a.cooldown > 0) continue;
        for (let j = i + 1; j < heroDigits.length; j++) {
          const b = heroDigits[j];
          if (b.cooldown > 0) continue;
          const dx = a.x - b.x;
          const dy = a.y - b.y;
          if (dx * dx + dy * dy < 1900) {
            a.cooldown = 160;
            b.cooldown = 160;
            const op = OPS[(a.val + b.val) % OPS.length];
            let expr = "";
            if (op === "+") expr = `${a.val} + ${b.val} = ${a.val + b.val}`;
            else if (op === "−") expr = `${Math.max(a.val, b.val)} − ${Math.min(a.val, b.val)} = ${Math.abs(a.val - b.val)}`;
            else if (op === "×") expr = `${a.val} × ${b.val} = ${a.val * b.val}`;
            else expr = b.val !== 0 ? `${a.val * b.val} ÷ ${b.val} = ${a.val}` : `${a.val}² = ${a.val * a.val}`;

            const mx = (a.x + b.x) / 2;
            const my = (a.y + b.y) / 2;
            snailTrail.push({ text: expr, x: mx, y: my, vy: -0.35, life: 1.0 });
            heroBursts.push({ x: mx, y: my, r: 6, life: 1.0 });
            break;
          }
        }
      }
    }

    if (!motionPaused) {
      frameTime += 1;
      snail.x += snail.speed;
      if (snail.x > w + 70) snail.x = -70;
      snail.trailTick += 1;
      if (snail.trailTick % 26 === 0) {
        const token = SNAIL_TOKENS[(snail.trailTick / 26) % SNAIL_TOKENS.length | 0];
        snailTrail.push({
          text: token,
          x: snail.x - 24,
          y: snail.y - 4,
          vy: -0.25,
          life: 1.0,
        });
        if (snailTrail.length > 24) snailTrail.shift();
      }
    }

    const baseY = h * 0.84;
    const prevY = baseY + Math.sin((snail.x - 4) * 0.012) * 26;
    snail.y = baseY + Math.sin(snail.x * 0.012) * 26;
    const angle = Math.atan2(snail.y - prevY, 4);

    heroCtx.beginPath();
    heroCtx.strokeStyle = "rgba(220, 38, 38, 0.30)";
    heroCtx.lineWidth = 2;
    for (let px = 0; px <= w; px += 18) {
      const py = baseY + Math.sin(px * 0.012) * 26;
      if (px === 0) heroCtx.moveTo(px, py);
      else heroCtx.lineTo(px, py);
    }
    heroCtx.stroke();

    for (let i = heroBursts.length - 1; i >= 0; i--) {
      const b = heroBursts[i];
      heroCtx.beginPath();
      heroCtx.arc(b.x, b.y, b.r, 0, Math.PI * 2);
      heroCtx.strokeStyle = `rgba(239, 68, 68, ${b.life * 0.58})`;
      heroCtx.lineWidth = 1.6;
      heroCtx.stroke();
      if (!motionPaused) {
        b.r += 1.2;
        b.life -= 0.025;
        if (b.life <= 0) heroBursts.splice(i, 1);
      }
    }

    heroCtx.font = `700 13px "JetBrains Mono", Consolas, monospace`;
    for (let i = snailTrail.length - 1; i >= 0; i--) {
      const item = snailTrail[i];
      heroCtx.fillStyle = `rgba(254, 202, 202, ${Math.max(0, item.life * 0.76)})`;
      heroCtx.fillText(item.text, item.x, item.y);
      if (!motionPaused) {
        item.y += item.vy;
        item.life -= 0.0045;
        if (item.life <= 0) snailTrail.splice(i, 1);
      }
    }

    drawFibonacciSnail(heroCtx, snail.x, snail.y, angle, frameTime);

    const rw = ragPage.clientWidth;
    const rh = ragPage.clientHeight;
    ragCtx.clearRect(0, 0, rw, rh);
    ragCtx.strokeStyle = "rgba(220, 38, 38, 0.05)";
    ragCtx.lineWidth = 1;
    for (let gx = 0; gx < rw; gx += 54) {
      ragCtx.beginPath();
      ragCtx.moveTo(gx, 0);
      ragCtx.lineTo(gx, rh);
      ragCtx.stroke();
    }
    for (let gy = 0; gy < rh; gy += 54) {
      ragCtx.beginPath();
      ragCtx.moveTo(0, gy);
      ragCtx.lineTo(rw, gy);
      ragCtx.stroke();
    }

    requestAnimationFrame(animateHero);
  }
  requestAnimationFrame(animateHero);

  heroMotionBtn.addEventListener("click", () => {
    motionPaused = !motionPaused;
    heroMotionBtn.textContent = motionPaused ? "Resume Animation" : "Pause Animation";
    if (typeof syncSlideshowState === "function") syncSlideshowState();
  });

  // ==================== PAGE 2: TOPBAR LIVE TICKER & DIGIT STRIP ====================
  const tickerEl = document.getElementById("liveTicker");
  const digitStrip = Array.from(document.querySelectorAll("#digitStrip span"));

  const TICKER_POOL = [
    "Bayes: P(A|B) = P(B|A)P(A)/P(B)",
    "∫ x² dx = x³/3 + C",
    "⁵C₂ = 10 • ⁵P₂ = 20",
    "Happy No: 19 → 82 → 68 → 100 → 1",
    "12² = 144 • 5³ = 125",
    "x² − 9 = (x − 3)(x + 3)",
    "sin²θ + cos²θ = 1",
  ];

  function updateTicker() {
    const picked = [];
    for (let i = 0; i < 3; i++) {
      const txt = TICKER_POOL[(cardStep + i) % TICKER_POOL.length];
      picked.push(`<span class="ticker-pill">${txt}</span>`);
    }
    tickerEl.innerHTML = picked.join("");

    digitStrip.forEach((el) => el.classList.remove("active"));
    const a = Math.floor(Math.random() * 10);
    const b = Math.floor(Math.random() * 10);
    if (digitStrip[a]) digitStrip[a].classList.add("active");
    if (digitStrip[b]) digitStrip[b].classList.add("active");
  }
  updateTicker();
  setInterval(() => {
    if (!motionPaused) updateTicker();
  }, 2400);

  // ==================== INTERACTIVE FUNCTION GRAPH PLOTTER ====================
  function extractPlotFormula(text) {
    const m = text.match(/(?:y|f\s*\(\s*x\s*\))\s*=\s*([^\n,;.$]{2,40})/i);
    if (m && m[1] && /x/i.test(m[1])) {
      return m[1].trim();
    }
    const lower = text.toLowerCase();
    if (/\b(plot|graph|parabola|quadratic)\b/.test(lower)) {
      const expr = text.match(/([0-9]*\s*\*?\s*x\s*\^\s*2[^\n,;.?$]{0,20})/i);
      if (expr) return expr[1].trim();
      return "x^2 - 4";
    }
    if (/\bsin\s*\(?x\)?/i.test(lower)) return "sin(x)";
    if (/\bcos\s*\(?x\)?/i.test(lower)) return "cos(x)";
    return null;
  }

  function compileMathExpr(rawExpr) {
    let s = rawExpr.replace(/\s+/g, "").toLowerCase();
    s = s.replace(/(\d)([a-z(])/g, "$1*$2");
    s = s.replace(/\)\(/g, ")*(");
    s = s.replace(/\^/g, "**");
    if (!/^[0-9x+\-*/().,a-z]+$/.test(s)) return null;
    const allowed = new Set(["x", "sin", "cos", "tan", "sqrt", "abs", "log", "exp", "pi", "e"]);
    const idents = s.match(/[a-z]+/g) || [];
    if (idents.some((id) => !allowed.has(id))) return null;
    const jsExpr = s
      .replace(/\bsin\b/g, "Math.sin")
      .replace(/\bcos\b/g, "Math.cos")
      .replace(/\btan\b/g, "Math.tan")
      .replace(/\bsqrt\b/g, "Math.sqrt")
      .replace(/\babs\b/g, "Math.abs")
      .replace(/\blog\b/g, "Math.log")
      .replace(/\bexp\b/g, "Math.exp")
      .replace(/\bpi\b/g, "Math.PI")
      .replace(/\be\b/g, "Math.E");
    try {
      const fn = new Function("x", `return (${jsExpr});`);
      fn(1);
      return fn;
    } catch (_) {
      return null;
    }
  }

  function drawPlot(canvas, exprStr) {
    const fn = compileMathExpr(exprStr);
    const ctx = canvas.getContext("2d");
    const w = canvas.clientWidth || 520;
    const h = canvas.clientHeight || 210;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.floor(w * dpr);
    canvas.height = Math.floor(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.clearRect(0, 0, w, h);
    const xMin = -8, xMax = 8, yMin = -6, yMax = 6;
    const toPx = (x) => ((x - xMin) / (xMax - xMin)) * w;
    const toPy = (y) => h - ((y - yMin) / (yMax - yMin)) * h;

    // Grid
    ctx.strokeStyle = "rgba(255,255,255,0.06)";
    ctx.lineWidth = 1;
    for (let x = -8; x <= 8; x++) {
      const px = toPx(x);
      ctx.beginPath(); ctx.moveTo(px, 0); ctx.lineTo(px, h); ctx.stroke();
    }
    for (let y = -6; y <= 6; y++) {
      const py = toPy(y);
      ctx.beginPath(); ctx.moveTo(0, py); ctx.lineTo(w, py); ctx.stroke();
    }

    // Axes
    ctx.strokeStyle = "rgba(248, 113, 113, 0.5)";
    ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(0, toPy(0)); ctx.lineTo(w, toPy(0)); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(toPx(0), 0); ctx.lineTo(toPx(0), h); ctx.stroke();

    if (!fn) {
      ctx.fillStyle = "#f87171";
      ctx.font = "13px JetBrains Mono, monospace";
      ctx.fillText("Invalid expression (use x, sin, cos, sqrt, ^)", 14, 24);
      return;
    }

    // Plot curve
    ctx.strokeStyle = "#ffd700";
    ctx.lineWidth = 2.4;
    ctx.beginPath();
    let started = false;
    for (let px = 0; px <= w; px += 2) {
      const x = xMin + (px / w) * (xMax - xMin);
      let y;
      try { y = fn(x); } catch (_) { y = NaN; }
      if (!Number.isFinite(y) || Math.abs(y) > 40) {
        started = false;
        continue;
      }
      const py = toPy(y);
      if (!started) {
        ctx.moveTo(px, py);
        started = true;
      } else {
        ctx.lineTo(px, py);
      }
    }
    ctx.stroke();
  }

  function createPlotCard(formula) {
    const box = document.createElement("div");
    box.className = "plot-card";
    box.innerHTML = `
      <div class="plot-controls">
        <span>f(x) =</span>
        <input type="text" class="plot-expr-input" value="${escapeHtml(formula)}" />
        <button type="button" class="open-pdf-btn plot-redraw-btn">Plot</button>
      </div>
      <canvas class="plot-canvas"></canvas>
    `;
    const input = box.querySelector(".plot-expr-input");
    const btn = box.querySelector(".plot-redraw-btn");
    const canvas = box.querySelector(".plot-canvas");
    const render = () => drawPlot(canvas, input.value);
    btn.addEventListener("click", render);
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); render(); } });
    requestAnimationFrame(render);
    return box;
  }

  // ==================== CHAT, STREAMING & PDF MODAL ====================
  const chatFeed = document.getElementById("chatFeed");
  const askForm = document.getElementById("askForm");
  const questionInput = document.getElementById("questionInput");
  const sendBtn = document.getElementById("sendBtn");
  const subjectSelect = document.getElementById("subjectSelect");
  const classSelect = document.getElementById("classSelect");
  const tutorModeSelect = document.getElementById("tutorModeSelect");
  const modeSelect = document.getElementById("modeSelect");
  const modelSelect = document.getElementById("modelSelect");
  const includeAnswersEl = document.getElementById("includeAnswers");
  const statusPill = document.getElementById("indexStatus");
  const statusText = document.getElementById("statusText");
  const cacheText = document.getElementById("cacheText");
  const clearCacheBtn = document.getElementById("clearCacheBtn");
  const clearChatBtn = document.getElementById("clearChatBtn");
  const openSyllabusBtn = document.getElementById("openSyllabusBtn");
  const openUploadBtn = document.getElementById("openUploadBtn");
  const exportMdBtn = document.getElementById("exportMdBtn");
  const exportPdfBtn = document.getElementById("exportPdfBtn");

  const heroAskForm = document.getElementById("heroAskForm");
  const heroClassSelect = document.getElementById("heroClassSelect");
  const heroQuestionInput = document.getElementById("heroQuestionInput");

  const pdfModal = document.getElementById("pdfModal");
  const pdfModalTitle = document.getElementById("pdfModalTitle");
  const pdfFrame = document.getElementById("pdfFrame");
  const closePdfModal = document.getElementById("closePdfModal");

  const syllabusModal = document.getElementById("syllabusModal");
  const syllabusModalTitle = document.getElementById("syllabusModalTitle");
  const syllabusList = document.getElementById("syllabusList");
  const closeSyllabusModal = document.getElementById("closeSyllabusModal");

  const uploadModal = document.getElementById("uploadModal");
  const closeUploadModal = document.getElementById("closeUploadModal");
  const uploadForm = document.getElementById("uploadForm");
  const uploadSubject = document.getElementById("uploadSubject");
  const uploadClass = document.getElementById("uploadClass");
  const uploadFiles = document.getElementById("uploadFiles");
  const uploadStatus = document.getElementById("uploadStatus");
  const uploadSubmitBtn = document.getElementById("uploadSubmitBtn");

  let chatHistory = [];
  let studySession = [];

  closePdfModal.addEventListener("click", () => {
    pdfModal.classList.add("hidden");
    pdfFrame.src = "about:blank";
  });
  pdfModal.addEventListener("click", (e) => {
    if (e.target === pdfModal) {
      pdfModal.classList.add("hidden");
      pdfFrame.src = "about:blank";
    }
  });

  closeSyllabusModal.addEventListener("click", () => syllabusModal.classList.add("hidden"));
  syllabusModal.addEventListener("click", (e) => {
    if (e.target === syllabusModal) syllabusModal.classList.add("hidden");
  });

  closeUploadModal.addEventListener("click", () => uploadModal.classList.add("hidden"));
  uploadModal.addEventListener("click", (e) => {
    if (e.target === uploadModal) uploadModal.classList.add("hidden");
  });

  function openPdfPreview(fileName, pageNum, label) {
    const subj = subjectSelect.value || "mathematics";
    pdfModalTitle.textContent = label || `${fileName} — Page ${pageNum}`;
    pdfFrame.src = `/api/pdf/${encodeURIComponent(fileName)}?subject=${encodeURIComponent(subj)}#page=${encodeURIComponent(pageNum)}`;
    pdfModal.classList.remove("hidden");
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatInline(line) {
    return line
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  }

  function formatAnswerHtml(raw) {
    const escaped = escapeHtml(raw);
    const lines = escaped.split(/\r?\n/);
    const out = [];
    let inList = false;

    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed) {
        if (inList) { out.push("</ul>"); inList = false; }
        continue;
      }
      if (/^#{1,4}\s+/.test(trimmed)) {
        if (inList) { out.push("</ul>"); inList = false; }
        out.push(`<h3>${formatInline(trimmed.replace(/^#{1,4}\s+/, ""))}</h3>`);
      } else if (/^[-*]\s+/.test(trimmed)) {
        if (!inList) { out.push("<ul>"); inList = true; }
        out.push(`<li>${formatInline(trimmed.replace(/^[-*]\s+/, ""))}</li>`);
      } else {
        if (inList) { out.push("</ul>"); inList = false; }
        out.push(`<p>${formatInline(trimmed)}</p>`);
      }
    }
    if (inList) out.push("</ul>");
    return out.join("");
  }

  function renderMathIn(el) {
    if (typeof window.renderMathInElement === "function") {
      try {
        window.renderMathInElement(el, {
          delimiters: [
            { left: "$$", right: "$$", display: true },
            { left: "$", right: "$", display: false },
            { left: "\\(", right: "\\)", display: false },
            { left: "\\[", right: "\\]", display: true },
          ],
          throwOnError: false,
        });
      } catch (_) {}
    }
  }

  function updateCacheLabel(cacheInfo) {
    if (!cacheInfo) return;
    cacheText.textContent = `Cache: ${cacheInfo.entries} / ${cacheInfo.max_entries} (Auto-LRU)`;
  }

  async function refreshCacheStats() {
    try {
      const r = await fetch("/api/cache/stats");
      if (r.ok) updateCacheLabel(await r.json());
    } catch (_) {}
  }

  async function loadHealth() {
    const subj = subjectSelect.value || "mathematics";
    try {
      const res = await fetch(`/api/health?subject=${encodeURIComponent(subj)}`);
      const data = await res.json();
      if (data.status === "ready" && data.index_info) {
        statusPill.classList.add("ready");
        statusPill.classList.remove("error");
        const pdfs = data.manifest?.total_pdfs ?? "?";
        const chunks = data.index_info.total_chunks ?? "?";
        statusText.textContent = `${subj.toUpperCase()} • ${pdfs} files • ${chunks} chunks`;
        if (data.cache) updateCacheLabel(data.cache);
        if (data.default_model) {
          const exists = Array.from(modelSelect.options).some((o) => o.value === data.default_model);
          if (!exists) modelSelect.add(new Option(data.default_model, data.default_model));
          modelSelect.value = data.default_model;
        }
      } else {
        statusPill.classList.add("error");
        statusPill.classList.remove("ready");
        statusText.textContent = subj === "mathematics"
          ? "Index missing — run python cli.py ingest"
          : `No ${subj} files uploaded yet — click + Upload`;
      }
    } catch (_) {
      statusPill.classList.add("error");
      statusText.textContent = "Server unavailable";
    }
  }
  loadHealth();

  subjectSelect.addEventListener("change", () => {
    chatHistory = [];
    loadHealth();
  });

  clearCacheBtn.addEventListener("click", async () => {
    try {
      await fetch("/api/cache", { method: "DELETE" });
      await refreshCacheStats();
    } catch (_) {}
  });

  const YAWNING_CAT_SVG = `
    <svg class="cat-yawn-svg" viewBox="0 0 72 60" aria-hidden="true">
      <g class="cat-yawn-head">
        <polygon points="10,24 14,5 25,16" fill="#18181b" stroke="#ef4444" stroke-width="2"/>
        <polygon points="54,24 50,5 39,16" fill="#18181b" stroke="#ef4444" stroke-width="2"/>
        <polygon points="14,20 16,10 22,17" fill="#991b1b"/>
        <polygon points="50,20 48,10 42,17" fill="#991b1b"/>
        <ellipse cx="32" cy="33" rx="23" ry="20" fill="#18181b" stroke="#ef4444" stroke-width="2"/>
        <path d="M16 28 Q22 23 28 28" fill="none" stroke="#ffd700" stroke-width="2.6" stroke-linecap="round"/>
        <path d="M36 28 Q42 23 48 28" fill="none" stroke="#ffd700" stroke-width="2.6" stroke-linecap="round"/>
        <line x1="6" y1="33" x2="17" y2="34" stroke="#a1a1aa" stroke-width="1.2"/>
        <line x1="7" y1="38" x2="17" y2="37" stroke="#a1a1aa" stroke-width="1.2"/>
        <line x1="47" y1="34" x2="58" y2="33" stroke="#a1a1aa" stroke-width="1.2"/>
        <line x1="47" y1="37" x2="57" y2="38" stroke="#a1a1aa" stroke-width="1.2"/>
        <polygon points="30,33 34,33 32,35.5" fill="#f87171"/>
        <g class="cat-yawn-mouth">
          <ellipse cx="32" cy="41" rx="6.5" ry="7.5" fill="#7f1d1d" stroke="#fca5a5" stroke-width="1.2"/>
          <ellipse cx="32" cy="44" rx="4" ry="3.2" fill="#f43f5e"/>
        </g>
        <path d="M18 50 Q32 54 46 50" fill="none" stroke="#dc2626" stroke-width="3.5" stroke-linecap="round"/>
        <circle cx="32" cy="53" r="3" fill="#ffd700"/>
      </g>
      <text class="cat-zzz" x="55" y="14" font-size="10">z</text>
      <text class="cat-zzz" x="62" y="8" font-size="12">Z</text>
    </svg>
  `;

  const BIG_EYES_CAT_SVG = `
    <svg width="32" height="28" viewBox="0 0 64 56" aria-hidden="true">
      <polygon points="10,22 14,4 25,15" fill="#18181b" stroke="#ef4444" stroke-width="2"/>
      <polygon points="54,22 50,4 39,15" fill="#18181b" stroke="#ef4444" stroke-width="2"/>
      <polygon points="14,19 16,9 22,16" fill="#991b1b"/>
      <polygon points="50,19 48,9 42,16" fill="#991b1b"/>
      <ellipse cx="32" cy="31" rx="23" ry="20" fill="#18181b" stroke="#ef4444" stroke-width="2"/>
      <circle class="cat-eye-pupil" cx="22" cy="29" r="7.5" fill="#ffd700"/>
      <circle class="cat-eye-pupil" cx="42" cy="29" r="7.5" fill="#ffd700"/>
      <circle class="cat-eye-pupil" cx="22" cy="29" r="4.6" fill="#09090b"/>
      <circle class="cat-eye-pupil" cx="42" cy="29" r="4.6" fill="#09090b"/>
      <circle cx="20" cy="26.5" r="2" fill="#ffffff"/>
      <circle cx="40" cy="26.5" r="2" fill="#ffffff"/>
      <circle cx="24" cy="31" r="1" fill="#ffffff"/>
      <circle cx="44" cy="31" r="1" fill="#ffffff"/>
      <polygon points="30,37 34,37 32,40" fill="#ef4444"/>
      <path d="M27 42 Q32 45 37 42" fill="none" stroke="#f8fafc" stroke-width="1.6" stroke-linecap="round"/>
      <path d="M18 48 Q32 52 46 48" fill="none" stroke="#dc2626" stroke-width="3.5" stroke-linecap="round"/>
      <circle cx="32" cy="51" r="3" fill="#ffd700"/>
    </svg>
  `;

  function buildSourcesHtml(sources) {
    if (!sources.length) return "";
    return `<details class="sources-box">
      <summary>View ${sources.length} NCERT Textbook Source${sources.length > 1 ? "s" : ""}</summary>
      <div class="sources-list">
        ${sources
          .map(
            (s) => `<div class="source-item">
              <div class="source-head-row">
                <span class="source-head">Class ${escapeHtml(s.class_num)} • ${escapeHtml(s.chapter_title)} • Page ${escapeHtml(s.page_num)} (${escapeHtml(s.section_type)})</span>
                <button type="button" class="open-pdf-btn" data-file="${escapeHtml(s.file_name)}" data-page="${escapeHtml(s.page_num)}" data-label="Class ${escapeHtml(s.class_num)} • ${escapeHtml(s.chapter_title)} • Page ${escapeHtml(s.page_num)}">Open PDF ↗</button>
              </div>
              <div class="source-snippet">${escapeHtml(s.text)}</div>
            </div>`
          )
          .join("")}
      </div>
    </details>`;
  }

  function wirePdfButtons(container) {
    container.querySelectorAll(".open-pdf-btn[data-file]").forEach((btn) => {
      btn.addEventListener("click", () => {
        openPdfPreview(btn.dataset.file, btn.dataset.page, btn.dataset.label);
      });
    });
  }

  function appendUserMessage(text, classLabel) {
    const div = document.createElement("div");
    div.className = "msg user";
    div.innerHTML = `<div style="font-size:0.74rem;opacity:0.85;margin-bottom:4px;">${escapeHtml(classLabel)}</div>${escapeHtml(text)}`;
    chatFeed.appendChild(div);
    chatFeed.scrollTop = chatFeed.scrollHeight;
  }

  async function submitQuestion(questionText) {
    const subj = subjectSelect.value || "mathematics";
    const classVal = classSelect.value ? Number(classSelect.value) : null;
    const tutorMode = tutorModeSelect.value;
    const classLabel = `${subj.toUpperCase()} • ${classVal ? `Class ${classVal}` : "All Classes"} • ${tutorMode}`;
    appendUserMessage(questionText, classLabel);

    sendBtn.disabled = true;
    sendBtn.querySelector("span").textContent = "Solving...";

    const msgEl = document.createElement("div");
    msgEl.className = "msg assistant";
    msgEl.innerHTML = `
      <div class="msg-meta">
        <span class="meta-label">${escapeHtml(subj.toUpperCase())} • ${escapeHtml(classVal ? `Class ${classVal}` : "Classes 1–12")} • Streaming...</span>
        <span class="cat-slot"></span>
      </div>
      <div class="cat-yawn-box">
        ${YAWNING_CAT_SVG}
        <div class="cat-yawn-text">
          <strong>*Yawn...* Searching ${escapeHtml(subj)} books...</strong>
          <span>Cat wakes up with big eyes as soon as sources are found!</span>
        </div>
      </div>
      <div class="answer-body" style="margin-top:8px;"></div>
      <div class="sources-container"></div>
    `;
    chatFeed.appendChild(msgEl);
    chatFeed.scrollTop = chatFeed.scrollHeight;

    const metaLabel = msgEl.querySelector(".meta-label");
    const catSlot = msgEl.querySelector(".cat-slot");
    const yawnBox = msgEl.querySelector(".cat-yawn-box");
    const answerBody = msgEl.querySelector(".answer-body");
    const sourcesContainer = msgEl.querySelector(".sources-container");

    let fullAnswer = "";
    let sources = [];
    let modelUsed = modelSelect.value;
    let wasCached = false;

    try {
      const res = await fetch("/api/ask/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: questionText,
          subject: subj,
          class_num: classVal,
          class_mode: modeSelect.value,
          top_k: 6,
          model: modelSelect.value,
          include_answers: includeAnswersEl.checked,
          tutor_mode: tutorMode,
          history: chatHistory.slice(-6),
        }),
      });

      if (!res.ok || !res.body) {
        let errDetail = `HTTP ${res.status}`;
        try {
          const errJson = await res.json();
          if (errJson.detail) errDetail = errJson.detail;
        } catch (_) {}
        throw new Error(errDetail);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split("\n\n");
        buffer = events.pop() || "";

        for (const evt of events) {
          const line = evt.split("\n").find((l) => l.startsWith("data: "));
          if (!line) continue;
          const payload = JSON.parse(line.slice(6));

          if (payload.event === "sources") {
            sources = payload.sources || [];
            wasCached = Boolean(payload.cached);
            yawnBox.remove();
            catSlot.innerHTML = `<span class="cat-big-eyes-badge">${BIG_EYES_CAT_SVG}<span>${wasCached ? "⚡ Cached • " : ""}Found ${sources.length} source${sources.length === 1 ? "" : "s"}!</span></span>`;
            sourcesContainer.innerHTML = buildSourcesHtml(sources);
            wirePdfButtons(sourcesContainer);
          } else if (payload.event === "token") {
            fullAnswer += payload.text || "";
            answerBody.innerHTML = formatAnswerHtml(fullAnswer);
            chatFeed.scrollTop = chatFeed.scrollHeight;
          } else if (payload.event === "done") {
            modelUsed = payload.model_used || modelUsed;
            wasCached = Boolean(payload.cached);
          } else if (payload.event === "error") {
            throw new Error(payload.detail || "Streaming error.");
          }
        }
      }

      const metaSummary = `${subj.toUpperCase()} • ${classVal ? `Requested Class ${classVal}` : "Classes 1–12"} • Model: ${modelUsed}${wasCached ? " • ⚡ Cache Hit" : ""}`;
      metaLabel.textContent = metaSummary;
      renderMathIn(answerBody);

      const plotFormula = extractPlotFormula(questionText + "\n" + fullAnswer);
      if (plotFormula) {
        msgEl.appendChild(createPlotCard(plotFormula));
      }

      if (fullAnswer.trim()) {
        chatHistory.push({ role: "user", content: questionText });
        chatHistory.push({ role: "assistant", content: fullAnswer });
        if (chatHistory.length > 10) chatHistory = chatHistory.slice(-10);
        studySession.push({ question: questionText, answer: fullAnswer, meta: metaSummary, sources });
      }
      refreshCacheStats();
    } catch (err) {
      yawnBox.remove();
      metaLabel.textContent = "Error";
      answerBody.innerHTML = `<p style="color:#f87171;">${escapeHtml(err.message || "Request failed.")}</p>`;
    } finally {
      sendBtn.disabled = false;
      sendBtn.querySelector("span").textContent = "Solve";
      chatFeed.scrollTop = chatFeed.scrollHeight;
    }
  }

  askForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = questionInput.value.trim();
    if (!q) return;
    questionInput.value = "";
    await submitQuestion(q);
  });

  questionInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      askForm.requestSubmit();
    }
  });

  heroAskForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = heroQuestionInput.value.trim();
    if (heroClassSelect.value !== undefined) {
      classSelect.value = heroClassSelect.value;
    }
    ragPage.scrollIntoView({ behavior: "smooth" });
    if (q) {
      heroQuestionInput.value = "";
      await submitQuestion(q);
    } else {
      questionInput.focus();
    }
  });

  document.querySelectorAll(".prompt-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.dataset.class) classSelect.value = btn.dataset.class;
      if (btn.dataset.mode) tutorModeSelect.value = btn.dataset.mode;
      questionInput.value = btn.dataset.q || "";
      askForm.requestSubmit();
    });
  });

  clearChatBtn.addEventListener("click", () => {
    chatHistory = [];
    studySession = [];
    chatFeed.innerHTML = `
      <div class="welcome-card">
        <h3>Ask any NCERT question (Mathematics, Science &amp; Custom Notes)</h3>
        <p>Chat &amp; follow-up memory cleared.</p>
      </div>
    `;
  });

  // ==================== SYLLABUS BROWSER ====================
  openSyllabusBtn.addEventListener("click", async () => {
    const subj = subjectSelect.value || "mathematics";
    syllabusModalTitle.textContent = `Browse ${subj.toUpperCase()} Syllabus`;
    syllabusList.innerHTML = "Loading syllabus...";
    syllabusModal.classList.remove("hidden");

    try {
      const res = await fetch(`/api/classes?subject=${encodeURIComponent(subj)}`);
      const data = await res.json();
      const classes = data.classes || [];
      if (!classes.length) {
        syllabusList.innerHTML = `<p style="color:#a1a1aa;">No indexed chapters for <strong>${escapeHtml(subj)}</strong> yet. Upload PDFs/notes first!</p>`;
        return;
      }
      syllabusList.innerHTML = classes
        .map(
          (c) => `<details class="syllabus-class">
            <summary>Class ${escapeHtml(c.class_num)} — ${escapeHtml(c.book_name)} (${c.chapters.length} files)</summary>
            <div class="syllabus-chapters">
              ${c.chapters
                .map(
                  (ch) => `<div class="syllabus-row">
                    <span>${escapeHtml(ch.chapter_title)} <small style="color:#a1a1aa;">(${escapeHtml(ch.pages)}p)</small></span>
                    <div class="syllabus-btns">
                      <button type="button" class="open-pdf-btn syl-ask" data-class="${escapeHtml(c.class_num)}" data-mode="simple" data-q="Explain the key concepts and formulas of ${escapeHtml(ch.chapter_title)} in Class ${escapeHtml(c.class_num)}.">Explain</button>
                      <button type="button" class="open-pdf-btn syl-ask" data-class="${escapeHtml(c.class_num)}" data-mode="quiz" data-q="${escapeHtml(ch.chapter_title)}">5-MCQ Quiz</button>
                    </div>
                  </div>`
                )
                .join("")}
            </div>
          </details>`
        )
        .join("");

      syllabusList.querySelectorAll(".syl-ask").forEach((btn) => {
        btn.addEventListener("click", () => {
          classSelect.value = btn.dataset.class || "";
          tutorModeSelect.value = btn.dataset.mode || "simple";
          syllabusModal.classList.add("hidden");
          submitQuestion(btn.dataset.q || "");
        });
      });
    } catch (_) {
      syllabusList.innerHTML = "<p style='color:#f87171;'>Failed to load syllabus.</p>";
    }
  });

  // ==================== UPLOAD SCIENCE PDF / NOTES ====================
  openUploadBtn.addEventListener("click", () => {
    uploadStatus.textContent = "";
    uploadModal.classList.remove("hidden");
  });

  uploadForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const files = uploadFiles.files;
    if (!files || !files.length) return;
    const fd = new FormData();
    fd.append("subject", uploadSubject.value);
    fd.append("class_num", uploadClass.value);
    for (const f of files) fd.append("files", f);

    uploadSubmitBtn.disabled = true;
    uploadStatus.textContent = "Extracting text, chunking, and building FAISS + BM25 index...";
    try {
      const res = await fetch("/api/upload", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) {
        uploadStatus.textContent = data.detail || "Upload failed.";
      } else {
        uploadStatus.textContent = `Indexed ${data.uploaded_files} file(s) → ${data.total_chunks} total chunks in '${data.subject}'!`;
        subjectSelect.value = data.subject;
        classSelect.value = uploadClass.value;
        chatHistory = [];
        await loadHealth();
        uploadFiles.value = "";
      }
    } catch (_) {
      uploadStatus.textContent = "Network error during upload.";
    } finally {
      uploadSubmitBtn.disabled = false;
    }
  });

  // ==================== EXPORT STUDY NOTES (.MD & .PDF) ====================
  exportMdBtn.addEventListener("click", () => {
    if (!studySession.length) {
      alert("Ask at least one question first to export study notes.");
      return;
    }
    const md = studySession
      .map((item, idx) => {
        const cites = (item.sources || [])
          .slice(0, 4)
          .map((s) => `- Class ${s.class_num} | ${s.chapter_title} | Page ${s.page_num}`)
          .join("\n");
        return `## Q${idx + 1}. ${item.question}\n*${item.meta}*\n\n${item.answer}\n\n### Sources\n${cites}\n`;
      })
      .join("\n---\n\n");
    const blob = new Blob([`# NCERT Study Notes\n\n${md}`], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "NCERT_Study_Notes.md";
    a.click();
    URL.revokeObjectURL(url);
  });

  exportPdfBtn.addEventListener("click", async () => {
    if (!studySession.length) {
      alert("Ask at least one question first to export PDF study notes.");
      return;
    }
    try {
      const res = await fetch("/api/export-pdf", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: "NCERT Study Notes", items: studySession }),
      });
      if (!res.ok) throw new Error("Export failed");
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "NCERT_Study_Notes.pdf";
      a.click();
      URL.revokeObjectURL(url);
    } catch (_) {
      alert("Could not export PDF study notes.");
    }
  });

  // ==================== LEFT-TO-RIGHT QUOTES & DISCOVERIES SLIDESHOW ====================
  const discoveryTrack = document.getElementById("discoveryTrack");
  const slideshowToggleBtn = document.getElementById("slideshowToggleBtn");
  const filterButtons = Array.from(document.querySelectorAll(".discovery-filter-btn"));
  const heroQuestionEl = document.getElementById("heroQuestionInput");

  const DISCOVERY_QUOTES = [
    {
      name: "Aryabhata",
      category: "math",
      role: "Mathematician • 476–550 CE",
      discovery: "Place-value decimal system, zero concept, Earth's rotation & sine (jya) tables",
      quote: "Just as a person in a boat sees stationary trees moving backward, stationary stars appear to move westward.",
    },
    {
      name: "Brahmagupta",
      category: "math",
      role: "Mathematician • 598–668 CE",
      discovery: "Formal arithmetic rules for zero (0), negative numbers & cyclic quadrilateral area",
      quote: "A number multiplied by zero is zero; a debt subtracted from zero becomes a fortune.",
    },
    {
      name: "Euclid of Alexandria",
      category: "math",
      role: "Mathematician • c. 300 BCE",
      discovery: "Axiomatic Euclidean Geometry, Elements & Euclid's Division Lemma",
      quote: "There is no royal road to geometry.",
    },
    {
      name: "Archimedes",
      category: "science",
      role: "Physicist & Math • c. 287–212 BCE",
      discovery: "Archimedes' Principle of Buoyancy, Law of the Lever & precision bounds of π",
      quote: "Give me a place to stand, and I shall move the Earth.",
    },
    {
      name: "Sir Isaac Newton",
      category: "science",
      role: "Physicist & Math • 1643–1727",
      discovery: "Calculus, Laws of Motion, Universal Gravitation & Binomial expansion",
      quote: "If I have seen further, it is by standing on the shoulders of giants.",
    },
    {
      name: "Leonhard Euler",
      category: "math",
      role: "Mathematician • 1707–1783",
      discovery: "Euler's formula (e^(iπ) + 1 = 0), Graph Theory & notation f(x), e, Σ, i",
      quote: "Nothing takes place in the world whose meaning is not that of some maximum or minimum.",
    },
    {
      name: "Carl Friedrich Gauss",
      category: "math",
      role: "Mathematician • 1777–1855",
      discovery: "Modular arithmetic, Normal distribution, Gauss's Law & Fundamental Theorem of Algebra",
      quote: "Mathematics is the queen of the sciences, and number theory is the queen of mathematics.",
    },
    {
      name: "Michael Faraday",
      category: "science",
      role: "Physicist • 1791–1867",
      discovery: "Electromagnetic Induction, Electric Motor foundations & Laws of Electrolysis",
      quote: "Nothing is too wonderful to be true, if it be consistent with the laws of nature.",
    },
    {
      name: "Marie Curie",
      category: "science",
      role: "Physicist & Chemist • 1867–1934",
      discovery: "Theory of Radioactivity & discovery of Polonium and Radium (2 Nobel Prizes)",
      quote: "Nothing in life is to be feared, it is only to be understood.",
    },
    {
      name: "Albert Einstein",
      category: "science",
      role: "Physicist • 1879–1955",
      discovery: "Special & General Relativity, Photoelectric Effect & Mass–Energy Equivalence (E = mc²)",
      quote: "Pure mathematics is, in its way, the poetry of logical ideas.",
    },
    {
      name: "Srinivasa Ramanujan",
      category: "math",
      role: "Mathematician • 1887–1920",
      discovery: "Infinite series for π, Partition functions, Mock Theta functions & 1729",
      quote: "An equation for me has no meaning unless it expresses a thought of God.",
    },
    {
      name: "C. V. Raman",
      category: "science",
      role: "Physicist • 1888–1970",
      discovery: "Raman Effect — inelastic scattering of light (1930 Nobel Prize in Physics)",
      quote: "Ask the right questions, and nature will open the doors to her secrets.",
    },
    {
      name: "Emmy Noether",
      category: "math",
      role: "Mathematician • 1882–1935",
      discovery: "Noether's Theorem (symmetry ↔ conservation laws) & modern Abstract Algebra",
      quote: "My methods are really methods of working and thinking; they have crept in everywhere.",
    },
    {
      name: "Ada Lovelace",
      category: "math",
      role: "Mathematician • 1815–1852",
      discovery: "First published computer algorithm for Charles Babbage's Analytical Engine",
      quote: "The Analytical Engine weaves algebraic patterns just as the Jacquard loom weaves flowers.",
    },
  ];

  let slideshowPaused = false;
  let activeDiscoveryFilter = "all";

  function syncSlideshowState() {
    if (!discoveryTrack) return;
    const isPaused = motionPaused || slideshowPaused;
    discoveryTrack.classList.toggle("paused", isPaused);
    if (slideshowToggleBtn) {
      slideshowToggleBtn.textContent = slideshowPaused ? "▶ Play" : "⏸ Pause";
    }
  }

  function renderDiscoverySlideshow() {
    if (!discoveryTrack) return;
    const items = DISCOVERY_QUOTES.filter((item) =>
      activeDiscoveryFilter === "all" ? true : item.category === activeDiscoveryFilter
    );
    const loopItems = [...items, ...items];
    discoveryTrack.innerHTML = "";

    loopItems.forEach((item) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "discovery-card";
      card.title = `Click to ask about ${item.name}`;

      const top = document.createElement("div");
      top.className = "discovery-card-top";
      const person = document.createElement("span");
      person.className = "discovery-person";
      person.textContent = item.name;
      const role = document.createElement("span");
      role.className = "discovery-role";
      role.textContent = item.role;
      top.append(person, role);

      const inv = document.createElement("div");
      inv.className = "discovery-invention";
      const invLabel = document.createElement("strong");
      invLabel.textContent = "Discovered / Invented: ";
      inv.append(invLabel, document.createTextNode(item.discovery));

      const quote = document.createElement("p");
      quote.className = "discovery-quote";
      quote.textContent = `“${item.quote}”`;

      const hint = document.createElement("div");
      hint.className = "discovery-card-hint";
      const leftHint = document.createElement("span");
      leftHint.textContent = item.category === "math" ? "Mathematics" : "Physics & Science";
      const rightHint = document.createElement("span");
      rightHint.textContent = "Click to ask in Tutor →";
      hint.append(leftHint, rightHint);

      card.append(top, inv, quote, hint);
      card.addEventListener("click", () => {
        if (!heroQuestionEl) return;
        heroQuestionEl.value = `Explain ${item.name}'s discovery (${item.discovery}) in simple steps.`;
        heroQuestionEl.focus();
      });
      discoveryTrack.appendChild(card);
    });

    // Keep uniform glide speed across All / Maths / Science filters
    discoveryTrack.style.setProperty("--slide-duration", `${Math.max(28, items.length * 5.6)}s`);
    discoveryTrack.style.animation = "none";
    void discoveryTrack.offsetWidth;
    discoveryTrack.style.animation = "";
    syncSlideshowState();
  }

  if (slideshowToggleBtn) {
    slideshowToggleBtn.addEventListener("click", () => {
      slideshowPaused = !slideshowPaused;
      syncSlideshowState();
    });
  }

  filterButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      activeDiscoveryFilter = btn.dataset.filter || "all";
      filterButtons.forEach((b) => b.classList.toggle("active", b === btn));
      renderDiscoverySlideshow();
    });
  });

  renderDiscoverySlideshow();
})();
