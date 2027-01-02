#!/usr/bin/env python3
"""
build_seo.py  -  Deaudette Louw property SEO pages + sitemap.xml
Standard library only (no pip installs).  Run from the repo root after listings.json is refreshed:

    python build_seo.py

What it writes (all as /folder/index.html so the URLs are clean):
  Property hubs (EN + AF):  all areas, Struisbaai, L'Agulhas, Suiderstrand, vacant land, no transfer duty
  Seller pages  (EN + AF):  sell your house / free property assessment
  sitemap.xml:              home + guide pages + hubs + seller pages + every /homes/property/<ref>/ page found

Safety rules built in:
  * If listings.json is missing/empty, existing hub pages are left untouched.
  * A hub that has no listings right now is kept, but set to noindex and left out of the sitemap/nav.
  * Duplicate listings (same ref/url) are shown once.
"""
import argparse, glob, html, json, os, re, sys
from datetime import date
from urllib.parse import quote

# ----------------------------------------------------------------------------- CONFIG
BASE = "https://harcourts-deaudette.com"
GA_ID = "G-GW02C3FXH2"
AGENT = {
    "name": "Deaudette Louw",
    "role_en": "Property Practitioner",
    "role_af": "Eiendomspraktisyn",
    "agency": "Harcourts Cape Agulhas",
    "phone_display": "084 608 3407",
    "phone_tel": "0846083407",
    "wa": "27846083407",
    "email": "deaudette.louw@harcourts.co.za",
    "street": "19 Duiker Street",
    "town": "Struisbaai",
    "postcode": "7285",
    "facebook": "https://www.facebook.com/profile.php?id=61587463971403",
}
# Put Deaudette's PPRA Fidelity Fund Certificate number here (e.g. "2026xxxxxxx"). Shown in the footer only when filled in.
PPRA_FFC = ""

# Pages that already exist (from seo-pages.zip). They are added to the sitemap.
GUIDE_SLUGS = [
    "where-to-eat-struisbaai", "waar-om-te-eet-struisbaai",
    "things-to-do-struisbaai", "dinge-om-te-doen-struisbaai",
    "struisbaai-essentials", "struisbaai-handige-inligting",
]
GUIDE_NAV = {  # (en slug, af slug, en label, af label)
    "eat": ("where-to-eat-struisbaai", "waar-om-te-eet-struisbaai", "Where to eat", "Waar om te eet"),
    "do": ("things-to-do-struisbaai", "dinge-om-te-doen-struisbaai", "Things to do", "Wat om te doen"),
    "ess": ("struisbaai-essentials", "struisbaai-handige-inligting", "Essentials", "Handige inligting"),
}

PROP_TOWNS = re.compile(r"struisbaai|agulhas|suiderstrand|oceanview|langezandt", re.I)  # same filter as the app
MAX_CARDS = 120

# ----------------------------------------------------------------------------- HELPERS
def esc(s):
    return html.escape("" if s is None else str(s), quote=True)

def money(n):
    return "R " + f"{int(round(n)):,}".replace(",", " ")

def num(v):
    try:
        f = float(str(v).replace(" ", "").replace(",", "."))
        return f if f > 0 else None
    except Exception:
        return None

def safe_ref(ref):
    ref = str(ref or "").strip()
    return ref if re.fullmatch(r"[A-Za-z0-9_-]{2,40}", ref) else ""

def town_of(p):
    s = p.get("suburb") or ""
    if re.search("agulhas", s, re.I): return "lagulhas"
    if re.search("suiderstrand", s, re.I): return "suiderstrand"
    return "struisbaai"

def kind_of(t):
    s = (t or "").lower()
    if any(k in s for k in ("land", "plot", "stand")): return "land"
    if "apartment" in s or "flat" in s: return "apartment"
    if any(k in s for k in ("townhouse", "cluster", "duplex")): return "townhouse"
    if "farm" in s or "holding" in s: return "farm"
    if "house" in s: return "house"
    return "other"

