"""Static site generator for The History Heckler (Python 3 stdlib + Pillow for images).

    python build.py            # builds ./docs (what GitHub Pages serves)
    python build.py --images   # also re-optimises illustrations from assets-src/ into static/img/

Content:
  site.json                  site settings (name, base_url, YouTube channel)
  data/episodes.json         the episode registry (published and upcoming)
  data/archive_categories.json
  content/pages/*.html       stand-alone pages
  content/archives/*.html    Historical Archives entries
  content/decisions/*.html   The Department of Questionable Decisions
Each content file starts with a JSON header, then a line '---', then the HTML body.
"""
from __future__ import annotations

import html
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "docs"
SITE = json.loads((ROOT / "site.json").read_text(encoding="utf-8"))
TODAY = SITE.get("build_date") or date.today().isoformat()
esc = html.escape

NAV = [("", "Home"), ("episodes/", "Episodes"), ("archives/", "Historical Archives"), ("decisions/", "Questionable Decisions"),
       ("heckler/", "Meet the Heckler"), ("about/", "About")]
YT_SVG = ('<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path fill="currentColor" d="M23 7.2a3 3 0 0 0-2.1-2.1C19 4.6 12 4.6 12 4.6s-7 0-8.9.5A3 3 0 0 0 1 7.2 '
          '31 31 0 0 0 .5 12a31 31 0 0 0 .5 4.8 3 3 0 0 0 2.1 2.1c1.9.5 8.9.5 8.9.5s7 0 8.9-.5a3 3 0 0 0 2.1-2.1 31 31 0 0 0 .5-4.8 31 31 0 0 0-.5-4.8ZM9.7 15.1V8.9l5.8 3.1-5.8 3.1Z"/></svg>')


