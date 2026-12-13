(() => {
  const CLIENT_STORAGE_KEY = "ncert_rag_client_id";
  let clientId = localStorage.getItem(CLIENT_STORAGE_KEY);
  if (!clientId) {
    clientId = (typeof crypto !== "undefined" && crypto.randomUUID)
      ? crypto.randomUUID()
      : `cli_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
    localStorage.setItem(CLIENT_STORAGE_KEY, clientId);
  }
  const origFetch = window.fetch.bind(window);
  window.fetch = (input, init = {}) => {
    const url = typeof input === "string" ? input : input?.url || "";
    if (url.startsWith("/api/")) {
      const headers = new Headers(init.headers || {});
      if (!headers.has("X-Client-Id")) headers.set("X-Client-Id", clientId);
      return origFetch(input, { ...init, headers });
    }
    return origFetch(input, init);
  };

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
  if (motionPaused && heroMotionBtn) heroMotionBtn.textContent = "Resume Animation";

  if (scrollDownBtn) {
    scrollDownBtn.addEventListener("click", () => {
      ragPage.scrollIntoView({ behavior: "smooth" });
    });
  }
  if (scrollUpBtn) {
    scrollUpBtn.addEventListener("click", () => {
      heroPage.scrollIntoView({ behavior: "smooth" });
    });
  }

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
      "LCM(a, b) × HCF(a, b) = a × b",
      "a = bq + r  (0 ≤ r < b)",
      "CI = P(1 + R/100)ⁿ − P",
      "Sₙ = n/2 [2a + (n − 1)d]",
    ],
    cardFactors: [
      "x = (−b ± √(b² − 4ac)) / 2a",
      "x² − y² = (x − y)(x + y)",
      "a³ + b³ = (a + b)(a² − ab + b²)",
      "(a + b + c)² = a² + b² + c² + 2(ab+bc+ca)",
      "60 = 2² × 3 × 5  •  3x − 7 = 11 ⇒ x = 6",
    ],
    cardIntegration: [
      "∫ xⁿ dx = xⁿ⁺¹ / (n + 1) + C",
      "d/dx (sin x) = cos x  •  ∫ cos x dx = sin x + C",
      "∫ (1/x) dx = ln|x| + C",
      "d/dx (u·v) = u·v' + v·u'",
      "lim(x→0) (sin x / x) = 1",
    ],
    cardPnC: [
      "ⁿCᵣ = n! / (r!(n − r)!)",
      "ⁿPᵣ = n! / (n − r)!  •  ⁵P₂ = 20",
      "(a + b)ⁿ = Σ ⁿCᵣ aⁿ⁻ʳ bʳ",
      "ⁿCᵣ + ⁿCᵣ₋₁ = ⁿ⁺¹Cᵣ",
      "Mean x̄ = Σ(fᵢxᵢ) / Σfᵢ",
    ],
    cardSquares: [
      "logₐ(xy) = logₐx + logₐy",
      "aᵐ × aⁿ = aᵐ⁺ⁿ  •  (aᵐ)ⁿ = aᵐⁿ",
      "12² = 144  •  5³ = 125  •  √169 = 13",
      "e^(iπ) + 1 = 0  (Euler Identity)",
      "|z| = √(x² + y²)  (Complex Modulus)",
    ],
    cardHappy: [
      "19 → 1²+9²=82 → 68 → 100 → 1 ✓",
      "Fₙ = Fₙ₋₁ + Fₙ₋₂  (Fibonacci)",
      "S∞ = a / (1 − r)  (|r| < 1)",
      "aₙ = a + (n − 1)d  (AP Term)",
      "aₙ = a·rⁿ⁻¹  (GP Term)",
    ],
    cardTrig: [
      "sin²θ + cos²θ = 1",
      "1 + tan²θ = sec²θ  •  1 + cot²θ = cosec²θ",
      "sin 2θ = 2 sin θ cos θ",
      "cos(A ± B) = cos A cos B ∓ sin A sin B",
      "a / sin A = b / sin B = c / sin C",
    ],
    cardGeometry: [
      "d = √((x₂ − x₁)² + (y₂ − y₁)²)",
      "Heron Area = √(s(s−a)(s−b)(s−c))",
      "Sphere Vol = ⁴⁄₃ πr³  •  SA = 4πr²",
      "Cone Vol = ⅓ πr²h  •  CSA = πrl",
      "Circle: (x − h)² + (y − k)² = r²",
    ],
    cardProbPhysics: [
      "P(Eᵢ|A) = P(Eᵢ)P(A|Eᵢ) / Σ P(Eⱼ)P(A|Eⱼ)",
      "det [[a,b],[c,d]] = ad − bc",
      "a⃗ · b⃗ = |a⃗||b⃗| cos θ",
      "F = G m₁m₂ / r²  •  E = mc²",
      "v = u + at  •  V = I × R",
    ],
  };

  Object.keys(cardData).forEach((id) => {
    const card = document.getElementById(id);
    if (!card) return;
    card.title = "Click to ask about this formula";
    card.addEventListener("click", () => {
      const exprText = card.querySelector(".card-expr")?.textContent?.trim();
      const input = document.getElementById("heroQuestionInput");
      if (input && exprText) {
        input.value = `Explain the formula "${exprText}" with a simple example.`;
        input.focus();
      }
    });
  });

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
    "sin²θ+cos²θ=1", "E=mc²", "d/dx(sin x)=cos x", "∫x dx", "ⁿCᵣ", "ⁿPᵣ",
    "e^(iπ)+1=0", "V=⁴⁄₃πr³", "φ≈1.618", "√144=12", "log(ab)", "det=ad−bc",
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
    if (typeof syncBgDiscoveryState === "function") syncBgDiscoveryState();
  });

  // ==================== PAGE 2: TOPBAR LIVE TICKER & DIGIT STRIP ====================
  const tickerEl = document.getElementById("liveTicker");
  const digitStrip = Array.from(document.querySelectorAll("#digitStrip span"));

  const TICKER_POOL = [
    "Bayes: P(A|B) = P(B|A)P(A)/P(B)",
    "Quadratic: x = (−b ± √(b²−4ac)) / 2a",
    "Trig: sin²θ + cos²θ = 1 • sin 2θ = 2sinθcosθ",
    "Calculus: ∫ xⁿ dx = xⁿ⁺¹/(n+1) + C",
    "Binomial: (a+b)ⁿ = Σ ⁿCᵣ aⁿ⁻ʳ bʳ",
    "Mensuration: Sphere V = ⁴⁄₃ πr³ • Cone V = ⅓ πr²h",
    "Vectors & Physics: a⃗·b⃗ = |a⃗||b⃗|cosθ • E = mc²",
    "Euler: e^(iπ) + 1 = 0 • det = ad − bc",
  ];

  function updateTicker() {
    const picked = [];
    for (let i = 0; i < 2; i++) {
      const txt = TICKER_POOL[(cardStep + i) % TICKER_POOL.length];
      picked.push(`<span class="ticker-pill">${txt}</span>`);
    }
    if (tickerEl) tickerEl.innerHTML = picked.join("");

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
    const cleanCandidate = (raw) => {
      if (!raw) return null;
      let expr = String(raw).replace(/\$/g, "").trim();
      expr = expr.replace(/^\\+/, "").replace(/\s+/g, " ").trim();
      if (!expr || !/x/i.test(expr) || /[\\{}]/.test(expr)) return null;
      return compileMathExpr(expr) ? expr : null;
    };
    const m = text.match(/(?:y|f\s*\(\s*x\s*\))\s*=\s*([^\n,;.$]{2,40})/i);
    const direct = cleanCandidate(m && m[1]);
    if (direct) return direct;

    const lower = text.toLowerCase();
    if (/\b(?:plot|sketch)\s+(?:the\s+)?(?:graph\s+of\s+)?(?:parabola|quadratic|curve)\b/.test(lower)) {
      const expr = text.match(/([0-9]*\s*\*?\s*x\s*\^\s*2[^\n,;.?$]{0,20})/i);
      const cand = cleanCandidate(expr && expr[1]);
      return cand || "x^2 - 4";
    }
    if (/\bsin\s*\(\s*x\s*\)/i.test(lower)) return "sin(x)";
    if (/\bcos\s*\(\s*x\s*\)/i.test(lower)) return "cos(x)";
    return null;
  }

  function compileMathExpr(rawExpr) {
    let s = String(rawExpr || "").replace(/\s+/g, "").toLowerCase();
    if (!s) return null;
    s = s.replace(/(\d)([a-z(])/g, "$1*$2");
    s = s.replace(/([a-z)])(\()/g, (m, prev, paren, offset, full) => {
      const before = full.slice(Math.max(0, offset - 3), offset + 1);
      if (/(sin|cos|tan|sqrt|abs|log|exp)$/.test(before)) return m;
      return `${prev}*${paren}`;
    });
    s = s.replace(/\^/g, "**");
    if (!/^[0-9a-z+\-*/().,]+$/.test(s)) return null;
    const allowed = new Set(["x", "a", "b", "c", "sin", "cos", "tan", "sqrt", "abs", "log", "exp", "pi", "e"]);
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
      const fn = new Function("x", "a", "b", "c", `return (${jsExpr});`);
      fn(1, 1, 0, 0);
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
        <button type="button" class="open-pdf-btn plot-lab-btn">Open in Graph Lab ↗</button>
      </div>
      <canvas class="plot-canvas"></canvas>
    `;
    const input = box.querySelector(".plot-expr-input");
    const btn = box.querySelector(".plot-redraw-btn");
    const labBtn = box.querySelector(".plot-lab-btn");
    const canvas = box.querySelector(".plot-canvas");
    const render = () => drawPlot(canvas, input.value);
    btn.addEventListener("click", render);
    labBtn.addEventListener("click", () => {
      if (typeof openGraphLabWith === "function") openGraphLabWith(input.value);
    });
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
  const languageSelect = document.getElementById("languageSelect");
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
    const mathSpans = [];
    let safe = line.replace(/(\\\([\s\S]*?\\\)|\$[^$\n]+?\$)/g, (match) => {
      const idx = mathSpans.length;
      mathSpans.push(match);
      return `@@INLINEMATH_${idx}@@`;
    });
    safe = safe
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[\s(])\*([^*\n]+?)\*(?=$|[\s.,;:!?)]|<)/g, "$1<em>$2</em>");
    return safe.replace(/@@INLINEMATH_(\d+)@@/g, (_, idx) => mathSpans[Number(idx)] || "");
  }

  function formatAnswerHtml(raw) {
    let text = String(raw || "").replace(/\r\n/g, "\n");
    // Repair mismatched display-math delimiters emitted by free LLMs (e.g. $$...\] or \[...$$)
    text = text
      .replace(/\$\$([\s\S]*?)\\\]/g, (_, inner) => `$$${inner}$$`)
      .replace(/\\\[([\s\S]*?)\$\$/g, (_, inner) => `$$${inner}$$`)
      .replace(/\\\[([\s\S]*?)\\\]/g, (_, inner) => `$$${inner}$$`);

    const mathBlocks = [];
    text = text.replace(/\$\$([\s\S]*?)\$\$/g, (_, inner) => {
      const idx = mathBlocks.length;
      mathBlocks.push(inner.trim());
      return `\n@@MATHBLOCK_${idx}@@\n`;
    });

    const escaped = escapeHtml(text);
    const lines = escaped.split(/\n/);
    const out = [];
    let listTag = "";

    const closeList = () => {
      if (listTag) {
        out.push(`</${listTag}>`);
        listTag = "";
      }
    };

    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed) {
        closeList();
        continue;
      }
      const blockMatch = trimmed.match(/^@@MATHBLOCK_(\d+)@@$/);
      if (blockMatch) {
        closeList();
        const mathRaw = mathBlocks[Number(blockMatch[1])] || "";
        out.push(`<div class="math-block">$$${escapeHtml(mathRaw)}$$</div>`);
        continue;
      }
      if (/^#{1,4}\s+/.test(trimmed)) {
        closeList();
        out.push(`<h3>${formatInline(trimmed.replace(/^#{1,4}\s+/, ""))}</h3>`);
      } else if (/^[-*]\s+/.test(trimmed)) {
        if (listTag !== "ul") { closeList(); out.push("<ul>"); listTag = "ul"; }
        out.push(`<li>${formatInline(trimmed.replace(/^[-*]\s+/, ""))}</li>`);
      } else if (/^\d+\.\s+/.test(trimmed)) {
        if (listTag !== "ol") { closeList(); out.push("<ol>"); listTag = "ol"; }
        out.push(`<li>${formatInline(trimmed.replace(/^\d+\.\s+/, ""))}</li>`);
      } else {
        closeList();
        const withBlocks = trimmed.replace(/@@MATHBLOCK_(\d+)@@/g, (_, idx) => {
          const mathRaw = mathBlocks[Number(idx)] || "";
          return `<span class="math-block-inline">$$${escapeHtml(mathRaw)}$$</span>`;
        });
        out.push(`<p>${formatInline(withBlocks)}</p>`);
      }
    }
    closeList();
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
        if (data.tier && typeof applyTierState === "function") applyTierState(data.tier);
        if (data.default_model) {
          const exists = Array.from(modelSelect.options).some((o) => o.value === data.default_model);
          if (!exists) modelSelect.add(new Option(data.default_model, data.default_model));
          modelSelect.value = data.default_model;
        }
      } else {
        statusPill.classList.add("error");
        statusPill.classList.remove("ready");
        if (data.tier && typeof applyTierState === "function") applyTierState(data.tier);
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

  function buildSittingCatSvg(mode = "idle") {
    const svgClass =
      mode === "yawning"
        ? "cat-sitting-svg cat-yawn-svg"
        : mode === "awake"
          ? "cat-sitting-svg cat-awake-svg"
          : "cat-sitting-svg cat-welcome-svg";

    const eyesAndMouth =
      mode === "yawning"
        ? `
          <path d="M27.5 25.2 Q30.5 22.8 33.5 25.2" fill="none" stroke="#ffd700" stroke-width="2" stroke-linecap="round"/>
          <path d="M37 25.8 Q40.5 23.2 44 25.8" fill="none" stroke="#ffd700" stroke-width="2" stroke-linecap="round"/>
          <g class="cat-yawn-mouth">
            <ellipse cx="30.5" cy="33.5" rx="3.4" ry="4.4" fill="#7f1d1d" stroke="#fca5a5" stroke-width="1"/>
            <ellipse cx="30.5" cy="35.3" rx="2.1" ry="1.8" fill="#f43f5e"/>
          </g>
        `
        : mode === "awake"
          ? `
            <g class="cat-eye-blink">
              <ellipse cx="30.5" cy="25.5" rx="3.2" ry="3.7" fill="#ffd700"/>
              <ellipse cx="40.5" cy="26" rx="3.5" ry="3.9" fill="#ffd700"/>
              <ellipse cx="30.2" cy="25.5" rx="1.9" ry="2.6" fill="#09090b"/>
              <ellipse cx="40.2" cy="26" rx="2.1" ry="2.7" fill="#09090b"/>
              <circle cx="29.4" cy="24.2" r="1.05" fill="#ffffff"/>
              <circle cx="39.3" cy="24.6" r="1.15" fill="#ffffff"/>
            </g>
            <path d="M27.5 32.8 Q29.5 34.4 31.2 32.8 Q33 34.4 34.8 32.8" fill="none" stroke="#e4e4e7" stroke-width="1.2" stroke-linecap="round"/>
          `
          : `
            <g class="cat-eye-blink">
              <ellipse cx="30.5" cy="25.6" rx="2.7" ry="2.9" fill="#f59e0b"/>
              <ellipse cx="40.2" cy="26.1" rx="2.9" ry="3.1" fill="#ffd700"/>
              <ellipse class="cat-pupil-glance" cx="30.2" cy="25.6" rx="1.1" ry="2.2" fill="#09090b"/>
              <ellipse class="cat-pupil-glance" cx="39.9" cy="26.1" rx="1.2" ry="2.3" fill="#09090b"/>
              <circle cx="29.5" cy="24.5" r="0.85" fill="#ffffff"/>
              <circle cx="39.1" cy="24.9" r="0.95" fill="#ffffff"/>
            </g>
            <path d="M28.2 33 Q30 34.2 31.6 33 Q33.2 34.2 34.8 33" fill="none" stroke="#d4d4d8" stroke-width="1.15" stroke-linecap="round"/>
          `;

    const zzzMarkup =
      mode === "yawning"
        ? `
          <text class="cat-zzz" x="58" y="16" font-size="11">z</text>
          <text class="cat-zzz cat-zzz-2" x="67" y="9" font-size="13">Z</text>
        `
        : "";

    return `
      <svg class="${svgClass}" viewBox="0 0 130 98" aria-hidden="true">
        <ellipse class="cat-shadow" cx="61" cy="88.5" rx="35" ry="4.8" fill="rgba(0,0,0,0.52)"/>
        <g class="cat-tail">
          <path d="M 74 79 C 95 82, 115 70, 114 48 C 113 33, 102 27, 97 32 C 93 36, 98 43, 100 50 C 102 65, 89 72, 72 72 Z"
                fill="#141418" stroke="#ef4444" stroke-width="1.45" stroke-linejoin="round"/>
          <path d="M 83 75 C 97 73, 107 62, 106 47" fill="none" stroke="rgba(255,215,0,0.22)" stroke-width="1.1" stroke-linecap="round"/>
        </g>
        <g class="cat-body">
          <path d="M 46 35 C 58 38, 74 47, 78 63 C 80 73, 76 81, 69 85 L 55 85 C 52 82, 52 76, 53 72 C 46 72, 37 71, 33 65 C 28 56, 30 44, 34 37 Z"
                fill="#17171d" stroke="#ef4444" stroke-width="1.5" stroke-linejoin="round"/>
          <path d="M 35 42 C 32 50, 33 60, 39 66" fill="none" stroke="#2e2e38" stroke-width="2.2" stroke-linecap="round"/>
          <path d="M 63 55 C 73 61, 73 76, 60 82" fill="none" stroke="rgba(239,68,68,0.48)" stroke-width="1.35" stroke-linecap="round"/>
          <ellipse cx="64" cy="83.8" rx="6.5" ry="3.2" fill="#17171d" stroke="#ef4444" stroke-width="1.35"/>
          <path d="M 34 38.5 Q 41 43 48 37.8" fill="none" stroke="#dc2626" stroke-width="2.8" stroke-linecap="round"/>
          <circle cx="38" cy="42.5" r="2.3" fill="#ffd700"/>
        </g>
        <g class="cat-paw-far">
          <path d="M 35 55 C 33 65, 32 76, 31 83 C 31 86.2, 37.5 86.2, 39 83 L 40.5 60"
                fill="#121217" stroke="#ef4444" stroke-width="1.4" stroke-linejoin="round"/>
        </g>
        <g class="cat-paw-near">
          <path d="M 42 54 C 42 65, 42 76, 41 84 C 41 87.2, 48.5 87.2, 50 84 C 50 81.2, 48 79, 47.2 76 L 47.5 56"
                fill="#1a1a22" stroke="#ef4444" stroke-width="1.45" stroke-linejoin="round"/>
          <line x1="43.5" y1="86" x2="43.8" y2="83.6" stroke="#ef4444" stroke-width="1" stroke-linecap="round"/>
          <line x1="46.4" y1="86" x2="46.6" y2="83.6" stroke="#ef4444" stroke-width="1" stroke-linecap="round"/>
        </g>
        <g class="cat-head">
          <g class="cat-ear-far">
            <path d="M 31.5 21 L 27 5.5 L 39.5 14.5 Z" fill="#17171d" stroke="#ef4444" stroke-width="1.45" stroke-linejoin="round"/>
            <path d="M 32.5 18.5 L 29.5 9 L 37 14.5 Z" fill="#991b1b"/>
          </g>
          <path d="M 31 21 C 35 14.5, 47.5 14.5, 52 21.5 C 55.2 27.5, 53 35.5, 46 38.2 C 40.5 40.2, 33.8 39.2, 29.5 35.5 C 25.5 33.5, 24.8 29.2, 26.8 26.2 C 28 24.4, 29.6 22.8, 31 21 Z"
                fill="#1a1a22" stroke="#ef4444" stroke-width="1.5" stroke-linejoin="round"/>
          <g class="cat-ear-near">
            <path d="M 41.5 15.5 L 49.5 3.5 L 52 20.5 Z" fill="#17171d" stroke="#ef4444" stroke-width="1.45" stroke-linejoin="round"/>
            <path d="M 43.8 16 L 48.8 7 L 50.2 18.8 Z" fill="#991b1b"/>
          </g>
          ${eyesAndMouth}
          <polygon points="26.8,29.5 29.8,29.5 28.2,31.6" fill="#f87171"/>
          <path d="M 27.5 31 Q 17 29 12.5 31" fill="none" stroke="#a1a1aa" stroke-width="0.95" stroke-linecap="round"/>
          <path d="M 27.5 32.5 Q 17 33.2 13.5 35.4" fill="none" stroke="#a1a1aa" stroke-width="0.95" stroke-linecap="round"/>
          <path d="M 35 32 Q 44.5 32.8 50.5 35" fill="none" stroke="#a1a1aa" stroke-width="0.95" stroke-linecap="round"/>
          <path d="M 35 33.8 Q 44 35.2 49.5 38" fill="none" stroke="#a1a1aa" stroke-width="0.95" stroke-linecap="round"/>
        </g>
        ${zzzMarkup}
      </svg>
    `;
  }

  function mountWelcomeCat(mountEl) {
    if (!mountEl) return;
    mountEl.innerHTML = buildSittingCatSvg("idle");
    const svg = mountEl.querySelector(".cat-welcome-svg");
    if (!svg) return;
    mountEl.addEventListener("click", () => {
      svg.classList.remove("cat-petted");
      void svg.offsetWidth;
      svg.classList.add("cat-petted");
    });
  }

  mountWelcomeCat(document.getElementById("welcomeCatMount"));

  const YAWNING_CAT_SVG = buildSittingCatSvg("yawning");
  const BIG_EYES_CAT_SVG = buildSittingCatSvg("awake");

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
    let currentText = text;
    const div = document.createElement("div");
    div.className = "msg user";

    const head = document.createElement("div");
    head.className = "user-msg-head";
    const meta = document.createElement("span");
    meta.className = "user-msg-meta";
    meta.textContent = classLabel;

    const actions = document.createElement("div");
    actions.className = "user-msg-actions";

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "user-action-pill";
    copyBtn.title = "Copy this query to clipboard";
    copyBtn.textContent = "📋 Copy";
    copyBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(currentText);
        copyBtn.textContent = "✓ Copied";
      } catch (_) {
        questionInput.value = currentText;
        questionInput.select();
        copyBtn.textContent = "In Box ✓";
      }
      setTimeout(() => { copyBtn.textContent = "📋 Copy"; }, 1600);
    });

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "user-action-pill";
    editBtn.title = "Edit and re-run this query";
    editBtn.textContent = "✏️ Edit";

    const researchBtn = document.createElement("button");
    researchBtn.type = "button";
    researchBtn.className = "user-action-pill";
    researchBtn.title = "Run deep multi-chapter NCERT research on this query";
    researchBtn.textContent = "🔎 Research";
    researchBtn.addEventListener("click", () => {
      submitQuestion(currentText, { tutorMode: "research", topK: 10, useCache: false });
    });

    actions.append(copyBtn, editBtn, researchBtn);
    head.append(meta, actions);

    const body = document.createElement("div");
    body.textContent = currentText;
    div.append(head, body);

    editBtn.addEventListener("click", () => {
      if (div.querySelector(".user-edit-wrap")) return;
      body.classList.add("hidden");
      const wrap = document.createElement("div");
      wrap.className = "user-edit-wrap";

      const editor = document.createElement("textarea");
      editor.className = "user-edit-input";
      editor.rows = 2;
      editor.value = currentText;

      const btnRow = document.createElement("div");
      btnRow.className = "user-edit-btns";

      const cancelBtn = document.createElement("button");
      cancelBtn.type = "button";
      cancelBtn.className = "user-action-pill";
      cancelBtn.textContent = "Cancel";

      const saveBtn = document.createElement("button");
      saveBtn.type = "button";
      saveBtn.className = "user-action-pill";
      saveBtn.style.borderColor = "#ffd700";
      saveBtn.textContent = "Save & Solve →";

      const closeEditor = () => {
        wrap.remove();
        body.classList.remove("hidden");
      };

      const submitEdit = () => {
        const updated = editor.value.trim();
        if (!updated) return;
        const prevText = currentText;
        currentText = updated;
        body.textContent = updated;
        closeEditor();
        // Remove all messages after this edited turn in DOM and trim chatHistory/studySession cleanly
        while (div.nextElementSibling) {
          div.nextElementSibling.remove();
        }
        for (let i = chatHistory.length - 1; i >= 0; i--) {
          if (chatHistory[i].role === "user" && chatHistory[i].content === prevText) {
            chatHistory.splice(i);
            break;
          }
        }
        for (let i = studySession.length - 1; i >= 0; i--) {
          if (studySession[i].question === prevText) {
            studySession.splice(i);
            break;
          }
        }
        submitQuestion(updated, { skipAppendUser: true });
      };

      cancelBtn.addEventListener("click", closeEditor);
      saveBtn.addEventListener("click", submitEdit);
      editor.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
          e.preventDefault();
          submitEdit();
        } else if (e.key === "Escape") {
          e.preventDefault();
          closeEditor();
        }
      });

      btnRow.append(cancelBtn, saveBtn);
      wrap.append(editor, btnRow);
      div.appendChild(wrap);
      editor.focus();
      editor.setSelectionRange(editor.value.length, editor.value.length);
    });

    chatFeed.appendChild(div);
    chatFeed.scrollTop = chatFeed.scrollHeight;
  }

  async function submitQuestion(questionText, overrides = {}) {
    const subj = subjectSelect.value || "mathematics";
    const classVal = classSelect.value ? Number(classSelect.value) : null;
    const tutorMode = overrides.tutorMode || tutorModeSelect.value;
    const topK = overrides.topK || (tutorMode === "research" ? 10 : 6);
    const useCache = overrides.useCache !== undefined ? Boolean(overrides.useCache) : tutorMode !== "research";

    if (tutorMode === "quiz") {
      await runInteractiveQuiz(questionText, 5);
      return;
    }

    const classLabel = `${subj.toUpperCase()} • ${classVal ? `Class ${classVal}` : "All Classes"} • ${tutorMode === "research" ? "Deep Research" : tutorMode}`;
    if (!overrides.skipAppendUser) {
      appendUserMessage(questionText, classLabel);
    }

    sendBtn.disabled = true;
    sendBtn.querySelector("span").textContent = tutorMode === "research" ? "Researching..." : "Solving...";

    const msgEl = document.createElement("div");
    msgEl.className = "msg assistant";
    msgEl.innerHTML = `
      <div class="msg-meta">
        <span class="meta-label">${escapeHtml(subj.toUpperCase())} • ${escapeHtml(classVal ? `Class ${classVal}` : "Classes 1–12")} • ${tutorMode === "research" ? "Deep Researching..." : "Streaming..."}</span>
        <div class="msg-meta-actions">
          <button type="button" class="speak-btn research-answer-btn hidden">🔎 Research Deeper</button>
          <button type="button" class="speak-btn hidden" data-role="speak">🔊 Read Aloud</button>
          <button type="button" class="speak-btn share-answer-btn hidden">📤 Share</button>
          <span class="cat-slot"></span>
        </div>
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
    const speakBtn = msgEl.querySelector('.speak-btn[data-role="speak"]');
    const researchAnsBtn = msgEl.querySelector(".research-answer-btn");
    const shareAnswerBtn = msgEl.querySelector(".share-answer-btn");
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
          top_k: topK,
          model: modelSelect.value,
          include_answers: includeAnswersEl.checked,
          tutor_mode: tutorMode,
          language: languageSelect ? languageSelect.value : "english",
          use_cache: useCache,
          history: chatHistory.slice(-6),
        }),
      });

      if (!res.ok || !res.body) {
        let errDetail = `HTTP ${res.status}`;
        try {
          const errJson = await res.json();
          if (errJson.detail) errDetail = errJson.detail;
        } catch (_) {}
        if ((res.status === 403 || res.status === 429) && typeof openTierModal === "function") {
          openTierModal(errDetail);
        }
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

      if (fullAnswer.trim() && speakBtn && "speechSynthesis" in window) {
        speakBtn.classList.remove("hidden");
        speakBtn.addEventListener("click", () => toggleReadAloud(speakBtn, fullAnswer));
      }
      if (fullAnswer.trim() && researchAnsBtn && tutorMode !== "research") {
        researchAnsBtn.classList.remove("hidden");
        researchAnsBtn.addEventListener("click", () => {
          submitQuestion(questionText, { tutorMode: "research", topK: 10, useCache: false });
        });
      }
      if (fullAnswer.trim() && shareAnswerBtn) {
        shareAnswerBtn.classList.remove("hidden");
        shareAnswerBtn.addEventListener("click", () => {
          const cleanExcerpt = fullAnswer.replace(/[#*`]/g, "").slice(0, 220).trim();
          openShareModal(`NCERT Q: ${questionText}\n\nAnswer: ${cleanExcerpt}...`);
        });
      }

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
      if (typeof refreshTierStatus === "function") refreshTierStatus();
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
    stopReadAloud();
    chatHistory = [];
    studySession = [];
    chatFeed.innerHTML = `
      <div class="welcome-card">
        <div class="welcome-copy">
          <h3>Ask any NCERT question (Mathematics, Science &amp; Custom Notes)</h3>
          <p>Chat &amp; follow-up memory cleared.</p>
        </div>
        <div class="welcome-cat-wrap" id="welcomeCatMount" title="Click to pet the NCERT Study Cat"></div>
      </div>
    `;
    mountWelcomeCat(chatFeed.querySelector("#welcomeCatMount"));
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
    if (!files || !files.length) {
      uploadStatus.textContent = "Select .pdf, .txt, or .md files first (or enter a folder path below).";
      return;
    }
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

  // ==================== #7 VOICE INPUT & READ-ALOUD TUTOR ====================
  const voiceMicBtn = document.getElementById("voiceMicBtn");
  let activeSpeechBtn = null;
  let activeRecognition = null;

  function stopReadAloud() {
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    if (activeSpeechBtn) {
      activeSpeechBtn.classList.remove("speaking");
      activeSpeechBtn.textContent = "🔊 Read Aloud";
      activeSpeechBtn = null;
    }
  }

  function cleanTextForSpeech(raw) {
    return String(raw || "")
      .replace(/\$\$([\s\S]*?)\$\$/g, " equation $1 ")
      .replace(/\$([^$]+)\$/g, " $1 ")
      .replace(/```[\s\S]*?```/g, " ")
      .replace(/[#*`>_~]/g, " ")
      .replace(/\\frac\{([^}]+)\}\{([^}]+)\}/g, "$1 divided by $2")
      .replace(/\\sqrt\{([^}]+)\}/g, "square root of $1")
      .replace(/\\(times|cdot)/g, " times ")
      .replace(/\\div/g, " divided by ")
      .replace(/\^2\b/g, " squared ")
      .replace(/\^3\b/g, " cubed ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function toggleReadAloud(btn, rawText) {
    if (!("speechSynthesis" in window)) return;
    if (activeSpeechBtn === btn && window.speechSynthesis.speaking) {
      stopReadAloud();
      return;
    }
    stopReadAloud();
    const utter = new SpeechSynthesisUtterance(cleanTextForSpeech(rawText));
    utter.lang = languageSelect && languageSelect.value === "hindi" ? "hi-IN" : "en-IN";
    utter.rate = 1.0;
    utter.pitch = 1.0;
    activeSpeechBtn = btn;
    btn.classList.add("speaking");
    btn.textContent = "⏹ Stop";
    utter.onend = stopReadAloud;
    utter.onerror = stopReadAloud;
    window.speechSynthesis.speak(utter);
  }

  if (voiceMicBtn) {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      voiceMicBtn.title = "Voice recognition unavailable in this browser (try Chrome or Edge)";
    }
    voiceMicBtn.addEventListener("click", () => {
      if (!SpeechRec) {
        questionInput.placeholder = "Voice input requires Chrome or Edge Web Speech API.";
        return;
      }
      if (activeRecognition) {
        activeRecognition.stop();
        return;
      }
      const rec = new SpeechRec();
      rec.lang = languageSelect && languageSelect.value === "hindi" ? "hi-IN" : "en-IN";
      rec.interimResults = true;
      rec.continuous = false;
      const baseText = questionInput.value.trim();

      rec.onstart = () => {
        activeRecognition = rec;
        voiceMicBtn.classList.add("listening");
        voiceMicBtn.setAttribute("aria-pressed", "true");
        voiceMicBtn.title = "Listening... click to stop";
      };
      rec.onresult = (event) => {
        const transcript = Array.from(event.results)
          .map((r) => r[0].transcript)
          .join(" ")
          .trim();
        questionInput.value = baseText ? `${baseText} ${transcript}` : transcript;
      };
      rec.onerror = () => {
        voiceMicBtn.classList.remove("listening");
        voiceMicBtn.setAttribute("aria-pressed", "false");
        voiceMicBtn.title = "Speak question";
        activeRecognition = null;
      };
      rec.onend = () => {
        voiceMicBtn.classList.remove("listening");
        voiceMicBtn.setAttribute("aria-pressed", "false");
        voiceMicBtn.title = "Speak question";
        activeRecognition = null;
        questionInput.focus();
      };
      rec.start();
    });
  }

  // ==================== #3 UNIFIED + ATTACH (PHOTO OCR OR PDF UPLOAD) ====================
  const composerPlusBtn = document.getElementById("composerPlusBtn");
  const composerAttachInput = document.getElementById("composerAttachInput");
  const imagePreviewBar = document.getElementById("imagePreviewBar");
  const imagePreviewThumb = document.getElementById("imagePreviewThumb");
  const attachDocBadge = document.getElementById("attachDocBadge");
  const imagePreviewName = document.getElementById("imagePreviewName");
  const imageOcrStatus = document.getElementById("imageOcrStatus");
  const clearImageBtn = document.getElementById("clearImageBtn");

  function clearAttachedFile() {
    if (imagePreviewBar) imagePreviewBar.classList.add("hidden");
    if (imagePreviewThumb) {
      imagePreviewThumb.src = "";
      imagePreviewThumb.classList.remove("hidden");
    }
    if (attachDocBadge) attachDocBadge.classList.add("hidden");
    if (composerAttachInput) composerAttachInput.value = "";
  }

  async function uploadQuickPdf(file) {
    if (!file) return;
    const uploadSubjects = ["science", "physics", "chemistry", "biology", "pyqs", "notes"];
    const targetSubject = uploadSubjects.includes(subjectSelect.value) ? subjectSelect.value : "notes";
    const targetClass = classSelect.value || "10";
    if (imagePreviewBar) {
      if (imagePreviewThumb) imagePreviewThumb.classList.add("hidden");
      if (attachDocBadge) {
        attachDocBadge.textContent = (file.name.split(".").pop() || "PDF").toUpperCase().slice(0, 4);
        attachDocBadge.classList.remove("hidden");
      }
      imagePreviewName.textContent = file.name;
      imageOcrStatus.textContent = `Indexing into '${targetSubject}' (Class ${targetClass})...`;
      imagePreviewBar.classList.remove("hidden");
    }

    const fd = new FormData();
    fd.append("subject", targetSubject);
    fd.append("class_num", targetClass);
    fd.append("files", file);

    try {
      const res = await fetch("/api/upload", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) {
        imageOcrStatus.textContent = data.detail || "Upload failed.";
        return;
      }
      subjectSelect.value = data.subject;
      chatHistory = [];
      await loadHealth();
      imageOcrStatus.textContent = `✓ Indexed into '${data.subject}' (${data.total_chunks} chunks)! Ask about it below.`;
      questionInput.focus();
    } catch (_) {
      imageOcrStatus.textContent = "Network error indexing file.";
    }
  }

  async function processProblemImage(file) {
    if (!file) return;
    if (imagePreviewBar) {
      if (attachDocBadge) attachDocBadge.classList.add("hidden");
      if (imagePreviewThumb) {
        imagePreviewThumb.src = URL.createObjectURL(file);
        imagePreviewThumb.classList.remove("hidden");
      }
      imagePreviewName.textContent = file.name || "pasted_problem.png";
      imageOcrStatus.textContent = "Running RapidOCR + Vision extraction...";
      imagePreviewBar.classList.remove("hidden");
    }

    const fd = new FormData();
    fd.append("file", file, file.name || "problem.png");
    fd.append("use_vision", "true");

    try {
      const res = await fetch("/api/ocr-image", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) {
        imageOcrStatus.textContent = data.detail || "Could not extract text.";
        return;
      }
      const existing = questionInput.value.trim();
      questionInput.value = existing ? `${existing}\n${data.extracted_text}` : data.extracted_text;
      imageOcrStatus.textContent = data.vision_text
        ? "✓ Vision + OCR extracted into input! Review or click Solve →"
        : "✓ OCR extracted into input! Review or click Solve →";
      questionInput.focus();
    } catch (_) {
      imageOcrStatus.textContent = "Network error extracting image.";
    }
  }

  function handleComposerFile(file) {
    if (!file) return;
    const lower = (file.name || "").toLowerCase();
    if (file.type?.startsWith("image/") || /\.(png|jpe?g|webp|bmp)$/.test(lower)) {
      processProblemImage(file);
    } else if (/\.(pdf|txt|md)$/.test(lower)) {
      uploadQuickPdf(file);
    }
  }

  if (composerPlusBtn && composerAttachInput) {
    composerPlusBtn.addEventListener("click", () => composerAttachInput.click());
    composerAttachInput.addEventListener("change", () => {
      if (composerAttachInput.files && composerAttachInput.files[0]) {
        handleComposerFile(composerAttachInput.files[0]);
      }
    });
  }
  if (clearImageBtn) clearImageBtn.addEventListener("click", clearAttachedFile);

  questionInput.addEventListener("paste", (e) => {
    const items = e.clipboardData?.items || [];
    for (const item of items) {
      if (item.type && item.type.startsWith("image/")) {
        const blob = item.getAsFile();
        if (blob) {
          e.preventDefault();
          processProblemImage(blob);
          break;
        }
      }
    }
  });

  askForm.addEventListener("dragover", (e) => {
    e.preventDefault();
    askForm.classList.add("drag-over");
  });
  askForm.addEventListener("dragleave", () => askForm.classList.remove("drag-over"));
  askForm.addEventListener("drop", (e) => {
    e.preventDefault();
    askForm.classList.remove("drag-over");
    const file = e.dataTransfer?.files?.[0];
    if (file) handleComposerFile(file);
  });

  // ==================== #4 INTERACTIVE CLICKABLE TIMED QUIZ SIMULATOR ====================
  const startExamQuizBtn = document.getElementById("startExamQuizBtn");
  const quizSetupModal = document.getElementById("quizSetupModal");
  const closeQuizSetupModal = document.getElementById("closeQuizSetupModal");
  const quizSetupForm = document.getElementById("quizSetupForm");
  const quizTopicInput = document.getElementById("quizTopicInput");
  const quizCountSelect = document.getElementById("quizCountSelect");

  if (startExamQuizBtn && quizSetupModal) {
    startExamQuizBtn.addEventListener("click", () => quizSetupModal.classList.remove("hidden"));
    closeQuizSetupModal.addEventListener("click", () => quizSetupModal.classList.add("hidden"));
    quizSetupModal.addEventListener("click", (e) => {
      if (e.target === quizSetupModal) quizSetupModal.classList.add("hidden");
    });
    quizSetupForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const topic = quizTopicInput.value.trim();
      const count = Number(quizCountSelect.value || 5);
      if (!topic) return;
      quizSetupModal.classList.add("hidden");
      await runInteractiveQuiz(topic, count);
    });
  }

  async function runInteractiveQuiz(topic, numQuestions = 5) {
    const subj = subjectSelect.value || "mathematics";
    const classVal = classSelect.value ? Number(classSelect.value) : null;
    appendUserMessage(`Start ${numQuestions}-MCQ Timed Exam: ${topic}`, `${subj.toUpperCase()} • ${classVal ? `Class ${classVal}` : "All Classes"} • Interactive Exam`);

    sendBtn.disabled = true;
    sendBtn.querySelector("span").textContent = "Building Quiz...";

    const msgEl = document.createElement("div");
    msgEl.className = "msg assistant";
    msgEl.innerHTML = `
      <div class="msg-meta">
        <span class="meta-label">Preparing ${numQuestions}-Question Timed NCERT Exam...</span>
        <span class="cat-slot"></span>
      </div>
      <div class="cat-yawn-box">
        ${YAWNING_CAT_SVG}
        <div class="cat-yawn-text">
          <strong>*Yawn...* Generating interactive MCQs from ${escapeHtml(subj)}...</strong>
          <span>Your timer starts as soon as the questions appear!</span>
        </div>
      </div>
      <div class="quiz-mount"></div>
      <div class="sources-container"></div>
    `;
    chatFeed.appendChild(msgEl);
    chatFeed.scrollTop = chatFeed.scrollHeight;

    const metaLabel = msgEl.querySelector(".meta-label");
    const catSlot = msgEl.querySelector(".cat-slot");
    const yawnBox = msgEl.querySelector(".cat-yawn-box");
    const quizMount = msgEl.querySelector(".quiz-mount");
    const sourcesContainer = msgEl.querySelector(".sources-container");

    try {
      const res = await fetch("/api/quiz", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          topic,
          subject: subj,
          class_num: classVal,
          class_mode: modeSelect.value,
          num_questions: numQuestions,
          top_k: 6,
          model: modelSelect.value,
          include_answers: includeAnswersEl.checked,
          language: languageSelect ? languageSelect.value : "english",
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        if ((res.status === 403 || res.status === 429) && typeof openTierModal === "function") {
          openTierModal(data.detail || "Pro tier or daily quota limit reached.");
        }
        throw new Error(data.detail || `HTTP ${res.status}`);
      }

      const questions = data.questions || [];
      const sources = data.sources || [];
      yawnBox.remove();
      metaLabel.textContent = `${subj.toUpperCase()} • Interactive Exam (${questions.length} MCQs) • Model: ${data.model_used}`;
      catSlot.innerHTML = `<span class="cat-big-eyes-badge">${BIG_EYES_CAT_SVG}<span>Exam Ready!</span></span>`;
      sourcesContainer.innerHTML = buildSourcesHtml(sources);
      wirePdfButtons(sourcesContainer);

      renderQuizSimulator(quizMount, topic, questions, subj, classVal);
      if (typeof refreshTierStatus === "function") refreshTierStatus();
    } catch (err) {
      yawnBox.remove();
      metaLabel.textContent = "Quiz Error";
      quizMount.innerHTML = `<p style="color:#f87171;">${escapeHtml(err.message || "Could not generate quiz.")}</p>`;
    } finally {
      sendBtn.disabled = false;
      sendBtn.querySelector("span").textContent = "Solve";
      chatFeed.scrollTop = chatFeed.scrollHeight;
    }
  }

  function renderQuizSimulator(mountEl, topic, questions, subj = "mathematics", classVal = null) {
    const selections = new Array(questions.length).fill(null);
    let submitted = false;
    let remainingSec = questions.length * 60;
    const totalSec = remainingSec;
    let timerPaused = false;

    const letters = ["A", "B", "C", "D"];
    const sim = document.createElement("div");
    sim.className = "quiz-sim-card";

    sim.innerHTML = `
      <div class="quiz-sim-bar">
        <div>
          <strong>${escapeHtml(topic)}</strong>
          <span class="quiz-progress" style="margin-left:10px;font-size:0.78rem;color:#a1a1aa;">0 / ${questions.length} answered</span>
        </div>
        <div style="display:flex;align-items:center;gap:8px;">
          <span class="quiz-timer">05:00</span>
          <button type="button" class="mini-link-btn quiz-pause-btn">Pause</button>
          <button type="button" class="open-pdf-btn quiz-submit-btn">Submit Exam ✓</button>
        </div>
      </div>
      <div class="quiz-questions-list" style="display:flex;flex-direction:column;gap:10px;"></div>
      <div class="quiz-result-area"></div>
    `;

    const timerEl = sim.querySelector(".quiz-timer");
    const progressEl = sim.querySelector(".quiz-progress");
    const pauseBtn = sim.querySelector(".quiz-pause-btn");
    const submitBtn = sim.querySelector(".quiz-submit-btn");
    const listEl = sim.querySelector(".quiz-questions-list");
    const resultEl = sim.querySelector(".quiz-result-area");

    const formatTime = (sec) => {
      const m = Math.floor(sec / 60);
      const s = sec % 60;
      return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
    };
    timerEl.textContent = formatTime(remainingSec);

    const timerId = setInterval(() => {
      if (submitted || timerPaused || !document.body.contains(sim)) {
        if (!document.body.contains(sim)) clearInterval(timerId);
        return;
      }
      remainingSec = Math.max(0, remainingSec - 1);
      timerEl.textContent = formatTime(remainingSec);
      timerEl.classList.toggle("urgent", remainingSec <= 60);
      if (remainingSec === 0) finishExam();
    }, 1000);

    pauseBtn.addEventListener("click", () => {
      if (submitted) return;
      timerPaused = !timerPaused;
      pauseBtn.textContent = timerPaused ? "Resume" : "Pause";
    });

    questions.forEach((q, qIdx) => {
      const card = document.createElement("div");
      card.className = "quiz-q-card";
      card.innerHTML = `
        <div class="quiz-q-title">Q${qIdx + 1}. ${escapeHtml(q.question)}</div>
        <div class="quiz-options-grid">
          ${q.options
            .map(
              (opt, oIdx) =>
                `<button type="button" class="quiz-opt-btn" data-q="${qIdx}" data-o="${oIdx}"><strong>(${letters[oIdx]})</strong> ${escapeHtml(opt)}</button>`
            )
            .join("")}
        </div>
        <div class="quiz-explanation hidden"></div>
      `;
      card.querySelectorAll(".quiz-opt-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (submitted) return;
          const oIdx = Number(btn.dataset.o);
          selections[qIdx] = oIdx;
          card.querySelectorAll(".quiz-opt-btn").forEach((b, i) => b.classList.toggle("selected", i === oIdx));
          const answeredCount = selections.filter((s) => s !== null).length;
          progressEl.textContent = `${answeredCount} / ${questions.length} answered`;
        });
      });
      listEl.appendChild(card);
    });
    renderMathIn(listEl);

    function finishExam() {
      if (submitted) return;
      submitted = true;
      clearInterval(timerId);
      submitBtn.disabled = true;
      pauseBtn.disabled = true;

      let score = 0;
      const wrongQs = [];
      const cards = listEl.querySelectorAll(".quiz-q-card");

      questions.forEach((q, qIdx) => {
        const picked = selections[qIdx];
        const card = cards[qIdx];
        const btns = card.querySelectorAll(".quiz-opt-btn");
        btns.forEach((b, oIdx) => {
          b.disabled = true;
          b.classList.remove("selected");
          if (oIdx === q.correct_index) b.classList.add("correct");
          else if (picked === oIdx) b.classList.add("wrong");
        });

        if (picked === q.correct_index) {
          score += 1;
        } else {
          wrongQs.push(`Q${qIdx + 1}: ${q.question} (Correct: ${letters[q.correct_index]} - ${q.options[q.correct_index]})`);
        }

        const expEl = card.querySelector(".quiz-explanation");
        expEl.innerHTML = `<strong>Answer: (${letters[q.correct_index]})</strong> — ${escapeHtml(q.explanation)} ${q.citation ? `<span style="color:#f87171;">${escapeHtml(q.citation)}</span>` : ""}`;
        expEl.classList.remove("hidden");
        renderMathIn(expEl);
      });

      const pct = Math.round((score / Math.max(1, questions.length)) * 100);
      const elapsed = totalSec - remainingSec;
      const badge = pct >= 80 ? "Mastered!" : pct >= 50 ? "Good Practice" : "Needs Revision";

      fetch("/api/mastery/record", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          subject: subj || "mathematics",
          class_num: classVal,
          topic,
          correct_count: score,
          total_count: questions.length,
        }),
      }).catch(() => {});

      resultEl.innerHTML = `
        <div class="quiz-score-banner">
          <div>Score: ${score} / ${questions.length} (${pct}%) • Time: ${formatTime(elapsed)} • <span style="color:#ffd700;">${badge}</span></div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="speak-btn quiz-share-score-btn">📤 Share Score</button>
            ${
              wrongQs.length
                ? `<button type="button" class="open-pdf-btn quiz-explain-wrong-btn">Explain Wrong Answers from NCERT →</button>`
                : `<button type="button" class="open-pdf-btn quiz-retry-btn">Try Another 5-MCQ Set →</button>`
            }
          </div>
        </div>
      `;

      const shareScoreBtn = resultEl.querySelector(".quiz-share-score-btn");
      if (shareScoreBtn) {
        shareScoreBtn.addEventListener("click", () => {
          openShareModal(`I scored ${score}/${questions.length} (${pct}% - ${badge}) on the NCERT "${topic}" timed exam!`);
        });
      }

      const explainBtn = resultEl.querySelector(".quiz-explain-wrong-btn");
      if (explainBtn) {
        explainBtn.addEventListener("click", () => {
          tutorModeSelect.value = "step_by_step";
          submitQuestion(`Explain step-by-step why the answers are correct for these ${topic} questions:\n${wrongQs.join("\n")}`);
        });
      }
      const retryBtn = resultEl.querySelector(".quiz-retry-btn");
      if (retryBtn) {
        retryBtn.addEventListener("click", () => runInteractiveQuiz(topic, questions.length));
      }
      chatFeed.scrollTop = chatFeed.scrollHeight;
    }

    submitBtn.addEventListener("click", finishExam);
    mountEl.appendChild(sim);
    renderMathIn(sim);
  }

  // ==================== #6 SEPARATE INTERACTIVE GRAPH LAB ====================
  const openGraphLabBtn = document.getElementById("openGraphLabBtn");
  const graphLabModal = document.getElementById("graphLabModal");
  const closeGraphLabModal = document.getElementById("closeGraphLabModal");
  const labExprF = document.getElementById("labExprF");
  const labExprG = document.getElementById("labExprG");
  const labRangeSelect = document.getElementById("labRangeSelect");
  const labSliderA = document.getElementById("labSliderA");
  const labSliderB = document.getElementById("labSliderB");
  const labSliderC = document.getElementById("labSliderC");
  const labValA = document.getElementById("labValA");
  const labValB = document.getElementById("labValB");
  const labValC = document.getElementById("labValC");
  const labShadeArea = document.getElementById("labShadeArea");
  const labAreaMin = document.getElementById("labAreaMin");
  const labAreaMax = document.getElementById("labAreaMax");
  const graphLabCanvas = document.getElementById("graphLabCanvas");
  const graphLabReadout = document.getElementById("graphLabReadout");

  let labHoverPx = null;

  function openGraphLabWith(expr) {
    if (!graphLabModal) return;
    if (expr && labExprF) labExprF.value = expr;
    graphLabModal.classList.remove("hidden");
    requestAnimationFrame(renderGraphLab);
  }

  function renderGraphLab() {
    if (!graphLabCanvas) return;
    const a = Number(labSliderA.value);
    const b = Number(labSliderB.value);
    const c = Number(labSliderC.value);
    labValA.textContent = a.toFixed(1);
    labValB.textContent = b.toFixed(1);
    labValC.textContent = c.toFixed(1);

    const fnF = compileMathExpr(labExprF.value);
    const fnG = labExprG.value.trim() ? compileMathExpr(labExprG.value) : null;

    const w = graphLabCanvas.clientWidth || 860;
    const h = graphLabCanvas.clientHeight || 380;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    graphLabCanvas.width = Math.floor(w * dpr);
    graphLabCanvas.height = Math.floor(h * dpr);
    const ctx = graphLabCanvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const xMax = Number(labRangeSelect.value || 8);
    const xMin = -xMax;
    const aspect = h / Math.max(1, w);
    const yMax = Math.max(4, Math.round(xMax * aspect * 10) / 10);
    const yMin = -yMax;

    const toPx = (x) => ((x - xMin) / (xMax - xMin)) * w;
    const toPy = (y) => h - ((y - yMin) / (yMax - yMin)) * h;
    const toWorldX = (px) => xMin + (px / w) * (xMax - xMin);

    // Subtle grid
    const step = xMax > 10 ? 2 : 1;
    ctx.strokeStyle = "rgba(255,255,255,0.06)";
    ctx.lineWidth = 1;
    for (let x = Math.ceil(xMin); x <= Math.floor(xMax); x += step) {
      const px = toPx(x);
      ctx.beginPath(); ctx.moveTo(px, 0); ctx.lineTo(px, h); ctx.stroke();
    }
    for (let y = Math.ceil(yMin); y <= Math.floor(yMax); y += step) {
      const py = toPy(y);
      ctx.beginPath(); ctx.moveTo(0, py); ctx.lineTo(w, py); ctx.stroke();
    }

    // Axes & origin ticks
    ctx.strokeStyle = "rgba(248, 113, 113, 0.48)";
    ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(0, toPy(0)); ctx.lineTo(w, toPy(0)); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(toPx(0), 0); ctx.lineTo(toPx(0), h); ctx.stroke();

    // Optional shaded integral area under f(x)
    let integralVal = null;
    if (fnF && labShadeArea.checked) {
      const x1 = Number(labAreaMin.value);
      const x2 = Number(labAreaMax.value);
      if (Number.isFinite(x1) && Number.isFinite(x2) && x2 > x1) {
        const steps = 160;
        const dx = (x2 - x1) / steps;
        let areaSum = 0;
        ctx.fillStyle = "rgba(239, 68, 68, 0.22)";
        ctx.beginPath();
        ctx.moveTo(toPx(x1), toPy(0));
        for (let i = 0; i <= steps; i++) {
          const xi = x1 + i * dx;
          const yi = fnF(xi, a, b, c);
          if (Number.isFinite(yi)) {
            ctx.lineTo(toPx(xi), toPy(Math.max(yMin * 3, Math.min(yMax * 3, yi))));
            if (i > 0) {
              const prev = fnF(xi - dx, a, b, c);
              if (Number.isFinite(prev)) areaSum += 0.5 * (prev + yi) * dx;
            }
          }
        }
        ctx.lineTo(toPx(x2), toPy(0));
        ctx.closePath();
        ctx.fill();
        integralVal = areaSum;
      }
    }

    const drawCurve = (fn, color) => {
      if (!fn) return;
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.6;
      ctx.beginPath();
      let started = false;
      for (let px = 0; px <= w; px += 2) {
        const x = toWorldX(px);
        let y;
        try { y = fn(x, a, b, c); } catch (_) { y = NaN; }
        if (!Number.isFinite(y) || Math.abs(y) > yMax * 5) {
          started = false;
          continue;
        }
        const py = toPy(y);
        if (!started) { ctx.moveTo(px, py); started = true; }
        else ctx.lineTo(px, py);
      }
      ctx.stroke();
    };

    drawCurve(fnF, "#ef4444");
    drawCurve(fnG, "#ffd700");

    // Detect roots f(x)=0 and intersections f(x)=g(x)
    const roots = [];
    const intersections = [];
    if (fnF) {
      const scanSamples = 400;
      let prevX = xMin;
      let prevF = fnF(prevX, a, b, c);
      let prevD = fnG ? prevF - fnG(prevX, a, b, c) : NaN;
      for (let i = 1; i <= scanSamples; i++) {
        const x = xMin + (i / scanSamples) * (xMax - xMin);
        const yF = fnF(x, a, b, c);
        if (Number.isFinite(prevF) && Number.isFinite(yF) && prevF * yF <= 0 && Math.abs(yF - prevF) < yMax) {
          const rx = prevX + (x - prevX) * (Math.abs(prevF) / (Math.abs(prevF) + Math.abs(yF) || 1));
          if (!roots.length || Math.abs(rx - roots[roots.length - 1]) > 0.15) roots.push(rx);
        }
        if (fnG) {
          const yG = fnG(x, a, b, c);
          const d = yF - yG;
          if (Number.isFinite(prevD) && Number.isFinite(d) && prevD * d <= 0 && Math.abs(d - prevD) < yMax) {
            const ix = prevX + (x - prevX) * (Math.abs(prevD) / (Math.abs(prevD) + Math.abs(d) || 1));
            const iy = fnF(ix, a, b, c);
            if (Number.isFinite(iy) && (!intersections.length || Math.abs(ix - intersections[intersections.length - 1].x) > 0.15)) {
              intersections.push({ x: ix, y: iy });
            }
          }
          prevD = d;
        }
        prevX = x;
        prevF = yF;
      }
    }

    // Plot root & intersection markers
    roots.slice(0, 6).forEach((rx) => {
      ctx.fillStyle = "#ffffff";
      ctx.beginPath(); ctx.arc(toPx(rx), toPy(0), 4.5, 0, Math.PI * 2); ctx.fill();
    });
    intersections.slice(0, 6).forEach((pt) => {
      ctx.fillStyle = "#22c55e";
      ctx.beginPath(); ctx.arc(toPx(pt.x), toPy(pt.y), 5.5, 0, Math.PI * 2); ctx.fill();
    });

    // Hover crosshair
    const summaryParts = [];
    if (labHoverPx !== null && fnF) {
      const hx = toWorldX(labHoverPx);
      const hyF = fnF(hx, a, b, c);
      const hyG = fnG ? fnG(hx, a, b, c) : null;
      ctx.strokeStyle = "rgba(255,255,255,0.28)";
      ctx.setLineDash([4, 4]);
      ctx.beginPath(); ctx.moveTo(labHoverPx, 0); ctx.lineTo(labHoverPx, h); ctx.stroke();
      ctx.setLineDash([]);
      if (Number.isFinite(hyF)) {
        ctx.fillStyle = "#ef4444";
        ctx.beginPath(); ctx.arc(labHoverPx, toPy(hyF), 5, 0, Math.PI * 2); ctx.fill();
      }
      if (hyG !== null && Number.isFinite(hyG)) {
        ctx.fillStyle = "#ffd700";
        ctx.beginPath(); ctx.arc(labHoverPx, toPy(hyG), 5, 0, Math.PI * 2); ctx.fill();
      }
      summaryParts.push(`Cursor x=${hx.toFixed(2)}, f(x)=${Number.isFinite(hyF) ? hyF.toFixed(2) : "undef"}${hyG !== null && Number.isFinite(hyG) ? `, g(x)=${hyG.toFixed(2)}` : ""}`);
    }
    if (roots.length) summaryParts.push(`Roots f(x)=0: [${roots.slice(0, 4).map((r) => r.toFixed(2)).join(", ")}]`);
    if (intersections.length) summaryParts.push(`Intersections: [${intersections.slice(0, 3).map((p) => `(${p.x.toFixed(2)}, ${p.y.toFixed(2)})`).join(", ")}]`);
    if (integralVal !== null) summaryParts.push(`∫f(x)dx ≈ ${integralVal.toFixed(3)}`);
    graphLabReadout.textContent = summaryParts.join("  •  ") || "Hover canvas to inspect coordinates • Red = f(x), Gold = g(x)";
  }

  if (openGraphLabBtn && graphLabModal) {
    openGraphLabBtn.addEventListener("click", () => openGraphLabWith());
    closeGraphLabModal.addEventListener("click", () => graphLabModal.classList.add("hidden"));
    graphLabModal.addEventListener("click", (e) => {
      if (e.target === graphLabModal) graphLabModal.classList.add("hidden");
    });

    [labExprF, labExprG, labRangeSelect, labSliderA, labSliderB, labSliderC, labShadeArea, labAreaMin, labAreaMax].forEach((el) => {
      if (el) el.addEventListener("input", renderGraphLab);
    });

    document.querySelectorAll(".lab-preset-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        labExprF.value = btn.dataset.f || "x^2 - 4";
        labExprG.value = btn.dataset.g || "";
        labSliderA.value = btn.dataset.a ?? "1";
        labSliderB.value = btn.dataset.b ?? "0";
        labSliderC.value = btn.dataset.c ?? "0";
        labShadeArea.checked = btn.dataset.area === "1";
        renderGraphLab();
      });
    });

    graphLabCanvas.addEventListener("mousemove", (e) => {
      const rect = graphLabCanvas.getBoundingClientRect();
      labHoverPx = e.clientX - rect.left;
      renderGraphLab();
    });
    graphLabCanvas.addEventListener("mouseleave", () => {
      labHoverPx = null;
      renderGraphLab();
    });
    window.addEventListener("resize", () => {
      if (!graphLabModal.classList.contains("hidden")) renderGraphLab();
    });
  }

  // ==================== BULK FOLDER INGEST, GRADER, MASTERY, WORKSHEET & BOTS/PWA ====================
  const folderPathInput = document.getElementById("folderPathInput");
  const folderIngestBtn = document.getElementById("folderIngestBtn");
  if (folderIngestBtn && folderPathInput) {
    folderIngestBtn.addEventListener("click", async () => {
      const folderPath = folderPathInput.value.trim();
      if (!folderPath) {
        uploadStatus.textContent = "Enter a local folder path first.";
        return;
      }
      folderIngestBtn.disabled = true;
      uploadStatus.textContent = "Scanning folder & building hybrid index (this may take a moment)...";
      try {
        const res = await fetch("/api/ingest-folder", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            subject: uploadSubject.value,
            folder_path: folderPath,
            default_class: Number(uploadClass.value || 10),
          }),
        });
        const data = await res.json();
        if (!res.ok) {
          uploadStatus.textContent = data.detail || "Bulk ingestion failed.";
        } else {
          uploadStatus.textContent = `Indexed ${data.uploaded_files} file(s) → ${data.total_chunks} chunks in '${data.subject}'!`;
          subjectSelect.value = data.subject;
          chatHistory = [];
          await loadHealth();
        }
      } catch (_) {
        uploadStatus.textContent = "Network error during folder ingest.";
      } finally {
        folderIngestBtn.disabled = false;
      }
    });
  }

  // CBSE Handwritten Answer Sheet Grader
  const openGraderBtn = document.getElementById("openGraderBtn");
  const graderModal = document.getElementById("graderModal");
  const closeGraderModal = document.getElementById("closeGraderModal");
  const graderForm = document.getElementById("graderForm");
  const graderQuestionInput = document.getElementById("graderQuestionInput");
  const graderMaxMarks = document.getElementById("graderMaxMarks");
  const graderPhotoInput = document.getElementById("graderPhotoInput");
  const graderTextInput = document.getElementById("graderTextInput");
  const graderSubmitBtn = document.getElementById("graderSubmitBtn");
  const graderResultArea = document.getElementById("graderResultArea");

  if (openGraderBtn && graderModal) {
    openGraderBtn.addEventListener("click", () => graderModal.classList.remove("hidden"));
    closeGraderModal.addEventListener("click", () => graderModal.classList.add("hidden"));
    graderModal.addEventListener("click", (e) => {
      if (e.target === graderModal) graderModal.classList.add("hidden");
    });

    graderForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const file = graderPhotoInput.files?.[0];
      const text = graderTextInput.value.trim();
      if (!file && !text) {
        graderResultArea.innerHTML = "<p style='color:#f87171;'>Upload an answer photo or enter steps to grade.</p>";
        graderResultArea.classList.remove("hidden");
        return;
      }
      graderSubmitBtn.disabled = true;
      graderResultArea.innerHTML = "<p style='color:#fde68a;'>Reading student solution &amp; checking NCERT marking scheme...</p>";
      graderResultArea.classList.remove("hidden");

      const fd = new FormData();
      if (file) fd.append("file", file, file.name);
      fd.append("student_text", text);
      fd.append("question", graderQuestionInput.value.trim());
      fd.append("max_marks", graderMaxMarks.value);
      fd.append("subject", subjectSelect.value || "mathematics");
      if (classSelect.value) fd.append("class_num", classSelect.value);
      fd.append("language", languageSelect ? languageSelect.value : "english");
      fd.append("model", modelSelect.value);

      try {
        const res = await fetch("/api/grade-answer", { method: "POST", body: fd });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);

        graderResultArea.innerHTML = `
          <div class="grade-score-card">
            <div>
              <strong>CBSE Examiner Verdict: ${escapeHtml(data.verdict)}</strong>
              <div style="font-size:0.78rem;color:#a1a1aa;margin-top:3px;">${escapeHtml(data.examiner_tip || "")}</div>
            </div>
            <div class="grade-marks-badge">${escapeHtml(data.awarded_marks)} / ${escapeHtml(data.max_marks)}</div>
          </div>
          ${data.steps_correct?.length ? `<div class="grade-list-box"><strong style="color:#4ade80;">✓ Steps Correct</strong><ul>${data.steps_correct.map((s) => `<li>${escapeHtml(s)}</li>`).join("")}</ul></div>` : ""}
          ${data.marks_deducted?.length ? `<div class="grade-list-box"><strong style="color:#f87171;">✕ Where Marks Were Deducted</strong><ul>${data.marks_deducted.map((s) => `<li>${escapeHtml(s)}</li>`).join("")}</ul></div>` : ""}
          <div class="grade-list-box">
            <strong>Full-Marks NCERT Model Solution</strong>
            <div class="answer-body grader-model-ans" style="margin-top:6px;">${formatAnswerHtml(data.model_answer || "")}</div>
          </div>
          ${buildSourcesHtml(data.sources || [])}
        `;
        renderMathIn(graderResultArea);
        wirePdfButtons(graderResultArea);
        if (typeof refreshTierStatus === "function") refreshTierStatus();
      } catch (err) {
        graderResultArea.innerHTML = `<p style='color:#f87171;'>${escapeHtml(err.message || "Grading failed.")}</p>`;
      } finally {
        graderSubmitBtn.disabled = false;
      }
    });
  }

  // Mastery Heatmap & Adaptive Weak-Topic Revision
  const openMasteryBtn = document.getElementById("openMasteryBtn");
  const masteryModal = document.getElementById("masteryModal");
  const closeMasteryModal = document.getElementById("closeMasteryModal");
  const masteryBody = document.getElementById("masteryBody");

  async function loadMasteryModal() {
    masteryBody.innerHTML = "Loading your mastery heatmap...";
    masteryModal.classList.remove("hidden");
    try {
      const res = await fetch("/api/mastery");
      const data = await res.json();
      const topics = data.topics || [];
      const rec = data.recommended_topic;
      masteryBody.innerHTML = `
        <div class="mastery-kpis">
          <div class="mastery-kpi"><strong>${escapeHtml(data.streak_days)} 🔥</strong><span>Day Streak</span></div>
          <div class="mastery-kpi"><strong>${escapeHtml(data.overall_accuracy)}%</strong><span>Overall Accuracy</span></div>
          <div class="mastery-kpi"><strong>${escapeHtml(data.total_questions)}</strong><span>MCQs Solved</span></div>
        </div>
        ${
          rec
            ? `<div class="grade-score-card">
                <div>
                  <strong>Recommended Weak-Topic Revision</strong>
                  <div style="font-size:0.8rem;color:#fecaca;">${escapeHtml(rec.topic)} (${escapeHtml(rec.subject)} • ${escapeHtml(rec.accuracy)}% accuracy)</div>
                </div>
                <button type="button" id="reviseWeakBtn" class="open-pdf-btn">Start 5-MCQ Revision →</button>
              </div>`
            : `<p style="color:#a1a1aa;font-size:0.86rem;">Complete any Exam Quiz to populate your chapter heatmap and study streak.</p>`
        }
        ${topics
          .map(
            (t) => `<div class="heatmap-row">
              <div style="display:flex;justify-content:space-between;font-size:0.84rem;">
                <strong>${escapeHtml(t.topic)} <small style="color:#a1a1aa;">(${escapeHtml(t.subject)}${t.class_num ? ` Cl.${t.class_num}` : ""})</small></strong>
                <span>${escapeHtml(t.accuracy)}% (${escapeHtml(t.total_correct)}/${escapeHtml(t.total_questions)})</span>
              </div>
              <div class="heatmap-bar-bg"><div class="heatmap-bar-fill ${escapeHtml(t.band)}" style="width:${Math.min(100, t.accuracy)}%;"></div></div>
            </div>`
          )
          .join("")}
      `;
      const reviseBtn = document.getElementById("reviseWeakBtn");
      if (reviseBtn && rec) {
        reviseBtn.addEventListener("click", () => {
          masteryModal.classList.add("hidden");
          if (rec.subject) subjectSelect.value = rec.subject;
          if (rec.class_num) classSelect.value = String(rec.class_num);
          runInteractiveQuiz(rec.topic, 5);
        });
      }
    } catch (_) {
      masteryBody.innerHTML = "<p style='color:#f87171;'>Failed to load mastery data.</p>";
    }
  }

  if (openMasteryBtn && masteryModal) {
    openMasteryBtn.addEventListener("click", loadMasteryModal);
    closeMasteryModal.addEventListener("click", () => masteryModal.classList.add("hidden"));
    masteryModal.addEventListener("click", (e) => {
      if (e.target === masteryModal) masteryModal.classList.add("hidden");
    });
  }

  // Teacher Question Paper & Solution Key Generator
  const openWorksheetBtn = document.getElementById("openWorksheetBtn");
  const worksheetModal = document.getElementById("worksheetModal");
  const closeWorksheetModal = document.getElementById("closeWorksheetModal");
  const worksheetForm = document.getElementById("worksheetForm");
  const wsTopicsInput = document.getElementById("wsTopicsInput");
  const wsMcqCount = document.getElementById("wsMcqCount");
  const wsShortCount = document.getElementById("wsShortCount");
  const wsLongCount = document.getElementById("wsLongCount");
  const wsDifficulty = document.getElementById("wsDifficulty");
  const wsGenerateBtn = document.getElementById("wsGenerateBtn");
  const wsResultArea = document.getElementById("wsResultArea");

  async function downloadWsPdf(worksheet, includeSolutions, filename) {
    const res = await fetch("/api/worksheet/pdf", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ worksheet, include_solutions: includeSolutions }),
    });
    if (!res.ok) throw new Error("PDF render failed");
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  }

  if (openWorksheetBtn && worksheetModal) {
    openWorksheetBtn.addEventListener("click", () => worksheetModal.classList.remove("hidden"));
    closeWorksheetModal.addEventListener("click", () => worksheetModal.classList.add("hidden"));
    worksheetModal.addEventListener("click", (e) => {
      if (e.target === worksheetModal) worksheetModal.classList.add("hidden");
    });

    worksheetForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      wsGenerateBtn.disabled = true;
      wsResultArea.innerHTML = "<p style='color:#fde68a;'>Generating NCERT Question Paper &amp; Solution Key...</p>";
      wsResultArea.classList.remove("hidden");

      try {
        const res = await fetch("/api/worksheet", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            topics: wsTopicsInput.value.trim(),
            subject: subjectSelect.value || "mathematics",
            class_num: classSelect.value ? Number(classSelect.value) : null,
            num_mcq: Number(wsMcqCount.value || 0),
            num_short: Number(wsShortCount.value || 0),
            num_long: Number(wsLongCount.value || 0),
            difficulty: wsDifficulty.value,
            model: modelSelect.value,
            language: languageSelect ? languageSelect.value : "english",
          }),
        });
        const ws = await res.json();
        if (!res.ok) throw new Error(ws.detail || `HTTP ${res.status}`);

        wsResultArea.innerHTML = `
          <div class="grade-score-card">
            <div>
              <strong>${escapeHtml(ws.title)}</strong>
              <div style="font-size:0.78rem;color:#a1a1aa;">${ws.questions.length} Questions • Max Marks: ${ws.max_marks}</div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" id="dlWsQuestionsBtn" class="open-pdf-btn">Question Paper PDF ↓</button>
              <button type="button" id="dlWsSolutionsBtn" class="open-pdf-btn">Solution Key PDF ↓</button>
            </div>
          </div>
          <div class="grade-list-box">
            ${ws.questions.slice(0, 6).map((q, i) => `<p style="margin-bottom:5px;"><strong>Q${i + 1} [${escapeHtml(q.section)} • ${q.marks}m]:</strong> ${escapeHtml(q.question)}</p>`).join("")}
          </div>
        `;
        renderMathIn(wsResultArea);
        document.getElementById("dlWsQuestionsBtn").addEventListener("click", () => downloadWsPdf(ws, false, "NCERT_Question_Paper.pdf"));
        document.getElementById("dlWsSolutionsBtn").addEventListener("click", () => downloadWsPdf(ws, true, "NCERT_Solution_Key.pdf"));
        if (typeof refreshTierStatus === "function") refreshTierStatus();
      } catch (err) {
        wsResultArea.innerHTML = `<p style='color:#f87171;'>${escapeHtml(err.message || "Worksheet generation failed.")}</p>`;
      } finally {
        wsGenerateBtn.disabled = false;
      }
    });
  }

  // Telegram / WhatsApp Bot Modal & Installable PWA
  const openBotsModalBtn = document.getElementById("openBotsModalBtn");
  const botsModal = document.getElementById("botsModal");
  const closeBotsModal = document.getElementById("closeBotsModal");
  const installPwaBtn = document.getElementById("installPwaBtn");
  const pwaStatusText = document.getElementById("pwaStatusText");
  let deferredInstallPrompt = null;

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    deferredInstallPrompt = e;
    if (pwaStatusText) pwaStatusText.textContent = "App ready to install on this device.";
  });
  if (openBotsModalBtn && botsModal) {
    openBotsModalBtn.addEventListener("click", () => botsModal.classList.remove("hidden"));
    closeBotsModal.addEventListener("click", () => botsModal.classList.add("hidden"));
    botsModal.addEventListener("click", (e) => {
      if (e.target === botsModal) botsModal.classList.add("hidden");
    });
  }
  if (installPwaBtn) {
    installPwaBtn.addEventListener("click", async () => {
      if (deferredInstallPrompt) {
        deferredInstallPrompt.prompt();
        await deferredInstallPrompt.userChoice;
        deferredInstallPrompt = null;
      } else if (pwaStatusText) {
        pwaStatusText.textContent = "Use your browser menu (Install App / Add to Home Screen) to install.";
      }
    });
  }

  // ==================== UNIVERSAL SOCIAL MEDIA SHARE MODAL ====================
  const heroShareBtn = document.getElementById("heroShareBtn");
  const openShareModalBtn = document.getElementById("openShareModalBtn");
  const shareModal = document.getElementById("shareModal");
  const closeShareModal = document.getElementById("closeShareModal");
  const shareTextPreview = document.getElementById("shareTextPreview");
  const shareStatusText = document.getElementById("shareStatusText");
  const nativeShareBtn = document.getElementById("nativeShareBtn");
  const copyShareBtn = document.getElementById("copyShareBtn");

  function openShareModal(customText = "") {
    if (!shareModal) return;
    const shareUrl = window.location.href.split("#")[0];
    const baseText =
      customText.trim() ||
      "Check out this NCERT AI Tutor (Classes 1–12) with Photo Solver, CBSE Answer Grader, Interactive Graph Lab & Timed Quizzes!";
    shareTextPreview.value = `${baseText}\n\n${shareUrl}`;
    shareStatusText.textContent = "";
    shareModal.classList.remove("hidden");
  }

  function buildPlatformShareUrl(platform, text, url) {
    const u = encodeURIComponent(url);
    const t = encodeURIComponent(text);
    const full = encodeURIComponent(`${text}\n${url}`);
    switch (platform) {
      case "whatsapp":
        return `https://wa.me/?text=${full}`;
      case "telegram":
        return `https://t.me/share/url?url=${u}&text=${t}`;
      case "x":
        return `https://twitter.com/intent/tweet?text=${t}&url=${u}`;
      case "linkedin":
        return `https://www.linkedin.com/sharing/share-offsite/?url=${u}`;
      case "facebook":
        return `https://www.facebook.com/sharer/sharer.php?u=${u}&quote=${t}`;
      case "reddit":
        return `https://www.reddit.com/submit?url=${u}&title=${t}`;
      case "threads":
        return `https://www.threads.net/intent/post?text=${full}`;
      case "pinterest":
        return `https://pinterest.com/pin/create/button/?url=${u}&description=${t}`;
      case "email":
        return `mailto:?subject=${encodeURIComponent("NCERT Multi-Subject AI Tutor")}&body=${full}`;
      default:
        return "";
    }
  }

  if (heroShareBtn) heroShareBtn.addEventListener("click", () => openShareModal());
  if (openShareModalBtn) openShareModalBtn.addEventListener("click", () => openShareModal());
  if (closeShareModal && shareModal) {
    closeShareModal.addEventListener("click", () => shareModal.classList.add("hidden"));
    shareModal.addEventListener("click", (e) => {
      if (e.target === shareModal) shareModal.classList.add("hidden");
    });
  }

  document.querySelectorAll(".share-plat-btn[data-platform]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const url = window.location.href.split("#")[0];
      const text = shareTextPreview.value.replace(url, "").trim();
      const target = buildPlatformShareUrl(btn.dataset.platform, text, url);
      if (target) {
        window.open(target, "_blank", "noopener,noreferrer");
        shareStatusText.textContent = `Opened ${btn.textContent} share dialog!`;
      }
    });
  });

  if (nativeShareBtn) {
    nativeShareBtn.addEventListener("click", async () => {
      const url = window.location.href.split("#")[0];
      const text = shareTextPreview.value.replace(url, "").trim();
      if (navigator.share) {
        try {
          await navigator.share({ title: "NCERT Multi-Subject AI Tutor", text, url });
          shareStatusText.textContent = "Shared via system share sheet!";
        } catch (_) {}
      } else if (navigator.clipboard) {
        await navigator.clipboard.writeText(shareTextPreview.value);
        shareStatusText.textContent = "System Share unavailable on this browser — copied text & link to clipboard instead!";
      }
    });
  }

  if (copyShareBtn) {
    copyShareBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(shareTextPreview.value);
        shareStatusText.textContent = "✓ Copied text & link! Paste anywhere (Instagram, Discord, YouTube, notes).";
      } catch (_) {
        shareTextPreview.select();
        shareStatusText.textContent = "Text selected — press Ctrl+C to copy.";
      }
    });
  }

  // ==================== FREE VS PRO TIER MANAGEMENT ====================
  const tierBadge = document.getElementById("tierBadge");
  const openTierModalBtn = document.getElementById("openTierModalBtn");
  const tierQuotaText = document.getElementById("tierQuotaText");
  const tierModal = document.getElementById("tierModal");
  const closeTierModal = document.getElementById("closeTierModal");
  const tierUpgradeForm = document.getElementById("tierUpgradeForm");
  const proLicenseInput = document.getElementById("proLicenseInput");
  const downgradeFreeBtn = document.getElementById("downgradeFreeBtn");
  const tierModalStatus = document.getElementById("tierModalStatus");

  let currentPlan = "free";

  function applyTierState(tierData) {
    if (!tierData) return;
    currentPlan = tierData.plan || "free";
    const isPro = currentPlan === "pro";

    if (tierBadge) {
      tierBadge.textContent = isPro ? "★ PRO TIER" : "FREE TIER";
      tierBadge.className = `tier-badge ${isPro ? "pro" : "free"}`;
    }
    if (openTierModalBtn) {
      openTierModalBtn.textContent = isPro ? "Manage ★" : "Upgrade ★";
    }
    if (downgradeFreeBtn) {
      downgradeFreeBtn.classList.toggle("hidden", !isPro);
    }

    const u = tierData.usage || {};
    if (tierQuotaText && u.ask) {
      tierQuotaText.textContent =
        `Doubts: ${u.ask.remaining}/${u.ask.limit} • Quiz: ${u.quiz.remaining}/${u.quiz.limit} • Grader: ${u.grade.remaining}/${u.grade.limit}`;
    }

    // Visually mark Pro models when on Free tier without hiding them
    Array.from(modelSelect.options).forEach((opt) => {
      if (opt.dataset.tier === "pro") {
        if (!opt.dataset.baseLabel) opt.dataset.baseLabel = opt.textContent;
        opt.textContent = isPro ? opt.dataset.baseLabel : `🔒 ${opt.dataset.baseLabel}`;
      }
    });
    if (!isPro && modelSelect.selectedOptions[0]?.dataset.tier === "pro") {
      modelSelect.value = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free";
    }
  }

  async function refreshTierStatus() {
    try {
      const r = await fetch("/api/tier");
      if (r.ok) applyTierState(await r.json());
    } catch (_) {}
  }

  function openTierModal(notice = "") {
    if (!tierModal) return;
    tierModalStatus.textContent = notice;
    tierModal.classList.remove("hidden");
  }

  modelSelect.addEventListener("change", () => {
    const selected = modelSelect.selectedOptions[0];
    if (currentPlan === "free" && selected?.dataset.tier === "pro") {
      modelSelect.value = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free";
      openTierModal("Pro Tier required for paid fast models (demo key: NCERT-PRO-2026).");
    }
  });

  if (openTierModalBtn && tierModal) {
    openTierModalBtn.addEventListener("click", () => openTierModal());
    closeTierModal.addEventListener("click", () => tierModal.classList.add("hidden"));
    tierModal.addEventListener("click", (e) => {
      if (e.target === tierModal) tierModal.classList.add("hidden");
    });

    tierUpgradeForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const key = proLicenseInput.value.trim();
      if (!key) return;
      tierModalStatus.textContent = "Activating Pro Tier...";
      try {
        const res = await fetch("/api/tier/upgrade", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ license_key: key }),
        });
        const data = await res.json();
        if (!res.ok) {
          tierModalStatus.textContent = data.detail || "Invalid license key.";
          return;
        }
        applyTierState(data);
        tierModalStatus.textContent = "★ Pro Tier activated! GPT-4o-mini, Gemini Flash, DeepSeek & 500/day limits unlocked.";
      } catch (_) {
        tierModalStatus.textContent = "Network error activating Pro Tier.";
      }
    });

    if (downgradeFreeBtn) {
      downgradeFreeBtn.addEventListener("click", async () => {
        const res = await fetch("/api/tier/downgrade", { method: "POST" });
        if (res.ok) {
          applyTierState(await res.json());
          tierModalStatus.textContent = "Switched back to Free Tier.";
        }
      });
    }
  }

  // ==================== SAAS LANDING CTAs & MOBILE SIDEBAR DRAWER ====================
  const mobileMenuBtn = document.getElementById("mobileMenuBtn");
  const closeMobileDrawerBtn = document.getElementById("closeMobileDrawerBtn");
  const mobileDrawerBackdrop = document.getElementById("mobileDrawerBackdrop");
  const workspaceSidebar = document.getElementById("workspaceSidebar");
  const navTierBtn = document.getElementById("navTierBtn");
  const pricingStartFreeBtn = document.getElementById("pricingStartFreeBtn");
  const pricingUpgradeBtn = document.getElementById("pricingUpgradeBtn");
  const pricingTutorBtn = document.getElementById("pricingTutorBtn");

  function setDrawerOpen(open) {
    if (!workspaceSidebar || !mobileDrawerBackdrop) return;
    workspaceSidebar.classList.toggle("drawer-open", open);
    mobileDrawerBackdrop.classList.toggle("hidden", !open);
  }
  if (mobileMenuBtn) mobileMenuBtn.addEventListener("click", () => setDrawerOpen(true));
  if (closeMobileDrawerBtn) closeMobileDrawerBtn.addEventListener("click", () => setDrawerOpen(false));
  if (mobileDrawerBackdrop) mobileDrawerBackdrop.addEventListener("click", () => setDrawerOpen(false));

  if (navTierBtn) navTierBtn.addEventListener("click", () => openTierModal());
  if (pricingUpgradeBtn) pricingUpgradeBtn.addEventListener("click", () => openTierModal());
  if (pricingStartFreeBtn) {
    pricingStartFreeBtn.addEventListener("click", () => {
      ragPage.scrollIntoView({ behavior: "smooth" });
      questionInput.focus();
    });
  }
  if (pricingTutorBtn) {
    pricingTutorBtn.addEventListener("click", () => {
      ragPage.scrollIntoView({ behavior: "smooth" });
      if (worksheetModal) worksheetModal.classList.remove("hidden");
    });
  }

  document.querySelectorAll(".saas-try-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      if (chip.dataset.class && heroClassSelect) heroClassSelect.value = chip.dataset.class;
      if (heroQuestionInput && chip.dataset.q) heroQuestionInput.value = chip.dataset.q;
      heroAskForm.requestSubmit();
    });
  });

  document.querySelectorAll(".saas-feature-open").forEach((el) => {
    el.addEventListener("click", () => {
      const act = el.dataset.action;
      ragPage.scrollIntoView({ behavior: "smooth" });
      if (act === "grader" && graderModal) graderModal.classList.remove("hidden");
      else if (act === "worksheet" && worksheetModal) worksheetModal.classList.remove("hidden");
      else if (act === "graph" && typeof openGraphLabWith === "function") openGraphLabWith();
      else if (act === "mastery" && typeof loadMasteryModal === "function") loadMasteryModal();
      else questionInput.focus();
    });
  });

  // ==================== BIG TRANSLUCENT BACKGROUND LEFT-TO-RIGHT QUOTES & DISCOVERIES ====================
  const bgDiscoveryBackdrop = document.getElementById("bgDiscoveryBackdrop");

  const DISCOVERY_QUOTES = [
    {
      name: "Aryabhata",
      role: "Mathematician • 476–550 CE",
      discovery: "Place-value decimal system, zero concept, Earth's rotation & sine (jya) tables",
      quote: "Just as a person in a boat sees stationary trees moving backward, stationary stars appear to move westward.",
    },
    {
      name: "Brahmagupta",
      role: "Mathematician • 598–668 CE",
      discovery: "Formal arithmetic rules for zero (0), negative numbers & cyclic quadrilateral area",
      quote: "A number multiplied by zero is zero; a debt subtracted from zero becomes a fortune.",
    },
    {
      name: "Euclid of Alexandria",
      role: "Mathematician • c. 300 BCE",
      discovery: "Axiomatic Euclidean Geometry, Elements & Euclid's Division Lemma",
      quote: "There is no royal road to geometry.",
    },
    {
      name: "Archimedes",
      role: "Physicist & Mathematician • c. 287–212 BCE",
      discovery: "Archimedes' Principle of Buoyancy, Law of the Lever & precision bounds of π",
      quote: "Give me a place to stand, and I shall move the Earth.",
    },
    {
      name: "Sir Isaac Newton",
      role: "Physicist & Mathematician • 1643–1727",
      discovery: "Calculus, Laws of Motion, Universal Gravitation & Binomial expansion",
      quote: "If I have seen further, it is by standing on the shoulders of giants.",
    },
    {
      name: "Leonhard Euler",
      role: "Mathematician • 1707–1783",
      discovery: "Euler's formula (e^(iπ) + 1 = 0), Graph Theory & modern notation f(x), e, Σ, i",
      quote: "Nothing takes place in the world whose meaning is not that of some maximum or minimum.",
    },
    {
      name: "Carl Friedrich Gauss",
      role: "Mathematician • 1777–1855",
      discovery: "Modular arithmetic, Normal distribution, Gauss's Law & Fundamental Theorem of Algebra",
      quote: "Mathematics is the queen of the sciences, and number theory is the queen of mathematics.",
    },
    {
      name: "Michael Faraday",
      role: "Physicist • 1791–1867",
      discovery: "Electromagnetic Induction, Electric Motor foundations & Laws of Electrolysis",
      quote: "Nothing is too wonderful to be true, if it be consistent with the laws of nature.",
    },
    {
      name: "Marie Curie",
      role: "Physicist & Chemist • 1867–1934",
      discovery: "Theory of Radioactivity & discovery of Polonium and Radium (2 Nobel Prizes)",
      quote: "Nothing in life is to be feared, it is only to be understood.",
    },
    {
      name: "Albert Einstein",
      role: "Theoretical Physicist • 1879–1955",
      discovery: "Special & General Relativity, Photoelectric Effect & Mass–Energy Equivalence (E = mc²)",
      quote: "Pure mathematics is, in its way, the poetry of logical ideas.",
    },
    {
      name: "Srinivasa Ramanujan",
      role: "Mathematician • 1887–1920",
      discovery: "Infinite series for π, Partition functions, Mock Theta functions & 1729",
      quote: "An equation for me has no meaning unless it expresses a thought of God.",
    },
    {
      name: "C. V. Raman",
      role: "Physicist • 1888–1970",
      discovery: "Raman Effect — inelastic scattering of light (1930 Nobel Prize in Physics)",
      quote: "Ask the right questions, and nature will open the doors to her secrets.",
    },
    {
      name: "Emmy Noether",
      role: "Mathematician • 1882–1935",
      discovery: "Noether's Theorem (symmetry ↔ conservation laws) & modern Abstract Algebra",
      quote: "My methods are really methods of working and thinking; they have crept in everywhere.",
    },
    {
      name: "Ada Lovelace",
      role: "Mathematician • 1815–1852",
      discovery: "First published computer algorithm for Charles Babbage's Analytical Engine",
      quote: "The Analytical Engine weaves algebraic patterns just as the Jacquard loom weaves flowers.",
    },
  ];

  function syncBgDiscoveryState() {
    if (!bgDiscoveryBackdrop) return;
    bgDiscoveryBackdrop.classList.toggle("paused", motionPaused);
  }

  function renderBgDiscoveryBackdrop() {
    if (!bgDiscoveryBackdrop) return;
    bgDiscoveryBackdrop.innerHTML = "";

    const laneConfigs = [
      { start: 0, duration: "92s", delay: "-10s" },
      { start: 5, duration: "112s", delay: "-46s" },
      { start: 9, duration: "98s", delay: "-72s" },
    ];

    laneConfigs.forEach((cfg) => {
      const rotated = [
        ...DISCOVERY_QUOTES.slice(cfg.start),
        ...DISCOVERY_QUOTES.slice(0, cfg.start),
      ];
      const loopItems = [...rotated, ...rotated];

      const lane = document.createElement("div");
      lane.className = "bg-discovery-lane";

      const track = document.createElement("div");
      track.className = "bg-discovery-track";
      track.style.setProperty("--lane-duration", cfg.duration);
      track.style.setProperty("--lane-delay", cfg.delay);

      loopItems.forEach((item) => {
        const slide = document.createElement("div");
        slide.className = "bg-discovery-slide";

        const top = document.createElement("div");
        top.className = "bg-discovery-top";
        const person = document.createElement("span");
        person.className = "bg-discovery-person";
        person.textContent = item.name;
        const role = document.createElement("span");
        role.className = "bg-discovery-role";
        role.textContent = item.role;
        top.append(person, role);

        const inv = document.createElement("div");
        inv.className = "bg-discovery-invention";
        const invLabel = document.createElement("strong");
        invLabel.textContent = "Discovered / Invented:";
        inv.append(invLabel, document.createTextNode(item.discovery));

        const quote = document.createElement("p");
        quote.className = "bg-discovery-quote";
        quote.textContent = `“${item.quote}”`;

        slide.append(top, inv, quote);
        track.appendChild(slide);
      });

      lane.appendChild(track);
      bgDiscoveryBackdrop.appendChild(lane);
    });

    syncBgDiscoveryState();
  }

  renderBgDiscoveryBackdrop();
})();
