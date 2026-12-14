#!/usr/bin/env python3
"""
SOUTHERN TIP INSIDER - FULL PROPERTY DETAILS + SEARCH (runs every night on GitHub Actions)

Reads the current Harcourts Cape Agulhas branch listings (Struisbaai incl. Oceanview Heights
& Langezandt, L'Agulhas and Suiderstrand), opens every listing, downloads ALL its photos and
builds a full detail page for each property (photo gallery, description, features, specs),
plus a searchable overview page. Netlify publishes the result as part of the Insider site
under /homes/.

SPEED / SAFETY (v3)
  * listings in other towns (Napier, Bredasdorp ...) and sold listings are skipped WITHOUT opening them
  * listing pages and photos are downloaded in parallel
  * a time budget (PHOTO_BUDGET_MIN): if the first big photo download is not finished in time,
    the script stops, builds the site with what it has and the workflow SAVES that progress.
    Just run it again and it carries on where it stopped (photos already saved are skipped).

Output (all inside homes/):
  index.html                  overview with search + filters (shareable links)
  property/<ref>/index.html   full detail page + photo gallery
  img/<ref>/...               every photo (full size, thumbnail, cover)
  assets/                     style, script, logo, Deaudette's photo
  listings.json               the full data (description, features, specs, photos)
  links.json                  Harcourts listing id -> detail page address

This does NOT touch the app's own listings.json or its scraper.
"""
import hashlib, html, io, json, os, re, shutil, sys, time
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
BRANCH_URL = "https://www.harcourts.co.za/results/branch/1414/"      # Harcourts Cape Agulhas
BASE = "https://www.harcourts.co.za"

CONTACT_NAME = "Deaudette Louw"
CONTACT_PHONE_DISPLAY = "084 608 3407"
CONTACT_PHONE_INTL = "27846083407"                     # for tel: and WhatsApp
CONTACT_EMAIL = "deaudette.louw@harcourts.co.za"
CONTACT_FFC = "FFC 202634112960000"

SITE_URL = "https://southerntipinsider-struisbaai-agulhas.netlify.app/homes"   # no slash at the end
INCLUDE_UNDER_OFFER = True      # show "Under offer" listings with a ribbon
MAX_PHOTOS = 30                 # safety limit per property
FULL_W, THUMB_W, COVER_W = 1100, 220, 640
PHOTO_BUDGET_MIN = 18           # stop downloading photos after this many minutes (progress is kept)
PAGE_WORKERS, PHOTO_WORKERS = 8, 12
OUT = "homes"
DEBUG = ".homes-debug"
LOGO_SRC = "assets/harcourts-logo.png"
HEADSHOT_SRC = "assets/deaudette.jpg"

TOWN_OK = re.compile(r"struisbaai|agulhas|suiderstrand|oceanview|langezandt", re.I)
TOWN_NO = re.compile(r"bredasdorp|napier|arniston|waenhuiskrans|elim|swellendam|protem|zoetendals", re.I)

PRICE_STEPS = [500000, 1000000, 1500000, 2000000, 2500000, 3000000, 3500000, 4000000, 5000000, 7000000, 10000000]

HEAD = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124 Safari/537.36",
        "Accept-Language": "en-ZA,en;q=0.9"}
SAST = timezone(timedelta(hours=2))
T0 = time.time()


def log(*a):
    print(*a, flush=True)


def mins():
    return (time.time() - T0) / 60


# =============================================================== HTTP
def get(url, **kw):
    headers = dict(HEAD)
    headers.update(kw.pop("headers", {}))
    for attempt in range(2):
        try:
            r = requests.get(url, headers=headers, timeout=20, **kw)
            if r.status_code == 200:
                return r
            if r.status_code in (403, 404, 410):
                break
            log(f"  HTTP {r.status_code} for {url}")
        except Exception as ex:
            log(f"  error {type(ex).__name__} for {url}")
        time.sleep(1)
    return None


# =============================================================== SCRAPING
LISTING_RE = re.compile(r"/results/residential/for-sale/[^\"'\s?#]+?/(\d{5,})/?")


def find_listing_links(page_html):
    """{id: (url, card_text)}. Card text only ever comes from a container holding ONE listing,
    so a price or status can never leak in from the neighbouring card."""
    soup = BeautifulSoup(page_html, "html.parser")

    def ids_in(node):
        return {m.group(1) for a in node.find_all("a", href=True)
                for m in [LISTING_RE.search(a["href"])] if m}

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
                break
            node = node.parent
            text = node.get_text(" ", strip=True)
        url = urljoin(BASE, a["href"])
        if lid not in found or len(text) > len(found[lid][1]):
            found[lid] = (url, text)
    return found


def collect_listings():
    all_links = {}
    for style in ("?page={}", "?pg={}", "page-{}/"):
        added_beyond_first = 0
        for page in range(1, 31):
            url = BRANCH_URL if page == 1 else BRANCH_URL + style.format(page)
            if page == 1 and all_links:
                continue                      # page 1 already collected with the first style
            log(f"Results page {page} ({style})")
            r = get(url)
            if r is None:
                break
            links = find_listing_links(r.text)
            new = {k: v for k, v in links.items() if k not in all_links}
            log(f"  {len(links)} listings on page, {len(new)} new")
            if not new:
                break
            all_links.update(new)
            if page > 1:
                added_beyond_first += len(new)
        if added_beyond_first:
            break                             # this paging style works
    return all_links


def prefilter(links):
    """Drop listings we will never show - using the address and the card text only (no download)."""
    keep, dropped = {}, {}
    for lid, (url, text) in links.items():
        path = url.split("/for-sale/", 1)[-1]
        why = None
        if TOWN_NO.search(path) and not TOWN_OK.search(path):
            why = "other town"
        elif re.search(r"\bSold\b", text):
            why = "sold"
        if why:
            dropped[why] = dropped.get(why, 0) + 1
        else:
            keep[lid] = (url, text)
    return keep, dropped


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
    return s.replace("&amp;", "&")


def photo_key(url):
    m = HASH_RE.search(url)
    if m:
        return m.group(1).lower()
    base = url.split("?")[0].rsplit("/", 1)[-1]
    return SIZE_SUFFIX_RE.sub("", os.path.splitext(base)[0]).lower()


def find_photos(raw_html, og_image=None):
    """Ordered list of this property's photos: [{'key':..., 'variants':[urls, best first]}]"""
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

    def width(u):
        mm = SIZE_SUFFIX_RE.search(u)
        return int(mm.group(1)) if mm else 99999        # no size suffix = the original

    photos = []
    for k in order[:MAX_PHOTOS]:
        variants = sorted(groups[k], key=width, reverse=True)
        extra = []
        for u in variants[:1]:
            stem = u.split("?")[0]
            root = os.path.splitext(stem)[0]
            for e2 in (".jpg", ".webp"):                               # same size, other format
                cand = root + e2
                if cand not in variants and cand not in extra:
                    extra.append(cand)
            if SIZE_SUFFIX_RE.search(u):                               # the original, no size suffix
                r0 = os.path.splitext(SIZE_SUFFIX_RE.sub("", stem))[0]
                for e2 in (".jpg", ".avif"):
                    cand = r0 + e2
                    if cand not in variants and cand not in extra:
                        extra.append(cand)
        photos.append({"key": k, "variants": (variants[:1] + extra[:3] + variants[1:2])[:5]})
    return photos