# ------------------------------------------------------------------------------------------------ content loading
def load(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8")
    head, _, body = raw.partition("\n---\n")
    meta = json.loads(head)
    meta["body"] = body.strip()
    meta.setdefault("slug", path.stem)
    return meta


def load_dir(name: str) -> list[dict]:
    items = [load(p) for p in sorted((ROOT / "content" / name).glob("*.html"))]
    return [i for i in items if not i.get("draft")]


EPISODES = json.loads((ROOT / "data" / "episodes.json").read_text(encoding="utf-8"))["episodes"]
CATEGORIES = json.loads((ROOT / "data" / "archive_categories.json").read_text(encoding="utf-8"))["categories"]
ARCHIVES = sorted(load_dir("archives"), key=lambda a: a.get("order", 99))
DECISIONS = sorted(load_dir("decisions"), key=lambda d: d.get("order", 99))
PAGES = load_dir("pages")
EP_BY = {e["slug"]: e for e in EPISODES}
AR_BY = {a["slug"]: a for a in ARCHIVES}
DQ_BY = {d["slug"]: d for d in DECISIONS}


# ------------------------------------------------------------------------------------------------ helpers
def rel(src: str, target: str) -> str:
    """Relative URL from the page at src (e.g. 'archives/x/') to target (e.g. 'static/site.css' or 'episodes/')."""
    depth = src.count("/")
    return ("../" * depth) + target if (depth or target) else "./"


def absolute(path: str) -> str:
    return SITE["base_url"].rstrip("/") + "/" + path


def img(src: str, path: str, alt: str, cls: str = "", w: int | None = None, h: int | None = None, eager=False, sizes="100vw") -> str:
    """<img> for an optimised illustration in static/img (srcset from the -800 / -1600 variants when present)."""
    base = ROOT / "static" / "img"
    stem = Path(path).stem
    attrs = f' class="{cls}"' if cls else ""
    if (base / f"{stem}-800.webp").exists():
        s1, s2 = f"static/img/{stem}-800.webp", f"static/img/{stem}-1600.webp"
        srcset = f'{rel(src, s1)} 800w, {rel(src, s2)} 1600w'
        attrs += f' srcset="{srcset}" sizes="{sizes}"'
        main = s1
    else:
        main = f"static/img/{path}"
    dims = IMG_DIMS.get(Path(main).name)
    if dims and not w:
        w, h = dims
    if w and h:
        attrs += f' width="{w}" height="{h}"'
    attrs += ' decoding="async"' + ("" if eager else ' loading="lazy"')
    return f'<img src="{rel(src, main)}" alt="{esc(alt)}"{attrs}>'


# Only owner-approved artwork is published: the official banner and the logo lockup (plus a crop of the lockup's own figure).
# Episode stills, sets and side characters join through site.json "approved_images" once the owner approves them.
APPROVED = {"banner.webp", "heckler-figure.webp", "logo-lockup.png", "og-card.png"} | set(SITE.get("approved_images", []))


def approved(name) -> bool:
    return bool(name) and Path(name).name in APPROVED


def og_for(name) -> str:
    return f"static/img/{Path(name).stem}-1600.webp" if approved(name) else "static/img/og-card.png"


def plate(src: str, image: str, caption: str, label: str = "", alt: str = "") -> str:
    if not approved(image):
        return ""
    lab = f"<b>{esc(label)}</b> " if label else ""
    return (f'<figure class="plate"><div class="frame">{img(src, image, alt or caption)}</div>'
            f'<figcaption>{lab}{caption}</figcaption></figure>')


def note(src: str, text: str, pose: str = "heckler-skeptical") -> str:
    return (f'<aside class="heckler-note" aria-label="A remark from the Heckler">{img(src, "heckler-figure.webp", "", "", eager=False)}'
            f'<p class="who">The Heckler remarks</p>{text}</aside>')


def expand(src: str, body: str) -> str:
    """Tiny shortcodes inside content bodies: {{plate:file|label|caption}}, {{note:pose|html}}, {{link:kind/slug|text}}, {{yt}}."""
    def _plate(m):
        f, label, cap = (m.group(1).split("|", 2) + ["", ""])[:3]
        return plate(src, f, cap, label)

    def _note(m):
        pose, txt = m.group(1).split("|", 1)
        return note(src, txt, pose or "heckler-skeptical")

    def _link(m):
        target, text = m.group(1).split("|", 1)
        kind, _, slug = target.partition("/")
        prefix = {"ep": "episodes", "ar": "archives", "dq": "decisions", "page": ""}[kind]
        path = (f"{prefix}/{slug}/" if prefix else f"{slug}/") if slug else f"{prefix}/"
        return f'<a href="{rel(src, path)}">{text}</a>'

    body = re.sub(r"\{\{plate:(.+?)\}\}", _plate, body)
    body = re.sub(r"\{\{note:(.+?)\}\}", _note, body, flags=re.S)
    body = re.sub(r"\{\{link:(.+?)\}\}", _link, body)
    body = body.replace("{{yt_buttons}}", yt_button(src, "Watch on YouTube" if any(ep_status(x) == "published" for x in EPISODES) else "Visit the channel") + subscribe_button(src, ghost=True))
    body = body.replace("{{yt}}", SITE["youtube_url"])
    owner = SITE["base_url"].split("//", 1)[1].split(".github.io", 1)[0]   # the GitHub account the site is published from
    body = body.replace("{{issues}}", SITE.get("issues_url") or f"https://github.com/{owner}/{SITE['repo']}/issues/new")
    body = body.replace("{{root}}", rel(src, ""))
    js = ROOT / "static" / "heckler-card.js"
    if js.exists():
        body = body.replace("static/heckler-card.js\"", f"static/heckler-card.js?v={hashlib.sha1(js.read_bytes()).hexdigest()[:8]}\"")
    return body


def yt_button(src: str, label="Watch on YouTube", ghost=False) -> str:
    return (f'<a class="btn{" ghost" if ghost else ""}" href="{SITE["youtube_url"]}" rel="noopener" target="_blank">{YT_SVG}<span>{esc(label)}</span>'
            f'<span class="sr-only"> (opens in a new tab)</span></a>')


def subscribe_button(src: str, ghost=False) -> str:
    return (f'<a class="btn{" ghost" if ghost else ""}" href="{SITE["youtube_url"]}?sub_confirmation=1" rel="noopener" target="_blank">{YT_SVG}'
            f'<span>Subscribe on YouTube</span><span class="sr-only"> (opens in a new tab)</span></a>')


# ------------------------------------------------------------------------------------------------ layout
def page(path: str, title: str, description: str, body: str, nav: str = "", og_image: str = "static/img/og-card.png",
         jsonld: list | None = None, og_type: str = "website", noindex=False) -> None:
    full_title = title if title == SITE["name"] else f"{title} | {SITE['name']}"
    canon = absolute(path)
    ld = [json.dumps(j, ensure_ascii=False) for j in (jsonld or [])]
    ld_html = "".join(f'<script type="application/ld+json">{x}</script>' for x in ld)
    nav_html = "".join(
        f'<li><a href="{rel(path, p)}"{" aria-current=\"page\"" if nav == p else ""}>{esc(n)}</a></li>' for p, n in NAV)
    nav_html += f'<li class="yt"><a href="{SITE["youtube_url"]}" rel="noopener" target="_blank">YouTube<span class="sr-only"> (opens in a new tab)</span></a></li>'
    issue = f"Vol. I &middot; Est. MMXXVI"
    doc = f"""<!DOCTYPE html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(full_title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{canon}">
{'<meta name="robots" content="noindex">' if noindex else ''}
<meta name="theme-color" content="#F3E6C8">
<meta property="og:site_name" content="{esc(SITE['name'])}">
<meta property="og:type" content="{og_type}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{canon}">
<meta property="og:image" content="{absolute(og_image)}">
<meta property="og:image:alt" content="The History Heckler: a black-ink Victorian gentleman in a bowler hat, with a curled moustache and a cane.">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="{rel(path, 'static/img/favicon.png')}" type="image/png">
<link rel="apple-touch-icon" href="{rel(path, 'static/img/apple-touch-icon.png')}">
<link rel="stylesheet" href="{rel(path, 'static/site.css')}?v={CSS_V}">
{ld_html}
</head>
<body>
<a class="skip" href="#main">Skip to the content</a>
<header class="masthead">
  <div class="meta"><span>{issue}</span><span>An illustrated journal of historical misjudgement</span><span>Price: nothing whatsoever</span></div>
  <a class="title" href="{rel(path, '')}" aria-label="The History Heckler, home">
    {img(path, 'heckler-figure.webp', '', eager=True)}
    <span><small>The</small>History Heckler</span>
  </a>
  <p class="motto">{esc(SITE['tagline'])}</p>
</header>
<nav class="primary" aria-label="Main"><ul>{nav_html}</ul></nav>
<main id="main">
{body}
</main>
<footer class="site">
  <div class="cols">
    <div>
      <h2>The History Heckler</h2>
      <p>A comedy history channel narrated by a fictional Victorian gentleman. The jokes are ours; the facts are history's, and we cite them.</p>
      <div class="btn-row">{subscribe_button(path, ghost=True)}</div>
    </div>
    <div>
      <h2>The Journal</h2>
      <ul>
        <li><a href="{rel(path, 'episodes/')}">Episodes</a></li>
        <li><a href="{rel(path, 'archives/')}">Historical Archives</a></li>
        <li><a href="{rel(path, 'decisions/')}">The Department of Questionable Decisions</a></li>
        <li><a href="{rel(path, 'heckler/')}">Meet the Heckler</a></li>
      </ul>
    </div>
    <div>
      <h2>Credentials, such as they are</h2>
      <ul>
        <li><a href="{rel(path, 'about/')}">About and mission</a></li>
        <li><a href="{rel(path, 'methodology/')}">Research methodology</a></li>
        <li><a href="{rel(path, 'sources/')}">Primary and secondary sources</a></li>
        <li><a href="{rel(path, 'documented-and-dramatised/')}">Documented or dramatised?</a></li>
        <li><a href="{rel(path, 'corrections/')}">Corrections</a></li>
        <li><a href="{rel(path, 'credits/')}">Credits and attribution</a></li>
        <li><a href="{rel(path, 'contact/')}">Contact</a></li>
      </ul>
    </div>
  </div>
  <p class="fine">&copy; {TODAY[:4]} The History Heckler. The Heckler is a fictional comedic narrator, not a historian. {esc(SITE['tagline'])}</p>
</footer>
</body>
</html>
"""
    out = OUT / path / "index.html" if (path == "" or path.endswith("/")) else OUT / path
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, encoding="utf-8")
    if not noindex:
        SITEMAP.append(path)


