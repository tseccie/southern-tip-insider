#!/usr/bin/env python3
"""
HOMES SITE BUILDER - runs every night on GitHub Actions.

Reads Ronel Breedt's current Harcourts Cape Agulhas listings, downloads ALL the
photos shown on each listing, and builds a complete mobile-friendly website
(overview page with filters + one full page per property) into the  homes/  folder.
Netlify then publishes that folder automatically.

Output (all inside homes/):
  index.html                    overview with filters
  property/<ref>/index.html     full detail page + photo gallery
  img/<ref>/...                 every photo (full size, thumbnail, cover)
  assets/                       style, script, logo, Deaudette's photo
  listings.json                 the data behind the site
"""
import glob, hashlib, html, io, json, os, re, shutil, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, quote

import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageChops, ImageOps

try:  # AVIF support on older Pillow builds
    import pillow_avif  # noqa: F401
except Exception:
    pass

# =============================================================== SETTINGS
AGENT_URL = "https://www.harcourts.co.za/results/agent/11834/"      # Ronel Breedt
BASE = "https://www.harcourts.co.za"

CONTACT_NAME = "Deaudette Louw"
CONTACT_ROLE = "Property Practitioner · Harcourts Cape Agulhas"
CONTACT_PHONE_DISPLAY = "084 608 3407"
CONTACT_PHONE_INTL = "27846083407"                     # for tel: and WhatsApp
CONTACT_EMAIL = "deaudette.louw@harcourts.co.za"
CONTACT_FFC = "FFC 202634112960000"
LISTING_AGENT_LINE = "Listed by Ronel Breedt · marketed in co-operation with Deaudette Louw"

SITE_TITLE = "Homes & Stands for Sale · Southern Tip"
SITE_URL = ""            # e.g. "https://yoursite.netlify.app/homes"  (no slash at the end).
                         # Needed so Facebook shows the cover photo when you share a link.

INCLUDE_UNDER_OFFER = True      # show "Under offer" listings with a ribbon
ONLY_AREAS = None               # None = every area. Or e.g. ["Struisbaai", "Agulhas"]
MAX_PHOTOS = 60                 # safety limit per property
OUT = "homes"
DEBUG = ".homes-debug"
LOGO_SRC = "assets/harcourts-logo.png"
HEADSHOT_SRC = "assets/deaudette.jpg"

HEAD = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124 Safari/537.36",
        "Accept-Language": "en-ZA,en;q=0.9"}
SAST = timezone(timedelta(hours=2))


# =============================================================== HTTP
def get(url, **kw):
    headers = dict(HEAD)
    headers.update(kw.pop("headers", {}))
    for attempt in range(3):
        try:
            r = requests.get(url, headers=headers, timeout=40, **kw)
            if r.status_code == 200:
                return r
            print(f"  HTTP {r.status_code} for {url}")
            if r.status_code in (403, 404):
                break
        except Exception as e:
            print(f"  error {e} for {url}")
        time.sleep(2)
    return None


# =============================================================== SCRAPING
LISTING_RE = re.compile(r"/results/residential/for-sale/[^\"'\s?#]+?/(\d{5,})/?")


def find_listing_links(page_html):
    """{id: (url, card_text)}. The card text only ever comes from a container that holds
    ONE listing, so prices/status can never leak in from the neighbouring card."""
    soup = BeautifulSoup(page_html, "html.parser")

    def ids_in(node):
        return {m.group(1) for a in node.find_all("a", href=True) for m in [LISTING_RE.search(a["href"])] if m}

    found = {}
    for a in soup.find_all("a", href=True):
        m = LISTING_RE.search(a["href"])
        if not m:
            continue
        lid = m.group(1)
        text = a.get_text(" ", strip=True)
        node = a
        for _ in range(4):
            if len(text) >= 25 or node.parent is None:
                break
            if ids_in(node.parent) - {lid}:
                break                      # parent holds other listings too - stop here
            node = node.parent
            text = node.get_text(" ", strip=True)
        url = urljoin(BASE, a["href"])
        if lid not in found or len(text) > len(found[lid][1]):
            found[lid] = (url, text)
    return found


def collect_listings():
    all_links, page = {}, 1
    while page <= 10:
        url = AGENT_URL if page == 1 else f"{AGENT_URL}?page={page}"
        print(f"Results page {page}")
        r = get(url)
        if r is None:
            break
        links = find_listing_links(r.text)
        new = {k: v for k, v in links.items() if k not in all_links}
        print(f"  {len(links)} listings on page, {len(new)} new")
        if not new:
            break
        all_links.update(new)
        page += 1
    return all_links


PRICE_RES = [
    re.compile(r"R\s?(\d{1,3}(?:[,.]\d{3})+)(?!\d)"),
    re.compile(r"R\s?(\d{1,3}(?:[\s\u00a0]\d{3}(?!\d|\s?m))+)(?!\d)"),
    re.compile(r"R\s?(\d{4,9})(?!\d)"),
]


def extract_price(txt):
    if not txt:
        return ""
    for rx in PRICE_RES:
        m = rx.search(txt)
        if m:
            digits = re.sub(r"\D", "", m.group(1))
            if len(digits) >= 5:
                return "R" + f"{int(digits):,}".replace(",", " ")
    if re.search(r"\bPOA\b|Price on (?:request|application)", txt, re.I):
        return "POA"
    return ""


def price_number(price):
    d = re.sub(r"\D", "", price or "")
    return int(d) if d else 0


# ------------------------------------------------------------- photos
IMG_URL_RE = re.compile(
    r"https?://[^\s\"'<>\\)\],]+?\.(?:jpe?g|png|webp|avif)(?:\?[^\s\"'<>\\)\],]*)?", re.I)
SIZE_SUFFIX_RE = re.compile(r"_t_c_w_(\d+)_h_(\d+)", re.I)
HASH_RE = re.compile(r"/(\d+_[0-9a-f]{32})", re.I)
JUNK_RE = re.compile(r"theme-settings|logo|avatar|agent|profile|icon|sprite|favicon|flag|"
                     r"placeholder|banner|team|staff|office", re.I)
CUT_RE = re.compile(r"(?i)(similar|related|nearby|other|more)\s+(properties|listings)|"
                    r"you may also like|recently viewed|more from this agent")


