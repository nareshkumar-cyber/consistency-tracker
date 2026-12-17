/**
 * Consistency Tracker — Main TypeScript Module
 * Handles: Theme switching, Lanyard card physics, Gooey nav,
 *          Typewriter, Scroll reveal, and Stat counters.
 */

// ────────────────────────────────────────────────
//  Types & Interfaces
// ────────────────────────────────────────────────

/** Application theme identifiers */
type Theme = "dark" | "light";

/** Rotation state for the 3D lanyard card physics */
interface RotationState {
  currentRotX: number;
  currentRotY: number;
  currentRotZ: number;
  currentStrapRot: number;
  targetRotX: number;
  targetRotY: number;
  targetRotZ: number;
  targetStrapRot: number;
}

/** A single particle used by the gooey nav animation */
interface GooeyParticle {
  start: [number, number];
  end: [number, number];
  time: number;
  scale: number;
  color: string;
  rotate: number;
}

/** particles.js configuration object */
interface ParticlesConfig {
  particles: {
    number: { value: number; density: { enable: boolean; value_area: number } };
    color: { value: string[] };
    shape: { type: string; stroke: { width: number; color: string } };
    opacity: { value: number; random: boolean; anim: { enable: boolean; speed: number; opacity_min: number; sync: boolean } };
    size: { value: number; random: boolean; anim: { enable: boolean; speed: number; size_min: number; sync: boolean } };
    line_linked: { enable: boolean; distance: number; color: string; opacity: number; width: number };
    move: { enable: boolean; speed: number; direction: string; random: boolean; straight: boolean; out_mode: string; bounce: boolean };
  };
  interactivity: {
    detect_on: string;
    events: { onhover: { enable: boolean; mode: string }; onclick: { enable: boolean; mode: string }; resize: boolean };
    modes: { grab: { distance: number; line_linked: { opacity: number } }; push: { particles_nb: number } };
  };
  retina_detect: boolean;
}

// ────────────────────────────────────────────────
//  Theme Management
// ────────────────────────────────────────────────

/**
 * Applies a theme globally — updates classes, localStorage, icons and text.
 */
window.applyTheme = function (theme: Theme): void {
  const iconElems = document.querySelectorAll<HTMLElement>(
    "#theme-icon-hero, .theme-pill-icon i, .theme-toggle-btn i, .nav-item i.fa-moon, .nav-item i.fa-sun"
  );
  const textElems = document.querySelectorAll<HTMLElement>(
    "#theme-text-hero, .theme-pill-text, #theme-text-sidebar"
  );
  const themeCheckbox = document.getElementById("theme") as HTMLInputElement | null;

  if (theme === "light") {
    document.documentElement.classList.remove("dark-theme");
    document.documentElement.classList.add("light-theme");
    document.body?.classList.remove("dark-theme");
    document.body?.classList.add("light-theme");
    localStorage.setItem("app-theme", "light");

    if (themeCheckbox) themeCheckbox.checked = false;
    iconElems.forEach((el) => { el.className = "fa-solid fa-sun text-violet"; });
    textElems.forEach((el) => { el.textContent = "Light Mode"; });
  } else {
    document.documentElement.classList.remove("light-theme");
    document.documentElement.classList.add("dark-theme");
    document.body?.classList.remove("light-theme");
    document.body?.classList.add("dark-theme");
    localStorage.setItem("app-theme", "dark");

    if (themeCheckbox) themeCheckbox.checked = true;
    iconElems.forEach((el) => { el.className = "fa-solid fa-moon text-gold"; });
    textElems.forEach((el) => { el.textContent = "Dark Gold Mode"; });
  }
};

/**
 * Toggles between 'light' and 'dark' themes.
 */
window.toggleTheme = function (): void {
  const stored = localStorage.getItem("app-theme");
  const current: Theme =
    stored === "light" || stored === "dark"
      ? stored
      : document.documentElement.classList.contains("light-theme")
      ? "light"
      : "dark";
  window.applyTheme(current === "light" ? "dark" : "light");
};