# ------------------------------------------------------------- detail page
SECTION_HEADS = ["Interior", "Exterior", "Scenery / Views", "Sizes", "Additional Amenities",
                 "Security", "Other", "Features"]
SKIP_FEATURES = re.compile(r"^(Land Size|Floor Size|Sizes)\b", re.I)
SEA_RE = re.compile(r"sea[\s-]*view|ocean[\s-]*view|views?\s+(?:of|over)\s+(?:the\s+)?(?:sea|ocean)|"
                    r"sea\s+and\s+mountain|\bsea\b.{0,20}\bviews?\b", re.I)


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
        if re.fullmatch(r"(?i)on show", l):                 # the app never shows "On show"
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
    no_duty = bool(re.search(r"no transfer duty", head + " " + card_text, re.I))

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
                and not re.fullmatch(r"(?i)(under offer|reduced|new|sold|exclusive mandate|private sale|"
                                     r"on show|sole mandate)", cand)):
            headline = cand

    ptype = re.sub(r"^\d+\s*Bedrooms?\s*", "", desc)
    ptype = re.sub(r"^[\d.,\s]*m²\s*", "", ptype).strip() or desc

    description = parse_description(lines, og_desc)
    scenery = " ".join(features.get("Scenery / Views", []))
    sea_view = bool(SEA_RE.search(" ".join([headline, feat_text] + description))
                    or re.search(r"\b(sea|ocean)\b", scenery, re.I))
    pet = bool(re.search(r"pet[\s-]*friendly", feat_text + " " + " ".join(description), re.I))

    return dict(id=lid, ref=web_ref, title=title, desc=desc, type=ptype, area=area, price=price,
                bed=bed.group(1) if bed else "", bath=bath.group(1) if bath else "",
                park=park.group(1) if park else "", garage=garage.group(1) if garage else "",
                land=land, floor=floor, rates=rates, levies=levies, date_listed=date_listed,
                headline=headline, description=description, features=features,
                sold=sold, under_offer=under_offer, reduced=reduced, no_duty=no_duty,
                sea_view=sea_view, pet_friendly=pet,
                photos=photos, _source=url, _raw=raw)


# ------------------------------------------------------------- images
def save_jpg(img, path, max_w, quality):
    im = img
    if im.width > max_w:
        im = im.resize((max_w, int(im.height * max_w / im.width)), Image.LANCZOS)
    im.save(path, "JPEG", quality=quality, optimize=True, progressive=True)


def fetch_image(variants):
    """Try the variants best-first; return the widest picture found (stop early once >= 900px)."""
    best = None
    for u in variants:
        r = get(u, headers={"Referer": BASE + "/", "Accept": "image/avif,image/webp,image/*,*/*;q=0.8"})
        if r is None:
            continue
        try:
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(r.content))).convert("RGB")
        except Exception:
            continue
        if best is None or im.width > best.width:
            best = im
        if best.width >= 900:
            break
    return best


def photo_paths(ref, key):
    h = hashlib.sha1(key.encode()).hexdigest()[:12]
    folder = os.path.join(OUT, "img", ref)
    return h, [os.path.join(folder, f"{h}{s}.jpg") for s in ("", "_s", "_c")]


def process_photo(job):
    ref, idx, photo, deadline = job
    h, (full, small, cover) = photo_paths(ref, photo["key"])
    need_cover = idx == 0
    if os.path.exists(full) and os.path.exists(small) and (not need_cover or os.path.exists(cover)):
        return ref, idx, h, "have"
    if time.time() > deadline:
        return ref, idx, None, "late"
    im = fetch_image(photo["variants"])
    if im is None:
        return ref, idx, None, "failed"
    save_jpg(im, full, FULL_W, 70)
    save_jpg(im, small, THUMB_W, 62)
    if need_cover:
        save_jpg(im, cover, COVER_W, 72)
    return ref, idx, h, "new"


def download_all_photos(listings):
    """Every photo of every listing, in parallel. Cover photos first so every property gets one early."""
    deadline = T0 + PHOTO_BUDGET_MIN * 60
    jobs = []
    for l in listings:
        os.makedirs(os.path.join(OUT, "img", l["ref"]), exist_ok=True)
        for i, p in enumerate(l["photos"]):
            jobs.append((l["ref"], i, p, deadline))
    jobs.sort(key=lambda j: j[1])                       # first photos of all listings, then the second ones...
    log(f"Downloading photos: {len(jobs)} in total, {PHOTO_WORKERS} at a time "
        f"(time limit {PHOTO_BUDGET_MIN} min).")
    done = {}
    stats = {"have": 0, "new": 0, "failed": 0, "late": 0}
    with ThreadPoolExecutor(max_workers=PHOTO_WORKERS) as ex:
        for n, (ref, idx, h, status) in enumerate(ex.map(process_photo, jobs), 1):
            stats[status] += 1
            if h:
                done.setdefault(ref, {})[idx] = h
            if n % 25 == 0 or n == len(jobs):
                log(f"  photos {n}/{len(jobs)}  (new {stats['new']}, already had {stats['have']}, "
                    f"failed {stats['failed']}, postponed {stats['late']})  [{mins():.1f} min]")
    for l in listings:
        got = done.get(l["ref"], {})
        l["_photos"] = [got[i] for i in sorted(got)]
        folder = os.path.join(OUT, "img", l["ref"])
        keep = set()
        for h in l["_photos"]:
            keep |= {f"{h}.jpg", f"{h}_s.jpg"}
        if l["_photos"]:
            keep.add(f"{l['_photos'][0]}_c.jpg")
            c = os.path.join(folder, f"{l['_photos'][0]}_c.jpg")
            if not os.path.exists(c):                   # first photo changed since last time
                try:
                    save_jpg(Image.open(os.path.join(folder, f"{l['_photos'][0]}.jpg")), c, COVER_W, 72)
                except Exception:
                    pass
        if stats["late"] == 0:                          # only tidy up when the run was complete
            for f in os.listdir(folder):
                if f not in keep:
                    try:
                        os.remove(os.path.join(folder, f))
                    except OSError:
                        pass
        l["_cover"] = f'img/{l["ref"]}/{l["_photos"][0]}_c.jpg' if l["_photos"] else ""
    return stats


# =============================================================== TEXT HELPERS (English / Afrikaans)
AF_WORDS = [("Bedrooms", "Slaapkamers"), ("Bedroom", "Slaapkamer"), ("Vacant Land", "Onbeboude grond"),
            ("Townhouse", "Dorpshuis"), ("Apartment", "Woonstel"), ("House", "Huis"),
            ("Industrial Property", "Industriële eiendom"), ("Commercial Property", "Kommersiële eiendom"),
            ("Farm", "Plaas"), ("Cluster", "Kompleks"), ("Flat", "Woonstel"), ("Duplex", "Dupleks")]
AF_HEADS = {"Interior": "Binnekant", "Exterior": "Buitekant", "Scenery / Views": "Uitsig",
            "Additional Amenities": "Bykomende geriewe", "Features": "Kenmerke",
            "Security": "Sekuriteit", "Other": "Ander"}


def af(s):
    for en_, af_ in AF_WORDS:
        s = s.replace(en_, af_)
    return s


def e(s):
    return html.escape(str(s or ""), quote=True)


