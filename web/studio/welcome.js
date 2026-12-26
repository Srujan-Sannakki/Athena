"use strict";

// Only the two public authentication routes belong to the welcome page.
// Password reset and other identity URLs are handled by the existing login code.
const welcomeRoutes = new Set(["#sign-in", "#create-account"]);
function clearWelcomeRoute() {
  if (welcomeRoutes.has(location.hash)) history.replaceState(null, "", location.pathname + location.search);
}

function welcomeScreen(catalog) {
  const page = $("welcome"), gate = $("gate"), back = $("welcomeBack");
  const hero = $("welcomeHero");
  const canRegister = !catalog.team && catalog.identity?.registrationAvailable !== false;
  let setMode;
  let syncMotion = () => {};
  let sky = {resize() {}, sync() {}};
  try { sky = welcomeStarfield(page, $("welcomeSky"), hero); } catch { /* The HTML hero does not depend on canvas. */ }
  if (!canRegister) for (const create of page.querySelectorAll('[data-welcome-auth="create-account"]')) {
    create.textContent = catalog.team ? "Join your workspace" : "Sign in";
    create.href = "#sign-in";
    create.dataset.welcomeAuth = "sign-in";
  }
  function route(focus = false) {
    const auth = welcomeRoutes.has(location.hash);
    if (auth) {
      const registering = canRegister && location.hash === "#create-account";
      document.title = registering ? "Athena Studio · Create account" : "Athena Studio · Sign in";
      stopDemo();
      page.hidden = true;
      sky.sync();
      syncMotion();
      window.scrollTo(0, 0);
      if (!setMode) setMode = loginScreen(catalog, false, registering, next => navigate(next ? "create-account" : "sign-in"));
      else {
        $("loginForm").hidden = false;
        $("recoveryView").hidden = true;
        setMode(registering);
      }
      gate.hidden = false;
      back.hidden = false;
      if (focus) {
        $("loginTitle").tabIndex = -1;
        $("loginTitle").focus();
      }
    } else {
      document.title = "Athena Studio";
      gate.hidden = true;
      back.hidden = true;
      // Do not leave a password visible when a visitor navigates away.
      $("loginPassword").value = "";
      page.hidden = false;
      page.classList.add("is-revealing");
      sky.resize();
      sky.sync();
      syncMotion();
      if (focus && !location.hash) $("welcomeTitle").focus({preventScroll: true});
      if (location.hash.startsWith("#welcome-")) document.getElementById(location.hash.slice(1))?.scrollIntoView();
    }
  }
  function navigate(mode) {
    const hash = "#" + mode;
    if (location.hash !== hash) {
      if (welcomeRoutes.has(location.hash)) history.replaceState(history.state, "", hash);
      else history.pushState({athenaWelcome: true}, "", hash);
    }
    route(true);
  }
  page.querySelectorAll("[data-welcome-auth]").forEach(link => {
    link.addEventListener("click", event => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
      event.preventDefault();
      navigate(link.dataset.welcomeAuth);
    });
  });
  page.querySelector(".welcome-brand").addEventListener("click", event => {
    event.preventDefault();
    if (location.hash) history.pushState(null, "", location.pathname + location.search);
    window.scrollTo(0, 0);
  });
  back.onclick = () => {
    if (history.state?.athenaWelcome) history.back();
    else { clearWelcomeRoute(); route(true); }
  };
  window.addEventListener("popstate", () => route(true));
  // Direct fragment edits and native hash navigation also get the right screen.
  window.addEventListener("hashchange", () => {
    if (page.hidden !== welcomeRoutes.has(location.hash)) route(true);
  });
  window.addEventListener("scroll", () => {
    page.querySelector(".welcome-header").classList.toggle("scrolled", window.scrollY > 10);
  }, {passive: true});

  // Reveal content once, with no dependency on animation for readability.
  if ("IntersectionObserver" in window && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    const reveal = new IntersectionObserver(entries => {
      for (const entry of entries) if (entry.isIntersecting) {
        entry.target.classList.remove("welcome-reveal-pending");
        entry.target.classList.add("welcome-revealed");
        reveal.unobserve(entry.target);
      }
    }, {threshold: .08});
    for (const element of page.querySelectorAll("[data-welcome-reveal]")) {
      element.classList.add("welcome-reveal-pending");
      reveal.observe(element);
    }
  }
  for (const button of page.querySelectorAll("[data-copy]")) button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText($(button.dataset.copy).textContent);
      button.textContent = "Copied";
    } catch {
      button.textContent = "Select and copy";
    }
    setTimeout(() => { button.textContent = "Copy"; }, 1800);
  });
  syncMotion = welcomeMotion(page, hero, sky);
  const stopDemo = welcomeDemo();
  route();
}

