"""Build the documentation pages from the Markdown already in the repository.

Run it before every build (the docs workflow does):

    python manual/gen_pages.py && mkdocs build
    python manual/gen_pages.py --strict      # CI: a broken source link fails

It writes the pages below into manual/ and lists them in manual/.generated;
they are git-ignored, so each text keeps a single source. A plain script
rather than an MkDocs plugin, so any builder that reads mkdocs.yml (MkDocs,
Zensical) can use its output. Each page's front matter carries `edit_url`,
the source file on GitHub, which the edit button uses (manual/overrides/).

  README.md                    -> start/about.md (the home page,
                                  manual/index.md, is hand-written)
  kitherm/docs/INSTALL.md      -> start/install.md
  CHANGELOG.md                 -> release-notes.md
  kitherm/README.md            -> start/*.md, steps/*.md, reference/*.md
                                  (split at its "## " headings; "The steps"
                                  also at its numbered items)
  kitherm/docs/OWN_SOLVER.md   -> reference/own-solver.md
  examples/*/README.md         -> examples/*.md
  case_studies/*/*.md          -> case-studies/<study>/{index,report,log}.md
  docs/*/README.md             -> background/*.md
  docs/decks.json              -> case-studies/index.md (with the preview
                                  pictures in docs/deck_thumbs/)

Links are rewritten for the site: to a page made here, to a copy of an image
or PDF (under files/, at its repository path), or else to the file on GitHub.
GitHub-only Markdown (alerts, lists without a blank line before them) is
turned into what Python-Markdown expects.
"""
from __future__ import annotations

import json
import posixpath
import re
import sys
import unicodedata
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "manual"
MANIFEST = OUT / ".generated"
REPO_URL = "https://github.com/samerps/KiTherm"
BRANCH = "main"
COPY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".pdf", ".mp4", ".webm"}
MAX_COPY_BYTES = 20 * 1024 * 1024          # bigger files are linked on GitHub instead

# kitherm/README.md "## The steps": the README's order and the internal step
# ids used in docs/decks.json (see CLAUDE.md).
STEP_IDS = [1, 2, 9, 3, 10, 4, 5, 6, 7]

# kitherm/README.md sections: "## " heading -> site page (others go to
# reference/<slug>.md).
SECTION_PAGES = {
    "What you need": "start/what-you-need.md",
    "Start": "start/start.md",
    "The steps": "steps/index.md",
}

warnings: list[str] = []


# ---------------------------------------------------------------- helpers

