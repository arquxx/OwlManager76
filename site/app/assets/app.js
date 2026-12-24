"use strict";

// Texts go through t(): the Polish page loads /app/assets/pl.js, the English page shows them as written.
const { t, numberLocale } = window.OwlLang;

const STORAGE_KEY = "owlmanager76_web_profiles_v1";
const SNAPSHOTS_KEY = "owlmanager76_web_snapshots_v1";
const THEME_KEY = "owlmanager76_web_theme_v1";
const MODE_KEY = "owlmanager76_web_mode_v1";
const MAX_SNAPSHOTS = 20;

const EDITION_META = {
  steam: { label: "Steam / Linux", custom: "Fallout76Custom.ini", prefs: "Fallout76Prefs.ini" },
  gamepass: { label: "Game Pass", custom: "Project76Custom.ini", prefs: "Project76Prefs.ini" },
  pts: { label: "PTS", custom: "Fallout76Custom.ini", prefs: "Fallout76Prefs.ini" },
};

const VALID_THEMES = new Set(["vault", "mojave", "amoled", "light"]);

const SHADOW_PRESETS = {
  keep: null,
  low: { iShadowMapResolution: "1024", fShadowDistance: "20000", fDirShadowDistance: "20000" },
  balanced: { iShadowMapResolution: "2048", fShadowDistance: "60000", fDirShadowDistance: "60000" },
  high: { iShadowMapResolution: "2048", fShadowDistance: "90000", fDirShadowDistance: "90000" },
  ultra: { iShadowMapResolution: "4096", fShadowDistance: "120000", fDirShadowDistance: "120000" },
};

const RES_PRESETS = {
  "1280x720": [1280, 720],
  "1600x900": [1600, 900],
  "1920x1080": [1920, 1080],
  "2560x1080": [2560, 1080],
  "2560x1440": [2560, 1440],
  "3440x1440": [3440, 1440],
  "3840x2160": [3840, 2160],
};

const TOGGLE_DEFS = [
  { id: "skip_intro", target: "custom", sec: "General", key: "sIntroSequence", on: "", off: "BGSLogo.bik", title: t("Skip Intro"), desc: t("Jump straight to menu (Custom)") },
  { id: "vsync_off", target: "prefs", sec: "Display", key: "iPresentInterval", on: "0", off: "1", title: t("Uncap FPS"), desc: t("Set iPresentInterval=0; cap in GPU or DXVK (Prefs)") },
  { id: "grass_off", target: "custom", sec: "Grass", key: "bAllowCreateGrass", on: "0", off: "1", title: t("Less Grass"), desc: t("Cleaner ground and higher FPS") },
  { id: "dof_off", target: "custom", sec: "ImageSpace", key: "bDoDepthOfField", on: "0", off: "1", title: t("Sharp Focus"), desc: t("Disable distant depth-of-field blur") },
  { id: "mb_off", target: "custom", sec: "ImageSpace", key: "bMBEnable", on: "0", off: "1", title: t("No Motion Blur"), desc: t("Crisper camera turns") },
  { id: "flare_off", target: "custom", sec: "ImageSpace", key: "bLensFlare", on: "0", off: "1", title: t("No Glare"), desc: t("Disable lens flare") },
  { id: "blood_off", target: "custom", sec: "ScreenSplatter", key: "bBloodSplatterEnabled", on: "0", off: "1", title: t("Clean Screen"), desc: t("Disable screen splatter") },
  { id: "raw_mouse", target: "custom", sec: "Controls", key: "bMouseAcceleration", on: "0", off: "1", title: t("Raw Mouse Aim"), desc: t("Disable mouse acceleration") },
  { id: "quickboy", target: "custom", sec: "Pipboy", key: "bQuickboyMode", on: "1", off: "0", title: t("Quick Pip-Boy"), desc: t("Transparent wrist overlay") },
  { id: "freecam", target: "custom", sec: "Workshop", key: "bWorkshopStartInFreeCamera", on: "1", off: "0", title: t("Free Build Cam"), desc: t("Start CAMP build mode in free camera") },
];

const OUTDATED_PATTERNS = [
  { key: "sfe", note: t("SFE is often stale across game updates; confirm compatibility before keeping it.") },
  { key: "perkloadout", note: t("Perk Loadout Manager is redundant since official SPECIAL loadouts were added.") },
  { key: "glowingitems", note: t("Older glowing items packs may be unmaintained for 2+ years.") },
  { key: "recipesandplansglow", note: t("Older recipes/plans glow packs may be outdated; prefer tagged sorting mods.") },
];

const SAMPLE_BA2 = [
  "TexLite_1K.ba2",
  "BetterFishing.ba2",
  "UniMap.ba2",
  "HUDModLoader.ba2",
  "VATSPriority.ba2",
  "QuickDraw76.ba2",
  "InventOmaticStash-UO.ba2",
  "BetterInventory-UO.ba2",
];

function makeId() {
  return Math.random().toString(16).slice(2, 10);
}

function deepClone(obj) {
  return JSON.parse(JSON.stringify(obj || {}));
}

function createProfile(name, edition = "steam", seed = null) {
  return {
    id: makeId(),
    name: String(name || "Steam Main"),
    edition: EDITION_META[edition] ? edition : "steam",
    customSections: seed ? deepClone(seed.customSections) : {},
    prefsSections: seed ? deepClone(seed.prefsSections) : {},
    fov: seed ? Number(seed.fov || 95) : 95,
    shadow: seed ? String(seed.shadow || "keep") : "keep",
    resPreset: seed ? String(seed.resPreset || "keep") : "keep",
    resW: seed ? Number(seed.resW || 1920) : 1920,
    resH: seed ? Number(seed.resH || 1080) : 1080,
    winMode: seed ? String(seed.winMode || "keep") : "keep",
    aniso: seed ? String(seed.aniso || "keep") : "keep",
  };
}

const state = {
  profiles: [createProfile("Steam Main", "steam")],
  activeProfileId: "",
  snapshots: [],
  auditTarget: "custom",
  auditSort: { col: "section", dir: 1 },
  presets: [],
  rules: {},
  notes: { kinds: {}, sources: {}, notes: {} },
  featuredMods: [],
  selectedModIds: new Set(),
  modCategory: "ALL",
  linuxHelpers: null,
  toggles: {},
};
state.activeProfileId = state.profiles[0].id;

function activeProfile() {
  return state.profiles.find((p) => p.id === state.activeProfileId) || state.profiles[0];
}

function editionMeta(ed) {
  return EDITION_META[ed] || EDITION_META.steam;
}

function el(tag, attrs, text) {
  const node = document.createElement(tag);
  if (attrs) {
    Object.entries(attrs).forEach(([k, v]) => {
      if (k === "class") node.className = v;
      else if (k === "hidden") node.hidden = Boolean(v);
      else if (k === "checked") node.checked = Boolean(v);
      else if (k === "disabled") node.disabled = Boolean(v);
      else if (k === "selected") node.selected = Boolean(v);
      else node.setAttribute(k, String(v));
    });
  }
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function toast(msg) {
  const node = document.getElementById("toast");
  if (node) node.textContent = msg;
}

function copyText(value, successMsg) {
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    navigator.clipboard.writeText(value).then(() => toast(successMsg)).catch(() => {
      toast(t("Clipboard unavailable — select and copy manually."));
    });
  } else {
    toast(t("Clipboard unavailable — select and copy manually."));
  }
}

function downloadText(filename, content, mime = "text/plain;charset=utf-8") {
  const blob = new Blob([content], { type: mime });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  window.setTimeout(() => {
    URL.revokeObjectURL(a.href);
    a.remove();
  }, 250);
}

/* Theme & Mode */
function applyTheme(name) {
  const safe = VALID_THEMES.has(name) ? name : "vault";
  if (safe === "vault") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", safe);
  const sel = document.getElementById("theme-select");
  if (sel) sel.value = safe;
  try {
    localStorage.setItem(THEME_KEY, safe);
  } catch (_err) {
    // Ignore storage errors
  }
}

function applyMode(mode) {
  const safe = mode === "advanced" ? "advanced" : "easy";
  document.body.setAttribute("data-mode", safe);
  const easyBtn = document.getElementById("mode-easy");
  const advBtn = document.getElementById("mode-advanced");
  if (easyBtn) {
    easyBtn.classList.toggle("is-active", safe === "easy");
    easyBtn.setAttribute("aria-pressed", safe === "easy" ? "true" : "false");
  }
  if (advBtn) {
    advBtn.classList.toggle("is-active", safe === "advanced");
    advBtn.setAttribute("aria-pressed", safe === "advanced" ? "true" : "false");
  }
  try {
    localStorage.setItem(MODE_KEY, safe);
  } catch (_err) {
    // Ignore storage errors
  }
}

