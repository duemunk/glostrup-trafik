import datetime
import json
import math
import pathlib
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
PLAN = REPO / "data" / "ambitioner" / "hastighedsplan-2024.json"
BATCH = 150


def get_tags_by_way(ids):
    tags_by_way = {}
    for start in range(0, len(ids), BATCH):
        url = "https://api.openstreetmap.org/api/0.6/ways.json?ways=" + ",".join(map(str, ids[start : start + BATCH]))
        request = urllib.request.Request(url, headers={"User-Agent": "glostrup-trafik-site"})
        for element in json.load(urllib.request.urlopen(request, timeout=60))["elements"]:
            tags_by_way[element["id"]] = element.get("tags", {})
    return tags_by_way


def parse_maxspeed(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def length_in_km(coords):
    total = 0.0
    for (x1, y1), (x2, y2) in zip(coords, coords[1:]):
        dx = math.radians(x2 - x1) * math.cos(math.radians((y1 + y2) / 2))
        dy = math.radians(y2 - y1)
        total += 6371.0 * math.hypot(dx, dy)
    return total


def main():
    plan = json.loads(PLAN.read_text())
    tags_by_way = get_tags_by_way([road["id"] for road in plan["roads"]])
    delta_in_km = 0.0
    for road in plan["roads"]:
        if road["id"] not in tags_by_way:
            continue
        maxspeed = parse_maxspeed(tags_by_way[road["id"]].get("maxspeed"))
        if maxspeed == road.get("maxspeed"):
            continue
        ok = maxspeed is not None and maxspeed <= road["target_kmh"]
        print(f"{road['name']}: way {road['id']} {road.get('maxspeed')} -> {maxspeed}")
        if ok != road["ok"]:
            delta_in_km += length_in_km(road["geometry"]) * (1 if ok else -1)
        road["maxspeed"] = maxspeed
        road["ok"] = ok
    last = plan["series"][-1]
    today = datetime.date.today().isoformat()
    km_ok = round(last["km_ok"] + delta_in_km, 2)
    if km_ok != last["km_ok"]:
        entry = {"date": today, "km_ok": km_ok, "km_total": last["km_total"]}
        if last["date"] == today:
            plan["series"][-1] = entry
        else:
            plan["series"].append(entry)
    PLAN.write_text(json.dumps(plan, ensure_ascii=False))
    print(f"km_ok {last['km_ok']} -> {km_ok} of {last['km_total']}")


if __name__ == "__main__":
    main()