def normalise_html(raw):
    s = raw.replace("\\/", "/").replace("\\u002F", "/").replace("\\u002f", "/")
    s = s.replace("&amp;", "&")
    return s


def photo_key(url):
    m = HASH_RE.search(url)
    if m:
        return m.group(1).lower()
    base = url.split("?")[0].rsplit("/", 1)[-1]
    return SIZE_SUFFIX_RE.sub("", os.path.splitext(base)[0]).lower()


def find_photos(raw_html, og_image=None):
    """Return an ordered list of photos: [{'key':..., 'variants':[urls best-first]}]"""
    s = normalise_html(raw_html)
    m = CUT_RE.search(s)
    if m:
        s = s[:m.start()]
    urls = [u.rstrip(".,;") for u in IMG_URL_RE.findall(s)]
    if og_image:
        urls.insert(0, og_image)

    own = [u for u in urls if "/residential/" in u]
    pool = own if own else [u for u in urls if not JUNK_RE.search(u)]

    order, groups = [], {}
    for u in pool:
        k = photo_key(u)
        if k not in groups:
            groups[k] = []
            order.append(k)
        if u not in groups[k]:
            groups[k].append(u)

    photos = []
    for k in order[:MAX_PHOTOS]:
        variants = groups[k]

        def width(u):
            m2 = SIZE_SUFFIX_RE.search(u)
            return int(m2.group(1)) if m2 else 99999      # no suffix = original
        variants = sorted(variants, key=width, reverse=True)
        # also try the original (suffix removed) in common formats
        extra = []
        for u in variants:
            if SIZE_SUFFIX_RE.search(u):
                stem = SIZE_SUFFIX_RE.sub("", u.split("?")[0])
                root, ext = os.path.splitext(stem)
                for e in (".jpg", ".jpeg", ".png", ".webp", ext):
                    cand = root + e
                    if cand not in variants and cand not in extra:
                        extra.append(cand)
        photos.append({"key": k, "variants": (variants[:1] + extra[:4] + variants[1:3])[:6]})
    return photos


# ------------------------------------------------------------- detail page
SECTION_HEADS = ["Interior", "Exterior", "Scenery / Views", "Sizes", "Additional Amenities",
                 "Security", "Other", "Features"]
SKIP_FEATURES = re.compile(r"^(Land Size|Floor Size|Sizes)\b", re.I)


def clean_lines(soup):
    for t in soup(["script", "style", "noscript", "svg"]):
        t.decompose()
    lines = [re.sub(r"\s+", " ", l).strip() for l in soup.get_text("\n").split("\n")]
    lines = [l for l in lines if l]
    out, i = [], 0
    while i < len(lines):
        l = lines[i]
        if re.fullmatch(r"\d+(?:\.\d)?", l) and i + 1 < len(lines) and re.match(r"[A-Za-z]", lines[i + 1]):
            out.append(f"{l} {lines[i + 1]}")
            i += 2
            continue
        out.append(l)
        i += 1
    return out


def parse_features(lines):
    start = next((i for i, l in enumerate(lines) if l == "Features"), None)
    if start is None:
        return {}
    end = next((i for i in range(start + 1, len(lines))
                if lines[i] in ("Listing Info", "Location", "Finance")), len(lines))
    feats, cur = {}, "Features"
    heads = set(SECTION_HEADS)
    for l in lines[start + 1:end]:
        if l in heads:
            cur = l
            feats.setdefault(cur, [])
            continue
        if SKIP_FEATURES.match(l) or re.fullmatch(r"[\d.,\s]+m²", l):
            continue
        feats.setdefault(cur, []).append(l)
    return {k: v for k, v in feats.items() if v and k != "Sizes"}


def parse_description(lines, meta_desc):
    idx = next((i for i, l in enumerate(lines) if "Monthly Bond Repayment" in l), None)
    paras = []
    if idx is not None:
        j = idx + 1
        if j < len(lines) and re.fullmatch(r"R?\s?[\d\s,.]+", lines[j]):
            j += 1
        while j < len(lines) and not re.match(r"(Monthly Rates|Monthly Levies|Rates|Levies|Features)\b", lines[j]):
            if len(lines[j]) > 3:
                paras.append(lines[j])
            j += 1
    if not paras and meta_desc:
        paras = [meta_desc]
    return paras