/* Storage: Profiles & Snapshots */
function sanitizeProfile(raw) {
  const p = raw && typeof raw === "object" ? raw : {};
  return {
    ...createProfile(p.name, p.edition),
    id: typeof p.id === "string" && p.id ? p.id : makeId(),
    name: typeof p.name === "string" && p.name.trim() ? p.name.trim() : "Profile",
    edition: EDITION_META[p.edition] ? p.edition : "steam",
    customSections: p.customSections && typeof p.customSections === "object" ? deepClone(p.customSections) : {},
    prefsSections: p.prefsSections && typeof p.prefsSections === "object" ? deepClone(p.prefsSections) : {},
    fov: Number.isFinite(Number(p.fov)) ? Math.max(70, Math.min(120, Number(p.fov))) : 95,
    shadow: typeof p.shadow === "string" ? p.shadow : "keep",
    resPreset: typeof p.resPreset === "string" ? p.resPreset : "keep",
    resW: Number.isFinite(Number(p.resW)) ? Math.max(640, Math.min(7680, Number(p.resW))) : 1920,
    resH: Number.isFinite(Number(p.resH)) ? Math.max(480, Math.min(4320, Number(p.resH))) : 1080,
    winMode: typeof p.winMode === "string" ? p.winMode : "keep",
    aniso: typeof p.aniso === "string" ? p.aniso : "keep",
  };
}

function loadStorage() {
  try {
    const savedTheme = localStorage.getItem(THEME_KEY);
    if (savedTheme && VALID_THEMES.has(savedTheme)) applyTheme(savedTheme);
    const savedMode = localStorage.getItem(MODE_KEY);
    applyMode(savedMode === "advanced" ? "advanced" : "easy");

    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed.profiles) && parsed.profiles.length > 0) {
        state.profiles = parsed.profiles.map(sanitizeProfile);
        const exists = state.profiles.some((p) => p.id === parsed.activeProfileId);
        state.activeProfileId = exists ? parsed.activeProfileId : state.profiles[0].id;
      }
    }

    const rawSnaps = localStorage.getItem(SNAPSHOTS_KEY);
    if (rawSnaps) {
      const snaps = JSON.parse(rawSnaps);
      if (Array.isArray(snaps)) state.snapshots = snaps.slice(0, MAX_SNAPSHOTS);
    }
  } catch (_err) {
    // Keep clean defaults if localStorage is blocked or corrupt
  }
}

function persistProfiles(silent = false) {
  const statusEl = document.getElementById("profile-save-status");
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
      activeProfileId: state.activeProfileId,
      profiles: state.profiles,
    }));
    const p = activeProfile();
    if (statusEl) statusEl.textContent = t("Saved locally ({name})", { name: p.name });
    if (!silent) toast(t("Saved profile \"{name}\" ({edition}).", { name: p.name, edition: editionMeta(p.edition).label }));
    return true;
  } catch (err) {
    if (statusEl) statusEl.textContent = t("Save failed: {err}", { err });
    toast(t("Could not save profile: {err}", { err }));
    return false;
  }
}

function persistSnapshots() {
  try {
    localStorage.setItem(SNAPSHOTS_KEY, JSON.stringify(state.snapshots.slice(0, MAX_SNAPSHOTS)));
  } catch (_err) {
    // Ignore storage quota errors
  }
}

function takeSnapshot(reason) {
  const p = activeProfile();
  const snap = {
    id: makeId(),
    createdAt: new Date().toISOString(),
    reason: String(reason || t("Manual snapshot")),
    profileName: p.name,
    edition: p.edition,
    customCount: countKeys(p.customSections),
    prefsCount: countKeys(p.prefsSections),
    profileData: deepClone(p),
  };
  state.snapshots.unshift(snap);
  state.snapshots = state.snapshots.slice(0, MAX_SNAPSHOTS);
  persistSnapshots();
  renderSnapshots();
}

/* INI helpers */
function parseIni(raw) {
  const clean = String(raw || "").replace(/^\uFEFF/, "");
  const sections = {};
  let current = "";
  for (const lineRaw of clean.split(/\r?\n/)) {
    const line = lineRaw.trim();
    if (!line || line.startsWith(";") || line.startsWith("#")) continue;
    if (line.startsWith("[") && line.endsWith("]")) {
      current = line.slice(1, -1).trim();
      if (current && !sections[current]) sections[current] = {};
      continue;
    }
    const eq = lineRaw.indexOf("=");
    if (eq > 0 && current) {
      const k = lineRaw.slice(0, eq).trim();
      const v = lineRaw.slice(eq + 1).trim();
      if (!sections[current]) sections[current] = {};
      sections[current][k] = v;
    }
  }
  return sections;
}

function getTargetSections(target) {
  const p = activeProfile();
  return target === "prefs" ? p.prefsSections : p.customSections;
}

function setIniValue(target, secName, keyName, value) {
  const sections = getTargetSections(target);
  const lowSec = secName.toLowerCase();
  const realSec = Object.keys(sections).find((s) => s.toLowerCase() === lowSec) || secName;
  if (!sections[realSec]) sections[realSec] = {};
  const lowKey = keyName.toLowerCase();
  const realKey = Object.keys(sections[realSec]).find((k) => k.toLowerCase() === lowKey) || keyName;
  sections[realSec][realKey] = String(value);
}

function getIniValue(target, secName, keyName, fallback = "") {
  const sections = getTargetSections(target);
  const lowSec = secName.toLowerCase();
  const realSec = Object.keys(sections).find((s) => s.toLowerCase() === lowSec);
  if (!realSec) return fallback;
  const obj = sections[realSec];
  const realKey = Object.keys(obj).find((k) => k.toLowerCase() === keyName.toLowerCase());
  return realKey !== undefined ? obj[realKey] : fallback;
}

function mergeSections(target, incoming) {
  for (const [sec, kv] of Object.entries(incoming || {})) {
    for (const [k, v] of Object.entries(kv || {})) {
      setIniValue(target, sec, k, v);
    }
  }
}

function countKeys(sections) {
  return Object.values(sections || {}).reduce((acc, kv) => acc + Object.keys(kv || {}).length, 0);
}

function serializeSections(target) {
  const p = activeProfile();
  const meta = editionMeta(p.edition);
  const fname = target === "prefs" ? meta.prefs : meta.custom;
  const sections = getTargetSections(target);
  const lines = [
    "; Generated locally by OwlManager76 Web Studio (https://f76.online/app/)",
    `; Profile: ${p.name} [${meta.label}]`,
    `; Target: ${fname}`,
    "",
  ];
  const secNames = Object.keys(sections).sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()));
  for (const sec of secNames) {
    const kv = sections[sec];
    const keys = Object.keys(kv).sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()));
    if (!keys.length) continue;
    lines.push(`[${sec}]`);
    for (const k of keys) lines.push(`${k}=${kv[k]}`);
    lines.push("");
  }
  return lines.join("\r\n");
}

/* Setting explanations. Built by scripts/build_studio_data.py, each one names its source. */
function noteFor(sec, key) {
  return state.notes.notes[`${sec.toLowerCase()}.${key.toLowerCase()}`] || null;
}

function noteText(sec, key) {
  const note = noteFor(sec, key);
  if (!note) return "";
  const parts = [t(note.text)];
  if (note.listed_in) parts.push(t("The source lists it under [{section}], so in this section it may do nothing.", { section: note.listed_in }));
  if (note.no_effect) parts.push(`${t("Probably does nothing")}.`);
  return parts.join(" ");
}

function sourceLink(id) {
  const src = state.notes.sources[id];
  const kind = state.notes.kinds[src.kind];
  const link = el("a", { class: "note-source", href: src.url, target: "_blank", rel: "noopener noreferrer", title: t(kind.hint) }, src.title);
  const line = el("span", { class: "note-source-line" }, `${t(kind.label)}: `);
  line.appendChild(link);
  return line;
}

/** Fill a node with what a setting does, any warning, and the page that says so. */
function appendNote(node, sec, key) {
  const note = noteFor(sec, key);
  if (!note) {
    node.appendChild(el("span", { class: "note-none" }, t("We found no reliable source that says what this setting does.")));
    return;
  }
  node.appendChild(el("span", { class: "note-text" }, noteText(sec, key)));
  if (note.caution) node.appendChild(el("span", { class: "note-caution" }, `⚠ ${t(note.caution)}`));
  node.appendChild(sourceLink(note.source));
  if (note.caution_source && note.caution_source !== note.source) node.appendChild(sourceLink(note.caution_source));
}

function evaluateRule(sec, key, val) {
  const r = state.rules[`${sec.toLowerCase()}.${key.toLowerCase()}`];
  const desc = noteText(sec, key);
  if (!r) return { status: "CUSTOM", rec: "—", desc, rule: null };
  const s = String(val ?? "").trim();
  const num = parseFloat(s.replace(/f$/i, ""));
  let ok = true;
  const isDefault = s.toLowerCase() === String(r.default ?? "").toLowerCase();
  if (r.kind === "eq") ok = s.toLowerCase() === String(r.target ?? "").toLowerCase();
  else if (r.kind === "empty") ok = s === "";
  else if (r.kind === "nonempty") ok = s !== "";
  else if (r.kind === "range" && !Number.isNaN(num)) {
    if (r.min_val !== null && num < r.min_val) ok = false;
    if (r.max_val !== null && num > r.max_val) ok = false;
  } else if (r.kind === "range" && Number.isNaN(num)) {
    ok = false;
  } else if (r.kind === "min" && !Number.isNaN(num) && r.min_val !== null) {
    ok = num >= r.min_val;
  } else if (r.kind === "max" && !Number.isNaN(num) && r.max_val !== null) {
    ok = num <= r.max_val;
  } else if (r.kind === "info") {
    return { status: "OPTIMAL", rec: t(r.recommended), desc, rule: r };
  }

  let status = "OPTIMAL";
  if (!ok) status = r.risk_if_ne ? "RISK" : "WARN";
  else if (isDefault && r.kind !== "eq") status = "DEFAULT";
  return { status, rec: t(r.recommended), desc, rule: r };
}

