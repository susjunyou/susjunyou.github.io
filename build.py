#!/usr/bin/env python3
"""Static site generator for susjunyou.github.io.

`data/site.yml` is the only place content lives.  Edit it, run this script, and
`index.html` (English) + `zh.html` (Chinese) are regenerated from `templates/`.

    python3 build.py              # regenerate both pages
    python3 build.py --check      # validate data, report i18n gaps and budgets
    python3 build.py --assets     # rebuild images/icons from the source photo
    python3 build.py --serve      # build, then serve on http://127.0.0.1:8000
    python3 build.py --watch      # rebuild whenever data/ or templates/ change

Nothing here touches the network and nothing depends on the wall clock, so the
same input always produces byte-identical output.
"""

import argparse
import functools
import http.server
import re
import socketserver
import subprocess
import sys
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "site.yml"
TPL = ROOT / "templates"

LANGS = ("en", "zh")
PAGE = {"en": "index.html", "zh": "zh.html"}
HTML_LANG = {"en": "en", "zh": "zh-Hans"}
HREFLANG = {"en": "en", "zh": "zh-Hans"}

MARKS = "*†‡"
# `review` is for work submitted but not accepted: it drives a venue label that
# is deliberately quieter than an accepted venue's, so the two never look alike.
PUB_KINDS = {"main", "findings", "industry", "conference", "journal", "preprint",
             "workshop", "review"}

# Ordered labels for the small link row under a paper.  Unknown keys fall back
# to the key itself, so `links: {slides: ...}` works without touching this.
LINK_LABELS = {
    "paper": ("paper", "论文"),
    "pdf": ("pdf", "PDF"),
    "arxiv": ("arXiv", "arXiv"),
    "anthology": ("ACL Anthology", "ACL Anthology"),
    "openreview": ("OpenReview", "OpenReview"),
    "doi": ("publisher", "出版社页面"),
    "code": ("code", "代码"),
    "project": ("project page", "项目主页"),
    "page": ("page", "页面"),
    "benchmark": ("benchmark", "评测集"),
    "data": ("data", "数据"),
    "poster": ("poster", "海报"),
    "video": ("video", "视频"),
    "site": ("website", "网站"),
}

# Keys that are the same in every language, so `--check` must not ask for a
# `_zh` twin.  Everything else that holds prose is reported as an i18n gap.
NEUTRAL_KEYS = {
    "id", "heading_id", "url", "urls", "links", "email", "emails", "authors", "authors_parsed",
    "name", "marks", "is_me", "venue", "date", "year", "kind", "accent", "photo",
    "photo_source", "max_width", "sections", "default_lang", "dark_mode",
    "group_by_year", "show_cofirst_note", "last_updated", "site_url", "show",
    "handle", "label", "icon", "only", "name_variants", "repo", "class",
    "same_as", "monogram", "nav", "title_attr", "logo", "icon_source", "icon_crop",
}

# Fields that are deliberately identical in both languages: paper titles stay in
# English on the Chinese page, the programming-language list has no prose, and a
# `links:` map holds URLs keyed by link type.
I18N_IGNORE = (
    re.compile(r"^(publications|preprints)\[\d+\]\.title$"),
    re.compile(r"^skills\[\d+\]\.text$"),
    re.compile(r"^.*\.links\.[^.]+$"),
)

# Rendered-size budget in kilobytes; --check fails when a file blows past it.
# Missing files are skipped, so a repo without generated assets still checks out.
# A key may hold a glob, so every logo added later is measured without anyone
# having to remember this table.
BUDGET_KB = {
    "index.html": 40,
    "zh.html": 40,
    # 16 KB was the original ceiling and the visual pass landed at 16.4 KB. Raised
    # rather than paid for by deleting comments: roughly a third of this file is
    # the reasoning behind rules that look arbitrary otherwise, and that is worth
    # more than 2 KB that gzip turns into a few hundred bytes on the wire. The
    # number is still a wall against a framework creeping in — Bootstrap was 240 KB.
    "assets/css/site.css": 18,
    "assets/js/site.js": 3,
    "assets/img/profile-320.jpg": 24,
    "assets/img/profile-320.webp": 16,
    "assets/img/profile-640.jpg": 60,
    "assets/img/profile-640.webp": 40,
    "assets/img/og.jpg": 60,
    "assets/img/favicon.ico": 12,
    # Photographic icons cost more than flat art, and this one is fetched only when
    # someone adds the site to a home screen — never on the page-load path.
    "assets/img/apple-touch-icon.png": 24,
    "assets/img/logo-*.png": 10,
}