def T(en, af_=None, tag="span", cls="", extra=""):
    """Text that switches between English and Afrikaans (the JS reads data-en / data-af)."""
    af_ = en if af_ is None else af_
    c = f' class="{cls}"' if cls else ""
    return f'<{tag}{c} data-en="{e(en)}" data-af="{e(af_)}"{extra}>{e(en)}</{tag}>'


def town_of(area):
    a = (area or "").lower()
    if "suiderstrand" in a:
        return "Suiderstrand"
    if "agulhas" in a and "struisbaai" not in a:
        return "L’Agulhas"
    return "Struisbaai"


def area_label(area):
    a = (area or "").lower()
    if "oceanview" in a:
        return "Oceanview Heights, Struisbaai"
    if "langezandt" in a:
        return "Langezandt, Struisbaai"
    if "agulhas" in a and "struisbaai" not in a:
        return "L’Agulhas"
    return area


def fmt_date(iso, lang="en"):
    try:
        d = datetime.strptime(iso, "%Y-%m-%d")
    except Exception:
        return ""
    if lang == "af":
        mon = ["Januarie", "Februarie", "Maart", "April", "Mei", "Junie", "Julie", "Augustus",
               "September", "Oktober", "November", "Desember"][d.month - 1]
        return f"{d.day} {mon} {d.year}"
    return d.strftime("%d %B %Y").lstrip("0")


def is_new(l):
    try:
        d = datetime.strptime(l["date_listed"], "%Y-%m-%d").replace(tzinfo=SAST)
        return (datetime.now(SAST) - d).days <= 14
    except Exception:
        return False


def price_text(l):
    return l["price"] or "Price on request"


def price_span(l):
    return T(price_text(l), l["price"] or "Prys op aanvraag", cls="pv")


def title_pair(l):
    return l["desc"], af(l["desc"])


def step_label(v):
    return f"R{v / 1000000:g}m"


# =============================================================== CSS / JS
CSS = r"""
:root{--navy:#001F49;--navy2:#062a5e;--navy3:#0b3a7a;--cyan:#00AEEF;--ink:#ffffff;--mute:#a9bdd8;--line:rgba(255,255,255,.14)}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;font-family:"Segoe UI",system-ui,-apple-system,Roboto,Arial,sans-serif;color:var(--ink);background:var(--navy);line-height:1.5}
a{color:inherit;text-decoration:none}img{max-width:100%;display:block}
.top{background:var(--navy);position:sticky;top:0;z-index:30;border-bottom:1px solid var(--line);box-shadow:0 2px 12px rgba(0,0,0,.35)}
.top .in{max-width:1200px;margin:auto;padding:8px 16px;display:flex;align-items:center;gap:12px}
.brand{display:flex;align-items:center;gap:9px;font-weight:700;letter-spacing:.02em}
.brand img{width:36px;height:36px;border-radius:8px}
.brand span{font-size:15px;line-height:1.1}.brand small{display:block;color:var(--cyan);font-size:11px;font-weight:600}
.top img.logo{height:36px;width:auto;border-radius:4px}
.sp{flex:1}
.who{display:flex;align-items:center;gap:9px;font-size:13px}
.who img{width:38px;height:38px;border-radius:50%;object-fit:cover;object-position:top;border:2px solid var(--cyan)}
.who b{display:block;line-height:1.1}.who span{color:var(--mute);font-size:12px}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;padding:11px 18px;border-radius:10px;font-weight:700;font-size:15px;border:0;cursor:pointer;font-family:inherit}
.btn.cyan{background:var(--cyan);color:#00152f}.btn.wa{background:#25D366;color:#06301a}
.btn.ghost{background:transparent;color:#fff;border:2px solid rgba(255,255,255,.55)}
.btn.sm{padding:8px 14px;font-size:14px}
.lang{background:transparent;border:1.5px solid var(--cyan);color:var(--cyan);border-radius:8px;font-weight:800;padding:6px 10px;cursor:pointer;font-family:inherit}
.hero{background:linear-gradient(135deg,var(--navy),var(--navy3));padding:34px 16px 26px}
.hero .in{max-width:1200px;margin:auto}
.hero h1{margin:0 0 6px;font-size:clamp(24px,4.5vw,40px);line-height:1.15}
.hero p{margin:0;color:#bfe8fb;font-size:clamp(15px,2.2vw,18px)}
.wrap{max-width:1200px;margin:auto;padding:18px 16px 96px}
.filters{background:var(--navy2);border:1px solid var(--line);border-radius:14px;padding:14px;margin:4px 0 16px;display:grid;gap:12px}
.frow{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{border:1.5px solid var(--line);background:transparent;border-radius:999px;padding:6px 13px;font-size:14px;cursor:pointer;color:#fff;font-weight:600;font-family:inherit}
.chip.on{background:var(--cyan);border-color:var(--cyan);color:#00152f}
.fld{display:flex;flex-direction:column;gap:3px;font-size:12px;color:var(--mute);min-width:120px}
.fld.grow{flex:1;min-width:180px}
.filters select,.filters input[type=search]{border:1.5px solid var(--line);border-radius:10px;padding:9px 10px;font-size:15px;background:var(--navy);color:#fff;font-family:inherit;width:100%}
.filters input::placeholder{color:var(--mute)}
.ticks{display:flex;flex-wrap:wrap;gap:8px}
.tick{display:inline-flex;align-items:center;gap:7px;border:1.5px solid var(--line);border-radius:999px;padding:6px 12px;font-size:14px;cursor:pointer;user-select:none}
.tick input{accent-color:var(--cyan);width:16px;height:16px;margin:0}
.tick:has(input:checked){border-color:var(--cyan);background:rgba(0,174,239,.16)}
.actions{display:flex;gap:8px;margin-left:auto;flex-wrap:wrap}
.count{margin:0 0 12px;color:var(--mute);font-size:14px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:18px}
.card{background:var(--navy2);border-radius:16px;overflow:hidden;border:1px solid var(--line);display:flex;flex-direction:column;transition:transform .15s,box-shadow .15s}
.card:hover{transform:translateY(-3px);box-shadow:0 10px 26px rgba(0,0,0,.4)}
.card .ph{position:relative;aspect-ratio:3/2;background:var(--navy3)}
.card .ph img{width:100%;height:100%;object-fit:cover}
.badges{position:absolute;left:10px;top:10px;display:flex;flex-direction:column;gap:5px;align-items:flex-start}
.badge{background:var(--cyan);color:#00152f;font-weight:800;font-size:12px;letter-spacing:.04em;padding:4px 10px;border-radius:999px;text-transform:uppercase}
.badge.uo{background:#ffb703}.badge.rd{background:#ff6b6b;color:#fff}.badge.nd{background:#fff;color:var(--navy)}
.count-pill{position:absolute;right:10px;bottom:10px;background:rgba(0,21,47,.85);color:#fff;font-size:12px;padding:3px 9px;border-radius:999px}
.card .bd{padding:12px 14px 14px}
.price{font-size:22px;font-weight:800;color:var(--cyan)}
.card .t{font-weight:600;margin-top:2px}.card .ar{color:var(--mute);font-size:14px}
.facts{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:8px;font-size:14px}
.facts span{display:inline-flex;align-items:center;gap:5px}
.facts svg{width:17px;height:17px;fill:none;stroke:var(--cyan);stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.empty{padding:40px;text-align:center;color:var(--mute);display:none}
.back{display:inline-block;margin:6px 16px 12px 0;color:var(--cyan);font-weight:600}
.g2{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(300px,1fr);gap:22px;align-items:start}
.stage{position:relative;background:#00122b;border-radius:16px;overflow:hidden;aspect-ratio:3/2;cursor:zoom-in}
.stage img{width:100%;height:100%;object-fit:contain}
.nav{position:absolute;top:50%;transform:translateY(-50%);width:44px;height:44px;border-radius:50%;border:0;background:rgba(255,255,255,.92);color:var(--navy);font-size:22px;cursor:pointer;font-weight:700}
.nav.p{left:10px}.nav.n{right:10px}
.counter{position:absolute;right:10px;bottom:10px;background:rgba(0,21,47,.85);color:#fff;border-radius:999px;font-size:13px;padding:3px 10px}
.thumbs{display:flex;gap:8px;overflow-x:auto;padding:10px 2px 4px;scroll-snap-type:x proximity}
.thumbs button{flex:0 0 auto;border:2px solid transparent;border-radius:10px;overflow:hidden;padding:0;cursor:pointer;background:none;scroll-snap-align:start}
.thumbs button.on{border-color:var(--cyan)}
.thumbs img{width:96px;height:68px;object-fit:cover}
.side{background:var(--navy2);border:1px solid var(--line);border-radius:16px;padding:18px;position:sticky;top:70px}
.side .price{font-size:30px}.side h1{font-size:20px;margin:4px 0 0}.side .ar{color:var(--mute)}
.kf{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:14px 0}
.kf div{background:var(--navy);border:1px solid var(--line);border-radius:10px;padding:9px 6px;text-align:center}
.kf b{display:block;font-size:19px;color:var(--cyan)}.kf span{font-size:12px;color:var(--mute)}
.agent{display:flex;gap:12px;align-items:center;border-top:1px solid var(--line);padding-top:14px;margin-top:6px}
.agent img{width:64px;height:64px;border-radius:50%;object-fit:cover;object-position:top;border:3px solid var(--cyan)}
.agent b{display:block}.agent span{color:var(--mute);font-size:13px}
.cta{display:grid;gap:8px;margin-top:12px}
.sec{background:var(--navy2);border:1px solid var(--line);border-radius:16px;padding:20px;margin-top:20px}
.sec h2{margin:0 0 10px;font-size:20px;color:var(--cyan)}
.sec h3{margin:16px 0 6px;font-size:14px;color:var(--cyan);text-transform:uppercase;letter-spacing:.06em}
.sec p{margin:0 0 10px}
.tags{display:flex;flex-wrap:wrap;gap:6px;margin:0;padding:0;list-style:none}
.tags li{background:var(--navy);border:1px solid var(--line);border-radius:8px;padding:5px 10px;font-size:14px}
table.d{width:100%;border-collapse:collapse}
table.d td{padding:8px 4px;border-bottom:1px solid var(--line);font-size:15px}
table.d td:first-child{color:var(--mute);width:42%}
.foot{background:#00152f;color:var(--mute);margin-top:30px;padding:26px 16px;font-size:13px;border-top:1px solid var(--line)}
.foot .in{max-width:1200px;margin:auto}.foot b{color:#fff}.foot img{height:38px;margin-bottom:10px;border-radius:4px}
.bar{display:none}
.lb{position:fixed;inset:0;background:rgba(0,10,24,.97);z-index:100;display:none;align-items:center;justify-content:center}
.lb.on{display:flex}.lb img{max-width:96vw;max-height:90vh;object-fit:contain}
.lb .x{position:absolute;top:12px;right:14px;background:none;border:0;color:#fff;font-size:34px;cursor:pointer}
.lb .nav{background:rgba(255,255,255,.18);color:#fff}
.lb .cnt{position:absolute;bottom:14px;left:0;right:0;text-align:center;color:#cfe;font-size:14px}
@media(max-width:900px){
 .g2{grid-template-columns:1fr}.side{position:static}
 .who div,.brand span,.top img.logo{display:none}
 .fld{min-width:calc(50% - 6px);flex:1}.fld.grow{min-width:100%}
 .actions{margin-left:0;width:100%}.actions .btn{flex:1}
 .bar{display:grid;grid-template-columns:1fr 1fr;gap:8px;position:fixed;left:0;right:0;bottom:0;background:var(--navy);border-top:1px solid var(--line);padding:10px 12px;z-index:40}
 .bar .btn{padding:13px 8px}
}
"""

