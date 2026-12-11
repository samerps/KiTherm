"""Join hard-wrapped Markdown lines (GitHub release text shows every newline
as a line break). Keeps headings, blank lines, list items and code blocks;
a line that continues a paragraph or a list item is joined onto it.
Usage: python unwrap_md.py IN OUT"""
import re
import sys

out, fence = [], False
for line in open(sys.argv[1], encoding="utf-8").read().splitlines():
    s = line.strip()
    if s.startswith("```"):
        fence = not fence
        out.append(line)
        continue
    starts_block = (not s or fence or s.startswith(("#", "|", ">")) or re.match(r"([-*+]|\d+\.)\s", s))
    prev = out[-1].strip() if out else ""
    if not starts_block and prev and not prev.startswith(("#", "|", "```")) and not fence:
        out[-1] = out[-1].rstrip() + " " + s
    else:
        out.append(line)
open(sys.argv[2], "w", encoding="utf-8").write("\n".join(out) + "\n")