function computeSafeFix(sec, key, currentVal, rule) {
  if (!rule) return null;
  const lk = key.toLowerCase();
  if (lk === "isize w" || lk === "isize h") return null;
  if (rule.kind === "eq") return String(rule.target ?? "");
  if (rule.kind === "empty") return "";
  if (rule.kind === "max" && rule.max_val !== null) return String(rule.max_val);
  if (rule.kind === "range") {
    const num = parseFloat(String(currentVal ?? "").replace(/f$/i, ""));
    if (!Number.isNaN(num)) {
      if (rule.min_val !== null && num < rule.min_val) return String(rule.min_val);
      if (rule.max_val !== null && num > rule.max_val) return String(rule.max_val);
    } else if (rule.min_val !== null) {
      return String(rule.min_val);
    }
  }
  return null;
}

/* BA2 Load Order */
function parseBa2List(rawInput) {
  const text = String(rawInput || "")
    .replace(/sResourceIndexFileList\s*=/gi, ",")
    .replace(/[\r\n;]+/g, ",");
  const seen = new Set();
  const out = [];
  for (const part of text.split(",")) {
    const clean = part.trim();
    if (!clean) continue;
    const low = clean.toLowerCase();
    if (seen.has(low)) continue;
    seen.add(low);
    out.push(clean);
  }
  return out;
}

function getBa2List() {
  return parseBa2List(getIniValue("custom", "Archive", "sResourceIndexFileList", ""));
}

function setBa2List(items) {
  const deduped = parseBa2List(items.join(","));
  setIniValue("custom", "Archive", "sResourceIndexFileList", deduped.join(","));
  persistProfiles(true);
  renderBa2();
  renderAudit();
  updateSummary();
}

function renderBa2() {
  const inv = getIniValue("custom", "Archive", "bInvalidateOlderFiles", "");
  const dirs = getIniValue("custom", "Archive", "sResourceDataDirsFinal", "__MISSING__");
  const chips = document.getElementById("archive-health-chips");
  if (chips) {
    const invOk = inv === "1";
    const dirsOk = dirs === "";
    chips.replaceChildren(
      el("span", { class: `stat-chip ${invOk ? "st-OPTIMAL" : "st-RISK"}` }, invOk ? `bInvalidateOlderFiles=1 (${t("OK")})` : `bInvalidateOlderFiles=${inv || t("(missing)")} (${t("RISK")})`),
      el("span", { class: `stat-chip ${dirsOk ? "st-OPTIMAL" : "st-RISK"}` }, dirsOk ? `sResourceDataDirsFinal= (${t("OK")})` : `sResourceDataDirsFinal=${dirs === "__MISSING__" ? t("(missing)") : dirs} (${t("RISK")})`)
    );
  }

  const items = getBa2List();
  const listEl = document.getElementById("ba2-list");
  const warnEl = document.getElementById("ba2-warnings");
  const previewEl = document.getElementById("ba2-line-preview");

  if (previewEl) {
    previewEl.textContent = `sResourceIndexFileList=${items.join(",")}`;
  }

  const foundWarnings = [];
  if (listEl) {
    listEl.replaceChildren();
    if (items.length === 0) {
      listEl.appendChild(el("li", { class: "ba2-empty" }, t("No BA2 archives listed yet. Add an archive name or paste your sResourceIndexFileList line above.")));
    } else {
      items.forEach((name, idx) => {
        const low = name.toLowerCase();
        const hit = OUTDATED_PATTERNS.find((pat) => low.includes(pat.key));
        if (hit && !foundWarnings.includes(hit.note)) foundWarnings.push(hit.note);

        const li = el("li", { class: "ba2-item" });
        const nameWrap = el("div", { class: "ba2-name-wrap" });
        nameWrap.appendChild(el("span", { class: "ba2-name" }, name));
        if (hit) {
          nameWrap.appendChild(el("span", { class: "stat-chip st-WARN" }, t("Review age")));
        }
        li.appendChild(nameWrap);

        const acts = el("div", { class: "btn-row" });
        const upBtn = el("button", { type: "button", class: "btn btn-ghost btn-sm", disabled: idx === 0, "aria-label": t("Move {name} up", { name }) }, t("Up"));
        upBtn.addEventListener("click", () => {
          const next = items.slice();
          [next[idx - 1], next[idx]] = [next[idx], next[idx - 1]];
          setBa2List(next);
        });
        const dnBtn = el("button", { type: "button", class: "btn btn-ghost btn-sm", disabled: idx === items.length - 1, "aria-label": t("Move {name} down", { name }) }, t("Down"));
        dnBtn.addEventListener("click", () => {
          const next = items.slice();
          [next[idx], next[idx + 1]] = [next[idx + 1], next[idx]];
          setBa2List(next);
        });
        const rmBtn = el("button", { type: "button", class: "btn btn-danger btn-sm", "aria-label": t("Remove {name}", { name }) }, t("Remove"));
        rmBtn.addEventListener("click", () => {
          const next = items.filter((_, i) => i !== idx);
          setBa2List(next);
          toast(t("Removed {name} from BA2 load order.", { name }));
        });
        acts.append(upBtn, dnBtn, rmBtn);
        li.appendChild(acts);
        listEl.appendChild(li);
      });
    }
  }

  if (warnEl) {
    if (foundWarnings.length > 0) {
      warnEl.hidden = false;
      warnEl.textContent = foundWarnings.join(" ");
    } else {
      warnEl.hidden = true;
      warnEl.textContent = "";
    }
  }
}

/* Rendering */
function renderProfileBar() {
  const p = activeProfile();
  const meta = editionMeta(p.edition);
  const sel = document.getElementById("profile-select");
  if (sel) {
    sel.replaceChildren();
    for (const prof of state.profiles) {
      const opt = el("option", { value: prof.id, selected: prof.id === p.id }, `${prof.name} [${editionMeta(prof.edition).label}]`);
      sel.appendChild(opt);
    }
  }
  const nm = document.getElementById("profile-name-input");
  if (nm && document.activeElement !== nm) nm.value = p.name;

  const targets = document.getElementById("profile-ini-targets");
  if (targets) targets.textContent = `${meta.custom} + ${meta.prefs}`;

  const pBadge = document.getElementById("prefs-target-badge");
  if (pBadge) pBadge.textContent = t("Writes to {file}", { file: meta.prefs });

  document.querySelectorAll("[data-edition]").forEach((b) => {
    const active = b.dataset.edition === p.edition;
    b.classList.toggle("is-active", active);
    b.setAttribute("aria-pressed", active ? "true" : "false");
  });

  const aCust = document.getElementById("audit-tgt-custom");
  const aPrefs = document.getElementById("audit-tgt-prefs");
  if (aCust) {
    const isC = state.auditTarget === "custom";
    aCust.textContent = meta.custom;
    aCust.classList.toggle("is-active", isC);
    aCust.setAttribute("aria-pressed", isC ? "true" : "false");
  }
  if (aPrefs) {
    const isP = state.auditTarget === "prefs";
    aPrefs.textContent = meta.prefs;
    aPrefs.classList.toggle("is-active", isP);
    aPrefs.setAttribute("aria-pressed", isP ? "true" : "false");
  }
  const aDl = document.getElementById("btn-audit-download");
  if (aDl) aDl.textContent = t("Download {file}", { file: state.auditTarget === "prefs" ? meta.prefs : meta.custom });
}

function updateSummary() {
  const p = activeProfile();
  const meta = editionMeta(p.edition);
  const cCnt = countKeys(p.customSections);
  const pCnt = countKeys(p.prefsSections);
  const sum = document.getElementById("export-summary");
  const dlC = document.getElementById("btn-download-ini");
  const dlP = document.getElementById("btn-download-prefs");
  if (sum) sum.textContent = t("{name} — {custom}: {count} keys, {prefs}: {count2} keys", { name: p.name, custom: meta.custom, count: cCnt, prefs: meta.prefs, count2: pCnt });
  if (dlC) dlC.textContent = t("Download {file}", { file: meta.custom });
  if (dlP) dlP.textContent = t("Download {file}", { file: meta.prefs });
}

