// crm-sync.mjs  (v3 - only writes to columns that exist; plain-text ListingLink)
// Nightly step 2 of the Deaudette CRM:
//   1. Reads listings.json (written by the existing scraper - NOT modified here)
//   2. Adds / updates / retires rows in the SharePoint "Properties" list
//   3. Scores new or changed properties against active BuyerRequirements
//      and writes suggestions to the "Matches" list (status = New). Nothing is ever sent.
//
// Env vars (GitHub secrets): CRM_TENANT_ID, CRM_CLIENT_ID, CRM_CLIENT_SECRET
// Optional env: DRY_RUN=true (print only, write nothing), MATCH_ALL=true (match every active property)

import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

const GRAPH = 'https://graph.microsoft.com/v1.0';
export const MATCH_THRESHOLD = 70;
const MIN_LISTINGS_SANITY = 20;     // refuse to retire anything if the scrape looks broken
const MAX_RETIRE_FRACTION = 0.5;    // refuse if more than half of active rows would be retired
const MAX_FILE_AGE_HOURS = 48;

// ---------- pure helpers (unit tested) ----------

const TOWN_CHOICES = ['Struisbaai', 'Agulhas', 'Suiderstrand', 'Napier', 'Bredasdorp', 'Arniston'];
const TYPE_CHOICES = ['house', 'apartment', 'vacant-land', 'business', 'building', 'warehouse'];

export function cleanUrl(u) {
  return String(u || '').replace(/^\[+/, '').replace(/\]+$/, '').trim();
}

