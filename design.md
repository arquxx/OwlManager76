---
version: anydesign-1
name: Fallout 76 Quick Configuration (#546)
source: https://www.nexusmods.com/fallout76/mods/546
captured_at: 2026-12-19
description: |
  Industrial Vault-inspired desktop utility shell from Fallout 76 Quick Configuration (mod #546 / QuickConfiguration2 v2.0.0-beta.8).
  Built around a collapsible dark sidebar (#000000) with warm cream (#fefeca) uppercase labels, flat charcoal cards (#2F353B), and a single radiant gold highlight (#ebc04b / #fefa8b) for active state and primary actions.
colors:
  primary: "#ebc04b"
  primary-hover: "#d8b041"
  primary-glow: "#fefa8b"
  link-dark: "#fed664"
  link-light-text: "#775907"
  warning: "#bd6b00"
  nav-bg-dark: "#000000"
  nav-fg-dark: "#fefeca"
  nav-bg-light: "#f0f0f0"
  nav-fg-light: "#111111"
  tabbar-bg-dark: "#111313"
  surface-dark: "#212529"
  card-dark: "#2F353B"
  toolbar-dark: "#171a1d"
  input-dark: "#343a40"
  border-dark: "#212529"
  separator-dark: "#808080"
  surface-light: "#f2f2f2"
  toolbar-light: "#e9ebee"
  border-light: "#dddddd"
typography:
  display: { fontFamily: "Overseer, Segoe UI Black, sans-serif", fontSize: 34px, fontWeight: 700, letterSpacing: 0.02em }
  nav: { fontFamily: "Roboto Condensed, Segoe UI Semibold, sans-serif", fontSize: 16px, fontWeight: 700, letterSpacing: 0.03em }
  body: { fontFamily: "Roboto, Segoe UI, sans-serif", fontSize: 14px, fontWeight: 400, lineHeight: 1.4 }
  mono: { fontFamily: "Consolas, monospace", fontSize: 12px, fontWeight: 400 }
spacing:
  base: 4px
  scale: [4, 6, 8, 10, 12, 16, 20, 24]
rounded:
  none: 0px
  sm: 4px
  md: 6px
components:
  sidebar-nav: { backgroundColor: "{colors.nav-bg-dark}", textColor: "{colors.nav-fg-dark}", rounded: "{rounded.none}", width: 220px }
  nav-button: { backgroundColor: "{colors.nav-bg-dark}", textColor: "{colors.nav-fg-dark}", rounded: "{rounded.none}", padding: 6px 8px }
  card-panel: { backgroundColor: "{colors.card-dark}", textColor: "#FFFFFF", rounded: "{rounded.sm}", padding: 16px }
  toolbar-row: { backgroundColor: "{colors.toolbar-dark}", textColor: "{colors.nav-fg-dark}", rounded: "{rounded.none}", padding: 6px 10px }
  primary-cta: { backgroundColor: "{colors.primary}", textColor: "#000000", rounded: "{rounded.sm}", padding: 6px 14px }
---

# Current look of the PyQt6 app

The desktop app shares its look with the website. Where this section differs from the analysis below, this section wins.

- **Colors (dark theme):** canvas `#0f2d56`, cards `#173a69`, navigation rail `#0a2142`, gold `#ebc04b`. The other themes are in `owlmanager76/theme.py`.
- **Gold** marks the active view and the main action. The illustration may also use it.
- **Type:** National Park for everything (`assets/fonts/`), Consolas or another monospace face for file names and INI values.
- **Shape:** 6px corners, flat surfaces, no shadows.
- **Illustration:** `owlmanager76/scenery.py` draws the valley, the owl and the Start tiles with QPainter, in inks chosen per theme. It is a port of `site/assets/scene.js`. The owl looks at the pointer. Nothing moves on its own.
- **Page header:** a strip of the valley with the page title on its sky.
- **Loading screen:** `owlmanager76/loading_screen.py`. The valley with the name on its sky, then the current step and a progress bar on the dark bank below. The owl looks at the end of the bar.
- **Error window:** `owlmanager76/error_window.py`. A page header with a worried owl, one plain sentence, the error, and the report. Saving the report is the main action.

# Design Analysis: Fallout 76 Quick Configuration (#546)

> Analysis generated with the `anydesign` skill. Date: 2026-12-19. Emphasis: reconstruction + design system

## Source
- Type: Nexus Mods utility (`https://www.nexusmods.com/fallout76/mods/546`, `FelisDiligens/QuickConfiguration2` `v2.0.0-beta.8`).
- Capture method: Direct source inspection of `src/assets/styles/index.scss`, `src/components/MyThemeProvider.tsx`, `src/components/navigation/*.styles.ts`, and official Nexus GraphQL v2 metadata (`modId: 546`).
- Limitations: Direct Nexus Mods web page scraping was avoided; all hex tokens and dimensions come directly from the official upstream source repository (high confidence ✅).

## TL;DR
Fallout 76 Quick Configuration pairs an utilitarian `#000000` collapsible left sidebar with warm cream (`#fefeca`) uppercase labels, flat charcoal content cards (`#2F353B`), and glowing Vault-gold active highlights (`#ebc04b` / `#fefa8b`). The unmistakable visual move is black-on-gold active navigation inside an otherwise austere dark shell. Rebuilding OwlManager76 around a `220px` collapsible left rail plus a clean Home dashboard transforms a crowded tab strip into a faithful Fallout 76 mod-manager shell.

## 1. Visual identity

### 1.1 Surface description
- Personality: Utilitarian, industrial, Pip-Boy-adjacent, high-contrast, no-nonsense. ✅
- Mood: Focused game-utility workbench — calm charcoal canvas punctuated by sharp gold status cues. ✅
- Stylistic references: Bethesda Pip-Boy / Fallout 76 in-game menus, Bootstrap 5.3 dark mode with condensed uppercase navigation. ✅
- Information density: High inside data tables/INI editors, relaxed on the Home hero/dashboard. ✅
- Implicit positioning: Built for Fallout 76 PC players who want fast, reliable INI & BA2 control without clutter. ✅

### 1.2 Brand voice / Atmosphere
Confidence through mechanical clarity. The UI deliberately avoids decorative gradients, glassmorphism, and rounded bloat so every control reads like an instrument panel straight out of a Vault terminal. Warm cream (`#fefeca`) and Vault gold (`#ebc04b`) soften the pitch-black sidebar (`#000000`) while anchoring attention strictly on the active view and primary action.

### 1.3 The "ONE brand thing"
- **Thing:** Solid Vault-gold active highlight (`#fefa8b` / `#ebc04b`) with crisp `#000000` uppercase bold text. ✅
- **Why it carries the brand:** Immediately echoes Fallout 76's iconic menu selection bar. ✅
- **How the rest stays restrained:** Backgrounds remain flat `#000000`, `#111313`, `#212529`, and `#2F353B` with minimal borders. ✅
- **Where it appears / doesn't:** Used on active sidebar buttons, active tab pills, progress bars, and primary CTAs; never used as body-card backgrounds. ✅

## 2. Design System (tokens)

### 2.1 Colors

| Token | Hex | Role | Where it appears | Confidence |
| --- | --- | --- | --- | --- |
| `primary` | `#ebc04b` | Primary CTA / accent | Buttons, progress bars, section rules | ✅ |
| `primary-hover` | `#d8b041` | Hover accent | Links, outlined hovers | ✅ |
| `primary-glow` | `#fefa8b` | Active nav highlight | Selected sidebar button / tab glow | ✅ |
| `link-dark` | `#fed664` | Dark-mode link text | Links & summaries on dark cards | ✅ |
| `link-light-text` | `#775907` | Accessible light-mode accent text | Outlined buttons in Light mode | ✅ |
| `warning` | `#bd6b00` | Warning amber | Non-fatal alerts / suboptimal values | ✅ |
| `nav-bg-dark` | `#000000` | Sidebar background (dark) | Left vertical navigation rail | ✅ |
| `nav-fg-dark` | `#fefeca` | Sidebar text / icons (dark) | Inactive nav buttons | ✅ |
| `tabbar-bg-dark` | `#111313` | Sub-tab bar (dark) | Mod sub-navigation strip | ✅ |
| `surface-dark` | `#212529` | Main canvas (dark) | App content background | ✅ |
| `card-dark` | `#2F353B` | Card surface (dark) | Home summary cards & dialogs | ✅ |
| `toolbar-dark` | `#171a1d` | Toolbar strip (dark) | Table toolbars & status bar | ✅ |

**Light mode overrides**

| Token | Hex | Role | Where it appears | Confidence |
| --- | --- | --- | --- | --- |
| `nav-bg-light` | `#f0f0f0` | Sidebar background (light) | Left vertical navigation rail | ✅ |
| `nav-fg-light` | `#111111` | Sidebar text (light) | Inactive nav buttons | ✅ |
| `surface-light` | `#f2f2f2` | Card / panel surface (light) | Main panels & cards | ✅ |
| `toolbar-light` | `#e9ebee` | Toolbar strip (light) | Table toolbars & footer | ✅ |
| `border-light` | `#dddddd` | Hairline border (light) | Card & panel dividers | ✅ |

### 2.2 Typography
Family: `Roboto Condensed` / `Roboto` with `Overseer` display title (Windows Tkinter fallback: `Segoe UI Black` / `Segoe UI Semibold` / `Segoe UI` / `Consolas`). ✅

| Token | Size | Weight | Line-height | Use |
| --- | --- | --- | --- | --- |
| `display` | `34px` | `700` | `1.15` | Hero wordmark / app title |
| `nav` | `16px` | `700` | `1.2` | Uppercase sidebar & tab buttons |
| `body` | `14px` | `400` | `1.4` | Forms, summaries, table rows |
| `mono` | `12px` | `400` | `1.35` | INI keys, BA2 filenames, logs |

### 2.3 Spacing
- Base unit: `4px` (observed multiples: `4, 6, 8, 10, 12, 16, 20, 24`). ✅

### 2.4 Radii
- Sharp industrial geometry: `0px` on sidebar buttons, nav strip, and sub-tabs; `4px` on cards/buttons; `6px` on inputs/modals. ✅

### 2.5 Elevation system

| Level | Name | Treatment | Use |
| --- | --- | --- | --- |
| 0 | Base canvas | Flat `#212529` / `#f2f2f2` | Workspace area |
| 1 | Card surface | Tone shift `#2F353B` + `1px` `#212529` border | Summary & settings cards |
| 2 | Active chrome | Solid `#fefa8b` / `#ebc04b` fill | Selected nav item & primary CTA |

Philosophy: Surface-tone elevation (zero heavy drop shadows), high-polarity `#000000` sidebar against `#212529` canvas. ✅

### 2.6 Borders
- `1px` solid hairlines (`#212529` / `#808080` dark, `#dddddd` / `#b3b1b1` light); focus outlines use `{colors.primary}` (`#ebc04b`). ✅

### 2.7 Accessibility quick-check
Checked 7 pairs via `check_contrast.py` → `design-a11y.md`:
- Sidebar inactive (`#fefeca` on `#000000`): **20.24:1 AAA**
- Sidebar active (`#000000` on `#fefa8b`): **19.26:1 AAA**
- Primary CTA (`#000000` on `#ebc04b`): **12.17:1 AAA**
- Card body text (`#FFFFFF` on `#2F353B`): **12.4:1 AAA**
- Card link accent (`#fed664` on `#2F353B`): **8.87:1 AAA**
- Sidebar inactive light (`#111111` on `#f0f0f0`): **16.57:1 AAA**
- Outline button light (`#775907` on `#f2f2f2`): **5.83:1 AA**

## 3. Components Inventory

### 3.1 Generic components

#### sidebar-nav
- Variants: expanded (`220px`), collapsed icon rail (`50px`).
- Sizes: full window height.
- Visible states: default, collapsed.
- Padding/Radius: `0px` radius, `2px` vertical gap between items.
- Confidence: ✅

#### nav-button
- Variants: inactive (`#fefeca` on `#000000`), active (`#000000` on `#fefa8b`).
- Sizes: `38px` row height.
- Visible states: default, hover, active, collapsed icon-only.
- Padding/Radius: `6px 8px`, `0px` radius, uppercase bold.
- Confidence: ✅

#### card-panel
- Variants: dark (`#2F353B`), light (`#f2f2f2`).
- Sizes: max-width `660px` on Home view, full-width on tool tabs.
- Visible states: static, hovered action.
- Padding/Radius: `16px`, `4px` radius, `1px` border.
- Confidence: ✅

#### toolbar-row
- Variants: dark (`#171a1d`), light (`#e9ebee`).
- Sizes: single compact row (`34–40px`).
- Visible states: default, active filter.
- Padding/Radius: `6px 10px`, `0px` radius.
- Confidence: ✅

#### primary-cta
- Variants: filled gold (`#ebc04b`, `#000000` text).
- Sizes: compact (`6px 14px`).
- Visible states: default, hover (`#d8b041`), disabled.
- Padding/Radius: `6px 14px`, `4px` radius.
- Confidence: ✅

### 3.2 Signature components
- **Left Vault Navigation Rail:** `220px` collapsible `#000000` sidebar with uppercase cream text that flips to `#fefa8b` gold + `#000000` text on the active view.
- **Launch Game Profile Anchor:** Persistent bottom-pinned profile switcher + gold `PLAY / LAUNCH` trigger inside the navigation chrome.

## 4. Layout & Composition

### 4.1 Grid & containers
- Two-column desktop shell: fixed collapsible left sidebar (`220px` / `50px`) + flexible main workspace (`#212529`) with compact bottom status bar (`#171a1d`).
- Hierarchy set via uppercase condensed nav weight, sharp color polarity (`#000000` vs `#2F353B`), and single-accent gold headers.

### 4.2 Composition patterns
- **Shell:** Collapsible Left Rail + Fluid View Stack.
- **Home View:** Branded Hero strip + 2×2 Status Summary Cards + Quick Action buttons.
- **Data Views:** Toolbar Row + Dense Table / Tree + Action Footer.

### 4.3 Responsive behavior
- Desktop Tkinter window (`minsize: 920×600`); sidebar collapses manually (`☰` toggle) from `220px` → `56px` for narrower windows. ❓ (mobile not applicable to Windows desktop app)

### 4.4 Image behavior
- Single app emblem icon (`owlmanager76.ico`) rendered via Pillow in the sidebar header and startup splash; monochrome Unicode/glyph nav icons keep dependencies at zero.

## 5. Reconstruction Notes
- Suggested stack: Python stdlib + `tkinter` / `ttk` (zero extra deps; matches OwlManager76). Evidence: existing working v1.0.1 desktop suite.
- Quick wins: (1) Replace horizontal `ttk.Notebook` tab strip with a `220px` collapsible `#000000` vertical sidebar; (2) add a Home Dashboard with live metric cards (Profile, BA2 Health, INI Audit, Active Theme); (3) adopt exact `#ebc04b` / `#fefa8b` / `#fefeca` / `#2F353B` tokens in `DARK_PALETTE`.
- Tricky bits: Tkinter frame switching via `tkraise()`/`pack_forget()` for zero-flicker navigation; consistent re-coloring of non-ttk `tk.Frame`/`tk.Label` sidebar buttons on theme switch; keeping `Segoe UI` fallback clean when `Overseer`/`Roboto Condensed` aren't installed.
- Implicit states: hover, active, collapsed rail, loading (`watch` cursor), empty list, error toast/log.

| Layer | Confidence | Why |
| --- | --- | --- |
| Colors | ✅ | Extracted verbatim from QC2 SCSS & `MyThemeProvider.tsx` |
| Typography | ✅ / ⚠️ | Exact families in SCSS; Windows uses `Segoe UI` fallback |
| Layout | ✅ | Verbatim `220px` / `50px` sidebar from `Navigation.styles.ts` |
| Contrast | ✅ | Verified via `check_contrast.py` (all AA/AAA) |

## 6. Do's and Don'ts

### Do
- Reserve `{colors.primary-glow}` (`#fefa8b`) and `{colors.primary}` (`#ebc04b`) strictly for active navigation states, primary CTAs, progress fills, and section rules.
- Keep `{colors.nav-bg-dark}` (`#000000`) flat and high-contrast against `{colors.surface-dark}` (`#212529`) and `{colors.card-dark}` (`#2F353B`).
- Set navigation labels in uppercase bold condensed sans (`{typography.nav}`) for instant scanability.
- Keep sidebar geometry sharp (`0px` radius) and cards compact (`4px` radius).
- Preserve AAA contrast on active gold controls by pairing `#fefa8b`/`#ebc04b` with `#000000` text.

### Don't
- Never use `{colors.primary}` (`#ebc04b`) as a full-panel or card background.
- Never drop soft multi-layer shadows on flat industrial cards (`{colors.card-dark}`).
- Never mix pastel blues or decorative gradients into the dark Quick Configuration shell.
- Never place more than 1 primary gold CTA per toolbar row.
- Never show raw muted gray text on `#000000` where `{colors.nav-fg-dark}` (`#fefeca`) belongs.

## 7. Open Questions
- `Overseer` is not bundled; the legacy Tk window uses `Segoe UI Black` / `Segoe UI Semibold`.

## 8. Companion files
- `design-tokens.json` — generated via `build_tokens_json.py`.
- `design-a11y.md` — generated via `check_contrast.py`.