function syncControlsFromProfile() {
  const p = activeProfile();

  const wStr = getIniValue("prefs", "Display", "iSize W", "");
  const hStr = getIniValue("prefs", "Display", "iSize H", "");
  const wi = parseInt(parseFloat(wStr), 10);
  const hi = parseInt(parseFloat(hStr), 10);
  if (!Number.isNaN(wi) && !Number.isNaN(hi)) {
    p.resW = Math.max(640, Math.min(7680, wi));
    p.resH = Math.max(480, Math.min(4320, hi));
    const key = `${p.resW}x${p.resH}`;
    p.resPreset = RES_PRESETS[key] ? key : "custom";
  }
  const resSel = document.getElementById("res-preset");
  const resW = document.getElementById("res-w");
  const resH = document.getElementById("res-h");
  if (resSel) resSel.value = p.resPreset || "keep";
  if (resW) resW.value = String(p.resW || 1920);
  if (resH) resH.value = String(p.resH || 1080);

  const fs = getIniValue("prefs", "Display", "bFull Screen", "");
  const bl = getIniValue("prefs", "Display", "bBorderless", "");
  if (fs === "1") p.winMode = "fullscreen";
  else if (bl === "1") p.winMode = "borderless";
  else if (fs === "0" && bl === "0") p.winMode = "windowed";
  const wmSel = document.getElementById("win-mode");
  if (wmSel) wmSel.value = p.winMode || "keep";

  const an = getIniValue("prefs", "Display", "iMaxAnisotropy", "");
  if (["2", "4", "8", "16"].includes(an)) p.aniso = an;
  const anSel = document.getElementById("aniso-mode");
  if (anSel) anSel.value = p.aniso || "keep";

  const fovRaw = getIniValue("custom", "Display", "fDefaultWorldFOV", "")
    || getIniValue("custom", "Camera", "DefaultWorldFOV", "")
    || getIniValue("prefs", "Display", "fDefaultWorldFOV", String(p.fov || 95));
  const parsedFov = parseInt(parseFloat(fovRaw), 10);
  if (!Number.isNaN(parsedFov)) p.fov = Math.max(70, Math.min(120, parsedFov));
  const sl = document.getElementById("fov-slider");
  const lv = document.getElementById("fov-val");
  if (sl) sl.value = String(p.fov);
  if (lv) lv.textContent = `${p.fov}°`;

  document.querySelectorAll("#shadow-pills .pill-btn").forEach((b) => {
    b.classList.toggle("is-active", b.dataset.shadow === (p.shadow || "keep"));
  });

  for (const def of TOGGLE_DEFS) {
    const other = def.target === "prefs" ? "custom" : "prefs";
    let cur = getIniValue(def.target, def.sec, def.key, "__MISSING__");
    if (cur === "__MISSING__") cur = getIniValue(other, def.sec, def.key, "__MISSING__");
    state.toggles[def.id] = cur === def.on;
  }

  renderProfileBar();
  renderToggles();
  renderBa2();
  renderAudit();
  renderSnapshots();
  updateSummary();
}

// Screen size, position and graphics card belong to the PC, so a preset never changes them.
const PC_KEYS = new Set(["isize w", "isize h", "ilocation x", "ilocation y", "sd3ddevice"]);

function presetTarget(pr) {
  return pr.id.includes("prefs") ? "prefs" : "custom";
}

function presetChanges(pr) {
  const target = presetTarget(pr);
  const rows = [];
  for (const [sec, kv] of Object.entries(pr.sections)) {
    for (const [key, after] of Object.entries(kv)) {
      if (PC_KEYS.has(key.toLowerCase())) continue;
      const before = getIniValue(target, sec, key, null);
      rows.push({ sec, key, before, after, note: noteFor(sec, key), changes: before !== after });
    }
  }
  // Warnings first, then what we can explain, then the settings without a source
  const rank = (row) => (row.note ? (row.note.caution ? 0 : 1) : 2);
  return rows.sort((a, b) => rank(a) - rank(b) || a.sec.localeCompare(b.sec) || a.key.localeCompare(b.key));
}

function applyPreset(pr, rows) {
  const target = presetTarget(pr);
  const title = t(pr.title);
  const changing = rows.filter((row) => row.changes);
  takeSnapshot(t("Before preset: {title}", { title }));
  for (const row of changing) setIniValue(target, row.sec, row.key, row.after);
  persistProfiles(true);
  syncControlsFromProfile();
  const meta = editionMeta(activeProfile().edition);
  toast(t("{title} is in your profile. Next: download {file} and put it in your Fallout 76 settings folder. To go back, restore the snapshot in Backups.", { title, file: target === "prefs" ? meta.prefs : meta.custom }));
}

function presetValue(value) {
  if (value === null) return t("not set");
  return value === "" ? t("empty") : value;
}

/** Show what a preset does and every setting it changes. Nothing changes until Apply is pressed. */
function openPresetDialog(pr) {
  const title = t(pr.title);
  const rows = presetChanges(pr);
  const changing = rows.filter((row) => row.changes);
  const explained = changing.filter((row) => row.note).length;
  const dlg = el("dialog", { class: "preset-dialog", "aria-labelledby": "preset-dialog-title" });

  const head = el("div", { class: "preset-dialog-head" });
  head.appendChild(el("h2", { id: "preset-dialog-title" }, title));
  head.appendChild(el("p", null, t(pr.description)));
  head.appendChild(el("p", { class: "muted small" }, t("Good for: {who}", { who: t(pr.good_for) })));

  const body = el("div", { class: "preset-dialog-body" });
  const cards = el("div", { class: "preset-facts" });
  for (const [name, lines] of [[t("What it does"), pr.effects], [t("Before you apply"), pr.know]]) {
    const box = el("section");
    box.appendChild(el("h3", null, name));
    const ul = el("ul");
    lines.forEach((line) => ul.appendChild(el("li", null, t(line))));
    box.appendChild(ul);
    cards.appendChild(box);
  }
  body.appendChild(cards);
  body.appendChild(el("p", { class: "small preset-counts" }, changing.length
    ? t("{changing} of {total} settings will change. {explained} of them are explained with a source. For the other {rest} we found none.", { changing: changing.length, total: rows.length, explained, rest: changing.length - explained })
    : t("All {total} settings already have these values.", { total: rows.length })));

  const filters = {
    changing: [t("Settings that will change"), (row) => row.changes],
    caution: [t("Settings with a warning"), (row) => Boolean(row.note && row.note.caution)],
    nosource: [t("Settings without a source"), (row) => !row.note],
    all: [t("Every setting in the preset"), () => true],
  };
  const tools = el("div", { class: "preset-tools" });
  const show = el("select", { "aria-label": t("Which settings to show") });
  for (const [id, [label]] of Object.entries(filters)) show.appendChild(el("option", { value: id }, label));
  show.value = changing.length ? "changing" : "all";
  const search = el("input", { type: "search", placeholder: t("Search settings..."), "aria-label": t("Search settings...") });
  tools.append(show, search);
  body.appendChild(tools);
  const list = el("ul", { class: "preset-changes" });
  body.appendChild(list);

  const renderList = () => {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    const shown = rows.filter(filters[show.value][1]).filter((row) => {
      const hay = `${row.sec} ${row.key} ${noteText(row.sec, row.key)}`.toLowerCase();
      return words.every((word) => hay.includes(word));
    });
    list.replaceChildren();
    if (!shown.length) list.appendChild(el("li", { class: "muted" }, t("No settings to show here.")));
    for (const row of shown) {
      const li = el("li");
      const line = el("div", { class: "change-line mono" });
      line.appendChild(el("strong", null, row.key));
      line.appendChild(el("span", { class: "muted" }, `[${row.sec}]`));
      line.appendChild(el("span", { class: "change-values" }, row.changes ? `${presetValue(row.before)} → ${presetValue(row.after)}` : presetValue(row.after)));
      li.appendChild(line);
      appendNote(li, row.sec, row.key);
      list.appendChild(li);
    }
  };
  show.addEventListener("change", renderList);
  search.addEventListener("input", renderList);
  renderList();

  const foot = el("div", { class: "preset-dialog-foot" });
  foot.appendChild(el("p", { class: "small" }, changing.length
    ? t("What to do: press Apply, then download the file. A snapshot is saved first, so you can go back.")
    : t("You don't need to do anything. This preset is already in place.")));
  const cancel = el("button", { type: "button", class: "btn btn-secondary" }, t("Cancel"));
  cancel.addEventListener("click", () => dlg.close());
  const apply = el("button", { type: "button", class: "btn btn-primary", "data-action": "apply-preset", disabled: !changing.length },
    changing.length ? t("Apply {count} {count|change|changes}", { count: changing.length }) : t("Nothing to apply"));
  apply.addEventListener("click", () => {
    dlg.close();
    applyPreset(pr, rows);
  });
  foot.append(cancel, apply);

  dlg.append(head, body, foot);
  dlg.addEventListener("close", () => dlg.remove());
  document.body.appendChild(dlg);
  dlg.showModal();
}

