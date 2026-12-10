#!/usr/bin/env python3
"""Build published images and READMEs for every waypoint.

usage: build.py --manifest PATH --originals DIR

The manifest and originals live outside this repo. Manifest columns:
original,wp,shot,publish

Images use macOS `sips`. Every output has its metadata stripped.

Each waypoint's jump is worked out from the distances, and its date (for the
feed) from the commit that first added its page, so neither is typed by hand.
"""
import argparse
import csv
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = "https://rimtocore.pelicanism.com"
WIDTH = 1600
QUALITY = 68
THUMB_WIDTH = 640
THUMB_QUALITY = 60

# Which shot leads a waypoint, best first.
HERO_ORDER = ("top", "ground", "flight", "hangar", "thrusters", "upgrade")
SHOT_LABELS = {
    "top": "Best shot",
    "ground": "On the ground",
    "flight": "In flight",
    "hangar": "In the hangar",
    "thrusters": "Thrusters",
    "upgrade": "S-class",
    "flight2": "In flight",
    "scan": "Wreck as found, scanned",
    "front": "In the hangar, from the front",
    "overhead": "In the hangar, from above",
    "map": "System map",
    "extra1": "Extra shot",
    "extra2": "Extra shot",
}
GLYPH_NAMES = dict(zip("0123456789ABCDEF", (
    "Sunset", "Bird", "Face", "Diplo", "Eclipse", "Balloon", "Boat", "Bug",
    "Dragonfly", "Galaxy", "Voxel", "Fish", "Tent", "Rocket", "Tree", "Atlas",
)))
GLYPH_NAMES["?"] = "Unknown"
UNKNOWN_PLANET_NOTE = "First glyph (the planet) is unknown: no ground shot at this stop."
HIGHLIGHT_LABEL = "Best find so far"
GTM_ID = "GTM-WTL7LBSL"
SOCIAL_LINKS = (
    ("Instagram", "https://www.instagram.com/rimtocore/"),
    ("Mastodon", "https://mastodon.social/@rimtocore"),
)
KOFI_URL = "https://ko-fi.com/pelicanism"
TIP_REASON = "Every tip helps me keep hunting Sentinel ships toward the core. A$1 is plenty."
TIP_EASE = "Optional, takes a few seconds, no sign-up needed."
# Ship stats page. Colours are each ship's main hull colour, judged from its
# screenshots; structures group the community part names by visible top shape.
COLOURS = (
    ("Orange", "#e8793a"), ("Black", "#6b7080"), ("Green", "#4caf7a"), ("Yellow", "#e9c440"),
    ("Red", "#d9534f"), ("White", "#e9e6df"), ("Blue", "#4a7fd6"), ("Pink", "#e58fb6"), ("Gray", "#9a9ea8"),
)
STRUCTURES = (
    ("horizontal", "Flat blades", "Horizontal (I-Wing)"),
    ("x-type", "Swept-back blades", "Vertical X-Type (X-Wing Rear)"),
    ("folding", "Turbine drums", "Folding (U-Wing)"),
    ("boxed", "Boxed", "Boxed (Carriage)"),
    ("upright", "Upright blades", "Vertical H/O-Type (X-Wing)"),
)
# Primary-colour shares in the NMS Interceptor Catalog (n=3,000), December 2026.
CATALOGUE_URL = "https://nmsint.vercel.app/statistics/"
CATALOGUE_COLOURS = {"Orange": 30.8, "Black": 24.9, "Blue": 11.7, "Yellow": 10.3, "Red": 7.3,
                     "Green": 6.6, "White": 3.3, "Pink": 4.2, "Gray": 0.9}
PARTS_GUIDE_URL = "https://hackmd.io/@Nefilm/nms-interceptor-parts-guide"
SITE_TITLE = "Rim to Core"
SITE_DESCRIPTION = (
    "A journey from the galactic rim to the core of Euclid in No Man's Sky, "
    "logged one waypoint at a time."
)
FAVICON = (
    "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>"
    "<circle cx='16' cy='16' r='15' fill='%230b0d14'/>"
    "<circle cx='16' cy='16' r='5' fill='%23f2b84b'/></svg>"
)

# JPEG segments to keep: APP0 (JFIF) and APP2 (ICC colour profile).
KEEP_MARKERS = {0xE0, 0xE2}


def sips(*args):
    subprocess.run(["sips", *map(str, args)], check=True, capture_output=True)


