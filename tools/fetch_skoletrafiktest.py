import datetime
import json
import pathlib
import re
import statistics
import sys
import urllib.parse
import urllib.request

import pypdf

REPO = pathlib.Path(__file__).resolve().parent.parent
OUT = REPO / "data" / "skoletrafik" / "skoletrafiktest.json"
CACHE = REPO / "tools" / ".cache" / "skoletrafiktest"
KOMMUNE = "Glostrup Kommune"
MAX_POINTS = 1000
POINT_TABLES = {
    2026: {
        "pdf": "https://sikkertrafik.dk/media/lr3nzmy0/samlet-pointoversigt-2026.pdf",
        "page": "https://sikkertrafik.dk/trafiktest/til-kommunerne/samlet-pointoversigt-pa-kommuneniveau-2026/",
    },
}
AGENDA = "https://dagsorden.glostrup.dk/meeting/agendaitem/print/127012/208336"
AGENDA_FACTS = [
    {"year": 2026, "points": 726, "rank": 43, "source": AGENDA, "source_label": "MTEU 03-12-2026, orientering"},
    {"year": 2025, "points": 681, "source": AGENDA, "source_label": "MTEU 03-12-2026, orientering"},
]
KOMMUNE_FORM = "https://sikkertrafik.dk/media/z2ubyutm/kstt-kommuneskema-uden-tal_2026.pdf"
SCHOOL_FORM = "https://sikkertrafik.dk/media/x04jr1ej/skoleskema_uden-tal_2026.pdf"
QUESTIONS = [
    {"form": "kommune", "n": 1, "category": "Samarbejde", "label": "Netværksmøder med færdselskontaktlærere", "max": 65},
    {"form": "kommune", "n": 2, "category": "Samarbejde", "label": "Møde med politiet om trafiksikkerhed ved skoler", "max": 55},
    {"form": "kommune", "n": 3, "category": "Skoleledelse", "label": "Skolechef om trafikundervisning på alle trin", "max": 55},
    {"form": "kommune", "n": 4, "category": "Skoleledelse", "label": "Skoler motiveret til trafikpolitik", "max": 55},
    {"form": "kommune", "n": 5, "category": "Kampagner og tiltag", "label": "Trafiksikkerhedskampagner på skoleområdet", "max": 40},
    {"form": "kommune", "n": 6, "category": "Plan", "label": "Trafiksikkerhedsplan med trafikundervisning på alle trin", "max": 55},
    {"form": "kommune", "n": 7, "category": "Kampagner og tiltag", "label": "Andre tiltag for skolebørns sikkerhed", "max": 35},
    {"form": "kommune", "n": 8, "category": "Besvarelse", "label": "Besvaret af teknik- og børneforvaltning", "max": 40},
    {"form": "skole", "n": 1, "category": "Organisering", "label": "Færdselskontaktlærer på skolen", "max": 100},
    {"form": "skole", "n": 2, "category": "Trafikundervisning", "label": "Gåprøve i 0.-1. klasse", "max": 125},
    {"form": "skole", "n": 3, "category": "Trafikundervisning", "label": "Cyklistprøve i 5.-6. klasse", "max": 125},
    {"form": "skole", "n": 4, "category": "Trafikundervisning", "label": "Risikofaktorer i trafikken, 8.-9. klasse", "max": 125},
    {"form": "skole", "n": 5, "category": "Organisering", "label": "Nedskrevet trafikpolitik med klassetrin", "max": 75},
    {"form": "skole", "n": 6, "category": "Trafikundervisning", "label": "Den Lille Cyklistprøve, 2.-3. klasse", "max": 0},
    {"form": "skole", "n": 7, "category": "Besvarelse", "label": "Hvem har besvaret testen", "max": 50},
]
AREAS = REPO / "data" / "ambitioner" / "hastighedsplan-2024.json"
MAX_DATA_AGE = datetime.timedelta(minutes=30)
ENDPOINTS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter", "https://overpass.kumi.systems/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
ROW = re.compile(r"^(.+? (?:Kommune|Regionskommune)) (\d+)\s*$")