function renderPresets() {
  const grid = document.getElementById("preset-grid");
  if (!grid) return;
  grid.replaceChildren();
  for (const pr of state.presets) {
    const cleanTitle = t(pr.title);
    const card = el("article", { class: `preset-card${pr.featured ? " is-featured" : ""}` });
    if (pr.featured) card.appendChild(el("span", { class: "tag-badge" }, t("Recommended")));
    card.appendChild(el("h3", null, cleanTitle));
    card.appendChild(el("p", { class: "small" }, t(pr.description)));
    card.appendChild(el("p", { class: "muted small" }, t("Good for: {who}", { who: t(pr.good_for) })));
    const btn = el("button", { type: "button", class: `btn ${pr.featured ? "btn-primary" : "btn-secondary"} btn-sm`, "aria-label": `${t("See changes")}: ${cleanTitle}` }, t("See changes"));
    btn.addEventListener("click", () => openPresetDialog(pr));
    card.appendChild(btn);
    grid.appendChild(card);
  }
}

function renderToggles() {
  const grid = document.getElementById("toggle-grid");
  if (!grid) return;
  grid.replaceChildren();
  for (const def of TOGGLE_DEFS) {
    const isOn = Boolean(state.toggles[def.id]);
    const card = el("div", { class: `toggle-card${isOn ? " is-on" : ""}` });
    const info = el("div", { class: "toggle-info" });
    info.appendChild(el("strong", null, def.title));
    info.appendChild(el("span", null, def.desc));
    const btn = el("button", {
      type: "button",
      class: `pill-btn${isOn ? " is-active" : ""}`,
      "aria-pressed": isOn ? "true" : "false",
      "aria-label": `${def.title}: ${isOn ? t("ON") : t("OFF")}`,
    }, isOn ? t("ON") : t("OFF"));
    btn.addEventListener("click", () => {
      const next = !Boolean(state.toggles[def.id]);
      state.toggles[def.id] = next;
      setIniValue(def.target, def.sec, def.key, next ? def.on : def.off);
      persistProfiles(true);
      renderToggles();
      renderAudit();
      updateSummary();
      toast(`${def.title}: ${next ? t("ON") : t("OFF")} (${def.target === "prefs" ? t("Prefs INI") : t("Custom INI")})`);
    });
    card.append(info, btn);
    grid.appendChild(card);
  }
}

function renderAudit() {
  const tbody = document.getElementById("audit-tbody");
  const stats = document.getElementById("audit-stats");
  if (!tbody || !stats) return;
  const sections = getTargetSections(state.auditTarget);
  const q = (document.getElementById("audit-search")?.value || "").trim().toLowerCase();
  const tokens = q ? q.split(/\s+/) : [];
  const flt = document.getElementById("audit-status-filter")?.value || "ALL";
  const counts = { OPTIMAL: 0, DEFAULT: 0, WARN: 0, RISK: 0, CUSTOM: 0 };

  const entries = [];
  for (const [sec, kv] of Object.entries(sections)) {
    for (const [k, v] of Object.entries(kv || {})) {
      const ev = evaluateRule(sec, k, v);
      counts[ev.status] = (counts[ev.status] || 0) + 1;
      if (flt === "DESCRIBED" && !ev.desc) continue;
      if (flt !== "ALL" && flt !== "DESCRIBED" && ev.status !== flt) continue;
      if (tokens.length) {
        const hay = `${sec} ${k} ${v} ${ev.status} ${t(ev.status)} ${ev.rec} ${ev.desc}`.toLowerCase();
        if (!tokens.every((tok) => hay.includes(tok))) continue;
      }
      entries.push({ sec, k, v, ev });
    }
  }

  const rank = { RISK: 0, WARN: 1, DEFAULT: 2, OPTIMAL: 3, CUSTOM: 4 };
  const { col, dir } = state.auditSort;
  entries.sort((a, b) => {
    let cmp = 0;
    if (col === "status") cmp = (rank[a.ev.status] ?? 9) - (rank[b.ev.status] ?? 9);
    else if (col === "key") cmp = a.k.toLowerCase().localeCompare(b.k.toLowerCase());
    else cmp = a.sec.toLowerCase().localeCompare(b.sec.toLowerCase());
    if (cmp === 0) cmp = a.k.toLowerCase().localeCompare(b.k.toLowerCase());
    return cmp * dir;
  });

  document.querySelectorAll(".sort-btn").forEach((btn) => {
    const th = btn.closest("th");
    if (!th) return;
    if (btn.dataset.sort === col) {
      th.setAttribute("aria-sort", dir === 1 ? "ascending" : "descending");
    } else {
      th.setAttribute("aria-sort", "none");
    }
  });

  tbody.replaceChildren();
  for (const { sec, k, v, ev } of entries) {
    const tr = el("tr");
    tr.appendChild(el("td", { class: "mono" }, sec));
    tr.appendChild(el("td", { class: "mono" }, k));
    const tdVal = el("td");
    const inp = el("input", { type: "text", class: "val-input", value: v, "aria-label": t("{section} {key} value", { section: sec, key: k }) });
    inp.addEventListener("change", () => {
      sections[sec][k] = inp.value.trim();
      persistProfiles(true);
      renderBa2();
      renderAudit();
      updateSummary();
    });
    tdVal.appendChild(inp);
    tr.appendChild(tdVal);
    tr.appendChild(el("td", null));
    tr.lastChild.appendChild(el("span", { class: `stat-chip st-${ev.status}` }, t(ev.status)));
    tr.appendChild(el("td", { class: "mono muted" }, ev.rec));
    const tdNote = el("td", { class: "small note-cell" });
    appendNote(tdNote, sec, k);
    tr.appendChild(tdNote);

    const tdAct = el("td", { class: "td-actions" });
    if (ev.status === "WARN" || ev.status === "RISK") {
      const fixVal = computeSafeFix(sec, k, v, ev.rule);
      if (fixVal !== null) {
        const fixBtn = el("button", { type: "button", class: "btn btn-secondary btn-sm", "aria-label": t("Fix {key} to recommended value", { key: k }) }, t("Fix"));
        fixBtn.addEventListener("click", () => {
          sections[sec][k] = fixVal;
          persistProfiles(true);
          renderBa2();
          renderAudit();
          updateSummary();
          toast(t("Updated [{section}] {key}={value}.", { section: sec, key: k, value: fixVal === "" ? t("(empty)") : fixVal }));
        });
        tdAct.appendChild(fixBtn);
      }
    }
    const delBtn = el("button", { type: "button", class: "btn btn-danger btn-sm", "aria-label": t("Delete {key}", { key: k }) }, t("Delete"));
    delBtn.addEventListener("click", () => {
      delete sections[sec][k];
      if (!Object.keys(sections[sec]).length) delete sections[sec];
      persistProfiles(true);
      renderBa2();
      renderAudit();
      updateSummary();
    });
    tdAct.appendChild(delBtn);
    tr.appendChild(tdAct);
    tbody.appendChild(tr);
  }

  const meta = editionMeta(activeProfile().edition);
  const activeFile = state.auditTarget === "prefs" ? meta.prefs : meta.custom;
  stats.replaceChildren(
    el("span", { class: "stat-chip" }, `${activeFile}: ${entries.length}`),
    el("span", { class: "stat-chip st-OPTIMAL" }, `${t("OPTIMAL")}: ${counts.OPTIMAL}`),
    el("span", { class: "stat-chip st-DEFAULT" }, `${t("DEFAULT")}: ${counts.DEFAULT}`),
    el("span", { class: "stat-chip st-WARN" }, `${t("WARN")}: ${counts.WARN}`),
    el("span", { class: "stat-chip st-RISK" }, `${t("RISK")}: ${counts.RISK}`),
    el("span", { class: "stat-chip st-CUSTOM" }, `${t("CUSTOM")}: ${counts.CUSTOM}`)
  );

  if (entries.length === 0) {
    const tr = el("tr");
    tr.appendChild(el("td", { colspan: "7", class: "muted" }, countKeys(sections) ? t("No settings match your filter.") : t("No {file} entries yet — apply a preset, drop a file, or add a setting above.", { file: activeFile })));
    tbody.appendChild(tr);
  }
}

function renderSnapshots() {
  const box = document.getElementById("snapshot-list");
  if (!box) return;
  box.replaceChildren();
  if (state.snapshots.length === 0) {
    box.appendChild(el("p", { class: "surface-card muted small" }, t("No snapshots saved yet. Click Save Snapshot Now or apply a preset to record your first rollback point.")));
    return;
  }
  state.snapshots.forEach((snap, idx) => {
    const card = el("article", { class: "snapshot-card" });
    const info = el("div", { class: "stack-xs" });
    const ts = snap.createdAt ? new Date(snap.createdAt).toLocaleString(numberLocale) : t("Unknown time");
    info.appendChild(el("strong", null, `${snap.reason} — ${snap.profileName}`));
    info.appendChild(el("span", { class: "muted tiny mono" }, t("{time} | {edition} | Custom: {count} keys | Prefs: {count2} keys", { time: ts, edition: editionMeta(snap.edition).label, count: snap.customCount, count2: snap.prefsCount })));
    const acts = el("div", { class: "btn-row" });
    const restoreBtn = el("button", { type: "button", class: "btn btn-secondary btn-sm" }, t("Restore"));
    restoreBtn.addEventListener("click", () => {
      const restored = sanitizeProfile(snap.profileData);
      const curIdx = state.profiles.findIndex((p) => p.id === restored.id);
      if (curIdx >= 0) state.profiles[curIdx] = restored;
      else state.profiles.push(restored);
      state.activeProfileId = restored.id;
      persistProfiles(true);
      syncControlsFromProfile();
      toast(t("Restored snapshot \"{reason}\" ({name}).", { reason: snap.reason, name: restored.name }));
    });
    const delBtn = el("button", { type: "button", class: "btn btn-danger btn-sm" }, t("Delete"));
    delBtn.addEventListener("click", () => {
      state.snapshots.splice(idx, 1);
      persistSnapshots();
      renderSnapshots();
      toast(t("Deleted local snapshot."));
    });
    acts.append(restoreBtn, delBtn);
    card.append(info, acts);
    box.appendChild(card);
  });
}