import hashlib  # noqa: E402
CSS_V = hashlib.sha1((ROOT / "static" / "site.css").read_bytes()).hexdigest()[:8]
SITEMAP: list[str] = []
IMG_DIMS: dict[str, tuple[int, int]] = {}

ORG = {"@type": "Organization", "@id": "#org", "name": "The History Heckler", "slogan": "Presenting centuries of questionable behavior.",
       "sameAs": []}


def org_ld():
    o = dict(ORG)
    o["@id"] = absolute("#org")
    o["url"] = absolute("")
    o["logo"] = absolute("static/img/logo-lockup.png")
    o["sameAs"] = [SITE["youtube_url"]]
    return o


def crumbs(items):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": absolute(p)} for i, (p, n) in enumerate(items)]}


# ------------------------------------------------------------------------------------------------ episodes
def ep_status(e):
    return "published" if e.get("status") == "published" and e.get("youtube_id") else "upcoming"


def ep_thumb(src, e, sizes="100vw"):
    """The episode's approved still, or a printed title card until one is approved."""
    if approved(e.get("thumbnail")):
        return img(src, e["thumbnail"], f"Illustration for {e['title']}", sizes=sizes)
    return (f'<div class="titlecard"><span class="no">{esc(e.get("number_label", "Episode"))}</span>'
            f'<strong>{esc(e["title"])}</strong><span class="era">{esc(e["era"])}</span></div>')


def ep_card(src, e):
    thumb = ep_thumb(src, e, "(min-width: 64rem) 22rem, 90vw")
    if ep_status(e) == "published":
        stamp = f'<span class="stamp">Published {esc(e.get("published_label", ""))}</span>'
    else:
        stamp = f'<span class="stamp hollow">{esc(e.get("status_label", "In production"))}</span>'
    return (f'<article class="card"><a class="thumb" href="{rel(src, "episodes/" + e["slug"] + "/")}" tabindex="-1" aria-hidden="true">{thumb}</a>'
            f'{stamp}<h3><a href="{rel(src, "episodes/" + e["slug"] + "/")}">{esc(e["title"])}</a></h3>'
            f'<p class="kicker">{esc(e["era"])} &middot; {esc(", ".join(e["subjects"][:3]))}</p><p>{e["teaser"]}</p></article>')


def ep_feature(src, e):
    """A wide feature block for the episode the front page leads with (used while it is the only one)."""
    href = rel(src, "episodes/" + e["slug"] + "/")
    pub = ep_status(e) == "published"
    stamp = (f'<span class="stamp">Published {esc(e.get("published_label", ""))}</span>' if pub
             else f'<span class="stamp hollow">{esc(e.get("status_label", "In production"))}</span> <small>&nbsp;No date yet</small>')
    lede = ""
    return (f'<article class="feature"><a class="thumb" href="{href}" tabindex="-1" aria-hidden="true">'
            f'{ep_thumb(src, e, "(min-width: 52rem) 40rem, 92vw")}</a><div>{stamp}'
            f'<h3><a href="{href}">{esc(e["title"])}</a></h3><p class="kicker">{esc(e["era"])} &middot; {esc(", ".join(e["subjects"][:4]))}</p>'
            f'<p>{e["teaser"]}</p>{lede}<div class="btn-row"><a class="btn ghost" href="{href}">About the episode</a>{subscribe_button(src)}</div></div></article>')


