#!/usr/bin/env python3
"""Download a Docker Hub image and unpack it into a folder, without Docker.

Used in Claude Code cloud sessions where a tool (Elmer, KiCad 10, ...)
can't be installed with apt/pip/conda but its Docker image is on Docker Hub.
The registry API (auth.docker.io, registry-1.docker.io) is reachable through
the session proxy; the unpacked folder is then used with `chroot`
(see run_in_root.sh).

    python3 pull_image.py caopensource/ca-elmerfem latest /opt/elmerroot
    python3 pull_image.py kicad/kicad 10.0.8-amd64-full /opt/kicad10root

Layers are cached in <dest>.layers/ and skipped if already complete, so an
interrupted download can be resumed by running the same command again.
Only destinations under /opt/ are accepted.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request

ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])


def fetch_json(req, tries=6):
    """GET with back-off: Docker Hub answers 429 when the anonymous pull
    limit (shared by everyone behind the same egress IP) is hit."""
    for i in range(tries):
        try:
            return json.load(urllib.request.urlopen(req))
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503) or i == tries - 1:
                raise
            wait = int(e.headers.get("Retry-After", 0) or 0) or 30 * 2 ** i
            print(f"HTTP {e.code}, retrying in {wait} s", flush=True)
            time.sleep(wait)


def token(repo):
    url = f"https://auth.docker.io/token?service=registry.docker.io&scope=repository:{repo}:pull"
    return fetch_json(url)["token"]


def get_json(repo, ref):
    req = urllib.request.Request(f"https://registry-1.docker.io/v2/{repo}/manifests/{ref}",
                                 headers={"Authorization": f"Bearer {token(repo)}", "Accept": ACCEPT})
    return fetch_json(req)


def manifest(repo, tag):
    m = get_json(repo, tag)
    if "manifests" in m:                                   # multi-platform index
        pick = next(x for x in m["manifests"]
                    if x.get("platform", {}).get("architecture") == "amd64"
                    and x.get("platform", {}).get("os") == "linux")
        m = get_json(repo, pick["digest"])
    return m


def download(repo, layers, cache):
    os.makedirs(cache, exist_ok=True)
    files = []
    for i, layer in enumerate(layers):
        f = os.path.join(cache, f"{i:02d}.tar.gz")
        if not (os.path.exists(f) and os.path.getsize(f) == layer["size"]):
            # curl follows the redirect to the blob CDN and retries on resets
            subprocess.run(["curl", "-sSL", "--retry", "5", "--retry-all-errors", "-o", f,
                            "-H", f"Authorization: Bearer {token(repo)}",
                            f"https://registry-1.docker.io/v2/{repo}/blobs/{layer['digest']}"], check=True)
        if os.path.getsize(f) != layer["size"]:
            sys.exit(f"layer {i} size mismatch, run again to resume")
        print(f"layer {i + 1}/{len(layers)}: {layer['size'] / 1e6:.0f} MB", flush=True)
        files.append(f)
    return files


def remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)


def extract(files, root):
    """Apply layers in order, honouring OCI whiteouts (.wh.<name>, .wh..wh..opq).
    Every path is resolved and must stay inside root."""
    for f in files:
        with tarfile.open(f) as t:
            keep = []
            for m in t.getmembers():
                name = os.path.normpath(m.name)
                if name.startswith(("..", "/", "dev/")) or name == "dev":
                    continue
                base, leaf = os.path.split(name)
                tdir = os.path.realpath(os.path.join(root, base))
                if not (tdir == root or tdir.startswith(root + os.sep)):
                    continue
                if leaf == ".wh..wh..opq":
                    if os.path.isdir(tdir):
                        for e in os.listdir(tdir):
                            remove(os.path.join(tdir, e))
                    continue
                if leaf.startswith(".wh."):
                    remove(os.path.join(tdir, leaf[4:]))
                    continue
                keep.append(m)
            t.extractall(root, members=keep, filter="fully_trusted")
        print("applied", os.path.basename(f), flush=True)


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    repo, tag, dest = sys.argv[1:]
    dest = os.path.realpath(dest)
    if not dest.startswith("/opt/") or dest.count("/") < 2:
        sys.exit("destination must be a folder under /opt/")
    m = manifest(repo, tag)
    total = sum(l["size"] for l in m["layers"]) / 1e9
    print(f"{repo}:{tag}: {len(m['layers'])} layers, {total:.2f} GB compressed")
    files = download(repo, m["layers"], dest + ".layers")
    os.makedirs(dest, exist_ok=True)
    extract(files, dest)
    for d in ("work", "proc"):
        os.makedirs(os.path.join(dest, d), exist_ok=True)
    if os.path.exists("/etc/resolv.conf"):
        shutil.copy("/etc/resolv.conf", os.path.join(dest, "etc", "resolv.conf"))
    print(f"done: {dest}  (delete {dest}.layers/ to free the download cache)")


if __name__ == "__main__":
    main()