function updateSelectedModsButton() {
  const btn = document.getElementById("btn-copy-selected-mods");
  if (!btn) return;
  const n = state.selectedModIds.size;
  btn.disabled = n === 0;
  btn.textContent = t("Copy Selected URLs ({count})", { count: n });
}

function renderFeaturedMods() {
  const grid = document.getElementById("mods-grid");
  if (!grid) return;
  const q = (document.getElementById("mod-search")?.value || "").trim().toLowerCase();
  grid.replaceChildren();
  const list = state.featuredMods.filter((m) => {
    const catOk = state.modCategory === "ALL" || m.category === state.modCategory;
    if (!catOk) return false;
    if (!q) return true;
    return `${m.name} ${m.author} ${t(m.summary)} ${t(m.category)}`.toLowerCase().includes(q);
  });

  if (list.length === 0) {
    grid.appendChild(el("p", { class: "surface-card muted small" }, t("No featured mods match your search.")));
    return;
  }

  for (const m of list) {
    const selected = state.selectedModIds.has(m.mod_id);
    const card = el("article", { class: `mod-card${selected ? " is-selected" : ""}` });
    const top = el("div", { class: "mod-top" });
    const lbl = el("label", { class: "mod-select-label" });
    const cb = el("input", { type: "checkbox", checked: selected, "aria-label": t("Select {name}", { name: m.name }) });
    cb.addEventListener("change", () => {
      if (cb.checked) state.selectedModIds.add(m.mod_id);
      else state.selectedModIds.delete(m.mod_id);
      card.classList.toggle("is-selected", cb.checked);
      updateSelectedModsButton();
    });
    lbl.append(cb, el("span", null, t("Select")));
    top.append(lbl, el("span", { class: "tag-badge" }, t("Featured")));
    card.appendChild(top);

    const meta = el("div", { class: "mod-meta" });
    meta.appendChild(el("span", { class: "badge-muted" }, t(m.category)));
    meta.appendChild(el("span", { class: "badge-muted" }, t("{count:,} endorsements", { count: Number(m.endorsements) })));
    meta.appendChild(el("span", { class: "badge-muted" }, t("by {author}", { author: m.author })));
    card.appendChild(meta);

    card.appendChild(el("h3", null, m.name));
    card.appendChild(el("p", { class: "muted small" }, t(m.summary)));
    const link = el("a", {
      class: "btn btn-secondary btn-sm",
      href: `https://www.nexusmods.com/fallout76/mods/${m.mod_id}`,
      target: "_blank",
      rel: "noopener noreferrer",
    }, t("Open Nexus Mod #{id}", { id: m.mod_id }));
    card.appendChild(link);
    grid.appendChild(card);
  }
  updateSelectedModsButton();
}

function generateDxvkConf() {
  const fpsRaw = Number(document.getElementById("dxvk-fps")?.value || 120);
  const latRaw = Number(document.getElementById("dxvk-lat")?.value || 1);
  const fps = Math.max(0, Number.isFinite(fpsRaw) ? Math.trunc(fpsRaw) : 120);
  const lat = Math.max(1, Math.min(4, Number.isFinite(latRaw) ? Math.trunc(latRaw) : 1));
  const conf = [
    "# OwlManager76 — DXVK / Vulkan config for Fallout 76 (Creation Engine)",
    "# Place next to Fallout76.exe (steamapps/common/Fallout76/dxvk.conf)",
    "",
    "dxgi.syncInterval = 0",
    "d3d11.presentInterval = 0",
    `dxgi.maxFrameRate = ${fps}`,
    `d3d11.maxFrameRate = ${fps}`,
    `d3d11.maxFrameLatency = ${lat}`,
    "",
  ].join("\n");
  const pre = document.getElementById("dxvk-preview");
  if (pre) pre.textContent = conf;
  return conf;
}

function renderLinuxHelpers() {
  const box = document.getElementById("linux-commands");
  const cautionBox = document.getElementById("linux-caution-commands");
  if (!box || !state.linuxHelpers) return;
  box.replaceChildren();
  const mainRows = [
    [t("Desktop Steam Launch Options"), state.linuxHelpers.desktop_launch],
    [t("Steam Deck Launch Options"), state.linuxHelpers.deck_launch],
  ];
  for (const [label, cmd] of mainRows) {
    const wrap = el("div", { class: "cmd-row" });
    wrap.appendChild(el("strong", { class: "small" }, label));
    wrap.appendChild(el("pre", { class: "code-box" }, cmd));
    const btn = el("button", { type: "button", class: "btn btn-secondary btn-sm" }, t("Copy Command"));
    btn.addEventListener("click", () => copyText(cmd, t("Copied: {label}", { label })));
    wrap.appendChild(btn);
    box.appendChild(wrap);
  }
  if (cautionBox) {
    cautionBox.replaceChildren();
    const cautionRows = [
      [t("Apply (system-wide sysctl)"), state.linuxHelpers.split_lock_fix],
      [t("Revert"), state.linuxHelpers.split_lock_revert],
    ];
    for (const [label, cmd] of cautionRows) {
      const wrap = el("div", { class: "cmd-row" });
      wrap.appendChild(el("strong", { class: "small" }, label));
      wrap.appendChild(el("pre", { class: "code-box" }, cmd));
      const btn = el("button", { type: "button", class: "btn btn-ghost btn-sm" }, t("Copy Command"));
      btn.addEventListener("click", () => copyText(cmd, t("Copied: {label}", { label })));
      wrap.appendChild(btn);
      cautionBox.appendChild(wrap);
    }
  }
}

/* Import / Export Profile Bundles */
function exportProfilesBundle() {
  const payload = {
    schema: "owlmanager76_web_profiles_v1",
    exported_at: new Date().toISOString(),
    activeProfileId: state.activeProfileId,
    profiles: state.profiles,
  };
  downloadText("owlmanager76-profiles.json", JSON.stringify(payload, null, 2), "application/json");
  toast(t("Exported {count} profile(s) to owlmanager76-profiles.json.", { count: state.profiles.length }));
}

function importProfilesBundle(file) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    try {
      const parsed = JSON.parse(String(reader.result || ""));
      const list = Array.isArray(parsed.profiles) ? parsed.profiles : null;
      if (!list || list.length === 0) {
        toast(t("Invalid profile bundle: missing profiles array."));
        return;
      }
      takeSnapshot(t("Before profile JSON import"));
      const imported = list.map(sanitizeProfile);
      for (const np of imported) {
        const idx = state.profiles.findIndex((p) => p.id === np.id);
        if (idx >= 0) np.id = makeId();
        state.profiles.push(np);
      }
      state.activeProfileId = imported[0].id;
      persistProfiles(true);
      syncControlsFromProfile();
      toast(t("Imported {count} profile(s). Snapshot saved.", { count: imported.length }));
    } catch (err) {
      toast(t("Could not import JSON: {err}", { err }));
    }
  };
  reader.readAsText(file);
}

/* Navigation & Events */
function wireTabs() {
  const tabs = Array.from(document.querySelectorAll('.app-tab[role="tab"]'));
  function activate(tab, moveFocus) {
    tabs.forEach((t) => {
      const sel = t === tab;
      t.classList.toggle("is-active", sel);
      t.setAttribute("aria-selected", sel ? "true" : "false");
      t.setAttribute("tabindex", sel ? "0" : "-1");
      const panel = document.getElementById(t.getAttribute("aria-controls"));
      if (panel) panel.hidden = !sel;
    });
    if (moveFocus) tab.focus();
  }
  tabs.forEach((tab, idx) => {
    tab.addEventListener("click", () => activate(tab, false));
    tab.addEventListener("keydown", (e) => {
      let next = -1;
      if (e.key === "ArrowRight") next = (idx + 1) % tabs.length;
      else if (e.key === "ArrowLeft") next = (idx - 1 + tabs.length) % tabs.length;
      else if (e.key === "Home") next = 0;
      else if (e.key === "End") next = tabs.length - 1;
      if (next >= 0) {
        e.preventDefault();
        activate(tabs[next], true);
      }
    });
  });
}

