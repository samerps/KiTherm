"""Local web server for the step-by-step UI (standard library only).

Binds to 127.0.0.1. The meshing and solving run as a separate process
(``python -m kitherm build|solve|report``) whose output is streamed to
the browser, so a crash in Gmsh or Elmer cannot take the UI down.

The package:

    paths.py      where the web app, the repository and the package are
    decks.py      the deck catalogue (Help & reading › Case studies)
    env.py        environment() and the file dialog's shortcuts
    boards.py     the board as the app shows it
    jobs.py       the job runner (JOB), mesh / air / case state
    api_app.py, api_run.py, api_views.py
                  the endpoints, as mixins of Handler (api_<name> answers
                  /api/<name>)
    handler.py    Handler (static files, decks, /api/) and serve()

Every name of the old single module is imported here, so `server.serve`,
`server.JOB`, `server.Handler` and the like work as before.
"""
from .. import kicad, project as P  # noqa: F401  (the old module's own imports)
from .paths import PKG_PARENT, REPO, WEB  # noqa: F401
from .decks import (  # noqa: F401
    deck_catalog, _deck_links, DECK_THUMBS, deck_url_remote, DECKS, DOCS_SITE, GITHUB_REPO, _REMOTE_DECKS,
    _remote_decks,
)
from .env import browse_shortcuts, environment, _meshing_env, _nightly_env, _voxel_gpu  # noqa: F401
from .boards import board_json, estimate_height, part_height  # noqa: F401
from .jobs import air_state, CASES, get_case, JOB, Job, mesh_state, _result_files  # noqa: F401
from .handler import Handler, serve  # noqa: F401
