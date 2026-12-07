// Sout**rn T** Insider – nightly Harcourts Cape**gulhas listings refresh (Node 20+**no dependencies)
// Keeps only St**isbaai (incl. Oceanview Heights** Langezandt), L'Agulhas and Suide**trand.**/ Prints detailed diagnostics so **failed run shows exactly why.**mport { writeFile } from "node:fs**romises";
import { fileURLToPath **from "node:url";
import path from**node:path";

const BR**CH_URL = "https://www.harcourts.c**za/results/branch/1414/";
const O**GIN = "**tps://www.harcourts.co.za";
const**OWNS = /struis**ai|agulhas|suiderstrand|**eanview|langezandt/i;
const MAX_P**ES = **, MIN_OK = 1, CONCURRENCY = 3;**onst UA = "Mozilla/5.0 **indows NT 10.0; Win64; x**) AppleWebKit/537.36 (KHTML, like**ec**) Chrome/124.0 Safari/537**6";
const OUT = path.join(path.d**name(fileURLToPath(import.meta.**l)), "..", "listings.json");
cons**sle** = ms => new Promise(r => setTime**t(r, ms));**async function get(url, tries = 3**{
  for (let i = 0; i** tries; i++) {
    try {
      co**t r** await fetch(url, { headers: { "U**r-Agent": UA, "Accept": "text/htm**application/xhtml+**l", "Accept-Language": "en-ZA,en;**0.** } });
      const body = await r**ext();
      console.log(`  GET**{url} -> ${r.status} (${body.leng**} bytes)`);**     if (r.ok) return body;
     **f (r.status === 404) return**";
      if (r.status === 403 || **status === 429 || r.status === 50** console.log("  ! Blocked / rate-**mited by the website. First 200 c**rs:", body.slice(0, 200).replace(**s+/g, " "));
    } catch (e**{ console.log(`  GET ${url} -> ne**ork error: ${e.message**); }
    await sleep(2000 * (**+ 1));
  }
  return "";
}

const **NK_RE =**href=["']((?:https:\/\/www\.harco**ts\.co**za)?\/results\/[a-z-]+\/for-sale\**a-z0-9-]+\/(**-z0-9-]+)\/**-z0-9-]+\/(\d{5,})\/?**"']/gi;
export function findListi**Links(html) {
  const out** new Map();
  for (const m of htm**matchAll(LINK_R**) {
    if (!TOWNS.test(m[2])) co**inue;
    const href = m[1].start**ith("http") ? m[1] :**RIGIN + m[1];
    out.set(m[3], h**f.end**ith("/") ? href : href + "/");** }
  return out;
}
const ALL_RE =**\/results\/**-z-]+\/for-sale\/**-z0-9-]+\/[a-z0-9-]+\/**-z0-9-]+\/(\d{5,})/gi;
const**llIds = html => new Set(**..html.matchAll(ALL_RE)].map(m =>**[1]));

async function collect**nks() {
  const keep = new Map();** for (const style of ["?page=", "**g=", "page-"]) {
    console.log(**rying paging style "${style}"`);
**  const seen = new Set(); let pag** = 0;
    for (let p = 1; p <= MA**PAGES; p++) {
      const url = p**== 1 ? BRANCH_URL : style ===**page-" ? `${BRANCH_URL}page-${p}/**: BRANCH_URL + style + p;
      **nst html = await get(url); if (!h**l) break;
      const ids = allId**html); let fresh = 0;
      for (**nst id of ids) if (!seen.has(id))** seen.add(id);**resh++; }
      console.log(`  pa** ${p}: ${ids**ize} for-sale links on page, ${fr**h} new`);
      if (**=== 1 && !ids.size) console.log("**! Page loaded but no listing link**found – the site may load listing**with JavaScript. First 300 **ars:", html.slice(0, 300).replace**\s+/g,** "));
      if (!fresh) break;
  **  for (const **d, href] of findListingLinks(html** keep.set(id, href);
      pages**; await sleep(700);
    }
    if **ages > 1) break;** }
  return keep;
}

const strip **h => h.replace(/<script[\s\S]*?<\**cript>/**, " ").replace(/<style[\s\S]*?<\/**yle>/gi, " ").replace(/<**>]+>/g, " ")
  .replace(/**bsp;/g, " ").replace(/&amp;/g, "**).replace(/&#39;|&#x27;**, "'").replace(/&quot;/g, '"').re**ace(/**+/g, " ").trim();
const meta** (h, p) => { const m = h.match(ne**RegExp(`<me**[^>]+(?:property|name)=["']${p}["'][^>]*content=["']([^"']*)["']`, "i"***  || h***tch(new RegExp(`<meta[^>]+conten***"']([^"']*)["'][^>]*(?:property|**me)=["']${p}["']`, "i")); return **? m[1].replace(/&amp;/g, "&").tri**) : ""; };
const**um = s => (s == null ? null : Num**r(String**).replace(/[^\d.]/g, "")) || null**
const titleCase = s => s**eplace(/-/g, " ").replace(/**\w/g, c => c.toUpperCase());

exp**t function parseD**ail(html, url, id) {
  const text** str**(html);
  const seg = url.replace**RIGIN, "").split("/").filter(**olean);
  const title = (meta(htm** "og:title") || (html.**tch(/<title>([^<]*)<\/title>/i) |**** ""])[1]).split("|")[0].trim();
 **onst priceM = text**atch(/R\s?(\d{1,3}(?:**,]\d{3})+)(?!\s*(?:pm|p\/m|per mo**h))/i);
  **nst top = text.slice(0, 5000), fl**s** [];
  if (/Under Offer/i.test(to**) flags.**sh("under-offer");
  if (/No Tran**er Duty/i.test(top)) flags.push("**-transfer-du**");
  if (/\bSold\b/i.test(top.sl**e(0**600))) flags.push("sold");
  cons**listed = text.match(/Date Listed\**(\d{2})-(**{2})-(\d{2})/) || [];
  return { **, ref: (text.match(/Web Ref\.?\s***A-Z]{1,4}\d{3,})/i) ||**, null])[1], url, title,
    head**ne: (text.match(/Over**ew\s+(.{10,140}?)\s+**b Ref/i) || [, ""])**].trim(),
    suburb: titleCase(s**[4] || ""** type: (seg[5] || "").toLower**se(),
    price: priceM ? num(pri**M[1]) : null**poa: !priceM && /\bPOA\b|Price on**pplication/i**est(top),
    beds: num((text.mat**(/(\d+(?:**\d)?)\s+Bedrooms**b/i) || [])[1]), baths: num((text**atch(/(**+(?:\.\d)?)\s+Bathrooms?\**i) || [])[1]),
    garages: num((**xt.match(/(**+)\s+Garages?\b/i) || [])[1]), la****num((text.match(/Land size\s*([\d**.]+)\s*m/i) || [])[1]),
    floor**num((text.match(/Floor size\s*([\**,.]+)\s*m/i) || [])[1]), image: m**a(html, "og**mage"), flags,
    listed: listed**ength ? `20${listed[3]}-${listed[2]}-${listed[1]}` : null };**

async function pool(items, n, f** { const out = []; let i = 0;
  a**it Promise.all(Array.from({ lengt** n }, async () => { while (i < it**s.length) { const k = i++; out[k]** await fn(items[k]); await sleep(**0); } })); return out; }

async f**ction main() {
  const links = aw**t collectLinks();
  console.log(`**und ${links.size} for-sale listin** in Struisbaai / L'Agulhas / Suid**strand`);
  const rows = await po**([...links.entries()], CONCURRENC** async ([id, url]) =>**
    const html = await get(url);**f (!html) return null;
    try { **turn parseDetail(html, url, id); **catch (e) { console.warn("parse f**led", url, e.message); return nul** } });
  const listings = rows.fi**er(r => r && r.title && !r.fl**s.includes("sold") && TOWNS.test(**suburb));
  listings.sort((a, b) ** (b.list** || "").localeCompare(a.listed ||**") || (b.price || ** - (a.price || 0));
  if (listing**length < MIN_**) { console.error(`RESULT: only $**istings.length} listings – keepin**previous listings.json (see GET l**es above for the reason)`); proce**.exit(1); }
  await writeFile(**T, JSON.stringify({ updated**: new Date().toISOString(), sourc** BRANCH_URL, count: listings.leng**, listings }, null, 1));
  consol**log(`RESULT: wrote ${listings.len**h} listings`);
}
if (process.argv**] && fileURLToPath(import.meta.ur** === path.resolve(process.argv[1]** main().catch(e => { console.erro**e); process.exit(1); });
