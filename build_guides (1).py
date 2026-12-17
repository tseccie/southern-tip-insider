#!/usr/bin/env python3
"""
build_guides.py - writes the six local-guide pages (English + Afrikaans) as <folder>/index.html.

Run from the repo root:   python3 build_guides.py
It only creates/overwrites the six guide folders. It never deletes anything and never touches the
top-level index.html. Standard library only.
"""
import argparse, html, json, os
from urllib.parse import quote

BASE = "https://harcourts-deaudette.com"
GA = "G-GW02C3FXH2"

_ap = argparse.ArgumentParser()
_ap.add_argument("--site", default=".")
OUT = _ap.parse_args().site


def esc(s):
    return html.escape(s, quote=True)


# name(en,af), addr, lat, lng, approx, phone, award(en,af), desc(en,af)
P = {
"lagulhas": dict(name=("L'Agulhas Seafoods","L'Agulhas Seafoods"), addr="111 Main Road, L'Agulhas", lat=-34.8261, lng=20.0133, award=("Winner – Best Seafood","Wenner – Beste Seekos")),
"fishmore": dict(name=("Fish & More","Fish & More"), addr="66 Main Road, Struisbaai", lat=-34.79983, lng=20.051296, award=("Runner-up – Best Seafood","Naaswenner – Beste Seekos")),
"harbourcafe": dict(name=("Harbour Cafe","Harbour Cafe"), addr="31 Harbour Road, Struisbaai", lat=-34.800915, lng=20.058, award=("Winner – Best Place to Be Seen + 4 finalist spots","Wenner – Beste Kuierplek + 4 finalisplekke")),
"tmc": dict(name=("The Michael Collins (TMC)","The Michael Collins (TMC)"), addr="21 Malvern Drive, Struisbaai", lat=-34.801937, lng=20.052053, award=("Winner – Best Burger + 3 finalist spots","Wenner – Beste Burger + 3 finalisplekke")),
"earth": dict(name=("Earth Restaurant","Earth Restaurant"), addr="R319, Struisbaai/L'Agulhas area", lat=-34.77326, lng=20.030115, award=("Winner – Best Family Outing; Runner-up – Best Burger","Wenner – Beste Gesinsuitstappie; Naaswenner – Beste Burger")),
"seagulls": dict(name=("Seagulls","Seagulls"), addr="114 Main Road, L'Agulhas", lat=-34.8257, lng=20.0132, award=("Winner – Best Pizza","Wenner – Beste Pizza")),
"plato": dict(name=("Platō","Platō"), addr="26 Main Road, Struisbaai", lat=-34.7969105977199, lng=20.0455485389652, award=("Winner – Best Coffee; Finalist – Best New Business","Wenner – Beste Koffie; Finalis – Beste Nuwe Besigheid")),
"coffeeblues": dict(name=("Coffee & Blues","Coffee & Blues"), addr="123 Main Road, L'Agulhas", lat=-34.829, lng=20.008, award=("Runner-up – Best Coffee","Naaswenner – Beste Koffie")),
"coffeefullstop": dict(name=("Coffee Full Stop","Coffee Full Stop"), addr="66 Main Road, Struisbaai", lat=-34.79987, lng=20.05133, award=("Finalist – Best Coffee","Finalis – Beste Koffie")),
"bol": dict(name=("BŌL Café","BŌL Café"), addr="Shop 5, Struisbaai Mall, 15 Winkel Street, Struisbaai", lat=-34.80152, lng=20.05164, award=("Winner – Best New Business","Wenner – Beste Nuwe Besigheid")),
"ynot": dict(name=("Y-Not Bar","Y-Not Bar"), addr="55 Main Road, Struisbaai", lat=-34.79941, lng=20.0485, award=("Finalist – Best Place to Be Seen","Finalis – Beste Kuierplek")),
"heritage": dict(name=("Heritage Restaurant (Heritage Hotagterklip)","Heritage Restaurant (Heritage Hotagterklip)"), addr="Hotagterklip cottages, R319, Struisbaai (parking via Argonauta Ave)", lat=-34.7988, lng=20.0567, approx=True, phone="079 246 7878", desc=("Restaurant, bar, museum & atelier in the old fishermen's cottages","Restaurant, kroeg, museum en atelier in die ou vissershuisies")),
"tip": dict(name=("Southernmost Tip of Africa","Suidelikste Punt van Afrika"), addr="Agulhas National Park, Cape Agulhas", lat=-34.832778, lng=20.003333, award=("Winner – Most Instagrammable Spot","Wenner – Mees Instagrammable Plek")),
"lighthouse": dict(name=("Agulhas Lighthouse","Agulhas Vuurtoring"), addr="Lighthouse Street, L'Agulhas", lat=-34.8294, lng=20.009, award=("Finalist – Most Instagrammable Spot","Finalis – Mees Instagrammable Plek")),
"harbour": dict(name=("Struisbaai Harbour","Struisbaai Hawe"), addr="Harbour Road, Struisbaai", lat=-34.798801, lng=20.059585, award=("Runner-up – Most Instagrammable Spot","Naaswenner – Mees Instagrammable Plek")),
"oceancharters": dict(name=("Ocean Charters","Ocean Charters"), addr="Ester Crescent, Struisbaai", lat=-34.811302, lng=20.02758, award=("Winner – Best Ocean Experience","Wenner – Beste Seeavontuur")),
"yoga": dict(name=("Southern Tip Yoga","Southern Tip Yoga"), addr="Struisbaai Harbour, Harbour Road", lat=-34.798801, lng=20.059585, award=("Runner-up – Best Ocean Experience","Naaswenner – Beste Seeavontuur")),
"robbies": dict(name=("Robbie's Surfing Lessons","Robbie's Surfing Lessons"), addr="69 Protea Road, Struisbaai", lat=-34.794918, lng=20.047201, award=("Finalist – Best Ocean Experience","Finalis – Beste Seeavontuur")),
"padel": dict(name=("Agulhas Padel","Agulhas Padel"), addr="609 Melkbos Street, L'Agulhas", lat=-34.8229674000544, lng=20.0114754254736, award=("Finalist – Best Family Outing","Finalis – Beste Gesinsuitstappie")),
"victory": dict(name=("Victory Gym","Victory Gym"), addr="Cnr Industria Road & Main Road, Struisbaai", lat=-34.7959, lng=20.0438, award=("Runner-up – Best New Business & People's Choice","Naaswenner – Beste Nuwe Besigheid & Suidpunt Gewildheidsprys")),
"oceanhouse": dict(name=("Agulhas Ocean House","Agulhas Ocean House"), addr="4 Main Road, L'Agulhas", lat=-34.81551, lng=20.0282, award=("Winner – Best Guest House","Wenner – Beste Gastehuis")),
"chateau": dict(name=("Chateau de Marine","Chateau de Marine"), addr="9 Marine Drive, Struisbaai", lat=-34.80967, lng=20.056025, award=("Runner-up – Best Guest House","Naaswenner – Beste Gastehuis")),
"rentals": dict(name=("Struisbaai Rentals","Struisbaai Rentals"), addr="48 Main Road, Struisbaai", lat=-34.7997, lng=20.0499, award=("Finalist – Best Guest House","Finalis – Beste Gastehuis")),
"okgrocer": dict(name=("OK Grocer Struisbaai",)*2, addr="Shop 1, Struisbaai Mall, cnr Main & Industria Road", lat=-34.7957, lng=20.0442, approx=True, phone="028 435 7129", desc=("Supermarket with bakery, fresh produce and butchery","Supermark met bakkery, vars produkte en slaghuis")),
"pnp": dict(name=("Pick n Pay Struisbaai",)*2, addr="Schonberg Centre, 67B Main Road (cnr Malvern Drive), Struisbaai", lat=-34.8009, lng=20.0508, approx=True, phone="065 541 7703", desc=("Supermarket – groceries, fresh produce, meat and bakery","Supermark – kruideniersware, vars produkte, vleis en bakkery")),
"kafee": dict(name=("L'Agulhas Kafee",)*2, addr="117 Main Road (cnr School Street), L'Agulhas", lat=-34.8259, lng=20.0127, approx=True, phone="028 435 6562", desc=("Convenience store / superette – bread, milk, cold drinks","Kafee / superette – brood, melk, koeldrank")),
"vleismark": dict(name=("Struisbaai Vleismark",)*2, addr="19 Malvern Drive, Struisbaai", lat=-34.8017, lng=20.0523, approx=True, phone="067 646 3574", desc=("Butcher shop and deli","Slaghuis en deli")),
"pharmacy": dict(name=("Struisbaai Pharmacy / Apteek",)*2, addr="15 Malvern Drive, Struisbaai", lat=-34.8014, lng=20.0519, approx=True, phone="028 435 6913", desc=("Pharmacy – medicine, sun care and health essentials","Apteek – medisyne, sonsorg en gesondheidsprodukte")),
"clinic": dict(name=("Struisbaai Clinic",)*2, addr="Deining Avenue, Struisbaai", lat=-34.782793, lng=20.033176, phone="028 435 7548", desc=("Public clinic (Western Cape Health)","Openbare kliniek (Wes-Kaapse Gesondheid)")),
"drfourie": dict(name=("Struisbaai Mediese Praktyk (Dr Fourie & Dr De Kock)",)*2, addr="17 Cinneraria Street, Struisbaai", lat=-34.8023, lng=20.0515, phone="028 435 7130", desc=("General practitioners","Algemene praktisyns")),
"drventer": dict(name=("Dr Deon Venter Medical Practice",)*2, addr="Struisbaai", phone="087 721 5177", desc=("General practitioner","Algemene praktisyn")),
"vet": dict(name=("Bredasdorp Animal Clinic",)*2, addr="Bredasdorp (±30 km)", phone="028 424 1242", desc=("Nearest vet serving Struisbaai & L'Agulhas","Naaste veearts vir Struisbaai & L’Agulhas")),
"petsit": dict(name=("Petsitters – Johan & Charlotte",)*2, addr="Struisbaai & L'Agulhas (at your home)", phone="072 620 5067", desc=("Pet sitting at your home – feeding & fresh water, walks & playtime","Troeteldieroppas by jou huis – kos en vars water, stap en speel")),
"fuel": dict(name=("Astron Energy Struisbaai",)*2, addr="1 Hoofweg, Struisbaai", lat=-34.7979, lng=20.0481, approx=True, phone="028 435 6700", desc=("Fuel station (listed under Caltex/Astron)","Vulstasie (gelys as Caltex/Astron)")),
"saps": dict(name=("SAPS Struisbaai (Police)",)*2, addr="Main Road, next to the Municipality, Struisbaai", lat=-34.80059, lng=20.05088, phone="028 435 6440", desc=("Police station – open 24 hours","Polisiestasie – 24 uur oop")),
"nanas": dict(name=("Nana's Boutique",)*2, addr="Strandveld Langhuis, 1 Seewier Street, Struisbaai", lat=-34.801712, lng=20.053535, phone="083 629 0703", desc=("Ladies' clothing, shoes and accessories","Damesklere, skoene en bykomstighede")),
"koekeloer": dict(name=("Koekeloer Boutique",)*2, addr="53 Hoofweg, Struisbaai", lat=-34.7993, lng=20.0483, phone="071 615 3941", desc=("Clothing, bags, shoes and jewellery","Klere, handsakke, skoene en juwele")),
"kiras": dict(name=("Kira's Clothing Shop",)*2, addr="4 Winkel Street, Struisbaai Mall", lat=-34.8014, lng=20.0514, approx=True, phone="083 262 3955", desc=("Men's, ladies' and kids' clothing","Mans-, dames- en kinderklere")),
"felicity": dict(name=("Felicity Fashions",)*2, addr="Cnr Hoofweg & Industria Road, Struisbaai", lat=-34.7958, lng=20.0444, approx=True, phone="028 435 7873", desc=("Clothing store","Klerewinkel")),
"surfshop": dict(name=("Cape Agulhas Surf Shop",)*2, addr="66 Main Road, Struisbaai", lat=-34.79985, lng=20.0513, approx=True, phone="028 435 7096", desc=("Surf gear, swimwear and flip-flops","Branderplankgoed, swemklere en plakkies")),
"stationers": dict(name=("Struisbaai Stationers",)*2, addr="Struisbaai Mall, Struisbaai", lat=-34.8015, lng=20.0515, approx=True, phone="028 435 7804", desc=("Stationery, art supplies and haberdashery","Skryfbehoeftes, kunsbenodigdhede en naaldwerk")),
"potpourri": dict(name=("Suidpunt Potpourri",)*2, addr="115 Main Road, L'Agulhas", lat=-34.82756, lng=20.010612, award=("Winner – People's Choice","Wenner – Suidpunt Gewildheidsprys")),
"buildit": dict(name=("Build it Struisbaai",)*2, addr="8a Cinneraria Street, Struisbaai", lat=-34.80113, lng=20.05114, phone="028 435 6170", desc=("Hardware and building supplies","Hardeware en boumateriaal")),
"angling": dict(name=("Struisbaai Angling Shop",)*2, addr="1 Industria Road, Struisbaai", lat=-34.794865, lng=20.040812, phone="072 559 9451", desc=("Fishing tackle, bait and beach gear","Visgerei, aas en strandtoerusting")),
"abt": dict(name=("Agulhas Banks Commercial Tackle (ABT)",)*2, addr="27 Main Road, Struisbaai", lat=-34.797, lng=20.0458, approx=True, desc=("Commercial fishing tackle, traces and bait","Kommersiële visgerei, toerusting en aas")),
"geelstert": dict(name=("Geelstert Liquor Store",)*2, addr="13 Malvern Drive, Struisbaai", lat=-34.8012, lng=20.0517, approx=True, phone="028 435 7395", desc=("Bottle store","Drankwinkel")),
"bluebottle": dict(name=("Struisbaai Blue Bottle Store",)*2, addr="Cnr First & Deining Avenues, Struisbaai", lat=-34.7838, lng=20.0342, approx=True, phone="083 486 6849", desc=("Bottle store","Drankwinkel")),
"pnpliquor": dict(name=("Pick n Pay Liquor Struisbaai",)*2, addr="Cnr Main Road & Malvern Drive, Struisbaai", lat=-34.801, lng=20.0509, approx=True, phone="065 541 7703", desc=("Bottle store","Drankwinkel")),
"oceanaesth": dict(name=("Ocean Aesthetics",)*2, addr="128 Main Road (Hoofweg), Struisbaai", lat=-34.80349, lng=20.05763, phone="028 125 0141", desc=("Day spa, beauty, laser & hair salon","Dagspa, skoonheid, laser en haarsalon")),
"lapetite": dict(name=("La Petite Southernmost Spa",)*2, addr="103 Clingen Street, L'Agulhas", lat=-34.8268, lng=20.0108, approx=True, phone="063 616 6993", desc=("Day spa – massages, facials, nails & lashes","Dagspa – masserings, gesigbehandelings, naels en wimpers")),
}