JS = r"""
(function(){
 var $=function(s,c){return (c||document).querySelector(s)},$$=function(s,c){return [].slice.call((c||document).querySelectorAll(s))};
 var lang='en';
 try{lang=localStorage.getItem('sti-lang')||((navigator.language||'').toLowerCase().indexOf('af')===0?'af':'en')}catch(e){}
 var onLang=[];
 function setLang(l){
  lang=l;try{localStorage.setItem('sti-lang',l)}catch(e){}
  document.documentElement.lang=l;
  $$('[data-en]').forEach(function(x){x.textContent=x.getAttribute('data-'+l)});
  $$('[data-wa-en]').forEach(function(a){a.href=a.getAttribute('data-wa-'+l)});
  $$('[data-ph-en]').forEach(function(i){i.placeholder=i.getAttribute('data-ph-'+l)});
  $$('.langbtn').forEach(function(b){b.textContent=l==='af'?'EN':'AF'});
  onLang.forEach(function(f){f()});
 }
 $$('.langbtn').forEach(function(b){b.addEventListener('click',function(){setLang(lang==='af'?'en':'af')})});

 /* ---------- overview: search + filters (kept in the page link so they can be shared) ---------- */
 var grid=$('#grid');
 if(grid){
  var cards=$$('.card',grid),shown=0,cnt=$('#count'),empty=$('#empty');
  var DEF={town:'all',type:'all',sort:'price-asc',q:'',beds:0,baths:0,min:0,max:0,f:[]};
  var state=JSON.parse(JSON.stringify(DEF));
  function label(){cnt.textContent=shown+(lang==='af'?(shown===1?' eiendom':' eiendomme'):(shown===1?' property':' properties'))}
  function pass(c){
   var d=c.dataset,p=+d.price||0;
   if(state.town!=='all'&&d.town!==state.town)return false;
   if(state.type!=='all'&&d.type!==state.type)return false;
   if(state.beds&&(+d.beds||0)<state.beds)return false;
   if(state.baths&&(+d.baths||0)<state.baths)return false;
   if((state.min||state.max)&&!p)return false;
   if(state.min&&p<state.min)return false;
   if(state.max&&p>state.max)return false;
   if(state.q&&d.search.indexOf(state.q)<0)return false;
   for(var i=0;i<state.f.length;i++){
    var f=state.f[i];
    if(f==='hideuo'){if(d.uo==='1')return false}
    else if((' '+d.flags+' ').indexOf(' '+f+' ')<0)return false;
   }
   return true;
  }
  function syncUrl(){
   var p=new URLSearchParams();
   ['town','type','q'].forEach(function(k){if(state[k]&&state[k]!==DEF[k])p.set(k,state[k])});
   ['beds','baths','min','max'].forEach(function(k){if(state[k])p.set(k,state[k])});
   if(state.sort!==DEF.sort)p.set('sort',state.sort);
   if(state.f.length)p.set('f',state.f.join(','));
   var qs=p.toString();
   try{history.replaceState(null,'',qs?('?'+qs):location.pathname)}catch(e){}
  }
  function apply(){
   shown=0;
   cards.forEach(function(c){var ok=pass(c);c.style.display=ok?'':'none';if(ok)shown++});
   cards.filter(function(c){return c.style.display!=='none'}).sort(function(a,b){
    if(state.sort==='price-asc')return (+a.dataset.price||9e12)-(+b.dataset.price||9e12);
    if(state.sort==='price-desc')return (+b.dataset.price||0)-(+a.dataset.price||0);
    return (b.dataset.date||'').localeCompare(a.dataset.date||'');
   }).forEach(function(c){grid.appendChild(c)});
   label();empty.style.display=shown?'none':'block';syncUrl();
  }
  onLang.push(label);
  function chipsFromState(){
   $$('.chips').forEach(function(box){
    var k=box.dataset.k,hit=false;
    $$('.chip',box).forEach(function(x){var on=x.dataset.v===state[k];x.classList.toggle('on',on);if(on)hit=true});
    if(!hit){state[k]='all';var a=$('.chip[data-v="all"]',box);if(a)a.classList.add('on')}
   });
   ['beds','baths','min','max','sort'].forEach(function(k){var s=$('#'+k);if(s)s.value=String(state[k])});
   if($('#q'))$('#q').value=state.q;
   $$('.tick input').forEach(function(i){i.checked=state.f.indexOf(i.dataset.f)>-1});
  }
  $$('.chips').forEach(function(box){
   box.addEventListener('click',function(e){
    var b=e.target.closest('.chip');if(!b)return;
    state[box.dataset.k]=b.dataset.v;chipsFromState();apply();
   });
  });
  ['beds','baths','min','max'].forEach(function(k){$('#'+k).addEventListener('change',function(e){state[k]=+e.target.value||0;apply()})});
  $('#sort').addEventListener('change',function(e){state.sort=e.target.value;apply()});
  $('#q').addEventListener('input',function(e){state.q=e.target.value.toLowerCase().trim();apply()});
  $$('.tick input').forEach(function(i){i.addEventListener('change',function(){
   state.f=$$('.tick input').filter(function(x){return x.checked}).map(function(x){return x.dataset.f});apply()})});
  $('#clear').addEventListener('click',function(){state=JSON.parse(JSON.stringify(DEF));chipsFromState();apply()});
  var shb=$('#sharef');
  if(shb)shb.addEventListener('click',function(){
   var d={title:document.title,url:location.href},o=shb.textContent;
   if(navigator.share){navigator.share(d).catch(function(){})}
   else if(navigator.clipboard){navigator.clipboard.writeText(d.url);shb.textContent=lang==='af'?'Skakel gekopieer ✓':'Link copied ✓';setTimeout(function(){shb.textContent=o},2000)}
  });
  var u=new URLSearchParams(location.search);
  if(u.get('town'))state.town=u.get('town');
  if(u.get('type'))state.type=u.get('type');
  if(u.get('q'))state.q=u.get('q').toLowerCase();
  ['beds','baths','min','max'].forEach(function(k){if(u.get(k))state[k]=+u.get(k)||0});
  if(u.get('sort'))state.sort=u.get('sort');
  if(u.get('f'))state.f=u.get('f').split(',').filter(Boolean);
  chipsFromState();apply();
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
    if(Math.abs(dx)>45){show(i+(dx<0?1:-1))}sx=null},{passive:true});
  });
  if(thumbs.length<2){$$('.nav').forEach(function(b){b.style.display='none'})}
  show(0);
 }
 var sh=$('#share');
 if(sh)sh.addEventListener('click',function(){
  var d={title:document.title,url:location.href};
  if(navigator.share){navigator.share(d).catch(function(){})}
  else if(navigator.clipboard){navigator.clipboard.writeText(d.url);sh.textContent=lang==='af'?'Skakel gekopieer ✓':'Link copied ✓'}
 });
 setLang(lang);
})();
"""