def parse_detail(lid, url, card_text):
    r = get(url)
    if r is None:
        return None
    raw = r.text
    soup = BeautifulSoup(raw, "html.parser")
    og_title = (soup.find("meta", property="og:title") or {}).get("content") or ""
    og_desc = (soup.find("meta", property="og:description") or {}).get("content") or \
              (soup.find("meta", attrs={"name": "description"}) or {}).get("content") or ""
    og_image = (soup.find("meta", property="og:image") or {}).get("content")
    title = (og_title or (soup.title.string if soup.title else "") or "")
    title = title.replace("| Harcourts South Africa", "").strip()

    photos = find_photos(raw, og_image)
    lines = clean_lines(soup)
    flat = " ".join(lines)
    head = flat[:1500]

    m = re.match(r"^(.*?)\s+(For Sale|Sold|To Let)\s+in\s+(.+)$", title, re.I)
    desc, status_word, area = (m.group(1), m.group(2), m.group(3)) if m else (title, "", "")
    area = area.split("|")[0].strip()

    sold = status_word.lower() == "sold" or re.search(r"\bSold in\b", title) is not None
    under_offer = bool(re.search(r"under offer", head, re.I) or re.search(r"under offer", card_text, re.I))
    reduced = bool(re.search(r"\breduced\b", head, re.I) or re.search(r"\breduced\b", card_text, re.I))

    price = (extract_price(card_text) or extract_price(title) or extract_price(og_desc)
             or extract_price(head) or extract_price(flat[:6000]))

    web_ref = (re.search(r"Web Ref\.?\s*(RL\d+)", flat) or [None, f"id{lid}"])[1]
    bed = re.search(r"(\d+)\s+Bedrooms?", head) or re.search(r"(\d+)\s+Bedrooms?", flat)
    bath = re.search(r"(\d+(?:\.\d)?)\s+Bathrooms?", head) or re.search(r"(\d+(?:\.\d)?)\s+Bathrooms?", flat)
    features = parse_features(lines)
    feat_text = " ".join(" ".join(v) for v in features.values())
    park = re.search(r"(\d+)\s+Parkings?", feat_text)
    garage = re.search(r"(\d+)\s+Garages?", feat_text)

    def size(label):
        mm = re.search(label + r"\s*:?\s*([\d][\d\s,.]*)\s*m²", flat, re.I)
        if not mm:
            return ""
        v = mm.group(1).strip().replace(" ", "").replace(",", "")
        try:
            f = float(v)
            return f"{int(f):,}".replace(",", " ") if f == int(f) else v
        except ValueError:
            return v
    land, floor = size("Land size"), size("Floor size")
    if not land:
        t = re.search(r"([\d][\d\s,.]*)\s*m²", desc)
        land = re.sub(r"[\s,]", "", t.group(1)) if t else ""

    def money(label):
        mm = re.search(label + r"\s*R\s?([\d][\d\s,.]*\d)", flat)
        return ("R" + re.sub(r"[\s,.]", " ", mm.group(1)).strip()) if mm else ""
    rates, levies = money("Monthly Rates"), money("Monthly Levies")

    dl = re.search(r"Date Listed\s*(\d{2})-(\d{2})-(\d{2})", flat)
    date_listed = f"20{dl.group(3)}-{dl.group(2)}-{dl.group(1)}" if dl else ""

    ref_idx = next((i for i, l in enumerate(lines) if "Web Ref" in l), None)
    headline = ""
    if ref_idx and ref_idx > 0:
        cand = lines[ref_idx - 1]
        if (5 < len(cand) < 140 and not re.search(r"R\s?\d", cand) and "Bedroom" not in cand
                and not re.match(r"^\d+(\.\d)?\s+(Bed|Bath|Park|Garage)", cand, re.I)
                and not re.fullmatch(r"(?i)(under offer|reduced|new|sold|exclusive mandate|private sale)", cand)):
            headline = cand

    ptype = re.sub(r"^\d+\s*Bedrooms?\s*", "", desc)
    ptype = re.sub(r"^[\d.,\s]*m²\s*", "", ptype).strip() or desc

    return dict(id=lid, ref=web_ref, title=title, desc=desc, type=ptype, area=area, price=price,
                bed=bed.group(1) if bed else "", bath=bath.group(1) if bath else "",
                park=park.group(1) if park else "", garage=garage.group(1) if garage else "",
                land=land, floor=floor, rates=rates, levies=levies, date_listed=date_listed,
                headline=headline, description=parse_description(lines, og_desc), features=features,
                sold=sold, under_offer=under_offer, reduced=reduced,
                photos=photos, _source=url, _raw=raw)


# ------------------------------------------------------------- images
def save_jpg(img, path, max_w, quality):
    im = img
    if im.width > max_w:
        im = im.resize((max_w, int(im.height * max_w / im.width)), Image.LANCZOS)
    im.save(path, "JPEG", quality=quality, optimize=True, progressive=True)


def fetch_image(variants):
    """Try variants best-first; return the widest PIL image found (stop early if >= 1200px)."""
    best = None
    for u in variants:
        r = get(u, headers={"Referer": BASE + "/"})
        if r is None:
            continue
        try:
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(r.content))).convert("RGB")
        except Exception:
            continue
        if best is None or im.width > best.width:
            best = im
        if best.width >= 1200:
            break
    return best


def process_photo(args):
    folder, idx, photo = args
    h = hashlib.sha1(photo["key"].encode()).hexdigest()[:12]
    full, small, cover = (os.path.join(folder, f"{h}{s}.jpg") for s in ("", "_s", "_c"))
    need_cover = idx == 0
    if os.path.exists(full) and os.path.exists(small) and (not need_cover or os.path.exists(cover)):
        return h
    im = fetch_image(photo["variants"])
    if im is None:
        return None
    save_jpg(im, full, 1400, 80)
    save_jpg(im, small, 240, 70)
    if need_cover:
        save_jpg(im, cover, 720, 78)
    return h


def download_listing_photos(l):
    folder = os.path.join(OUT, "img", l["ref"])
    os.makedirs(folder, exist_ok=True)
    jobs = [(folder, i, p) for i, p in enumerate(l["photos"])]
    with ThreadPoolExecutor(max_workers=6) as ex:
        hashes = list(ex.map(process_photo, jobs))
    ok = [h for h in hashes if h]
    # first good photo needs a cover
    if ok:
        c = os.path.join(folder, f"{ok[0]}_c.jpg")
        if not os.path.exists(c):
            im = Image.open(os.path.join(folder, f"{ok[0]}.jpg"))
            save_jpg(im, c, 720, 78)
    # tidy: remove files no longer used
    keep = set()
    for h in ok:
        keep |= {f"{h}.jpg", f"{h}_s.jpg"}
    if ok:
        keep.add(f"{ok[0]}_c.jpg")
    for f in os.listdir(folder):
        if f not in keep:
            os.remove(os.path.join(folder, f))
    return ok