// A single preference controls both canvas and CSS. Offscreen sections are idle.
function welcomeMotion(page, hero, sky) {
  const button = $("welcomeMotion");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const zones = [hero, ...page.querySelectorAll(".welcome-section, .welcome-closing")];
  let paused = false, frame = 0;
  button.hidden = false;
  const still = () => paused || reduced.matches;
  function sync() {
    page.classList.toggle("motion-paused", still());
    page.classList.toggle("motion-background", document.hidden || page.hidden);
    button.setAttribute("aria-pressed", String(still()));
    button.disabled = reduced.matches;
    button.lastElementChild.textContent = reduced.matches ? "Reduced motion" : paused ? "Resume motion" : "Pause motion";
    button.firstElementChild.textContent = still() ? "▷" : "Ⅱ";
    if (still()) {
      // Never leave a reveal stuck halfway through when motion is turned off.
      page.querySelectorAll(".welcome-reveal-pending").forEach(el => el.classList.remove("welcome-reveal-pending"));
    }
    sky.sync();
    update();
  }
  function update() {
    frame = 0;
    if (page.hidden || document.hidden || still()) return;
    const rect = hero.getBoundingClientRect();
    const progress = Math.max(0, Math.min(1, -rect.top / Math.max(1, rect.height)));
    hero.style.setProperty("--hero-scroll", progress.toFixed(3));
  }
  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver(entries => {
      entries.forEach(entry => entry.target.classList.toggle("motion-zone-active", entry.isIntersecting));
    });
    zones.forEach(zone => observer.observe(zone));
  } else zones.forEach(zone => zone.classList.add("motion-zone-active"));
  window.addEventListener("scroll", () => {
    if (!frame && !still() && !page.hidden && !document.hidden) frame = requestAnimationFrame(update);
  }, {passive: true});
  button.addEventListener("click", () => { paused = !paused; sync(); });
  reduced.addEventListener("change", sync);
  document.addEventListener("visibilitychange", sync);
  sync();
  return sync;
}

