# Per-flow end-of-life (EOL) decisions for ecoinvent 3.10

This workflow supports an element-balanced version of ecoinvent 3.10, in which every product has an elemental
composition and every activity is balanced. When an activity uses a product that does not end up in its outputs, the
product must leave the activity again as an end-of-life (EOL) output; otherwise its mass disappears from the balance.

Earlier, EOL flows were added from a binary per-product "capital" flag. That is wrong in both directions: an engine
is flagged as capital but is built into the car, while many unflagged products are used and discarded. This
workflow replaces the flag with a **per-flow decision**. For every input of every transforming activity, it decides
whether the input is:

| Decision | Meaning | Reasons |
|---|---|---|
| **embedded** | it ends up in an output | `ingredient`, `component`, `packaging`, `adjoining` |
| **no_EOL** | it has no mass, is consumed, or a waste output already carries it | `service`, `destroyed`, `waste_flow_present` |
| **needs_EOL** | it has mass and nothing carries it out, so a mirrored EOL output is added | `capital_good`, `material_standin_for_device`, `product_and_EOL_dataset`, `used_and_discarded`, `tool_or_wear_part`, `other` |

Every decision also carries a confidence (0–1), an evidence text and one of 16 reviewer case groups.

**[Open the dashboard](docs/index.html)** (static, publishes no ecoinvent data; see below).

## No ecoinvent data in this repository
ecoinvent is licensed and may not be redistributed. This repository contains **code, prompts and a static summary
dashboard only**. To run the workflow you need your own ecoinvent 3.10 licence and files.

The [`.gitignore`](.gitignore) is a whitelist: only code, prompts and `docs/` can be committed, so data files
placed in this folder stay local.

The public dashboard is built by `eol_classification/12_public_dashboard.py`:
- It contains counts, shares, confidences, labels, product names and ISIC sectors.
- It contains no activity names, no list of the inputs of any dataset, no amounts, masses or mass ratios, no
  evidence texts, no geographies and no identifiers.
- The script scans its output for UUIDs, activity names, forbidden fields and numbers equal to any ecoinvent exchange
  amount, and refuses to write the file if it finds one.

## Data you need (not included)
Place these in this folder, next to `eol_classification/`:

| File / folder | Content |
|---|---|
| `datasets/*.spold`, `MasterData/` | ecoinvent 3.10 ecoSpold2 files, **Undefined** (unallocated) system model |
| `Mass_3_10.csv` | mass model flags, no header: column 0 = product id, 2 = capital flag, 4 = has-mass flag |
| `Mass_balanced.gz.pickle` | supply–use model: dict with `VmU` (products × activities), `G_act`, `mu`, `mu_f`; rows ending in `EOL` are dropped |
| `Mass_balanced_EOL_added.gz.pickle` | the previous, capital-flag based EOL inclusion (used for comparison) |

Product ids are ecospold `intermediateExchangeId`s and activity columns are activity ids. Disaggregated variants
(`<id>_from~…`, `<id>_to~…`, `<id>#RU`) map to their base id with `re.split('[_#]', id)[0]`.

## Requirements
Python ≥ 3.10 with `pip install -r requirements.txt`. The two review steps (3b and 4b) were done by an LLM agent
(Claude) following the prompts in `eol_classification/prompts/`.

## Running the workflow (from `eol_classification/`)
| Step | Script | What it does |
|---|---|---|
| 0 | `00_inspect_inputs.py`, `02_sample_report.py`, `03_full_parse_report.py` | report the structure of the inputs |
| 1 | `01_parse_ecospold.py [--sample 50]` | parse the ecospold files into one row per (activity, exchange) |
| 2 | `04_build_pairs.py` | build one row per (transforming activity, input), with masses, mass ratios and matching waste outputs |
| 3a | `05_product_roles_rules.py` | rule-based draft role per product |
| 3b | LLM review, [`prompts/role_review.md`](eol_classification/prompts/role_review.md) | one role per product, with reasoning, in batches of ~50 |
| 3c | `06_merge_roles.py` | write `product_roles.csv` |
| 4a | `07_pair_decisions.py` | rule decision per pair: input role × output type × mass ratio |
| 4b | `09a_prepare_pair_review.py`, then LLM review [`prompts/pair_review.md`](eol_classification/prompts/pair_review.md) | review pairs with confidence < 0.7, grouped by input product × output family |
| 4c | `09b_merge_pair_review.py` | write `flow_decisions.parquet` / `.csv` |
| 4d | `09c_tags_and_groups.py` | add reviewer tags, case groups, material groups and ISIC sectors |
| 5 | `08_validate.py flow_decisions.parquet` | check the expected-outcome cases |
| 6 | `10_apply_to_pickle.py` | apply the decisions to all pickle ids and variants; write `EOL_matrix.*` |
| 6b | `10b_binary_matrix_csv.py` | write `EOL_binary_matrix.csv`: products × activities, 1 where the product of the row needs an EOL flow in the activity of the column |
| 7 | `build_EOL_pickle.py [--drop-sub=…]` | write `Mass_balanced_EOL_v2.gz.pickle` in the same format as the input pickle |
| 8 | `11_dashboard.py` | full local dashboard, with data (do not publish) |
| 8b | `12_public_dashboard.py` | public dashboard: `public/dashboard_public.html`, which becomes `docs/index.html` |
| 9 | `13_export_release.py` | copy code, prompts and the public dashboard into a release folder |

All intermediate results are cached in `eol_classification/cache/`, and every step can be rerun on its own.

### Outputs that stay local
These outputs contain ecoinvent ids, names, amounts or dataset contents. The `.gitignore` keeps them out of the
repository:
- `flow_decisions.*`, `product_roles.csv`
- `EOL_matrix*`, `EOL_binary_matrix.*`
- `Mass_balanced_EOL_v2.gz.pickle`
- `dashboard.html` (the full local dashboard)
- `cache/`

Only `docs/index.html`, made by `12_public_dashboard.py`, is published.

## Method in short
- **Wastes.** In the Undefined model, wastes are positive outputs classified `Waste` or `Recyclable`. A negative
  reference product marks a treatment activity.
- **Production datasets that output their own product's end of life.** Some datasets output their own product's
  EOL as `used <product>`. That output counts as product mass.
- **Services.** An input has no mass if its has-mass flag is 0 or its role is `service`. Unit and CPC rules alone
  are not reliable.
- **Masses.** Masses come from `mu`. An input heavier than 1.05 × the output mass cannot be embedded, but this is
  only decided when both masses are in kg. Otherwise the confidence is lowered.
- **Pair rules.** Rules combine the input's role (`material`, `component`, `packaging`, `fuel`,
  `process_chemical`, `capital_good`, `tool`, `consumable`, `service`), the output type and the mass ratio.
- **LLM review.** Pairs with confidence < 0.7 are reviewed by an LLM. Each decision is made once per input product ×
  output family and applied to all pairs of that key.
- **Reviewer tags.** Materials that need EOL only because a dataset lists them in place of a device are tagged
  `material_standin_for_device`. Inputs of datasets that deliver a product together with its EOL are tagged
  `product_and_EOL_dataset`. Neither counts as a capital good.
- **EOL amount.** The EOL amount equals the input amount (mirrored), as in the previous approach.

The thresholds are documented in the scripts' docstrings, and every label is defined in the dashboard's glossary.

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