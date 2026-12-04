# Element balancing of ecoinvent 3.10

This repository contains the code and results used to give every product and elementary flow of ecoinvent 3.10 an
elemental composition (kg of each element, Z = 1–92, per reference unit), such that every activity is as close as
possible to balanced, element by element.

The work has three parts, each in its own folder with its own README:

| Folder | What it does | Main output |
|---|---|---|
| [`Composition_estimates/`](Composition_estimates/) | Estimates the elemental composition of every ecoinvent 3.10 product with Claude, in three phases (independent estimate, comparison with ecoinvent, mass check), with a confidence grade for every value. Includes a public dashboard. | composition per kg and per reference unit, confidence per element, public results in [`public_results/`](Composition_estimates/public_results/) |
| [`ecoinvent-eol-classification/`](ecoinvent-eol-classification/) | Decides, for every input of every activity, whether it is embedded in an output, has no end-of-life, or needs a mirrored end-of-life (EOL) output, and adds those EOL rows to the mass-balanced supply–use model. Includes a public dashboard. | `Mass_balanced_EOL_v2.gz.pickle` (not published, contains ecoinvent data) |
| [`Element_balancer/`](Element_balancer/) | Solves a quadratic program (Pyomo + CPLEX) that adjusts the composition estimates as little as possible while it minimises the element imbalance of every activity, with water and CO₂ terms for chemical processes, combustion and photosynthesis. | balanced compositions of products and elementary flows, remaining imbalance per activity, water and CO₂ coefficients |

## How the parts fit together

```mermaid
flowchart LR
    E[ecoinvent 3.10<br/>licence needed] --> C[Composition_estimates]
    E --> M[mass-balanced<br/>supply–use model]
    M --> L[ecoinvent-eol-classification]
    C -->|final_composition_per_reference_unit.csv| B[Element_balancer]
    L -->|Mass_balanced_EOL_v2.gz.pickle| B
    B --> R[balanced compositions,<br/>imbalances, water/CO₂]
```

The mass-balanced supply–use model (`Mass_balanced.gz.pickle`) comes from earlier work and is not part of this
repository.

## No ecoinvent database in this repository
ecoinvent is licensed and may not be redistributed. This repository contains code, prompts, dashboards and results
only. The ecoSpold files and the supply–use pickles built from them are excluded by each folder's `.gitignore`. To
rerun any part you need your own ecoinvent 3.10 licence and files; each README lists what is needed and where to
place it.

The published tables identify products, activities and elementary flows by their ecoinvent UUIDs, and some of them
also give names. They contain no exchange amounts from the database.

## Licence
MIT License

Copyright (c) 2026 Han De Wachter

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

ecoinvent data remain subject to the ecoinvent licence.
