"""Fetch candidate public-domain manuals, check they are real PDFs, and pin size + sha256.

First fetch records the hash; after that build/fetch.py enforces it.
Writes build/sources-manuals.json and docs/manual-rejects.txt.
"""
import concurrent.futures as cf, datetime, json, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from fetch import ROOT, STAGING, sha256

PD = "US Government work, public domain"
A = "https://archive.org/download/"
N = "https://nchfp.uga.edu/papers/guide/"
R = "https://www.ready.gov/sites/default/files/"
C = [  # category, id, title, publisher, url
 ("medical","fm-4-25-11-first-aid","FM 4-25.11 First Aid (2002)","US Army",A+"UsArmyFirstAidManualFm4-25.11/UsArmyFirstAidManual.pdf"),
 ("medical","atp-4-02-11-first-aid","ATP 4-02.11 Casualty Response and First Aid (2026)","US Army","https://armypubs.army.mil/epubs/DR_pubs/DR_a/ARN46159-ATP_4-02.11-000-WEB-1.pdf"),
 ("medical","cdc-poisonous-plants","NIOSH Fast Facts: Poisonous Plants","CDC/NIOSH","https://www.cdc.gov/niosh/docs/2010-118/pdfs/2010-118.pdf"),
 ("medical","cdc-generator-co","Keep Your Generator Outside (carbon monoxide)","CDC","https://stacks.cdc.gov/view/cdc/47902/cdc_47902_DS1.pdf"),
 ("medical","epa-water-disinfection","Emergency Disinfection of Drinking Water","EPA","https://www.epa.gov/sites/default/files/2017-09/documents/emergency_disinfection_of_drinking_water_sept2017.pdf"),
 ("medical","epa-wildfire-smoke","Wildfire Smoke: A Guide for Public Health Officials","EPA and partners","https://document.airnow.gov/wildfire-smoke-guide.pdf"),
 ("survival","fm-21-76-survival","FM 21-76 / MCRP 3-02F Survival (1992)","US Army and Marine Corps",A+"milmanual-mcrp-3-02f-fm-21-76-survival/mcrp_3-02f_fm_21-76_survival.pdf"),
 ("survival","fm-3-05-70-survival","FM 3-05.70 Survival (2002)","US Army",A+"fm-3-05.70-survival-2002/FM%203-05.70%20Survival%20%202002.pdf"),
 ("survival","tc-3-25-26-land-nav","TC 3-25.26 Map Reading and Land Navigation (2013)","US Army",A+"map-reading-and-land-navigation-tc-3-25-26/Map%20Reading%20and%20Land%20Navigation%20TC%203-25-26.pdf"),
 ("survival","fema-are-you-ready","Are You Ready? Guide to Citizen Preparedness","FEMA",R+"2021-11/are-you-ready-guide.pdf"),
 ("survival","ready-winter-storm","Winter Storm Information Sheet","FEMA/Ready.gov",R+"2020-11/winter-storm_information-sheet.pdf"),
 ("survival","ready-power-outage","Power Outage Information Sheet","FEMA/Ready.gov",R+"2024-08/ready.gov_power-outage_info-sheet.pdf"),
 ("survival","ready-hurricane","Hurricane Information Sheet","FEMA/Ready.gov",R+"2020-11/ready_hurricane-information-sheet.pdf"),
 ("survival","ready-flood","Flood Information Sheet","FEMA/Ready.gov",R+"2020-11/flood_information-sheet.pdf"),
 ("survival","ready-tornado","Tornado Information Sheet","FEMA/Ready.gov",R+"2020-03/tornado-information-sheet.pdf"),
 ("survival","ready-extreme-heat","Extreme Heat Information Sheet","FEMA/Ready.gov",R+"2020-03/extreme-heat-information-sheet.pdf"),
 ("survival","cpsc-generators","What to Know About Portable Generators","CPSC","https://www.cpsc.gov/s3fs-public/468_WhattoKnowGenerators_2022_v5.pdf"),
 ("reference","nws-weather-radio","NOAA Weather Radio: frequencies and transmitters (2025)","NOAA/NWS","https://www.weather.gov/media/nwr/NWR_Brochure_250428.pdf"),
 ("reference","nws-weather-radio-basics","NOAA Weather Radio: how it works","NOAA/NWS","https://www.weather.gov/media/pah/Skywarn/noaaweatherradiobrochure.pdf"),
 ("survival","fsis-storms-food","Food Safety in Severe Storms, Hurricanes and Power Outages","USDA FSIS","https://www.fsis.usda.gov/sites/default/files/media_file/2021-04/Severe-Storms-5-Panel-Brochure-ENGLISH.pdf"),
 ("reference","cisa-nifog-2","National Interoperability Field Operations Guide 2.0 (emergency radio frequencies)","CISA","https://www.cisa.gov/sites/default/files/video/NIFOG%20Ver%202.0_508%20version_FINAL.pdf"),
 ("reference","fcc-part-97","47 CFR Part 97 Amateur Radio Service","US GPO","https://www.govinfo.gov/content/pkg/CFR-2024-title47-vol5/pdf/CFR-2024-title47-vol5-part97.pdf"),
 ("reference","fcc-part-95","47 CFR Part 95 Personal Radio Services (FRS, GMRS, CB)","US GPO","https://www.govinfo.gov/content/pkg/CFR-2024-title47-vol5/pdf/CFR-2024-title47-vol5-part95.pdf"),
]
for n, t in enumerate(["Introduction","Principles of Home Canning","Fruit","Tomatoes","Vegetables","Poultry, Red Meats and Seafoods","Fermented Foods and Pickles","Jams and Jellies"]):
    C.append(("plants", f"usda-canning-{n}", f"USDA Complete Guide to Home Canning {n}: {t}", "USDA/NIFA", N+("INTRO_HomeCanrev0715.pdf" if n == 0 else f"GUIDE0{n}_HomeCan_rev0715.pdf")))