# =============================================================== HTML
CSS = r"""
:root{--navy:#001F49;--cyan:#00AEEF;--light:#E8F6FD;--ink:#12243f;--mute:#5b6b82;--line:#dbe6f0;--bg:#f5f9fc}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;font-family:"Segoe UI",system-ui,-apple-system,Roboto,Arial,sans-serif;color:var(--ink);background:var(--bg);line-height:1.5}
a{color:inherit;text-decoration:none}img{max-width:100%;display:block}
.top{background:var(--navy);color:#fff;position:sticky;top:0;z-index:30;box-shadow:0 2px 10px rgba(0,0,0,.25)}
.top .in{max-width:1200px;margin:auto;padding:8px 16px;display:flex;align-items:center;gap:14px}
.top img.logo{height:44px;width:auto}
.top .sp{flex:1}
.top .who{display:flex;align-items:center;gap:10px;font-size:14px}
.top .who img{width:40px;height:40px;border-radius:50%;object-fit:cover;object-position:top;border:2px solid var(--cyan)}
.top .who b{display:block;line-height:1.1}.top .who span{color:#9fdcf7;font-size:12px}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;padding:11px 18px;border-radius:10px;font-weight:700;font-size:15px;border:0;cursor:pointer}
.btn.cyan{background:var(--cyan);color:#00152f}.btn.wa{background:#25D366;color:#06301a}.btn.ghost{background:#fff;color:var(--navy);border:2px solid var(--navy)}
.btn.sm{padding:8px 14px;font-size:14px}
.hero{background:linear-gradient(135deg,var(--navy),#06336e);color:#fff;padding:34px 16px 26px}
.hero .in{max-width:1200px;margin:auto}
.hero h1{margin:0 0 6px;font-size:clamp(24px,4.5vw,40px);line-height:1.15}
.hero p{margin:0;color:#bfe8fb;font-size:clamp(15px,2.2vw,18px)}
.wrap{max-width:1200px;margin:auto;padding:18px 16px 90px}
.filters{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:4px 0 16px;background:#fff;border:1px solid var(--line);border-radius:14px;padding:12px}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{border:1.5px solid var(--line);background:#fff;border-radius:999px;padding:6px 13px;font-size:14px;cursor:pointer;color:var(--navy);font-weight:600}
.chip.on{background:var(--navy);border-color:var(--navy);color:#fff}
.filters select,.filters input{border:1.5px solid var(--line);border-radius:10px;padding:8px 10px;font-size:14px;background:#fff;color:var(--ink)}
.filters input{min-width:150px}
.count{margin:0 0 12px;color:var(--mute);font-size:14px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:18px}
.card{background:#fff;border-radius:16px;overflow:hidden;border:1px solid var(--line);display:flex;flex-direction:column;transition:transform .15s,box-shadow .15s}
.card:hover{transform:translateY(-3px);box-shadow:0 10px 24px rgba(0,31,73,.15)}
.card .ph{position:relative;aspect-ratio:3/2;background:var(--light)}
.card .ph img{width:100%;height:100%;object-fit:cover}
.badge{position:absolute;left:10px;top:10px;background:var(--cyan);color:#00152f;font-weight:800;font-size:12px;letter-spacing:.04em;padding:4px 10px;border-radius:999px;text-transform:uppercase}
.badge.uo{background:#ffb703}.badge.rd{background:#ff6b6b;color:#fff}
.badge + .badge{top:40px}
.count-pill{position:absolute;right:10px;bottom:10px;background:rgba(0,31,73,.85);color:#fff;font-size:12px;padding:3px 9px;border-radius:999px}
.card .bd{padding:12px 14px 14px}
.price{font-size:22px;font-weight:800;color:var(--navy)}
.card .t{font-weight:600;margin-top:2px}.card .ar{color:var(--mute);font-size:14px}
.facts{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:8px;font-size:14px;color:var(--ink)}
.facts span{display:inline-flex;align-items:center;gap:5px}
.facts svg{width:17px;height:17px;fill:none;stroke:var(--cyan);stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.empty{padding:40px;text-align:center;color:var(--mute);display:none}
.back{display:inline-block;margin:6px 0 12px;color:var(--navy);font-weight:600}
.g2{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(300px,1fr);gap:22px;align-items:start}
.stage{position:relative;background:#0b1b33;border-radius:16px;overflow:hidden;aspect-ratio:3/2;cursor:zoom-in}
.stage img{width:100%;height:100%;object-fit:contain}
.nav{position:absolute;top:50%;transform:translateY(-50%);width:44px;height:44px;border-radius:50%;border:0;background:rgba(255,255,255,.9);color:var(--navy);font-size:22px;cursor:pointer;font-weight:700}
.nav.p{left:10px}.nav.n{right:10px}
.counter{position:absolute;right:10px;bottom:10px;background:rgba(0,31,73,.85);color:#fff;border-radius:999px;font-size:13px;padding:3px 10px}
.thumbs{display:flex;gap:8px;overflow-x:auto;padding:10px 2px 4px;scroll-snap-type:x proximity}
.thumbs button{flex:0 0 auto;border:2px solid transparent;border-radius:10px;overflow:hidden;padding:0;cursor:pointer;background:none;scroll-snap-align:start}
.thumbs button.on{border-color:var(--cyan)}
.thumbs img{width:96px;height:68px;object-fit:cover}
.side{background:#fff;border:1px solid var(--line);border-radius:16px;padding:18px;position:sticky;top:76px}
.side .price{font-size:30px}
.side h1{font-size:20px;margin:4px 0 0}
.side .ar{color:var(--mute)}
.kf{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:14px 0}
.kf div{background:var(--light);border-radius:10px;padding:9px 6px;text-align:center}
.kf b{display:block;font-size:19px;color:var(--navy)}.kf span{font-size:12px;color:var(--mute)}
.agent{display:flex;gap:12px;align-items:center;border-top:1px solid var(--line);padding-top:14px;margin-top:6px}
.agent img{width:64px;height:64px;border-radius:50%;object-fit:cover;object-position:top;border:3px solid var(--cyan)}
.agent b{display:block}.agent span{color:var(--mute);font-size:13px}
.cta{display:grid;gap:8px;margin-top:12px}
.sec{background:#fff;border:1px solid var(--line);border-radius:16px;padding:20px;margin-top:20px}
.sec h2{margin:0 0 10px;font-size:20px;color:var(--navy)}.sec h3{margin:16px 0 6px;font-size:15px;color:var(--navy);text-transform:uppercase;letter-spacing:.05em}
.sec p{margin:0 0 10px}
.tags{display:flex;flex-wrap:wrap;gap:6px;margin:0;padding:0;list-style:none}
.tags li{background:var(--light);border-radius:8px;padding:5px 10px;font-size:14px}
table.d{width:100%;border-collapse:collapse}
table.d td{padding:8px 4px;border-bottom:1px solid var(--line);font-size:15px}
table.d td:first-child{color:var(--mute);width:42%}
.foot{background:var(--navy);color:#bfe8fb;margin-top:30px;padding:26px 16px;font-size:13px}
.foot .in{max-width:1200px;margin:auto}.foot b{color:#fff}
.bar{display:none}
.lb{position:fixed;inset:0;background:rgba(2,10,24,.96);z-index:100;display:none;align-items:center;justify-content:center}
.lb.on{display:flex}.lb img{max-width:96vw;max-height:90vh;object-fit:contain}
.lb .x{position:absolute;top:12px;right:14px;background:none;border:0;color:#fff;font-size:34px;cursor:pointer}
.lb .nav{background:rgba(255,255,255,.15);color:#fff}
.lb .cnt{position:absolute;bottom:14px;left:0;right:0;text-align:center;color:#cfe;font-size:14px}
@media(max-width:900px){
 .g2{grid-template-columns:1fr}.side{position:static}
 .top .who span,.top .who b{display:none}
 .bar{display:grid;grid-template-columns:1fr 1fr;gap:8px;position:fixed;left:0;right:0;bottom:0;background:#fff;padding:10px 12px;box-shadow:0 -4px 16px rgba(0,0,0,.18);z-index:40}
 .bar .btn{padding:13px 8px}
}
"""