def strip_metadata(data):
    """Return JPEG bytes without EXIF, XMP, comments or other APP segments."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    out = bytearray(data[:2])
    i = 2
    while True:
        if data[i] != 0xFF:
            raise ValueError(f"bad marker at byte {i}")
        marker = data[i + 1]
        if marker == 0xDA:  # start of scan: the rest is image data
            out += data[i:]
            return bytes(out)
        length = int.from_bytes(data[i + 2:i + 4], "big")
        is_app_or_comment = 0xE0 <= marker <= 0xEF or marker == 0xFE
        if not is_app_or_comment or marker in KEEP_MARKERS:
            out += data[i:i + 2 + length]
        i += 2 + length


def process(source, dest):
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "output.jpg"
        sips("-s", "format", "jpeg", "-s", "formatOptions", QUALITY,
             "--resampleWidth", WIDTH, source, "--out", output)
        dest.write_bytes(strip_metadata(output.read_bytes()))


def make_thumbnail(source, dest):
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "thumb.jpg"
        sips("-s", "format", "jpeg", "-s", "formatOptions", THUMB_QUALITY,
             "--resampleWidth", THUMB_WIDTH, source, "--out", output)
        dest.write_bytes(strip_metadata(output.read_bytes()))


def hero_shot(w):
    if w.get("hero"):
        return w["hero"]
    return next(shot for shot in HERO_ORDER if shot in w["images"])


def shot_label(w, shot):
    return w.get("labels", {}).get(shot) or SHOT_LABELS[shot]


def highlight_label(w):
    """A highlight is either true (the default label) or its own label."""
    h = w.get("highlight")
    return h if isinstance(h, str) else HIGHLIGHT_LABEL if h else None


def slug_of(w):
    return f"wp{w['wp']:02d}"


def social_links():
    # rel="me" lets Mastodon verify the site as the account's own.
    return " · ".join(f'<a href="{url}" rel="me">{name}</a>' for name, url in SOCIAL_LINKS)


def tip_button(placement):
    # A plain link, not Ko-fi's widget script, so the page stays fast.
    # data-placement lets analytics tell the buttons apart.
    return (
        f'<a class="tip-button" href="{KOFI_URL}" target="_blank" rel="noopener noreferrer" '
        f'data-placement="{placement}">Fuel the journey <span aria-hidden="true">☕</span>'
        '<span class="visually-hidden"> – tip on Ko-fi (opens in a new tab)</span></a>'
    )


def load_waypoints():
    """Read waypoints.json, add each jump, and stop on anything missing or wrong."""
    waypoints = json.loads((ROOT / "waypoints.json").read_text())
    colours = {name for name, _ in COLOURS}
    structures = {key for key, _, _ in STRUCTURES}
    problems = []
    for i, w in enumerate(waypoints):
        where = f"waypoint {w.get('wp', f'#{i + 1}')}"
        if w.get("wp") != i + 1:
            problems.append(f"{where}: expected wp {i + 1}")
        if w.get("main_colour") not in colours:
            problems.append(f"{where}: main_colour {w.get('main_colour')!r} is not one of {sorted(colours)}")
        if w.get("structure") not in structures:
            problems.append(f"{where}: structure {w.get('structure')!r} is not one of {sorted(structures)}")
        if not w.get("images"):
            problems.append(f"{where}: no images")
        elif w.get("hero") and w["hero"] not in w["images"]:
            problems.append(f"{where}: hero {w['hero']!r} is not in images")
        unknown = [s for s in w.get("images", []) if s not in SHOT_LABELS]
        if unknown:
            problems.append(f"{where}: unknown shots {unknown}")
        slots = w.get("supercharged_slots") or []
        if any(len(cell) != 2 or not 1 <= cell[0] <= SLOT_ROWS or not 1 <= cell[1] <= SLOT_COLUMNS
               for cell in slots) or len({tuple(cell) for cell in slots}) != len(slots):
            problems.append(f"{where}: supercharged_slots {slots!r} must be distinct [row 1-{SLOT_ROWS}, column 1-{SLOT_COLUMNS}] pairs")
        bad_glyphs = set(w.get("glyphs") or "") - set(GLYPH_NAMES)
        if bad_glyphs:
            problems.append(f"{where}: bad glyphs {sorted(bad_glyphs)}")
        previous = waypoints[i - 1] if i else None
        w["jump_ly"] = previous["ly_from_core"] - w["ly_from_core"] if previous else None
        if w["jump_ly"] is not None and w["jump_ly"] <= 0:
            problems.append(f"{where}: further from the core than waypoint {previous['wp']}")
    if problems:
        sys.exit("waypoints.json has problems:\n  " + "\n  ".join(problems))
    return waypoints


def check_images(waypoints):
    missing = [f"{slug_of(w)}/{slug_of(w)}_{shot}.jpg" for w in waypoints for shot in w["images"]
               if not (ROOT / slug_of(w) / f"{slug_of(w)}_{shot}.jpg").exists()]
    if missing:
        sys.exit("Images listed in waypoints.json but not built:\n  " + "\n  ".join(missing))


def added_dates(waypoints):
    """When each waypoint's page was first committed; now for ones not yet committed."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    dates = {}
    for w in waypoints:
        out = subprocess.run(
            ["git", "log", "--diff-filter=A", "--format=%aI", "--", f"{slug_of(w)}/index.html"],
            cwd=ROOT, capture_output=True, text=True).stdout.split()
        dates[w["wp"]] = datetime.fromisoformat(out[-1]) if out else now
    return dates


