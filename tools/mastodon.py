#!/usr/bin/env python3
"""Post a waypoint to Mastodon.

The access token and instance live in the macOS Keychain, never in this repo:

    security add-generic-password -s rim-to-core-mastodon -a <instance> -w

(<instance> is the host only, e.g. mastodon.social; the command prompts for
the token.)

Usage:
    python3 tools/mastodon.py check            # confirm the token works
    python3 tools/mastodon.py draft 61         # write/show the draft post
    python3 tools/mastodon.py post 61          # dry run: show what would go
    python3 tools/mastodon.py post 61 --yes    # actually publish

Drafts are kept in originals/posts/wpNN.txt (git-ignored) so they can be
edited before posting. Images are the site's published copies (resized,
metadata stripped), each with alt text built from waypoints.json.
"""
import argparse
import json
import mimetypes
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://rimtocore.pelicanism.com"
KEYCHAIN_SERVICE = "rim-to-core-mastodon"
POSTS = ROOT / "originals" / "posts"
LIMIT = 500          # default Mastodon character limit
URL_LEN = 23         # Mastodon counts every link as 23 characters
MAX_IMAGES = 4
MEDIA_ORDER = ("ground", "flight", "scan", "upgrade")


def credentials():
    try:
        out = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-g"],
            capture_output=True, text=True, check=True)
    except subprocess.CalledProcessError:
        sys.exit(f"No Keychain item '{KEYCHAIN_SERVICE}'. See the top of this file.")
    instance = re.search(r'"acct"<blob>="([^"]*)"', out.stdout).group(1)
    token = subprocess.run(
        ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
        capture_output=True, text=True, check=True).stdout.strip()
    instance = re.sub(r"^https?://", "", instance).strip("/")
    return instance, token