JS = r"""
(function(){
 var $=function(s,c){return (c||document).querySelector(s)},$$=function(s,c){return [].slice.call((c||document).querySelectorAll(s))};
 /* ---------- overview filters ---------- */
 var grid=$('#grid');
 if(grid){
  var cards=$$('.card',grid),state={area:'all',type:'all',sort:'price-asc',q:'',beds:0,max:0};
  var cnt=$('#count'),empty=$('#empty');
  function apply(){
   var shown=0;
   cards.forEach(function(c){
    var ok=(state.area==='all'||c.dataset.area===state.area)&&(state.type==='all'||c.dataset.type===state.type)
     &&(!state.beds||(+c.dataset.beds||0)>=state.beds)&&(!state.max||(+c.dataset.price>0&&+c.dataset.price<=state.max))
     &&(!state.q||c.dataset.search.indexOf(state.q)>-1);
    c.style.display=ok?'':'none';if(ok)shown++;
   });
   var vis=cards.filter(function(c){return c.style.display!=='none'});
   vis.sort(function(a,b){
    if(state.sort==='price-asc')return (+a.dataset.price||9e12)-(+b.dataset.price||9e12);
    if(state.sort==='price-desc')return (+b.dataset.price||0)-(+a.dataset.price||0);
    return (b.dataset.date||'').localeCompare(a.dataset.date||'');
   }).forEach(function(c){grid.appendChild(c)});
   cnt.textContent=shown+(shown===1?' property':' properties');
   empty.style.display=shown?'none':'block';
  }
  $$('.chips').forEach(function(box){
   box.addEventListener('click',function(e){
    var b=e.target.closest('.chip');if(!b)return;
    $$('.chip',box).forEach(function(x){x.classList.remove('on')});b.classList.add('on');
    state[box.dataset.k]=b.dataset.v;apply();
   });
  });
  $('#sort').addEventListener('change',function(e){state.sort=e.target.value;apply()});
  $('#beds').addEventListener('change',function(e){state.beds=+e.target.value;apply()});
  $('#max').addEventListener('change',function(e){state.max=+e.target.value;apply()});
  $('#q').addEventListener('input',function(e){state.q=e.target.value.toLowerCase().trim();apply()});
  apply();
 }
 /* ---------- gallery ---------- */
 var stage=$('#stage');
 if(stage){
  var thumbs=$$('.thumbs button'),i=0,main=$('#main'),ctr=$('#ctr'),lb=$('#lb'),lbi=$('#lbi'),lbc=$('#lbc');
  function show(n){
   i=(n+thumbs.length)%thumbs.length;
   var t=thumbs[i];main.src=t.dataset.full;main.alt=t.dataset.alt||'';
   thumbs.forEach(function(x){x.classList.remove('on')});t.classList.add('on');
   ctr.textContent=(i+1)+' / '+thumbs.length;
   if(t.scrollIntoView)t.scrollIntoView({block:'nearest',inline:'center',behavior:'smooth'});
   if(lb.classList.contains('on')){lbi.src=t.dataset.full;lbc.textContent=ctr.textContent}
  }
  thumbs.forEach(function(t,n){t.addEventListener('click',function(){show(n)})});
  $$('.nav.p').forEach(function(b){b.addEventListener('click',function(e){e.stopPropagation();show(i-1)})});
  $$('.nav.n').forEach(function(b){b.addEventListener('click',function(e){e.stopPropagation();show(i+1)})});
  function open(){lb.classList.add('on');lbi.src=thumbs[i].dataset.full;lbc.textContent=ctr.textContent}
  function close(){lb.classList.remove('on')}
  stage.addEventListener('click',open);$('#lbx').addEventListener('click',close);
  lb.addEventListener('click',function(e){if(e.target===lb)close()});
  document.addEventListener('keydown',function(e){
   if(e.key==='ArrowLeft')show(i-1);else if(e.key==='ArrowRight')show(i+1);else if(e.key==='Escape')close();
  });
  var sx=null;[stage,lb].forEach(function(el){
   el.addEventListener('touchstart',function(e){sx=e.touches[0].clientX},{passive:true});
   el.addEventListener('touchend',function(e){if(sx===null)return;var dx=e.changedTouches[0].clientX-sx;
    if(Math.abs(dx)>45){show(i+(dx<0?1:-1));e.preventDefault&&0}sx=null},{passive:true});
  });
  if(thumbs.length<2){$$('.nav').forEach(function(b){b.style.display='none'})}
  show(0);
 }
 var sh=$('#share');
 if(sh)sh.addEventListener('click',function(){
  var d={title:document.title,url:location.href};
  if(navigator.share){navigator.share(d).catch(function(){})}
  else if(navigator.clipboard){navigator.clipboard.writeText(d.url);sh.textContent='Link copied ✓'}
 });
})();
"""

ICON_BED = '<svg viewBox="0 0 24 24"><path d="M3 18V7M3 13h18v5M21 13V9a2 2 0 0 0-2-2h-8v6"/><circle cx="7" cy="10" r="1.5"/></svg>'
ICON_BATH = '<svg viewBox="0 0 24 24"><path d="M4 12h16v3a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4zM6 12V6a2 2 0 0 1 4 0M7 19l-1 2M17 19l1 2"/></svg>'
ICON_CAR = '<svg viewBox="0 0 24 24"><path d="M5 16l1.5-5a2 2 0 0 1 1.9-1.4h7.2a2 2 0 0 1 1.9 1.4L19 16M4 16h16v3H4z"/><circle cx="8" cy="16" r=".5"/><circle cx="16" cy="16" r=".5"/></svg>'
ICON_SIZE = '<svg viewBox="0 0 24 24"><path d="M4 4h16v16H4zM4 9h16M9 4v16"/></svg>'