function welcomeStarfield(page, canvas, hero) {
  let ctx;
  try { ctx = canvas.getContext("2d"); } catch {}
  if (!ctx) return {resize() {}, sync() {}};
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const owlPosition = hero.querySelector(".welcome-owl-position");
  hero.classList.add("has-owl-canvas");
  // Read the exact original owl artwork from the existing login SVG.
  const owlLines = typeof Path2D === "function" ? Array.from(document.querySelectorAll(".owl-lines path"), p => new Path2D(p.getAttribute("d"))) : [];
  const owlStars = Array.from(document.querySelectorAll(".owl-stars circle"), p => ({
    x: Number(p.getAttribute("cx")), y: Number(p.getAttribute("cy")), r: Number(p.getAttribute("r"))
  }));
  const stars = Array.from({length: 1250}, () => ({
    x: Math.random(), y: Math.random(),
    r: .28 + Math.pow(Math.random(), 4) * 1.65,
    light: .15 + Math.random() * .53,
    warm: Math.random() < .10,
    speed: .0003 + Math.random() * .001,
    phase: Math.random() * Math.PI * 2
  }));
  // Original flowing, twin ribbons of stardust: a visual metaphor for coordinated work.
  // Shapes are procedural, not imagery or animation from the reference site.
  const ribbons = Array.from({length: 1850}, (_, i) => ({
    side: i % 2 ? 1 : -1, t: Math.random(), band: Math.random() - .5,
    r: .35 + Math.pow(Math.random(), 4) * 1.55,
    phase: Math.random() * Math.PI * 2, speed: .035 + Math.random() * .045,
    warm: Math.random() < .13
  }));
  const glow = document.createElement("canvas");
  glow.width = glow.height = 32;
  const brush = glow.getContext("2d");
  if (brush) {
    const g = brush.createRadialGradient(16,16,0,16,16,16);
    g.addColorStop(0,"#f6e8ff");
    g.addColorStop(.14,"#e4c2ffbd");
    g.addColorStop(.45,"#ac75e33b");
    g.addColorStop(1,"#ac75e300");
    brush.fillStyle = g; brush.fillRect(0,0,32,32);
  }
  const moving = () => !reduced.matches && !page.classList.contains("motion-paused");
  let width = 0, height = 0, dpr = 1, visible = true, frame = 0;
  let elapsed = 0, targetTime = 0, owlElapsed = 0, previous = 0;
  let mouseX = 0, mouseY = 0, offsetX = 0, offsetY = 0;
  let lastPointer = null, lastMove = -Infinity, steering = 0;
  let gustX = 0, gustY = 0, pointerX = 0, pointerY = 0;
  let owlX = 0, owlY = 0, owlScale = 1;
  const wrap = n => n - Math.floor(n);
  const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));
  const active = () => !page.hidden && visible && !document.hidden;
  function resize() {
    if (page.hidden) return;
    const rect = hero.getBoundingClientRect();
    width = rect.width;
    height = rect.height;
    const owlRect = owlPosition.getBoundingClientRect();
    owlX = owlRect.left - rect.left + owlRect.width / 2;
    owlY = owlRect.top - rect.top + owlRect.height / 2;
    owlScale = Math.min(owlRect.width / 188, owlRect.height / 212);
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    paint();
  }
  function paint() {
    if (!width || !height) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const starCount = width < 600 ? 650 : stars.length;
    const hasGust = Math.abs(gustX) + Math.abs(gustY) > .2;
    for (let i = 0; i < starCount; i++) {
      const star = stars[i];
      const depth = .35 + star.r * .45;
      let x = wrap(star.x + elapsed * star.speed / 1000) * width + offsetX * depth;
      let y = wrap(star.y + Math.sin(elapsed / 9000 + star.phase) * .002) * height + offsetY * depth;
      if (hasGust) {
        const influence = Math.max(0, 1 - Math.hypot(x - pointerX, y - pointerY) / 220);
        x += gustX * influence * depth;
        y += gustY * influence * depth;
      }
      // Bright stars get a cached bloom; tiny distant stars are inexpensive pixels.
      ctx.globalAlpha = star.light * (.80 + .20 * Math.sin(star.phase + elapsed / 4000));
      ctx.fillStyle = star.warm ? "#f4c9d4" : "#e7d7fd";
      if (brush && star.r > 1.35) {
        const size = 9 + star.r * 4;
        ctx.drawImage(glow, x - size / 2, y - size / 2, size, size);
      }
      if (star.r < .85) {
        ctx.fillRect(x, y, star.r * 1.5, star.r * 1.5);
      } else {
        ctx.beginPath();
        ctx.arc(x, y, star.r, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    // Two sweeping currents curve outward around the copy. Their density, depth,
    // and timing vary independently, while the central text remains quiet.
    const time = elapsed / 1000;
    const count = width < 600 ? 950 : ribbons.length;
    // Soft, undulating filaments illuminate the currents without crossing the copy.
    for (const side of [-1, 1]) {
      for (let strand = 0; strand < 5; strand++) {
        const gradient = ctx.createLinearGradient(width / 2, 0, width / 2 + side * width * .6, 0);
        gradient.addColorStop(0, "#ba8bed00");
        gradient.addColorStop(.43, "#ba8bed00");
        gradient.addColorStop(.75, strand % 2 ? "#e58fa638" : "#c7a9f14a");
        gradient.addColorStop(1, "#ba8bed00");
        ctx.globalAlpha = .42 + .18 * Math.sin(time * .65 + strand);
        ctx.strokeStyle = gradient;
        ctx.lineWidth = strand === 2 ? 1.4 : .65;
        ctx.beginPath();
        for (let step = 0; step <= 35; step++) {
          const t = step / 35;
          const x = width / 2 + side * width * (.16 + .43 * t) + offsetX * .8;
          const y = height * (.28 + .44 * Math.sin(t * Math.PI * .87) +
            (strand - 2) * .018 + .028 * Math.sin(t * 9 + time * .7 + strand * .5)) + offsetY * .8;
          if (step === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.stroke();
      }
    }
    for (let i = 0; i < count; i++) {
      const p = ribbons[i];
      const t = wrap(p.t + time * p.speed);
      const ripple = Math.sin(t * 9 + time * .45 + p.phase * .15);
      let x = width / 2 + p.side * (width * (.16 + .43 * t) + p.band * width * .12) + offsetX * .8;
      let y = height * (.28 + .44 * Math.sin(t * Math.PI * .87) + p.band * .15 + ripple * .034) + offsetY * .8;
      if (hasGust) {
        const influence = Math.max(0, 1 - Math.hypot(x - pointerX, y - pointerY) / 260);
        x += gustX * influence;
        y += gustY * influence;
      }
      const edge = Math.sin(Math.PI * t);
      const light = edge * (.36 + .27 * Math.sin(p.phase + time * .9) ** 2);
      ctx.globalAlpha = light;
      ctx.fillStyle = p.warm ? "#efb8c9" : "#d6b7f7";
      if (brush && p.r > 1.2) ctx.drawImage(glow, x - 7, y - 7, 14, 14);
      ctx.fillRect(x, y, p.r, p.r);
    }
    // A few luminous points follow long elliptical tracks, with fading tails.
    const rx = Math.min(width * .46, 640), ry = Math.min(height * .37, 330);
    for (let orbit = 0; orbit < 4; orbit++) {
      const tilt = (orbit - 1.5) * .32 + offsetX * .0017;
      const angle = time * (.15 + orbit * .025) + orbit * 1.63;
      ctx.save();
      ctx.translate(width / 2 + offsetX * .5, height * .48 + offsetY * .5);
      ctx.rotate(tilt);
      const a = rx * (1 - orbit * .10), b = ry * (.66 + orbit * .10);
      ctx.strokeStyle = "#bda3e5";
      ctx.globalAlpha = .12;
      ctx.lineWidth = .7;
      ctx.beginPath(); ctx.ellipse(0,0,a,b,0,0,Math.PI*2); ctx.stroke();
      for (let tail = 0; tail < 18; tail++) {
        const q = angle - tail * .014;
        const xx = a * Math.cos(q), yy = b * Math.sin(q);
        ctx.globalAlpha = .75 * (1 - tail / 18);
        ctx.fillStyle = "#e6c9ff";
        ctx.beginPath(); ctx.arc(xx, yy, tail ? .9 : 2, 0, Math.PI*2); ctx.fill();
        if (!tail && brush) ctx.drawImage(glow,xx-11,yy-11,22,22);
      }
      ctx.restore();
    }
    // The owl has its own clear visual space instead of competing with the title.
    // Use the same geometry as the login scene, with a luminous, persistent outline.
    const scale = owlScale;
    // Anchor the original constellation: no pointer offsets, rotation or drift.
    // Its light pulses use an independent clock, unaffected by cursor scrubbing.
    const owlTime = owlElapsed / 1000;
    const breathe = .5 + .5 * Math.sin(owlTime * 1.1);
    ctx.save();
    ctx.translate(owlX, owlY);
    const haloSize = 126 * scale;
    const halo = ctx.createRadialGradient(0, 0, 0, 0, 0, haloSize);
    halo.addColorStop(0, "#aa77ed30");
    halo.addColorStop(.55, "#9670db15");
    halo.addColorStop(1, "#9670db00");
    ctx.globalAlpha = .85 + .15 * breathe;
    ctx.fillStyle = halo;
    ctx.fillRect(-haloSize, -haloSize, haloSize * 2, haloSize * 2);
    ctx.scale(scale, scale);
    ctx.translate(-402.5, -250);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    // A soft broad stroke provides glow without an expensive canvas blur filter.
    ctx.strokeStyle = "#ad7df4";
    ctx.lineWidth = 5;
    ctx.globalAlpha = .12 + .06 * breathe;
    owlLines.forEach(path => ctx.stroke(path));
    ctx.strokeStyle = "#ead8ff";
    ctx.lineWidth = 1.35;
    ctx.globalAlpha = .76;
    owlLines.forEach(path => ctx.stroke(path));
    // Traveling light pulses reveal the structure, but the outline never disappears.
    ctx.strokeStyle = "#f5eaff";
    ctx.lineWidth = 2.15;
    owlLines.forEach((path, index) => {
      const pulse = Math.max(0, Math.sin(owlTime * 1.65 - index * .36)) ** 5;
      ctx.globalAlpha = pulse * .95;
      ctx.stroke(path);
    });
    for (const [index, star] of owlStars.entries()) {
      const eye = index < 2;
      const sparkle = .72 + .28 * Math.sin(owlTime * 1.7 + index * .6) ** 2;
      const radius = eye ? 3.6 : Math.max(1.8, star.r * .88);
      const glowSize = eye ? 27 : 12 + star.r * 2;
      if (brush) {
        ctx.globalAlpha = eye ? .96 : .6 + sparkle * .35;
        ctx.drawImage(glow, star.x - glowSize / 2, star.y - glowSize / 2, glowSize, glowSize);
      }
      ctx.globalAlpha = eye ? 1 : sparkle;
      ctx.fillStyle = eye ? "#ffe7b6" : "#f6eaff";
      ctx.beginPath();
      ctx.arc(star.x, star.y, radius, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
    ctx.globalAlpha = 1;
  }
  function tick(now) {
    frame = 0;
    if (!active() || !moving()) return;
    const dt = previous ? Math.min(now - previous, 50) : 16;
    previous = now;
    owlElapsed += dt;
    // While the pointer is moving, it becomes the clock. A left/up gesture
    // scrubs the scene backwards; right/down advances it. No input for a
    // moment smoothly hands control back to autoplay.
    const controlled = now - lastMove < 650;
    steering += ((controlled ? 1 : 0) - steering) * (1 - Math.exp(-dt / 180));
    targetTime += dt * (1 - steering);
    elapsed += (targetTime - elapsed) * (1 - Math.exp(-dt / 90));
    const follow = 1 - Math.exp(-dt / 125);
    offsetX += ((controlled ? mouseX : 0) - offsetX) * follow;
    offsetY += ((controlled ? mouseY : 0) - offsetY) * follow;
    // Nearby particles carry the actual two-dimensional direction of the gesture.
    const drag = Math.exp(-dt / 210);
    gustX *= drag;
    gustY *= drag;
    hero.classList.toggle("pointer-steering", controlled);
    paint();
    frame = requestAnimationFrame(tick);
  }
  function sync() {
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
    previous = 0;
    lastPointer = null;
    lastMove = -Infinity;
    steering = 0;
    gustX = gustY = 0;
    hero.classList.remove("pointer-steering");
    if (!active()) return;
    if (!moving()) {
      if (reduced.matches) {
        elapsed = targetTime = owlElapsed = offsetX = offsetY = 0;
      } else targetTime = elapsed;
      paint();
    } else frame = requestAnimationFrame(tick);
  }
  if ("IntersectionObserver" in window) {
    new IntersectionObserver(entries => {
      visible = entries[0].isIntersecting;
      sync();
    }).observe(hero);
  }
  document.addEventListener("visibilitychange", sync);
  reduced.addEventListener("change", sync);
  window.addEventListener("resize", resize, {passive: true});
  if (document.fonts) document.fonts.ready.then(resize);
  if ("ResizeObserver" in window) {
    const observer = new ResizeObserver(resize);
    observer.observe(hero);
    observer.observe(owlPosition);
  }
  hero.addEventListener("pointermove", event => {
    if (!moving() || !active() || event.pointerType === "touch") return;
    const rect = hero.getBoundingClientRect();
    const x = event.clientX - rect.left, y = event.clientY - rect.top;
    mouseX = clamp((x / Math.max(width, 1) - .5) * 130, -65, 65);
    mouseY = clamp((y / Math.max(height, 1) - .5) * 106, -53, 53);
    const now = performance.now();
    if (lastPointer && now - lastMove < 650) {
      const dx = x - lastPointer.x, dy = y - lastPointer.y;
      // Bound huge device jumps, but keep the motion proportional and reversible.
      targetTime += clamp(dx * 14 + dy * 10, -1300, 1300);
      gustX = clamp(gustX + dx * 1.8, -90, 90);
      gustY = clamp(gustY + dy * 1.8, -90, 90);
    }
    pointerX = x;
    pointerY = y;
    lastPointer = {x, y};
    lastMove = now;
  }, {passive: true});
  hero.addEventListener("pointerleave", () => {
    lastPointer = null;
    lastMove = -Infinity;
    mouseX = mouseY = 0;
  });
  return {resize, sync};
}

// This walkthrough is deliberately local sample data. It never calls the Studio API.
function welcomeDemo() {
  const scenarios = {
    research: {goal:"Prepare a research brief on renewable energy", file:"Research brief.md",
      tasks:[["◎","Researcher","Collect sources"],["✎","Writer","Draft findings"],["◇","Integrator","Assemble brief"]]},
    repository: {goal:"Inspect a repository and summarise its structure", file:"Repository analysis.md",
      tasks:[["⌘","Repository inspector","Read repository"],["✎","Writer","Summarise findings"],["◇","Integrator","Assemble review"]]},
    report: {goal:"Prepare a sales report from a CSV file", file:"Sales report.xlsx",
      tasks:[["▤","Data reader","Read records"],["Σ","Analyst","Calculate totals"],["◇","Integrator","Assemble workbook"]]}
  };
  const nodes = Array.from(document.querySelectorAll("#demoGraph .demo-node"));
  const choices = Array.from(document.querySelectorAll("[data-demo]"));
  const run = $("demoRun"), status = $("demoStatus"), reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let selected = "research", timer = 0, stage = -1;
  function reset() {
    clearTimeout(timer); stage = -1;
    const example = scenarios[selected];
    $("demoGoal").textContent = example.goal;
    $("demoFile").textContent = example.file;
    $("demoFileNote").textContent = "Output appears after the sample finishes.";
    $("demoFileState").textContent = "Pending";
    $("demoMessage").textContent = "Review the sample plan to begin.";
    status.textContent = "Awaiting approval";
    nodes.forEach((node,i) => {
      const [icon,name,detail] = example.tasks[i];
      node.dataset.status = "queued";
      node.querySelector(".demo-node-icon").textContent = icon;
      node.querySelector("strong").textContent = name;
      node.querySelector("small").textContent = detail;
      node.querySelector(".demo-node-state").textContent = "Queued";
    });
    run.disabled = false;
    run.textContent = "Approve sample plan →";
  }
  function state(index, value) {
    const node = nodes[index];
    node.dataset.status = value;
    node.querySelector(".demo-node-state").textContent = value === "done" ? "Complete" : "Running";
  }
  function finish() {
    status.textContent = "Ready for your review";
    $("demoFileNote").textContent = "Illustrative output — no file was generated.";
    $("demoFileState").textContent = "Ready";
    $("demoMessage").textContent = "Sample finished. In Studio, you can review and download actual results.";
    run.disabled = false;
    run.textContent = "Replay sample ↻";
    stage = nodes.length;
  }
  function advance() {
    if (stage >= 0) state(stage,"done");
    stage++;
    if (stage === nodes.length) return finish();
    state(stage,"running");
    timer = setTimeout(advance,950);
  }
  choices.forEach(choice => choice.addEventListener("click", () => {
    selected = choice.dataset.demo;
    choices.forEach(button => button.setAttribute("aria-pressed", String(button === choice)));
    reset();
  }));
  run.addEventListener("click", () => {
    if (stage === nodes.length) reset();
    run.disabled = true;
    status.textContent = "Sample running";
    $("demoMessage").textContent = "The approved sample tasks are running in order.";
    if (reduced.matches || $("welcome").classList.contains("motion-paused")) {
      nodes.forEach((_,i) => state(i,"done"));
      finish();
    } else advance();
  });
  reset();
  return reset;
}