def build_episodes():
    src = "episodes/"
    pub = [e for e in EPISODES if ep_status(e) == "published"]
    up = [e for e in EPISODES if ep_status(e) != "published"]
    eras = sorted({e["era"] for e in EPISODES})
    subjects = sorted({s for e in EPISODES for s in e["subjects"]})
    body = [f'<p class="kicker">The Episode Library</p><h1>Episodes</h1>',
            f'<p class="dek measure" style="margin-left:0">Every film, filed by era and subject. Published episodes play here and on YouTube; '
            f'episodes still in the workshop are listed separately.</p>',
            f'<div class="btn-row">{yt_button(src, "Visit the channel")}{subscribe_button(src, ghost=True)}</div>']
    body.append('<div class="section-head"><p class="kicker">On the shelves</p><h2>Published episodes</h2></div>')
    if pub:
        body.append('<div class="cols-3">' + "".join(ep_card(src, e) for e in pub) + "</div>")
    else:
        body.append('<div class="notice measure"><p><strong>No episodes have been published yet.</strong> The first is being finished. '
                    'When it goes out, it will appear here and on <a href="' + SITE["youtube_url"] + '" rel="noopener">our YouTube channel</a>. '
                    'Subscribing there is the most reliable way to hear about it, short of standing outside the workshop.</p></div>')
    body.append('<div class="section-head"><p class="kicker">In the workshop</p><h2>Upcoming</h2></div>')
    body.append(ep_feature(src, up[0]) if len(up) == 1 else '<div class="cols-3">' + "".join(ep_card(src, e) for e in up) + "</div>")
    body.append('<div class="section-head"><p class="kicker">The catalogue</p><h2>By era and by subject</h2></div><div class="cols-2 rule">')
    body.append("<div><h3>Eras</h3><ul>" + "".join(
        f'<li><strong>{esc(er)}</strong>: ' + ", ".join(f'<a href="{rel(src, "episodes/" + e["slug"] + "/")}">{esc(e["title"])}</a>'
                                               f' <small>({"published" if ep_status(e) == "published" else "upcoming"})</small>'
                                               for e in EPISODES if e["era"] == er) + "</li>" for er in eras) + "</ul></div>")
    body.append("<div><h3>Subjects</h3><ul class=\"taglist\">" + "".join(f'<li><span class="tag">{esc(s)}</span></li>' for s in subjects) + "</ul>"
                "<p class=\"small\">Each subject also has an entry, or soon will, in the <a href=\"" + rel(src, "archives/") + "\">Historical Archives</a>.</p></div></div>")
    page(src, "Episodes", "The History Heckler's episode library, by era and subject: published films and those still in production.", "\n".join(body),
         nav="episodes/", jsonld=[crumbs([("", "Home"), (src, "Episodes")])])
    for e in EPISODES:
        build_episode(e)


def build_episode(e):
    src = f"episodes/{e['slug']}/"
    published = ep_status(e) == "published"
    parts = [f'<p class="kicker"><a href="{rel(src, "episodes/")}">Episodes</a> &middot; {esc(e["era"])}</p>', f'<h1>{esc(e["title"])}</h1>']
    if published:
        parts.append(f'<p class="entry-meta"><span class="stamp">Published</span><span>{esc(e.get("published_label", ""))}</span>'
                     f'<span>{esc(e.get("duration_label", ""))}</span></p>')
        parts.append(f'<div class="video" data-yt="{esc(e["youtube_id"])}"><button type="button" aria-label="Play {esc(e["title"])} (loads YouTube)">'
                     f'{ep_thumb(src, e)}<span>Play the episode</span></button></div>'
                     f'<noscript><p><a href="https://www.youtube.com/watch?v={esc(e["youtube_id"])}">Watch on YouTube</a></p></noscript>'
                     f'<p class="small">The player loads from YouTube (privacy-enhanced mode) only when you press play.</p>')
    else:
        parts.append(f'<p class="entry-meta"><span class="stamp hollow">{esc(e.get("status_label", "In production"))}</span><span>No date yet</span></p>')
        parts.append(f'<div class="upcoming-box"><div><p class="kicker">Notice to readers</p>'
                     f'<p><strong>This episode is in production.</strong></p><p>It will play here once it is published on YouTube. Subscribing is the surest way to be told.</p>'
                     f'<div class="btn-row" style="justify-content:center">{subscribe_button(src)}</div></div></div>')
    parts.append('<div class="split"><div>')
    parts.append(f'<h2>The premise</h2><p class="dropcap">{e["intro"]}</p>')
    if e.get("chapters"):
        title = "Chapters" if published else "What the episode covers"
        items = "".join(
            (f'<li><span class="n">{esc(c["t"])}</span> {esc(c["title"])}</li>' if published and c.get("t") else f'<li><span class="n">{i + 1}.</span> {esc(c["title"])}</li>')
            for i, c in enumerate(e["chapters"]))
        parts.append(f'<h2>{title}</h2><ol class="chapters">{items}</ol>')
    if e.get("context"):
        parts.append(f'<h2>Historical context</h2>{e["context"]}')
    if e.get("discoveries"):
        parts.append("<h2>Things we found out</h2><ul>" + "".join(f"<li>{d}</li>" for d in e["discoveries"]) + "</ul>")
    for p in e.get("plates", []):
        parts.append(plate(src, p["image"], p["caption"], p.get("label", "")))
    if e.get("fiction_notice"):
        parts.append(f'<div class="notice"><h3>Documented and invented</h3><p>{e["fiction_notice"]}</p>'
                     f'<p class="small">How we draw the line: <a href="{rel(src, "documented-and-dramatised/")}">documented events and comic dramatisation</a>.</p></div>')
    if e.get("sources"):
        parts.append('<h2>Sources</h2><ul class="sources">' + "".join(f"<li>{s}</li>" for s in e["sources"]) + "</ul>")
    parts.append("</div><aside class=\"sidebar\" aria-label=\"Related\">")
    if e.get("archives"):
        parts.append("<h2>In the Archives</h2><ul>" + "".join(
            f'<li><a href="{rel(src, "archives/" + a + "/")}">{esc(AR_BY[a]["title"])}</a></li>' for a in e["archives"] if a in AR_BY) + "</ul>")
    dq = [d for d in DECISIONS if e["slug"] in d.get("episodes", [])]
    if dq:
        parts.append("<h2>From the Department</h2><ul>" + "".join(f'<li><a href="{rel(src, "decisions/" + d["slug"] + "/")}">{esc(d["title"])}</a></li>' for d in dq) + "</ul>")
    rel_eps = [EP_BY[r] for r in e.get("related", []) if r in EP_BY]
    parts.append("<h2>Related episodes</h2>" + ("<ul>" + "".join(f'<li><a href="{rel(src, "episodes/" + r["slug"] + "/")}">{esc(r["title"])}</a></li>' for r in rel_eps) + "</ul>"
                                                if rel_eps else "<p class=\"small\">This is the first. Related episodes will be filed here as they are published.</p>"))
    parts.append(f'<div class="btn-row">{yt_button(src, "The channel", ghost=True)}</div></aside></div>')
    if published:
        parts.append(YT_JS)
    ld = [crumbs([("", "Home"), ("episodes/", "Episodes"), (src, e["title"])])]
    if published:
        ld.append({"@context": "https://schema.org", "@type": "VideoObject", "name": e["title"], "description": re.sub("<[^>]+>", "", e["intro"])[:300],
                   "thumbnailUrl": absolute(og_for(e.get("thumbnail"))) if approved(e.get("thumbnail")) else f"https://i.ytimg.com/vi/{e['youtube_id']}/hqdefault.jpg", "uploadDate": e.get("published_at"),
                   "embedUrl": f"https://www.youtube-nocookie.com/embed/{e['youtube_id']}", "publisher": org_ld()})
    desc = re.sub("<[^>]+>", "", e["teaser"])
    page(src, e["title"], desc, "\n".join(parts), nav="episodes/", og_image=og_for(e.get("thumbnail")), jsonld=ld)