def slugify(text: str) -> str:
    """Python-Markdown's toc slug, after stripping inline Markdown."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("`", "").replace("*", "").replace("_", " ")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^\w\s-]", "", text).strip().lower()
    return re.sub(r"[-\s]+", "-", text)


def norm_anchor(anchor: str) -> str:
    """Compare GitHub and Python-Markdown anchors (GitHub keeps '--')."""
    return re.sub(r"-+", "-", anchor.lower()).strip("-")


def first_heading(text: str, fallback: str) -> str:
    m = re.search(r"^# (.+)$", text, re.M)
    return m.group(1).strip() if m else fallback


def split_fences(text: str):
    """Yield (is_code, chunk) so rewrites skip fenced code blocks."""
    out, buf, in_code, fence = [], [], False, ""
    for line in text.splitlines(keepends=True):
        m = re.match(r"^\s*(```+|~~~+)", line)
        if m and (not in_code or m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence)):
            if not in_code:
                if buf:
                    out.append((False, "".join(buf)))
                buf, in_code, fence = [line], True, m.group(1)
            else:
                buf.append(line)
                out.append((True, "".join(buf)))
                buf, in_code = [], False
            continue
        buf.append(line)
    if buf:
        out.append((in_code, "".join(buf)))
    return out


def map_prose(text: str, fn) -> str:
    return "".join(chunk if code else fn(chunk) for code, chunk in split_fences(text))


# ------------------------------------------------- GitHub -> Python-Markdown

ALERT = re.compile(r"^> \[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*\n((?:>.*\n?)*)", re.M)
ALERT_KIND = {"NOTE": "note", "TIP": "tip", "IMPORTANT": "info",
              "WARNING": "warning", "CAUTION": "danger"}


def github_alerts(text: str) -> str:
    def repl(m):
        body = [re.sub(r"^> ?", "", ln) for ln in m.group(2).splitlines()]
        inner = "\n".join(("    " + ln) if ln.strip() else "" for ln in body)
        return f"!!! {ALERT_KIND[m.group(1)]}\n\n{inner}\n\n"
    return ALERT.sub(repl, text)


LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d+\.)\s")
TABLE_ROW = re.compile(r"^\s*\|")


def blank_before_blocks(text: str) -> str:
    """GitHub starts a list or table right after a paragraph line;
    Python-Markdown needs a blank line first."""
    lines = text.split("\n")
    out = []
    for line in lines:
        prev = out[-1] if out else ""
        starts_list = LIST_ITEM.match(line) and prev.strip() and not LIST_ITEM.match(prev) \
            and not prev.startswith((" ", "\t")) and not TABLE_ROW.match(prev)
        starts_table = TABLE_ROW.match(line) and prev.strip() and not TABLE_ROW.match(prev)
        if starts_list or starts_table:
            out.append("")
        out.append(line)
    return "\n".join(out)


def shift_headings(text: str, by: int) -> str:
    def repl(m):
        level = max(1, len(m.group(1)) + by)
        return "#" * level + m.group(2)
    return map_prose(text, lambda t: re.sub(r"^(#{1,6})(\s.*)$", repl, t, flags=re.M))


def dedent(text: str, n: int) -> str:
    return "\n".join(ln[n:] if ln[:n].strip() == "" else ln.lstrip() for ln in text.split("\n"))


# ------------------------------------------------------------- the pages

class Page:
    def __init__(self, path: str, source: str, text: str):
        self.path = path              # site path, e.g. "steps/board.md"
        self.source = source          # repo path of the Markdown it comes from
        self.text = text


pages: list[Page] = []
# repo path of a Markdown file -> {normalised anchor: site page}, plus "" -> its main page
anchors: dict[str, dict[str, str]] = {}


def add_page(path: str, source: str, text: str, main: bool = False) -> Page:
    page = Page(path, source, text)
    pages.append(page)
    idx = anchors.setdefault(source, {})
    if main or "" not in idx:
        idx[""] = path
    for m in re.finditer(r"^#{1,6}\s+(.+?)\s*#*\s*$", text, re.M):
        idx.setdefault(norm_anchor(slugify(m.group(1))), path)
    return page


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# --- the repository's front page (the site's home page is manual/index.md)
# (it opens with the logo, not a "# " heading: the page gets its own title)
_readme = read("README.md")
add_page("start/about.md", "README.md",
         _readme if re.match(r"#\s", _readme) else "# About KiTherm\n\n" + _readme)

# --- installation guide
add_page("start/install.md", "kitherm/docs/INSTALL.md", read("kitherm/docs/INSTALL.md"))

# --- release notes
add_page("release-notes.md", "CHANGELOG.md", read("CHANGELOG.md"))

# --- the user guide, split
guide = read("kitherm/README.md")
sections = re.split(r"^## ", guide, flags=re.M)
step_pages: list[tuple[str, str, int]] = []          # (site path, title, step id)
for sec in sections[1:]:
    title, _, body = sec.partition("\n")
    title = title.strip()
    page_path = SECTION_PAGES.get(title, f"reference/{slugify(title)}.md")
    if title != "The steps":
        add_page(page_path, "kitherm/README.md", f"# {title}\n" + shift_headings(body, -1))
        continue
    # The steps: the text before the first numbered item, then one page per item.
    parts = re.split(r"^(?=\d+\. \*\*)", body, flags=re.M)
    intro = parts[0]
    items = parts[1:]
    index_lines = []
    for n, item in enumerate(items, start=1):
        m = re.match(r"\d+\. \*\*(.+?)\.?\*\*\s*", item)
        name = m.group(1).rstrip(".")
        rest = dedent(item[m.end():], 3)
        sid = STEP_IDS[n - 1] if n <= len(STEP_IDS) else None
        path = f"steps/{slugify(name)}.md"
        step_pages.append((path, name, sid))
        first = rest.split("\n\n", 1)[0].replace("\n", " ")
        first = re.sub(r"\s+", " ", first)
        if len(first) > 220:
            first = first[:first.rfind(" ", 0, 220)] + " …"
        index_lines.append(f"{n}. **[{name}](site:{posixpath.basename(path)})**: {first}")
        add_page(path, "kitherm/README.md", f"# {n}. {name}\n\n{rest}")
    add_page(page_path, "kitherm/README.md",
             f"# The steps\n{intro}\n" + "\n".join(index_lines) + "\n", main=False)
    anchors["kitherm/README.md"][norm_anchor("the-steps")] = page_path
anchors["kitherm/README.md"][""] = "start/start.md"

add_page("reference/own-solver.md", "kitherm/docs/OWN_SOLVER.md", read("kitherm/docs/OWN_SOLVER.md"))

# --- examples
for readme in sorted(ROOT.glob("examples/*/README.md")):
    rel = readme.relative_to(ROOT).as_posix()
    add_page(f"examples/{readme.parent.name}.md", rel, readme.read_text(encoding="utf-8"))

# --- background (docs/*/README.md)
for readme in sorted(ROOT.glob("docs/*/README.md")):
    rel = readme.relative_to(ROOT).as_posix()
    add_page(f"background/{readme.parent.name}.md", rel, readme.read_text(encoding="utf-8"))

# --- case studies
studies: list[tuple[str, str]] = []                    # (folder, title)
for folder in sorted(p for p in (ROOT / "case_studies").iterdir() if p.is_dir()):
    readme = folder / "README.md"
    if not readme.exists():
        continue
    text = readme.read_text(encoding="utf-8")
    studies.append((folder.name, first_heading(text, folder.name)))
    add_page(f"case-studies/{folder.name}/index.md",
             readme.relative_to(ROOT).as_posix(), text, main=True)
    for extra in sorted(folder.glob("*.md")):
        if extra.name == "README.md":
            continue
        add_page(f"case-studies/{folder.name}/{extra.stem.lower()}.md",
                 extra.relative_to(ROOT).as_posix(), extra.read_text(encoding="utf-8"))


# ------------------------------------------------------- the deck catalogue

decks = json.loads(read("docs/decks.json"))["decks"]
STEP_NAME = {sid: name for _, name, sid in step_pages}
STEP_PATH = {sid: path for path, _, sid in step_pages}


def deck_rows(page_path: str, rows) -> list[str]:
    out = []
    for d in rows:
        pdf = d["file"]
        study = pdf.split("/")[1] if pdf.startswith("case_studies/") else None
        more = ""
        if study and (ROOT / "case_studies" / study / "README.md").exists():
            more = f" · [the study](site:{rel_link(page_path, f'case-studies/{study}/index.md')})"
        elif pdf.startswith("docs/") and (ROOT / posixpath.dirname(pdf) / "README.md").exists():
            name = pdf.split("/")[1]
            more = f" · [notes](site:{rel_link(page_path, f'background/{name}.md')})"
        steps = ", ".join(
            f"[{STEP_NAME[s]}](site:{rel_link(page_path, STEP_PATH[s])})"
            for s in d.get("steps", []) if s in STEP_NAME)
        thumb = f"docs/deck_thumbs/{d['id']}.jpg"
        pic = ([f"![](/{thumb}){{ width=\"360\" }}", ""]
               if (ROOT / thumb).exists() else [])
        out += [f"### {d['title']}", ""] + pic + [
                f"*{d['kind'].capitalize()} · {d['date']}*", "",
                d["summary"], "",
                f"**Checked against:** {d['source']}" if d.get("source") else "",
                "",
                f"**Steps:** {steps}" if steps else "",
                "",
                f":material-file-pdf-box: [Slides (PDF)](/{pdf}){more}", ""]
    return out


def rel_link(from_page: str, to_page: str) -> str:
    return posixpath.relpath(to_page, posixpath.dirname(from_page) or ".")


cs_index = ["# Case studies & educational", "",
            "Every slide deck in the repository: studies that check KiTherm against "
            "published measurements and textbook solutions, and educational decks on "
            "the physics behind the steps. The same list is in the tool, under "
            "*Help & reading › Case studies*.", "",
            "## Studies with their own write-up", ""]
cs_index += [f"- [{title}](site:{name}/index.md)" for name, title in studies]
cs_index += [""]
for kind, heading in (("case study", "Case-study decks"), ("educational", "Educational decks")):
    rows = [d for d in decks if d["kind"] == kind]
    if rows:
        cs_index += [f"## {heading}", ""] + deck_rows("case-studies/index.md", rows)
add_page("case-studies/index.md", "docs/decks.json", "\n".join(cs_index))

# --------------------------------------------------------------- links

copied: set[str] = set()


def github_url(rel: str, is_dir: bool) -> str:
    return f"{REPO_URL}/{'tree' if is_dir else 'blob'}/{BRANCH}/{rel}"


def resolve(target: str, page: Page) -> str:
    """Rewrite one link target found in `page`."""
    if target.startswith("site:"):                 # already a site link (made here)
        return target[5:]
    if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("//"):
        return target
    path, _, anchor = target.partition("#")
    if not path:                                    # same-document anchor
        src = page.source
    else:
        if path.startswith("/"):
            src = path.lstrip("/")
        else:
            src = posixpath.normpath(posixpath.join(posixpath.dirname(page.source), path))
        src = src.rstrip("/")
    full = ROOT / src
    # a Markdown source we turned into pages (a folder means its README.md)
    md_src = src
    if full.is_dir() and (full / "README.md").exists():
        md_src = f"{src}/README.md"
    if md_src.startswith("manual/") and md_src.endswith(".md") and full.is_file():
        return rel_link(page.path, md_src[len("manual/"):]) + (f"#{anchor}" if anchor else "")
    if md_src in anchors:
        idx = anchors[md_src]
        dest = idx.get(norm_anchor(anchor), idx[""]) if anchor else idx[""]
        if anchor and norm_anchor(anchor) not in idx:
            warnings.append(f"{page.source}: anchor #{anchor} not found in {md_src}")
        return rel_link(page.path, dest) + (f"#{norm_anchor(anchor)}" if anchor else "")
    if full.is_file() and full.suffix.lower() in COPY_EXT and full.stat().st_size <= MAX_COPY_BYTES:
        if full.read_bytes()[:40].startswith(b"version https://git-lfs"):
            return github_url(src, False)            # an LFS pointer, not the file
        copied.add(src)
        return rel_link(page.path, f"files/{src}") + (f"#{anchor}" if anchor else "")
    if full.exists():
        return github_url(src, full.is_dir()) + (f"#{anchor}" if anchor else "")
    warnings.append(f"{page.source}: link target not found: {target}")
    return target


MD_LINK = re.compile(r"(!?\[(?:[^\[\]]|\[[^\]]*\])*\]\()(<[^>]+>|[^)\s]+)((?:\s+\"[^\"]*\")?\))")
HTML_ATTR = re.compile(r"""(\b(?:href|src|srcset)=)(["'])([^"']+)\2""")


UI_SHOTS = "docs/images/ui/"     # UI screenshots, taken at 2x: shown at their 1x size


def ui_shot_width(target: str, page: Page) -> int | None:
    """Half the pixel width of a PNG under docs/images/ui/, else None."""
    path = target.partition("#")[0]
    if not path.lower().endswith(".png") or re.match(r"^[a-z][a-z0-9+.-]*:", path, re.I):
        return None
    src = path.lstrip("/") if path.startswith("/") else \
        posixpath.normpath(posixpath.join(posixpath.dirname(page.source), path))
    full = ROOT / src
    if not src.startswith(UI_SHOTS) or not full.is_file():
        return None
    head = full.read_bytes()[:24]
    return int.from_bytes(head[16:20], "big") // 2 if head[:8] == b"\x89PNG\r\n\x1a\n" else None


def rewrite_links(page: Page) -> str:
    def md(m):
        target = m.group(2).strip("<>")
        out = m.group(1) + resolve(target, page) + m.group(3)
        w = ui_shot_width(target, page) if m.group(1).startswith("!") else None
        return out + (f'{{ width="{w}" }}' if w else "")

    def html(m):
        # MkDocs leaves raw HTML alone, and a page (not an index) is served as a
        # folder: from about.md at start/about/, so one more "../" for a file.
        r = resolve(m.group(3), page)
        if (not page.path.endswith("index.md") and not re.match(r"^[a-z][a-z0-9+.-]*:|^[/#]", r, re.I)
                and ".md" not in r):
            r = "../" + r
        return m.group(1) + m.group(2) + r + m.group(2)

    def prose(t):
        return HTML_ATTR.sub(html, MD_LINK.sub(md, t))
    return map_prose(page.text, prose)


# ------------------------------------------------------------- write out

written: set[str] = set()


def emit(rel: str, data) -> None:
    """Write manual/<rel>, only if it changed (keeps `mkdocs serve` calm)."""
    data = data.encode("utf-8") if isinstance(data, str) else data
    dest = OUT / rel
    written.add(rel)
    if dest.exists() and dest.read_bytes() == data:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)


class _Writer:
    """open()-like handle for the SUMMARY files below."""
    def __init__(self, rel):
        self.rel, self.parts = rel, []

    def write(self, text):
        self.parts.append(text)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        emit(self.rel, "".join(self.parts))


for page in pages:
    text = rewrite_links(page)
    text = map_prose(text, github_alerts)
    text = map_prose(text, blank_before_blocks)
    front = (f"---\nedit_url: {REPO_URL}/edit/{BRANCH}/{page.source}\n"
             f"source: {page.source}\n---\n\n")
    emit(page.path, front + text)

for rel in sorted(copied):
    emit(f"files/{rel}", (ROOT / rel).read_bytes())

# Navigation for the generated folders (literate-nav reads these).
with _Writer("steps/SUMMARY.md") as f:
    f.write("- [Overview](index.md)\n")
    for n, (path, name, _) in enumerate(step_pages, start=1):
        f.write(f"- [{n}. {name}]({posixpath.basename(path)})\n")

with _Writer("case-studies/SUMMARY.md") as f:
    f.write("- [Overview](index.md)\n")
    for name, title in studies:
        subs = sorted(p for p in (ROOT / "case_studies" / name).glob("*.md") if p.name != "README.md")
        short = re.sub(r"^(Case study|Study)\s*[:—-]\s*", "", title)
        if subs:
            f.write(f"- [{short}]({name}/index.md)\n")
            for s in subs:
                f.write(f"    - [{s.stem.capitalize()}]({name}/{s.stem.lower()}.md)\n")
        else:
            f.write(f"- [{short}]({name}/index.md)\n")

with _Writer("examples/SUMMARY.md") as f:
    for readme in sorted(ROOT.glob("examples/*/README.md")):
        f.write(f"- [{first_heading(readme.read_text(encoding='utf-8'), readme.parent.name)}]"
                f"({readme.parent.name}.md)\n")

with _Writer("background/SUMMARY.md") as f:
    for readme in sorted(ROOT.glob("docs/*/README.md")):
        f.write(f"- [{first_heading(readme.read_text(encoding='utf-8'), readme.parent.name)}]"
                f"({readme.parent.name}.md)\n")

ref_pages = list(dict.fromkeys(p.path for p in pages if p.path.startswith("reference/")))   # README order
with _Writer("reference/SUMMARY.md") as f:
    for path in ref_pages:
        title = first_heading(next(p.text for p in pages if p.path == path), path)
        f.write(f"- [{title}]({posixpath.basename(path)})\n")

# Remove pages an earlier run wrote that this one did not.
old = set(MANIFEST.read_text().split()) if MANIFEST.exists() else set()
for rel in sorted(old - written):
    stale = OUT / rel
    if stale.suffix == ".md" and stale.is_file() and not stale.read_text(encoding="utf-8").startswith("---\nedit_url:"):
        continue        # a hand-written page that took over a generated one (e.g. index.md)
    if stale.is_file():
        stale.unlink()
        for parent in stale.parents:
            if parent == OUT or any(parent.iterdir()):
                break
            parent.rmdir()
MANIFEST.write_text("\n".join(sorted(written)) + "\n")
print(f"gen_pages: {len(pages)} pages, {len(copied)} files copied into manual/")

for w in warnings:
    print(f"WARNING -  gen_pages: {w}", file=sys.stderr)
if warnings and "--strict" in sys.argv:
    sys.exit(f"gen_pages: {len(warnings)} warning(s), aborted with --strict")