ICON_BED = '<svg viewBox="0 0 24 24"><path d="M3 18V7M3 13h18v5M21 13V9a2 2 0 0 0-2-2h-8v6"/><circle cx="7" cy="10" r="1.5"/></svg>'
ICON_BATH = '<svg viewBox="0 0 24 24"><path d="M4 12h16v3a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4zM6 12V6a2 2 0 0 1 4 0M7 19l-1 2M17 19l1 2"/></svg>'
ICON_CAR = '<svg viewBox="0 0 24 24"><path d="M5 16l1.5-5a2 2 0 0 1 1.9-1.4h7.2a2 2 0 0 1 1.9 1.4L19 16M4 16h16v3H4z"/><circle cx="8" cy="16" r=".5"/><circle cx="16" cy="16" r=".5"/></svg>'
ICON_SIZE = '<svg viewBox="0 0 24 24"><path d="M4 4h16v16H4zM4 9h16M9 4v16"/></svg>'


# =============================================================== HTML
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
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#001F49">'
            f'<title>{e(title)}</title><meta name="description" content="{e(desc)}">{og}'
            f'<link rel="icon" href="{rel}assets/favicon.png">'
            f'<link rel="stylesheet" href="{rel}assets/style.css"></head><body>')


def header_html(rel, root, has_logo, has_face):
    logo = f'<img class="logo" src="{rel}assets/logo.png" alt="Harcourts Cape Agulhas">' if has_logo else ""
    face = f'<img src="{rel}assets/deaudette.jpg" alt="{e(CONTACT_NAME)}">' if has_face else ""
    return (f'<header class="top"><div class="in">'
            f'<a class="brand" href="{root}"><img src="{root}icon-192.png" alt="" onerror="this.style.display=\'none\'">'
            f'<span>Southern Tip Insider<small>Suidpunt Insider</small></span></a><div class="sp"></div>{logo}'
            f'<div class="who">{face}<div><b>{e(CONTACT_NAME)}</b><span>{e(CONTACT_PHONE_DISPLAY)}</span></div></div>'
            f'<button class="lang langbtn" type="button" aria-label="Language / Taal">AF</button>'
            f'<a class="btn cyan sm" href="tel:+{CONTACT_PHONE_INTL}">{T("Call", "Bel")}</a></div></header>')


def footer_html(updated, rel, has_logo):
    logo = f'<img src="{rel}assets/logo.png" alt="Harcourts Cape Agulhas">' if has_logo else ""
    note_en = ("Prices, availability and details are updated every night (last update " + updated +
               ") and are subject to change. Please verify all details before making an offer.")
    note_af = ("Pryse, beskikbaarheid en besonderhede word elke nag opgedateer (laaste opdatering " + updated +
               ") en kan verander. Verifieer asseblief alle besonderhede voordat jy ’n aanbod maak.")
    return (f'<footer class="foot"><div class="in">{logo}'
            f'<p><b>{e(CONTACT_NAME)}</b> · {T("Property Practitioner · Harcourts Cape Agulhas", "Eiendomspraktisyn · Harcourts Cape Agulhas")} · {e(CONTACT_FFC)}</p>'
            f'<p>{T(note_en, note_af)}</p></div></footer>')


def facts_html(l):
    out = []
    land = "Vacant" in l["type"]
    if l["bed"] and not land:
        out.append(f'<span>{ICON_BED}{e(l["bed"])} {T("Bed", "Slk")}</span>')
    if l["bath"] and not land:
        out.append(f'<span>{ICON_BATH}{e(l["bath"])} {T("Bath", "Badk")}</span>')
    if l["park"]:
        out.append(f'<span>{ICON_CAR}{e(l["park"])} {T("Parking", "Parkering")}</span>')
    elif l["garage"]:
        out.append(f'<span>{ICON_CAR}{e(l["garage"])} {T("Garage", "Motorhuis")}</span>')
    if l["land"]:
        out.append(f'<span>{ICON_SIZE}{e(l["land"])} m²</span>')
    return "".join(out)


