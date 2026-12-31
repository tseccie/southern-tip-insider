// crm-lead.mjs — sign-ups, "find me a property" requests and unsubscribes for harcourts-deaudette.com
//
// GET /.netlify/functions/crm-lead -> towns + property types currently for sale (for the form)
// POST /.netlify/functions/crm-lead {action} -> "subscribe" | "find" | "unsubscribe"
//
// Saves to the CRM in SharePoint (Harcourts Cape Agulhas One) with the existing app registration
// deaudette-crm-sync (Sites.Selected, write access to that one site only).
// "find" matches the request against listings.json straight away and shows the matches to the buyer.
// Those matches are saved to Matches as "Shown on website" with today's date, so they count as
// already sent: the automatic e-mail flow only e-mails NEW matches and never repeats a property.
//
// v2: website matches saved as "Shown on website" + SentDate; never saves the same property twice
// for the same buyer.
// v2.1: fills the Property link in Matches (uses ListingRef, e.g. RL74420) and checks duplicates
// per contact by listing ref, so a buyer never gets the same property twice.
//
// Netlify environment variables needed: CRM_TENANT_ID, CRM_CLIENT_ID, CRM_CLIENT_SECRET

const SITE = "https://harcourts-deaudette.com";
const SITE_ID =
  process.env.CRM_SITE_ID ||
  "southernedgecollective.sharepoint.com,655cabc1-5896-43f4-8032-55aaa500e3d4,ce846677-12c0-41b9-92f5-f31b4bc6ea4d";
const LISTINGS_URL = process.env.LISTINGS_URL || `${SITE}/listings.json`;
const GRAPH = "https://graph.microsoft.com/v1.0";
const MATCH_THRESHOLD = 70; // same as the nightly CRM sync
const SHOW_MATCHES = 6; // shown to the buyer on screen
const SAVE_MATCHES = 10; // written to the Matches list
const CONSENT_VERSION = "2026-12-v1";
// Status written for matches the buyer has already seen on the website (first one that exists in the list).
// Never "New": "New" is what triggers the automatic e-mail.
const SHOWN_STATUSES = ["Shown on website", "Sent"];
// Statuses that mean "this buyer already has this property" (used to avoid duplicates).
const DONE_STATUSES = ["shownonwebsite", "sent", "new"];

const CONSENT = {
  subscribe:
    "I agree that Deaudette Louw (Harcourts Cape Agulhas) may process my details and send me the updates I ticked by email and/or WhatsApp. I can unsubscribe at any time.",
  find:
    "I agree that Deaudette Louw (Harcourts Cape Agulhas) may process my details to help me find a property and contact me about properties that match my requirements. I can withdraw consent at any time.",
  news:
    "I also want news about the area, new listings and the Southern Tip Insider Awards by email and/or WhatsApp. I can unsubscribe at any time.",
};
const INTERESTS = { news: "Area news & events", listings: "New listings", awards: "Southern Tip Insider Awards" };

// ---------------------------------------------------------------- small helpers
const json = (status, obj) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
const norm = (s) => String(s == null ? "" : s).toLowerCase().replace(/[^a-z0-9]/g, "");
const clean = (s, max = 120) => String(s == null ? "" : s).replace(/\s+/g, " ").trim().slice(0, max);
const EMAIL_RE = /^[^\s@<>()]{1,64}@[^\s@<>()]{1,180}\.[a-z]{2,}$/i;

