import json
import pathlib
import sys
import time
import urllib.parse
import urllib.request

from shapely import set_precision
from shapely.geometry import LineString, Polygon, mapping, shape
from shapely.ops import polygonize, unary_union

REPO = pathlib.Path(__file__).resolve().parent.parent
PLAN = REPO / "data" / "ambitioner" / "hastighedsplan-2024.json"
NORDVANG = REPO / "data" / "nordvang" / "omraade.geojson"
CACHE = REPO / "tools" / ".cache" / "overpass-zone-roads.json"
ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
EXCLUDED = "footway|path|cycleway|service|track|steps|pedestrian|bridleway|construction|proposed|platform|corridor|elevator"
MAX_AGE_IN_S = 30 * 60
MIN_COVERAGE = 0.5
MIN_FALLBACK_AREA = 3e-7
MIN_PART_SHARE = 0.05


def get_roads(bbox):
    if CACHE.exists() and "--refresh" not in sys.argv:
        return json.loads(CACHE.read_text())
    south, west, north, east = bbox
    query = (
        f"[out:json][timeout:120][bbox:{south},{west},{north},{east}];"
        f'(way[highway][highway!~"^({EXCLUDED})$"][area!=yes];way[railway~"^(rail|light_rail)$"];);out geom;'
    )
    for endpoint in ENDPOINTS:
        try:
            request = urllib.request.Request(
                endpoint,
                data=urllib.parse.urlencode({"data": query}).encode(),
                headers={"User-Agent": "glostrup-trafik-site"},
            )
            response = json.load(urllib.request.urlopen(request, timeout=180))
        except Exception as error:
            print(f"{endpoint}: {error}")
            continue
        base = response["osm3s"]["timestamp_osm_base"]
        age_in_s = time.time() - time.mktime(time.strptime(base, "%Y-%m-%dT%H:%M:%SZ")) + time.timezone
        if age_in_s > MAX_AGE_IN_S:
            print(f"{endpoint}: stale data {base}")
            continue
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(response))
        return response
    raise SystemExit("no fresh Overpass endpoint")


def round_coords(geometry):
    def ring(coords):
        out = []
        for x, y in coords:
            point = [round(x, 6), round(y, 6)]
            if not out or out[-1] != point:
                out.append(point)
        return out

    if geometry.geom_type == "Polygon":
        return {"type": "Polygon", "coordinates": [ring(geometry.exterior.coords)] + [ring(r.coords) for r in geometry.interiors]}
    return {"type": "MultiPolygon", "coordinates": [round_coords(p)["coordinates"] for p in geometry.geoms]}


def main():
    plan = json.loads(PLAN.read_text())
    kommune = set_precision(unary_union([shape(f["geometry"]) for f in plan["areas"]["features"]]), 1e-6)
    zones = [shape(f["geometry"]).buffer(0) for f in plan["zones"]["features"]]
    names = [f["properties"]["name"] for f in plan["zones"]["features"]]
    minx, miny, maxx, maxy = unary_union(zones + [kommune]).bounds
    response = get_roads((miny - 0.003, minx - 0.005, maxy + 0.003, maxx + 0.005))
    lines = [
        LineString([(n["lon"], n["lat"]) for n in element["geometry"]])
        for element in response["elements"]
        if element["type"] == "way" and len(element.get("geometry", [])) > 1
    ]
    lines.append(kommune.boundary)
    blocks = [b for b in polygonize(set_precision(unary_union(lines), 1e-6)) if b.intersects(kommune)]
    blocks = [b.intersection(kommune) if not b.within(kommune) else b for b in blocks]
    blocks_by_zone = [[] for _ in zones]
    for block in blocks:
        if block.is_empty or block.area == 0:
            continue
        coverages = [block.intersection(zone).area / block.area for zone in zones]
        best = max(range(len(zones)), key=lambda i: coverages[i])
        if coverages[best] >= MIN_COVERAGE:
            blocks_by_zone[best].append(block)
            continue
        remaining = block
        for i in sorted(range(len(zones)), key=lambda i: -coverages[i]):
            piece = remaining.intersection(zones[i])
            if piece.area > MIN_FALLBACK_AREA:
                print(f"{names[i]}: no closing road, kept traced edge in block {block.representative_point().wkt}")
                blocks_by_zone[i].append(piece)
                remaining = remaining.difference(piece)
    new_zones = []
    for index, blocks_of_zone in enumerate(blocks_by_zone):
        merged = unary_union(blocks_of_zone)
        others = unary_union([unary_union(b) for i, b in enumerate(blocks_by_zone) if i != index])
        polygons = [g for g in getattr(merged, "geoms", [merged]) if g.geom_type == "Polygon"]
        filled = []
        for polygon in polygons:
            holes = [h for h in polygon.interiors if not Polygon(h).intersection(others).area > 1e-12]
            kept = [h for h in polygon.interiors if h not in holes]
            filled.append(Polygon(polygon.exterior, kept).union(unary_union([Polygon(h) for h in holes])) if holes else polygon)
        merged = unary_union(filled)
        parts = list(merged.geoms) if merged.geom_type == "MultiPolygon" else [merged]
        new_zones.append(set_precision(unary_union([p for p in parts if p.area >= MIN_PART_SHARE * zones[index].area]), 1e-6))
    for index, feature in enumerate(plan["zones"]["features"]):
        old, new = zones[index], new_zones[index]
        parts = len(new.geoms) if new.geom_type == "MultiPolygon" else 1
        print(f"{names[index]}: {100 * (new.area / old.area - 1):+.1f}% parts={parts}")
        feature["geometry"] = round_coords(new)
    for i in range(len(new_zones)):
        for j in range(i + 1, len(new_zones)):
            overlap = new_zones[i].intersection(new_zones[j]).area
            if overlap > 1e-12:
                print(f"overlap {names[i]} / {names[j]}: {overlap}")
    PLAN.write_text(json.dumps(plan, ensure_ascii=False))
    nordvang = json.loads(NORDVANG.read_text())
    nordvang["features"][0]["geometry"] = plan["zones"]["features"][names.index("Nordvang")]["geometry"]
    NORDVANG.write_text(json.dumps(nordvang, ensure_ascii=False))


if __name__ == "__main__":
    main()
