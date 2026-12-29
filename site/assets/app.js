// Texts go through t(): the Polish page loads /assets/pl.js, the English page shows them as written.
const { t, numberLocale } = window.OwlLang;

function formatBytes(bytes) {
  const n = Number(bytes || 0);
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toLocaleString(numberLocale, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} MB`;
  if (n >= 1024) return `${Math.round(n / 1024)} KB`;
  return `${n} B`;
}

function initNav() {
  const toggle = document.getElementById("nav-toggle");
  const nav = document.getElementById("primary-nav");
  if (!toggle || !nav) return;

  let lastWidth = window.innerWidth;

  function setOpen(open) {
    nav.classList.toggle("is-open", open);
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
  }

  toggle.addEventListener("click", () => {
    const isOpen = toggle.getAttribute("aria-expanded") === "true";
    setOpen(!isOpen);
  });

  nav.querySelectorAll("a").forEach((link) => {
    link.addEventListener("click", () => {
      if (window.innerWidth <= 1080) {
        setOpen(false);
      }
    });
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && toggle.getAttribute("aria-expanded") === "true") {
      setOpen(false);
      toggle.focus();
    }
  });

  window.addEventListener("resize", () => {
    if (window.innerWidth === lastWidth) return;
    lastWidth = window.innerWidth;
    if (window.innerWidth > 1080) {
      setOpen(false);
    }
  });
}

function detectPlatform() {
  const uaData = navigator.userAgentData && navigator.userAgentData.platform
    ? String(navigator.userAgentData.platform)
    : "";
  const raw = `${uaData} ${navigator.platform || ""} ${navigator.userAgent || ""}`.toLowerCase();
  if (raw.includes("win")) return "windows";
  if (raw.includes("linux") || raw.includes("x11") || raw.includes("cros")) {
    if (!raw.includes("android")) return "linux";
  }
  return "";
}

function initOsHighlight() {
  const os = detectPlatform();
  const heroLabel = document.getElementById("hero-download");
  if (heroLabel && os) {
    heroLabel.textContent = os === "windows" ? t("Download for Windows") : t("Download for Linux");
  }
  if (os === "windows") {
    const card = document.getElementById("card-win");
    const badge = document.getElementById("badge-win");
    if (card) card.classList.add("is-detected");
    if (badge) badge.hidden = false;
  } else if (os === "linux") {
    const card = document.getElementById("card-lin");
    const badge = document.getElementById("badge-lin");
    if (card) card.classList.add("is-detected");
    if (badge) badge.hidden = false;
  }
}

function wireCopy(btnId, label, getHash, feedbackEl) {
  const btn = document.getElementById(btnId);
  if (!btn) return;
  btn.addEventListener("click", () => {
    const hash = getHash();
    if (!hash) return;

    const done = () => {
      const prev = btn.textContent;
      btn.textContent = t("Copied");
      if (feedbackEl) {
        feedbackEl.textContent = t("{label}: SHA-256 copied to clipboard.", { label });
      }
      window.setTimeout(() => {
        btn.textContent = prev;
      }, 1800);
    };

    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard.writeText(hash).then(done).catch(() => {
        if (feedbackEl) {
          feedbackEl.textContent = `${label} SHA-256: ${hash}`;
        }
      });
    } else if (feedbackEl) {
      feedbackEl.textContent = `${label} SHA-256: ${hash}`;
    }
  });
}

function applyArtifact(info, btnId, labelId, metaId, copyId, prefix, shaStore, key) {
  if (!info || !info.url) return;
  const btn = document.getElementById(btnId);
  const lbl = document.getElementById(labelId);
  const meta = document.getElementById(metaId);
  const copy = document.getElementById(copyId);
  const sizeStr = info.size_bytes ? formatBytes(info.size_bytes) : "";
  const sha = String(info.sha256 || "");
  const url = String(info.url);

  if (btn && url.startsWith("/downloads/")) {
    btn.setAttribute("href", url);
    btn.setAttribute("download", url.split("/").pop() || "OwlManager76");
  }
  if (lbl) {
    lbl.textContent = `${prefix}${sizeStr ? ` (${sizeStr})` : ""}`;
  }
  if (meta && sha) {
    meta.textContent = `SHA-256: ${sha.slice(0, 18)}...`;
  }
  if (sha) {
    shaStore[key] = sha;
    if (copy) copy.disabled = false;
  }
}

function initDistroTabs() {
  const tabs = Array.from(document.querySelectorAll(".distro-tab[role='tab']"));
  if (tabs.length === 0) return;

  function activate(tab, moveFocus) {
    tabs.forEach((candidate) => {
      const selected = candidate === tab;
      candidate.setAttribute("aria-selected", selected ? "true" : "false");
      candidate.setAttribute("tabindex", selected ? "0" : "-1");
      const panelId = candidate.getAttribute("aria-controls");
      const panel = panelId ? document.getElementById(panelId) : null;
      if (panel) {
        panel.hidden = !selected;
      }
    });
    if (moveFocus) {
      tab.focus();
    }
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => activate(tab, false));
    tab.addEventListener("keydown", (event) => {
      let targetIndex = -1;
      if (event.key === "ArrowRight") targetIndex = (index + 1) % tabs.length;
      else if (event.key === "ArrowLeft") targetIndex = (index - 1 + tabs.length) % tabs.length;
      else if (event.key === "Home") targetIndex = 0;
      else if (event.key === "End") targetIndex = tabs.length - 1;
      if (targetIndex >= 0) {
        event.preventDefault();
        activate(tabs[targetIndex], true);
      }
    });
  });
}

function initCommandCopy() {
  const feedbackEl = document.getElementById("copy-feedback");
  const btns = document.querySelectorAll(".cmd-copy-btn[data-copy-target]");
  btns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.getAttribute("data-copy-target");
      const codeEl = targetId ? document.getElementById(targetId) : null;
      if (!codeEl) return;
      const text = (codeEl.textContent || "").trim();
      if (!text) return;

      const done = () => {
        const prev = btn.textContent;
        btn.textContent = t("Copied");
        if (feedbackEl) {
          feedbackEl.textContent = t("Command copied to clipboard.");
        }
        window.setTimeout(() => {
          btn.textContent = prev;
        }, 1800);
      };

      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        navigator.clipboard.writeText(text).then(done).catch(() => {
          if (feedbackEl) {
            feedbackEl.textContent = text;
          }
        });
      } else if (feedbackEl) {
        feedbackEl.textContent = text;
      }
    });
  });
}

// Version 10.0.0 is called "1.0 Beta", 10.0.1 is "1.01 Beta", 10.1.0 is "1.1.0 Beta". Keep in step with display_version() in owlmanager76/__init__.py.
function versionName(number) {
  const beta = /^10\.(\d+)\.(\d+)$/.exec(number);
  if (!beta) return number;
  if (beta[1] === "0") {
    const suffix = beta[2] === "0" ? "" : (beta[2].length === 1 ? beta[2] : `.${beta[2]}`);
    return `1.0${suffix} Beta`;
  }
  return `1.${beta[1]}.${beta[2]} Beta`;
}

// The release this page was made for. scripts/set_site_release.py keeps it and the checksums below up to date.
const RELEASE = "10.4.2";

function initManifest() {
  const text = document.getElementById("status-text");
  const feedbackEl = document.getElementById("copy-feedback");

  const shas = {
    winSfx: "c23c83c174e5b09999f268063c379dbca963befcde5f05dc82f7326ddd2905dd",
    win: "846a8f8cf6f2c06398366d1f52cebdd9edf0218fd37ca3cbe089b8c276f28a94",
    linRun: "a0ff9efcbee2bbc8c1b4faae001ac6d1cf03d919b0d6fdaaa998efff9271606e",
    lin: "30dc6bbaefe61aae8cf80d3a104258adb3df2691bdf78e77420d5d7fcee2f1fa",
    src: "4b1e5357ed3dd5f09c5e13550ed01f2db777007e22e450fdbf064f127da5175c",
  };

  wireCopy("copy-win-sha", t("Windows portable ZIP"), () => shas.win, feedbackEl);
  wireCopy("copy-win-sfx-sha", t("Windows installer (.exe)"), () => shas.winSfx, feedbackEl);
  wireCopy("copy-lin-sha", t("Linux installer (.run)"), () => shas.linRun, feedbackEl);
  wireCopy("copy-lin-tar-sha", t("Linux portable .tar.gz"), () => shas.lin, feedbackEl);
  wireCopy("copy-src-sha", t("Python source"), () => shas.src, feedbackEl);

  fetch("/api/update/manifest.json", { cache: "no-store" })
    .then((res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return res.json();
    })
    .then((data) => {
      const ver = versionName(String(data.version || RELEASE));
      const plats = data.platforms || {};
      if (text) {
        text.textContent = t("OwlManager76 {ver} is ready to download", { ver });
      }

      if (plats.windows) {
        applyArtifact(
          plats.windows,
          "dl-win-btn",
          "dl-win-label",
          "dl-win-meta",
          "copy-win-sha",
          t("Download {ver} for Windows", { ver }),
          shas,
          "win"
        );
      }
      if (plats.windows_sfx) {
        applyArtifact(
          plats.windows_sfx,
          "dl-win-sfx-btn",
          "dl-win-sfx-label",
          "dl-win-sfx-meta",
          "copy-win-sfx-sha",
          t("Windows installer (.exe)"),
          shas,
          "winSfx"
        );
      }

      if (plats.linux_run) {
        applyArtifact(
          plats.linux_run,
          "dl-lin-run-btn",
          "dl-lin-run-label",
          "dl-lin-meta",
          "copy-lin-sha",
          t("Download {ver} for Linux", { ver }),
          shas,
          "linRun"
        );
      }
      if (plats.linux) {
        applyArtifact(
          plats.linux,
          "dl-lin-btn",
          "dl-lin-label",
          "dl-lin-tar-meta",
          "copy-lin-tar-sha",
          t("Linux portable .tar.gz"),
          shas,
          "lin"
        );
      }

      applyArtifact(
        plats.source || { url: data.url, sha256: data.sha256, size_bytes: data.size_bytes },
        "dl-src-btn",
        "dl-src-label",
        "dl-src-meta",
        "copy-src-sha",
        t("Python source"),
        shas,
        "src"
      );
    })
    .catch(() => {
      if (text) text.textContent = t("OwlManager76 {ver}. The live version check is unavailable, but these downloads still work.", { ver: versionName(RELEASE) });
    });
}

// Once a download starts, show the ways to donate over the page. Only the first download of a visit does this.
function initThanks() {
  const dialog = document.getElementById("thanks");
  const ways = document.getElementById("ways");
  // An offer that has ended (data-until) is taken off the page.
  for (const item of document.querySelectorAll("[data-until]")) {
    if (Date.now() >= Date.parse(item.dataset.until)) item.remove();
  }
  if (!dialog || !ways || typeof dialog.showModal !== "function") return;
  const copy = ways.cloneNode(true);
  copy.removeAttribute("id");
  document.getElementById("thanks-ways").append(copy);

  let shown = false;
  document.addEventListener("click", (event) => {
    if (shown || !event.target.closest("a[download]")) return;
    shown = true;
    window.setTimeout(() => dialog.showModal(), 500); // the click starts the download first
  });
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close(); // a click beside the box
  });
  document.getElementById("thanks-close").addEventListener("click", () => dialog.close());
}

function initPreviewTabs() {
  const tabs = Array.from(document.querySelectorAll(".preview-tab[role='tab']"));
  if (tabs.length === 0) return;

  function activate(tab, moveFocus) {
    tabs.forEach((candidate) => {
      const selected = candidate === tab;
      candidate.setAttribute("aria-selected", selected ? "true" : "false");
      candidate.setAttribute("tabindex", selected ? "0" : "-1");
      const panelId = candidate.getAttribute("aria-controls");
      const panel = panelId ? document.getElementById(panelId) : null;
      if (panel) {
        panel.hidden = !selected;
      }
    });
    if (moveFocus) {
      tab.focus();
    }
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => activate(tab, false));
    tab.addEventListener("keydown", (event) => {
      let targetIndex = -1;
      if (event.key === "ArrowRight") targetIndex = (index + 1) % tabs.length;
      else if (event.key === "ArrowLeft") targetIndex = (index - 1 + tabs.length) % tabs.length;
      else if (event.key === "Home") targetIndex = 0;
      else if (event.key === "End") targetIndex = tabs.length - 1;
      if (targetIndex >= 0) {
        event.preventDefault();
        activate(tabs[targetIndex], true);
      }
    });
  });
}

function init() {
  initNav();
  initDistroTabs();
  initPreviewTabs();
  initCommandCopy();
  initOsHighlight();
  initManifest();
  initThanks();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