def jsonld(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

# ----------------------------------------------------------------------------- TEXT
TOWN_NAME = {"struisbaai": "Struisbaai", "lagulhas": "L'Agulhas", "suiderstrand": "Suiderstrand"}

UI = {
 "en": dict(lang="en", home="Home", guide="Local guide", count=lambda n: f"{n} propert{'y' if n == 1 else 'ies'} for sale",
    uo="Under offer", ntd="No transfer duty", poa="Price on application", enq="WhatsApp about this property",
    wa="WhatsApp Deaudette", call="Call", mail="Email", val="free property assessment", other="Afrikaans",
    upd=lambda d: f"Updated {d}. Refreshed automatically every night.",
    note="Prices and availability can change. Please confirm with Deaudette before you decide.",
    empty="There are no listings in this category right now. See all current property, or ask Deaudette to let you know when something comes up.",
    seeall="See all property for sale", yourAgent="Your agent", areas="Explore the area", sellh="Thinking of selling?",
    sellp="Get a free, no-obligation property assessment from Deaudette.", waGreet="Hi Deaudette, I'm interested in this property: ",
    waGeneral="Hi Deaudette, I saw your property pages and would like to chat.",
    waVal="Hi Deaudette, I'd like a free property assessment of my property in ",
    bed="Bedrooms", bath="Bathrooms", gar="Garages", flr="Floor area", lnd="Erf size",
    foot="Southern Tip Insider · presented by Deaudette at Harcourts Cape Agulhas", props="Property for sale",
    sell_nav="Sell your house", viewlist="View property", faq="Good to know"),
 "af": dict(lang="af", home="Tuis", guide="Plaaslike gids", count=lambda n: f"{n} eiendom{'' if n == 1 else 'me'} te koop",
    uo="Onder aanbod", ntd="Geen oordragkoste", poa="Prys op aanvraag", enq="WhatsApp oor hierdie eiendom",
    wa="WhatsApp Deaudette", call="Bel", mail="E-pos", val="Gratis waardasie", other="English",
    upd=lambda d: f"Bygewerk {d}. Word elke aand outomaties ververs.",
    note="Pryse en beskikbaarheid kan verander. Bevestig asseblief met Deaudette voor jy besluit.",
    empty="Daar is tans geen eiendomme in hierdie kategorie nie. Kyk na alle eiendom te koop, of vra Deaudette om jou in te lig wanneer iets beskikbaar kom.",
    seeall="Kyk na alle eiendom te koop", yourAgent="Jou agent", areas="Verken die omgewing", sellh="Dink jy daaraan om te verkoop?",
    sellp="Kry 'n gratis waardasie sonder verpligting by Deaudette.", waGreet="Hi Deaudette, ek stel belang in hierdie eiendom: ",
    waGeneral="Hi Deaudette, ek het jou eiendomsbladsye gesien en wil graag gesels.",
    waVal="Hi Deaudette, ek wil graag 'n gratis waardasie van my eiendom in ",
    bed="Slaapkamers", bath="Badkamers", gar="Motorhuise", flr="Vloeroppervlak", lnd="Erfgrootte",
    foot="Southern Tip Insider · aangebied deur Deaudette by Harcourts Cape Agulhas", props="Eiendom te koop",
    sell_nav="Verkoop jou huis", viewlist="Kyk na eiendom", faq="Goed om te weet"),
}
MONTHS_EN = ["January","February","March","April","May","June","July","August","September","October","November","December"]
MONTHS_AF = ["Januarie","Februarie","Maart","April","Mei","Junie","Julie","Augustus","September","Oktober","November","Desember"]

# Hub definitions. key -> slugs, filter, and per-language copy.
HUBS = {
 "all": dict(slug=("property-for-sale", "eiendom-te-koop"),
    filt=lambda p: True,
    title=("Property for Sale in Struisbaai & L'Agulhas | Deaudette Louw", "Eiendom te Koop in Struisbaai & L'Agulhas | Deaudette Louw"),
    desc=("Current houses, plots and property for sale in Struisbaai, L'Agulhas and Suiderstrand with Deaudette Louw, Harcourts Cape Agulhas. Updated every night.",
          "Huidige huise, erwe en eiendom te koop in Struisbaai, L'Agulhas en Suiderstrand by Deaudette Louw, Harcourts Cape Agulhas. Elke aand bygewerk."),
    h1=("Property for sale in Struisbaai, L'Agulhas & Suiderstrand", "Eiendom te koop in Struisbaai, L'Agulhas & Suiderstrand"),
    intro=(["Browse current houses, plots and other property for sale at the southern tip of Africa, listed by Deaudette Louw at Harcourts Cape Agulhas. The list refreshes automatically every night, so you always see current stock.",
            "Tap any property for photos, price and details, or WhatsApp Deaudette directly."],
           ["Blaai deur huidige huise, erwe en ander eiendom te koop aan die suidpunt van Afrika, gelys deur Deaudette Louw by Harcourts Cape Agulhas. Die lys word elke aand outomaties ververs, so jy sien altyd huidige voorraad.",
            "Tik op enige eiendom vir foto's, prys en besonderhede, of WhatsApp Deaudette direk."])),
 "struisbaai": dict(slug=("property-for-sale-struisbaai", "eiendom-te-koop-struisbaai"),
    filt=lambda p: p["town"] == "struisbaai",
    title=("Property for Sale in Struisbaai | Deaudette Louw, Harcourts", "Eiendom te Koop in Struisbaai | Deaudette Louw, Harcourts"),
    desc=("Houses and plots for sale in Struisbaai, including Oceanview Heights and Langezandt, with Deaudette Louw at Harcourts Cape Agulhas.",
          "Huise en erwe te koop in Struisbaai, insluitend Oceanview Heights en Langezandt, by Deaudette Louw, Harcourts Cape Agulhas."),
    h1=("Property for sale in Struisbaai", "Eiendom te koop in Struisbaai"),
    intro=(["Struisbaai is a fishing village with the longest beach in the Southern Hemisphere and a working harbour. Areas in this list include central Struisbaai, Oceanview Heights and Langezandt.",
            "These are the current Harcourts Cape Agulhas listings handled by Deaudette Louw."],
           ["Struisbaai is 'n visdorp met die langste strand in die Suidelike Halfrond en 'n werkende hawe. Gebiede in hierdie lys sluit sentraal Struisbaai, Oceanview Heights en Langezandt in.",
            "Dit is die huidige Harcourts Cape Agulhas-lyste wat deur Deaudette Louw hanteer word."])),
 "lagulhas": dict(slug=("property-for-sale-lagulhas", "eiendom-te-koop-lagulhas"),
    filt=lambda p: p["town"] == "lagulhas",
    title=("Property for Sale in L'Agulhas | Deaudette Louw, Harcourts", "Eiendom te Koop in L'Agulhas | Deaudette Louw, Harcourts"),
    desc=("Houses and plots for sale in L'Agulhas, the southernmost tip of Africa, with Deaudette Louw at Harcourts Cape Agulhas.",
          "Huise en erwe te koop in L'Agulhas, die suidpunt van Afrika, by Deaudette Louw, Harcourts Cape Agulhas."),
    h1=("Property for sale in L'Agulhas", "Eiendom te koop in L'Agulhas"),
    intro=(["L'Agulhas is where the Atlantic and Indian Oceans meet. It is home to the historic 1848 lighthouse and the Map of Africa monument.",
            "These are the current Harcourts Cape Agulhas listings in L'Agulhas handled by Deaudette Louw."],
           ["L'Agulhas is waar die Atlantiese en Indiese Oseaan ontmoet. Dit is die tuiste van die historiese 1848-vuurtoring en die Kaart van Afrika-gedenkteken.",
            "Dit is die huidige Harcourts Cape Agulhas-lyste in L'Agulhas wat deur Deaudette Louw hanteer word."])),
 "suiderstrand": dict(slug=("property-for-sale-suiderstrand", "eiendom-te-koop-suiderstrand"),
    filt=lambda p: p["town"] == "suiderstrand",
    title=("Property for Sale in Suiderstrand | Deaudette Louw, Harcourts", "Eiendom te Koop in Suiderstrand | Deaudette Louw, Harcourts"),
    desc=("Houses and plots for sale in Suiderstrand, a quiet coastal hamlet inside Agulhas National Park, with Deaudette Louw at Harcourts Cape Agulhas.",
          "Huise en erwe te koop in Suiderstrand, 'n rustige kusgehuggie in die Agulhas Nasionale Park, by Deaudette Louw, Harcourts Cape Agulhas."),
    h1=("Property for sale in Suiderstrand", "Eiendom te koop in Suiderstrand"),
    intro=(["Suiderstrand is a gravel-road hamlet inside Agulhas National Park, with rockpools, a marine lagoon and total quiet.",
            "These are the current Harcourts Cape Agulhas listings in Suiderstrand handled by Deaudette Louw."],
           ["Suiderstrand is 'n gruispad-gehuggie binne die Agulhas Nasionale Park, met rotspoele, 'n mariene lagoen en volkome rustigheid.",
            "Dit is die huidige Harcourts Cape Agulhas-lyste in Suiderstrand wat deur Deaudette Louw hanteer word."])),
 "land": dict(slug=("vacant-land-for-sale-struisbaai", "erwe-te-koop-struisbaai"),
    filt=lambda p: p["kind"] == "land",
    title=("Vacant Land & Plots for Sale in Struisbaai | Deaudette Louw", "Erwe te Koop in Struisbaai | Deaudette Louw"),
    desc=("Vacant land, stands and plots for sale in Struisbaai, L'Agulhas and Suiderstrand with Deaudette Louw at Harcourts Cape Agulhas.",
          "Onbebousde grond, erwe en standplase te koop in Struisbaai, L'Agulhas en Suiderstrand by Deaudette Louw, Harcourts Cape Agulhas."),
    h1=("Vacant land & plots for sale in Struisbaai, L'Agulhas & Suiderstrand", "Erwe te koop in Struisbaai, L'Agulhas & Suiderstrand"),
    intro=(["Looking to build your own coastal home? These are the current vacant stands and plots for sale across Struisbaai, L'Agulhas and Suiderstrand.",
            "Ask Deaudette about building rules and plans for a specific erf before you decide."],
           ["Wil jy jou eie kushuis bou? Dit is die huidige onbeboude erwe en standplase te koop in Struisbaai, L'Agulhas en Suiderstrand.",
            "Vra Deaudette oor boureëls en planne vir 'n spesifieke erf voor jy besluit."])),
 "ntd": dict(slug=("no-transfer-duty-property-struisbaai", "geen-oordragkoste-eiendom-struisbaai"),
    filt=lambda p: "no-transfer-duty" in (p.get("flags") or []),
    title=("No Transfer Duty Property in Struisbaai | Deaudette Louw", "Geen Oordragkoste Eiendom in Struisbaai | Deaudette Louw"),
    desc=("Property marked no transfer duty in Struisbaai, L'Agulhas and Suiderstrand, listed by Deaudette Louw at Harcourts Cape Agulhas.",
          "Eiendom met geen oordragkoste in Struisbaai, L'Agulhas en Suiderstrand, gelys deur Deaudette Louw by Harcourts Cape Agulhas."),
    h1=("No transfer duty property in Struisbaai, L'Agulhas & Suiderstrand", "Geen oordragkoste eiendom in Struisbaai, L'Agulhas & Suiderstrand"),
    intro=(["Properties marked “No transfer duty” are usually sold by VAT-registered sellers, so transfer duty does not apply. Other costs, such as VAT and conveyancing fees, can still apply.",
            "Always confirm the exact costs for a specific property with Deaudette and your conveyancer."],
           ["Eiendomme gemerk “Geen oordragkoste” word gewoonlik deur BTW-geregistreerde verkopers verkoop, so oordragbelasting is nie van toepassing nie. Ander koste, soos BTW en transporteurskoste, kan steeds geld.",
            "Bevestig altyd die presiese koste vir 'n spesifieke eiendom by Deaudette en jou transporteur."])),
}
HUB_ORDER = ["all", "struisbaai", "lagulhas", "suiderstrand", "land", "ntd"]

SELL = dict(slug=("sell-your-house-struisbaai", "verkoop-jou-huis-struisbaai"),
    title=("Sell Your House in Struisbaai | free property assessment | Deaudette Louw", "Verkoop Jou Huis in Struisbaai | Gratis Waardasie | Deaudette Louw"),
    desc=("Selling property in Struisbaai, L'Agulhas or Suiderstrand? Get a free, no-obligation property assessment from Deaudette Louw at Harcourts Cape Agulhas.",
          "Verkoop eiendom in Struisbaai, L'Agulhas of Suiderstrand? Kry 'n gratis waardasie sonder verpligting by Deaudette Louw, Harcourts Cape Agulhas."),
    h1=("Sell your house in Struisbaai, L'Agulhas & Suiderstrand", "Verkoop jou huis in Struisbaai, L'Agulhas & Suiderstrand"),
    lead=("Thinking of selling at the southern tip? Deaudette Louw at Harcourts Cape Agulhas offers a free, no-obligation property assessment of your property.",
          "Dink jy daaraan om by die suidpunt te verkoop? Deaudette Louw by Harcourts Cape Agulhas bied 'n gratis waardasie van jou eiendom sonder verpligting."),
    steps=(("How it works", [("1. Ask for a property assessment", "Message or call Deaudette with the address of your property. The property assessment is free and carries no obligation."),
                              ("2. Agree a plan", "Talk through pricing and how your property will be marketed, including on this site and through the Harcourts Cape Agulhas listings."),
                              ("3. Sell with local support", "Deaudette handles enquiries and viewings and keeps you updated until the sale is concluded.")]),
           ("Hoe dit werk", [("1. Vra vir 'n waardasie", "Stuur 'n boodskap of bel Deaudette met die adres van jou eiendom. Die waardasie is gratis en sonder verpligting."),
                             ("2. Ooreenkom op 'n plan", "Bespreek prys en hoe jou eiendom bemark gaan word, ook op hierdie webwerf en deur die Harcourts Cape Agulhas-lyste."),
                             ("3. Verkoop met plaaslike ondersteuning", "Deaudette hanteer navrae en besigtigings en hou jou op hoogte tot die verkoop afgehandel is.")])),
    areas=("Areas covered: Struisbaai (including Oceanview Heights and Langezandt), L'Agulhas and Suiderstrand.",
           "Gebiede wat gedek word: Struisbaai (insluitend Oceanview Heights en Langezandt), L'Agulhas en Suiderstrand."))

CSS = """:root{--bg:#062150;--card:#0b2c60;--card2:#103877;--deep:#041838;--cyan:#00aeef;--cyan2:#5fd3ff;--line:rgba(255,255,255,.13);--muted:#a8c3e2}
*{box-sizing:border-box}html{background:var(--bg)}
body{margin:0;font-family:system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif;background:var(--bg);color:#fff;font-size:16px;line-height:1.5}
a{color:var(--cyan2)}a:focus-visible{outline:3px solid var(--cyan);outline-offset:2px}
.top{position:sticky;top:0;z-index:10;background:var(--deep);border-bottom:3px solid var(--cyan);display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 16px}
.mark{display:flex;align-items:baseline;gap:7px;text-decoration:none;color:#fff;white-space:nowrap}.mark b{font-size:1.3rem;font-weight:800}.mark span{color:var(--cyan);font-weight:600}
.btn{background:var(--cyan);color:var(--bg);font-weight:800;text-decoration:none;border-radius:20px;padding:8px 14px;font-size:.9rem;white-space:nowrap}
main{max-width:1000px;margin:0 auto;padding:18px 14px 30px}
nav.crumb{font-size:.85rem;color:var(--muted);margin-bottom:8px}nav.crumb a{color:var(--muted)}
h1{font-size:clamp(1.6rem,5.5vw,2.3rem);line-height:1.15;margin:4px 0 10px}
h2{font-size:1.25rem;margin:26px 0 10px;color:var(--cyan)}h3{margin:0;font-size:1.02rem}
.lead{font-size:1.05rem;margin:0 0 10px}.small{font-size:.85rem;color:var(--muted)}
.cta{display:flex;align-items:center;gap:12px;flex-wrap:wrap;background:linear-gradient(135deg,var(--card2),#0b4a85);border:1px solid var(--line);border-radius:16px;padding:14px;margin:14px 0}
.cta div{flex:1;min-width:200px}.cta b{display:block}
.acts{display:flex;gap:8px;flex-wrap:wrap}
.acts a{font-size:.88rem;font-weight:700;text-decoration:none;border:1.5px solid var(--line);border-radius:10px;padding:8px 12px;color:#fff}
.acts a.pri{background:var(--cyan);border-color:var(--cyan);color:var(--bg)}.acts a.wa{background:#25d366;border-color:#25d366;color:#fff}
.plist{display:grid;gap:14px;margin-top:12px}@media(min-width:640px){.plist{grid-template-columns:1fr 1fr}}@media(min-width:960px){.plist{grid-template-columns:1fr 1fr 1fr}}
.prop{background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden;display:flex;flex-direction:column}
.prop .ph{position:relative;display:block;aspect-ratio:16/10;background:var(--deep)}
.prop .ph img{width:100%;height:100%;object-fit:cover;display:block}
.prop .pr{position:absolute;left:10px;bottom:10px;background:var(--bg);color:#fff;font-weight:800;border-radius:10px;padding:5px 10px;border:1px solid var(--cyan)}
.prop .bdg{position:absolute;left:10px;top:10px;display:flex;gap:5px;flex-wrap:wrap}
.prop .bdg span{font-size:.7rem;font-weight:800;border-radius:8px;padding:3px 7px;letter-spacing:.3px;text-transform:uppercase}
.bdg .uo{background:#ffc83d;color:var(--bg)}.bdg .nt{background:var(--cyan);color:var(--bg)}
.prop .pb{padding:12px;display:flex;flex-direction:column;gap:6px;flex:1}
.prop h3 a{color:#fff;text-decoration:none}.prop .loc{font-size:.84rem;color:var(--muted)}
.specs{display:flex;gap:12px;flex-wrap:wrap;font-size:.88rem;font-weight:700}
.prop .acts{margin-top:auto;padding-top:6px}
.links{display:flex;gap:8px;flex-wrap:wrap;margin:6px 0}.links a{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:6px 12px;font-size:.88rem;text-decoration:none}
.steps{display:grid;gap:10px}@media(min-width:700px){.steps{grid-template-columns:repeat(3,1fr)}}
.steps div{background:var(--card2);border:1px solid var(--line);border-radius:14px;padding:12px 14px}.steps p{margin:6px 0 0;font-size:.92rem}
.agent{display:flex;align-items:center;gap:12px;flex-wrap:wrap;background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px;margin-top:24px}
.agent .av{flex:0 0 48px;height:48px;border-radius:50%;background:var(--cyan);color:var(--bg);display:grid;place-items:center;font-weight:800}
.agent div.t{flex:1;min-width:180px}.agent b{display:block}
footer{max-width:1000px;margin:0 auto;padding:6px 14px 40px;text-align:center;color:var(--muted);font-size:.85rem}
footer nav{line-height:2;margin-bottom:8px}footer a{font-weight:700;text-decoration:none;color:var(--cyan2);margin:0 6px}"""

# ----------------------------------------------------------------------------- LISTINGS
def load_listings(path):
    try:
        data = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(f"[warn] cannot read {path}: {e}")
        return None, []
    raw = data.get("listings") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        return data if isinstance(data, dict) else None, []
    out, seen = [], set()
    for p in raw:
        if not isinstance(p, dict): continue
        if not (PROP_TOWNS.search(p.get("suburb") or "") or PROP_TOWNS.search(p.get("url") or "")): continue
        key = safe_ref(p.get("ref")) or p.get("url") or json.dumps(p, sort_keys=True)
        if key in seen: continue
        seen.add(key)
        q = dict(p)
        q["town"] = town_of(p)
        q["kind"] = kind_of(p.get("type"))
        q["price_n"] = num(p.get("price"))
        q["ref_s"] = safe_ref(p.get("ref"))
        out.append(q)
    out.sort(key=lambda x: str(x.get("listed") or ""), reverse=True)
    return data, out

def fmt_date(iso, L):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(iso or ""))
    if not m: return ""
    y, mo, d = int(m[1]), int(m[2]), int(m[3])
    return f"{d} {(MONTHS_AF if L == 'af' else MONTHS_EN)[mo - 1]} {y}"

