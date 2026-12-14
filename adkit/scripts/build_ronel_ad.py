#!/usr/bin/env python3
"""
Builds Facebook ad images for Deaudette Louw from Ronel Breedt's current
Harcourts Cape Agulhas listings.

Runs on GitHub Actions (GitHub's servers CAN reach harcourts.co.za).
Output goes to the ads/ folder:
  ads/overview_1.png, overview_2.png ...  (6 listings per image, with photos)
  ads/card_<ref>.png                      (one big card per listing)
  ads/listings_used.json                  (what went into the ads - check this!)
"""
import glob, io, json, os, re, sys, time
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont, ImageOps

# ------------------------------------------------------------------ settings
AGENT_URL = "https://www.harcourts.co.za/results/agent/11834/"   # Ronel Breedt
BASE = "https://www.harcourts.co.za"
CONTACT_NAME = "Deaudette Louw"
CONTACT_PHONE = "084 608 3407"
CONTACT_EMAIL = "deaudette.louw@harcourts.co.za"
INCLUDE_UNDER_OFFER = False          # set True to keep "Under offer" listings
PER_PAGE = 6                         # listings per overview image
OUT = "ads"
LOGO = "assets/harcourts-logo.png"   # optional: drop the real logo here
HEADSHOT = "assets/deaudette.jpg"    # optional: drop Deaudette's photo here

NAVY, CYAN, WHITE, LIGHT = (0, 32, 91), (0, 174, 239), (255, 255, 255), (232, 246, 253)
HEAD = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124 Safari/537.36",
        "Accept-Language": "en-ZA,en;q=0.9"}

# --------------------------------------------------------------------- fonts
_FONT_CACHE = {}