def badges_html(l, static=False):
    b = ""
    if l["under_offer"]:
        b += f'<span class="badge uo">{T("Under offer", "Onder aanbod")}</span>'
    elif is_new(l):
        b += f'<span class="badge">{T("New", "Nuut")}</span>'
    if l["reduced"] and not l["under_offer"]:
        b += f'<span class="badge rd">{T("Reduced", "Verlaag")}</span>'
    if l["no_duty"]:
        b += f'<span class="badge nd">{T("No transfer duty", "Geen oordragkoste")}</span>'
    if not b:
        return ""
    if static:
        return f'<div class="badges" style="position:static;flex-direction:row;flex-wrap:wrap">{b}</div>'
    return f'<div class="badges">{b}</div>'


def flags_of(l):
    f = []
    if l["no_duty"]:
        f.append("duty")
    if l["sea_view"]:
        f.append("sea")
    if l["pet_friendly"]:
        f.append("pet")
    return " ".join(f)


def card_html(l):
    cover = l["_cover"]
    t_en, t_af = title_pair(l)
    img = f'<img loading="lazy" src="{cover}" alt="{e(t_en)} in {e(l["area"])}">' if cover else ""
    n = len(l["_photos"])
    pill = (f'<span class="count-pill">{n} {T("photos", "foto’s")}</span>' if n > 1 else "")
    search = " ".join([l["desc"], af(l["desc"]), l["area"], l["type"], l["ref"], l["headline"],
                       " ".join(l["description"])[:400],
                       " ".join(" ".join(v) for v in l["features"].values())]).lower()
    return (f'<a class="card" href="property/{e(l["ref"])}/" data-town="{e(l["_town"])}" data-type="{e(l["type"])}" '
            f'data-price="{price_number(l["price"])}" data-date="{e(l["date_listed"])}" data-beds="{e(l["bed"] or 0)}" '
            f'data-baths="{e(int(float(l["bath"])) if l["bath"] else 0)}" data-flags="{flags_of(l)}" '
            f'data-uo="{1 if l["under_offer"] else 0}" data-search="{e(search)}">'
            f'<div class="ph">{img}{badges_html(l)}{pill}</div>'
            f'<div class="bd"><div class="price">{price_span(l)}</div>'
            f'<div class="t">{T(t_en, t_af)}</div><div class="ar">{e(area_label(l["area"]))}</div>'
            f'<div class="facts">{facts_html(l)}</div></div></a>')


def build_index(listings, updated, has_logo, has_face):
    towns = [t for t in ("Struisbaai", "L’Agulhas", "Suiderstrand") if any(l["_town"] == t for l in listings)]
    types = sorted({l["type"] for l in listings if l["type"]})
    town_chips = f'<button class="chip on" data-v="all" type="button">{T("All areas", "Alle gebiede")}</button>' + "".join(
        f'<button class="chip" data-v="{e(t)}" type="button">{e(t)}</button>' for t in towns)
    type_chips = f'<button class="chip on" data-v="all" type="button">{T("All types", "Alle tipes")}</button>' + "".join(
        f'<button class="chip" data-v="{e(t)}" type="button">{T(t, af(t))}</button>' for t in types)

    def sel(id_, label_en, label_af, options):
        opts = "".join(f'<option value="{v}" data-en="{e(en_)}" data-af="{e(af_)}">{e(en_)}</option>'
                       for v, en_, af_ in options)
        return (f'<label class="fld"><span data-en="{e(label_en)}" data-af="{e(label_af)}">{e(label_en)}</span>'
                f'<select id="{id_}">{opts}</select></label>')

    prices = [price_number(l["price"]) for l in listings if price_number(l["price"])]
    steps = [v for v in PRICE_STEPS if not prices or v <= max(prices) * 1.6] or PRICE_STEPS
    min_sel = sel("min", "Min price", "Min prys", [(0, "No minimum", "Geen minimum")] +
                  [(v, step_label(v), step_label(v)) for v in steps])
    max_sel = sel("max", "Max price", "Maks prys", [(0, "No maximum", "Geen maksimum")] +
                  [(v, step_label(v), step_label(v)) for v in steps])
    beds_sel = sel("beds", "Bedrooms", "Slaapkamers", [(0, "Any", "Enige")] +
                   [(n, f"{n}+", f"{n}+") for n in (1, 2, 3, 4, 5, 6)])
    baths_sel = sel("baths", "Bathrooms", "Badkamers", [(0, "Any", "Enige")] +
                    [(n, f"{n}+", f"{n}+") for n in (1, 2, 3, 4)])
    sort_sel = sel("sort", "Sort by", "Sorteer", [("price-asc", "Price: low to high", "Prys: laag na hoog"),
                                                  ("price-desc", "Price: high to low", "Prys: hoog na laag"),
                                                  ("new", "Newest first", "Nuutste eerste")])

    tick_defs = []
    if any(l["no_duty"] for l in listings):
        tick_defs.append(("duty", "No transfer duty", "Geen oordragkoste"))
    if any(l["sea_view"] for l in listings):
        tick_defs.append(("sea", "Sea views", "Seeuitsig"))
    if any(l["pet_friendly"] for l in listings):
        tick_defs.append(("pet", "Pet friendly", "Troeteldiervriendelik"))
    if any(l["under_offer"] for l in listings):
        tick_defs.append(("hideuo", "Hide under offer", "Versteek onder aanbod"))
    ticks = "".join(f'<label class="tick"><input type="checkbox" data-f="{k}">{T(en_, af_)}</label>'
                    for k, en_, af_ in tick_defs)
    ticks = f'<div class="ticks">{ticks}</div>' if ticks else ""

    n = len(listings)
    h = head_html("Property for sale · Southern Tip Insider",
                  "Homes and stands for sale in Struisbaai, L’Agulhas and Suiderstrand, with all photos and full details.",
                  "", next((l["_cover"] for l in listings if l["_cover"]), ""), "/")
    h += header_html("", "../", has_logo, has_face)
    hero_en = f"{n} homes and stands for sale · Struisbaai · L’Agulhas · Suiderstrand"
    hero_af = f"{n} huise en erwe te koop · Struisbaai · L’Agulhas · Suiderstrand"
    h += (f'<section class="hero"><div class="in"><h1>{T("Find your place at the Southern Tip", "Vind jou plek aan die Suidpunt")}</h1>'
          f'<p>{T(hero_en, hero_af)}</p></div></section>'
          f'<main class="wrap"><a class="back" href="../">← {T("Back to the guide", "Terug na die gids")}</a>'
          f'<div class="filters">'
          f'<div class="frow"><label class="fld grow"><span data-en="Search" data-af="Soek">Search</span>'
          f'<input id="q" type="search" placeholder="Try: sea view, braai, RL76310…" '
          f'data-ph-en="Try: sea view, braai, RL76310…" data-ph-af="Probeer: seeuitsig, braai, RL76310…"></label></div>'
          f'<div class="frow"><div class="chips" data-k="town">{town_chips}</div></div>'
          f'<div class="frow"><div class="chips" data-k="type">{type_chips}</div></div>'
          f'<div class="frow">{min_sel}{max_sel}{beds_sel}{baths_sel}{sort_sel}</div>'
          f'<div class="frow">{ticks}<div class="actions">'
          f'<button class="btn ghost sm" id="clear" type="button">{T("Clear filters", "Maak filters skoon")}</button>'
          f'<button class="btn cyan sm" id="sharef" type="button">{T("Share these results", "Deel hierdie resultate")}</button></div></div>'
          f'</div>'
          f'<p class="count" id="count"></p><div class="grid" id="grid">{"".join(card_html(l) for l in listings)}</div>'
          f'<div class="empty" id="empty">{T("No properties match these filters. Try clearing one.", "Geen eiendomme pas by hierdie filters nie. Probeer een verwyder.")}</div></main>'
          f'<div class="bar"><a class="btn cyan" href="tel:+{CONTACT_PHONE_INTL}">{T("Call", "Bel")}</a>'
          f'<a class="btn wa" href="https://wa.me/{CONTACT_PHONE_INTL}">WhatsApp</a></div>')
    h += footer_html(updated, "", has_logo) + '<script src="assets/app.js"></script></body></html>'
    return h