function handleIniFile(file) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    takeSnapshot(t("Before importing {name}", { name: file.name }));
    const low = file.name.toLowerCase();
    const p = activeProfile();
    if (low.includes("project76")) p.edition = "gamepass";
    const target = low.includes("prefs") ? "prefs" : "custom";
    const parsed = parseIni(reader.result);
    mergeSections(target, parsed);
    state.auditTarget = target;
    persistProfiles(true);
    syncControlsFromProfile();
    const meta = editionMeta(p.edition);
    toast(t("Imported {name} into {file} locally. Snapshot saved.", { name: file.name, file: target === "prefs" ? meta.prefs : meta.custom }));
  };
  reader.readAsText(file);
}

function applyResolutionToPrefs() {
  const p = activeProfile();
  const preset = document.getElementById("res-preset")?.value || "keep";
  p.resPreset = preset;
  if (RES_PRESETS[preset]) {
    const [rw, rh] = RES_PRESETS[preset];
    p.resW = rw;
    p.resH = rh;
    document.getElementById("res-w").value = String(rw);
    document.getElementById("res-h").value = String(rh);
  }
  const wVal = Math.max(640, Math.min(7680, Number(document.getElementById("res-w")?.value || 1920)));
  const hVal = Math.max(480, Math.min(4320, Number(document.getElementById("res-h")?.value || 1080)));
  p.resW = wVal;
  p.resH = hVal;
  if (preset !== "keep") {
    setIniValue("prefs", "Display", "iSize W", wVal);
    setIniValue("prefs", "Display", "iSize H", hVal);
    persistProfiles(true);
    renderAudit();
    updateSummary();
    toast(t("Resolution set to {width}×{height} in {file}.", { width: wVal, height: hVal, file: editionMeta(p.edition).prefs }));
  }
}