YT_JS = """<script>
document.querySelectorAll('.video[data-yt]').forEach(function (box) {
  var b = box.querySelector('button');
  b.addEventListener('click', function () {
    var f = document.createElement('iframe');
    f.src = 'https://www.youtube-nocookie.com/embed/' + encodeURIComponent(box.dataset.yt) + '?autoplay=1&rel=0';
    f.title = b.getAttribute('aria-label').replace(' (loads YouTube)', '');
    f.allow = 'accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture';
    f.allowFullscreen = true; f.referrerPolicy = 'strict-origin-when-cross-origin';
    box.replaceChildren(f); f.focus();
  });
});
</script>"""


# ------------------------------------------------------------------------------------------------ archives
def build_archives():
    src = "archives/"
    drawers = []
    for c in CATEGORIES:
        entries = [a for a in ARCHIVES if c["id"] in ([a["category"]] + a.get("also", []))]
        inner = ("<ul>" + "".join(f'<li><a href="{rel(src, "archives/" + a["slug"] + "/")}">{esc(a["title"])}</a> <small>{esc(a["summary_short"])}</small></li>'
                                  for a in entries) + "</ul>") if entries else f'<p class="empty">{esc(c["empty"])}</p>'
        drawers.append(f'<details class="drawer"{" open" if entries else ""}><summary>{esc(c["name"])}<span class="count">'
                       f'{len(entries)} {"entry" if len(entries) == 1 else "entries"}</span></summary><p class="small" style="margin:.3rem 0">{esc(c["blurb"])}</p>{inner}</details>')
    body = f"""<p class="kicker">Reference</p><h1>The Historical Archives</h1>
<p class="dek measure" style="margin-left:0">An encyclopedia of the subjects our episodes touch: what is documented, what is argued about, and what the Heckler makes of it. Each entry lists its sources. The drawers fill as the episodes do; we would rather leave a drawer empty than fill it with guesswork.</p>
{plate(src, "forum_wide.webp", "The Forum in Rome, drawn for our first episode. Temple of Saturn, the Rostra, the Temple of Castor and the Basilica Julia, with no labels, because the Romans did not need them.", "Plate I.")}
<div class="drawers">{''.join(drawers)}</div>
<div class="section-head"><p class="kicker">Every entry</p><h2>Index</h2></div>
<div class="cols-3">{''.join(ar_card(src, a) for a in ARCHIVES)}</div>"""
    page(src, "Historical Archives", "An encyclopedia of history's stranger corners, with sources and a Victorian gentleman's opinions: Roman hours, baths, latrines, laundries and more.",
         body, nav="archives/", jsonld=[crumbs([("", "Home"), (src, "Historical Archives")])])
    for a in ARCHIVES:
        build_archive(a)


def ar_card(src, a):
    href = rel(src, "archives/" + a["slug"] + "/")
    t = img(src, a["plate"], "", sizes="(min-width: 64rem) 22rem, 90vw") if approved(a.get("plate")) else ""
    thumb = f'<a class="thumb" href="{href}" tabindex="-1" aria-hidden="true">{t}</a>' if t else ""
    return (f'<article class="card">{thumb}'
            f'<p class="kicker">{esc(cat_name(a["category"]))}</p><h3><a href="{rel(src, "archives/" + a["slug"] + "/")}">{esc(a["title"])}</a></h3><p>{esc(a["summary"])}</p></article>')


def cat_name(cid):
    return next((c["name"] for c in CATEGORIES if c["id"] == cid), cid)