def api(instance, token, method, path, data=None, files=None, headers=None):
    url = f"https://{instance}{path}"
    hdrs = {"Authorization": f"Bearer {token}", "User-Agent": "rim-to-core-poster"}
    hdrs.update(headers or {})
    body = None
    if files:
        boundary = uuid.uuid4().hex
        parts = []
        for k, v in (data or []):
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"'
                         f'\r\n\r\n{v}\r\n'.encode())
        for k, path_ in files:
            ctype = mimetypes.guess_type(str(path_))[0] or "application/octet-stream"
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; '
                         f'filename="{path_.name}"\r\nContent-Type: {ctype}\r\n\r\n'.encode()
                         + path_.read_bytes() + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        body = b"".join(parts)
        hdrs["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif data is not None:
        body = json.dumps(data).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        sys.exit(f"{method} {path} failed: {e.code} {e.read().decode(errors='replace')[:300]}")


def waypoint(n):
    for w in json.loads((ROOT / "waypoints.json").read_text()):
        if w["wp"] == n:
            return w
    sys.exit(f"Waypoint {n} is not in waypoints.json")


def fmt_glyphs(g):
    return f"{g[:4]} {g[4:8]} {g[8:]}"


def default_draft(w):
    s = w["s_class"]
    found = w["found"]
    shape = {"horizontal": "flat wings", "x-type": "swept-back wings",
             "folding": "a folding top", "boxed": "a boxed carriage",
             "upright": "upright wings"}.get(w.get("structure"), "")
    look = " with ".join(x for x in (w.get("main_colour", "").lower(), shape) if x)
    lines = [
        f"Rim to Core, waypoint {w['wp']}: {w['system']}",
        f"{w['ly_from_core']:,} LY from the core ({w['jump_ly']:,} LY jump)",
        "",
        f"Crashed Sentinel Interceptor{', ' + look if look else ''}. "
        + (f"Found as {w['notes'][9:-1]}, " if w.get("notes", "") and w["notes"].startswith("Found as ") else "Found ")
        + (f"{found['class']}-class, " if found.get("class") else "")
        + f"rebuilt to S-class as {s['name']}.",
    ]
    if w.get("supercharged"):
        lines.append(f"Supercharged slots: {w['supercharged']}.")
    lines += [
        "",
        f"Glyphs: {fmt_glyphs(w['glyphs'])}",
        f"Planet coords: {w['planet_coords']}" if w.get("planet_coords") else None,
        "",
        f"{SITE}/wp{w['wp']}/",
        "",
        "#NoMansSky #NMS #Interceptor #RimToCore",
    ]
    return "\n".join(l for l in lines if l is not None) + "\n"


def post_length(text):
    return len(re.sub(r"https?://\S+", "x" * URL_LEN, text))


def alt_text(w, shot):
    colour = (w.get("main_colour") or "").lower()
    desc = f"{colour} Sentinel Interceptor" if colour else "Sentinel Interceptor"
    ship = f"{w['s_class']['name']}, {'an' if desc[0] in 'aeiou' else 'a'} {desc}"
    return {
        "ground": f"{ship}, crashed on a planet in the {w['system']} system.",
        "flight": f"{ship}, in flight after repair.",
        "upgrade": f"Starship screen for {w['s_class']['name']}: S-class, damage "
                   f"{w['s_class']['damage']}, shield {w['s_class']['shield']}, hyperdrive "
                   f"{w['s_class']['hyperdrive']} LY, manoeuvrability {w['s_class']['manoeuvrability']}.",
        "scan": f"Analysis-visor scan of the wreck before repair: "
                + (f"{w['notes'][9:-1]}, " if (w.get("notes") or "").startswith("Found as ") else "")
                + (f"{w['found']['class']}-class " if w["found"].get("class") else "")
                + f"Sentinel Interceptor on a planet in the {w['system']} system.",
        "top": f"{ship}, seen from above.",
        "hangar": f"{ship}, parked in a freighter hangar.",
    }.get(shot, f"{ship}.")


def original(n, shot):
    """The original file the manifest maps to this waypoint's shot, if any."""
    import csv
    with open(ROOT / "manifest.csv", newline="") as f:
        for r in csv.DictReader(f):
            if r["wp"].strip() == str(n) and r["shot"].strip() == shot:
                path = ROOT / "originals" / r["original"].strip()
                return path if path.exists() else None
    return None


def images(w, tmp):
    """Ground, flight, scan, upgrade (Mastodon allows four).

    Published shots use the site's copies; the scan is not on the site, so it
    is resized and stripped of metadata the same way the build does it.
    """
    n = w["wp"]
    out = []
    for shot in MEDIA_ORDER:
        site_copy = ROOT / f"wp{n}" / f"wp{n}_{shot}.jpg"
        if site_copy.exists():
            out.append((shot, site_copy))
            continue
        source = original(n, shot)
        if source:
            sys.path.insert(0, str(ROOT / "tools"))
            import build
            dest = Path(tmp) / f"wp{n}_{shot}.jpg"
            build.process(source, dest)
            out.append((shot, dest))
    return out[:MAX_IMAGES]


def draft_path(n):
    return POSTS / f"wp{n}.txt"


def cmd_check(_):
    instance, token = credentials()
    _, me = api(instance, token, "GET", "/api/v1/accounts/verify_credentials")
    print(f"OK: signed in as @{me['acct']} on {instance}")


def cmd_draft(a):
    w = waypoint(a.wp)
    p = draft_path(a.wp)
    if not p.exists() or a.fresh:
        POSTS.mkdir(parents=True, exist_ok=True)
        p.write_text(default_draft(w))
    text = p.read_text()
    print(text)
    print(f"[{post_length(text)}/{LIMIT} characters] {p.relative_to(ROOT)}")


def cmd_post(a):
    w = waypoint(a.wp)
    p = draft_path(a.wp)
    if not p.exists():
        sys.exit(f"No draft yet. Run: python3 tools/mastodon.py draft {a.wp}")
    text = p.read_text().strip()
    n = post_length(text)
    if n > LIMIT:
        sys.exit(f"Draft is {n} characters; the limit is {LIMIT}. Edit {p}.")
    with tempfile.TemporaryDirectory() as tmp:
        publish(a, w, p, text, n, images(w, tmp))


def publish(a, w, p, text, n, imgs):
    print(text, "\n")
    for shot, path in imgs:
        shown = path.relative_to(ROOT) if ROOT in path.parents else f"{path.name} (made from the original)"
        print(f"  image: {shown}  alt: {alt_text(w, shot)}")
    if not a.yes:
        print(f"\nDry run ({n}/{LIMIT} characters). Add --yes to publish ({a.visibility}).")
        return
    done = POSTS / f"wp{a.wp}.posted"
    if done.exists():
        sys.exit(f"Already posted: {done.read_text().strip()}")
    instance, token = credentials()
    media_ids = []
    for shot, path in imgs:
        status, m = api(instance, token, "POST", "/api/v2/media",
                        data=[("description", alt_text(w, shot))], files=[("file", path)])
        for _ in range(30):
            if m.get("url"):
                break
            time.sleep(2)
            _, m = api(instance, token, "GET", f"/api/v1/media/{m['id']}")
        media_ids.append(m["id"])
    _, st = api(instance, token, "POST", "/api/v1/statuses",
                data={"status": text, "media_ids": media_ids,
                      "visibility": a.visibility, "language": "en"},
                headers={"Idempotency-Key": f"rim-to-core-wp{a.wp}"})
    print(f"\nPosted: {st['url']}")
    (POSTS / f"wp{a.wp}.posted").write_text(st["url"] + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    d = sub.add_parser("draft"); d.add_argument("wp", type=int)
    d.add_argument("--fresh", action="store_true", help="overwrite an existing draft")
    d.set_defaults(fn=cmd_draft)
    p = sub.add_parser("post"); p.add_argument("wp", type=int)
    p.add_argument("--yes", action="store_true", help="really publish")
    p.add_argument("--visibility", default="public",
                   choices=["public", "unlisted", "private", "direct"])
    p.set_defaults(fn=cmd_post)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
