#!/usr/bin/env python3
"""Post a waypoint to Mastodon.

The access token and instance live in the macOS Keychain, never in this repo:

    security add-generic-password -s rim-to-core-mastodon -a <instance> -w

(<instance> is the host only, e.g. mastodon.social; the command prompts for
the token.)

Usage:
    python3 tools/mastodon.py check            # confirm the token works
    python3 tools/mastodon.py draft 61         # write/show the draft post
    python3 tools/mastodon.py post 63 64 65        # dry run: show the plan
    python3 tools/mastodon.py post 63 64 65 --yes  # publish / schedule them
    python3 tools/mastodon.py queue                # list scheduled posts

Several waypoints go out oldest first, at most one an hour: the first posts
straight away if the account hasn't posted in the last hour, and the rest
are scheduled on Mastodon an hour apart (after anything already queued).

Instagram posts are made in the browser, not by this script; the record of
each one is originals/posts/wpNN.instagram.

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
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://rimtocore.pelicanism.com"
KEYCHAIN_SERVICE = "rim-to-core-mastodon"
POSTS = ROOT / "originals" / "posts"
LIMIT = 500          # default Mastodon character limit
URL_LEN = 23         # Mastodon counts every link as 23 characters
MAX_IMAGES = 4
GAP = timedelta(hours=1)          # never more than one post an hour
MIN_LEAD = timedelta(minutes=6)   # Mastodon needs scheduled times 5+ min ahead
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
    from build import load_waypoints  # same checks, and works out each jump
    for w in load_waypoints():
        if w["wp"] == n:
            return w
    sys.exit(f"Waypoint {n} is not in waypoints.json")


def fmt_glyphs(g):
    return f"{g[:4]} {g[4:8]} {g[8:]}"


DOTS = {"orange": "🟠", "black": "⚫", "blue": "🔵", "green": "🟢", "teal": "🟢",
        "mint": "🟢", "red": "🔴", "yellow": "🟡", "white": "⚪", "purple": "🟣",
        "pink": "🩷", "brown": "🟤"}
HASHTAGS = "#NoMansSky #NMS #NMSInterceptor #RimToCore #SentinelInterceptor"


def colour_line(w):
    """'Orange and black Interceptor with … 🟠⚫🟢, a glowing red …' from the colours note."""
    parts = [p.strip() for p in (w.get("colours") or "").split(",") if p.strip()]
    if not parts:
        return f"{w.get('main_colour', '')} Interceptor".strip()
    first = parts[0]
    lead, _, rest = first.partition(" with ")
    head = f"{lead[0].upper()}{lead[1:]} Interceptor" + (f" with {rest}" if rest else "")
    dots = []
    for word in re.findall(r"[a-z]+", first.lower()):
        d = DOTS.get(word)
        if d and d not in dots:
            dots.append(d)
    head += f" {''.join(dots)}" if dots else ""
    tail = parts[1:]
    if not tail:
        return head
    tail[0] = re.sub(r"^(glowing)", r"a \1", tail[0])
    joined = ", ".join(tail[:-1]) + (" and " if len(tail) > 1 else "") + tail[-1]
    return f"{head}, {joined}"


def default_draft(w, link=True):
    """Same layout as the Instagram posts, plus the site link for Mastodon."""
    found = w["found"]
    found_txt = (f"Salvaged {found['class']}-class ({found['slots']}), upgraded to S."
                 if found.get("class") else "Salvaged and upgraded to S.")
    coords = f" | {w['planet_coords']}" if w.get("planet_coords") else ""
    lines = [
        f"Rim to Core – Waypoint {w['wp']} 🛸",
        "",
        colour_line(w),
        "",
        found_txt,
        "",
        f"📍 Euclid Galaxy | {w['system']}{coords}",
        f"🔣 Planet glyphs: {fmt_glyphs(w['glyphs'])}",
        f"🌌 {w['ly_from_core']:,} LY from the galactic core ({w['jump_ly']:,} LY closer)",
        "",
    ]
    if link:
        lines += [f"{SITE}/wp{w['wp']}/", ""]
    lines.append(HASHTAGS)
    return "\n".join(lines) + "\n"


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
        "flight2": f"{ship}, in flight"
                   + (f", {w['labels']['flight2'][0].lower()}{w['labels']['flight2'][1:]}"
                      if w.get("labels", {}).get("flight2") else "") + ".",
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


def media_order(n):
    """The shots for this waypoint's post: originals/posts/wpNN.media if set."""
    f = POSTS / f"wp{n}.media"
    return tuple(f.read_text().split()) if f.exists() else MEDIA_ORDER


def images(w, tmp):
    """Ground, flight, scan, upgrade by default (Mastodon allows four).

    Published shots use the site's copies; the scan is not on the site, so it
    is resized and stripped of metadata the same way the build does it.
    """
    n = w["wp"]
    out = []
    for shot in media_order(n):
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
    if a.media:
        shots = a.media.replace(",", " ").split()
        if len(shots) > MAX_IMAGES:
            sys.exit(f"At most {MAX_IMAGES} images.")
        (POSTS / f"wp{a.wp}.media").write_text(" ".join(shots) + "\n")
        print("Images:", ", ".join(shots))
    if a.instagram:
        ig = POSTS / f"wp{a.wp}.caption.txt"
        ig.write_text(re.sub(r"\n?https?://\S+\n", "", text))
        print(f"Instagram caption (no link): {ig.relative_to(ROOT)}")
    print(f"[{post_length(text)}/{LIMIT} characters] {p.relative_to(ROOT)}")