def build_archive(a):
    src = f"archives/{a['slug']}/"
    eps = [EP_BY[x] for x in a.get("episodes", []) if x in EP_BY]
    side = ["<aside class=\"sidebar\" aria-label=\"Related\">"]
    if eps:
        side.append("<h2>In the episodes</h2><ul>" + "".join(
            f'<li><a href="{rel(src, "episodes/" + e["slug"] + "/")}">{esc(e["title"])}</a> <small>({"published" if ep_status(e) == "published" else "upcoming"})</small></li>' for e in eps) + "</ul>")
    rel_a = [AR_BY[x] for x in a.get("related", []) if x in AR_BY]
    if rel_a:
        side.append("<h2>See also</h2><ul>" + "".join(f'<li><a href="{rel(src, "archives/" + r["slug"] + "/")}">{esc(r["title"])}</a></li>' for r in rel_a) + "</ul>")
    dq = [DQ_BY[x] for x in a.get("decisions", []) if x in DQ_BY]
    if dq:
        side.append("<h2>From the Department</h2><ul>" + "".join(f'<li><a href="{rel(src, "decisions/" + d["slug"] + "/")}">{esc(d["title"])}</a></li>' for d in dq) + "</ul>")
    side.append(f'<div class="btn-row">{yt_button(src, "The channel", ghost=True)}</div></aside>')
    body = (f'<p class="kicker"><a href="{rel(src, "archives/")}">Historical Archives</a> &middot; {esc(cat_name(a["category"]))}</p><h1>{esc(a["title"])}</h1>'
            f'<p class="dek">{esc(a["summary"])}</p>'
            f'<p class="entry-meta"><span>Era: {esc(a.get("era", ""))}</span><span>Filed {esc(a.get("filed", TODAY))}</span>'
            f'<span><a href="{rel(src, "corrections/")}">Report an error</a></span></p>'
            f'<div class="split"><div>{expand(src, a["body"])}</div>{"".join(side)}</div>')
    ld = [crumbs([("", "Home"), ("archives/", "Historical Archives"), (src, a["title"])]),
          {"@context": "https://schema.org", "@type": "Article", "headline": a["title"], "description": a["summary"], "author": org_ld(), "publisher": org_ld(),
           "datePublished": a.get("filed", TODAY), "dateModified": a.get("updated", a.get("filed", TODAY)), "mainEntityOfPage": absolute(src),
           "image": absolute(og_for(a.get("plate")))}]
    og = og_for(a.get("plate"))
    page(src, a["title"], a["summary"], body, nav="archives/", og_image=og, jsonld=ld, og_type="article")


# ------------------------------------------------------------------------------------------------ decisions
def build_decisions():
    src = "decisions/"
    cards = "".join(
        f'<article class="card"><p class="kicker">File No. {esc(d["file_no"])} &middot; {esc(d["where_when"])}</p>'
        f'<h3><a href="{rel(src, "decisions/" + d["slug"] + "/")}">{esc(d["title"])}</a></h3><p>{esc(d["summary"])}</p>'
        f'<p><span class="stamp">{esc(d["verdict"])}</span></p></article>' for d in DECISIONS)
    body = f"""<div class="dept-banner"><p class="file">Established for the purpose</p><h1>The Department of Questionable Decisions</h1>
<p class="dek" style="margin:0">Short reports on customs, laws, inventions and choices that seemed like a good idea at the time. Each is researched, sourced and filed with a verdict.</p></div>
<div class="cols-2 rule"><div><p class="dropcap">The Department does not exist, which has never stopped a government department. Its remit is simple. When the record shows people making a decision that is strange, spectacular, or both, the Department opens a file. It sets out what happened, how we know, and what the evidence can and cannot tell us. Then it issues a verdict. Verdicts are not binding. Neither, it turns out, were most of the decisions.</p></div>
<div><p>Every file is checked against its sources. Where historians disagree, the file says so. Where a well-loved story turns out to be a later invention, the file says that too, usually with some disappointment. Most files point to an episode where the subject turns up on screen.</p>
{note(src, "<p>I have been asked to say that no one in this Department is a qualified historian. I am not qualified to be anything. I simply read a great deal and remain unimpressed.</p>", "heckler-unimpressed")}</div></div>
<div class="section-head"><p class="kicker">Open files</p><h2>Reports</h2></div><div class="cols-3">{cards}</div>"""
    page(src, "The Department of Questionable Decisions", "Short, sourced reports on history's oddest customs, laws, inventions and decisions, with a verdict from a Victorian gentleman.",
         body, nav="decisions/", jsonld=[crumbs([("", "Home"), (src, "The Department of Questionable Decisions")])])
    for d in DECISIONS:
        dsrc = f"decisions/{d['slug']}/"
        eps = [EP_BY[x] for x in d.get("episodes", []) if x in EP_BY]
        ars = [AR_BY[x] for x in d.get("archives", []) if x in AR_BY]
        side = ["<aside class=\"sidebar\" aria-label=\"Related\"><h2>The file</h2>",
                f'<p>File No. {esc(d["file_no"])}<br>{esc(d["where_when"])}</p>']
        if eps:
            side.append("<h2>See it on screen</h2><ul>" + "".join(
                f'<li><a href="{rel(dsrc, "episodes/" + e["slug"] + "/")}">{esc(e["title"])}</a> <small>({"published" if ep_status(e) == "published" else "upcoming"})</small></li>' for e in eps) + "</ul>")
        if ars:
            side.append("<h2>In the Archives</h2><ul>" + "".join(f'<li><a href="{rel(dsrc, "archives/" + a["slug"] + "/")}">{esc(a["title"])}</a></li>' for a in ars) + "</ul>")
        others = [o for o in DECISIONS if o["slug"] != d["slug"]][:4]
        side.append("<h2>Other files</h2><ul>" + "".join(f'<li><a href="{rel(dsrc, "decisions/" + o["slug"] + "/")}">{esc(o["title"])}</a></li>' for o in others) + "</ul>")
        side.append(f'<div class="btn-row">{yt_button(dsrc, "The channel", ghost=True)}</div></aside>')
        body = (f'<p class="kicker"><a href="{rel(dsrc, "decisions/")}">The Department of Questionable Decisions</a> &middot; File No. {esc(d["file_no"])}</p>'
                f'<h1>{esc(d["title"])}</h1><p class="dek">{esc(d["summary"])}</p>'
                f'<div class="split"><div>{expand(dsrc, d["body"])}'
                + (plate(dsrc, d["plate"], d.get("plate_caption", "Drawn for our first episode."), "Exhibit.") if d.get("plate") else "")
                + f'<p><span class="verdict">Verdict: {esc(d["verdict"])}</span></p></div>{"".join(side)}</div>')
        ld = [crumbs([("", "Home"), ("decisions/", "The Department of Questionable Decisions"), (dsrc, d["title"])]),
              {"@context": "https://schema.org", "@type": "Article", "headline": d["title"], "description": d["summary"], "author": org_ld(), "publisher": org_ld(),
               "datePublished": d.get("filed", TODAY), "mainEntityOfPage": absolute(dsrc)}]
        og = og_for(d.get("plate"))
        page(dsrc, d["title"], d["summary"], body, nav="decisions/", og_image=og, jsonld=ld, og_type="article")