function townFromUrl(url) {
  const m = cleanUrl(url).match(/\/for-sale\/([^/]+)\//);
  if (!m) return null;
  const t = m[1].charAt(0).toUpperCase() + m[1].slice(1);
  return TOWN_CHOICES.includes(t) ? t : null;
}

function cleanHeadline(h) {
  return String(h || '')
    .replace(/^Features\s+(Location\s+)?(Finance\s+)?/i, '')
    .trim()
    .slice(0, 255);
}

export function mapListing(l, nowIso) {
  const flags = Array.isArray(l.flags) ? l.flags : [];
  const f = {
    Title: `${l.ref} ${l.title || ''}`.trim().slice(0, 255),
    ListingID: String(l.id),
    ListingRef: l.ref || '',
    PropStatus: flags.includes('under-offer') ? 'Under Offer' : 'For Sale',
    PropertyType: TYPE_CHOICES.includes(l.type) ? l.type : 'other',
    SubArea: l.suburb || '',
    Headline: cleanHeadline(l.headline),
    ImageURL: String(l.image || '').slice(0, 255),
    Flags: flags.join(', ').slice(0, 255),
    ListingLink: cleanUrl(l.url).slice(0, 255),
  };
  const town = townFromUrl(l.url) || (TOWN_CHOICES.includes(l.suburb) ? l.suburb : null);
  if (town) f.Suburb = town;
  if (!l.poa && typeof l.price === 'number') f.Price = l.price;
  for (const [src, dst] of [['beds', 'Bedrooms'], ['baths', 'Bathrooms'], ['garages', 'Garages'], ['land', 'LandSize'], ['floor', 'FloorSize']]) {
    if (typeof l[src] === 'number') f[dst] = l[src];
  }
  if (l.listed) f.ListedDate = `${l.listed}T12:00:00Z`; // midday UTC so the SA date never shifts
  f.LastSeen = nowIso;
  return f;
}

const COMPARE_KEYS = ['Title', 'PropStatus', 'PropertyType', 'Suburb', 'SubArea', 'Headline', 'ImageURL', 'Flags', 'ListingLink',
  'Price', 'Bedrooms', 'Bathrooms', 'Garages', 'LandSize', 'FloorSize'];

// Columns SharePoint refused during this run (learned automatically, see createRow)
const badFields = new Set();
let knownCols = null; // Set of column names that exist in the Properties list (null = unknown, allow all)

export function diffFields(existing, wanted) {
  const changed = {};
  for (const k of COMPARE_KEYS) {
    if (!(k in wanted) || badFields.has(k) || (knownCols && !knownCols.has(k))) continue;
    const a = existing[k], b = wanted[k];
    // SharePoint stores an empty string as "nothing", so treat '' and missing as the same
    const na = a === undefined || a === null ? '' : a;
    const nb = b === undefined || b === null ? '' : b;
    if (na !== nb) changed[k] = b;
  }
  return changed;
}

// Property row (SharePoint fields) vs buyer requirement (SharePoint fields) -> {score, reasons} or null
export function scoreMatch(req, prop) {
  if (!req.ActiveRequirement) return null;
  if (prop.PropStatus !== 'For Sale') return null;
  const price = prop.Price;
  if (typeof price !== 'number') return null;               // POA / unknown price: never auto-suggest
  const type = prop.PropertyType || 'other';
  const wantTypes = Array.isArray(req.PropertyTypes) ? req.PropertyTypes : [];
  const reasons = [];
  let score = 0;

  // type (15) - hard rule
  if (wantTypes.length === 0) {
    if (!['house', 'apartment'].includes(type)) return null; // no preference stated => assume a home
    score += 15; reasons.push(`type ${type}`);
  } else {
    if (!wantTypes.includes(type)) return null;
    score += 15; reasons.push(`type ${type}`);
  }

  // price (40) - hard rule: more than 10% over max is out
  const min = typeof req.MinPrice === 'number' && req.MinPrice > 0 ? req.MinPrice : null;
  const max = typeof req.MaxPrice === 'number' && req.MaxPrice > 0 ? req.MaxPrice : null;
  if (max && price > max * 1.10) return null;
  if (!min && !max) { score += 20; reasons.push('no budget set'); }
  else if (max && price > max) { score += 20; reasons.push('stretch (up to 10% over budget)'); }
  else if (min && price < min) {
    if (price >= min * 0.8) { score += 30; reasons.push('slightly under budget'); } else return null;
  } else { score += 40; reasons.push('within budget'); }

  // area (25)
  const areas = Array.isArray(req.Areas) ? req.Areas : [];
  if (areas.length === 0) { score += 15; reasons.push('any area'); }
  else if (areas.includes(prop.Suburb) || areas.includes(prop.SubArea)) { score += 25; reasons.push(`area ${prop.SubArea || prop.Suburb}`); }
  else return null; // wrong area

  // bedrooms (20)
  const minBeds = typeof req.MinBedrooms === 'number' && req.MinBedrooms > 0 ? req.MinBedrooms : null;
  if (['vacant-land', 'business', 'building', 'warehouse'].includes(type)) { score += 20; reasons.push('no bedroom rule for this type'); }
  else if (!minBeds) { score += 10; reasons.push('no bedroom minimum'); }
  else if (typeof prop.Bedrooms === 'number' && prop.Bedrooms >= minBeds) { score += 20; reasons.push(`${prop.Bedrooms} beds (needs ${minBeds}+)`); }
  else if (typeof prop.Bedrooms === 'number' && prop.Bedrooms === minBeds - 1) { score += 8; reasons.push(`one bedroom short (${prop.Bedrooms})`); }
  else return null;

  return { score, reasons: reasons.join('; ') };
}

// ---------- resilient writes ----------
// If SharePoint rejects a row (400), find out WHICH column it dislikes, say so in the log,
// skip that column for the rest of the run, and still save the row. One bad column can
// never block the whole sync.

let diagnosed = false;

function prepare(fields) {
  const out = {};
  for (const [k, v] of Object.entries(fields)) {
    if (badFields.has(k)) continue;
    if (knownCols && !knownCols.has(k)) continue;
    out[k] = v;
  }
  return out;
}

async function createRow(graph, siteId, listId, fields, log) {
  const body = prepare(fields);
  try {
    return await graph('POST', `/sites/${siteId}/lists/${listId}/items`, { fields: body });
  } catch (e) {
    if (!String(e.message).includes('-> 400') || diagnosed) throw e;
    diagnosed = true;
    log('  SharePoint rejected a row (400). Testing each column to find the one it dislikes...');
    const base = { Title: body.Title, ListingID: body.ListingID };
    const res = await graph('POST', `/sites/${siteId}/lists/${listId}/items`, { fields: base });
    for (const [k, v] of Object.entries(body)) {
      if (k in base) continue;
      const path = `/sites/${siteId}/lists/${listId}/items/${res.id}/fields`;
      try { await graph('PATCH', path, { [k]: v }); continue; } catch { /* try fallback below */ }
      badFields.add(k);
      log(`  PROBLEM COLUMN: "${k}" was rejected (value ${JSON.stringify(v).slice(0, 80)}). Skipping it for this run.`);
    }
    return res;
  }
}

async function safePatch(graph, path, fields, log) {
  try { return await graph('PATCH', path, fields); } catch (e) {
    if (!String(e.message).includes('-> 400')) throw e;
    for (const [k, v] of Object.entries(fields)) {
      try { await graph('PATCH', path, { [k]: v }); }
      catch { badFields.add(k); log(`  PROBLEM COLUMN on update: "${k}" rejected. Skipping it for this run.`); }
    }
  }
}

// ---------- Graph plumbing ----------

async function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

async function getToken(env) {
  const body = new URLSearchParams({
    client_id: env.CRM_CLIENT_ID, client_secret: env.CRM_CLIENT_SECRET,
    scope: 'https://graph.microsoft.com/.default', grant_type: 'client_credentials',
  });
  const r = await fetch(`https://login.microsoftonline.com/${env.CRM_TENANT_ID}/oauth2/v2.0/token`, { method: 'POST', body });
  if (!r.ok) throw new Error(`Token request failed: ${r.status} ${await r.text()}`);
  return (await r.json()).access_token;
}

function makeGraph(token) {
  return async function graph(method, url, body, attempt = 1) {
    const r = await fetch(url.startsWith('http') ? url : GRAPH + url, {
      method,
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    });
    if ((r.status === 429 || r.status >= 500) && attempt <= 4) {
      const wait = Number(r.headers.get('retry-after')) * 1000 || 1000 * attempt * attempt;
      await sleep(wait);
      return graph(method, url, body, attempt + 1);
    }
    if (!r.ok) throw new Error(`${method} ${url} -> ${r.status} ${await r.text()}`);
    return r.status === 204 ? null : r.json();
  };
}

async function readAll(graph, siteId, listId) {
  let url = `/sites/${siteId}/lists/${listId}/items?$expand=fields&$top=200`;
  const out = [];
  while (url) {
    const page = await graph('GET', url);
    out.push(...page.value);
    url = page['@odata.nextLink'] || null;
  }
  return out;
}

// ---------- main ----------

export async function run({ env = process.env, config, listings, graph, log = console.log, now = new Date() }) {
  const dry = String(env.DRY_RUN).toLowerCase() === 'true';
  const matchAll = String(env.MATCH_ALL).toLowerCase() === 'true';
  const { siteId, lists } = config;
  const nowIso = now.toISOString();
  badFields.clear(); knownCols = null; diagnosed = false;

  if (!Array.isArray(listings.listings) || listings.listings.length < MIN_LISTINGS_SANITY)
    throw new Error(`listings.json has only ${listings.listings?.length ?? 0} listings - refusing to sync (scraper problem?)`);
  const ageH = (now - new Date(listings.updatedAt)) / 36e5;
  if (!(ageH < MAX_FILE_AGE_HOURS)) throw new Error(`listings.json is ${ageH.toFixed(1)}h old - refusing to sync stale data`);

  try {
    const cols = await graph('GET', `/sites/${siteId}/lists/${lists.properties}/columns?$top=200`);
    knownCols = new Set(cols.value.map((c) => c.name));
    const wantedCols = Object.keys(mapListing(listings.listings[0], nowIso));
    const missing = wantedCols.filter((k) => !knownCols.has(k));
    if (missing.length) log(`NOTE: these columns do not exist in the Properties list, so they are skipped: ${missing.join(', ')}`);
  } catch (e) { knownCols = null; log(`NOTE: could not read the list's columns (${e.message.slice(0, 60)}); writing all fields.`); }

  const rows = await readAll(graph, siteId, lists.properties);
  const byListingId = new Map();
  for (const r of rows) if (r.fields.ListingID) byListingId.set(String(r.fields.ListingID), r);

  const seen = new Set();
  const created = [], updated = [], retired = [];
  const changedIds = new Set();

  for (const l of listings.listings) {
    const wanted = mapListing(l, nowIso);
    seen.add(wanted.ListingID);
    const ex = byListingId.get(wanted.ListingID);
    if (!ex) {
      created.push(wanted.ListingRef);
      if (!dry) {
        const res = await createRow(graph, siteId, lists.properties, wanted, log);
        changedIds.add(String(res.id));
        byListingId.set(wanted.ListingID, { id: res.id, fields: { ...wanted } });
      }
    } else {
      const delta = diffFields(ex.fields, wanted);
      if (Object.keys(delta).length) {
        delta.LastSeen = nowIso;
        updated.push(`${wanted.ListingRef} (${Object.keys(delta).filter((k) => k !== 'LastSeen').join(', ')})`);
        if (!dry) {
          await safePatch(graph, `/sites/${siteId}/lists/${lists.properties}/items/${ex.id}/fields`, prepare(delta), log);
          ex.fields = { ...ex.fields, ...delta };
        }
        changedIds.add(String(ex.id));
      }
    }
  }

  const active = rows.filter((r) => ['For Sale', 'Under Offer'].includes(r.fields.PropStatus));
  const toRetire = active.filter((r) => r.fields.ListingID && !seen.has(String(r.fields.ListingID)));
  if (toRetire.length > Math.max(3, active.length * MAX_RETIRE_FRACTION))
    throw new Error(`Would retire ${toRetire.length} of ${active.length} active properties - refusing (scraper problem?)`);
  for (const r of toRetire) {
    retired.push(r.fields.ListingRef || r.fields.Title);
    if (!dry) await graph('PATCH', `/sites/${siteId}/lists/${lists.properties}/items/${r.id}/fields`, { PropStatus: 'Withdrawn' });
  }

  log(`Properties: ${created.length} new, ${updated.length} changed, ${retired.length} off market, ${listings.listings.length} in file${dry ? ' (DRY RUN)' : ''}`);
  if (badFields.size) log(`Skipped columns this run: ${[...badFields].join(', ')} (see PROBLEM COLUMN above)`);
  created.forEach((x) => log(`  + ${x}`)); updated.forEach((x) => log(`  ~ ${x}`)); retired.forEach((x) => log(`  - ${x}`));

  // ---- matching ----
  const reqRows = await readAll(graph, siteId, lists.buyerRequirements);
  const activeReqs = reqRows.filter((r) => r.fields.ActiveRequirement);
  const matchRows = await readAll(graph, siteId, lists.matches);
  const existingKeys = new Set(matchRows.map((m) => `${m.fields.BuyerLookupId}:${m.fields.PropertyLookupId}`));

  let contactNames = new Map();
  if (activeReqs.length) {
    const contacts = await readAll(graph, siteId, lists.contacts);
    contactNames = new Map(contacts.map((c) => [String(c.id), c.fields.Title || `Contact ${c.id}`]));
  }

  const propsToMatch = [...byListingId.values()].filter((p) => matchAll || changedIds.has(String(p.id)));
  let newMatches = 0;
  for (const req of activeReqs) {
    const contactId = req.fields.ContactLookupId;
    if (!contactId) continue;
    for (const p of propsToMatch) {
      const m = scoreMatch(req.fields, p.fields);
      if (!m || m.score < MATCH_THRESHOLD) continue;
      const key = `${contactId}:${p.id}`;
      if (existingKeys.has(key)) continue;
      existingKeys.add(key);
      newMatches++;
      const title = `${contactNames.get(String(contactId)) || 'Buyer'} - ${p.fields.ListingRef || p.fields.Title}`;
      log(`  match ${m.score}: ${title} (${m.reasons})`);
      if (!dry) {
        await graph('POST', `/sites/${siteId}/lists/${lists.matches}/items`, {
          fields: {
            Title: title.slice(0, 255), Score: m.score, MatchedOn: nowIso, Reasons: m.reasons,
            MatchStatus: 'New', BuyerLookupId: Number(contactId), PropertyLookupId: Number(p.id),
          },
        });
      }
    }
  }
  log(`Matches: ${newMatches} new suggestion(s) from ${activeReqs.length} active requirement(s) x ${propsToMatch.length} property(ies)${dry ? ' (DRY RUN)' : ''}`);
  return { created, updated, retired, newMatches, badFields: [...badFields] };
}

async function main() {
  const env = process.env;
  for (const k of ['CRM_TENANT_ID', 'CRM_CLIENT_ID', 'CRM_CLIENT_SECRET']) if (!env[k]) throw new Error(`Missing secret ${k}`);
  const config = JSON.parse(await readFile(new URL('../../crm.config.json', import.meta.url), 'utf8'));
  const listings = JSON.parse(await readFile(new URL('../../listings.json', import.meta.url), 'utf8'));
  const graph = makeGraph(await getToken(env));
  await run({ env, config, listings, graph });
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  main().catch((e) => { console.error('CRM sync failed:', e.message); process.exit(1); });
}
