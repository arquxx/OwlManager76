function formatBytes(bytes) {
  const n = Number(bytes || 0);
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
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
      if (window.innerWidth <= 768) {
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
    if (window.innerWidth > 768) {
      setOpen(false);
    }
  });
}

function initWorkbenchTabs() {
  const tabs = Array.from(document.querySelectorAll(".wb-tab[role='tab']"));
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
  const smartBtn = document.getElementById("hero-smart-dl");
  if (os === "windows") {
    const card = document.getElementById("card-win");
    const badge = document.getElementById("badge-win");
    if (card) card.classList.add("is-detected");
    if (badge) badge.hidden = false;
    if (smartBtn) {
      smartBtn.textContent = "Download for Windows (Free)";
      smartBtn.setAttribute("href", "#download");
    }
  } else if (os === "linux") {
    const card = document.getElementById("card-lin");
    const badge = document.getElementById("badge-lin");
    if (card) card.classList.add("is-detected");
    if (badge) badge.hidden = false;
    if (smartBtn) {
      smartBtn.textContent = "Download for Linux / Steam Deck";
      smartBtn.setAttribute("href", "#download");
    }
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
      btn.textContent = "Copied";
      if (feedbackEl) {
        feedbackEl.textContent = `${label} SHA-256 copied to clipboard.`;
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

  const os = detectPlatform();
  if (os === "windows") {
    const winTab = document.getElementById("dt-tab-win");
    if (winTab) activate(winTab, false);
  } else if (os === "linux") {
    const deckTab = document.getElementById("dt-tab-deck");
    if (deckTab) activate(deckTab, false);
  }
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
        btn.textContent = "Copied";
        if (feedbackEl) {
          feedbackEl.textContent = "Command copied to clipboard.";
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

function initManifest() {
  const dot = document.getElementById("status-dot");
  const text = document.getElementById("status-text");
  const notesEl = document.getElementById("release-notes");
  const feedbackEl = document.getElementById("copy-feedback");
  const m1 = document.getElementById("direct-dl-25555");
  const m2 = document.getElementById("direct-dl-25545");

  const shas = {
    winSfx: "83b50361f6f85074addfc1bace4f0208dd8df6e6eb18878d2fc917e7e24bb1a8",
    win: "fbdbbf7ca491b79044657c1984fc1f0dd16ae0b96fe45c999cf67ddccb1f1a11",
    linRun: "0140d1e55532ddc9ae85de9398df9ab545e15d02cab7ad826534b06edad691b7",
    lin: "30f098bf8339ce45e0b08da72f76a04eaf5d1326ddb5435d32c7ddc53edf54f0",
    src: "d209c8092754908601abdf1a3b44abc6d8e772a2e2b8908ca914194ab6ee3817",
  };

  wireCopy("copy-win-sha", "Windows Portable ZIP", () => shas.win, feedbackEl);
  wireCopy("copy-win-sfx-sha", "Windows Setup Installer (.exe)", () => shas.winSfx, feedbackEl);
  wireCopy("copy-lin-sha", "Linux One-Click (.run)", () => shas.linRun || shas.lin, feedbackEl);
  wireCopy("copy-src-sha", "Source", () => shas.src, feedbackEl);

  fetch("/api/update/manifest.json", { cache: "no-store" })
    .then((res) => {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return res.json();
    })
    .then((data) => {
      const ver = String(data.version || "4.0.2");
      const plats = data.platforms || {};
      if (dot) dot.classList.add("ok");
      if (text) {
        text.textContent = `OwlManager76 v${ver} is ready to download`;
      }

      if (plats.windows) {
        applyArtifact(
          plats.windows,
          "dl-win-btn",
          "dl-win-label",
          "dl-win-meta",
          "copy-win-sha",
          `Download Windows Portable ZIP v${ver}`,
          shas,
          "win"
        );
      }
      if (plats.windows_sfx) {
        const wsBtn = document.getElementById("dl-win-sfx-btn");
        const wsLbl = document.getElementById("dl-win-sfx-label");
        const wsCopy = document.getElementById("copy-win-sfx-sha");
        const wsUrl = String(plats.windows_sfx.url || "");
        if (wsBtn && wsUrl.startsWith("/downloads/")) {
          wsBtn.setAttribute("href", wsUrl);
          wsBtn.setAttribute("download", wsUrl.split("/").pop() || "OwlManager76-windows-installer.exe");
        }
        if (wsLbl) {
          const sz = plats.windows_sfx.size_bytes ? formatBytes(plats.windows_sfx.size_bytes) : "";
          wsLbl.textContent = `Windows Setup Installer (.exe${sz ? `, ${sz}` : ""})`;
        }
        if (plats.windows_sfx.sha256) {
          shas.winSfx = String(plats.windows_sfx.sha256);
          if (wsCopy) wsCopy.disabled = false;
        }
      }

      if (plats.linux_run) {
        applyArtifact(
          plats.linux_run,
          "dl-lin-run-btn",
          "dl-lin-run-label",
          "dl-lin-meta",
          "copy-lin-sha",
          `Download Linux One-Click v${ver}`,
          shas,
          "linRun"
        );
      }
      if (plats.linux) {
        const lBtn = document.getElementById("dl-lin-btn");
        const lLbl = document.getElementById("dl-lin-label");
        const lUrl = String(plats.linux.url || "");
        if (lBtn && lUrl.startsWith("/downloads/")) {
          lBtn.setAttribute("href", lUrl);
          lBtn.setAttribute("download", lUrl.split("/").pop() || "OwlManager76-linux.tar.gz");
        }
        if (lLbl) {
          const sz = plats.linux.size_bytes ? ` (${formatBytes(plats.linux.size_bytes)})` : "";
          lLbl.textContent = `Portable .tar.gz${sz}`;
        }
        if (plats.linux.sha256) shas.lin = String(plats.linux.sha256);
      }

      applyArtifact(
        plats.source || { url: data.url, sha256: data.sha256, size_bytes: data.size_bytes },
        "dl-src-btn",
        "dl-src-label",
        "dl-src-meta",
        "copy-src-sha",
        `Download Source v${ver}`,
        shas,
        "src"
      );

      if (notesEl) {
        const pub = data.published_at ? String(data.published_at).slice(0, 10) : "";
        const changelog = String(data.changelog || "").replace(/^v[\d.]+:\s*/i, "");
        notesEl.textContent = [`v${ver}${pub ? ` (${pub})` : ""}`, changelog].filter(Boolean).join(" — ");
      }

      const winUrl = (plats.windows && plats.windows.url) || (plats.windows_sfx && plats.windows_sfx.url) || data.url || "";
      if (winUrl && String(winUrl).startsWith("/downloads/")) {
        if (m1) m1.setAttribute("href", `http://45.86.155.77:25555${winUrl}`);
        if (m2) m2.setAttribute("href", `http://45.86.155.77:25545${winUrl}`);
      }
    })
    .catch(() => {
      if (dot) dot.classList.add("err");
      if (text) text.textContent = "Release details are offline — v4.0.2 downloads are available";
    });
}

function init() {
  initNav();
  initWorkbenchTabs();
  initDistroTabs();
  initCommandCopy();
  initOsHighlight();
  initManifest();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