SLUG = {"eat": ("where-to-eat-struisbaai", "waar-om-te-eet-struisbaai"),
        "do": ("things-to-do-struisbaai", "dinge-om-te-doen-struisbaai"),
        "ess": ("struisbaai-essentials", "struisbaai-handige-inligting")}
NAV = {"eat": ("Where to eat", "Waar om te eet"), "do": ("Things to do", "Wat om te doen"), "ess": ("Essentials", "Handige inligting")}

UI = [
 dict(lang="en", dir="Directions", open="Open the full guide", openP="Search places, see the map, weather, tides, events and property for sale.",
      more="More local guides", note="Details can change, so please confirm before you travel.",
      aw="🏆 marks results from the Southern Tip Insider Awards (community vote).",
      ask="Thinking of buying or selling at the southern tip? Chat to Deaudette Louw, Harcourts Cape Agulhas.",
      wa="WhatsApp Deaudette", call="Call", other="Afrikaans", events="What’s on? See the events calendar", crumb="Home",
      foot="Southern Tip Insider · presented by Deaudette at Harcourts Cape Agulhas"),
 dict(lang="af", dir="Aanwysings", open="Maak die volledige gids oop", openP="Soek plekke, sien die kaart, weer, getye, gebeure en eiendomme te koop.",
      more="Meer plaaslike gidse", note="Besonderhede kan verander, so bevestig asseblief voor jy ry.",
      aw="🏆 dui uitslae aan van die Southern Tip Insider-toekennings (gemeenskapstemming).",
      ask="Dink jy daaraan om by die Suidpunt te koop of te verkoop? Gesels met Deaudette Louw, Harcourts Cape Agulhas.",
      wa="WhatsApp Deaudette", call="Bel", other="English", events="Wat gebeur? Kyk na die gebeurekalender", crumb="Tuis",
      foot="Southern Tip Insider · aangebied deur Deaudette by Harcourts Cape Agulhas"),
]