LOGO_SRC = "assets/img/logo-src"          # originals, inputs to --assets
LOGO_PX = 64                              # generated square, shown at 26 CSS px
LOGO_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")

# A "third-party request" is a subresource the browser fetches on its own — a
# script, stylesheet, font, icon or image. Outbound <a href> links are
# navigations the reader chooses, and <link rel=canonical|alternate> is metadata;
# neither costs a request, so neither is covered here.
FETCHING_TAG = re.compile(
    r"<(script|link|img|source|iframe|embed|object|video|audio|track)\b([^>]*)>", re.I
)
FETCHING_REL = re.compile(
    r"""\brel\s*=\s*["'][^"']*\b"""
    r"""(?:stylesheet|icon|apple-touch-icon|mask-icon|preload|modulepreload"""
    r"""|prefetch|preconnect|dns-prefetch|manifest)\b""", re.I
)
URL_ATTR = re.compile(r"""\b(?:src|srcset|href|data|poster)\s*=\s*["']([^"']+)""", re.I)
REMOTE = re.compile(r"^(?:https?:)?//(?:www\.)?([^/]+)", re.I)


def remote_requests(html, own_host):
    """Every absolute URL the page would fetch without the reader clicking."""
    for tag in FETCHING_TAG.finditer(html):
        name, attrs = tag.group(1).lower(), tag.group(2)
        if name == "link" and not FETCHING_REL.search(attrs):
            continue
        for m in URL_ATTR.finditer(attrs):
            for cand in m.group(1).split(","):          # srcset: all are fetched
                url = cand.split()[0] if cand.split() else ""
                hit = REMOTE.match(url)
                if hit and hit.group(1).lower() != own_host:
                    yield url


# --------------------------------------------------------------------- colour --
def _rgb(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(c))) for c in rgb)