PLANTS = {"tyla":"Cattail","cail2":"Pecan","prgl2":"Honey mesquite","divi5":"Persimmon","sanic4":"Elderberry","ilvo":"Yaupon","taof":"Dandelion","chal7":"Lambsquarters","pool":"Purslane","rhco":"Winged sumac","rhgl":"Smooth sumac","vimu2":"Muscadine grape","viro3":"Muscadine grape (VIRO3)","moru2":"Red mulberry","rutr":"Southern dewberry","dawh2":"Sotol","alca3":"Wild onion","sala2":"Arrowhead","hetu":"Jerusalem artichoke","quvi":"Live oak","qust":"Post oak","astr":"Pawpaw","pain6":"Passionflower","urdi":"Stinging nettle","assy":"Common milkweed","astu":"Butterfly milkweed","hean3":"Sunflower","juni":"Black walnut","pran3":"Chickasaw plum","prme":"Mexican plum","caam2":"American beautyberry","coma2":"Poison hemlock","cima2":"Water hemlock","tora2":"Poison ivy","acmi2":"Yarrow","echin":"Echinacea","ecpu":"Purple coneflower","salix":"Willow","sani":"Black willow","laca":"Canada lettuce","openg":"Prickly pear","open3":"Prickly pear","opfi":"Indian fig","ceoc":"Hackberry","gltr":"Honey locust","crvi2":"Green hawthorn","apam":"Groundnut","diofs":"Yam","pham4":"Pokeweed","stme2":"Chickweed"}
for s, t in PLANTS.items():
    for k, kind in (("pg","Plant Guide"),("cs","Plant Guide")):
        C.append(("plants", f"usda-{k}-{s}", f"USDA PLANTS {kind}: {t}", "USDA NRCS", f"https://plants.usda.gov/DocumentLibrary/plantguide/pdf/{k}_{s}.pdf"))

def one(c):
    cat, id, title, pub, url = c
    dest = f"library/pdf/{cat}/{id}.pdf"; p = STAGING / dest; p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        r = subprocess.run(["curl","-fsSL","-m","300","--retry","2","-o",str(p)+".part",url], capture_output=True, text=True)
        q = Path(str(p)+".part")
        if r.returncode or not q.exists() or q.read_bytes()[:5] != b"%PDF-":
            q.unlink(missing_ok=True); return None, f"{id}\t{url}\t{(r.stderr.strip() or 'not a PDF')[:120]}"
        q.rename(p)
    return dict(id=id, category=cat, title=title, dest=dest, publisher=pub, source=url, license=PD, url=url,
                size=p.stat().st_size, sha256=sha256(p), fetched=datetime.date.fromtimestamp(p.stat().st_mtime).isoformat()), None

if __name__ == "__main__":
    with cf.ThreadPoolExecutor(6) as ex: res = list(ex.map(one, C))
    ok = [r for r, _ in res if r]; bad = [b for _, b in res if b]
    (ROOT/"build/sources-manuals.json").write_text(json.dumps(ok, indent=1), encoding="utf-8")
    (ROOT/"docs/manual-rejects.txt").write_text("\n".join(bad), encoding="utf-8")
    print(len(ok), "ok", round(sum(r["size"] for r in ok)/1e6), "MB"); print("\n".join(r["id"]+" "+str(r["size"]) for r in ok)); print("--- rejected"); print("\n".join(b for b in bad if "plantguide" not in b)); print(sum("plantguide" in b for b in bad), "plant symbols without a guide")