PAGES = {
"eat": dict(
  title=("Where to Eat in Struisbaai & L'Agulhas | Southern Tip Insider", "Waar om te Eet in Struisbaai & L'Agulhas | Southern Tip Insider"),
  desc=("Seafood, burgers, pizza, coffee and sundowners in Struisbaai and L'Agulhas: community-voted favourites with addresses and directions.",
        "Seekos, burgers, pizza, koffie en sononder-drankies in Struisbaai en L'Agulhas: gemeenskap-gekose gunstelinge met adresse en aanwysings."),
  h1=("Where to eat in Struisbaai, L'Agulhas & Suiderstrand", "Waar om te eet in Struisbaai, L'Agulhas & Suiderstrand"),
  lead=("Fresh seafood, burgers, pizza, good coffee and sundowners at the southern tip of Africa. These places were voted for by the community in the Southern Tip Insider Awards, plus a few other local favourites.",
        "Vars seekos, burgers, pizza, goeie koffie en sononder-drankies aan die suidpunt van Afrika. Hierdie plekke is deur die gemeenskap gekies in die Southern Tip Insider-toekennings, plus 'n paar ander plaaslike gunstelinge."),
  sections=[(("Seafood", "Seekos"), ["lagulhas", "fishmore"]),
            (("Burgers, pizza & family dining", "Burgers, pizza & gesinsetes"), ["tmc", "earth", "seagulls"]),
            (("Coffee & breakfast", "Koffie & ontbyt"), ["plato", "bol", "coffeeblues", "coffeefullstop"]),
            (("Bars, music & sundowners", "Kroeë, musiek & sononder"), ["harbourcafe", "ynot", "heritage"])],
  awards=True),
"do": dict(
  title=("Things to Do in Struisbaai & L'Agulhas | Southern Tip Insider", "Dinge om te Doen in Struisbaai & L'Agulhas | Southern Tip Insider"),
  desc=("Beach, harbour, lighthouse, ocean adventures and places to stay in Struisbaai, L'Agulhas and Suiderstrand: your local guide.",
        "Strand, hawe, vuurtoring, seeavonture en plekke om te bly in Struisbaai, L'Agulhas en Suiderstrand: jou plaaslike gids."),
  h1=("Things to do in Struisbaai, L'Agulhas & Suiderstrand", "Dinge om te doen in Struisbaai, L'Agulhas & Suiderstrand"),
  lead=("Three towns, one southern tip. Here is what to see and do, and where to stay while you explore.",
        "Drie dorpe, een suidpunt. Hier is wat om te sien en te doen, en waar om te bly terwyl jy verken."),
  towns=[(("Struisbaai · fishing village", "Struisbaai · visdorp"),
          ("Home to the longest beach in the Southern Hemisphere, a working harbour, and the resident stingray “Parrie.”",
           "Tuiste van die langste strand in die Suidelike Halfrond, 'n werkende hawe en die inwonende pylstertrog “Parrie.”")),
         (("L'Agulhas · southernmost tip", "L'Agulhas · suidpunt"),
          ("Where the Atlantic and Indian Oceans meet, home to the historic 1848 lighthouse and the Map of Africa monument.",
           "Waar die Atlantiese en Indiese Oseaan ontmoet, tuiste van die historiese 1848-vuurtoring en die Kaart van Afrika-gedenkteken.")),
         (("Suiderstrand · nature & solitude", "Suiderstrand · natuur & stilte"),
          ("A gravel-road hamlet inside Agulhas National Park with rockpools, a marine lagoon, and total quiet.",
           "'n Gruispad-gehuggie binne die Agulhas Nasionale Park met rotspoele, 'n mariene lagoen en volkome rustigheid."))],
  sections=[(("Sights & landmarks", "Besienswaardighede & bakens"), ["tip", "lighthouse", "harbour"]),
            (("On the water & active", "Op die water & aktief"), ["oceancharters", "robbies", "yoga", "padel", "victory"]),
            (("Where to stay", "Waar om te bly"), ["oceanhouse", "chateau", "rentals"])],
  awards=True, events=True),
"ess": dict(
  title=("Struisbaai Essentials: Groceries, Pharmacy, Fuel & Doctors", "Struisbaai Handige Inligting: Kruideniers, Apteek, Petrol & Dokters"),
  desc=("Supermarkets, pharmacy, doctors, fuel, shops and emergency numbers in Struisbaai and L'Agulhas, with addresses and phone numbers.",
        "Supermarkte, apteek, dokters, petrol, winkels en noodnommers in Struisbaai en L'Agulhas, met adresse en telefoonnommers."),
  h1=("Struisbaai essentials: groceries, pharmacy, fuel, doctors & more", "Struisbaai handige inligting: kruideniers, apteek, petrol, dokters & meer"),
  lead=("The everyday places you need when you live in or visit Struisbaai and L'Agulhas: supermarkets, pharmacy, doctors, fuel, shops and emergency numbers. Phone numbers and addresses come from the Southern Tip Insider directory.",
        "Die alledaagse plekke wat jy nodig het as jy in Struisbaai en L'Agulhas bly of kuier: supermarkte, apteek, dokters, petrol, winkels en noodnommers. Telefoonnommers en adresse kom uit die Southern Tip Insider-gids."),
  sos=True,
  sections=[(("Groceries & fresh food", "Kruideniers & vars kos"), ["okgrocer", "pnp", "kafee", "vleismark"]),
            (("Pharmacy, doctors & vets", "Apteek, dokters & veeartse"), ["pharmacy", "clinic", "drfourie", "drventer", "vet"]),
            (("Fuel & police", "Petrol & polisie"), ["fuel", "saps"]),
            (("Clothing, gifts & stationery", "Klere, geskenke & skryfbehoeftes"), ["nanas", "koekeloer", "kiras", "felicity", "surfshop", "potpourri", "stationers"]),
            (("Hardware & fishing tackle", "Hardeware & visgerei"), ["buildit", "angling", "abt"]),
            (("Spa & beauty", "Spa & skoonheid"), ["oceanaesth", "lapetite"]),
            (("Pets", "Troeteldiere"), ["petsit"]),
            (("Bottle stores", "Drankwinkels"), ["geelstert", "bluebottle", "pnpliquor"])]),
}

