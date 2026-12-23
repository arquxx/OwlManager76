/* Page language: t() for script texts, the language switch, and a one-time offer of the Polish page. */
(function () {
  "use strict";

  const CHOICE_KEY = "owlmanager76_web_lang_v1";
  const lang = document.documentElement.lang === "pl" ? "pl" : "en";
  const texts = window.OWL_TEXTS || {};
  const numberLocale = lang === "pl" ? "pl-PL" : undefined;

  function pluralIndex(n) {
    if (n === 1) return 0;
    const ones = n % 10;
    const tens = n % 100;
    return ones >= 2 && ones <= 4 && (tens < 12 || tens > 14) ? 1 : 2;
  }

  // Same rules as owlmanager76/i18n.py: {name}, {name:,} for grouped numbers, {name|one|few|many}.
  function t(text, values) {
    const template = texts[text] || text;
    if (!values) return template;
    return template.replace(/\{(\w+)(?::([^{}|]+)|\|([^{}]+))?\}/g, (match, name, spec, forms) => {
      if (!(name in values)) return match;
      const value = values[name];
      if (forms) {
        const options = forms.split("|");
        return options[Math.min(pluralIndex(Math.abs(Number(value))), options.length - 1)];
      }
      return spec === "," ? Number(value).toLocaleString(numberLocale) : String(value);
    });
  }

  function readChoice() {
    try {
      return localStorage.getItem(CHOICE_KEY);
    } catch (_err) {
      return null;
    }
  }

  function saveChoice(value) {
    try {
      localStorage.setItem(CHOICE_KEY, value);
    } catch (_err) {
      // The offer shows again next time when storage is blocked.
    }
  }

  // The browser's own time zone and languages say enough. No location service, no request.
  function likelyPolish() {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (zone === "Europe/Warsaw" || zone === "Poland") return true;
    return (navigator.languages || [navigator.language]).some((code) => /^pl\b/i.test(code || ""));
  }

  function wireSwitch(link) {
    link.addEventListener("click", () => {
      saveChoice(link.dataset.lang);
      link.hash = window.location.hash;
    });
  }

  function offerPolish(polishLink) {
    const box = document.createElement("aside");
    box.className = "lang-offer";
    box.lang = "pl";
    box.setAttribute("aria-label", "Wybór języka");
    const text = document.createElement("p");
    text.textContent = "Ta strona jest też po polsku.";
    const open = document.createElement("a");
    open.className = "lang-offer-open";
    open.href = polishLink.getAttribute("href");
    open.dataset.lang = "pl";
    open.textContent = "Pokaż po polsku";
    wireSwitch(open);
    const stay = document.createElement("button");
    stay.type = "button";
    stay.className = "lang-offer-stay";
    stay.lang = "en";
    stay.textContent = "Stay in English";
    stay.addEventListener("click", () => {
      saveChoice("en");
      box.remove();
    });
    box.append(text, open, stay);
    document.body.appendChild(box);
  }

  document.querySelectorAll(".lang-switch").forEach(wireSwitch);
  const polishLink = document.querySelector('.lang-switch[data-lang="pl"]');
  if (polishLink && readChoice() !== "en" && likelyPolish()) offerPolish(polishLink);

  window.OwlLang = { lang, numberLocale, t };
})();
