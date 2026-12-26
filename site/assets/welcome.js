/*
 * The welcome tour: five steps shown one at a time on the TV over the bar.
 * Each step is a section with its own address (#file, #wait...), so the browser's Back button works,
 * and without this script the page is the same five sections one under another.
 */
(function () {
  "use strict";

  const { t, numberLocale } = window.OwlLang;
  const { createScene, SETTINGS } = window.OwlScene;
  const GUEST_KEY = "owlmanager76_tour_guest_v1";
  const NAMES = Object.keys(SETTINGS);
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)");

  const tour = document.getElementById("tour");
  const steps = Array.from(tour.querySelectorAll(".step"));
  const dial = Array.from(document.querySelectorAll("#dial a"));

  const setOf = (which) => Object.fromEntries(NAMES.map((n) => [n, SETTINGS[n][which]]));

  /* Who is asking: plain words for a rookie, INI names too for an insider. */
  function setGuest(guest) {
    tour.dataset.guest = guest === "insider" ? "insider" : "rookie";
  }

  function initGuest() {
    try {
      setGuest(sessionStorage.getItem(GUEST_KEY));
    } catch (_err) {
      // Storage is blocked: the tour starts in plain words.
    }
    tour.querySelectorAll("a[data-guest]").forEach((door) => {
      door.addEventListener("click", () => {
        setGuest(door.dataset.guest);
        try {
          sessionStorage.setItem(GUEST_KEY, door.dataset.guest);
        } catch (_err) {
          // The choice still holds until the page is closed.
        }
      });
    });
  }

  /* Step 3: both waits run in real time, from the values the two settings hold. */
  function createWait() {
    const lanes = Array.from(tour.querySelectorAll(".lane")).map((lane) => ({
      scene: createScene(lane.querySelector("canvas")),
      values: Object.assign(setOf(lane.dataset.set), { horizon: 0.56 }),
      veil: lane.querySelector(".veil"),
      clock: lane.querySelector(".clock b"),
      menu: Number(lane.dataset.menu),
      total: Number(lane.dataset.menu) + Number(lane.dataset.fade),
      lane,
    }));
    const aside = document.getElementById("aside");
    const slowest = Math.max(...lanes.map((lane) => lane.total));
    const format = (seconds) => seconds.toLocaleString(numberLocale, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
    const lines = [
      [0, ""],
      [1, t("One of us is already playing.")],
      [3.4, t("Still at the menu. Peanut?")],
      [slowest, t("6 seconds against 0.2.")],
    ];
    let frame = 0;

    function show(seconds) {
      lanes.forEach((lane) => {
        const left = lane.total - Math.min(seconds, lane.total);
        lane.veil.style.opacity = String(Math.min(1, left / (lane.total - lane.menu)));
        lane.clock.textContent = format(Math.min(seconds, lane.total));
        lane.lane.classList.toggle("is-done", left === 0);
      });
      const line = lines.filter(([from]) => seconds >= from).pop()[1];
      if (aside.textContent !== line) aside.textContent = line;
    }

    function stop() {
      window.cancelAnimationFrame(frame);
      show(slowest);
    }

    function run() {
      window.cancelAnimationFrame(frame);
      let began = 0;
      const tick = (now) => {
        began = began || now;
        const seconds = Math.min((now - began) / 1000, slowest);
        show(seconds);
        if (seconds < slowest) frame = window.requestAnimationFrame(tick);
      };
      show(0);
      frame = window.requestAnimationFrame(tick);
    }

    document.getElementById("rerun").addEventListener("click", run);
    return {
      enter: () => (calm.matches ? stop() : run()),
      leave: stop,
      paint: () => lanes.forEach((lane) => {
        lane.scene.resize();
        lane.scene.draw(lane.values, 0);
      }),
    };
  }

  /* Step 4: the same valley, with the file fitted or taken off. */
  function createView() {
    const screen = document.getElementById("view-screen");
    const button = document.getElementById("fit");
    const scene = createScene(document.getElementById("view-canvas"));
    const shown = Object.assign(setOf("tuned"), { horizon: 0.6 });
    let target = setOf("tuned");
    let worry = 0;
    let frame = 0;
    let timer = 0;

    function tick() {
      frame = 0;
      const ease = calm.matches ? 1 : 0.14;
      const goal = button.getAttribute("aria-pressed") === "true" ? 0 : 1;
      let moving = Math.abs(goal - worry) > 0.02;
      worry = moving ? worry + (goal - worry) * ease : goal;
      NAMES.forEach((n) => {
        const gap = target[n] - shown[n];
        const near = Math.abs(gap) < Math.abs(SETTINGS[n].stock - SETTINGS[n].tuned) * 0.004;
        shown[n] = near ? target[n] : shown[n] + gap * ease;
        moving = moving || !near;
      });
      scene.draw(shown, worry);
      if (moving) frame = window.requestAnimationFrame(tick);
    }

    function fit(on) {
      window.clearTimeout(timer);
      button.setAttribute("aria-pressed", on ? "true" : "false");
      screen.classList.toggle("is-stock", !on);
      target = setOf(on ? "tuned" : "stock");
      if (!frame) frame = window.requestAnimationFrame(tick);
    }

    button.addEventListener("click", () => fit(button.getAttribute("aria-pressed") !== "true"));
    return {
      /* It opens on the game's defaults, then the file goes on. */
      enter: () => {
        if (calm.matches) return;
        fit(false);
        Object.assign(shown, target);
        worry = 1;
        timer = window.setTimeout(() => fit(true), 1800);
      },
      leave: () => fit(true),
      paint: () => {
        scene.resize();
        scene.draw(shown, worry);
      },
    };
  }

  function start() {
    const shows = { wait: createWait(), view: createView() };
    let current = null;

    function go(focus) {
      const next = steps.find((step) => `#${step.id}` === window.location.hash) || (window.location.hash && current) || steps[0];
      if (next === current) return;
      if (current && shows[current.id]) shows[current.id].leave();
      current = next;
      steps.forEach((step) => step.classList.toggle("is-on", step === next));
      dial.forEach((link) => {
        if (link.hash === `#${next.id}`) link.setAttribute("aria-current", "step");
        else link.removeAttribute("aria-current");
      });
      tour.dataset.step = String(steps.indexOf(next));
      document.body.dataset.step = tour.dataset.step;
      if (shows[next.id]) shows[next.id].enter();
      if (focus) {
        next.querySelector("[tabindex='-1']").focus({ preventScroll: true });
        window.scrollTo(0, 0);
      }
    }

    initGuest();
    document.body.classList.add("is-live");
    const paint = () => Object.values(shows).forEach((show) => show.paint());
    paint();
    if (typeof ResizeObserver === "function") new ResizeObserver(paint).observe(tour);
    window.addEventListener("hashchange", () => go(true));
    go(false);
  }

  start();
})();