# ------------------------------------------------------------------------------------------------ home + pages
def build_home():
    src = ""
    pub = [e for e in EPISODES if ep_status(e) == "published"]
    up = [e for e in EPISODES if ep_status(e) != "published"]
    if pub:
        eps = '<div class="cols-3">' + "".join(ep_card(src, e) for e in pub[:3]) + "</div>"
    else:
        eps = "".join(ep_feature(src, e) for e in up[:1])
        if len(up) > 1:
            eps += '<div class="cols-3">' + "".join(ep_card(src, e) for e in up[1:]) + "</div>"
    dq = "".join(f'<li><a href="{rel(src, "decisions/" + d["slug"] + "/")}">{esc(d["title"])}</a><br><small>{esc(d["summary"])}</small></li>' for d in DECISIONS[:4])
    ar = "".join(f'<li><a href="{rel(src, "archives/" + a["slug"] + "/")}">{esc(a["title"])}</a></li>' for a in ARCHIVES[:7])
    body = f"""<section class="hero" aria-labelledby="hero-h">
  <div>
    <p class="kicker">From the desk of the Heckler</p>
    <h1 id="hero-h">History has made some interesting decisions.</h1>
    <p class="lede">Someone ought to have a word.</p>
    <p class="measure" style="margin-left:0">The History Heckler is an animated comedy about real history. A composed Victorian gentleman, entirely fictional, walks through the past and reports what people actually did, with sources. The history is true. The raised eyebrow is ours.</p>
    <div class="btn-row">{yt_button(src, "Watch on YouTube" if any(ep_status(x) == "published" for x in EPISODES) else "Visit the channel")}{subscribe_button(src, ghost=True)}</div>
  </div>
  <figure>{img(src, "heckler-figure.webp", "The Heckler: a black-ink gentleman in a small bowler hat, with a curled moustache and a closed-mouth smile, one hand on his hip and the other on a cane.", eager=True, sizes="300px")}
    <figcaption>The Heckler, unimpressed since 1890.</figcaption></figure>
</section>
<div class="section-head"><p class="kicker">The episodes</p><h2>{"Latest episodes" if pub else "Coming first"}</h2></div>
{eps}
<p style="text-align:center"><a href="{rel(src, 'episodes/')}">The full episode library</a></p>
{plate(src, "street_depth.webp", "A street in Rome, as drawn for our first episode: shops, awnings, laundry, a fountain, and a road with ruts worn by wagons that the law restricted until the tenth hour of the day.", "Plate II.")}
<div class="cols-2 rule">
  <section aria-labelledby="dq-h"><p class="kicker">A recurring feature</p><h2 id="dq-h" style="margin-top:.2em">The Department of Questionable Decisions</h2>
    <p>Short, sourced reports on customs, laws and inventions that seemed like a good idea at the time.</p><ul>{dq}</ul>
    <p><a href="{rel(src, 'decisions/')}">All files</a></p></section>
  <section aria-labelledby="ar-h"><p class="kicker">Reference</p><h2 id="ar-h" style="margin-top:.2em">The Historical Archives</h2>
    <p>An encyclopedia of the subjects in our episodes: what is documented, what is argued about, and where it comes from.</p><ul>{ar}</ul>
    <p><a href="{rel(src, 'archives/')}">Open the Archives</a></p></section>
</div>
<div class="fleuron" aria-hidden="true"></div>
<section class="cols-2" aria-labelledby="who-h">
  <div>{plate(src, "banner.webp", "The Heckler, composed, among some of history's louder personalities.", "Plate.")}</div>
  <div><p class="kicker">Who is this man?</p><h2 id="who-h" style="margin-top:.2em">Meet the Heckler</h2>
  <p>A gentleman from 1890s London who has read every page of human history and been disappointed by most of them. He is a fictional narrator, not a historian. He has opinions, a cane, and an expression that does not move.</p>
  <p><a href="{rel(src, 'heckler/')}">His particulars</a> &middot; <a href="{rel(src, 'methodology/')}">How we research</a> &middot; <a href="{rel(src, 'documented-and-dramatised/')}">What is real and what is comedy</a></p>
  <div class="btn-row">{subscribe_button(src)}</div></div>
</section>"""
    ld = [{"@context": "https://schema.org", "@type": "WebSite", "name": SITE["name"], "url": absolute(""), "description": SITE["description"], "publisher": org_ld(),
           "inLanguage": "en-GB"}, {"@context": "https://schema.org", **org_ld()}]
    page("", SITE["name"], SITE["description"], body, nav="", jsonld=ld)