async function init() {
  loadStorage();
  wireTabs();

  // Mode & Theme
  document.getElementById("mode-easy")?.addEventListener("click", () => applyMode("easy"));
  document.getElementById("mode-advanced")?.addEventListener("click", () => applyMode("advanced"));
  document.getElementById("theme-select")?.addEventListener("change", (e) => applyTheme(e.target.value));

  // Edition toggle
  document.querySelectorAll("[data-edition]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const p = activeProfile();
      p.edition = btn.dataset.edition || "steam";
      persistProfiles(true);
      renderProfileBar();
      updateSummary();
      toast(t("Profile \"{name}\" switched to {edition}.", { name: p.name, edition: editionMeta(p.edition).label }));
    });
  });

  // Profile bar controls
  document.getElementById("profile-select")?.addEventListener("change", (e) => {
    state.activeProfileId = e.target.value;
    persistProfiles(true);
    syncControlsFromProfile();
  });

  document.getElementById("profile-name-input")?.addEventListener("input", (e) => {
    activeProfile().name = e.target.value.trim() || "Profile";
    updateSummary();
  });

  document.getElementById("btn-save-profile")?.addEventListener("click", () => {
    const nm = document.getElementById("profile-name-input")?.value.trim();
    if (nm) activeProfile().name = nm;
    persistProfiles(false);
    renderProfileBar();
    updateSummary();
  });

  document.getElementById("btn-new-profile")?.addEventListener("click", () => {
    const ed = activeProfile().edition;
    const np = createProfile(`${editionMeta(ed).label} ${state.profiles.length + 1}`, ed);
    state.profiles.push(np);
    state.activeProfileId = np.id;
    persistProfiles(true);
    syncControlsFromProfile();
    toast(t("Created profile \"{name}\".", { name: np.name }));
  });

  document.getElementById("btn-clone-profile")?.addEventListener("click", () => {
    const cur = activeProfile();
    const nm = document.getElementById("profile-name-input")?.value.trim() || cur.name;
    const copy = createProfile(t("{name} Copy", { name: nm }), cur.edition, cur);
    state.profiles.push(copy);
    state.activeProfileId = copy.id;
    persistProfiles(true);
    syncControlsFromProfile();
    toast(t("Duplicated profile as \"{name}\".", { name: copy.name }));
  });

  document.getElementById("btn-del-profile")?.addEventListener("click", () => {
    if (state.profiles.length <= 1) {
      toast(t("At least one profile must remain."));
      return;
    }
    const removed = activeProfile();
    takeSnapshot(t("Before deleting profile {name}", { name: removed.name }));
    state.profiles = state.profiles.filter((p) => p.id !== removed.id);
    state.activeProfileId = state.profiles[0].id;
    persistProfiles(true);
    syncControlsFromProfile();
    toast(t("Deleted profile \"{name}\". Snapshot saved.", { name: removed.name }));
  });

  document.getElementById("btn-export-profiles")?.addEventListener("click", exportProfilesBundle);
  document.getElementById("btn-backup-export")?.addEventListener("click", exportProfilesBundle);
  document.getElementById("import-profiles-input")?.addEventListener("change", (e) => {
    importProfilesBundle(e.target.files?.[0]);
    e.target.value = "";
  });
  document.getElementById("backup-import-input")?.addEventListener("change", (e) => {
    importProfilesBundle(e.target.files?.[0]);
    e.target.value = "";
  });

  // Drop zone & INI import
  const dropZone = document.getElementById("drop-zone");
  if (dropZone) {
    dropZone.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropZone.classList.add("is-drag");
    });
    dropZone.addEventListener("dragleave", () => dropZone.classList.remove("is-drag"));
    dropZone.addEventListener("drop", (e) => {
      e.preventDefault();
      dropZone.classList.remove("is-drag");
      const files = Array.from(e.dataTransfer?.files || []);
      files.forEach(handleIniFile);
    });
  }
  document.getElementById("ini-file-input")?.addEventListener("change", (e) => {
    handleIniFile(e.target.files?.[0]);
    e.target.value = "";
  });
  document.getElementById("btn-reset-ini")?.addEventListener("click", () => {
    const p = activeProfile();
    takeSnapshot(t("Before clearing profile INIs"));
    p.customSections = {};
    p.prefsSections = {};
    persistProfiles(true);
    syncControlsFromProfile();
    toast(t("Cleared Custom and Prefs INIs for active profile. Snapshot saved."));
  });

  // Display controls
  document.getElementById("res-preset")?.addEventListener("change", applyResolutionToPrefs);
  for (const id of ["res-w", "res-h"]) {
    document.getElementById(id)?.addEventListener("change", () => {
      const sel = document.getElementById("res-preset");
      if (sel && sel.value === "keep") sel.value = "custom";
      applyResolutionToPrefs();
    });
  }
  document.getElementById("win-mode")?.addEventListener("change", (e) => {
    const mode = e.target.value;
    const p = activeProfile();
    p.winMode = mode;
    if (mode === "borderless") {
      setIniValue("prefs", "Display", "bFull Screen", "0");
      setIniValue("prefs", "Display", "bBorderless", "1");
    } else if (mode === "fullscreen") {
      setIniValue("prefs", "Display", "bFull Screen", "1");
      setIniValue("prefs", "Display", "bBorderless", "0");
    } else if (mode === "windowed") {
      setIniValue("prefs", "Display", "bFull Screen", "0");
      setIniValue("prefs", "Display", "bBorderless", "0");
    }
    persistProfiles(true);
    renderAudit();
    updateSummary();
    if (mode !== "keep") toast(t("Window mode set to {mode} in {file}.", { mode: e.target.selectedOptions[0].textContent, file: editionMeta(p.edition).prefs }));
  });
  document.getElementById("aniso-mode")?.addEventListener("change", (e) => {
    const val = e.target.value;
    const p = activeProfile();
    p.aniso = val;
    if (val !== "keep") {
      setIniValue("prefs", "Display", "iMaxAnisotropy", val);
      persistProfiles(true);
      renderAudit();
      updateSummary();
      toast(t("Anisotropic filtering set to {value}x in {file}.", { value: val, file: editionMeta(p.edition).prefs }));
    }
  });

  // FOV & Shadows
  document.getElementById("fov-slider")?.addEventListener("input", (e) => {
    const v = e.target.value;
    const p = activeProfile();
    p.fov = Number(v);
    document.getElementById("fov-val").textContent = `${v}°`;
    setIniValue("custom", "Display", "fDefaultWorldFOV", v);
    setIniValue("custom", "Camera", "DefaultWorldFOV", v);
    setIniValue("custom", "Camera", "fDefault1stPersonFOV", v);
    setIniValue("prefs", "Display", "fDefaultWorldFOV", v);
    persistProfiles(true);
    renderAudit();
    updateSummary();
  });

  document.querySelectorAll("#shadow-pills .pill-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#shadow-pills .pill-btn").forEach((b) => b.classList.remove("is-active"));
      btn.classList.add("is-active");
      const key = btn.dataset.shadow;
      const p = activeProfile();
      p.shadow = key;
      const preset = SHADOW_PRESETS[key];
      if (preset) {
        Object.entries(preset).forEach(([k, v]) => setIniValue("prefs", "Display", k, v));
        persistProfiles(true);
        renderAudit();
        updateSummary();
        toast(t("Applied {name} shadows to {file}.", { name: btn.textContent, file: editionMeta(p.edition).prefs }));
      }
    });
  });

  // Export buttons
  const downloadCustom = () => {
    const p = activeProfile();
    const meta = editionMeta(p.edition);
    if (!countKeys(p.customSections)) { toast(t("Apply a preset or toggle first for Custom INI.")); return; }
    downloadText(meta.custom, serializeSections("custom"));
    toast(t("Downloaded {file}.", { file: meta.custom }));
  };
  const downloadPrefs = () => {
    const p = activeProfile();
    const meta = editionMeta(p.edition);
    if (!countKeys(p.prefsSections)) { toast(t("Set resolution, window mode, shadows, or FPS toggle first for Prefs INI.")); return; }
    downloadText(meta.prefs, serializeSections("prefs"));
    toast(t("Downloaded {file}.", { file: meta.prefs }));
  };
  document.getElementById("btn-download-ini")?.addEventListener("click", downloadCustom);
  document.getElementById("btn-download-prefs")?.addEventListener("click", downloadPrefs);
  document.getElementById("btn-copy-ini")?.addEventListener("click", () => copyText(serializeSections("custom"), t("Copied Custom INI.")));
  document.getElementById("btn-copy-prefs")?.addEventListener("click", () => copyText(serializeSections("prefs"), t("Copied Prefs INI.")));

  // BA2 Load Order controls
  document.getElementById("btn-fix-archive")?.addEventListener("click", () => {
    takeSnapshot(t("Before Archive header fix"));
    setIniValue("custom", "Archive", "bInvalidateOlderFiles", "1");
    setIniValue("custom", "Archive", "sResourceDataDirsFinal", "");
    persistProfiles(true);
    renderBa2();
    renderAudit();
    updateSummary();
    toast(t("Set bInvalidateOlderFiles=1 and empty sResourceDataDirsFinal=."));
  });
  document.getElementById("btn-ba2-add")?.addEventListener("click", () => {
    const inp = document.getElementById("ba2-add-input");
    const raw = inp?.value || "";
    const incoming = parseBa2List(raw);
    if (incoming.length === 0) {
      toast(t("Enter at least one .ba2 filename."));
      return;
    }
    const combined = getBa2List().concat(incoming);
    setBa2List(combined);
    if (inp) inp.value = "";
    toast(t("Synced {count} unique BA2 archive(s).", { count: getBa2List().length }));
  });
  document.getElementById("btn-ba2-load-sample")?.addEventListener("click", () => {
    setBa2List(SAMPLE_BA2);
    toast(t("Loaded example BA2 load order."));
  });
  document.getElementById("btn-ba2-clear")?.addEventListener("click", () => {
    takeSnapshot(t("Before clearing BA2 load order"));
    setBa2List([]);
    toast(t("Cleared sResourceIndexFileList. Snapshot saved."));
  });
  document.getElementById("btn-copy-ba2-line")?.addEventListener("click", () => {
    copyText(`sResourceIndexFileList=${getBa2List().join(",")}`, t("Copied sResourceIndexFileList line."));
  });

  // Audit controls
  for (const id of ["audit-tgt-custom", "audit-tgt-prefs"]) {
    document.getElementById(id)?.addEventListener("click", (e) => {
      state.auditTarget = e.currentTarget.dataset.target || "custom";
      renderProfileBar();
      renderAudit();
    });
  }
  let searchTimer = null;
  document.getElementById("audit-search")?.addEventListener("input", () => {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(renderAudit, 100);
  });
  document.getElementById("audit-status-filter")?.addEventListener("change", renderAudit);
  document.getElementById("btn-audit-load-featured")?.addEventListener("click", () => {
    const feat = state.presets.find((p) => p.featured);
    if (feat) openPresetDialog(feat);
  });
  document.getElementById("btn-audit-fix-all")?.addEventListener("click", () => {
    const sections = getTargetSections(state.auditTarget);
    let fixed = 0;
    const candidates = [];
    for (const [sec, kv] of Object.entries(sections)) {
      for (const [k, v] of Object.entries(kv || {})) {
        const ev = evaluateRule(sec, k, v);
        if (ev.status === "WARN" || ev.status === "RISK") {
          const fixVal = computeSafeFix(sec, k, v, ev.rule);
          if (fixVal !== null) candidates.push({ sec, k, fixVal });
        }
      }
    }
    if (candidates.length === 0) {
      toast(t("No auto-fixable WARN/RISK entries found."));
      return;
    }
    takeSnapshot(t("Before Fix All ({file})", { file: state.auditTarget }));
    for (const { sec, k, fixVal } of candidates) {
      sections[sec][k] = fixVal;
      fixed += 1;
    }
    persistProfiles(true);
    renderBa2();
    renderAudit();
    updateSummary();
    toast(t("Fixed {count} WARN/RISK setting(s). Snapshot saved.", { count: fixed }));
  });
  document.getElementById("btn-audit-download")?.addEventListener("click", () => {
    if (state.auditTarget === "prefs") downloadPrefs();
    else downloadCustom();
  });

  document.querySelectorAll(".sort-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const col = btn.dataset.sort || "section";
      if (state.auditSort.col === col) state.auditSort.dir *= -1;
      else state.auditSort = { col, dir: 1 };
      renderAudit();
    });
  });

  document.getElementById("add-key-form")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const sec = document.getElementById("new-ini-sec")?.value.trim();
    const key = document.getElementById("new-ini-key")?.value.trim();
    const val = document.getElementById("new-ini-val")?.value ?? "";
    if (!sec || !key) return;
    setIniValue(state.auditTarget, sec, key, val.trim());
    persistProfiles(true);
    renderBa2();
    renderAudit();
    updateSummary();
    document.getElementById("new-ini-key").value = "";
    document.getElementById("new-ini-val").value = "";
    toast(t("Saved [{section}] {key}={value} in {file}.", { section: sec, key, value: val.trim(), file: state.auditTarget === "prefs" ? t("Prefs INI") : t("Custom INI") }));
  });

  // Backups tab
  document.getElementById("btn-snap-now")?.addEventListener("click", () => {
    takeSnapshot(t("Manual snapshot"));
    toast(t("Saved local snapshot."));
  });

  // Featured mods
  let modTimer = null;
  document.getElementById("mod-search")?.addEventListener("input", () => {
    window.clearTimeout(modTimer);
    modTimer = window.setTimeout(renderFeaturedMods, 100);
  });
  document.querySelectorAll("#mod-cat-pills .pill-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#mod-cat-pills .pill-btn").forEach((b) => b.classList.remove("is-active"));
      btn.classList.add("is-active");
      state.modCategory = btn.dataset.cat || "ALL";
      renderFeaturedMods();
    });
  });
  document.getElementById("btn-copy-selected-mods")?.addEventListener("click", () => {
    const urls = Array.from(state.selectedModIds).map((id) => `https://www.nexusmods.com/fallout76/mods/${id}`);
    copyText(urls.join("\n"), t("Copied {count} Nexus mod URL(s).", { count: urls.length }));
  });

  // Linux / Proton
  document.getElementById("dxvk-fps")?.addEventListener("change", generateDxvkConf);
  document.getElementById("dxvk-lat")?.addEventListener("change", generateDxvkConf);
  document.getElementById("btn-copy-dxvk")?.addEventListener("click", () => copyText(generateDxvkConf(), t("Copied dxvk.conf.")));
  document.getElementById("btn-dl-dxvk")?.addEventListener("click", () => {
    downloadText("dxvk.conf", generateDxvkConf());
    toast(t("Downloaded dxvk.conf."));
  });
  document.getElementById("btn-apply-linux-qol")?.addEventListener("click", () => {
    const ov = state.linuxHelpers && state.linuxHelpers.qol_overrides;
    if (!ov) return;
    takeSnapshot(t("Before applying Linux QoL overrides"));
    for (const [sec, kv] of Object.entries(ov)) {
      for (const [k, v] of Object.entries(kv || {})) {
        const target = sec.toLowerCase() === "display" && k.toLowerCase() === "ipresentinterval" ? "prefs" : "custom";
        setIniValue(target, sec, k, v);
      }
    }
    persistProfiles(true);
    syncControlsFromProfile();
    toast(t("Applied Linux QoL overrides (Archive, General, ImageSpace -> Custom; iPresentInterval=0 -> Prefs). Snapshot saved."));
  });

  // Load static data bundles in parallel
  try {
    const [presets, rules, notes, mods, linuxHelpers] = await Promise.all([
      fetch("/app/data/presets.json").then((r) => r.json()),
      fetch("/app/data/ini_rules.json").then((r) => r.json()),
      fetch("/app/data/ini_notes.json").then((r) => r.json()),
      fetch("/app/data/featured_mods.json").then((r) => r.json()),
      fetch("/app/data/linux_helpers.json").then((r) => r.json()),
    ]);
    state.presets = presets;
    state.rules = rules;
    state.notes = notes;
    state.featuredMods = mods;
    state.linuxHelpers = linuxHelpers;
    renderPresets();
    renderFeaturedMods();
    generateDxvkConf();
    renderLinuxHelpers();
    syncControlsFromProfile();
  } catch (err) {
    toast(t("Failed to load web data: {err}", { err }));
  }
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
