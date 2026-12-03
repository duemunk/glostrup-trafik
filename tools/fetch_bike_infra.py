import datetime
import heapq
import json
import math
import pathlib
import sys
import urllib.parse
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
OUT = REPO / "data" / "cykel" / "infrastruktur.json"
BBOX = (55.655, 12.365, 55.712, 12.432)
MAIN_ROADS = {"primary", "secondary", "tertiary", "primary_link", "secondary_link", "tertiary_link", "unclassified"}
NOT_ROUTABLE = {"motorway", "motorway_link", "trunk", "trunk_link", "steps", "proposed", "construction", "raceway", "bus_guideway", "platform", "corridor", "elevator"}
INFRA = {"sti", "bane", "cykelgade"}
JUNCTION_GAP_IN_M = 30
MAX_GAP_IN_M = 300
MIN_ISLAND_IN_KM = 0.2
GAP_COUNT = 15
SHORT_RESIDENTIAL_IN_M = 100
QUERY = f"""[out:json][timeout:90];
way["highway"]({BBOX[0]},{BBOX[1]},{BBOX[2]},{BBOX[3]});
out body geom;"""
MAX_DATA_AGE = datetime.timedelta(minutes=30)
ENDPOINTS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter", "https://overpass.kumi.systems/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]


CACHE = REPO / "tools" / ".cache" / "overpass-highways.json"


def get_elements():
    if "--cached" in sys.argv and CACHE.exists():
        return json.loads(CACHE.read_text())
    elements = request_elements()
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(elements))
    return elements


def request_elements():
    data = urllib.parse.urlencode({"data": QUERY}).encode()
    errors = []
    for endpoint in ENDPOINTS:
        request = urllib.request.Request(endpoint, data=data, headers={"User-Agent": "glostrup-trafik-site"})
        try:
            response = urllib.request.urlopen(request, timeout=120)
        except OSError as error:
            errors.append(f"{endpoint}: {error}")
        else:
            try:
                payload = json.load(response)
            except ValueError as error:
                errors.append(f"{endpoint}: {error}")
                continue
            base = payload.get("osm3s", {}).get("timestamp_osm_base", "")
            age = datetime.datetime.now(datetime.UTC) - datetime.datetime.fromisoformat(base.replace("Z", "+00:00"))
            if age <= MAX_DATA_AGE:
                print(f"{endpoint}: OSM data from {base}")
                return payload["elements"]
            errors.append(f"{endpoint}: data from {base} is {age} old")
    raise SystemExit("\n".join(errors))


def side_values(tags):
    keys = ["cycleway", "cycleway:both", "cycleway:left", "cycleway:right"]
    return {tags[k] for k in keys if k in tags}


def classify(tags):
    highway = tags.get("highway")
    if highway in NOT_ROUTABLE or tags.get("access") in {"private", "no"}:
        return None
    if highway == "cycleway":
        return "sti"
    if highway in {"path", "footway", "track", "bridleway", "pedestrian"}:
        if tags.get("bicycle") == "designated":
            return "sti"
        return None
    sides = side_values(tags)
    if "track" in sides:
        return "sti"
    if sides & {"lane", "shared_busway"}:
        return "bane"
    if "separate" in sides:
        return None
    if tags.get("bicycle_road") == "yes" or tags.get("cyclestreet") == "yes":
        return "cykelgade"
    if highway in MAIN_ROADS:
        return "ingen"
    return None


PLAN = REPO / "data" / "ambitioner" / "hastighedsplan-2024.json"


def get_municipality_ring():
    plan = json.loads(PLAN.read_text())
    return plan["areas"]["features"][0]["geometry"]["coordinates"][0]


def is_inside(point, ring):
    x, y = point
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


def is_way_inside(coords, ring):
    return any(is_inside(c, ring) for c in coords)


def distance_in_m(a, b):
    dx = math.radians(b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2))
    dy = math.radians(b[1] - a[1])
    return 6371000.0 * math.hypot(dx, dy)


def length_in_m(coords):
    return sum(distance_in_m(a, b) for a, b in zip(coords, coords[1:]))


def find(parent, x):
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def union(parent, a, b):
    parent[find(parent, a)] = find(parent, b)


def is_quiet_connector(tags, coords):
    highway = tags.get("highway")
    if tags.get("bicycle") == "no" or tags.get("access") in {"private", "no"}:
        return False
    if highway == "living_street" or tags.get("service") == "emergency_access":
        return True
    if highway == "service" and tags.get("service") in {None, "alley"}:
        return True
    if highway in {"path", "footway", "pedestrian", "track"} and tags.get("bicycle") in {"yes", "permissive"}:
        return True
    return highway == "residential" and length_in_m(coords) <= SHORT_RESIDENTIAL_IN_M


def build_graph(elements):
    coord_by_node = {}
    edges_by_node = {}
    for element in elements:
        tags = element.get("tags", {})
        if tags.get("highway") in NOT_ROUTABLE or tags.get("bicycle") == "no" or tags.get("access") in {"private", "no"}:
            continue
        nodes = element.get("nodes", [])
        coords = [(p["lon"], p["lat"]) for p in element.get("geometry", [])]
        if len(nodes) != len(coords):
            continue
        for node, coord in zip(nodes, coords):
            coord_by_node[node] = coord
        for a, b in zip(nodes, nodes[1:]):
            d = distance_in_m(coord_by_node[a], coord_by_node[b])
            edges_by_node.setdefault(a, []).append((b, d))
            edges_by_node.setdefault(b, []).append((a, d))
    return coord_by_node, edges_by_node