def e(s):
    return html.escape(str(s or ""), quote=True)


def fmt_date(iso):
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%d %B %Y").lstrip("0")
    except Exception:
        return ""


def is_new(l):
    try:
        d = datetime.strptime(l["date_listed"], "%Y-%m-%d").replace(tzinfo=SAST)
        return (datetime.now(SAST) - d).days <= 14
    except Exception:
        return False


def head_html(title, desc, rel, og_image="", url=""):
    og = ""
    if SITE_URL:
        og = (f'<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}">'
              f'<meta property="og:type" content="website">')
        if url:
            og += f'<meta property="og:url" content="{e(SITE_URL + url)}">'
        if og_image:
            og += f'<meta property="og:image" content="{e(SITE_URL + "/" + og_image)}">'
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(title)}</title><meta name="description" content="{e(desc)}">{og}'
            f'<link rel="icon" href="{rel}assets/favicon.png">'
            f'<link rel="stylesheet" href="{rel}assets/style.css"></head><body>')


def header_html(rel, has_logo, has_face):
    logo = f'<a href="{rel}"><img class="logo" src="{rel}assets/logo.png" alt="Harcourts Cape Agulhas"></a>' if has_logo \
        else f'<a href="{rel}" style="font-weight:800">HARCOURTS CAPE AGULHAS</a>'
    face = f'<img src="{rel}assets/deaudette.jpg" alt="{e(CONTACT_NAME)}">' if has_face else ""
    return (f'<header class="top"><div class="in">{logo}<div class="sp"></div>'
            f'<div class="who">{face}<div><b>{e(CONTACT_NAME)}</b><span>{e(CONTACT_PHONE_DISPLAY)}</span></div></div>'
            f'<a class="btn cyan sm" href="tel:+{CONTACT_PHONE_INTL}">Call</a></div></header>')


def footer_html(updated):
    return (f'<footer class="foot"><div class="in"><p><b>{e(CONTACT_NAME)}</b> · {e(CONTACT_ROLE)} · {e(CONTACT_FFC)}</p>'
            f'<p>{e(LISTING_AGENT_LINE)}.</p>'
            f'<p>Prices, availability and details are updated nightly (last update {e(updated)}) and are subject to change. '
            f'While every effort is made to ensure accuracy, details should be verified before any offer is made.</p></div></footer>')


def facts_html(l):
    out = []
    if l["bed"] and "Vacant" not in l["type"]:
        out.append(f'<span>{ICON_BED}{e(l["bed"])} Bed</span>')
    if l["bath"] and "Vacant" not in l["type"]:
        out.append(f'<span>{ICON_BATH}{e(l["bath"])} Bath</span>')
    if l["park"] or l["garage"]:
        out.append(f'<span>{ICON_CAR}{e(l["park"] or l["garage"])} {"Parking" if l["park"] else "Garage"}</span>')
    if l["land"]:
        out.append(f'<span>{ICON_SIZE}{e(l["land"])} m²</span>')
    return "".join(out)


def price_text(l):
    return l["price"] or "Price on request"


def card_html(l):
    cover = l["_cover"]
    img = f'<img loading="lazy" src="{cover}" alt="{e(l["desc"])} in {e(l["area"])}">' if cover else ""
    badges = ""
    if l["under_offer"]:
        badges += '<span class="badge uo">Under offer</span>'
    elif is_new(l):
        badges += '<span class="badge">New</span>'
    if l["reduced"] and not l["under_offer"]:
        badges += '<span class="badge rd">Reduced</span>'
    n = len(l["_photos"])
    pill = f'<span class="count-pill">{n} photo{"s" if n != 1 else ""}</span>' if n > 1 else ""
    search = " ".join([l["desc"], l["area"], l["type"], l["ref"], " ".join(l["description"])[:300]]).lower()
    return (f'<a class="card" href="property/{e(l["ref"])}/" data-area="{e(l["area"])}" data-type="{e(l["type"])}" '
            f'data-price="{price_number(l["price"])}" data-date="{e(l["date_listed"])}" data-beds="{e(l["bed"] or 0)}" '
            f'data-search="{e(search)}"><div class="ph">{img}{badges}{pill}</div>'
            f'<div class="bd"><div class="price">{e(price_text(l))}</div>'
            f'<div class="t">{e(l["desc"])}</div><div class="ar">{e(l["area"])}</div>'
            f'<div class="facts">{facts_html(l)}</div></div></a>')


def build_index(listings, updated, has_logo, has_face):
    areas = sorted({l["area"] for l in listings if l["area"]})
    types = sorted({l["type"] for l in listings if l["type"]})
    area_chips = '<button class="chip on" data-v="all">All areas</button>' + "".join(
        f'<button class="chip" data-v="{e(a)}">{e(a)}</button>' for a in areas)
    type_chips = '<button class="chip on" data-v="all">All types</button>' + "".join(
        f'<button class="chip" data-v="{e(t)}">{e(t)}</button>' for t in types)
    cover = next((l["_cover"] for l in listings if l["_cover"]), "")
    h = head_html(SITE_TITLE, "Homes and stands for sale in Struisbaai, Agulhas and surrounds, with all photos and full details.",
                  "", cover, "/")
    h += header_html("", has_logo, has_face)
    h += (f'<section class="hero"><div class="in"><h1>Find your place at the Southern Tip</h1>'
          f'<p>{len(listings)} homes and stands for sale · Struisbaai · Agulhas · Oceanview Heights and surrounds</p></div></section>'
          f'<main class="wrap"><div class="filters">'
          f'<div class="chips" data-k="area">{area_chips}</div><div class="chips" data-k="type">{type_chips}</div>'
          f'<select id="beds" aria-label="Bedrooms"><option value="0">Any bedrooms</option><option value="2">2+ bed</option>'
          f'<option value="3">3+ bed</option><option value="4">4+ bed</option><option value="5">5+ bed</option></select>'
          f'<select id="max" aria-label="Maximum price"><option value="0">Any price</option><option value="1000000">Up to R1m</option>'
          f'<option value="2000000">Up to R2m</option><option value="3000000">Up to R3m</option><option value="4000000">Up to R4m</option>'
          f'<option value="5000000">Up to R5m</option></select>'
          f'<select id="sort" aria-label="Sort"><option value="price-asc">Price: low to high</option>'
          f'<option value="price-desc">Price: high to low</option><option value="new">Newest first</option></select>'
          f'<input id="q" type="search" placeholder="Search…" aria-label="Search"></div>'
          f'<p class="count" id="count"></p><div class="grid" id="grid">{"".join(card_html(l) for l in listings)}</div>'
          f'<div class="empty" id="empty">No properties match these filters. Try clearing one.</div></main>'
          f'<div class="bar"><a class="btn cyan" href="tel:+{CONTACT_PHONE_INTL}">Call</a>'
          f'<a class="btn wa" href="https://wa.me/{CONTACT_PHONE_INTL}">WhatsApp</a></div>')
    h += footer_html(updated) + '<script src="assets/app.js"></script></body></html>'
    return h