// Apply stored theme immediately (before DOMContentLoaded)
(function (): void {
  const saved = localStorage.getItem("app-theme");
  const theme: Theme = saved === "light" ? "light" : "dark";
  window.applyTheme(theme);
})();

// ────────────────────────────────────────────────
//  DOMContentLoaded — main init
// ────────────────────────────────────────────────

document.addEventListener("DOMContentLoaded", (): void => {
  // Date display
  const dateElement = document.getElementById("current-date");
  if (dateElement) {
    dateElement.textContent = new Date().toLocaleDateString("en-US", {
      weekday: "long",
      year: "numeric",
      month: "long",
      day: "numeric",
    });
  }

  // Scroll-animate observer
  const scrollObserver = new IntersectionObserver(
    (entries, obs) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("in-view");
          obs.unobserve(entry.target);
        }
      });
    },
    { rootMargin: "0px", threshold: 0.1 }
  );
  document
    .querySelectorAll<HTMLElement>(".scroll-animate")
    .forEach((el) => scrollObserver.observe(el));

  // Re-apply theme after DOM load
  const savedTheme = localStorage.getItem("app-theme");
  window.applyTheme(savedTheme === "light" ? "light" : "dark");

  // Theme checkbox
  const themeCheckbox = document.getElementById("theme") as HTMLInputElement | null;
  if (themeCheckbox) {
    themeCheckbox.addEventListener("change", (e: Event) => {
      const t = (e.target as HTMLInputElement).checked ? "dark" : "light";
      window.applyTheme(t);
    });
  }

  // Global theme toggle button listener (skip buttons with inline onclick to avoid double-toggling)
  document.addEventListener("click", (e: MouseEvent) => {
    const btn = (e.target as HTMLElement).closest<HTMLElement>(
      ".theme-toggle-btn, #theme-toggle-hero, .theme-toggle-topbar-pill"
    );
    if (btn && !btn.hasAttribute("onclick")) {
      e.preventDefault();
      window.toggleTheme();
    }
  });

  // particles.js — purple/violet palette
  if (
    typeof window.particlesJS !== "undefined" &&
    document.getElementById("particles-js")
  ) {
    const particlesConfig: ParticlesConfig = {
      particles: {
        number: { value: 120, density: { enable: true, value_area: 800 } },
        color: { value: ["#f59e0b", "#fbbf24", "#d97706", "#fef08a", "#b45309"] },
        shape: { type: "circle", stroke: { width: 0, color: "#000000" } },
        opacity: {
          value: 0.6,
          random: true,
          anim: { enable: true, speed: 1, opacity_min: 0.2, sync: false },
        },
        size: {
          value: 5,
          random: true,
          anim: { enable: true, speed: 2, size_min: 0.2, sync: false },
        },
        line_linked: {
          enable: true,
          distance: 150,
          color: "#f59e0b",
          opacity: 0.35,
          width: 1.5,
        },
        move: {
          enable: true,
          speed: 2.5,
          direction: "none",
          random: true,
          straight: false,
          out_mode: "out",
          bounce: false,
        },
      },
      interactivity: {
        detect_on: "canvas",
        events: {
          onhover: { enable: true, mode: "grab" },
          onclick: { enable: true, mode: "push" },
          resize: true,
        },
        modes: {
          grab: { distance: 180, line_linked: { opacity: 0.6 } },
          push: { particles_nb: 6 },
        },
      },
      retina_detect: true,
    };
    window.particlesJS("particles-js", particlesConfig);
  }

  // ──────────────────────────────────────────────
  //  Mobile Navigation Drawers
  // ──────────────────────────────────────────────
  initMobileSidebar();
  initLandingMobileNav();

  // ──────────────────────────────────────────────
  //  3D Lanyard Card Physics Engine
  // ──────────────────────────────────────────────
  initLanyardCard();

  // ──────────────────────────────────────────────
  //  Gooey Nav Engine
  // ──────────────────────────────────────────────
  initGooeyNav();

  // ──────────────────────────────────────────────
  //  Scroll Reveal
  // ──────────────────────────────────────────────
  initScrollReveal();

  // ──────────────────────────────────────────────
  //  Typewriter
  // ──────────────────────────────────────────────
  initTypewriter();

  // ──────────────────────────────────────────────
  //  Stat Counters
  // ──────────────────────────────────────────────
  initStatCounters();
});

