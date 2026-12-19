# Making a release

KiTherm is released as a git tag and a
[GitHub release](https://github.com/samerps/KiTherm/releases) with the wheel
and source archive attached. It is not on PyPI; users install a release's
wheel (under 1 MB; the git repository would fetch over 100 MB of history):

```bash
uv tool install "kitherm @ https://github.com/samerps/KiTherm/releases/download/vX.Y.Z/kitherm-X.Y.Z-py3-none-any.whl"
```

## Version numbers

`X.Y.Z`, set in `kitherm/version.py` (`__version__`; `pyproject.toml` reads it
from there). While KiTherm is in early development (0.x):

- **Y** goes up for a new feature set, or for a change that breaks project
  files or the command line;
- **Z** goes up for fixes only.

The build number (commit count, hash and date, `kitherm version`) is separate:
it comes from git, or from `kitherm/build.json` in an installed copy, which
the package build writes from git (`setup.py`; the file is not committed).

## Steps

1. **Release pull request**, on a branch from `main`:
    - set `__version__` in `kitherm/version.py`;
    - add a `## X.Y.Z (date)` section at the top of `CHANGELOG.md`, grouped
      into *New*, *Faster*, *Fixed*, *Documentation* and *Project*, each
      item linking its pull request (`git log --oneline vPREVIOUS..main`
      lists them);
    - change the version in the install lines of `README.md`, `kitherm/README.md`
      and `kitherm/docs/INSTALL.md` (`/download/vX.Y.Z/kitherm-X.Y.Z-py3-none-any.whl`,
      both places);
    - commit (no build stamp: the release build writes `kitherm/build.json`).

    The *tests* workflow runs the tests and builds the package on the pull
    request. The tests that need kicad-cli or Elmer run in the weekly
    *kicad-elmer* workflow instead; check its last run is green, or start
    it (*Actions › kicad-elmer › Run workflow*).
2. **Squash-merge** the pull request.
3. **Start the release:** on GitHub, *Actions › release › Run workflow*,
   branch `main`, *Run workflow*. It tags the latest commit of `main`
   `vX.Y.Z` (the version in `kitherm/version.py`) and refuses a tag that
   already exists. Or tag it yourself and push the tag:

    ```bash
    git checkout main && git pull
    git tag -a vX.Y.Z -m "KiTherm X.Y.Z"
    git push origin vX.Y.Z
    ```

    (Claude's cloud sessions can't push tags; they use the button, or ask.)

4. The *release* workflow (`.github/workflows/release.yml`) then:
    - checks that the tag matches `__version__` and that `CHANGELOG.md` has
      its section (it stops if not);
    - runs the tests and builds the wheel and source archive;
    - creates the GitHub release named after the tag, with the version's
      section of `CHANGELOG.md` as its text, then the install line and
      `.github/release_footer.md` (links to the documentation and the
      videos: add a new video there), and both files attached;
    - attaches the SPARTA that comes with KiTherm
      (`.github/scripts/sparta_assets.py`): the wheels pinned in
      `kitherm/fetch.py` (`SPARTA_SHA256`), checked against those sha256,
      SPARTA's source `sparta_solver-X.tar.gz`, and its licence and notices
      as `SPARTA-*`. Installed copies fetch their SPARTA from these assets,
      and SPARTA's AGPL needs the source and the notices to go with the
      wheels.

    **A new SPARTA version:** raise `PINS["sparta"]` and `ACCEPT` in
    `kitherm/fetch.py`, replace `SPARTA_SHA256` with the new files' sha256
    from PyPI (`https://pypi.org/pypi/sparta-solver/X/json`, the
    single-platform wheels and the `.tar.gz`), and refresh
    `kitherm/licenses/sparta/` from SPARTA's tag `vX`.

5. **Installed copies find it:** KiTherm asks GitHub for the *latest*
   release (`update.py`; drafts and pre-releases don't count) at most once a
   day, shows *vX.Y.Z available* in its top bar, and *Settings › Updates*
   installs it. So publish a release only once it's ready for everyone; mark
   a trial release as a pre-release on GitHub.
6. **Check** the [release page](https://github.com/samerps/KiTherm/releases),
   then install from the tag in a clean environment and run `kitherm version`.

## If something went wrong

A release can be deleted on GitHub and made again: delete the release and the
tag (`git push --delete origin vX.Y.Z`), fix `main` with a pull request, and
tag again. Do this only shortly after a release, before people install it;
otherwise make a new `Z` release instead.