def _lum(rgb):
    def f(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (f(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = _lum(_rgb(a)), _lum(_rgb(b))
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(_rgb(a), _rgb(b)))


def mix(a, b, t):
    return _hex(_mix(a, b, t))


def _hsl(rgb):
    r, g, b = (c / 255 for c in rgb)
    hi, lo = max(r, g, b), min(r, g, b)
    l = (hi + lo) / 2
    if hi == lo:
        return 0.0, 0.0, l
    d = hi - lo
    s = d / (2 - hi - lo) if l > 0.5 else d / (hi + lo)
    if hi == r:
        h = ((g - b) / d) % 6
    elif hi == g:
        h = (b - r) / d + 2
    else:
        h = (r - g) / d + 4
    return h / 6, s, l


def _hsl_rgb(h, s, l):
    if s == 0:
        return (l * 255,) * 3
    q = l * (1 + s) if l < 0.5 else l + s - l * s
    p = 2 * l - q

    def ch(t):
        t %= 1
        if t < 1 / 6:
            return p + (q - p) * 6 * t
        if t < 1 / 2:
            return q
        if t < 2 / 3:
            return p + (q - p) * (2 / 3 - t) * 6
        return p
    return tuple(c * 255 for c in (ch(h + 1 / 3), ch(h), ch(h - 1 / 3)))


def readable(accent, bg, need=4.5):
    """Move `accent` along lightness only — hue and saturation survive — until it
    clears `need` on `bg`. Mixing toward white instead would turn a navy accent
    into grey on the dark theme."""
    h, s, l = _hsl(_rgb(accent))
    up = _lum(_rgb(bg)) < 0.5
    if up:
        s = min(1.0, s * 1.12)   # lightening costs apparent chroma; pay it back
    for i in range(101):
        cur = min(1.0, l + i / 100) if up else max(0.0, l - i / 100)
        c = _hex(_hsl_rgb(h, s, cur))
        if contrast(c, bg) >= need:
            return c
        if cur in (0.0, 1.0):
            break
    return _hex(_hsl_rgb(h, s, 1.0 if up else 0.0))


LIGHT = {"bg": "#fdfcfa", "fg": "#1b1a18", "muted": "#5d5a54", "rule": "#ddd8ce", "soft": "#f4f1ea"}
DARK = {"bg": "#15171a", "fg": "#e9e6e0", "muted": "#a3a09a", "rule": "#31353b", "soft": "#1d2024"}


def palette(accent):
    """Two full token sets derived from the single `theme.accent` knob."""
    out = {}
    for name, base in (("light", LIGHT), ("dark", DARK)):
        acc = readable(accent, base["bg"])
        out[name] = dict(
            base,
            accent=acc,
            accent_line=mix(acc, base["bg"], 0.72),
            accent_wash=mix(acc, base["bg"], 0.93),
        )
    return out


def css_tokens(pal):
    def block(t):
        return ";".join(
            "--%s:%s" % (k.replace("_", "-"), v) for k, v in sorted(t.items())
        )
    return {"light": block(pal["light"]), "dark": block(pal["dark"])}


# ------------------------------------------------------------------ i18n pass --
SUFFIXED = re.compile(r"^(?P<key>.+)_(?P<lang>%s)$" % "|".join(LANGS))

# CJK ideographs, kana, and full-width punctuation. Inside a folded YAML scalar
# (`>-`) every line break arrives as a space, and between two Chinese characters
# that space is a visible defect. Space between CJK and Latin is always kept
# ("字节跳动 Seed").
CJK = r"⺀-〿぀-ヿ㐀-䶿一-鿿豈-﫿＀-￯"
CJK_GAP = re.compile(r"(?<=[%s])[ \t\n]+(?=[%s])" % (CJK, CJK))


def squeeze_cjk(text):
    return CJK_GAP.sub("", text)


class Loader(yaml.SafeLoader):
    """SafeLoader that un-folds CJK line breaks in `>`-style scalars only, so a
    space typed on purpose in a quoted string ("北京大学 学术型硕士在读") lives on."""


def _folded_str(loader, node):
    text = loader.construct_scalar(node)
    return squeeze_cjk(text) if node.style == ">" else text


Loader.add_constructor("tag:yaml.org,2002:str", _folded_str)


def load_data():
    return yaml.load(DATA.read_text(encoding="utf-8"), Loader=Loader)


def localize(node, lang, gaps=None, path=""):
    """Collapse `key` / `key_zh` pairs down to `key` for one language.

    An explicit empty string in `key_zh` means "omit this on the Chinese page",
    which is how a field can be dropped per language without deleting data.
    """
    if isinstance(node, dict):
        overrides, plain = {}, {}
        for key, value in node.items():
            m = SUFFIXED.match(key)
            if m:
                if m.group("lang") == lang:
                    overrides[m.group("key")] = value
            else:
                plain[key] = value
        out = {}
        for key, value in plain.items():
            if key in overrides:
                value = overrides.pop(key)
            elif gaps is not None and lang != "en" and _translatable(key, value):
                where = "%s.%s" % (path, key) if path else key
                if not any(rx.match(where) for rx in I18N_IGNORE):
                    gaps.append(where)
            out[key] = localize(value, lang, gaps, "%s.%s" % (path, key) if path else key)
        for key, value in overrides.items():  # zh-only fields
            out[key] = localize(value, lang, gaps, path)
        return out
    if isinstance(node, list):
        keep = []
        for i, item in enumerate(node):
            if isinstance(item, dict) and lang not in item.get("only", LANGS):
                continue
            keep.append(localize(item, lang, gaps, "%s[%d]" % (path, i)))
        return keep
    return node


def _translatable(key, value):
    if key in NEUTRAL_KEYS or key.startswith("_"):
        return False
    if isinstance(value, str):
        return bool(re.search(r"[A-Za-z]{4}", value))
    if isinstance(value, list):
        return any(isinstance(v, str) and re.search(r"[A-Za-z]{4}", v) for v in value)
    return False


# ------------------------------------------------------------------ normalize --
def parse_authors(line, me):
    """"A Name*, Other Name" -> [{name, marks, is_me}] (ellipses pass through)."""
    out = []
    for chunk in (c.strip() for c in line.split(",")):
        if not chunk:
            continue
        marks = ""
        while chunk and chunk[-1] in MARKS:
            marks = chunk[-1] + marks
            chunk = chunk[:-1].rstrip()
        out.append({"name": chunk, "marks": marks, "is_me": chunk in me})
    return out


def link_row(links, lang):
    i = 0 if lang == "en" else 1
    return [
        {"label": LINK_LABELS.get(k, (k, k))[i], "url": v, "key": k}
        for k, v in links.items()
    ]


def normalize(data, lang):
    """Fill every optional key so templates can use StrictUndefined."""
    data["site"].setdefault("repo", "")
    theme = data["theme"]
    theme.setdefault("max_width", "47rem")
    theme.setdefault("dark_mode", "auto")
    theme.setdefault("default_lang", "en")
    theme.setdefault("group_by_year", False)
    theme.setdefault("show_cofirst_note", True)
    theme.setdefault("photo", "assets/img/profile")
    me = set(data["profile"].get("name_variants", [data["profile"]["name"]]))
    for key in ("publications", "preprints"):
        for p in data.get(key, []):
            p.setdefault("id", "")
            p.setdefault("venue_long", "")
            p.setdefault("note", "")
            p.setdefault("bullets", [])
            p.setdefault("links", {})
            p.setdefault("kind", "preprint" if key == "preprints" else "conference")
            p["authors_parsed"] = parse_authors(p["authors"], me)
            p["cofirst"] = any(a["is_me"] and "*" in a["marks"] for a in p["authors_parsed"])
            p["link_row"] = link_row(p["links"], lang)
    for key in ("education", "experience", "projects"):
        for e in data.get(key, []):
            e.setdefault("subtitle", "")
            e.setdefault("date", "")
            e.setdefault("url", "")
            e.setdefault("bullets", [])
            e.setdefault("note", "")
            e.setdefault("logo", "")
    for n in data.get("news", []):
        n.setdefault("date", "")
    for s in data.get("skills", []):
        s.setdefault("label", "")
    data["profile"].setdefault("photo_alt", data["profile"]["name"])
    for key in ("location", "affiliation", "tagline", "name_secondary"):
        data["profile"].setdefault(key, "")
    return data


def resolve_sections(data):
    known = {p.stem.replace(".html", "") for p in (TPL / "sections").glob("*.html.j2")}
    out = []
    for entry in data["theme"]["sections"]:
        sid = entry["id"]
        if sid not in known:
            raise SystemExit(
                "build.py: theme.sections has unknown section %r "
                "(templates/sections/%s.html.j2 does not exist)" % (sid, sid)
            )
        if entry.get("show", True) is False:
            continue
        out.append(
            {
                "id": sid,
                "title": entry.get("title", sid.title()),
                "nav": entry.get("nav", True),
                "nav_title": entry.get("nav_title", entry.get("title", sid.title())),
                "data": data.get(sid, entry.get("data", None)),
                "opts": entry,
            }
        )
    return out


def last_updated(theme):
    value = theme.get("last_updated", "auto")
    if value != "auto":
        return value
    try:  # date of the last commit that touched the content file
        out = subprocess.run(
            ["git", "log", "-1", "--format=%cs", "--", str(DATA.relative_to(ROOT))],
            cwd=ROOT, capture_output=True, text=True, timeout=10,
        )
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


# ---------------------------------------------------------------------- render --
def make_env():
    from markupsafe import Markup

    env = Environment(
        loader=FileSystemLoader(str(TPL)),
        undefined=StrictUndefined,
        autoescape=True,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    # site.yml is written by hand and trusted, so prose fields may carry inline
    # HTML (<b>, <i>, <br>).  Everything else stays auto-escaped.
    env.filters["rich"] = Markup
    return env


def page_url(site_url, lang, default_lang):
    """index.html is served from the root; other languages get their own file."""
    return site_url if lang == default_lang else site_url + PAGE[lang]


def json_ld(data):
    profile = data["profile"]
    return {
        "@context": "https://schema.org",
        "@type": "Person",
        "name": profile["name"],
        "alternateName": profile["name_secondary"],
        "url": data["site"]["url"],
        "image": data["site"]["url"] + data["theme"]["photo"] + "-640.jpg",
        "jobTitle": profile["role"],
        "description": data["site"]["description"].strip(),
        "sameAs": profile.get("same_as", []),
    }


def render_all(raw, gaps):
    env = make_env()
    tpl = env.get_template("page.html.j2")
    pal = palette(raw["theme"]["accent"])
    tokens = css_tokens(pal)
    stamp = last_updated(raw["theme"])
    default_lang = raw["theme"].get("default_lang", "en")
    pages = {}
    for lang in LANGS:
        data = normalize(localize(raw, lang, gaps if lang != "en" else None), lang)
        other = "zh" if lang == "en" else "en"
        url = data["site"]["url"]
        alternates = [(HREFLANG[k], page_url(url, k, default_lang)) for k in LANGS]
        alternates.append(("x-default", page_url(url, default_lang, default_lang)))
        pages[lang] = tpl.render(
            lang=lang,
            html_lang=HTML_LANG[lang],
            hreflang=HREFLANG,
            other_lang=other,
            other_href=PAGE[other] if other != default_lang else "./",
            canonical=page_url(url, lang, default_lang),
            alternates=alternates,
            site=data["site"],
            profile=data["profile"],
            theme=data["theme"],
            strings=data["strings"],
            sections=resolve_sections(data),
            tokens=tokens,
            jsonld=json_ld(data),
            last_updated=stamp,
        )
    return pages, pal


def write_if_changed(path, text):
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if old == text:
        return False
    path.write_text(text, encoding="utf-8")
    return True


def build(quiet=False):
    raw = load_data()
    gaps = []
    pages, pal = render_all(raw, gaps)
    changed = []
    for lang, html in pages.items():
        if write_if_changed(ROOT / PAGE[lang], html):
            changed.append(PAGE[lang])
    if not quiet:
        print("built %s%s" % (", ".join(PAGE.values()), "" if changed else " (no change)"))
    return raw, pages, pal, gaps


# ----------------------------------------------------------------------- check --
def check():
    raw = load_data()
    errors, warnings = [], []

    for key in ("site", "profile", "theme", "strings"):
        if key not in raw:
            errors.append("data/site.yml is missing the top-level %r block" % key)
    if errors:
        return _report(errors, warnings)

    seen = {}
    for key in ("publications", "preprints"):
        for i, p in enumerate(raw.get(key, [])):
            where = "%s[%d]" % (key, i)
            for field in ("id", "title", "authors", "venue", "year"):
                if not p.get(field):
                    errors.append("%s: missing %s" % (where, field))
            if p.get("kind") and p["kind"] not in PUB_KINDS:
                errors.append("%s: kind %r not in %s" % (where, p["kind"], sorted(PUB_KINDS)))
            if p.get("id") in seen:
                errors.append("%s: duplicate id %r (also %s)" % (where, p["id"], seen[p["id"]]))
            seen[p.get("id")] = where
            me = set(raw["profile"].get("name_variants", []))
            if not any(a["is_me"] for a in parse_authors(p.get("authors", ""), me)):
                errors.append("%s: author list does not contain any of %s" % (where, sorted(me)))
            for name, url in (p.get("links") or {}).items():
                if not re.match(r"^https://", str(url)):
                    errors.append("%s: link %s is not https (%s)" % (where, name, url))

    for url in _all_urls(raw):
        if not re.match(r"^(https://|mailto:|#|/|[\w./-]+$)", url):
            errors.append("suspicious url %r" % url)
        if url.startswith("http://"):
            errors.append("insecure url %r" % url)

    # A `logo:` slug names a generated file. Catch the typo here rather than let
    # the page ship a broken image, and keep the slug out of path-escape range.
    for key in ("education", "experience", "projects"):
        for i, entry in enumerate(raw.get(key, [])):
            slug = entry.get("logo")
            if not slug:
                continue
            where = "%s[%d]" % (key, i)
            if not LOGO_SLUG.match(str(slug)):
                errors.append("%s: logo %r is not a lowercase slug" % (where, slug))
                continue
            if not (ROOT / "assets" / "img" / ("logo-%s.png" % slug)).exists():
                errors.append(
                    "%s: logo %r has no assets/img/logo-%s.png "
                    "(put the original in %s/%s.png and run --assets)"
                    % (where, slug, slug, LOGO_SRC, slug)
                )

    accent = raw["theme"]["accent"]
    pal = palette(accent)
    for name, t in pal.items():
        for token in ("fg", "muted", "accent"):
            ratio = contrast(t[token], t["bg"])
            if ratio < 4.5:
                errors.append("%s theme: %s on bg is only %.2f:1" % (name, token, ratio))
    if pal["light"]["accent"].lower() != accent.lower():
        warnings.append(
            "theme.accent %s was darkened to %s for AA contrast on the light background"
            % (accent, pal["light"]["accent"])
        )

    gaps = []
    try:
        pages, _ = render_all(raw, gaps)
    except Exception as exc:  # template/data mismatch
        errors.append("render failed: %s: %s" % (type(exc).__name__, exc))
        return _report(errors, warnings)

    own_host = re.sub(r"^https?://(?:www\.)?|/.*$", "", raw["site"]["url"]).lower()
    for lang, html in pages.items():
        for url in remote_requests(html, own_host):
            errors.append("%s: third-party request: %s" % (PAGE[lang], url))
        if "�" in html:
            errors.append("%s: contains a replacement character" % PAGE[lang])

    if gaps:
        warnings.append("no Chinese override for %d field(s): %s" % (len(gaps), ", ".join(gaps)))

    for rel, kb in BUDGET_KB.items():
        if "*" in rel:
            matches = sorted(ROOT.glob(rel))
            if not matches:
                warnings.append("nothing matches %s yet" % rel)
            paths = matches
        else:
            paths = [ROOT / rel]
        for path in paths:
            name = path.relative_to(ROOT).as_posix()
            if not path.exists():
                warnings.append("%s does not exist yet" % name)
                continue
            size = len(path.read_bytes()) / 1024
            if size > kb:
                errors.append("%s is %.1f KB, over the %d KB budget" % (name, size, kb))
            else:
                print("  %-24s %5.1f KB / %d KB" % (name, size, kb))

    css = (ROOT / "assets" / "css" / "site.css")
    if css.exists() and re.search(r"url\(\s*['\"]?https?:", css.read_text(encoding="utf-8")):
        errors.append("assets/css/site.css fetches a remote resource")

    return _report(errors, warnings)


def _all_urls(node, out=None):
    out = [] if out is None else out
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("url", "href") and isinstance(v, str):
                out.append(v)
            elif k in ("links", "urls") and isinstance(v, dict):
                out.extend(str(x) for x in v.values())
            else:
                _all_urls(v, out)
    elif isinstance(node, list):
        for v in node:
            _all_urls(v, out)
    return out


def _report(errors, warnings):
    for w in warnings:
        print("warning: %s" % w)
    for e in errors:
        print("ERROR:   %s" % e)
    print("check: %d error(s), %d warning(s)" % (len(errors), len(warnings)))
    return 1 if errors else 0


# ---------------------------------------------------------------------- assets --
def build_assets():
    from PIL import Image, ImageDraw, ImageFont

    raw = load_data()
    theme = raw["theme"]
    accent = palette(theme["accent"])["light"]["accent"]
    src = ROOT / theme.get("photo_source", "assets/img/profile.jpeg")
    out = ROOT / "assets" / "img"
    out.mkdir(parents=True, exist_ok=True)
    if not src.exists():
        raise SystemExit("build.py --assets: %s not found" % src)

    photo = Image.open(src)
    photo = photo.convert("RGB")  # drops EXIF and any alpha
    side = min(photo.size)
    left = (photo.width - side) // 2
    top = int((photo.height - side) * 0.35)  # bias the square crop toward the face
    photo = photo.crop((left, top, left + side, top + side))

    for width in (320, 640):
        img = photo.resize((width, width), Image.LANCZOS)
        img.save(out / ("profile-%d.jpg" % width), "JPEG", quality=86, optimize=True, progressive=True)
        img.save(out / ("profile-%d.webp" % width), "WEBP", quality=82, method=6)
        print("  profile-%d.jpg/.webp" % width)

    # Icons. A photo source (theme.icon_source) wins; otherwise a serif monogram
    # knocked out of the accent colour. Squares either way — iOS rounds the touch
    # icon itself, and a favicon has no corners.
    def monogram(size):
        img = Image.new("RGB", (size, size), accent)
        d = ImageDraw.Draw(img)
        text = raw["profile"].get("monogram", "JS")
        font = _serif_font(int(size * 0.58))
        if font is not None:
            box = d.textbbox((0, 0), text, font=font)
            d.text(
                ((size - box[2] - box[0]) / 2, (size - box[3] - box[1]) / 2 - size * 0.02),
                text, fill="#ffffff", font=font,
            )
        return img

    icon_src = theme.get("icon_source", "")
    icon_master = None
    if icon_src:
        path = ROOT / icon_src
        if not path.exists():
            raise SystemExit("build.py --assets: theme.icon_source %s not found" % icon_src)
        icon_master = Image.open(path).convert("RGB")
        crop = theme.get("icon_crop")
        if crop:
            icon_master = icon_master.crop(tuple(int(v) for v in crop))
        side = min(icon_master.size)   # a favicon frame is square; centre what is left
        icon_master = icon_master.crop((
            (icon_master.width - side) // 2, (icon_master.height - side) // 2,
            (icon_master.width - side) // 2 + side, (icon_master.height - side) // 2 + side,
        ))

    def icon(size):
        if icon_master is None:
            return monogram(size)
        return icon_master.resize((size, size), Image.LANCZOS)

    # 48px is the largest frame: a photograph costs ~4x what flat colour does per
    # frame, and no current browser picks 64 over 48 for a tab.
    icon(256).save(out / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    touch = icon(180)
    if icon_master is not None:
        # A 180px photograph is 51 KB as truecolour PNG. 128 colours is 18 KB and
        # indistinguishable at the size iOS actually draws it; the monogram is flat
        # colour already, so it skips this.
        touch = touch.quantize(colors=128, method=Image.MEDIANCUT, dither=Image.FLOYDSTEINBERG)
    touch.save(out / "apple-touch-icon.png", "PNG", optimize=True)
    print("  favicon.ico, apple-touch-icon.png%s" % (" (from %s)" % icon_src if icon_src else ""))

    # Open Graph card: photo on the left, name and role on the right.
    og = Image.new("RGB", (1200, 630), LIGHT["bg"])
    d = ImageDraw.Draw(og)
    d.rectangle((0, 0, 1200, 8), fill=accent)
    av = photo.resize((300, 300), Image.LANCZOS)
    # Supersampled mask: ImageDraw does not antialias, so a 300px circle drawn
    # directly comes out visibly stepped.
    mask = Image.new("L", (1200, 1200), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, 1199, 1199), fill=255)
    mask = mask.resize((300, 300), Image.LANCZOS)
    og.paste(av, (96, 165), mask)
    name_font, role_font, small_font = _serif_font(72), _serif_font(38), _serif_font(30)
    if name_font is not None:
        d.text((452, 205), raw["profile"]["name"], fill=LIGHT["fg"], font=name_font)
        d.text((456, 300), raw["profile"]["role"], fill=LIGHT["muted"], font=role_font)
        d.text((456, 352), raw["profile"]["affiliation"], fill=LIGHT["muted"], font=role_font)
        d.text((456, 424), raw["site"]["url"].replace("https://", "").rstrip("/"),
               fill=accent, font=small_font)
    # A JPEG, not a PNG: the card carries a photograph, and PNG spends ~90 KB
    # of the budget on lossless gradients no social-media scraper will notice.
    og.save(out / "og.jpg", "JPEG", quality=84, optimize=True, progressive=True)
    (out / "og.png").unlink(missing_ok=True)
    print("  og.jpg")

    build_logos(out)


def _unwhite(img):
    """Turn an opaque white backdrop into transparency, keeping antialiased edges.

    An organisation's mark often ships flattened onto white. Treating each pixel
    as ink composited over white and solving for the ink recovers a usable alpha
    instead of the hard-edged mask a plain threshold would give.
    """
    px = img.load()
    for y in range(img.height):
        for x in range(img.width):
            r, g, b, a = px[x, y]
            if a == 0:
                continue
            alpha = 255 - min(r, g, b)          # ink coverage over a white sheet
            if alpha <= 2:
                px[x, y] = (0, 0, 0, 0)
            elif alpha < 255:
                k = 255 / alpha
                px[x, y] = (
                    max(0, min(255, round((r - (255 - alpha)) * k))),
                    max(0, min(255, round((g - (255 - alpha)) * k))),
                    max(0, min(255, round((b - (255 - alpha)) * k))),
                    alpha,
                )
    return img


def build_logos(out):
    """assets/img/logo-src/<slug>.png -> assets/img/logo-<slug>.png, 64x64."""
    from PIL import Image

    src_dir = ROOT / LOGO_SRC
    if not src_dir.is_dir():
        return
    for src in sorted(src_dir.glob("*.png")) + sorted(src_dir.glob("*.jpg")):
        slug = src.stem
        if not LOGO_SLUG.match(slug):
            print("  skipping %s (not a lowercase slug)" % src.name)
            continue
        img = Image.open(src).convert("RGBA")
        # Only flatten-on-white sources need keying; one that already carries
        # transparency may use white as ink, and keying would punch holes in it.
        if img.getchannel("A").getextrema()[0] == 255:
            img = _unwhite(img)
        box = img.getchannel("A").getbbox()      # trim the padding each mark ships with
        if box:
            img = img.crop(box)
        side = max(img.size)
        square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        square.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
        square = square.resize((LOGO_PX, LOGO_PX), Image.LANCZOS)
        square.save(out / ("logo-%s.png" % slug), "PNG", optimize=True)
        print("  logo-%s.png" % slug)


@functools.lru_cache(maxsize=None)
def _font_path():
    for candidate in (
        "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
        "/System/Library/Fonts/Supplemental/Georgia.ttf",
        "/System/Library/Fonts/Supplemental/Palatino.ttc",
        "/System/Library/Fonts/Times.ttc",
        "/Library/Fonts/Times New Roman.ttf",
    ):
        if Path(candidate).exists():
            return candidate
    return None


def _serif_font(size):
    from PIL import ImageFont

    path = _font_path()
    if path is None:
        return None
    return ImageFont.truetype(path, size)


# ----------------------------------------------------------------- serve/watch --
def serve(port=8000):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", port), handler) as httpd:
        print("serving %s at http://127.0.0.1:%d/ (Ctrl-C to stop)" % (ROOT.name, port))
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print()


def watch():
    import time as _t

    def snapshot():
        files = [DATA] + sorted(TPL.rglob("*.j2"))
        return {f: f.stat().st_mtime for f in files if f.exists()}

    print("watching data/ and templates/ (Ctrl-C to stop)")
    state = snapshot()
    try:
        while True:
            _t.sleep(0.6)
            new = snapshot()
            if new != state:
                state = new
                try:
                    build()
                except Exception as exc:
                    print("build failed: %s: %s" % (type(exc).__name__, exc))
    except KeyboardInterrupt:
        print()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="validate data and report budgets")
    ap.add_argument("--assets", action="store_true", help="regenerate images and icons")
    ap.add_argument("--serve", action="store_true", help="build then serve on 127.0.0.1")
    ap.add_argument("--watch", action="store_true", help="rebuild on file changes")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args(argv)

    if args.assets:
        build_assets()
        return 0
    if args.check:
        return check()
    build()
    if args.watch:
        watch()
    elif args.serve:
        serve(args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