def download(url):
    path = CACHE / url.rsplit("/", 1)[-1]
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        path.write_bytes(urllib.request.urlopen(request, timeout=60).read())
    return path


def parse_point_table(path):
    text = "\n".join(page.extract_text() for page in pypdf.PdfReader(path).pages)
    return [(m[1], int(m[2])) for m in map(ROW.match, text.splitlines()) if m]


def build_year(year, table):
    rows = parse_point_table(download(table["pdf"]))
    points_by_kommune = dict(rows)
    points = points_by_kommune[KOMMUNE]
    winner = max(rows, key=lambda r: r[1])
    median = statistics.median(p for _, p in rows)
    return {
        "year": year,
        "points": points,
        "max_points": MAX_POINTS,
        "rank": 1 + sum(p > points for _, p in rows),
        "kommune_count": len(rows),
        "median": int(median) if median == int(median) else median,
        "winner": {"name": winner[0], "points": winner[1]},
        "source": table["pdf"],
        "source_page": table["page"],
    }


def request_schools():
    ring = json.loads(AREAS.read_text())["areas"]["features"][0]["geometry"]["coordinates"][0]
    poly = " ".join(f"{lat} {lon}" for lon, lat in ring)
    query = f'[out:json][timeout:90];nwr["amenity"="school"](poly:"{poly}");out center tags;'
    data = urllib.parse.urlencode({"data": query}).encode()
    errors = []
    for endpoint in ENDPOINTS:
        request = urllib.request.Request(endpoint, data=data, headers={"User-Agent": "glostrup-trafik-site"})
        try:
            payload = json.load(urllib.request.urlopen(request, timeout=120))
        except (OSError, ValueError) as error:
            errors.append(f"{endpoint}: {error}")
        else:
            base = payload.get("osm3s", {}).get("timestamp_osm_base", "")
            age = datetime.datetime.now(datetime.UTC) - datetime.datetime.fromisoformat(base.replace("Z", "+00:00"))
            if age <= MAX_DATA_AGE:
                print(f"{endpoint}: OSM data from {base}")
                return payload["elements"]
            errors.append(f"{endpoint}: data from {base} is {age} old")
    raise SystemExit("\n".join(errors))


def serialize_school(element):
    center = element.get("center") or {"lat": element["lat"], "lon": element["lon"]}
    return {"name": element["tags"].get("name", ""), "c": [round(center["lon"], 6), round(center["lat"], 6)], "osm": f"{element['type']}/{element['id']}"}


def main():
    years = [build_year(year, table) for year, table in POINT_TABLES.items()]
    for fact in AGENDA_FACTS:
        match = next((y for y in years if y["year"] == fact["year"]), None)
        if match and any(match.get(k) != v for k, v in fact.items() if k in {"points", "rank"}):
            print(f"{fact['year']}: point table and agenda disagree: {match} vs {fact}")
    cache = CACHE / "overpass-schools.json"
    if "--cached" in sys.argv and cache.exists():
        elements = json.loads(cache.read_text())
    else:
        elements = request_schools()
        cache.write_text(json.dumps(elements))
    schools = sorted((serialize_school(e) for e in elements if e.get("tags", {}).get("name")), key=lambda s: s["name"])
    payload = {
        "kommune": KOMMUNE,
        "years": years,
        "agenda": AGENDA_FACTS,
        "questions": QUESTIONS,
        "answers": None,
        "answers_note": "Kun i kommunens rapport",
        "forms": {"kommune": KOMMUNE_FORM, "skole": SCHOOL_FORM},
        "schools": schools,
        "fetched": datetime.date.today().isoformat(),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    print(f"{OUT}: {len(years)} years, {len(schools)} schools")


if __name__ == "__main__":
    main()