def _find_font(bold):
    pats = (["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "Arial_Bold.ttf", "arialbd.ttf"] if bold
            else ["DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Arial.ttf", "arial.ttf"])
    for pat in pats:
        hits = glob.glob(f"/usr/share/fonts/**/{pat}", recursive=True)
        if hits:
            return hits[0]
    return None

def font(size, bold=False):
    key = (size, bold)
    if key not in _FONT_CACHE:
        path = _find_font(bold)
        try:
            _FONT_CACHE[key] = ImageFont.truetype(path, size) if path else ImageFont.load_default(size)
        except Exception:
            _FONT_CACHE[key] = ImageFont.load_default(size)
    return _FONT_CACHE[key]

# ------------------------------------------------------------------ scraping
def get(url, **kw):
    for attempt in range(3):
        try:
            r = requests.get(url, headers=HEAD, timeout=30, **kw)
            if r.status_code == 200:
                return r
            print(f"  HTTP {r.status_code} for {url}")
        except Exception as e:
            print(f"  error {e} for {url}")
        time.sleep(2)
    return None

LISTING_RE = re.compile(r"/results/residential/for-sale/[^\"'\s?#]+?/(\d{5,})/?")

def find_listing_links(html):
    """Return {id: (url, card_text)} for every listing link on a results page."""
    soup = BeautifulSoup(html, "html.parser")
    found = {}
    for a in soup.find_all("a", href=True):
        m = LISTING_RE.search(a["href"])
        if not m:
            continue
        lid = m.group(1)
        # card text = the link's text, or its parents' text if the link is just the photo
        text = a.get_text(" ", strip=True)
        node = a
        for _ in range(3):
            if len(text) >= 25 or node.parent is None:
                break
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
        print(f"Results page {page}: {url}")
        r = get(url)
        if r is None:
            break
        if page == 1:
            os.makedirs(OUT, exist_ok=True)
            open(f"{OUT}/debug_agent_page1.html", "w", encoding="utf-8").write(r.text)
        links = find_listing_links(r.text)
        new = {k: v for k, v in links.items() if k not in all_links}
        print(f"  {len(links)} listings on page, {len(new)} new")
        if not new:
            break
        all_links.update(new)
        page += 1
    return all_links

# a price like R3,950,000 / R 3 950 000 / R3950000 / R3.950.000
PRICE_RES = [
    re.compile(r"R\s?(\d{1,3}(?:[,.]\d{3})+)(?!\d)"),                     # R3,950,000 / R3.950.000
    re.compile(r"R\s?(\d{1,3}(?:[\s\u00a0]\d{3}(?!\d|\s?m))+)(?!\d)"),  # R3 950 000 (not followed by m2)
    re.compile(r"R\s?(\d{4,9})(?!\d)"),                                    # R3950000
]

def extract_price(txt):
    """Find a price in some text. Returns 'R3 950 000', 'POA' or '' if nothing found."""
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

def parse_detail(lid, url, card_text):
    r = get(url)
    if r is None:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    text = soup.get_text(" ", strip=True)

    title = (soup.find("meta", property="og:title") or {}).get("content") or \
            (soup.title.string if soup.title else "") or ""
    title = title.replace("| Harcourts South Africa", "").strip()

    m = re.match(r"^(.*?)\s+(For Sale|Sold|To Let)\s+in\s+(.+)$", title, re.I)
    desc, status_word, area = (m.group(1), m.group(2), m.group(3)) if m else (title, "", "")
    area = area.split("|")[0].strip()

    head = text[:1500]
    sold = status_word.lower() == "sold" or re.search(r"\bSold in\b", title) is not None
    under_offer = bool(re.search(r"under offer", head, re.I) or re.search(r"under offer", card_text, re.I))

    # price: results-page card first, then the listing page (several fallbacks)
    price = (extract_price(card_text)
             or extract_price(title)
             or extract_price((soup.find("meta", property="og:description") or {}).get("content", ""))
             or extract_price(head)
             or extract_price(text[:6000]))

    web_ref = (re.search(r"Web Ref\.?\s*(RL\d+)", text) or [None, f"id{lid}"])[1]

    bed = re.search(r"(\d+)\s+Bedrooms?", text)
    bath = re.search(r"(\d+(?:\.\d)?)\s+Bathrooms?", text)
    garage = re.search(r"(\d+)\s+(?:Garages?|Parkings?)", text)

    img = (soup.find("meta", property="og:image") or {}).get("content")
    if not img:
        m2 = re.search(r"https://[^\"'\s]+cloudfront\.net/media/uploads/[^\"'\s]+\.(?:jpg|jpeg|png|webp)", r.text)
        img = m2.group(0) if m2 else None

    return dict(id=lid, ref=web_ref, url=url, title=title, desc=desc, area=area, price=price,
                bed=bed.group(1) if bed else "", bath=bath.group(1) if bath else "",
                park=garage.group(1) if garage else "", sold=sold, under_offer=under_offer,
                image=img, card_text=card_text[:300])

def get_photo(url):
    if not url:
        return None
    r = get(url)
    try:
        return Image.open(io.BytesIO(r.content)).convert("RGB") if r else None
    except Exception:
        return None

# ----------------------------------------------------------------- rendering
def tw(d, s, f):
    return d.textlength(s, font=f)

def fit_text(d, s, f_size, max_w, bold=False, min_size=14):
    size = f_size
    while size > min_size and tw(d, s, font(size, bold)) > max_w:
        size -= 1
    return font(size, bold)

def kind(l):
    d = l["desc"]
    if "Vacant" in d:
        return d
    m = re.search(r"\d+\s*Bedroom\s+(.*)", d)
    return f'{l["bed"]} Bed {m.group(1)}' if (m and l["bed"]) else d

def price_text(l):
    return l["price"] or "Price on request"

def footer(im, d, h):
    W, H = im.size
    d.rectangle([0, H - h, W, H], fill=NAVY)
    d.rectangle([0, H - h, W, H - h + 8], fill=CYAN)
    x = 50
    if os.path.exists(HEADSHOT):
        hs = ImageOps.fit(Image.open(HEADSHOT).convert("RGB"), (h - 50, h - 50))
        mask = Image.new("L", hs.size, 0)
        ImageDraw.Draw(mask).ellipse([0, 0, hs.size[0], hs.size[1]], fill=255)
        im.paste(hs, (50, H - h + 30), mask)
        x = 50 + hs.size[0] + 25
    d.text((x, H - h + 24), "Book your viewing with", font=font(22), fill=CYAN)
    d.text((x, H - h + 54), CONTACT_NAME, font=font(40, True), fill=WHITE)
    d.text((x, H - h + 108), f"{CONTACT_PHONE}  ·  {CONTACT_EMAIL}", font=font(24), fill=WHITE)
    if os.path.exists(LOGO):
        lg = Image.open(LOGO).convert("RGBA")
        lg.thumbnail((200, h - 60))
        im.paste(lg, (W - lg.size[0] - 40, H - h + (h - lg.size[1]) // 2), lg)

def header(d, W, title, sub):
    d.rectangle([0, 0, W, 190], fill=NAVY)
    d.rectangle([0, 190, W, 200], fill=CYAN)
    d.text((50, 30), "HARCOURTS  CAPE AGULHAS", font=font(24, True), fill=CYAN)
    d.text((50, 70), title, font=fit_text(d, title, 48, W - 100, True), fill=WHITE)
    d.text((50, 138), sub, font=font(24), fill=WHITE)

def placeholder(size):
    im = Image.new("RGB", size, LIGHT)
    d = ImageDraw.Draw(im)
    t = "Photo coming soon"
    d.text(((size[0] - tw(d, t, font(24))) / 2, size[1] / 2 - 14), t, font=font(24), fill=NAVY)
    return im

def overview(listings, n, total):
    W, H = 1080, 1350
    im = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(im)
    header(d, W, "Find Your Place at the Southern Tip",
           "Homes & stands for sale · Struisbaai · Agulhas · Oceanview Heights")
    top, fh = 225, 175
    gap, mx = 20, 30
    cw = (W - 2 * mx - gap) // 2
    area_h = H - top - fh - 25
    rows = 3
    ch = (area_h - gap * (rows - 1)) // rows
    ph = int(ch * 0.62)
    for i, l in enumerate(listings):
        col, row = i % 2, i // 2
        x, y = mx + col * (cw + gap), top + row * (ch + gap)
        d.rectangle([x, y, x + cw, y + ch], fill=LIGHT)
        photo = l.get("_photo") or placeholder((cw, ph))
        im.paste(ImageOps.fit(photo, (cw, ph)), (x, y))
        label = l["area"].upper()
        d.rectangle([x, y + ph - 34, x + 5 + tw(d, label, font(18, True)) + 20, y + ph], fill=NAVY)
        d.text((x + 10, y + ph - 29), label, font=font(18, True), fill=CYAN)
        t = kind(l)
        d.text((x + 14, y + ph + 8), t, font=fit_text(d, t, 24, cw - 28), fill=NAVY)
        p = price_text(l)
        d.text((x + 14, y + ph + 40), p, font=fit_text(d, p, 34, cw - 28, True), fill=NAVY)
    if total > PER_PAGE:
        d.text((W - 110, 30), f"{n}/{-(-total // PER_PAGE)}", font=font(22, True), fill=CYAN)
    footer(im, d, fh)
    return im

def card(l):
    W, H = 1080, 1350
    im = Image.new("RGB", (W, H), WHITE)
    d = ImageDraw.Draw(im)
    photo = l.get("_photo") or placeholder((W, 760))
    im.paste(ImageOps.fit(photo, (W, 760)), (0, 0))
    d.rectangle([0, 0, W, 70], fill=NAVY)
    d.text((40, 20), "HARCOURTS  CAPE AGULHAS  ·  FOR SALE", font=font(24, True), fill=CYAN)
    d.rectangle([0, 760, W, 770], fill=CYAN)
    d.text((50, 800), l["area"].upper(), font=font(26, True), fill=CYAN)
    t = kind(l)
    d.text((50, 840), t, font=fit_text(d, t, 52, W - 100, True), fill=NAVY)
    is_land = "Vacant" in l["desc"]
    sub = " · ".join(x for x in [
        f'{l["bed"]} Bedrooms' if l["bed"] and not is_land else "",
        f'{l["bath"]} Bathrooms' if l["bath"] and not is_land else "",
        f'{l["park"]} Parking' if l["park"] and not is_land else ""] if x)
    if sub:
        d.text((50, 915), sub, font=font(30), fill=NAVY)
    p = price_text(l)
    d.text((50, 975), p, font=fit_text(d, p, 96, W - 100, True), fill=NAVY)
    d.text((50, 1100), f'Web Ref. {l["ref"]}', font=font(22), fill=(110, 130, 160))
    footer(im, d, 190)
    return im

# ---------------------------------------------------------------------- main
def main():
    os.makedirs(OUT, exist_ok=True)
    links = collect_listings()
    if not links:
        print("\nNo listings found. Open ads/debug_agent_page1.html (saved as an artifact) "
              "and send it to Copilot so the link pattern can be adjusted.")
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
        if not re.search(r"struisbaai|agulhas|oceanview|suiderstrand", l["area"], re.I):
            print(f'  skipped (area: {l["area"]})')
            continue
        l["_photo"] = get_photo(l["image"])
        print(f'  {l["desc"]} | {l["area"]} | price={l["price"] or "NOT FOUND"} | '
              f'photo={"yes" if l["_photo"] else "NO"}')
        listings.append(l)

    missing = [l["ref"] for l in listings if not l["price"]]
    if missing:
        print(f"\nWARNING: no price found for {len(missing)} listing(s): {', '.join(missing)}")
        print("Those show 'Price on request' on the ads. Check ads/listings_used.json (card_text field).")

    # most expensive first; no-price / POA last
    def pv(l):
        n = re.sub(r"\D", "", l["price"])
        return -int(n) if n else 0
    listings.sort(key=pv)

    n_pages = -(-len(listings) // PER_PAGE)
    for i in range(n_pages):
        overview(listings[i * PER_PAGE:(i + 1) * PER_PAGE], i + 1, len(listings)).save(
            f"{OUT}/overview_{i + 1}.png")
    for l in listings:
        card(l).save(f"{OUT}/card_{l['ref']}.png")

    json.dump([{k: v for k, v in l.items() if not k.startswith("_")} for l in listings],
              open(f"{OUT}/listings_used.json", "w"), indent=2, ensure_ascii=False)
    print(f"\nDone: {len(listings)} listings, {n_pages} overview image(s), {len(listings)} cards.")

if __name__ == "__main__":
    main()