// ────────────────────────────────────────────────
//  3D Lanyard Card Physics
// ────────────────────────────────────────────────

function initLanyardCard(): void {
  const lanyardWrapper = document.getElementById("lanyard-wrapper");
  const lanyardCard = document.getElementById("lanyard-card");
  const lanyardStrap = document.getElementById("lanyard-strap");
  const lanyardHologram = document.getElementById("lanyard-hologram");

  if (!lanyardWrapper || !lanyardCard) return;

  let isDragging = false;
  let hasMoved = false;
  let startX = 0;
  let startY = 0;

  const rot: RotationState = {
    currentRotX: 0,
    currentRotY: 0,
    currentRotZ: 0,
    currentStrapRot: 0,
    targetRotX: 0,
    targetRotY: 0,
    targetRotZ: 0,
    targetStrapRot: 0,
  };

  /** Spring physics interpolation loop */
  function updatePhysics(): void {
    rot.currentRotX += (rot.targetRotX - rot.currentRotX) * 0.1;
    rot.currentRotY += (rot.targetRotY - rot.currentRotY) * 0.1;
    rot.currentRotZ += (rot.targetRotZ - rot.currentRotZ) * 0.1;
    rot.currentStrapRot += (rot.targetStrapRot - rot.currentStrapRot) * 0.1;

    lanyardCard!.style.transform = `rotateX(${rot.currentRotX}deg) rotateY(${rot.currentRotY}deg) rotateZ(${rot.currentRotZ}deg)`;

    if (lanyardStrap) {
      lanyardStrap.style.transform = `rotateZ(${rot.currentStrapRot}deg)`;
    }
    if (lanyardHologram) {
      const holoOpacity = Math.abs(rot.currentRotY) / 40 + 0.1;
      lanyardHologram.style.opacity = String(Math.min(holoOpacity, 0.45));
    }

    requestAnimationFrame(updatePhysics);
  }

  updatePhysics();

  /** Reset rotation targets to neutral */
  function resetTargets(): void {
    rot.targetRotX = 0;
    rot.targetRotY = 0;
    rot.targetRotZ = 0;
    rot.targetStrapRot = 0;
  }

  window.addEventListener("mousemove", (e: MouseEvent) => {
    if (isDragging) {
      const deltaX = e.clientX - startX;
      const deltaY = e.clientY - startY;
      rot.targetRotY = Math.max(-45, Math.min(45, deltaX * 0.4));
      rot.targetRotX = Math.max(-35, Math.min(35, -deltaY * 0.4));
      rot.targetRotZ = Math.max(-20, Math.min(20, deltaX * 0.15));
      rot.targetStrapRot = Math.max(-15, Math.min(15, deltaX * 0.1));
    } else {
      const rect = lanyardWrapper!.getBoundingClientRect();
      const centerX = rect.left + rect.width / 2;
      const centerY = rect.top + rect.height / 2;
      const distX = e.clientX - centerX;
      const distY = e.clientY - centerY;
      const dist = Math.hypot(distX, distY);

      if (dist < 450) {
        rot.targetRotY = (distX / 450) * 32;
        rot.targetRotX = -(distY / 450) * 22;
        rot.targetRotZ = (distX / 450) * 9;
        rot.targetStrapRot = (distX / 450) * 7;
      } else {
        resetTargets();
      }
    }
  });

  lanyardWrapper.addEventListener("mousemove", () => {
    if (isDragging) hasMoved = true;
  });

  lanyardWrapper.addEventListener("mousedown", (e: MouseEvent) => {
    isDragging = true;
    hasMoved = false;
    startX = e.clientX;
    startY = e.clientY;
  });

  lanyardCard.addEventListener("click", (e: MouseEvent) => {
    if ((e.target as HTMLElement).closest("a")) return;
    if (!hasMoved) {
      lanyardCard!.classList.toggle("is-flipped");
    }
  });

  window.addEventListener("mouseup", () => {
    if (isDragging) {
      isDragging = false;
      resetTargets();
    }
  });

  // Touch handlers
  lanyardWrapper.addEventListener("touchstart", (e: TouchEvent) => {
    if (e.touches.length > 0) {
      isDragging = true;
      startX = e.touches[0].clientX;
      startY = e.touches[0].clientY;
    }
  });

  window.addEventListener("touchend", () => {
    isDragging = false;
    resetTargets();
  });

  // Idle bobbing
  lanyardCard.classList.add("idle-bobbing");
  lanyardWrapper.addEventListener("mousedown", () =>
    lanyardCard!.classList.remove("idle-bobbing")
  );
  window.addEventListener("mouseup", () =>
    lanyardCard!.classList.add("idle-bobbing")
  );
}