def build_pages():
    for p in PAGES:
        src = p["path"]
        body = (f'<p class="kicker">{esc(p.get("kicker", "The History Heckler"))}</p><h1>{esc(p["title"])}</h1>'
                + (f'<p class="dek measure" style="margin-left:0">{esc(p["dek"])}</p>' if p.get("dek") else "") + expand(src, p["body"]))
        ld = [crumbs([("", "Home"), (src, p["title"])])]
        if p.get("ld_type"):
            ld.append({"@context": "https://schema.org", "@type": p["ld_type"], "name": p["title"], "url": absolute(src), "about": org_ld()})
        page(src, p["title"], p["description"], body, nav=p.get("nav", "-"), jsonld=ld)  # utility pages select no tab


def build_404():
    body = f"""<div class="measure" style="text-align:center"><p class="kicker">Error 404</p><h1>This page has been lost to history.</h1>
<p>Like the Library of Alexandria, but with less excuse. It may have moved, or it may never have existed, which is also true of several Roman emperors' best stories.</p>
{img("", "heckler-figure.webp", "The Heckler, unmoved.", eager=True, sizes="200px").replace("<img", "<img style=\"width:180px;margin:1rem auto\"")}
<p><a href="/{SITE['base_path'].strip('/')}/">Return to the front page</a></p></div>"""
    page("404.html", "Page not found", "This page could not be found.", body, noindex=True)
    # 404 lives at the site root, so its relative links already resolve.


def build_sitemap():
    urls = "".join(f"<url><loc>{absolute(p)}</loc><lastmod>{TODAY}</lastmod></url>" for p in SITEMAP)
    (OUT / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n', encoding="utf-8")
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {absolute('sitemap.xml')}\n", encoding="utf-8")


# ------------------------------------------------------------------------------------------------ images
def optimise_images():
    from PIL import Image, ImageChops, ImageFilter
    import numpy as np
    from scipy import ndimage
    src, dst = ROOT / "assets-src", ROOT / "static" / "img"
    dst.mkdir(parents=True, exist_ok=True)
    lock = src / "brand" / "HECKLER_LOGO_LOCKUP_1280.png"  # official logo: ink on white -> ink with alpha, so it sits on cream
    if lock.exists():
        rgba = Image.open(lock).convert("RGBA")
        ink = rgba.convert("L").point(lambda v: 255 - v)          # dark strokes -> opaque
        a = ImageChops.multiply(ink, rgba.getchannel("A"))       # and keep the file's own transparency
        out = Image.new("RGBA", rgba.size, (29, 24, 21, 0)); out.putalpha(a)
        out.save(dst / "logo-lockup.png", optimize=True)
        og = Image.new("RGBA", (1200, 630), (243, 230, 200, 255))
        lw = 900; lg = out.resize((lw, round(out.height * lw / out.width)), Image.LANCZOS)
        og.alpha_composite(lg, ((1200 - lw) // 2, (630 - lg.height) // 2))
        og.convert("RGB").save(dst / "og-card.png", optimize=True)
    banner = src / "brand" / "HECKLER_OFFICIAL_BANNER_2026-12-08.webp"
    if banner.exists():
        im = Image.open(banner).convert("RGB")
        for w in (800, 1600):
            im.resize((w, round(im.height * w / im.width)), Image.LANCZOS).save(dst / f"banner-{w}.webp", quality=84, method=6)
    # The Heckler figure, cut from the approved lockup itself: its ink shapes left of the wordmark. Nothing redrawn.
    A = np.array(out.getchannel("A")) > 40
    top = A[:530]
    lab, _ = ndimage.label(top, structure=np.ones((3, 3)))
    keep = np.zeros_like(A)
    for i, sl in enumerate(ndimage.find_objects(lab), 1):
        if sl[1].stop < 480:
            keep[:530][lab == i] = True
    ys, xs = np.where(keep)
    box = (int(xs.min()) - 6, int(ys.min()) - 6, int(xs.max()) + 7, int(ys.max()) + 7)
    mask = Image.fromarray((keep * 255).astype("uint8")).filter(ImageFilter.MaxFilter(5))
    fig = out.copy()
    fig.putalpha(ImageChops.multiply(out.getchannel("A"), mask))
    fig = fig.crop(box)
    fig.resize((round(fig.width * 600 / fig.height), 600), Image.LANCZOS).save(dst / "heckler-figure.webp", quality=92, method=6)
    (dst / "card").mkdir(exist_ok=True)
    fig.resize((round(fig.width * 900 / fig.height), 900), Image.LANCZOS).save(dst / "card" / "heckler-figure.webp", quality=92, method=6)
    head = fig.crop((round(fig.width * 0.18), 0, round(fig.width * 0.78), round(fig.height * 0.56)))
    for name, size in (("favicon.png", 64), ("apple-touch-icon.png", 180)):
        c = Image.new("RGBA", (size, size), (243, 230, 200, 255))
        bb = head.copy()
        bb.thumbnail((round(size * 0.92), round(size * 0.92)), Image.LANCZOS)
        c.alpha_composite(bb, ((size - bb.width) // 2, (size - bb.height) // 2))
        c.save(dst / name, optimize=True)


def measure_images():
    from PIL import Image
    for p in (ROOT / "static" / "img").glob("*"):
        try:
            with Image.open(p) as im:
                IMG_DIMS[p.name] = im.size
        except Exception:
            pass


def main():
    if "--images" in sys.argv:
        optimise_images()
    measure_images()
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    shutil.copytree(ROOT / "static", OUT / "static")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    build_home()
    build_episodes()
    build_archives()
    build_decisions()
    build_pages()
    build_404()
    build_sitemap()
    print(f"built {len(SITEMAP)} pages into {OUT}")


if __name__ == "__main__":
    main()
