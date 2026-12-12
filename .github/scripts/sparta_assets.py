"""Put the SPARTA that comes with KiTherm into a release's assets.

    python .github/scripts/sparta_assets.py dist/

Downloads every file pinned in kitherm/fetch.py (SPARTA_SHA256: the wheels
for macOS, Windows and Linux, and the matching source, sparta_solver-X.tar.gz)
from PyPI, refuses any whose sha256 differs, and copies SPARTA's licence and
notices (kitherm/licenses/sparta/) beside them as SPARTA-*. KiTherm fetches
its wheel from these assets (fetch.py); the source and the licence are there
because SPARTA is AGPL-3.0-or-later.
"""
import hashlib
import json
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from kitherm import fetch  # noqa: E402


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    name, ver = fetch.PINS["sparta"]
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{ver}/json", timeout=60) as r:
        urls = {u["filename"]: u["url"] for u in json.load(r)["urls"]}
    for fname, sha in fetch.SPARTA_SHA256.items():
        if fname not in urls:
            sys.exit(f"{fname} is not on PyPI ({name} {ver})")
        with urllib.request.urlopen(urls[fname], timeout=120) as r:
            data = r.read()
        got = hashlib.sha256(data).hexdigest()
        if got != sha:
            sys.exit(f"{fname}: sha256 {got} is not the pinned {sha}")
        (out / fname).write_bytes(data)
        print(f"{fname}  {len(data) / 1e6:.1f} MB  sha256 ok")
    for f in sorted(fetch.SPARTA_LICENSES.iterdir()):
        if f.is_file():
            shutil.copy2(f, out / ("SPARTA-" + f.name))
            print(f"SPARTA-{f.name}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "dist"))