CSS = """:root{--bg:#062150;--card:#0b2c60;--card2:#103877;--deep:#041838;--cyan:#00aeef;--cyan2:#5fd3ff;--line:rgba(255,255,255,.13);--muted:#a8c3e2}
*{box-sizing:border-box}html{background:var(--bg)}
body{margin:0;font-family:system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif;background:var(--bg);color:#fff;font-size:16px;line-height:1.5}
a{color:var(--cyan2)}a:focus-visible{outline:3px solid var(--cyan);outline-offset:2px}
.top{position:sticky;top:0;z-index:10;background:var(--deep);border-bottom:3px solid var(--cyan);display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 16px}
.mark{display:flex;align-items:baseline;gap:7px;text-decoration:none;color:#fff;white-space:nowrap}.mark b{font-size:1.3rem;font-weight:800}.mark span{color:var(--cyan);font-weight:600}
.btn{background:var(--cyan);color:var(--bg);font-weight:800;text-decoration:none;border-radius:20px;padding:8px 14px;font-size:.9rem;white-space:nowrap}
main{max-width:820px;margin:0 auto;padding:18px 14px 30px}
nav.crumb{font-size:.85rem;color:var(--muted);margin-bottom:8px}nav.crumb a{color:var(--muted)}
h1{font-size:clamp(1.6rem,5.5vw,2.3rem);line-height:1.15;margin:4px 0 10px}
h2{font-size:1.25rem;margin:26px 0 10px;color:var(--cyan)}h3{margin:0;font-size:1.05rem}
.lead{font-size:1.05rem;margin:0 0 14px}.small{font-size:.85rem;color:var(--muted)}
.cta{display:flex;align-items:center;gap:12px;flex-wrap:wrap;background:linear-gradient(135deg,var(--card2),#0b4a85);border:1px solid var(--line);border-radius:16px;padding:14px;margin:14px 0}
.cta div{flex:1;min-width:200px}.cta b{display:block}.cta a.btn{padding:10px 16px}
.grid{display:grid;gap:10px}@media(min-width:700px){.grid{grid-template-columns:1fr 1fr}}
.pl{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px}
.pl p{margin:4px 0 0;font-size:.92rem}.pl .aw{color:var(--cyan2);font-weight:700;font-size:.85rem}.pl .ad{color:var(--muted);font-size:.85rem}
.acts{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px!important}
.acts a{font-size:.85rem;font-weight:700;text-decoration:none;border:1.5px solid var(--line);border-radius:10px;padding:6px 11px;color:#fff}
.acts a.pri{background:var(--cyan);border-color:var(--cyan);color:var(--bg)}
.towns{display:grid;gap:10px}@media(min-width:700px){.towns{grid-template-columns:repeat(3,1fr)}}
.towns div{background:var(--card2);border:1px solid var(--line);border-radius:14px;padding:12px 14px}.towns p{margin:6px 0 0;font-size:.92rem}
.sos{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:10px 0}
.sos a{text-align:center;background:#4a1630;border:1px solid #8e2b4c;color:#ffd1dc;border-radius:12px;padding:10px 4px;font-weight:800;text-decoration:none;font-size:1.15rem}
.sos a small{display:block;font-weight:600;font-size:.74rem}
footer{max-width:820px;margin:0 auto;padding:6px 14px 40px;text-align:center;color:var(--muted);font-size:.85rem}
footer nav{line-height:2;margin-bottom:8px}footer a{font-weight:700;text-decoration:none;color:var(--cyan2);margin:0 6px}
.contact{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px;margin-top:22px}.contact p{margin:0 0 10px}"""