def build_property(l, updated, has_logo, has_face):
    rel, root = "../../", "../../../"
    ref = l["ref"]
    photos = l["_photos"]
    folder = f"{rel}img/{ref}/"
    t_en, t_af = title_pair(l)
    title = f'{t_en} for sale in {area_label(l["area"])}'
    desc = (l["description"][0] if l["description"] else title)[:200]
    og = f'img/{ref}/{photos[0]}.jpg' if photos else ""
    h = head_html(f'{title} · {price_text(l)}', desc, rel, og, f"/property/{ref}/")
    h += header_html(rel, root, has_logo, has_face)

    thumbs = "".join(
        f'<button type="button" data-full="{folder}{p}.jpg" data-alt="{e(t_en)} photo {i + 1}">'
        f'<img loading="lazy" src="{folder}{p}_s.jpg" alt=""></button>' for i, p in enumerate(photos))
    stage = (f'<div class="stage" id="stage"><img id="main" alt=""><button class="nav p" type="button" aria-label="Previous photo">‹</button>'
             f'<button class="nav n" type="button" aria-label="Next photo">›</button><div class="counter" id="ctr"></div></div>'
             f'<div class="thumbs">{thumbs}</div>') if photos else \
        f'<div class="stage" style="cursor:default;display:flex;align-items:center;justify-content:center"><p style="color:#fff">{T("Photos coming soon", "Foto’s kom binnekort")}</p></div>'

    land = "Vacant" in l["type"]
    key = []
    if l["bed"] and not land:
        key.append((l["bed"], "Bedrooms", "Slaapkamers"))
    if l["bath"] and not land:
        key.append((l["bath"], "Bathrooms", "Badkamers"))
    if l["park"]:
        key.append((l["park"], "Parking", "Parkering"))
    elif l["garage"]:
        key.append((l["garage"], "Garages", "Motorhuise"))
    if l["land"]:
        key.append((l["land"] + " m²", "Land", "Grond"))
    if l["floor"]:
        key.append((l["floor"] + " m²", "Floor", "Vloer"))
    kf = "".join(f"<div><b>{e(a)}</b>{T(b, c)}</div>" for a, b, c in key[:6])
    kf = f'<div class="kf">{kf}</div>' if kf else ""

    link = f"{SITE_URL}/property/{ref}/" if SITE_URL else ""
    msg_en = (f"Hi Deaudette, I'd like more information on the {l['desc']} in {area_label(l['area'])} "
              f"({price_text(l)}, ref {ref}). {link}").strip()
    msg_af = (f"Hallo Deaudette, ek wil graag meer inligting hê oor die {t_af} in {area_label(l['area'])} "
              f"({l['price'] or 'prys op aanvraag'}, verw. {ref}). {link}").strip()
    wa_en = f"https://wa.me/{CONTACT_PHONE_INTL}?text={quote(msg_en)}"
    wa_af = f"https://wa.me/{CONTACT_PHONE_INTL}?text={quote(msg_af)}"
    mail = f"mailto:{CONTACT_EMAIL}?subject={quote('Enquiry: ' + l['desc'] + ' ' + area_label(l['area']) + ' ' + ref)}"
    face = f'<img src="{rel}assets/deaudette.jpg" alt="{e(CONTACT_NAME)}">' if has_face else ""
    maplink = f"https://www.google.com/maps/search/?api=1&query={quote(area_label(l['area']) + ', Western Cape, South Africa')}"

    side = (f'<aside class="side">{badges_html(l, True)}'
            f'<div class="price" style="margin-top:8px">{price_span(l)}</div><h1>{T(t_en, t_af)}</h1>'
            f'<div class="ar">{e(area_label(l["area"]))}</div>{kf}'
            f'<div class="agent">{face}<div><b>{e(CONTACT_NAME)}</b><span>{T("Property Practitioner · Harcourts Cape Agulhas", "Eiendomspraktisyn · Harcourts Cape Agulhas")}</span></div></div>'
            f'<div class="cta"><a class="btn cyan" href="tel:+{CONTACT_PHONE_INTL}">{T("Call", "Bel")} {e(CONTACT_PHONE_DISPLAY)}</a>'
            f'<a class="btn wa" href="{wa_en}" data-wa-en="{e(wa_en)}" data-wa-af="{e(wa_af)}">WhatsApp Deaudette</a>'
            f'<a class="btn ghost" href="{mail}">{T("Email", "E-pos")}</a>'
            f'<button class="btn ghost" id="share" type="button">{T("Share this property", "Deel hierdie eiendom")}</button></div></aside>')

    body = f'<h2>{e(l["headline"])}</h2>' if l["headline"] else f'<h2>{T("About this property", "Oor hierdie eiendom")}</h2>'
    body += "".join(f"<p>{e(p)}</p>" for p in l["description"])
    for sec, items in l["features"].items():
        body += (f'<h3>{T(sec, AF_HEADS.get(sec, sec))}</h3>'
                 f'<ul class="tags">{"".join(f"<li>{e(i)}</li>" for i in items)}</ul>')

    d_en, d_af = fmt_date(l["date_listed"]), fmt_date(l["date_listed"], "af")
    rows = [("Reference", "Verwysing", ref, ref), ("Property type", "Tipe eiendom", l["type"], af(l["type"])),
            ("Area", "Gebied", area_label(l["area"]), area_label(l["area"])),
            ("Price", "Prys", price_text(l), l["price"] or "Prys op aanvraag"),
            ("Bedrooms", "Slaapkamers", "" if land else l["bed"], "" if land else l["bed"]),
            ("Bathrooms", "Badkamers", "" if land else l["bath"], "" if land else l["bath"]),
            ("Parking", "Parkering", l["park"], l["park"]), ("Garages", "Motorhuise", l["garage"], l["garage"]),
            ("Land size", "Grondgrootte", f'{l["land"]} m²' if l["land"] else "", f'{l["land"]} m²' if l["land"] else ""),
            ("Floor size", "Vloergrootte", f'{l["floor"]} m²' if l["floor"] else "", f'{l["floor"]} m²' if l["floor"] else ""),
            ("Monthly rates", "Maandelikse munisipale belasting", l["rates"], l["rates"]),
            ("Monthly levies", "Maandelikse heffings", l["levies"], l["levies"]),
            ("Listed", "Gelys", d_en, d_af)]
    table = "".join(f"<tr><td>{T(a, b)}</td><td>{T(c, d)}</td></tr>" for a, b, c, d in rows if c)

    h += (f'<main class="wrap"><a class="back" href="{rel}">← {T("All properties", "Alle eiendomme")}</a>'
          f'<a class="back" href="{root}">{T("Back to the guide", "Terug na die gids")}</a>'
          f'<div class="g2"><section>{stage}</section>{side}</div>'
          f'<section class="sec">{body}</section>'
          f'<section class="sec"><h2>{T("Property details", "Eiendomsbesonderhede")}</h2><table class="d">{table}</table>'
          f'<p style="margin-top:12px"><a href="{maplink}" target="_blank" rel="noopener" style="color:var(--cyan);font-weight:700">'
          f'{T("View area on the map →", "Sien die gebied op die kaart →")}</a></p></section></main>'
          f'<div class="bar"><a class="btn cyan" href="tel:+{CONTACT_PHONE_INTL}">{T("Call", "Bel")}</a>'
          f'<a class="btn wa" href="{wa_en}" data-wa-en="{e(wa_en)}" data-wa-af="{e(wa_af)}">WhatsApp</a></div>'
          f'<div class="lb" id="lb"><button class="x" id="lbx" type="button" aria-label="Close">×</button>'
          f'<button class="nav p" type="button" aria-label="Previous">‹</button><img id="lbi" alt="">'
          f'<button class="nav n" type="button" aria-label="Next">›</button><div class="cnt" id="lbc"></div></div>')
    h += footer_html(updated, rel, has_logo) + f'<script src="{rel}assets/app.js"></script></body></html>'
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
            bg = lg.getpixel((6, lg.height - 6))
            diff = ImageChops.difference(lg, Image.new("RGB", lg.size, bg)).convert("L").point(lambda x: 255 if x > 40 else 0)
            box = diff.getbbox()
            if box:
                pad = 12
                lg = lg.crop((max(box[0] - pad, 0), max(box[1] - pad, 0),
                              min(box[2] + pad, lg.width), min(box[3] + pad, lg.height)))
            lg.save(os.path.join(a, "logo.png"))
            fav = Image.new("RGB", (64, 64), bg)
            t = lg.copy()
            t.thumbnail((60, 60))
            fav.paste(t, ((64 - t.width) // 2, (64 - t.height) // 2))
            fav.save(os.path.join(a, "favicon.png"))
            has_logo = True
        except Exception as ex:
            log("  logo problem:", ex)
    if os.path.exists(HEADSHOT_SRC):
        try:
            im = Image.open(HEADSHOT_SRC).convert("RGB")
            w, h = im.size
            side = min(w, h)
            im.crop(((w - side) // 2, 0, (w - side) // 2 + side, side)).resize((400, 400), Image.LANCZOS).save(
                os.path.join(a, "deaudette.jpg"), quality=88)
            has_face = True
        except Exception as ex:
            log("  headshot problem:", ex)
    return has_logo, has_face


def main():
    os.makedirs(DEBUG, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    links = collect_listings()
    if not links:
        log("No listings found - leaving the site as it is.")
        sys.exit(1)
    links, dropped = prefilter(links)
    log(f"\n{len(links)} listings to open (skipped without opening: {dropped or 'none'}). [{mins():.1f} min]\n")

    def work(item):
        lid, (url, text) = item
        return lid, parse_detail(lid, url, text)

    listings, skipped = [], {}
    with ThreadPoolExecutor(max_workers=PAGE_WORKERS) as ex:
        for n, (lid, l) in enumerate(ex.map(work, links.items()), 1):
            if not l:
                skipped["page would not open"] = skipped.get("page would not open", 0) + 1
                log(f"[{n}/{len(links)}] {lid}: page would not open")
                continue
            why = None
            if l["sold"]:
                why = "sold"
            elif l["under_offer"] and not INCLUDE_UNDER_OFFER:
                why = "under offer"
            elif not TOWN_OK.search(l["area"]) or TOWN_NO.search(l["area"]):
                why = f'other town ({l["area"] or "unknown"})'
            if why:
                skipped[why] = skipped.get(why, 0) + 1
                log(f"[{n}/{len(links)}] {lid}: skipped ({why})")
                continue
            l["_town"] = town_of(l["area"])
            listings.append(l)
            log(f'[{n}/{len(links)}] {l["ref"]} | {l["desc"]} | {l["area"]} | price={l["price"] or "NOT FOUND"} | '
                f'{len(l["photos"])} photo(s) found | {len(l["description"])} description paragraph(s)')

    # safety: never wipe a good site because of a bad scrape
    prev = 0
    try:
        prev = len(json.load(open(os.path.join(OUT, "listings.json"), encoding="utf-8")))
    except Exception:
        pass
    if not listings or (prev >= 6 and len(listings) < prev * 0.5 and not os.environ.get("FORCE")):
        log(f"\nSAFETY STOP: found {len(listings)} listings but the site had {prev}. "
            f"Site NOT changed. (Set FORCE=1 to override.)")
        sys.exit(1)

    has_logo, has_face = prepare_assets()
    open(os.path.join(DEBUG, "first_listing.html"), "w", encoding="utf-8").write(listings[0]["_raw"])
    json.dump({l["ref"]: [p["variants"] for p in l["photos"]] for l in listings},
              open(os.path.join(DEBUG, "photo_urls.json"), "w"), indent=1)

    stats = download_all_photos(listings)
    for l in listings:
        n = len(l["_photos"])
        if n < 3:
            log(f'  check: {l["ref"]} has only {n} photo(s) (found {len(l["photos"])} on the page)')

    listings.sort(key=lambda l: (price_number(l["price"]) or 10 ** 12))
    updated = datetime.now(SAST).strftime("%d %B %Y, %H:%M").lstrip("0")

    keep_refs = {l["ref"] for l in listings}
    for sub in ("img", "property"):
        base = os.path.join(OUT, sub)
        if os.path.isdir(base):
            for d in os.listdir(base):
                if d not in keep_refs:
                    shutil.rmtree(os.path.join(base, d), ignore_errors=True)

    open(os.path.join(OUT, "index.html"), "w", encoding="utf-8").write(
        build_index(listings, updated, has_logo, has_face))
    for l in listings:
        d = os.path.join(OUT, "property", l["ref"])
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "index.html"), "w", encoding="utf-8").write(
            build_property(l, updated, has_logo, has_face))

    public = []
    for l in listings:
        item = {k: v for k, v in l.items() if not k.startswith("_") and k != "photos"}
        item["town"] = l["_town"]
        item["photos"] = l["_photos"]
        item["page"] = f'homes/property/{l["ref"]}/'
        public.append(item)
    json.dump(public, open(os.path.join(OUT, "listings.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    json.dump({l["id"]: f'homes/property/{l["ref"]}/' for l in listings},
              open(os.path.join(OUT, "links.json"), "w"), indent=1)

    log("\nSkipped:", skipped or "none")
    log(f"Done in {mins():.1f} min: {len(listings)} properties, {sum(len(l['_photos']) for l in listings)} photos.")
    if stats["late"]:
        log(f"\n*** NOT FINISHED: {stats['late']} photos were postponed because of the time limit. "
            f"The site has been built and saved with what was done. "
            f"RUN THE WORKFLOW AGAIN to carry on where it stopped. ***")


if __name__ == "__main__":
    main()