def build_property(l, updated, has_logo, has_face):
    rel = "../../"
    ref = l["ref"]
    photos = l["_photos"]
    folder = f"{rel}img/{ref}/"
    title = f'{l["desc"]} for sale in {l["area"]}'
    desc = (l["description"][0] if l["description"] else title)[:200]
    og = f'img/{ref}/{photos[0]}.jpg' if photos else ""
    h = head_html(f'{title} · {price_text(l)}', desc, rel, og, f"/property/{ref}/")
    h += header_html(rel, has_logo, has_face)

    thumbs = "".join(
        f'<button type="button" data-full="{folder}{p}.jpg" data-alt="{e(l["desc"])} photo {i + 1}">'
        f'<img loading="lazy" src="{folder}{p}_s.jpg" alt=""></button>' for i, p in enumerate(photos))
    stage = (f'<div class="stage" id="stage"><img id="main" alt=""><button class="nav p" type="button" aria-label="Previous photo">‹</button>'
             f'<button class="nav n" type="button" aria-label="Next photo">›</button><div class="counter" id="ctr"></div></div>'
             f'<div class="thumbs">{thumbs}</div>') if photos else \
        '<div class="stage" style="cursor:default"><p style="color:#fff;padding:40px">Photos coming soon</p></div>'

    key = []
    if l["bed"] and "Vacant" not in l["type"]:
        key.append((l["bed"], "Bedrooms"))
    if l["bath"] and "Vacant" not in l["type"]:
        key.append((l["bath"], "Bathrooms"))
    if l["park"]:
        key.append((l["park"], "Parking"))
    elif l["garage"]:
        key.append((l["garage"], "Garages"))
    if l["land"]:
        key.append((l["land"] + " m²", "Land"))
    if l["floor"]:
        key.append((l["floor"] + " m²", "Floor"))
    kf = "".join(f"<div><b>{e(a)}</b><span>{e(b)}</span></div>" for a, b in key[:6])
    kf = f'<div class="kf">{kf}</div>' if kf else ""

    badges = ""
    if l["under_offer"]:
        badges = '<span class="badge uo" style="position:static">Under offer</span> '
    elif is_new(l):
        badges = '<span class="badge" style="position:static">New</span> '

    msg = f"Hi Deaudette, I'm interested in the {l['desc']} in {l['area']} ({price_text(l)}, ref {ref}). Please contact me."
    wa = f"https://wa.me/{CONTACT_PHONE_INTL}?text={quote(msg)}"
    mail = f"mailto:{CONTACT_EMAIL}?subject={quote('Enquiry: ' + l['desc'] + ' ' + l['area'] + ' ' + ref)}"
    face = f'<img src="{rel}assets/deaudette.jpg" alt="{e(CONTACT_NAME)}">' if has_face else ""
    maplink = f"https://www.google.com/maps/search/?api=1&query={quote(l['area'] + ', Western Cape, South Africa')}"

    side = (f'<aside class="side">{badges}<div class="price">{e(price_text(l))}</div><h1>{e(l["desc"])}</h1>'
            f'<div class="ar">{e(l["area"])}</div>{kf}'
            f'<div class="agent">{face}<div><b>{e(CONTACT_NAME)}</b><span>{e(CONTACT_ROLE)}</span></div></div>'
            f'<div class="cta"><a class="btn cyan" href="tel:+{CONTACT_PHONE_INTL}">Call {e(CONTACT_PHONE_DISPLAY)}</a>'
            f'<a class="btn wa" href="{wa}">WhatsApp Deaudette</a>'
            f'<a class="btn ghost" href="{mail}">Email</a>'
            f'<button class="btn ghost" id="share" type="button">Share this property</button></div></aside>')

    body = ""
    if l["headline"]:
        body += f'<h2>{e(l["headline"])}</h2>'
    else:
        body += "<h2>About this property</h2>"
    body += "".join(f"<p>{e(p)}</p>" for p in l["description"])
    for sec, items in l["features"].items():
        label = "Features" if sec == "Features" else sec
        body += f'<h3>{e(label)}</h3><ul class="tags">{"".join(f"<li>{e(i)}</li>" for i in items)}</ul>'

    rows = [("Reference", ref), ("Property type", l["type"]), ("Area", l["area"]), ("Price", price_text(l)),
            ("Bedrooms", l["bed"] if "Vacant" not in l["type"] else ""),
            ("Bathrooms", l["bath"] if "Vacant" not in l["type"] else ""),
            ("Parking", l["park"]), ("Garages", l["garage"]),
            ("Land size", f'{l["land"]} m²' if l["land"] else ""),
            ("Floor size", f'{l["floor"]} m²' if l["floor"] else ""),
            ("Monthly rates", l["rates"]), ("Monthly levies", l["levies"]),
            ("Listed", fmt_date(l["date_listed"]))]
    table = "".join(f"<tr><td>{e(a)}</td><td>{e(b)}</td></tr>" for a, b in rows if b)

    h += (f'<main class="wrap"><a class="back" href="{rel}">← All properties</a>'
          f'<div class="g2"><section>{stage}</section>{side}</div>'
          f'<section class="sec">{body}</section>'
          f'<section class="sec"><h2>Property details</h2><table class="d">{table}</table>'
          f'<p style="margin-top:12px"><a href="{maplink}" target="_blank" rel="noopener" style="color:var(--cyan);font-weight:700">View {e(l["area"])} on the map →</a></p></section></main>'
          f'<div class="bar"><a class="btn cyan" href="tel:+{CONTACT_PHONE_INTL}">Call</a><a class="btn wa" href="{wa}">WhatsApp</a></div>'
          f'<div class="lb" id="lb"><button class="x" id="lbx" type="button" aria-label="Close">×</button>'
          f'<button class="nav p" type="button" aria-label="Previous">‹</button><img id="lbi" alt="">'
          f'<button class="nav n" type="button" aria-label="Next">›</button><div class="cnt" id="lbc"></div></div>')
    h += footer_html(updated) + f'<script src="{rel}assets/app.js"></script></body></html>'
    return h