def card(p, L, site, idx):
    u = UI[L]
    fl = p.get("flags") or []
    title = (p.get("title") or "").strip() or f"{p['kind'].title()} in {TOWN_NAME[p['town']]}"
    price = money(p["price_n"]) if p["price_n"] else u["poa"]
    detail = None
    if p["ref_s"] and os.path.isfile(os.path.join(site, "homes", "property", p["ref_s"], "index.html")):
        detail = f"/homes/property/{p['ref_s']}/"
    p["_detail"] = detail
    msg = f"{u['waGreet']}{title} - {price} ({TOWN_NAME[p['town']]})" + (f" Ref {p['ref_s']}" if p["ref_s"] else "")
    wa = f"https://wa.me/{AGENT['wa']}?text={quote(msg)}"
    href = detail or wa
    ext = '' if detail else ' target="_blank" rel="noopener"'
    badges = ""
    if "under-offer" in fl: badges += f'<span class="uo">{u["uo"]}</span>'
    if "no-transfer-duty" in fl: badges += f'<span class="nt">{u["ntd"]}</span>'
    img = ""
    if p.get("image"):
        lazy = 'fetchpriority="high"' if idx < 2 else 'loading="lazy"'
        img = f'<img {lazy} decoding="async" width="640" height="400" src="{esc(p["image"])}" alt="{esc(title)}">'
    specs = []
    if num(p.get("beds")): specs.append(f'<span title="{u["bed"]}">🛏 {esc(int(num(p["beds"])) if num(p["beds"]) == int(num(p["beds"])) else num(p["beds"]))}</span>')
    if num(p.get("baths")): specs.append(f'<span title="{u["bath"]}">🛁 {esc(int(num(p["baths"])) if num(p["baths"]) == int(num(p["baths"])) else num(p["baths"]))}</span>')
    if num(p.get("garages")): specs.append(f'<span title="{u["gar"]}">🚗 {esc(int(num(p["garages"])))}</span>')
    if num(p.get("floor")): specs.append(f'<span title="{u["flr"]}">🏠 {esc(int(num(p["floor"])))} m²</span>')
    if num(p.get("land")): specs.append(f'<span title="{u["lnd"]}">📐 {esc(int(num(p["land"])))} m²</span>')
    return (f'<article class="prop"><a class="ph" href="{esc(href)}"{ext} aria-label="{esc(title)}">{img}<span class="pr">{esc(price)}</span>'
            f'<span class="bdg">{badges}</span></a><div class="pb"><h3><a href="{esc(href)}"{ext}>{esc(title)}</a></h3>'
            f'<div class="loc">📍 {esc(TOWN_NAME[p["town"]])}{" · Ref " + esc(p["ref_s"]) if p["ref_s"] else ""}</div>'
            f'{"<div class=specs>" + "".join(specs) + "</div>" if specs else ""}'
            f'<div class="acts"><a class="wa" href="{wa}" target="_blank" rel="noopener">💬 {u["enq"]}</a></div></div></article>')