// ────────────────────────────────────────────────
//  Gooey Nav Particles & Active Slider
// ────────────────────────────────────────────────

function initGooeyNav(): void {
  const gooeyContainer = document.querySelector<HTMLElement>(".gooey-nav-container");
  if (!gooeyContainer) return;

  const navUl = gooeyContainer.querySelector<HTMLUListElement>("ul");
  const filterEffect = gooeyContainer.querySelector<HTMLElement>(".effect.filter");
  const textEffect = gooeyContainer.querySelector<HTMLElement>(".effect.text");

  if (!navUl) return;

  const items = navUl.querySelectorAll<HTMLLIElement>("li");
  const colors: string[] = ["#8b5cf6", "#06b6d4", "#ec4899", "#a78bfa", "#10b981"];
  const particleCount = 12;
  const particleDistances: [number, number] = [80, 10];
  const particleR = 80;
  const animationTime = 500;
  const timeVariance = 200;

  function noise(n = 1): number {
    return n / 2 - Math.random() * n;
  }

  function getXY(distance: number, pointIndex: number, totalPoints: number): [number, number] {
    const angle = ((360 + noise(8)) / totalPoints) * pointIndex * (Math.PI / 180);
    return [distance * Math.cos(angle), distance * Math.sin(angle)];
  }

  function createParticle(
    i: number,
    t: number,
    d: [number, number],
    r: number
  ): GooeyParticle {
    const rotate = noise(r / 10);
    return {
      start: getXY(d[0], particleCount - i, particleCount),
      end: getXY(d[1] + noise(7), particleCount - i, particleCount),
      time: t,
      scale: 1 + noise(0.2),
      color: colors[Math.floor(Math.random() * colors.length)],
      rotate: rotate > 0 ? (rotate + r / 20) * 10 : (rotate - r / 20) * 10,
    };
  }

  function makeParticles(element: HTMLElement): void {
    const bubbleTime = animationTime * 2 + timeVariance;
    element.style.setProperty("--time", `${bubbleTime}ms`);

    for (let i = 0; i < particleCount; i++) {
      const t = animationTime * 2 + noise(timeVariance * 2);
      const p = createParticle(i, t, particleDistances, particleR);

      setTimeout(() => {
        const particle = document.createElement("span");
        const point = document.createElement("span");
        particle.classList.add("particle");
        particle.style.setProperty("--start-x", `${p.start[0]}px`);
        particle.style.setProperty("--start-y", `${p.start[1]}px`);
        particle.style.setProperty("--end-x", `${p.end[0]}px`);
        particle.style.setProperty("--end-y", `${p.end[1]}px`);
        particle.style.setProperty("--time", `${p.time}ms`);
        particle.style.setProperty("--scale", `${p.scale}`);
        particle.style.setProperty("--color", p.color);
        particle.style.setProperty("--rotate", `${p.rotate}deg`);
        point.classList.add("point");
        particle.appendChild(point);
        element.appendChild(particle);

        setTimeout(() => {
          if (element.contains(particle)) element.removeChild(particle);
        }, t);
      }, 30);
    }
  }

  function updateEffectPosition(liEl: HTMLLIElement): void {
    const containerRect = gooeyContainer!.getBoundingClientRect();
    const pos = liEl.getBoundingClientRect();
    const styles = {
      left: `${pos.x - containerRect.x}px`,
      top: `${pos.y - containerRect.y}px`,
      width: `${pos.width}px`,
      height: `${pos.height}px`,
    };
    if (filterEffect) Object.assign(filterEffect.style, styles);
    if (textEffect) {
      Object.assign(textEffect.style, styles);
      textEffect.innerText = liEl.innerText;
    }
  }

  items.forEach((li) => {
    li.addEventListener("click", () => {
      items.forEach((el) => el.classList.remove("active"));
      li.classList.add("active");
      updateEffectPosition(li);
      if (filterEffect) {
        filterEffect
          .querySelectorAll<HTMLElement>(".particle")
          .forEach((p) => filterEffect.removeChild(p));
        makeParticles(filterEffect);
      }
    });
  });

  if (items[0]) {
    items[0].classList.add("active");
    updateEffectPosition(items[0]);
  }

  window.addEventListener("resize", () => {
    const activeItem =
      navUl.querySelector<HTMLLIElement>("li.active") ?? items[0];
    if (activeItem) updateEffectPosition(activeItem);
  });
}