def parse_time(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def scheduled_records():
    """(waypoint, time) for every post this script has scheduled.

    Kept in originals/posts/wpNN.posted, so the token needs no read access to
    the scheduled-posts list. A post deleted by hand only makes later slots
    later, never closer together.
    """
    out = []
    for f in POSTS.glob("wp*.posted"):
        t = re.search(r"at (\d{4}-\d\d-\d\dT[\d:]+Z)", f.read_text())
        if t:
            out.append((int(re.sub(r"\D", "", f.stem)), parse_time(t.group(1))))
    return out


def busy_times(instance, token):
    """When the account last posted publicly, plus everything already scheduled."""
    _, me = api(instance, token, "GET", "/api/v1/accounts/verify_credentials")
    req = urllib.request.Request(
        f"https://{instance}/api/v1/accounts/{me['id']}/statuses?limit=1&exclude_replies=true",
        headers={"User-Agent": "rim-to-core-poster"})
    with urllib.request.urlopen(req, timeout=30) as r:
        latest = json.loads(r.read())
    return [parse_time(s["created_at"]) for s in latest] + [t for _, t in scheduled_records()]


def next_slot(taken, now):
    """The earliest time at least GAP after every post already made or queued."""
    slot = max([now] + [t + GAP for t in taken])
    if slot > now and slot < now + MIN_LEAD:
        slot = now + MIN_LEAD     # Mastodon only schedules 5+ minutes ahead
    return slot


def cmd_post(a):
    wps = sorted(set(a.wp))
    drafts = []
    for n in wps:
        p = draft_path(n)
        if not p.exists():
            sys.exit(f"No draft for WP{n}. Run: python3 tools/mastodon.py draft {n}")
        done = POSTS / f"wp{n}.posted"
        if done.exists():
            print(f"WP{n}: skipped, already done ({done.read_text().strip()})")
            continue
        text = p.read_text().strip()
        if post_length(text) > LIMIT:
            sys.exit(f"WP{n} draft is {post_length(text)} characters; the limit is {LIMIT}.")
        drafts.append((n, text))
    if not drafts:
        return
    instance, token = credentials()
    taken = busy_times(instance, token)
    now = datetime.now(timezone.utc)
    for n, text in drafts:
        slot = next_slot(taken, now)
        taken.append(slot)
        when = "now" if slot <= now else slot.astimezone().strftime("%a %d %b %H:%M")
        w = waypoint(n)
        with tempfile.TemporaryDirectory() as tmp:
            publish(a, w, text, images(w, tmp), slot if slot > now else None,
                    instance, token, when)


def publish(a, w, text, imgs, schedule_at, instance, token, when):
    n = w["wp"]
    print(f"=== WP{n}: {when} ({post_length(text)}/{LIMIT} characters) ===")
    print(text, "\n")
    for shot, path in imgs:
        shown = path.relative_to(ROOT) if ROOT in path.parents else f"{path.name} (made from the original)"
        print(f"  image: {shown}  alt: {alt_text(w, shot)}")
    print()
    if not a.yes:
        print("  Dry run. Add --yes to publish.\n")
        return
    media_ids = []
    for shot, path in imgs:
        _, m = api(instance, token, "POST", "/api/v2/media",
                   data=[("description", alt_text(w, shot))], files=[("file", path)])
        for _ in range(30):
            if m.get("url"):
                break
            time.sleep(2)
            _, m = api(instance, token, "GET", f"/api/v1/media/{m['id']}")
        media_ids.append(m["id"])
    body = {"status": text, "media_ids": media_ids,
            "visibility": a.visibility, "language": "en"}
    if schedule_at:
        body["scheduled_at"] = schedule_at.isoformat().replace("+00:00", "Z")
    _, st = api(instance, token, "POST", "/api/v1/statuses", data=body,
                headers={"Idempotency-Key": f"rim-to-core-wp{n}"})
    if schedule_at:
        iso = schedule_at.strftime("%Y-%m-%dT%H:%M:%SZ")
        record = f"scheduled for {when}, at {iso} (scheduled status {st['id']})"
    else:
        record = st["url"]
    print(f"  WP{n}: {record}\n")
    (POSTS / f"wp{n}.posted").write_text(record + "\n")


def cmd_queue(_):
    now = datetime.now(timezone.utc)
    queued = sorted((t, n) for n, t in scheduled_records() if t > now)
    if not queued:
        print("Nothing scheduled.")
    for t, n in queued:
        print(t.astimezone().strftime("%a %d %b %H:%M"), f"  WP{n}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    d = sub.add_parser("draft"); d.add_argument("wp", type=int)
    d.add_argument("--fresh", action="store_true", help="overwrite an existing draft")
    d.add_argument("--media", help="shots to attach, e.g. ground,flight2,scan,upgrade")
    d.add_argument("--instagram", action="store_true",
                   help="also write the caption without the link, for Instagram")
    d.set_defaults(fn=cmd_draft)
    p = sub.add_parser("post"); p.add_argument("wp", type=int, nargs="+")
    p.add_argument("--yes", action="store_true", help="really publish or schedule")
    p.add_argument("--visibility", default="public",
                   choices=["public", "unlisted", "private", "direct"])
    p.set_defaults(fn=cmd_post)
    sub.add_parser("queue", help="list scheduled posts").set_defaults(fn=cmd_queue)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