# ----------------------------------------------------------------------------- PAGE SHELL
def url_of(slug):
    return f"{BASE}/{slug}/"

def agent_ld():
    return {"@type": "RealEstateAgent", "@id": BASE + "/#agent", "name": f"{AGENT['name']} - {AGENT['agency']}",
            "url": BASE + "/", "telephone": "+27" + AGENT["phone_tel"][1:], "email": AGENT["email"],
            "address": {"@type": "PostalAddress", "streetAddress": AGENT["street"], "addressLocality": AGENT["town"],
                        "postalCode": AGENT["postcode"], "addressRegion": "Western Cape", "addressCountry": "ZA"},
            "areaServed": ["Struisbaai", "L'Agulhas", "Suiderstrand"], "sameAs": [AGENT["facebook"]]}

def footer_nav(L, avail, own_slug_idx, other_slug):
    u = UI[L]; i = 1 if L == "af" else 0
    parts = [f'<a href="/{HUBS["all"]["slug"][i]}/">{u["props"]}</a>'] + \
            [f'<a href="/{HUBS[k]["slug"][i]}/">{TOWN_NAME[k]}</a>' for k in ("struisbaai", "lagulhas", "suiderstrand") if avail.get(k)] + \
            ([f'<a href="/{HUBS["land"]["slug"][i]}/">{"Vacant land" if L == "en" else "Erwe"}</a>'] if avail.get("land") else []) + \
            ([f'<a href="/{HUBS["ntd"]["slug"][i]}/">{u["ntd"]}</a>'] if avail.get("ntd") else []) + \
            [f'<a href="/{SELL["slug"][i]}/">{u["sell_nav"]}</a>']
    guide = [f'<a href="/{g[i]}/">{g[2 + i]}</a>' for g in GUIDE_NAV.values()]
    return (f'<nav aria-label="{u["props"]}">{" · ".join(parts)}<br>{" · ".join(guide)} · '
            f'<a href="/{other_slug}/" hreflang="{UI["af" if L == "en" else "en"]["lang"]}" lang="{UI["af" if L == "en" else "en"]["lang"]}">{u["other"]}</a></nav>')