function phoneKey(p) {
  let d = String(p || "").replace(/\D/g, "");
  if (d.startsWith("0")) d = "27" + d.slice(1);
  return d.length >= 9 ? d.slice(-9) : "";
}
const prettyPhone = (p) => String(p || "").replace(/[^\d+ ]/g, "").trim().slice(0, 20);
const titleCase = (s) => s.replace(/\b[a-z]/g, (c) => c.toUpperCase());
function townName(slug) {
  const s = String(slug || "").toLowerCase();
  if (s === "agulhas" || s === "l-agulhas" || s === "lagulhas") return "L'Agulhas";
  return titleCase(s.replace(/-/g, " "));
}
const typeName = (t) => titleCase(String(t || "other").replace(/-/g, " "));
const money = (n) => "R" + Math.round(n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ");
// Listing ref from text such as "RL74420", "RL74420 – Nick" or "RL74420 3 Bedroom House…"
const refOf = (s) => {
  const m = String(s || "").toUpperCase().trim().match(/^[A-Z]{1,5}\d{3,}/);
  return m ? m[0] : "";
};

// ---------------------------------------------------------------- listings + matching
let listingsCache = { at: 0, data: null };

async function getListings() {
  if (listingsCache.data && Date.now() - listingsCache.at < 5 * 60 * 1000) return listingsCache.data;
  const res = await fetch(LISTINGS_URL, { headers: { Accept: "application/json" }, signal: AbortSignal.timeout(5000) });
  if (!res.ok) throw new Error(`listings.json ${res.status}`);
  const raw = await res.json();
  const arr = Array.isArray(raw) ? raw : raw.listings || [];
  const data = arr
    .filter((l) => l && l.ref)
    .filter((l) => !(l.flags || []).some((f) => /sold|under.?offer|withdrawn/i.test(f)))
    .map((l) => {
      const m = String(l.url || "").match(/\/for-sale\/([^/]+)\//i);
      return { ...l, town: townName(m ? m[1] : l.suburb) };
    });
  listingsCache = { at: Date.now(), data };
  return data;
}

const listingLink = (ref) => `${SITE}/homes/property/${String(ref).toLowerCase()}/`;

// Same rules as the nightly sync: budget 40, area 25, bedrooms 20, type 15 (threshold 70).
// Hard rules: area, type and a price more than 10% over budget. Bathrooms short cost points.
function scoreListing(l, req) {
  if (req.towns.length && !req.towns.includes(l.town)) return null;
  if (req.types.length && !req.types.includes(l.type)) return null;
  const price = l.poa ? null : Number(l.price) || null;
  if (price && req.maxPrice && price > req.maxPrice * 1.1) return null;

  let score = 0;
  const reasons = [];
  if (!price) {
    score += 20;
    reasons.push("price on application");
  } else if (req.maxPrice && price > req.maxPrice) {
    score += 20;
    reasons.push("up to 10% over budget");
  } else if (req.minPrice && price < req.minPrice) {
    score += 30;
    reasons.push("below budget range");
  } else {
    score += 40;
    reasons.push("within budget");
  }
  score += 25;
  reasons.push(req.towns.length ? `in ${l.town}` : "any area");
  score += 15;
  if (req.types.length) reasons.push(typeName(l.type).toLowerCase());

  const land = /land|plot|stand|erf/i.test(l.type || "");
  if (!req.minBeds || land) score += 20;
  else if (l.beds == null) score += 0;
  else if (l.beds >= req.minBeds) {
    score += 20;
    reasons.push(`${l.beds} bed`);
  } else if (l.beds === req.minBeds - 1) {
    score += 10;
    reasons.push("1 bedroom short");
  }
  if (req.minBaths && !land) {
    if (l.baths == null || l.baths < req.minBaths) {
      score -= l.baths != null && l.baths >= req.minBaths - 1 ? 10 : 25;
      reasons.push("fewer bathrooms");
    }
  }
  return { score: Math.max(0, Math.min(100, score)), reasons };
}

function findMatches(listings, req) {
  return listings
    .map((l) => ({ l, s: scoreListing(l, req) }))
    .filter((x) => x.s && x.s.score >= MATCH_THRESHOLD)
    .sort((a, b) => b.s.score - a.s.score || (a.l.price || 9e12) - (b.l.price || 9e12))
    .map(({ l, s }) => ({
      ref: String(l.ref).toUpperCase(),
      title: l.title || "",
      town: l.town,
      suburb: l.suburb || l.town,
      type: typeName(l.type),
      price: l.poa ? "Price on application" : l.price ? money(l.price) : "",
      beds: l.beds,
      baths: l.baths,
      image: l.image || "",
      link: listingLink(l.ref),
      score: s.score,
      reasons: s.reasons.join(", "),
    }));
}

// ---------------------------------------------------------------- Microsoft Graph (SharePoint)
let tokenCache = { token: null, exp: 0 };
const listCache = { lists: null, columns: {} };

async function token() {
  if (tokenCache.token && Date.now() < tokenCache.exp - 60000) return tokenCache.token;
  const { CRM_TENANT_ID: t, CRM_CLIENT_ID: c, CRM_CLIENT_SECRET: s } = process.env;
  if (!t || !c || !s) throw new Error("Missing Netlify environment variable CRM_TENANT_ID / CRM_CLIENT_ID / CRM_CLIENT_SECRET");
  const res = await fetch(`https://login.microsoftonline.com/${t}/oauth2/v2.0/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ client_id: c, client_secret: s, grant_type: "client_credentials", scope: "https://graph.microsoft.com/.default" }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok || !body.access_token) throw new Error(`Token request failed ${res.status} ${body.error || ""}`);
  tokenCache = { token: body.access_token, exp: Date.now() + (body.expires_in || 3600) * 1000 };
  return tokenCache.token;
}

async function graph(method, path, body) {
  const url = path.startsWith("http") ? path : GRAPH + path;
  const res = await fetch(url, {
    method,
    headers: {
      Authorization: `Bearer ${await token()}`,
      "Content-Type": "application/json",
      Prefer: "HonorNonIndexedQueriesWarningMayFailRandomly",
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  if (!res.ok) {
    const err = new Error(`${method} ${path.split("?")[0]} -> ${res.status} ${text.slice(0, 300)}`);
    err.status = res.status;
    throw err;
  }
  return text ? JSON.parse(text) : {};
}

const site = `/sites/${SITE_ID}`;

async function lists() {
  if (!listCache.lists) {
    const r = await graph("GET", `${site}/lists?$select=id,displayName,name&$top=200`);
    listCache.lists = r.value || [];
  }
  return listCache.lists;
}
async function findList(...names) {
  const all = await lists();
  for (const n of names.map(norm)) {
    const hit = all.find((l) => norm(l.displayName) === n || norm(l.name) === n);
    if (hit) return hit;
  }
  return null;
}
async function columns(listId) {
  if (!listCache.columns[listId]) {
    const r = await graph("GET", `${site}/lists/${listId}/columns`);
    listCache.columns[listId] = (r.value || []).filter((c) => !c.readOnly && !c.hidden);
  }
  return listCache.columns[listId];
}
function col(cols, ...cands) {
  for (const c of cands.map(norm)) {
    const hit = cols.find((x) => norm(x.displayName) === c || norm(x.name) === c);
    if (hit) return hit;
  }
  return null;
}
const lookupTo = (cols, listId) =>
  cols.find((c) => c.lookup && String(c.lookup.listId || "").toLowerCase() === String(listId).toLowerCase()) || null;

async function allItems(listId) {
  const out = [];
  let next = `${site}/lists/${listId}/items?$expand=fields&$top=500`;
  for (let i = 0; next && i < 20; i++) {
    const r = await graph("GET", next);
    out.push(...(r.value || []));
    next = r["@odata.nextLink"] || null;
  }
  return out;
}

// The ways a value can be written to a column (first one tried first).
function variants(c, value) {
  if (!c || value == null || value === "" || (Array.isArray(value) && !value.length)) return [];
  const n = c.name;
  if (c.lookup) return [{ [`${n}LookupId`]: Number(value) }, { [`${n}LookupId`]: String(value) }];
  if (c.boolean) return [{ [n]: !!value }];
  if (c.number || c.currency) return Number.isFinite(Number(value)) ? [{ [n]: Number(value) }] : [];
  if (c.dateTime) return [{ [n]: new Date(value).toISOString() }];
  if (c.choice) {
    const choices = c.choice.choices || [];
    const want = (Array.isArray(value) ? value : [value]).map(String);
    const mapped = [
      ...new Set(
        want
          .map(
            (w) =>
              choices.find((ch) => norm(ch) === norm(w)) ||
              choices.find((ch) => norm(ch) && norm(w) && (norm(ch).includes(norm(w)) || norm(w).includes(norm(ch)))) ||
              (c.choice.allowTextEntry ? w : null)
          )
          .filter(Boolean)
      ),
    ];
    if (!mapped.length) return [];
    // lists of values (areas, property types) try a multi-choice write first; single values a plain one
    const multi = { [`${n}@odata.type`]: "Collection(Edm.String)", [n]: mapped };
    return Array.isArray(value) ? [multi, { [n]: mapped[0] }] : [{ [n]: mapped[0] }, multi];
  }
  const max = c.text && c.text.allowMultipleLines ? 4000 : 255;
  return [{ [n]: (Array.isArray(value) ? value.join(", ") : String(value)).slice(0, max) }];
}

// Creates (or updates) an item. If SharePoint rejects the full set, it saves the title first and
// then each field on its own, so one awkward column never loses the whole record.
async function saveItem(listId, title, fieldList, itemId = null) {
  const parts = fieldList.map(([c, v]) => variants(c, v)).filter((v) => v.length);
  const all = Object.assign(title != null ? { Title: String(title).slice(0, 255) } : {}, ...parts.map((v) => v[0]));
  try {
    if (itemId) {
      if (Object.keys(all).length) await graph("PATCH", `${site}/lists/${listId}/items/${itemId}/fields`, all);
      return { id: itemId, skipped: [] };
    }
    const r = await graph("POST", `${site}/lists/${listId}/items`, { fields: all });
    return { id: r.id, skipped: [] };
  } catch (e) {
    if (e.status !== 400) throw e;
  }
  let id = itemId;
  if (!id) {
    const r = await graph("POST", `${site}/lists/${listId}/items`, { fields: { Title: String(title || "Web form").slice(0, 255) } });
    id = r.id;
  }
  const skipped = [];
  for (const vs of parts) {
    let ok = false;
    for (const v of vs) {
      try {
        await graph("PATCH", `${site}/lists/${listId}/items/${id}/fields`, v);
        ok = true;
        break;
      } catch (e) {
        if (e.status !== 400) throw e;
      }
    }
    if (!ok) skipped.push(Object.keys(vs[0]).find((k) => !k.includes("@")));
  }
  if (skipped.length) console.log(`NOTE: list ${listId} rejected column(s): ${skipped.join(", ")}`);
  return { id, skipped };
}

// ---------------------------------------------------------------- CRM writes
async function crmLists() {
  const [leads, buyer, matches, props, subs] = await Promise.all([
    findList("Leads Contacts", "Leads & Contacts", "LeadsContacts", "Leads and Contacts", "Leads"),
    findList("BuyerRequirements", "Buyer Requirements"),
    findList("Matches"),
    findList("Properties"),
    findList("Subscribers", "Newsletter Subscribers"),
  ]);
  return { leads, buyer, matches, props, subs };
}

const sameContact = (f, cE, cM, email, pk) =>
  (email && cE && String(f[cE.name] || "").toLowerCase().trim() === email) || (pk && cM && phoneKey(f[cM.name]) === pk);

// Finds the contact by e-mail or mobile, or creates it. Returns the item id.
async function upsertContact(L, p, sourceText, typeWanted) {
  if (!L.leads) throw new Error("Leads Contacts list not found");
  const [cols, items] = await Promise.all([columns(L.leads.id), allItems(L.leads.id)]);
  const cEmail = col(cols, "Email", "EmailAddress", "E-mail", "Email Address");
  const cMobile = col(cols, "Mobile", "MobileNumber", "Mobile Number", "Cell", "Cellphone", "WhatsApp", "Phone", "PhoneNumber");
  const existing = items.find((it) => sameContact(it.fields || {}, cEmail, cMobile, p.email, phoneKey(p.mobile)));
  const fields = [
    [cEmail, p.email],
    [cMobile, p.mobile],
    [col(cols, "FirstName", "First Name"), p.firstName],
    [col(cols, "Surname", "LastName", "Last Name"), p.lastName],
    [col(cols, "Source", "LeadSource", "Lead Source"), sourceText],
    [col(cols, "POPIAConsent", "POPIA Consent", "MarketingConsent", "Consent"), true],
    [col(cols, "ConsentDate", "Consent Date", "POPIAConsentDate"), new Date().toISOString()],
  ];
  if (existing) {
    // fill gaps only — never overwrite what Deaudette captured
    const f = existing.fields || {};
    const gaps = fields.filter(([c]) => c && (f[c.name] == null || f[c.name] === ""));
    // a returning buyer who fills in the form again has opted in again
    const cDnc = col(cols, "DoNotContact", "Do Not Contact", "Unsubscribed", "OptOut", "Opt Out");
    if (cDnc && f[cDnc.name] === true) gaps.push([cDnc, false]);
    if (gaps.length) await saveItem(L.leads.id, null, gaps, existing.id);
    return existing.id;
  }
  fields.push([col(cols, "ContactType", "Contact Type", "Type", "LeadType", "Lead Type", "Category"), typeWanted]);
  fields.push([col(cols, "Status", "LeadStatus", "Lead Status"), "New"]);
  const r = await saveItem(L.leads.id, `${p.firstName} ${p.lastName}`.trim(), fields);
  return r.id;
}

async function saveSubscriber(L, p, interests, channel, consentText, source) {
  const interestText = interests.map((k) => INTERESTS[k]).filter(Boolean);
  if (!L.subs) {
    await upsertContact(L, p, `${source} – updates: ${interestText.join(", ")}`, "Subscriber");
    return { where: "Leads Contacts" };
  }
  const [cols, items] = await Promise.all([columns(L.subs.id), allItems(L.subs.id)]);
  const cEmail = col(cols, "Email", "EmailAddress");
  const cMobile = col(cols, "Mobile", "MobileNumber", "WhatsApp", "Phone");
  const existing = items.find((it) => sameContact(it.fields || {}, cEmail, cMobile, p.email, phoneKey(p.mobile)));
  const fields = [
    [cEmail, p.email],
    [cMobile, p.mobile],
    [col(cols, "Interests"), interestText],
    [col(cols, "Channel", "PreferredChannel", "Preferred Channel"), channel],
    [col(cols, "Consent", "ConsentText", "POPIAConsent"), `${consentText} [${CONSENT_VERSION}]`],
    [col(cols, "ConsentDate", "Consent Date"), new Date().toISOString()],
    [col(cols, "Source"), source],
    [col(cols, "Unsubscribed"), false],
  ];
  await saveItem(L.subs.id, `${p.firstName} ${p.lastName}`.trim(), fields, existing ? existing.id : null);
  return { where: "Subscribers" };
}

async function saveRequirement(L, contactId, req, p) {
  if (!L.buyer) throw new Error("BuyerRequirements list not found");
  const cols = await columns(L.buyer.id);
  const cContact = (L.leads && lookupTo(cols, L.leads.id)) || col(cols, "Contact");
  const notes = [
    `Website "Find my property" request ${new Date().toISOString().slice(0, 10)}.`,
    req.timeline ? `Timeline: ${req.timeline}.` : "",
    p.notes ? `Buyer's notes: ${p.notes}` : "",
    `Consent: ${CONSENT.find} [${CONSENT_VERSION}]`,
  ]
    .filter(Boolean)
    .join("\n");
  const r = await saveItem(L.buyer.id, `Web: ${p.firstName} ${p.lastName}`.trim(), [
    [cContact, contactId],
    [col(cols, "MinPrice", "Min Price"), req.minPrice || null],
    [col(cols, "MaxPrice", "Max Price"), req.maxPrice || null],
    [col(cols, "MinBedrooms", "Min Bedrooms"), req.minBeds || null],
    [col(cols, "MinBathrooms", "Min Bathrooms"), req.minBaths || null],
    [col(cols, "Areas", "Area", "Suburbs"), req.towns],
    [col(cols, "PropertyTypes", "Property Types", "PropertyType"), req.types],
    [col(cols, "ActiveRequirement", "Active Requirement", "Active"), true],
    [col(cols, "AlertsOptIn", "Alerts Opt In", "Alerts"), true],
    [col(cols, "Timeline", "Timeframe"), req.timeline],
    [col(cols, "Source"), "Website – Find my property"],
    [col(cols, "Notes", "Comments"), notes],
  ]);
  return r.id;
}

// Saves the matches the buyer saw on screen as "Shown on website" with today's date.
// Skips any property this CONTACT already has in Matches (checked by listing ref, e.g. RL74420),
// so the same property is never listed twice for the same person — even across several requests.
async function saveMatches(L, contactId, requirementId, matches, p) {
  if (!L.matches || !matches.length) return 0;
  const [cols, propCols, existingMatches] = await Promise.all([
    columns(L.matches.id),
    L.props ? columns(L.props.id) : [],
    allItems(L.matches.id),
  ]);
  const cProp = L.props ? lookupTo(cols, L.props.id) : null;
  const cContact = L.leads ? lookupTo(cols, L.leads.id) : null;
  const cReq = L.buyer ? lookupTo(cols, L.buyer.id) : null;
  const cStatus = col(cols, "MatchStatus", "Match Status", "Status");

  // Properties list: listing ref (ListingRef column, else start of Title) -> item id, and back
  const propIds = {};
  const refById = {};
  if (L.props) {
    const cRef = col(propCols, "ListingRef", "Listing Ref", "WebRef", "Web Ref", "Ref");
    for (const it of await allItems(L.props.id)) {
      const f = it.fields || {};
      const ref = refOf(cRef && f[cRef.name]) || refOf(f.Title);
      if (ref) {
        propIds[ref] = it.id;
        refById[String(it.id)] = ref;
      }
    }
  }

  // Refs this contact already has, whatever the status (Shown, Sent, New, Not interested, Viewing booked).
  // Taken from the Property link, or from the match title "RL74420 – Name".
  const already = new Set();
  for (const it of existingMatches) {
    const f = it.fields || {};
    if (!cContact || String(f[`${cContact.name}LookupId`]) !== String(contactId)) continue;
    const ref = (cProp && refById[String(f[`${cProp.name}LookupId`])]) || refOf(f.Title);
    if (ref) already.add(ref);
  }

  const choices = (cStatus && cStatus.choice && cStatus.choice.choices) || [];
  const shownStatus = SHOWN_STATUSES.find((s) => choices.some((c) => norm(c) === norm(s)));
  if (cStatus && !shownStatus) {
    // Without a non-"New" status the e-mail flow would send these again — don't risk it.
    console.log('NOTE: Matches Status has no "Shown on website" or "Sent" choice - website matches not saved');
    return 0;
  }
  const now = new Date().toISOString();
  const seen = new Set(already);
  const todo = [];
  for (const m of matches) {
    if (seen.has(m.ref)) continue;
    seen.add(m.ref);
    todo.push(m);
    if (todo.length >= SAVE_MATCHES) break;
  }
  if (matches.length && !todo.length) console.log(`matches: all already on file for contact ${contactId}`);
  const results = await Promise.allSettled(
    todo.map((m) =>
      saveItem(L.matches.id, `${m.ref} – ${p.firstName} ${p.lastName}`.trim(), [
        [cProp, propIds[m.ref]],
        [cContact, contactId],
        [cReq, requirementId],
        [col(cols, "Score", "MatchScore"), m.score],
        [col(cols, "Reasons", "Reason", "MatchReasons"), `${m.reasons} (website request)`],
        [cStatus, shownStatus],
        [col(cols, "SentDate", "Sent Date", "DateSent"), now],
        [col(cols, "SentVia", "Sent Via", "Channel"), "Website"],
        [col(cols, "Source"), "Website"],
      ])
    )
  );
  results.forEach((r) => r.status === "rejected" && console.log("match not saved:", r.reason && r.reason.message));
  const noProp = todo.filter((m) => cProp && !propIds[m.ref]).map((m) => m.ref);
  if (noProp.length) console.log(`NOTE: not in Properties list yet (Property link left empty): ${noProp.join(", ")}`);
  return results.filter((r) => r.status === "fulfilled").length;
}

async function unsubscribe(L, email, mobile) {
  const pk = phoneKey(mobile);
  let count = 0;
  const now = new Date().toISOString();
  if (L.subs) {
    const [cols, items] = await Promise.all([columns(L.subs.id), allItems(L.subs.id)]);
    const cE = col(cols, "Email", "EmailAddress");
    const cM = col(cols, "Mobile", "MobileNumber", "WhatsApp", "Phone");
    for (const it of items) {
      if (!sameContact(it.fields || {}, cE, cM, email, pk)) continue;
      await saveItem(L.subs.id, null, [[col(cols, "Unsubscribed"), true], [col(cols, "UnsubscribedDate", "Unsubscribed Date"), now]], it.id);
      count++;
    }
  }
  if (L.leads) {
    const [lc, leads] = await Promise.all([columns(L.leads.id), allItems(L.leads.id)]);
    const cE = col(lc, "Email", "EmailAddress", "E-mail", "Email Address");
    const cM = col(lc, "Mobile", "MobileNumber", "Mobile Number", "Cell", "Cellphone", "WhatsApp", "Phone", "PhoneNumber");
    const ids = leads.filter((it) => sameContact(it.fields || {}, cE, cM, email, pk)).map((it) => String(it.id));
    const cDnc = col(lc, "DoNotContact", "Do Not Contact", "Unsubscribed", "OptOut", "Opt Out");
    for (const id of ids) if (cDnc) await saveItem(L.leads.id, null, [[cDnc, true]], id);
    if (ids.length && L.buyer) {
      const [bc, reqs] = await Promise.all([columns(L.buyer.id), allItems(L.buyer.id)]);
      const cContact = lookupTo(bc, L.leads.id);
      const cAlerts = col(bc, "AlertsOptIn", "Alerts Opt In", "Alerts");
      for (const it of reqs) {
        if (cContact && cAlerts && ids.includes(String((it.fields || {})[`${cContact.name}LookupId`]))) {
          await saveItem(L.buyer.id, null, [[cAlerts, false]], it.id);
          count++;
        }
      }
    }
    count += ids.length;
  }
  return count;
}

// ---------------------------------------------------------------- input checks
function person(b) {
  const p = {
    firstName: clean(b.firstName, 60),
    lastName: clean(b.lastName, 60),
    email: clean(b.email, 120).toLowerCase(),
    mobile: prettyPhone(b.mobile),
    notes: clean(b.notes, 1000),
  };
  if (!p.firstName) return { error: "Please enter your name." };
  if (p.email && !EMAIL_RE.test(p.email)) return { error: "Please check your email address." };
  if (p.mobile && !phoneKey(p.mobile)) return { error: "Please check your mobile number." };
  return { p };
}
const money0 = (v) => {
  const n = Number(v);
  return Number.isFinite(n) && n > 0 && n < 1e9 ? Math.round(n) : 0;
};
const small = (v, max) => {
  const n = Number(v);
  return Number.isFinite(n) && n > 0 && n <= max ? n : 0;
};
const pickList = (arr, max = 12) => (Array.isArray(arr) ? arr : []).map((s) => clean(s, 40)).filter(Boolean).slice(0, max);

// ---------------------------------------------------------------- handler
export default async (request) => {
  if (request.method === "GET") {
    try {
      const ls = await getListings();
      const count = (key) => {
        const m = {};
        ls.forEach((l) => (m[l[key]] = (m[l[key]] || 0) + 1));
        return Object.entries(m)
          .filter(([v]) => v && v !== "undefined")
          .sort((a, b) => b[1] - a[1])
          .map(([value, n]) => ({ value, label: key === "type" ? typeName(value) : value, count: n }));
      };
      return json(200, { ok: true, version: "crm-lead-v2.1", towns: count("town"), types: count("type"), total: ls.length });
    } catch (e) {
      console.log("options failed:", e.message);
      return json(200, { ok: false, towns: [], types: [] });
    }
  }
  if (request.method !== "POST") return json(405, { ok: false, error: "Method not allowed" });

  let b;
  try {
    b = await request.json();
  } catch (e) {
    return json(400, { ok: false, error: "Invalid request." });
  }
  // spam checks: hidden field must be empty, and the form must have been open for 1.5+ seconds
  if (b.company || (Number(b.elapsed) > 0 && Number(b.elapsed) < 1500)) return json(200, { ok: true, saved: true, matches: [], total: 0 });

  const action = String(b.action || "");
  try {
    if (action === "unsubscribe") {
      const email = clean(b.email, 120).toLowerCase();
      const mobile = prettyPhone(b.mobile);
      if (!email && !phoneKey(mobile)) return json(400, { ok: false, error: "Please enter your email or mobile number." });
      const n = await unsubscribe(await crmLists(), email, mobile);
      console.log(`unsubscribe: ${n} record(s) updated`);
      return json(200, { ok: true });
    }

    const { p, error } = person(b);
    if (error) return json(400, { ok: false, error });

    if (action === "subscribe") {
      if (!p.email && !p.mobile) return json(400, { ok: false, error: "Please enter your email or mobile number." });
      const interests = pickList(b.interests, 3).filter((k) => INTERESTS[k]);
      if (!interests.length) return json(400, { ok: false, error: "Please tick at least one type of update." });
      if (b.consent !== true) return json(400, { ok: false, error: "Please tick the consent box so we may send you updates." });
      const channel = ["Email", "WhatsApp", "Both"].includes(b.channel) ? b.channel : p.email ? "Email" : "WhatsApp";
      const r = await saveSubscriber(await crmLists(), p, interests, channel, CONSENT.subscribe, "Website sign-up");
      console.log(`subscribe saved to ${r.where}`);
      return json(200, { ok: true, saved: true });
    }

    if (action === "find") {
      if (!p.email && !p.mobile) return json(400, { ok: false, error: "Please enter your email or mobile number so Deaudette can reach you." });
      if (b.consent !== true) return json(400, { ok: false, error: "Please tick the consent box so Deaudette may contact you." });
      const req = {
        towns: pickList(b.towns),
        types: pickList(b.types),
        minPrice: money0(b.minPrice),
        maxPrice: money0(b.maxPrice),
        minBeds: small(b.minBeds, 10),
        minBaths: small(b.minBaths, 10),
        timeline: clean(b.timeline, 40),
      };
      if (req.minPrice && req.maxPrice && req.minPrice > req.maxPrice) [req.minPrice, req.maxPrice] = [req.maxPrice, req.minPrice];

      let matches = [];
      try {
        matches = findMatches(await getListings(), req);
      } catch (e) {
        console.log("matching skipped:", e.message);
      }

      let saved = false;
      try {
        const L = await crmLists();
        const contactId = await upsertContact(L, p, "Website – Find my property", "Buyer");
        const reqId = await saveRequirement(L, contactId, req, p);
        const tasks = [saveMatches(L, contactId, reqId, matches, p)];
        if (b.news === true)
          tasks.push(saveSubscriber(L, p, ["news", "listings", "awards"], p.email ? "Email" : "WhatsApp", CONSENT.news, "Website – Find my property"));
        const out = await Promise.allSettled(tasks);
        out.forEach((o) => o.status === "rejected" && console.log("partial save problem:", o.reason && o.reason.message));
        saved = true;
        console.log(`find: contact ${contactId}, requirement ${reqId}, ${matches.length} match(es)`);
      } catch (e) {
        console.log("CRM save failed:", e.message);
      }
      return json(200, { ok: true, saved, total: matches.length, matches: matches.slice(0, SHOW_MATCHES) });
    }
    return json(400, { ok: false, error: "Unknown request." });
  } catch (e) {
    console.log(`${action} failed:`, e.message);
    return json(200, { ok: false, saved: false, error: "Sorry, that didn't go through. Please try again or WhatsApp Deaudette." });
  }
};

export const _test = { scoreListing, findMatches, phoneKey, townName, variants, refOf, saveMatches };
