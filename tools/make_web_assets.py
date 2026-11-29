import json, math, pathlib
from PIL import Image, ImageDraw, ImageFont

REPO = pathlib.Path(__file__).resolve().parent.parent
OUT = REPO
INK = (31, 31, 31)
BLUE = (24, 95, 165)
FONT = "/System/Library/Fonts/Avenir Next.ttc"


def icon(size, pad, bg=(255, 255, 255), radius=0.0):
    s = 4
    S = size * s
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=int(radius * S), fill=bg)
    inner = S * (1 - 2 * pad)
    o = S * pad
    p = lambda x, y: (o + x * inner, o + y * inner)
    roads = [[p(-1.5, 0.86), p(2.5, 0.14)], [p(0.14, -1.5), p(0.86, 2.5)]]
    casing, fill = inner * 0.3, inner * 0.2
    for r in roads:
        d.line(r, fill=INK, width=int(casing))
    for r in roads:
        d.line(r, fill=(255, 255, 255), width=int(fill))
    cx, cy = p(0.5, 0.5)
    R = inner * 0.17
    d.ellipse([cx - R, cy - R, cx + R, cy + R], fill=(255, 255, 255))
    r = R * 0.72
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=BLUE)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(radius * S), fill=255)
    im.putalpha(Image.composite(im.getchannel("A"), mask, mask))
    return im.resize((size, size), Image.LANCZOS)


icon(512, 0.18).save(f"{OUT}/icon-512.png")
icon(192, 0.18).save(f"{OUT}/icon-192.png")
icon(180, 0.14).convert("RGB").save(f"{OUT}/apple-touch-icon.png")
icon(64, 0.0, radius=0.22).save(f"{OUT}/favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])

plan = json.load(open(f"{REPO}/data/ambitioner/hastighedsplan-2024.json"))
W, H, s = 1200, 630, 2
im = Image.new("RGB", (W * s, H * s), (255, 255, 255))
d = ImageDraw.Draw(im, "RGBA")
pts = [c for r in plan["roads"] for c in r["geometry"]]
lon0, lon1 = min(c[0] for c in pts), max(c[0] for c in pts)
lat0, lat1 = min(c[1] for c in pts), max(c[1] for c in pts)
k = math.cos(math.radians((lat0 + lat1) / 2))
scale = min((W * 0.62) / ((lon1 - lon0) * k), (H * 0.9) / (lat1 - lat0)) * s
ox = W * s - (lon1 - lon0) * k * scale - 40 * s
oy = (H * s - (lat1 - lat0) * scale) / 2
P = lambda c: (ox + (c[0] - lon0) * k * scale, oy + (lat1 - c[1]) * scale)


def mix(t):
    a = [(226, 75, 74), (239, 159, 39), (99, 153, 34)]
    i, f = (0, t * 2) if t < 0.5 else (1, (t - 0.5) * 2)
    return tuple(round(a[i][j] + (a[i + 1][j] - a[i][j]) * f) for j in range(3))


stats = {}
for r in plan["roads"]:
    if r.get("area"):
        st = stats.setdefault(r["area"], [0.0, 0.0])
        g = r["geometry"]
        km = sum(math.hypot((b[0] - a[0]) * k, b[1] - a[1]) for a, b in zip(g, g[1:]))
        st[0] += km
        st[1] += km if r["ok"] else 0
for f in plan.get("zones", {}).get("features", []):
    st = stats.get(f["properties"]["name"])
    col = mix(st[1] / st[0]) if st and st[0] else (136, 135, 128)
    ring = [P(c) for c in f["geometry"]["coordinates"][0]]
    d.polygon(ring, fill=col + (38,), outline=col + (160,))
for r in plan["roads"]:
    col = (99, 153, 34) if r["ok"] else (239, 159, 39) if r["decided"] else (226, 75, 74)
    d.line([P(c) for c in r["geometry"]], fill=col + (235,), width=int(3.2 * s), joint="curve")

d.rectangle([0, 0, 560 * s, H * s], fill=(255, 255, 255, 236))
title = ImageFont.truetype(FONT, 76 * s, index=2)
sub = ImageFont.truetype(FONT, 30 * s, index=5)
small = ImageFont.truetype(FONT, 24 * s, index=7)
x = 64 * s
d.text((x, 150 * s), "Glostrup trafik", font=title, fill=INK)
d.text((x, 262 * s), "Vejregler og hastighedsplan", font=sub, fill=(68, 68, 65))
d.text((x, 302 * s), "vej for vej, på kort", font=sub, fill=(68, 68, 65))
y = 400 * s
for col, label in [((99, 153, 34), "Opfylder planen"), ((239, 159, 39), "Besluttet"), ((226, 75, 74), "Endnu ikke 30 eller 40 km/t")]:
    d.rounded_rectangle([x, y + 10 * s, x + 34 * s, y + 20 * s], radius=4 * s, fill=col)
    d.text((x + 50 * s, y), label, font=small, fill=(68, 68, 65))
    y += 42 * s
d.text((x, H * s - 70 * s), "Offentlige data · OpenStreetMap", font=small, fill=(136, 135, 128))
im.resize((W, H), Image.LANCZOS).save(f"{OUT}/og-image.png", optimize=True)