def shell(L, slug_pair, title, desc, h1, body_html, ld, avail, crumb, noindex=False):
    u = UI[L]; i = 1 if L == "af" else 0
    canon, en_u, af_u = url_of(slug_pair[i]), url_of(slug_pair[0]), url_of(slug_pair[1])
    ppra = f"<br>PPRA FFC: {esc(PPRA_FFC)}" if PPRA_FFC else ""
    role = AGENT["role_af" if L == "af" else "role_en"]
    robots = '<meta name="robots" content="noindex,follow">' if noindex else ""
    return f"""<!DOCTYPE html>
<html lang="{u['lang']}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">{robots}
<link rel="canonical" href="{canon}">
<link rel="alternate" hreflang="en" href="{en_u}"><link rel="alternate" hreflang="af" href="{af_u}"><link rel="alternate" hreflang="x-default" href="{en_u}">
<meta property="og:type" content="website"><meta property="og:site_name" content="Southern Tip Insider">
<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{canon}"><meta property="og:image" content="{BASE}/hero.jpg">
<meta name="twitter:card" content="summary_large_image"><meta name="theme-color" content="#062150">
<link rel="icon" href="/icon-192.png"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<script async src="https://www.googletagmanager.com/gtag/js?id={GA_ID}"></script>
<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments)}}gtag('js',new Date());gtag('config','{GA_ID}');</script>
<script type="application/ld+json">{jsonld(ld)}</script>
<style>{CSS}</style></head><body>
<header class="top"><a class="mark" href="/" aria-label="Southern Tip Insider"><b>Harcourts</b><span>Cape Agulhas</span></a><a class="btn" href="/">{u['guide']} ›</a></header>
<main>
<nav class="crumb" aria-label="Breadcrumb"><a href="/">{u['home']}</a> › {esc(crumb)}</nav>
<h1>{esc(h1)}</h1>
{body_html}
<section class="agent" aria-label="{u['yourAgent']}"><div class="av">DL</div><div class="t"><b>{AGENT['name']}</b><span class="small">{role}, {AGENT['agency']}</span></div>
<div class="acts"><a class="wa" href="https://wa.me/{AGENT['wa']}?text={quote(u['waGeneral'])}" target="_blank" rel="noopener">💬 {u['wa']}</a><a class="pri" href="tel:{AGENT['phone_tel']}">📞 {u['call']} {AGENT['phone_display']}</a><a href="mailto:{AGENT['email']}">✉️ {u['mail']}</a></div></section>
</main>
<footer>{footer_nav(L, avail, i, slug_pair[1 - i])}{u['foot']}<br>{AGENT['name']}, {role}, {AGENT['agency']} · {AGENT['street']}, {AGENT['town']}{ppra}</footer>
</body></html>
"""