// ────────────────────────────────────────────────
//  Responsive Mobile Sidebar Drawer & Landing Nav
// ────────────────────────────────────────────────

/** Controls the slide-over sidebar drawer on tablet/mobile viewports (<= 1024px). */
function initMobileSidebar(): void {
  const sidebar = document.getElementById("app-sidebar");
  const openBtn = document.getElementById("mobile-menu-toggle");
  const closeBtn = document.getElementById("sidebar-close-btn");
  const backdrop = document.getElementById("sidebar-backdrop");

  if (!sidebar || !openBtn) return;

  const setDrawerOpen = (open: boolean): void => {
    sidebar.classList.toggle("is-open", open);
    backdrop?.classList.toggle("is-open", open);
    openBtn.setAttribute("aria-expanded", open ? "true" : "false");
    document.body.classList.toggle("sidebar-drawer-open", open);
  };

  openBtn.addEventListener("click", () => {
    setDrawerOpen(!sidebar.classList.contains("is-open"));
  });
  closeBtn?.addEventListener("click", () => setDrawerOpen(false));
  backdrop?.addEventListener("click", () => setDrawerOpen(false));

  sidebar.querySelectorAll<HTMLElement>(".nav-item").forEach((item) => {
    item.addEventListener("click", () => {
      if (window.innerWidth <= 1024) setDrawerOpen(false);
    });
  });

  document.addEventListener("keydown", (e: KeyboardEvent) => {
    if (e.key === "Escape" && sidebar.classList.contains("is-open")) {
      setDrawerOpen(false);
    }
  });

  window.addEventListener("resize", () => {
    if (window.innerWidth > 1024 && sidebar.classList.contains("is-open")) {
      setDrawerOpen(false);
    }
  });
}

/** Controls the landing page mobile navigation menu (<= 992px). */
function initLandingMobileNav(): void {
  const toggleBtn = document.getElementById("landing-menu-toggle");
  const mobileMenu = document.getElementById("landing-mobile-menu");

  if (!toggleBtn || !mobileMenu) return;

  const setOpen = (open: boolean): void => {
    mobileMenu.classList.toggle("is-open", open);
    toggleBtn.setAttribute("aria-expanded", open ? "true" : "false");
  };

  toggleBtn.addEventListener("click", () => {
    setOpen(!mobileMenu.classList.contains("is-open"));
  });

  mobileMenu.querySelectorAll<HTMLAnchorElement>("a").forEach((link) => {
    link.addEventListener("click", () => setOpen(false));
  });

  window.addEventListener("resize", () => {
    if (window.innerWidth > 992 && mobileMenu.classList.contains("is-open")) {
      setOpen(false);
    }
  });
}