SLOT_ROWS, SLOT_COLUMNS = 3, 10


def slot_text(w):
    """Where the supercharged slots sit, by row, e.g. 'row 2: 8, 10 · row 3: 5, 9'."""
    rows = {}
    for row, column in sorted(w.get("supercharged_slots") or []):
        rows.setdefault(row, []).append(str(column))
    return " · ".join(f"row {row}: {', '.join(columns)}" for row, columns in rows.items())


def slot_grid(w, cell, gap, css_class):
    """The top three rows of the technology grid as an SVG, supercharged slots lit."""
    slots = {tuple(cell_) for cell_ in w.get("supercharged_slots") or []}
    if not slots:
        return ""
    pitch = cell + gap
    width, height = SLOT_COLUMNS * pitch - gap, SLOT_ROWS * pitch - gap
    radius = max(1, cell // 5)
    rects = "".join(
        f'<rect class="{"slot-on" if (row, column) in slots else "slot"}" '
        f'x="{(column - 1) * pitch}" y="{(row - 1) * pitch}" width="{cell}" height="{cell}" rx="{radius}"/>'
        for row in range(1, SLOT_ROWS + 1) for column in range(1, SLOT_COLUMNS + 1)
    )
    label = escape(f"Supercharged slots: {slot_text(w)}")
    return (f'<svg class="{css_class}" viewBox="-1 -1 {width + 2} {height + 2}" width="{width + 2}" '
            f'height="{height + 2}" role="img" aria-label="{label}"><title>{label}</title>{rects}</svg>')


def found_as(w):
    """The ship's name before repair, kept in notes as 'Found as <name>.'"""
    notes = w.get("notes") or ""
    return notes[len("Found as "):].rstrip(".") if notes.startswith("Found as ") else None


def other_note(w):
    return None if found_as(w) else w.get("notes")


def site_page(title, description, root, body, path="", image=None, scripts=()):
    url = f"{SITE}/{path}"
    extra_scripts = "".join(f'<script src="{root}assets/{name}" defer></script>\n' for name in scripts)
    image_tags = (f'<meta property="og:image" content="{SITE}/{image}">\n'
                  f'<meta property="og:image:alt" content="{escape(description)}">\n') if image else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<meta name="description" content="{escape(description)}">
<link rel="canonical" href="{url}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{SITE_TITLE}">
<meta property="og:title" content="{escape(title)}">
<meta property="og:description" content="{escape(description)}">
<meta property="og:url" content="{url}">
{image_tags}<meta name="twitter:card" content="summary_large_image">
<link rel="alternate" type="application/atom+xml" title="{SITE_TITLE}" href="{root}feed.xml">
<link rel="icon" href="{FAVICON}">
<link rel="stylesheet" href="{root}assets/site.css">
</head>
<body>
{body}
<footer class="footer">
  <p class="social"><a href="{root}ships/">Ship stats</a> · Follow the journey: {social_links()} · <a href="{KOFI_URL}" target="_blank" rel="noopener noreferrer" data-placement="footer">Tip on Ko-fi<span class="visually-hidden"> (opens in a new tab)</span></a> · <a href="{root}feed.xml">RSS feed</a></p>
  <p>Screenshots from No Man's Sky by Hello Games. A fan project, not affiliated with the studio.</p>
  <p><button class="link-button" id="consent-settings" type="button" hidden>Analytics settings</button></p>
</footer>
<div class="consent" id="consent" role="region" aria-label="Analytics choice" hidden>
  <p>This site uses Google Analytics cookies to count visits. Is that OK?</p>
  <div class="consent-actions">
    <button id="consent-accept" type="button">Accept</button>
    <button id="consent-decline" type="button">Decline</button>
  </div>
</div>
<script src="{root}assets/consent.js" data-gtm-id="{GTM_ID}" defer></script>
{extra_scripts}</body>
</html>
"""


def waypoint_card(w):
    slug = slug_of(w)
    change = f"{w['found']['class']} &rarr; S" if w["found"]["class"] else "S-class"
    jump = f"+{number(w['jump_ly'])} LY" if w["jump_ly"] else "Start"
    card_class = "card card-highlight" if w.get("highlight") else "card"
    badge = f'<p class="badge">★ {escape(highlight_label(w))}</p>' if w.get("highlight") else ""
    return f"""<li{card_data(w)}>
  <a class="{card_class}" href="{slug}/">
    <img src="{slug}/{slug}_thumb.jpg" width="640" height="360" loading="lazy" alt="">
    <div class="card-body">
      {badge}<p class="card-number">Waypoint {w['wp']}</p>
      <h3>{escape(w['system'])}</h3>
      <p class="card-ship">{escape(w['s_class']['name'])} <span class="class-change">{change}</span></p>
      <p class="card-data"><span>{number(w['ly_from_core'])} LY</span> <span>{jump}</span></p>
      {card_slots(w)}
    </div>
  </a>
</li>"""


def card_data(w):
    """Values the sort and filter controls on the home page read."""
    s, found = w["s_class"], w["found"]
    slots = sum(int(n) for n in found["slots"].split("+")) if found.get("slots") else 0
    values = {
        "wp": w["wp"], "damage": s["damage"], "shield": s["shield"],
        "hyperdrive": s["hyperdrive"], "manoeuvrability": s["manoeuvrability"],
        "jump": w["jump_ly"] or 0, "slots": slots, "class": found["class"] or "S",
        "colour": w.get("main_colour") or "", "shape": w.get("structure") or "",
    }
    return "".join(f' data-{key}="{escape(str(value))}"' for key, value in values.items())


def sort_tools(waypoints):
    """Sort and filter controls for the cards. Hidden until assets/cards.js runs."""
    def options(pairs):
        return "".join(f'<option value="{escape(v)}">{escape(label)}</option>' for v, label in pairs)

    def counted(key, values):
        return [(v, f"{label} ({sum(1 for w in waypoints if key(w) == v)})")
                for v, label in values if any(key(w) == v for w in waypoints)]

    classes = counted(lambda w: w["found"]["class"] or "S", [(c, f"{c}-class") for c in "SABC"])
    colours = counted(lambda w: w.get("main_colour"), [(n, n) for n, _ in COLOURS])
    shapes = counted(lambda w: w.get("structure"), [(k, label) for k, label, _ in STRUCTURES])
    sorts = [("wp", "Waypoint"), ("damage", "Damage potential"), ("shield", "Shield strength"),
             ("hyperdrive", "Hyperdrive range"), ("manoeuvrability", "Manoeuvrability"),
             ("jump", "Jump distance"), ("slots", "Slots as found")]
    return f"""<form class="card-tools" id="card-tools" hidden>
      <div class="tool">
        <label for="sort-by">Sort by</label>
        <div class="tool-pair">
          <select id="sort-by" name="sort">{options(sorts)}</select>
          <button type="button" id="sort-order" class="order-button" data-order="desc" aria-describedby="sort-by">High to low</button>
        </div>
      </div>
      <div class="tool">
        <label for="filter-class">Class as found</label>
        <select id="filter-class" name="class"><option value="">All</option>{options(classes)}</select>
      </div>
      <div class="tool">
        <label for="filter-colour">Main colour</label>
        <select id="filter-colour" name="colour"><option value="">All</option>{options(colours)}</select>
      </div>
      <div class="tool">
        <label for="filter-shape">Shape</label>
        <select id="filter-shape" name="shape"><option value="">All</option>{options(shapes)}</select>
      </div>
      <p class="tool-status"><span id="card-count" aria-live="polite"></span>
        <button type="button" id="card-reset" class="link-button" hidden>Reset</button></p>
    </form>
    <p class="no-match" id="no-match" hidden>No ships match these filters.</p>"""


def card_slots(w):
    grid = slot_grid(w, 12, 3, "slot-grid")
    return f'<div class="card-slots">{grid}</div>' if grid else ""


def index_html(waypoints):
    first, latest = waypoints[0], waypoints[-1]
    slug = slug_of(latest)
    travelled = first["ly_from_core"] - latest["ly_from_core"]
    percent = travelled / first["ly_from_core"] * 100
    cards = "\n".join(waypoint_card(w) for w in reversed(waypoints))
    hero = hero_shot(latest)
    hero_alt = escape(f"{shot_label(latest, hero)}: {latest['s_class']['name']} at {latest['system']}")
    body = f"""<header class="hero">
  <img class="hero-image" src="{slug}/{slug}_{hero}.jpg" width="1600" height="900" alt="{hero_alt}">
  <div class="hero-text">
    <h1>{SITE_TITLE}</h1>
    <p class="lede">{escape(SITE_DESCRIPTION)}</p>
    <div class="tip">
      {tip_button("hero")}
      <p class="tip-note">{escape(TIP_REASON)} <span class="tip-ease">{TIP_EASE}</span></p>
    </div>
    {hero_links(latest, waypoints)}
  </div>
</header>
<main class="page">
  <section class="progress" aria-label="Journey progress">
    <dl class="stats">
      <div><dt>Waypoints</dt><dd>{len(waypoints)}</dd></div>
      <div><dt>Travelled</dt><dd>{number(travelled)} LY</dd></div>
      <div><dt>To the core</dt><dd>{number(latest['ly_from_core'])} LY</dd></div>
    </dl>
    <div class="track" role="img" aria-label="{percent:.1f} percent of the way to the core">
      <span class="track-fill" style="width: {percent:.2f}%"></span>
    </div>
    <p class="track-labels"><span>Rim</span> <span>{percent:.1f}%</span> <span>Core</span></p>
  </section>
  <section aria-labelledby="waypoints-heading">
    <h2 id="waypoints-heading">Waypoints</h2>
    <p class="legend"><span class="class-change">B &rarr; S</span> means the ship was B-class as found, then upgraded to S-class.
      <a class="stats-link" href="ships/">Ship stats: colours and shapes&nbsp;&rarr;</a></p>
    {sort_tools(waypoints)}
    <ol class="cards" id="cards">
{cards}
    </ol>
  </section>
  <section class="tip-panel" aria-labelledby="tip-heading">
    <h2 id="tip-heading">Enjoying the ride?</h2>
    <p class="tip-note">{escape(TIP_REASON)} <span class="tip-ease">{TIP_EASE}</span></p>
    {tip_button("after-waypoints")}
  </section>
</main>"""
    return site_page(SITE_TITLE, SITE_DESCRIPTION, "", body, "", f"{slug}/{slug}_{hero}.jpg",
                     scripts=("cards.js",))


def hero_links(latest, waypoints):
    """Link the latest waypoint, then the two most recent earlier highlights."""
    slug = slug_of(latest)
    extra = f", {escape(highlight_label(latest).lower())}" if latest.get("highlight") else ""
    links = [f'<a class="latest" href="{slug}/">Latest: {escape(latest["system"])}{extra}&nbsp;&rarr;</a>']
    earlier = [w for w in waypoints if w.get("highlight") and w is not latest][-2:]
    for w in reversed(earlier):
        links.append(f'<a class="latest" href="{slug_of(w)}/">{escape(highlight_label(w))}: '
                     f'{escape(w["system"])}&nbsp;&rarr;</a>')
    return " ".join(links)


def waypoint_nav(previous, following):
    links = []
    if previous:
        links.append(f'<a href="../{slug_of(previous)}/">&larr; {escape(previous["system"])}</a>')
    else:
        links.append("<span></span>")
    if following:
        links.append(f'<a href="../{slug_of(following)}/">{escape(following["system"])} &rarr;</a>')
    return f'<nav class="pager" aria-label="Waypoints">{"".join(links)}</nav>'


def glyph_row(glyphs):
    if not glyphs:
        return ""
    names = " · ".join(GLYPH_NAMES[g] for g in glyphs)
    note = f'<dd class="glyph-note">{UNKNOWN_PLANET_NOTE}</dd>' if glyphs[0] == "?" else ""
    return (
        '<div><dt>Portal glyphs</dt>'
        f'<dd class="glyph-code">{glyphs}</dd>'
        f'<dd class="glyph-names">{names}</dd>{note}</div>\n'
    )


def waypoint_html(w, previous, following):
    slug = slug_of(w)
    s = w["s_class"]
    found = found_label(w["found"]) if w["found"]["class"] else None
    jump = f"{number(w['jump_ly'])} LY" if w["jump_ly"] else None
    facts = [
        ("Distance from core", f"{number(w['ly_from_core'])} LY"),
        ("Jump from previous", jump),
        ("Planet coordinates", w["planet_coords"]),
        ("Ship as found", found),
        ("Name as found", found_as(w)),
        ("S-class ship", s["name"]),
        ("Damage", s["damage"]),
        ("Shield", s["shield"]),
        ("Hyperdrive", s["hyperdrive"]),
        ("Manoeuvrability", s["manoeuvrability"]),
    ]
    fact_rows = "\n".join(
        f"<div><dt>{label}</dt><dd>{escape(str(value))}</dd></div>"
        for label, value in facts if value is not None
    )
    fact_rows = glyph_row(w["glyphs"]) + fact_rows
    grid = slot_grid(w, 14, 4, "slot-grid slot-grid-large")
    if grid or w.get("supercharged"):
        layout = f'<dd class="slot-note">{escape(w["supercharged"])}</dd>' if w.get("supercharged") else ""
        slot_row = f"<div><dt>Supercharged slots</dt><dd>{grid}</dd>{layout}</div>"
        marker = "<div><dt>S-class ship</dt>"
        fact_rows = fact_rows.replace(marker, slot_row + "\n" + marker, 1)
    hero = hero_shot(w)
    shots = [hero] + [shot for shot in w["images"] if shot != hero]
    figures = []
    for shot in shots:
        loading = "" if shot == hero else ' loading="lazy"'
        alt = escape(f"{shot_label(w, shot)}: {s['name']} at {w['system']}")
        figures.append(
            f'<figure><img src="{slug}_{shot}.jpg" width="1600" height="900"{loading} alt="{alt}">'
            f"<figcaption>{escape(shot_label(w, shot))}</figcaption></figure>"
        )
    figures = "\n".join(figures)
    badge = f' <span class="badge">★ {escape(highlight_label(w))}</span>' if w.get("highlight") else ""
    caption = f'<p class="caption">{escape(w["caption"])}</p>' if w["caption"] else ""
    if other_note(w):
        caption += f'\n  <p class="waypoint-note">{escape(other_note(w))}</p>'
    body = f"""<main class="page waypoint">
  <a class="home" href="../">&larr; {SITE_TITLE}</a>
  <p class="eyebrow">Waypoint {w['wp']}{badge}</p>
  <h1>{escape(w['system'])}</h1>
  {caption}
  <div class="waypoint-layout">
    <div class="gallery">
{figures}
    </div>
    <dl class="facts">
{fact_rows}
    </dl>
  </div>
  {waypoint_nav(previous, following)}
</main>"""
    title = f"{w['system']} | {SITE_TITLE}"
    description = f"Waypoint {w['wp']} of the Rim to Core journey: the {s['name']} at {w['system']}."
    return site_page(title, description, "../", body, f"{slug}/", f"{slug}/{slug}_{hero}.jpg")


def number(value):
    return "–" if value is None else f"{value:,}"


def s_class_stats(s):
    fields = (("Damage", "damage"), ("Shield", "shield"),
              ("Hyperdrive", "hyperdrive"), ("Manoeuvrability", "manoeuvrability"))
    return " · ".join(f"{label} {s[key]}" for label, key in fields)


def found_label(found):
    if found["class"] is None:
        return "–"
    return f"{found['class']}-class, {found['slots']} slots"


def waypoint_readme(w):
    slug = f"wp{w['wp']:02d}"
    lines = [
        f"# Waypoint {w['wp']}: {w['system']}", "",
        "| | |", "|---|---|",
        f"| Galaxy | {w['galaxy']} |",
        f"| Distance from core | {number(w['ly_from_core'])} LY |",
        f"| Jump from previous | {number(w['jump_ly'])} LY |",
        f"| Planet coordinates | {w['planet_coords'] or '–'} |",
        f"| Glyphs | {w['glyphs'] or '–'} |",
        f"| Ship as found | {found_label(w['found'])} |",
        f"| S-class ship | {w['s_class']['name']} |",
        f"| S-class stats | {s_class_stats(w['s_class'])} |",
        f"| Supercharged slots | {slot_text(w) or '–'} |",
        "",
    ]
    if w["glyphs"] and w["glyphs"][0] == "?":
        lines += [f"> {UNKNOWN_PLANET_NOTE}", ""]
    if w["notes"]:
        lines += [f"> {w['notes']}", ""]
    lines += [f"![{shot}]({slug}_{shot}.jpg)\n" for shot in w["images"]]
    if w["caption"]:
        lines += ["## Caption", "", w["caption"], ""]
    return "\n".join(lines)


def bar_row(label, count, total, scale, swatch=None, compare=None, note=""):
    share = count / total * 100
    dot = f'<span class="swatch" style="background:{swatch}"></span>' if swatch else ""
    marker = (f'<span class="bar-mark" style="left:{compare / scale * 100:.1f}%"></span>'
              if compare is not None else "")
    compare_text = f'<span class="bar-compare">catalogue {compare:.1f}%</span>' if compare is not None else ""
    fill = f"background:{swatch}" if swatch else ""
    return f"""<li class="bar-row">
  <span class="bar-label">{dot}{escape(label)}{note}</span>
  <span class="bar-track"><span class="bar-fill" style="width:{share / scale * 100:.1f}%;{fill}"></span>{marker}</span>
  <span class="bar-value"><strong>{count}</strong> · {share:.0f}% {compare_text}</span>
</li>"""


def colour_summary(counts, total):
    """Plain-English comparison with the catalogue, recomputed on every build."""
    ranked = sorted(counts, key=counts.get, reverse=True)
    lead = f"{ranked[0]} and {ranked[1].lower()}"
    more = [c for c in ranked if counts[c] >= 4 and counts[c] / total * 100 >= 1.75 * CATALOGUE_COLOURS[c]]
    fewer = [c for c in ranked if total * CATALOGUE_COLOURS[c] / 100 >= 4
             and counts[c] / total * 100 <= 0.6 * CATALOGUE_COLOURS[c]]
    text = f"{lead} lead so far."
    if more:
        text += f" {more[0]}{''.join(' and ' + c.lower() for c in more[1:])} {'has' if len(more) == 1 else 'have'} turned up more often than the catalogue suggests"
        text += f", and {' and '.join(fewer).lower()} less." if fewer else "."
    elif fewer:
        text += f" {fewer[0]}{''.join(' and ' + c.lower() for c in fewer[1:])} {'has' if len(fewer) == 1 else 'have'} turned up less often than the catalogue suggests."
    else:
        text += " Every colour is close to its share of the community catalogue."
    if more or fewer:
        text += (f" With {total} ships that may still be chance, and colours are judged by eye:"
                 " teal can read as green or blue, and white wings can count as a second colour.")
    return text


def ships_html(waypoints):
    total = len(waypoints)
    known = [w for w in waypoints if w.get("main_colour")]
    counts = {name: sum(1 for w in known if w["main_colour"] == name) for name, _ in COLOURS}
    colour_rows = "\n".join(
        bar_row(name, counts[name], len(known), 40, swatch, CATALOGUE_COLOURS.get(name))
        for name, swatch in COLOURS if counts[name] or CATALOGUE_COLOURS.get(name, 0) >= 3
    )
    shaped = [w for w in waypoints if w.get("structure")]
    structure_rows = "\n".join(
        bar_row(label, sum(1 for w in shaped if w["structure"] == key), len(shaped), 40,
                note=f' <span class="bar-note">{escape(part)}</span>')
        for key, label, part in STRUCTURES
    )
    classes = {c: sum(1 for w in waypoints if w["found"]["class"] == c) for c in "CBA"}
    class_rows = "\n".join(
        bar_row(f"{c}-class", n, total, 60) for c, n in classes.items()
    )
    groups = []
    for name, swatch in COLOURS:
        ships = [w for w in known if w["main_colour"] == name]
        if not ships:
            continue
        thumbs = "\n".join(
            f'<li><a href="../{slug_of(w)}/" title="Waypoint {w["wp"]}: {escape(w["s_class"]["name"])}">'
            f'<img src="../{slug_of(w)}/{slug_of(w)}_thumb.jpg" width="640" height="360" loading="lazy" '
            f'alt="Waypoint {w["wp"]}: {escape(w["s_class"]["name"])}"></a></li>'
            for w in ships
        )
        groups.append(f'<h3><span class="swatch" style="background:{swatch}"></span>{name} '
                      f'<span class="group-count">{len(ships)}</span></h3>\n<ul class="thumbs">\n{thumbs}\n</ul>')
    gallery = "\n".join(groups)
    description = f"What the {total} Sentinel Interceptors found on the way to the core have in common."
    body = f"""<main class="page stats-page">
  <a class="home" href="../">&larr; {SITE_TITLE}</a>
  <h1>The ships so far</h1>
  <p class="caption">{total} crashed Sentinel Interceptors, each repaired and upgraded to S-class.
  Is how they look random, or do some colours and shapes turn up more than they should?</p>

  <section aria-labelledby="colour-heading">
    <h2 id="colour-heading">Main colour</h2>
    <p class="section-note">Bars show this journey. The white line marks each colour's share of the
    <a href="{CATALOGUE_URL}" target="_blank" rel="noopener noreferrer">NMS Interceptor Catalog</a>,
    3,000 Interceptors logged by the community.</p>
    <ul class="bars">
{colour_rows}
    </ul>
    <p>{colour_summary(counts, len(known))}</p>
  </section>

  <section aria-labelledby="shape-heading">
    <h2 id="shape-heading">Shape</h2>
    <p class="section-note">Grouped by the most visible structure on top of the ship. Community part names from the
    <a href="{PARTS_GUIDE_URL}" target="_blank" rel="noopener noreferrer">Interceptor parts guide</a>.</p>
    <ul class="bars">
{structure_rows}
    </ul>
  </section>

  <section aria-labelledby="class-heading">
    <h2 id="class-heading">Class as found</h2>
    <ul class="bars">
{class_rows}
    </ul>
  </section>

  <section aria-labelledby="gallery-heading">
    <h2 id="gallery-heading">Every ship, by colour</h2>
    {gallery}
  </section>
</main>"""
    latest = waypoints[-1]
    image = f"{slug_of(latest)}/{slug_of(latest)}_{hero_shot(latest)}.jpg"
    return site_page(f"Ship stats | {SITE_TITLE}", description, "../", body, "ships/", image)


def top_readme(waypoints):
    lines = [
        "# Rim to Core", "",
        "A journey from the galactic rim to the core of Euclid in No Man's Sky,",
        "logged one waypoint at a time.", "",
        "| # | System | LY from core | Jump | Found | S-class ship |",
        "|---|---|---|---|---|---|",
    ]
    for w in waypoints:
        slug = f"wp{w['wp']:02d}"
        lines.append(
            f"| [{w['wp']}]({slug}/) | {w['system']} | {number(w['ly_from_core'])} "
            f"| {number(w['jump_ly'])} | {found_label(w['found'])} "
            f"| {w['s_class']['name']} |"
        )
    lines += ["", "Data lives in [`waypoints.json`](waypoints.json).", ""]
    return "\n".join(lines)


def feed_xml(waypoints, dates):
    """An Atom feed of the latest 30 waypoints, newest first."""
    entries = []
    for w in reversed(waypoints[-30:]):
        slug, s = slug_of(w), w["s_class"]
        hero = hero_shot(w)
        found = f"Found {found_label(w['found'])}" if w["found"]["class"] else "Found"
        jump = f", {number(w['jump_ly'])} LY closer" if w["jump_ly"] else ""
        content = (
            f'<p><img src="{SITE}/{slug}/{slug}_{hero}.jpg" width="1600" height="900" '
            f'alt="{escape(shot_label(w, hero))}: {escape(s["name"])} at {escape(w["system"])}"></p>'
            f"<p>{number(w['ly_from_core'])} LY from the core{jump}. {escape(found)}, "
            f"upgraded to S-class as the {escape(s['name'])}.</p>"
        )
        if w["caption"]:
            content += f"<p>{escape(w['caption'])}</p>"
        entries.append(f"""  <entry>
    <title>Waypoint {w['wp']}: {escape(w['system'])}</title>
    <link href="{SITE}/{slug}/"/>
    <id>{SITE}/{slug}/</id>
    <updated>{dates[w['wp']].isoformat()}</updated>
    <summary>The {escape(s['name'])} at {escape(w['system'])}, {number(w['ly_from_core'])} LY from the core.</summary>
    <content type="html">{escape(content)}</content>
  </entry>""")
    updated = max(dates.values()).isoformat()
    return f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>{SITE_TITLE}</title>
  <subtitle>{escape(SITE_DESCRIPTION)}</subtitle>
  <link href="{SITE}/"/>
  <link rel="self" href="{SITE}/feed.xml"/>
  <id>{SITE}/</id>
  <updated>{updated}</updated>
  <author><name>{SITE_TITLE}</name></author>
{chr(10).join(entries)}
</feed>
"""


def sitemap_xml(waypoints, dates):
    latest = max(dates.values()).date().isoformat()
    urls = [(f"{SITE}/", latest), (f"{SITE}/ships/", latest)]
    urls += [(f"{SITE}/{slug_of(w)}/", dates[w["wp"]].date().isoformat()) for w in waypoints]
    rows = "\n".join(f"  <url><loc>{loc}</loc><lastmod>{day}</lastmod></url>" for loc, day in urls)
    return f"""<?xml version="1.0" encoding="utf-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{rows}
</urlset>
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--originals", required=True, type=Path)
    args = parser.parse_args()

    with args.manifest.open(newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["publish"] == "1"]
    for row in rows:
        folder = ROOT / f"wp{int(row['wp']):02d}"
        folder.mkdir(exist_ok=True)
        dest = folder / f"{folder.name}_{row['shot']}.jpg"
        process(args.originals / row["original"], dest)

    waypoints = load_waypoints()
    check_images(waypoints)
    dates = added_dates(waypoints)
    for i, w in enumerate(waypoints):
        folder = ROOT / slug_of(w)
        make_thumbnail(folder / f"{folder.name}_{hero_shot(w)}.jpg",
                       folder / f"{folder.name}_thumb.jpg")
        (folder / "README.md").write_text(waypoint_readme(w))
        previous = waypoints[i - 1] if i else None
        following = waypoints[i + 1] if i + 1 < len(waypoints) else None
        (folder / "index.html").write_text(waypoint_html(w, previous, following))
    (ROOT / "README.md").write_text(top_readme(waypoints))
    (ROOT / "index.html").write_text(index_html(waypoints))
    (ROOT / "ships").mkdir(exist_ok=True)
    (ROOT / "ships" / "index.html").write_text(ships_html(waypoints))
    (ROOT / "feed.xml").write_text(feed_xml(waypoints, dates))
    (ROOT / "sitemap.xml").write_text(sitemap_xml(waypoints, dates))
    (ROOT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE}/sitemap.xml\n")
    (ROOT / ".nojekyll").touch()
    print(f"{len(rows)} images, {len(waypoints)} waypoints")


if __name__ == "__main__":
    main()
