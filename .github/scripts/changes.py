"""Does a pull request change anything the full test suite looks at?

    python .github/scripts/changes.py BASE_SHA [HEAD]    # prints code=true|false

"false" only when every changed file is documentation: Markdown, PDF decks,
pictures, the docs site (manual/, mkdocs.yml), anything under docs/ (decks,
their scripts, video scripts, decks.json) and Claude's skills. tests.yml then runs only the deck check
(tests/test_decks.py) and the file-size check (tests/test_media_sizes.py) instead of the whole suite on two Pythons. Anything else
(code, board files, case-study scripts and data, workflows) is "true".
"""
import subprocess
import sys

DOC_EXT = (".md", ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp")
DOC_DIRS = ("manual/", "docs/", ".claude/")     # tests read docs/ only through test_decks
DOC_FILES = {"mkdocs.yml", "LICENSE", ".gitignore"}


def is_doc(path: str) -> bool:
    if path.startswith("kitherm/"):          # the package: its pictures and docs ship in the wheel
        return path.startswith("kitherm/docs/") or path == "kitherm/README.md"
    return path in DOC_FILES or path.startswith(DOC_DIRS) or path.lower().endswith(DOC_EXT)


def main(argv):
    base, head = argv[0], (argv[1] if len(argv) > 1 else "HEAD")
    files = subprocess.run(["git", "diff", "--name-only", f"{base}...{head}"], check=True,
                           capture_output=True, text=True).stdout.split()
    code = [f for f in files if not is_doc(f)]
    for f in code[:20]:
        print(f"  needs the tests: {f}", file=sys.stderr)
    print(f"code={'true' if code or not files else 'false'}")


if __name__ == "__main__":
    main(sys.argv[1:])