// ────────────────────────────────────────────────
//  Scroll Reveal
// ────────────────────────────────────────────────

function initScrollReveal(): void {
  const revealElements = document.querySelectorAll<HTMLElement>(
    ".trust-card, .test-card, .stats-grid > div, .uiverse-3d-parent, .section-title"
  );

  if ("IntersectionObserver" in window) {
    const revealObserver = new IntersectionObserver(
      (entries, obs) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            obs.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.15 }
    );

    revealElements.forEach((el, i) => {
      el.classList.add("reveal-on-scroll");
      if (i % 3 === 1) el.classList.add("reveal-delay-1");
      if (i % 3 === 2) el.classList.add("reveal-delay-2");
      revealObserver.observe(el);
    });
  } else {
    revealElements.forEach((el) => el.classList.add("is-visible"));
  }
}

// ────────────────────────────────────────────────
//  Typewriter Hero Heading
// ────────────────────────────────────────────────

function initTypewriter(): void {
  const typewriterElem = document.getElementById("hero-typewriter");
  if (!typewriterElem) return;

  const phrases: string[] = [
    "Transform Your Life with Daily Consistency",
    "Master Python, Meditation & Workout Splits",
    "Achieve Peak Performance with AI Guidance",
  ];
  let phraseIdx = 0;
  let charIdx = 0;
  let isDeleting = false;

  function typeLoop(): void {
    const currentPhrase = phrases[phraseIdx];
    if (isDeleting) {
      typewriterElem!.textContent = currentPhrase.substring(0, charIdx - 1);
      charIdx--;
    } else {
      typewriterElem!.textContent = currentPhrase.substring(0, charIdx + 1);
      charIdx++;
    }

    let typeSpeed = isDeleting ? 35 : 75;

    if (!isDeleting && charIdx === currentPhrase.length) {
      typeSpeed = 2600;
      isDeleting = true;
    } else if (isDeleting && charIdx === 0) {
      isDeleting = false;
      phraseIdx = (phraseIdx + 1) % phrases.length;
      typeSpeed = 400;
    }

    setTimeout(typeLoop, typeSpeed);
  }

  typeLoop();
}

// ────────────────────────────────────────────────
//  Stat Counter Animations
// ────────────────────────────────────────────────

interface StatCounterElement extends HTMLElement {
  dataset: DOMStringMap & {
    target: string;
    suffix?: string;
  };
}

function initStatCounters(): void {
  const counters = document.querySelectorAll<StatCounterElement>(".stat-counter");
  if (counters.length === 0 || !("IntersectionObserver" in window)) return;

  const counterObserver = new IntersectionObserver(
    (entries, obs) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        const counter = entry.target as StatCounterElement;
        const targetNum = parseInt(counter.dataset.target, 10);
        const suffix = counter.dataset.suffix ?? "";
        const duration = 2000;
        const startTime = performance.now();

        function updateCount(currentTime: number): void {
          const elapsed = currentTime - startTime;
          const progress = Math.min(elapsed / duration, 1);
          const easeProgress = 1 - Math.pow(1 - progress, 3);
          const currentVal = Math.floor(easeProgress * targetNum);

          if (targetNum >= 1_000_000) {
            counter.textContent =
              (currentVal / 1_000_000).toFixed(1).replace(".0", "") + suffix;
          } else if (targetNum >= 1_000) {
            counter.textContent = Math.floor(currentVal / 1_000) + suffix;
          } else {
            counter.textContent = currentVal + suffix;
          }

          if (progress < 1) {
            requestAnimationFrame(updateCount);
          } else {
            if (targetNum >= 1_000_000) counter.textContent = "5M+";
            else if (targetNum >= 10_000) counter.textContent = "10K+";
            else counter.textContent = targetNum + suffix;
          }
        }

        requestAnimationFrame(updateCount);
        obs.unobserve(counter);
      });
    },
    { threshold: 0.3 }
  );

  counters.forEach((c) => counterObserver.observe(c));
}