def write(site, slug, content):
    d = os.path.join(site, slug)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
        f.write(content)

# ----------------------------------------------------------------------------- BUILDERS
def build_hub(site, key, L, plist, avail, updated_iso):
    hub, u, i = HUBS[key], UI[L], 1 if L == "af" else 0
    slug_pair = hub["slug"]
    items = [p for p in plist if hub["filt"](p)]
    n = len(items)
    shown = items[:MAX_CARDS]
    cards = [card(p, L, site, idx) for idx, p in enumerate(shown)]
    body = "".join(f'<p class="lead">{esc(t)}</p>' for t in hub["intro"][i])
    d = fmt_date(updated_iso, L)
    body += f'<p class="small"><b>{u["count"](n)}</b>' + (f" · {esc(u['upd'](d))}" if d else "") + "</p>"
    if cards:
        body += f'<div class="plist">{"".join(cards)}</div><p class="small" style="margin-top:14px">{u["note"]}</p>'
    else:
        body += f'<div class="cta"><div>{u["empty"]}</div><a class="btn" href="/{HUBS["all"]["slug"][i]}/">{u["seeall"]} ›</a></div>'
    # links to guide pages and sell page (internal linking between guide and property)
    links = "".join(f'<a href="/{g[i]}/">{g[2 + i]}</a>' for g in GUIDE_NAV.values())
    body += f'<h2>{u["areas"]}</h2><div class="links">{links}</div>'
    body += (f'<div class="cta"><div><b>{u["sellh"]}</b><span class="small">{u["sellp"]}</span></div>'
             f'<a class="btn" href="/{SELL["slug"][i]}/">{u["val"]} ›</a></div>')
    canon = url_of(slug_pair[i])
    crumb = hub["h1"][i]
    ld_items = []
    for pos, p in enumerate(shown, 1):
        it = {"@type": "ListItem", "position": pos, "name": (p.get("title") or f"{p['kind'].title()} in {TOWN_NAME[p['town']]}")}
        if p.get("_detail"): it["url"] = BASE + p["_detail"]
        ld_items.append(it)
    graph = [{"@type": "CollectionPage", "@id": canon, "url": canon, "name": hub["title"][i], "description": hub["desc"][i],
              "inLanguage": u["lang"], "about": {"@type": "Place", "name": "Struisbaai, L'Agulhas and Suiderstrand"},
              "provider": {"@id": BASE + "/#agent"}},
             {"@type": "BreadcrumbList", "itemListElement": [
                 {"@type": "ListItem", "position": 1, "name": u["home"], "item": BASE + "/"},
                 {"@type": "ListItem", "position": 2, "name": crumb, "item": canon}]},
             agent_ld()]
    if ld_items: graph.insert(1, {"@type": "ItemList", "numberOfItems": len(ld_items), "itemListElement": ld_items})
    page = shell(L, slug_pair, hub["title"][i], hub["desc"][i], hub["h1"][i], body, {"@context": "https://schema.org", "@graph": graph},
                 avail, crumb, noindex=(n == 0))
    write(site, slug_pair[i], page)
    return n