# =============================================================== MAIN
def prepare_assets():
    a = os.path.join(OUT, "assets")
    os.makedirs(a, exist_ok=True)
    open(os.path.join(a, "style.css"), "w", encoding="utf-8").write(CSS)
    open(os.path.join(a, "app.js"), "w", encoding="utf-8").write(JS)
    has_logo = has_face = False
    if os.path.exists(LOGO_SRC):
        try:
            lg = Image.open(LOGO_SRC).convert("RGB")
            bg = lg.getpixel((6, lg.height - 6))                     # trim the empty background around the logo
            diff = ImageChops.difference(lg, Image.new("RGB", lg.size, bg)).convert("L").point(lambda x: 255 if x > 40 else 0)
            box = diff.getbbox()
            if box:
                pad = 12
                lg = lg.crop((max(box[0] - pad, 0), max(box[1] - pad, 0),
                              min(box[2] + pad, lg.width), min(box[3] + pad, lg.height)))
            lg.save(os.path.join(a, "logo.png"))
            fav = Image.new("RGB", (64, 64), bg)
            t = lg.copy(); t.thumbnail((60, 60)); fav.paste(t, ((64 - t.width) // 2, (64 - t.height) // 2))
            fav.save(os.path.join(a, "favicon.png"))
            has_logo = True
        except Exception as ex:
            print("  logo problem:", ex)
    if os.path.exists(HEADSHOT_SRC):
        try:
            im = Image.open(HEADSHOT_SRC).convert("RGB")
            w, h = im.size
            side = min(w, h)
            left, top = (w - side) // 2, 0                     # keep the top (head) of the photo
            im.crop((left, top, left + side, top + side)).resize((400, 400), Image.LANCZOS).save(
                os.path.join(a, "deaudette.jpg"), quality=88)
            has_face = True
        except Exception as ex:
            print("  headshot problem:", ex)
    return has_logo, has_face


def main():
    os.makedirs(DEBUG, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    links = collect_listings()
    if not links:
        print("No listings found - leaving the site as it is.")
        sys.exit(1)

    listings = []
    for lid, (url, card_text) in links.items():
        print(f"Listing {lid}")
        l = parse_detail(lid, url, card_text)
        if not l:
            continue
        if l["sold"]:
            print("  skipped (sold)")
            continue
        if l["under_offer"] and not INCLUDE_UNDER_OFFER:
            print("  skipped (under offer)")
            continue
        if ONLY_AREAS and not any(a.lower() in l["area"].lower() for a in ONLY_AREAS):
            print(f'  skipped (area: {l["area"]})')
            continue
        listings.append(l)
        print(f'  {l["ref"]} | {l["desc"]} | {l["area"]} | price={l["price"] or "NOT FOUND"} | '
              f'{len(l["photos"])} photo(s) found | {len(l["description"])} description paragraph(s)')

    # safety: never wipe a good site because of a bad scrape
    prev = 0
    try:
        prev = len(json.load(open(os.path.join(OUT, "listings.json"), encoding="utf-8")))
    except Exception:
        pass
    if not listings or (prev >= 6 and len(listings) < prev * 0.5 and not os.environ.get("FORCE")):
        print(f"\nSAFETY STOP: found {len(listings)} listings but the site had {prev}. "
              f"Site NOT changed. (Set FORCE=1 to override.)")
        sys.exit(1)

    has_logo, has_face = prepare_assets()

    # debug info (kept out of the website)
    first = next(iter(listings))
    open(os.path.join(DEBUG, "first_listing.html"), "w", encoding="utf-8").write(first["_raw"])
    dbg = {l["ref"]: {"photos": [p["variants"] for p in l["photos"]]} for l in listings}
    json.dump(dbg, open(os.path.join(DEBUG, "photo_urls.json"), "w"), indent=1)

    # photos
    for l in listings:
        hashes = download_listing_photos(l)
        l["_photos"] = hashes
        l["_cover"] = f'img/{l["ref"]}/{hashes[0]}_c.jpg' if hashes else ""
        flag = "" if len(hashes) >= 3 else "   <-- check: very few photos"
        print(f'{l["ref"]}: {len(hashes)} photo(s) saved{flag}')

    # remove folders of listings that are gone
    keep_refs = {l["ref"] for l in listings}
    for sub in ("img", "property"):
        base = os.path.join(OUT, sub)
        if os.path.isdir(base):
            for d in os.listdir(base):
                if d not in keep_refs:
                    shutil.rmtree(os.path.join(base, d), ignore_errors=True)

    listings.sort(key=lambda l: (price_number(l["price"]) or 10 ** 12))
    updated = datetime.now(SAST).strftime("%d %B %Y, %H:%M").lstrip("0")

    open(os.path.join(OUT, "index.html"), "w", encoding="utf-8").write(
        build_index(listings, updated, has_logo, has_face))
    for l in listings:
        d = os.path.join(OUT, "property", l["ref"])
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "index.html"), "w", encoding="utf-8").write(
            build_property(l, updated, has_logo, has_face))

    public = []
    for l in listings:
        item = {k: v for k, v in l.items() if not k.startswith("_") and k not in ("photos", "id")}
        item["photos"] = l["_photos"]
        public.append(item)
    json.dump(public, open(os.path.join(OUT, "listings.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(f"\nDone: {len(listings)} properties, {sum(len(l['_photos']) for l in listings)} photos. Updated {updated}.")


if __name__ == "__main__":
    main()