def dir_url(p):
    if p.get("lat") is not None and not p.get("approx"):
        return f"https://www.google.com/maps/dir/?api=1&destination={p['lat']},{p['lng']}"
    return "https://www.google.com/maps/dir/?api=1&destination=" + quote(f"{p['name'][0]}, {p['addr']}, South Africa")


def card(pid, L):
    p = P[pid]
    u = UI[L]
    h = f'<article class="pl"><h3>{esc(p["name"][L])}</h3>'
    if p.get("award"):
        h += f'<p class="aw">🏆 {esc(p["award"][L])}</p>'
    if p.get("desc"):
        h += f'<p>{esc(p["desc"][L])}</p>'
    h += f'<p class="ad">📍 {esc(p["addr"])}</p><p class="acts">'
    if p.get("phone"):
        h += f'<a class="pri" href="tel:{p["phone"].replace(" ", "")}">📞 {esc(p["phone"])}</a>'
    h += f'<a href="{dir_url(p)}" target="_blank" rel="noopener">🚗 {u["dir"]}</a></p></article>'
    return h


def url(key, L):
    return f"{BASE}/{SLUG[key][L]}/"


def build(key, L):
    pg = PAGES[key]
    u = UI[L]
    title, desc, h1, lead = pg["title"][L], pg["desc"][L], pg["h1"][L], pg["lead"][L]
    canon = url(key, L)
    en_url, af_url = url(key, 0), url(key, 1)
    body = []
    if pg.get("towns"):
        body.append('<div class="towns">' + "".join(f'<div><h3>{esc(t[0][L])}</h3><p>{esc(t[1][L])}</p></div>' for t in pg["towns"]) + '</div>')
    if pg.get("sos"):
        sosl = [("10111", "Polisie" if L else "Police"), ("10177", "Ambulans" if L else "Ambulance"), ("112", "Selfoon-nood" if L else "Cellphone")]
        body.append(f'<h2>{"Noodnommers" if L else "Emergency numbers"}</h2><div class="sos">' + "".join(f'<a href="tel:{n}">{n}<small>{l}</small></a>' for n, l in sosl) + '</div>')
    items = []
    for head, ids in pg["sections"]:
        body.append(f'<h2>{esc(head[L])}</h2><div class="grid">' + "".join(card(i, L) for i in ids) + '</div>')
        items += [P[i]["name"][L] for i in ids]
    if pg.get("events"):
        body.append(f'<div class="cta"><div><b>📅 {u["events"]}</b></div><a class="btn" href="/#gebeure">{u["open"]}</a></div>')
    other_links = " · ".join(
        [f'<a href="/{"eiendom-te-koop" if L else "property-for-sale"}/">{"Eiendom te koop" if L else "Property for sale"}</a>'] +
        [f'<a href="/{SLUG[k][L]}/">{NAV[k][L]}</a>' for k in SLUG if k != key])
    graph = {"@context": "https://schema.org", "@graph": [
        {"@type": "WebPage", "@id": canon, "url": canon, "name": title, "description": desc, "inLanguage": u["lang"],
         "isPartOf": {"@type": "WebSite", "name": "Southern Tip Insider", "url": BASE + "/"}},
        {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": u["crumb"], "item": BASE + "/"},
            {"@type": "ListItem", "position": 2, "name": NAV[key][L], "item": canon}]},
        {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "position": n + 1, "name": nm} for n, nm in enumerate(items)]}]}
    ld = json.dumps(graph, ensure_ascii=False).replace("</", "<\\/")
    prop_href = "/eiendom-te-koop/" if L else "/property-for-sale/"
    sell_href = "/verkoop-jou-huis-struisbaai/" if L else "/sell-your-house-struisbaai/"
    page = f"""<!DOCTYPE html>
<html lang="{u['lang']}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{canon}">
<link rel="alternate" hreflang="en" href="{en_url}"><link rel="alternate" hreflang="af" href="{af_url}"><link rel="alternate" hreflang="x-default" href="{en_url}">
<meta property="og:type" content="website"><meta property="og:site_name" content="Southern Tip Insider">
<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{canon}"><meta property="og:image" content="{BASE}/hero.jpg">
<meta name="twitter:card" content="summary_large_image"><meta name="theme-color" content="#062150">
<link rel="icon" href="/icon-192.png"><link rel="apple-touch-icon" href="/apple-touch-icon.png">
<script async src="https://www.googletagmanager.com/gtag/js?id={GA}"></script>
<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments)}}gtag('js',new Date());gtag('config','{GA}');</script>
<script type="application/ld+json">{ld}</script>
<style>{CSS}</style></head><body>
<header class="top"><a class="mark" href="/" aria-label="Southern Tip Insider"><b>Harcourts</b><span>Cape Agulhas</span></a><a class="btn" href="/">{u['open']}</a></header>
<main>
<nav class="crumb" aria-label="Breadcrumb"><a href="/">{u['crumb']}</a> › {esc(NAV[key][L])}</nav>
<h1>{esc(h1)}</h1>
<p class="lead">{esc(lead)}</p>
{'<p class="small">' + u['aw'] + '</p>' if pg.get('awards') else ''}
<div class="cta"><div><b>{u['open']}</b><span class="small">{u['openP']}</span></div><a class="btn" href="/">{u['open']} ›</a></div>
{chr(10).join(body)}
<p class="small" style="margin-top:20px">{u['note']}</p>
<section class="contact"><p>{u['ask']}</p><div class="acts"><a class="pri" href="https://wa.me/27846083407" target="_blank" rel="noopener">💬 {u['wa']}</a><a href="tel:0846083407">📞 {u['call']} 084 608 3407</a><a href="{prop_href}">🏡 {'Eiendomme te koop' if L else 'Property for sale'}</a><a href="{sell_href}">{'Verkoop jou huis' if L else 'Sell your house'}</a></div></section>
</main>
<footer><nav aria-label="{u['more']}">{other_links} · <a href="/{SLUG[key][1 - L]}/" hreflang="{UI[1 - L]['lang']}" lang="{UI[1 - L]['lang']}">{u['other']}</a></nav>{u['foot']}</footer>
</body></html>
"""
    d = os.path.join(OUT, SLUG[key][L])
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)


for k in PAGES:
    for L in (0, 1):
        build(k, L)

print("guide pages written:", ", ".join(sorted(SLUG[k][L] for k in SLUG for L in (0, 1))))
