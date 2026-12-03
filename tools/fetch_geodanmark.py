import json
import os
import pathlib
import re
import sys
import urllib.parse
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
TOKEN_FILE = REPO / "tools" / ".cache" / "dataforsyningen-token"
CACHE = REPO / "tools" / ".cache" / "geodanmark"
SERVICE = "https://api.dataforsyningen.dk/GeoDanmark60_NOHIST_GML3_DAF"
BBOX_IN_25832 = "710000,6170000,716500,6177000"


def get_token():
    token = os.environ.get("DATAFORSYNINGEN_TOKEN") or (TOKEN_FILE.read_text().strip() if TOKEN_FILE.exists() else "")
    if not token:
        raise SystemExit(f"Set DATAFORSYNINGEN_TOKEN or put the token in {TOKEN_FILE.relative_to(REPO)}")
    return token


def request(params):
    url = f"{SERVICE}?{urllib.parse.urlencode({**params, 'token': get_token()})}"
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "glostrup-trafik-site"}), timeout=120).read()


def list_layers():
    capabilities = request({"service": "WFS", "request": "GetCapabilities"}).decode()
    return re.findall(r"<(?:wfs:)?Name>([^<]+)</(?:wfs:)?Name>", capabilities)


def get_layer(layer):
    params = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": layer, "bbox": f"{BBOX_IN_25832},urn:ogc:def:crs:EPSG::25832", "outputFormat": "application/json"}
    return json.loads(request(params))


def main():
    if len(sys.argv) < 2 or sys.argv[1] == "--list":
        print("\n".join(list_layers()))
        return
    CACHE.mkdir(parents=True, exist_ok=True)
    for layer in sys.argv[1:]:
        collection = get_layer(layer)
        path = CACHE / f"{layer.replace(':', '_')}.json"
        path.write_text(json.dumps(collection))
        print(layer, len(collection.get("features", [])), "features ->", path.relative_to(REPO))


if __name__ == "__main__":
    main()
