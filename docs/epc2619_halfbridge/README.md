# EPC2619 half-bridge on the EPC90153 board: kitherm against EPC's simulations

This example compares kitherm with EPC's board-side thermal trends from
A. Herrera and M. de Rooij, "Comparisons of Board-side and Back-side Thermal
Management Techniques for eGaN FETs in a Half-Bridge Configuration", PCIM
Asia 2024 (slides 7–8, EPC simulations). The circuit is two EPC2619
(2.5 × 1.5 mm) in a half-bridge, on the EPC90153 development board, built
from its own Gerbers.

> **Board files not included.** The board was rebuilt from EPC's Gerbers,
> which are EPC's design files, so the boards, the copper extracted from
> them, the scripts that rebuild them and the layout images are not in this
> repository. What is kept: the slide deck, the results chart and our own
> numbers (`study_results.json`), which `case_studies/via_validation` reuses as
> stored results.

> **Layer count:** EPC's slides describe a **4-layer** board, but the EPC90153
> Gerbers show **6 copper layers**. We decided to simulate **both**: 6-layer as
> in the Gerbers, and 4-layer as in the slides (top, Mid-Layer 1, Mid-Layer 4,
> bottom, with the same board thickness).

![Results against EPC](epc_results.png)

Values are the R_thJA of the hotter FET, in °C/W (K/W), with 1 W per FET and
both FETs heated.

| Study (EPC slide) | EPC | 6-layer | 4-layer |
|---|---|---|---|
| No vias near the FETs (8) | 45 | 55.3 | 57.0 |
| Vias around only (8) | 35 (−22 %) | 48.9 (−12 %) | 51.2 (−10 %) |
| Vias in pad only (8) | 30 (−33 %) | 43.9 (−21 %) | 47.3 (−17 %) |
| As built (both) | – | 43.2 (−22 %) | 46.5 (−18 %) |

- **Board area (slide 7):** both stack-ups follow EPC's curve within about
  8 %, as ratios to the full board. At 6.5 cm² the result is 2.26× / 2.15×
  the full-board value, against EPC's 2.33×.
- **Copper weight (slide 7):** within about 5 % of EPC's trend, as rise
  relative to 2 oz. EPC's ambient isn't stated, so 25 °C is assumed. At 1 oz
  the ratio is 1.18× / 1.22×, against EPC's 1.24×.
- **Vias (slide 8):** EPC's ordering is reproduced, but with about half to two
  thirds of EPC's improvement. Our values are 10–17 K/W higher. Both FETs are
  heated, the convection is assumed, and EPC's via layouts aren't given.
- **Via build:** it hardly matters on this board. 25 µm plating, epoxy fill or
  copper fill change R_thJA by less than 5 % (see
  [../../case_studies/via_validation](../../case_studies/via_validation)).
- **4-layer board:** runs 3–8 % hotter than the 6-layer one. Both reproduce
  the trends.
- **Mesh check:** halving the mesh changes R_thJA by +1.2 %.

**Simplified board.** The full layout (440 vias crossing 11 layers of real
planes) took about 30 minutes per case, at 7.9 GB. The model kept the copper
exact within 6 mm of the FETs, only the large planes elsewhere (clearance
holes filled) and only the 157 vias within 8 mm of the FETs. It ran in 7.8
minutes at 1.8 GB and reproduced the detailed board within 1 % (43.15
against 43.51 K/W).

Slides (16:9 PDF, 16 slides): [EPC2619_EPC90153_slides.pdf](EPC2619_EPC90153_slides.pdf).

## Files

| File | What it is |
|---|---|
| `EPC2619_EPC90153_slides.pdf` | The study's slide deck |
| `epc_results.png` | kitherm against EPC's simulated trends |
| `study_results.json` | Our results for all 27 cases (via layouts, board-area crops, copper weights, a halved mesh) |

To re-run the study you need the EPC90153 Gerbers from EPC's website and a
KiCad board rebuilt from them; the scripts used for that are not published.

Not affiliated with or endorsed by EPC. EPC's results are cited from the
publication above for comparison.