def build_sell(site, L, avail):
    u, i = UI[L], 1 if L == "af" else 0
    heading, steps = SELL["steps"][i]
    body = f'<p class="lead">{esc(SELL["lead"][i])}</p>'
    waVal = f"https://wa.me/{AGENT['wa']}?text={quote(u['waVal'] + 'Struisbaai / L' + chr(39) + 'Agulhas / Suiderstrand: ')}"
    body += (f'<div class="cta"><div><b>{u["val"]}</b><span class="small">{u["sellp"]}</span></div>'
             f'<div class="acts"><a class="wa" href="{waVal}" target="_blank" rel="noopener">💬 {u["wa"]}</a>'
             f'<a class="pri" href="tel:{AGENT["phone_tel"]}">📞 {u["call"]} {AGENT["phone_display"]}</a></div></div>')
    body += f'<h2>{esc(heading)}</h2><div class="steps">' + "".join(f"<div><h3>{esc(a)}</h3><p>{esc(b)}</p></div>" for a, b in steps) + "</div>"
    body += f'<p class="small" style="margin-top:14px">{esc(SELL["areas"][i])}</p>'
    body += f'<div class="links"><a href="/{HUBS["all"]["slug"][i]}/">{u["props"]}</a></div>'
    canon = url_of(SELL["slug"][i])
    graph = [{"@type": "WebPage", "@id": canon, "url": canon, "name": SELL["title"][i], "description": SELL["desc"][i],
              "inLanguage": u["lang"], "about": {"@id": BASE + "/#agent"}},
             {"@type": "BreadcrumbList", "itemListElement": [
                 {"@type": "ListItem", "position": 1, "name": u["home"], "item": BASE + "/"},
                 {"@type": "ListItem", "position": 2, "name": SELL["h1"][i], "item": canon}]},
             agent_ld()]
    write(site, SELL["slug"][i], shell(L, SELL["slug"], SELL["title"][i], SELL["desc"][i], SELL["h1"][i], body,
                                       {"@context": "https://schema.org", "@graph": graph}, avail, SELL["h1"][i]))