def find_paths_to_other_islands(start_nodes, island_by_node, own, edges_by_node, limit_in_m):
    best_by_island = {}
    dist = {n: 0.0 for n in start_nodes}
    prev = {}
    heap = [(0.0, n) for n in start_nodes]
    heapq.heapify(heap)
    while heap:
        d, node = heapq.heappop(heap)
        if d > dist.get(node, math.inf):
            continue
        other = island_by_node.get(node)
        if other is not None and other != own:
            if other not in best_by_island:
                path = [node]
                while path[-1] in prev:
                    path.append(prev[path[-1]])
                best_by_island[other] = (d, path)
            continue
        for neighbour, w in edges_by_node.get(node, []):
            nd = d + w
            if nd <= limit_in_m and nd < dist.get(neighbour, math.inf):
                dist[neighbour] = nd
                prev[neighbour] = node
                heapq.heappush(heap, (nd, neighbour))
    return best_by_island


def assign_islands(infra_ways, edges_by_node):
    parent = {}
    for way in infra_ways:
        for n in way["nodes"]:
            parent.setdefault(n, n)
        for a, b in zip(way["nodes"], way["nodes"][1:]):
            union(parent, a, b)
    island_by_node = {n: find(parent, n) for n in parent}
    nodes_by_island = {}
    for n, i in island_by_node.items():
        nodes_by_island.setdefault(i, []).append(n)
    for island, nodes in nodes_by_island.items():
        for other, (d, _) in find_paths_to_other_islands(nodes, island_by_node, island, edges_by_node, JUNCTION_GAP_IN_M).items():
            union(parent, island, other)
    return {n: find(parent, n) for n in parent}


def main():
    elements = get_elements()
    ring = get_municipality_ring()
    coord_by_node, edges_by_node = build_graph(elements)
    ways = []
    for element in elements:
        tags = element.get("tags", {})
        bike_class = classify(tags)
        if bike_class is None or "geometry" not in element:
            continue
        coords = [[p["lon"], p["lat"]] for p in element["geometry"]]
        ways.append({"c": bike_class, "coords": coords, "id": element["id"], "n": tags.get("name", ""), "nodes": element["nodes"]})
    infra_ways = [w for w in ways if w["c"] in INFRA]
    connector_ways = [
        {"nodes": e["nodes"]}
        for e in elements
        if "geometry" in e and is_quiet_connector(e.get("tags", {}), [[p["lon"], p["lat"]] for p in e["geometry"]])
    ]
    island_by_node = assign_islands(infra_ways + connector_ways, edges_by_node)

    km_by_island = {}
    for way in infra_ways:
        island = island_by_node[way["nodes"][0]]
        way["island"] = island
        if not is_way_inside(way["coords"], ring):
            continue
        km_by_island[island] = km_by_island.get(island, 0.0) + length_in_m(way["coords"]) / 1000
    ranked = sorted(km_by_island, key=lambda i: -km_by_island[i])
    number_by_island = {island: number for number, island in enumerate(ranked, start=1)}

    nodes_by_island = {}
    for n, i in island_by_node.items():
        nodes_by_island.setdefault(i, []).append(n)
    best_by_pair = {}
    number_by_island.update({i: 0 for i in set(island_by_node.values()) if i not in number_by_island})
    for island in ranked:
        if km_by_island[island] < MIN_ISLAND_IN_KM:
            continue
        reached = find_paths_to_other_islands(nodes_by_island[island], island_by_node, island, edges_by_node, MAX_GAP_IN_M)
        for other, (d, path) in reached.items():
            if km_by_island.get(other, 0.0) < MIN_ISLAND_IN_KM:
                continue
            if not is_inside(coord_by_node[path[len(path) // 2]], ring):
                continue
            pair = tuple(sorted((number_by_island[island], number_by_island[other])))
            if pair not in best_by_pair or d < best_by_pair[pair][0]:
                best_by_pair[pair] = (d, path)

    gaps = []
    for (a, b), (d, path) in best_by_pair.items():
        gain_in_km = min(km_by_island[ranked[a - 1]], km_by_island[ranked[b - 1]])
        coords = [[round(coord_by_node[n][0], 5), round(coord_by_node[n][1], 5)] for n in path]
        gaps.append({"a": a, "b": b, "g": coords, "gain_km": round(gain_in_km, 2), "m": round(d)})
    gaps.sort(key=lambda g: -g["gain_km"] / max(g["m"], 1))
    gaps = gaps[:GAP_COUNT]
    for rank, gap in enumerate(gaps, start=1):
        gap["rank"] = rank

    km_by_class = {}
    features = []
    for way in ways:
        if not is_way_inside(way["coords"], ring):
            continue
        km_by_class[way["c"]] = km_by_class.get(way["c"], 0.0) + length_in_m(way["coords"]) / 1000
        feature = {"c": way["c"], "g": [[round(x, 5), round(y, 5)] for x, y in way["coords"]], "id": way["id"], "n": way["n"]}
        if number_by_island.get(way.get("island")):
            feature["i"] = number_by_island[way["island"]]
        features.append(feature)
    payload = {
        "features": features,
        "fetched": datetime.date.today().isoformat(),
        "gaps": gaps,
        "islands": [{"km": round(km_by_island[i], 2), "n": number_by_island[i]} for i in ranked if km_by_island[i] >= MIN_ISLAND_IN_KM],
        "km_by_class": {k: round(v, 2) for k, v in sorted(km_by_class.items())},
        "source": "OpenStreetMap",
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    print(OUT.relative_to(REPO), len(features), "ways", payload["km_by_class"])
    print("islands >= 0.2 km:", [(i["n"], i["km"]) for i in payload["islands"]][:12], "count", len(payload["islands"]))
    for gap in gaps:
        print("gap", gap["rank"], gap["m"], "m joins", gap["a"], gap["b"], "gain", gap["gain_km"], gap["g"][len(gap["g"]) // 2])


if __name__ == "__main__":
    main()
