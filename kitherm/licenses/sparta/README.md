# SPARTA, as it comes with KiTherm

KiTherm's built-in solver uses [SPARTA](https://github.com/FennisRobert/SPARTA)
(PyPI: `sparta-solver`), a sparse direct solver by Robert Fennis and Milan
Rother. SPARTA is free software under the **GNU Affero General Public
License, version 3 or (at your option) any later version**. KiTherm itself is
GPL-3.0-or-later; section 13 of both licences lets the two be used together.

KiTherm uses SPARTA **unmodified**: version 0.3.9, as published on PyPI and
on SPARTA's GitHub releases.

## The files here

| File | What |
|---|---|
| `LICENSE` | SPARTA's licence, the GNU AGPL v3 (from SPARTA's tag `v0.3.9`) |
| `THIRD-PARTY-NOTICES` | SPARTA's notices for the Rust crates compiled into it (MIT / Apache-2.0 and others) and the algorithms it follows; SPARTA asks for it to go with every binary copy |
| `LICENSE-THIRD-PARTY` | SPARTA's summary of what in it is third-party |

When KiTherm fetches SPARTA, it puts these files next to the copy
(`~/.cache/kicad_thermal/fetched/sparta-solver-0.3.9/SPARTA-*`).

## SPARTA's source

Each KiTherm release on GitHub carries SPARTA's wheels for macOS, Windows
and Linux **and the matching source**, `sparta_solver-0.3.9.tar.gz`, as
release assets. The same source is on PyPI
(<https://pypi.org/project/sparta-solver/0.3.9/#files>) and in SPARTA's
repository at the tag `v0.3.9`
(<https://github.com/FennisRobert/SPARTA/tree/v0.3.9>). The sha256 of every
file is pinned in `kitherm/fetch.py` (`SPARTA_SHA256`).

## Not wanted?

`KT_SPARTA_AUTOFETCH=0` (or `"sparta_autofetch": false` in KiTherm's
settings.json) stops KiTherm fetching SPARTA by itself; the solver then uses
SciPy's direct solver, or a SPARTA you install yourself.