def build_sitemap(site, avail, lastmod_hubs):
    urls = [(BASE + "/", lastmod_hubs)]
    for s in GUIDE_SLUGS:
        if os.path.isfile(os.path.join(site, s, "index.html")):   # only list guide pages that are actually uploaded
            urls.append((url_of(s), None))
    for k in HUB_ORDER:
        if avail.get(k):
            for i in (0, 1): urls.append((url_of(HUBS[k]["slug"][i]), lastmod_hubs))
    for i in (0, 1): urls.append((url_of(SELL["slug"][i]), None))
    detail = sorted(glob.glob(os.path.join(site, "homes", "property", "*", "index.html")))
    for f in detail:
        ref = os.path.basename(os.path.dirname(f))
        if safe_ref(ref): urls.append((f"{BASE}/homes/property/{ref}/", None))
    seen, rows = set(), []
    for u_, lm in urls:
        if u_ in seen: continue
        seen.add(u_)
        rows.append(f"  <url>\n    <loc>{esc(u_)}</loc>\n" + (f"    <lastmod>{lm}</lastmod>\n" if lm else "") + "  </url>\n")
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(rows) + "</urlset>\n"
    with open(os.path.join(site, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write(xml)
    return len(rows), len(detail)

# ----------------------------------------------------------------------------- MAIN
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=".")
    ap.add_argument("--listings", default=None)
    ap.add_argument("--today", default=None)
    a = ap.parse_args()
    site = a.site
    path = a.listings or os.path.join(site, "listings.json")
    data, plist = load_listings(path)
    updated = (data or {}).get("updatedAt") if isinstance(data, dict) else None
    m = re.match(r"\d{4}-\d{2}-\d{2}", str(updated or ""))
    lastmod = m.group(0) if m else (a.today or date.today().isoformat())

    avail = {}
    counts = {}
    for k in HUB_ORDER:
        counts[k] = len([p for p in plist if HUBS[k]["filt"](p)])
        avail[k] = counts[k] > 0

    if not plist:
        print("[warn] No listings found. Existing property hub pages are left untouched; building seller pages + sitemap only.")
        # keep whatever hubs already exist on disk in the sitemap
        for k in HUB_ORDER:
            fs = [os.path.join(site, sl, "index.html") for sl in HUBS[k]["slug"]]
            avail[k] = all(os.path.isfile(f) for f in fs) and not any("noindex" in open(f, encoding="utf-8").read(2000) for f in fs)
    else:
        for k in HUB_ORDER:
            for L in ("en", "af"):
                build_hub(site, k, L, plist, avail, updated)

    for L in ("en", "af"):
        build_sell(site, L, avail)
    total, detail = build_sitemap(site, avail, lastmod)
    print(f"listings: {len(plist)} | hubs with stock: {[k for k in HUB_ORDER if avail[k]]} | detail pages in sitemap: {detail} | sitemap urls: {total}")

if __name__ == "__main__":
    sys.exit(main())
