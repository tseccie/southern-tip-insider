/* homes-link.js  -  Southern Tip Insider
   Makes every property card in the app open its FULL detail page (all photos, description, specs)
   from /homes/, and shows Deaudette's photo instead of the "DL" initials.

   Safe by design:
   - the app's own code is not changed (this file only adds to it)
   - a property that has no detail page yet keeps working exactly as before (WhatsApp)
   - if anything here fails, the app carries on as normal
   To switch it off: remove the one <script src="homes-link.js"></script> line from index.html.
*/
(function () {
  "use strict";
  try {
    if (typeof propCard !== "function" || typeof T !== "object") return;

    /* ---- stop Chrome's "Translate this page?" pop-up (the app has its own AF / EN switch) ---- */
    if (!document.querySelector('meta[name="google"]')) {
      var m = document.createElement("meta");
      m.name = "google"; m.content = "notranslate";
      document.head.appendChild(m);
    }

    /* ---- texts ---- */
    T.af.prDet = "📷 Alle foto’s & besonderhede";
    T.en.prDet = "📷 All photos & details";
    T.af.prView = "Sien alle foto’s en besonderhede";
    T.en.prView = "See all photos and details";

    /* ---- which properties have a detail page (written every night by the homes builder) ---- */
    var HOMES = null;
    try { HOMES = JSON.parse(localStorage.getItem("sti_homes") || "null"); } catch (e) {}

    function pageFor(p) {
      if (!HOMES) return null;
      var m = String(p.url || "").match(/\/(\d{5,})\/?(?:[?#].*)?$/);
      return (m && HOMES[m[1]]) || null;
    }

    /* ---- wrap the app's own card builder ---- */
    var original = propCard;
    propCard = function (p, small) {
      var html = original(p, small);
      var pg = pageFor(p);
      if (!pg) return html;
      try {
        /* the photo opens the detail page instead of WhatsApp */
        html = html.replace(
          /<a class="ph" href="[^"]*" target="_blank" rel="noopener"(?: aria-label="[^"]*")?>/,
          '<a class="ph" href="' + pg + '" aria-label="' + esc(t().prView) + '">');
        if (!small) {
          /* big "all photos & details" button first, call button becomes a plain button */
          html = html.replace('<div class="acts">',
            '<div class="acts"><a class="pri" href="' + pg + '">' + t().prDet + '</a>');
          html = html.replace('class="pri" href="tel:0846083407"', 'href="tel:0846083407"');
        }
      } catch (e) { return original(p, small); }
      return html;
    };

    function refresh() {
      try {
        if (typeof PROPS !== "undefined" && PROPS) {
          renderProps();
          renderHomeProps();
          if (typeof lastAsk !== "undefined" && lastAsk) ask(lastAsk);
        }
      } catch (e) {}
    }

    fetch("homes/links.json?v=" + Date.now(), { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw 0; return r.json(); })
      .then(function (j) {
        HOMES = j;
        try { localStorage.setItem("sti_homes", JSON.stringify(j)); } catch (e) {}
        refresh();
      })
      .catch(function () { /* no pages yet - the app keeps working as before */ });

    if (HOMES) refresh();

    /* ---- Deaudette's photo instead of the "DL" circle (falls back to the initials if the photo is missing) ---- */
    document.querySelectorAll(".av").forEach(function (a) {
      var img = new Image();
      img.alt = "";
      img.onload = function () {
        a.style.position = "relative";
        a.style.overflow = "hidden";
        img.style.cssText = "position:absolute;inset:0;width:100%;height:100%;object-fit:cover;object-position:top";
        a.appendChild(img);
      };
      img.src = "homes/assets/deaudette.jpg";
    });
  } catch (e) { /* never break the app */ }
})();
