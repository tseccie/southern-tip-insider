// Southern Tip Insider – nightly Harcourts Cape Agulhas listings refresh (Node 20+, no dependencies)
// Only keeps listings in Struisbaai (incl. Oceanview Heights / Langezandt), L'Agulhas and Suiderstrand.
// If fewer than MIN_OK listings are found, the previous listings.json is kept.
import { writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";

const BRANCH_URL = "https://www.harcourts.co.za/results/branch/1414/";
const ORIGIN = "https://www.harcourts.co.za";
const TOWNS = /struisbaai|agulhas|suiderstrand|oceanview|langezandt/i;   // edit to change the area
const MAX_PAGES = 25, MIN_OK = 3, CONCURRENCY = 4;
const UA = "Mozilla/5.0 (compatible; SouthernTipInsiderBot/1.0; +https://southerntipinsider-struisbaai-agulhas.netlify.app/)";
const OUT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "listings.json");
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function get(url, tries = 3) {
  for (let i = 0; i < tries; i++) {
    try { const r = await fetch(url, { headers: { "User-Agent": UA, "Accept": "text/html" } });
      if (r.ok) return await r.text(); if (r.status === 404) return ""; } catch (_) {}
    await sleep(1500 * (i + 1));
  }
  return "";
}

const LINK_RE = /href=["']((?:https:\/\/www\.harcourts\.co\.za)?\/results\/[a-z-]+\/for-sale\/[a-z0-9-]+\/([a-z0-9-]+)\/[a-z0-9-]+\/(\d{5,})\/?)["']/gi;
export function findListingLinks(html) {
  const out = new Map();
  for (const m of html.matchAll(LINK_RE)) {
    if (!TOWNS.test(m[2])) continue;                       // suburb filter
    const href = m[1].startsWith("http") ? m[1] : ORIGIN + m[1];
    out.set(m[3], href.endsWith("/") ? href : href + "/");
  }
  return out;
}
const ALL_RE = /\/results\/[a-z-]+\/for-sale\/[a-z0-9-]+\/[a-z0-9-]+\/[a-z0-9-]+\/(\d{5,})/gi;
const allIds = html => new Set([...html.matchAll(ALL_RE)].map(m => m[1]));

async function collectLinks() {
  const keep = new Map();
  for (const style of ["?page=", "?pg=", "page-"]) {
    const seen = new Set(); let pages = 0;
    for (let p = 1; p <= MAX_PAGES; p++) {
      const url = p === 1 ? BRANCH_URL : style === "page-" ? `${BRANCH_URL}page-${p}/` : BRANCH_URL + style + p;
      const html = await get(url); if (!html) break;
      const ids = allIds(html); let fresh = 0;
      for (const id of ids) if (!seen.has(id)) { seen.add(id); fresh++; }
      if (!fresh) break;                       // paging stopped giving new listings
      for (const [id, href] of findListingLinks(html)) keep.set(id, href);
      pages++; await sleep(600);
    }
    if (pages > 1) break;                      // this paging style works
  }
  return keep;
}

const strip = h => h.replace(/<script[\s\S]*?<\/script>/gi, " ").replace(/<style[\s\S]*?<\/style>/gi, " ").replace(/<[^>]+>/g, " ")
  .replace(/&nbsp;/g, " ").replace(/&amp;/g, "&").replace(/&#39;|&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, " ").trim();
const meta = (h, p) => { const m = h.match(new RegExp(`<meta[^>]+(?:property|name)=["']${p}["'][^>]*content=["']([^"']*)["']`, "i"))
  || h.match(new RegExp(`<meta[^>]+content=["']([^"']*)["'][^>]*(?:property|name)=["']${p}["']`, "i")); return m ? m[1].replace(/&amp;/g, "&").trim() : ""; };
const num = s => (s == null ? null : Number(String(s).replace(/[^\d.]/g, "")) || null);
const titleCase = s => s.replace(/-/g, " ").replace(/\b\w/g, c => c.toUpperCase());

export function parseDetail(html, url, id) {
  const text = strip(html);
  const seg = url.replace(ORIGIN, "").split("/").filter(Boolean);
  const title = (meta(html, "og:title") || (html.match(/<title>([^<]*)<\/title>/i) || [, ""])[1]).split("|")[0].trim();
  const priceM = text.match(/R\s?(\d{1,3}(?:[ ,]\d{3})+)(?!\s*(?:pm|p\/m|per month))/i);
  const top = text.slice(0, 5000), flags = [];
  if (/Under Offer/i.test(top)) flags.push("under-offer");
  if (/No Transfer Duty/i.test(top)) flags.push("no-transfer-duty");
  if (/\bSold\b/i.test(top.slice(0, 600))) flags.push("sold");
  const listed = text.match(/Date Listed\s*(\d{2})-(\d{2})-(\d{2})/) || [];
  return { id, ref: (text.match(/Web Ref\.?\s*([A-Z]{1,4}\d{3,})/i) || [, null])[1], url, title,
    headline: (text.match(/Overview\s+(.{10,140}?)\s+Web Ref/i) || [, ""])[1].trim(),
    suburb: titleCase(seg[4] || ""), type: (seg[5] || "").toLowerCase(),
    price: priceM ? num(priceM[1]) : null, poa: !priceM && /\bPOA\b|Price on application/i.test(top),
    beds: num((text.match(/(\d+(?:\.\d)?)\s+Bedrooms?\b/i) || [])[1]), baths: num((text.match(/(\d+(?:\.\d)?)\s+Bathrooms?\b/i) || [])[1]),
    garages: num((text.match(/(\d+)\s+Garages?\b/i) || [])[1]), land: num((text.match(/Land size\s*([\d ,.]+)\s*m/i) || [])[1]),
    floor: num((text.match(/Floor size\s*([\d ,.]+)\s*m/i) || [])[1]), image: meta(html, "og:image"), flags,
    listed: listed.length ? `20${listed[3]}-${listed[2]}-${listed[1]}` : null };
}

async function pool(items, n, fn) { const out = []; let i = 0;
  await Promise.all(Array.from({ length: n }, async () => { while (i < items.length) { const k = i++; out[k] = await fn(items[k]); await sleep(400); } })); return out; }

async function main() {
  const links = await collectLinks();
  console.log(`Found ${links.size} for-sale listings in Struisbaai / L'Agulhas / Suiderstrand`);
  const rows = await pool([...links.entries()], CONCURRENCY, async ([id, url]) => {
    const html = await get(url); if (!html) return null;
    try { return parseDetail(html, url, id); } catch (e) { console.warn("parse failed", url, e.message); return null; } });
  const listings = rows.filter(r => r && r.title && !r.flags.includes("sold") && TOWNS.test(r.suburb));
  listings.sort((a, b) => (b.listed || "").localeCompare(a.listed || "") || (b.price || 0) - (a.price || 0));
  if (listings.length < MIN_OK) { console.error(`Only ${listings.length} listings – keeping previous listings.json`); process.exit(1); }
  await writeFile(OUT, JSON.stringify({ updatedAt: new Date().toISOString(), source: BRANCH_URL, count: listings.length, listings }, null, 1));
  console.log(`Wrote ${listings.length} listings`);
}
if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) main().catch(e => { console.error(e); process.exit(1); });
