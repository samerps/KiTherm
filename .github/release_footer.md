
## Documentation and videos

- **Documentation:** <https://samerps.github.io/KiTherm/> (also as [one PDF](https://samerps.github.io/KiTherm/kitherm-docs.pdf))
  - [Installation](https://samerps.github.io/KiTherm/start/install/) on macOS, Windows and Linux
  - [The steps](https://samerps.github.io/KiTherm/steps/), from the board to the results
  - [Example: the 4-layer buck DC-DC board](https://samerps.github.io/KiTherm/examples/buck_dcdc/)
  - [Case studies](https://samerps.github.io/KiTherm/case-studies/) against published data
  - [All release notes](https://samerps.github.io/KiTherm/release-notes/)
- **Videos:**
  - [Quick start](https://youtu.be/mEjBIi8OUYw) (2:50): your first thermal simulation, on the buck DC-DC example
  - [Heat sources, the die and 3D part models](https://youtu.be/zeEdL-ep4wY) (2:56)
  - [Modelling vias](https://youtu.be/AF-ohvBx88g) (4:46): plated, no vias and copper-filled vias compared
  - [The voxel-based solver](https://youtu.be/qjmqAy0KI-M) (0:50): a board solved on a grid on the GPU
  - [The Joule heating solver](https://youtu.be/ZH0CrUTSxSM): current and heat in PCB copper

## SPARTA

KiTherm's fast solver, [SPARTA](https://github.com/FennisRobert/SPARTA), comes with KiTherm: the first time KiTherm finds no SPARTA on your computer, it fetches the wheel for it from this release's assets. SPARTA is free software under the GNU AGPL v3 or later (KiTherm is GPL-3.0-or-later), used unmodified. Its source, `sparta_solver-*.tar.gz`, its licence and its notices (`SPARTA-*`) are attached to this release.
