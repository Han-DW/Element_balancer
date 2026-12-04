# Elemental composition estimates for ecoinvent 3.10 products

This project estimates the **elemental composition of every product in ecoinvent 3.10** (kg of each chemical element per kg of product) with Claude, in three phases:

1. **Independent estimate.** Claude estimates each product's composition without seeing any ecoinvent data, searching the web where it is unsure.
2. **Comparison with ecoinvent.** Claude confronts its estimate with ecoinvent's own properties, comments and exchanges, and keeps, replaces or revises each element value with a stated reason.
3. **Mass check.** Claude checks the result against a total mass per reference unit and rescales or revises where needed. The masses come from an independent reconciliation; where that has no value, a mass is assumed (1 kg per kg) or estimated by Claude in a separate **mass phase**.

The result is a matrix with atomic numbers as rows and ecoinvent products as columns, a matching matrix with the confidence grade of every value, and a table that documents, per product, where the numbers came from and how confident they are.

> **These are model estimates, not measurements.** About 31% of the products in the final matrices have the lowest final confidence grade (D). Read [Limitations](#limitations) before using the numbers.

---

## Contents

- [Pipeline overview](#pipeline-overview)
- [Repository contents](#repository-contents)
- [Requirements](#requirements)
- [Step 0: preparation](#step-0-preparation)
- [Core definitions](#core-definitions)
- [Phase 1: independent estimate](#phase-1-independent-estimate)
- [Phase 2: comparison with ecoinvent](#phase-2-comparison-with-ecoinvent)
- [Phase 3: mass check](#phase-3-mass-check)
- [Mass phase: masses missing from the reconciliation](#mass-phase-masses-missing-from-the-reconciliation)
- [Step 4: final matrices](#step-4-final-matrices)
- [Running the pipeline](#running-the-pipeline)
- [Configuration](#configuration)
- [Output files](#output-files)
- [Dashboard and public version](#dashboard-and-public-version)
- [Coverage of the 3.10 run](#coverage-of-the-310-run)
- [Design decisions and how they were tested](#design-decisions-and-how-they-were-tested)
- [Limitations](#limitations)
- [Licensing and what not to commit](#licensing-and-what-not-to-commit)

---

## Pipeline overview

```mermaid
flowchart TD
    A[ecoinvent 3.10 ecoSpold02<br/>undefined system model] --> B[ecospold2matrix<br/>SUT pickles]
    A --> C[prepare_composition_files<br/>parse all datasets]
    B --> C
    C --> D[product_list.csv<br/>identifiers only]
    C --> E[full_tables.pkl<br/>exchanges, properties, comments]
    B --> F[master_properties.csv]
    G[total_mass.csv<br/>reconciled mass per reference unit] --> G2

    D --> P1[Phase 1<br/>blind estimate + web search]
    P1 --> P2[Phase 2<br/>compare with ecoinvent]
    E --> P2
    F --> P2
    P2 --> PM[Mass phase<br/>mass per unit where<br/>the reconciliation has none]
    E --> PM
    PM --> G2[total_mass_with_assumed.csv<br/>reconciled + assumed + estimated]
    G2 --> P3[Phase 3<br/>check against total mass]
    P2 --> P3
    P3 --> H[Final matrices<br/>rows = atomic number<br/>columns = product]
```

Each phase sends one request per small group of products to Claude, with `project_prompt.md` as instructions (the mass phase adds its own instructions, built into the script). Every response is saved, so the run can be stopped and resumed at any point.

---

## Repository contents

| File | Purpose |
|---|---|
| `project_prompt.md` | The instructions Claude follows in all three phases: definitions, confidence rubric, search and honesty rules, output tables. |
| `run_composition_pipeline.py` | Runs Phases 1–3 and the mass phase, handles grouping, scope skipping, usage limits and resuming, and assembles the CSV outputs. |
| `composition_notebook.ipynb` | One notebook with three sections. **Preparation:** `prepare_composition_files()` (builds the product list and parses the datasets) and the export of `master_properties.csv`. **Post-processing:** builds `total_mass_with_assumed.csv`, combines the phases into final values, writes the final composition and confidence matrices, and contains `show()` for inspecting individual products. **Public results:** writes the final matrices without ecoinvent data. Set `BASE` in the first cells to your own folder. |
| `composition_dashboard.html` | Interactive dashboard. Open it in a browser and point it at your results folder; it can also export a public version (see [Dashboard and public version](#dashboard-and-public-version)). |
| `docs/index.html` | The public dashboard, for GitHub Pages: no other files needed, no ecoinvent data. |
| `.gitignore` | Keeps ecoinvent data and everything derived from it out of the repository. |
| `README.md` | This file. |

---

## Requirements

- **ecoinvent 3.10**, *undefined* (unallocated) system model, ecoSpold02 files, with a licence that allows this use.
- **ecospold2matrix**, used to build the supply-use table (SUT) pickles.
- **Python 3.9+** with `pandas`, `numpy`, `scipy`. `tqdm` is optional.
- **Claude**, either:
  - **Claude Code** logged in with a Claude subscription (the default backend; no API key needed, your plan's usage limits apply), or
  - an **Anthropic API key** (`--backend api`), which can use the Message Batches API at half price.
- **`total_mass.csv`**: your own reconciled mass per reference unit, with columns `product_id` and `Mass`. Products missing from it are handled as described under [Mass phase](#mass-phase-masses-missing-from-the-reconciliation).

The pickles written by ecospold2matrix depend on the pandas version that wrote them. If the script's Python cannot unpickle them, export the master properties to CSV from the environment that can (see Step 0).

---

## Step 0: preparation

**1. SUT from ecospold2matrix.** ecospold2matrix turns the ecoSpold02 datasets into a supply table `V` (product × activity) and a use table `U`, plus a products table. A second run with all property names in `PRO_properties` gives `ei3.10_propertiesPandas_SUT.gz.pickle`, whose products table holds every master-data property as a column named `"<property> [<unit>]"`.

**2. `prepare_composition_files(sut, sys_dir)`** (preparation section of the notebook, after the cell that loads the SUT):

- Builds **`product_list.csv`**: every product in the master data, one row per product ID, with name, unit, CPC code, status (`produced`, `used_only` or `neither`), the number and examples of supplying and using activities, geographies, and a batch number. Rows are sorted by CPC so that similar products are processed together. **It contains no properties or other composition data**, so Phase 1 stays blind.
- Parses every ecoSpold02 file into **`full_tables.pkl`**: dataset metadata and comments, all intermediate and elementary exchanges, and all exchange-level properties. The SUT keeps none of these.

**3. Deduplication.** A separate cell keeps one row per product ID in `product_list.csv` (see the quirks below).

**4. `master_properties.csv`**: the property columns of the properties pickle reshaped to one row per product and property. This is the source of master-data properties in Phase 2 and the mass phase.

**Known quirks found during preparation**

- `prepare_composition_files()` writes some products twice: 6,944 rows for 4,036 unique products. The deduplication cell fixes the file, and the pipeline also deduplicates by `product_id`.
- One row (`other_in`, a balancing flow added by hand) has no product ID; the pipeline skips it.

---

## Core definitions

These are defined in `project_prompt.md` and apply to every phase.

- **Elemental composition**: the mass of each element in 1 kg of the product *as delivered*, on a wet basis (moisture included), in kg/kg. Water counts towards H and O.
- **Reporting threshold**: every element at or above 0.001 kg/kg is reported individually. Below that, only environmentally or resource-relevant elements (heavy metals, critical raw materials, halogens, P, S) are reported when evidence exists. Mass that cannot be attributed goes into `unresolved` rather than being spread over known elements.
- **Derivation routes**: `STOICH` (chemical formula), `ULTIMATE` (ultimate or proximate analysis), `OXIDE` (oxide analysis converted to elements), `MATERIAL_BOM` (material breakdown, then elements), `DIRECT` (element contents taken from a source).
- **Scope**: a product is in scope if its reference unit has a physical mass. Products in units such as unit, m³, m² or km are in scope, and their composition is given per kg of the physical product. Energy and services are `OUT_OF_SCOPE`; doubtful cases are `SCOPE_UNCLEAR`.
- **Nutrient-basis products** (names ending in `, as N`, `, as P2O5`, `, as K2O`): the reference unit is 1 kg of the nutrient as expressed, with a total mass of 1 kg. The composition is that of the expressed compound: "as N" is 1.000 kg N, and "as P2O5" and "as K2O" follow their stoichiometry. Real carriers are described only in the notes.

### Confidence rubric

Each element gets a grade; a product's overall grade is the worst grade among elements above 0.10 kg/kg. Phase 1 grades each element, Phase 2 regrades it (`final_confidence`) and Phase 3 may regrade it again; the **final grade** is the latest of these (see [Step 4](#step-4-final-matrices)).

| Grade | Meaning |
|---|---|
| **A** | Fixed by stoichiometry or by a standard that defines the composition. |
| **B** | Taken from a specific primary source for this product (standard, datasheet, safety data sheet, peer-reviewed analysis, EPD) that was opened during the run. |
| **C** | From an analogous product or a review; major elements plausible within about ±30%. |
| **D** | Engineering judgement with weak or no direct evidence; major elements may be off by more than 30%, or the element list may be incomplete. |

Every element also has a minimum, best and maximum value.

---

## Phase 1: independent estimate

**Goal.** Estimate each product's composition without any ecoinvent data, so that Phase 2 is a genuine comparison.

**Input per product.** Only its row from `product_list.csv`: name, unit, CPC, status, and example producing and using activities.

**How independence is enforced.**

- No ecoinvent exchanges, properties or comments are sent.
- Each Claude Code call runs in an empty temporary folder, with file-reading, editing and shell tools disabled. Only web search and web fetch are allowed.
- Claude must flag `RECALL_SUSPECTED` when it suspects it is recalling an ecoinvent value from training rather than deriving it. Full blindness is impossible, because ecoinvent documentation may be in the model's training data. In one case Claude found an ecoinvent value on a third-party website and deliberately left it out.

**Search rule.**

- Products that can be graded A (stoichiometry, or a standard known well) need no search.
- Every other product needs at least one targeted search for that specific product (up to 3) and a fetch of the most promising page.
- Grade B requires a source opened during the run.
- Grade C or D is allowed only after a documented search, including searches that found nothing.

**Other rules.**

- Each product in a group is assessed on its own; two products get identical values only with a stated reason.
- Before answering, the element list is checked against a list by material type: C, H, O, N, S plus ash elements (Ca, K, Mg, P, Si, Na, Cl, Fe, Al) for biomass and organics; every element of the main compounds plus typical impurities for minerals and chemicals; base, alloying and tramp elements for metals.

**Skipped without a call.** Products whose unit has no physical mass are marked `OUT_OF_SCOPE (auto: …)` directly: kWh, MJ, kW, metric ton·km, person·km, vehicle-km, m²·year, m³·year, hour, guest night, kg·day, ha. Products whose names contain "trellis system" or "green manure" are exempt from this, because they have a physical mass even though they are measured per hectare. `km` is deliberately *not* skipped, since pipelines, power lines and roads have a mass.

**Outputs.** `phase1_elements.csv`, `phase1_summary.csv`, `phase1_search_log.csv` (as reported by Claude), and `phase1_search_log_actual.csv` (the searches and fetches Claude Code actually made, taken from its tool calls).

**Outcome of the 3.10 run.** 3,340 products estimated; 1,507 grade D, 113 `OUT_OF_SCOPE` by Claude (plus about 330 skipped by unit), and 170 `SCOPE_UNCLEAR`.

---

## Phase 2: comparison with ecoinvent

**Goal.** Test each Phase 1 estimate against what ecoinvent says, and decide element by element which value to keep.

**Input per product.**

- The product's Phase 1 results.
- An ecoinvent extract, built within a budget of about 40,000 characters, in order of priority:
  1. Master-data properties (product level).
  2. The product's properties in every supplying dataset (dataset level).
  3. For each supplying dataset, with ordinary transforming activities first: general, technology and boundary comments, all exchanges, and the properties of the other exchanges.
  4. For products with no supplying dataset: the exchanges where the product is consumed, and their properties.

  If the budget runs out, the extract says how many datasets were left out.

**Labelling of ecoinvent evidence.**

- `STATED_PROPERTY`: an element or composition value in the dataset properties.
- `STATED_COMMENT`: composition given in comments or documentation.
- `INFERRED_FROM_INPUTS`: derived by an element balance over exchanges. The datasets are unallocated, so a multi-output activity's inputs cover all its outputs, and the balance has to be made over all of them.

**Basis check.** Before using a property, Claude must check whether it is defined on a wet or a dry basis (for example, water content relative to dry mass), cite where that is stated, and convert.

**Decision per element.**

| Decision | Meaning |
|---|---|
| `KEEP_ECOINVENT` | The ecoinvent value is better supported. |
| `KEEP_PHASE1` | The Phase 1 value is better supported. |
| `REVISED` | A new value that differs from both, with an explanation. |
| `UNRESOLVED` | The evidence is insufficient; both values are kept, with what data would settle it. |
| `NO_ECOINVENT_VALUE` | ecoinvent says nothing about this element; the Phase 1 value is carried forward. |

"ecoinvent is the reference database" is not accepted as a reason on its own.

**Skipped.** Products that are `OUT_OF_SCOPE`, products without any element estimate, and products with a total mass of 0 in `total_mass.csv` (services, by definition).

**Outputs.** `phase2_comparison.csv`, `phase2_summary.csv`, `phase2_search_log.csv`, `phase2_search_log_actual.csv`.

---

## Phase 3: mass check

**Goal.** Check the composition from Phase 2 against an independently calculated mass per reference unit, and rescale or revise where they don't fit.

**Input per product.** The Phase 2 results, the product's row in the mass file, and this description of how the masses were obtained:

> Total mass per reference unit, includes water and packaging, services get 0, reconciled with mass balance over all activities in the database.

**Checks and how conflicts are resolved.** Every conflict is resolved automatically; nothing is left for manual checking.

1. **Element sum.** If the elements do not sum to 1.000 ± 0.01 kg/kg, one element is revised when a clear error (unit, basis, typo) or evidence points to it (`revise_element`); otherwise the grade C and D elements are rescaled proportionally (`rescale`, all elements if all are grade A or B). No element is removed, and the total mass never changes the per-kg fractions.
2. **Total mass.** Claude records the mass of one unit implied by the composition estimate and compares it with the input mass:
   - products in a mass unit (kg, t, g): the reference unit *is* that mass, so the input total stands (`USER_TOTAL`);
   - services (processing, transport, spreading, treatment): total 0, flag `SERVICE_NO_MASS`; they are moved to the excluded products;
   - otherwise, if the two agree within 10%: `USER_TOTAL`; if not, the more plausible one wins, whoever produced it: `USER_TOTAL`, `COMPOSITION_IMPLIED` or `OTHER_EVIDENCE`, with a grade and a reason (at most two web searches). `MY_TOTAL_SUSPECT` is set whenever the input total is not chosen.
3. **Scaling.** Element mass per reference unit = final kg/kg × chosen total.

**Flags.** `SUM_ERROR`, `ELEMENT_MISMATCH_PROPERTY`, `WATER_BASIS_CONFLICT`, `IMPLAUSIBLE_ELEMENT`, `MISSING_ELEMENT`, `IMPLAUSIBLE_UNIT_MASS`, `MY_TOTAL_SUSPECT`, `UNIT_MISMATCH`, `SERVICE_NO_MASS`.

**Outcome of the 3.10 run (before the mass-unit and service rules were added).** Phase 3 replaced 426 input totals, 422 of them reconciled masses. For infrastructure and devices (unit, m², m³) the reconciled masses were off in both directions, by up to a factor of 10⁹ (for example a 4.5 MW wind turbine at 0.026 kg), so the chosen totals are generally the better masses there. The input mass is kept in the products file (`input_total_mass_kg_per_unit`).

**Mass source.** The mass file used for Phase 3 is `total_mass_with_assumed.csv` (see the next section). It has a `mass_note` column, which is sent to Claude with each product, so Claude knows whether a mass is reconciled, assumed or estimated. Products with no row in the mass file are skipped and listed in `phase3_no_total_mass.csv`.

**Outputs.** `phase3_mass_check.csv`, `phase3_elements_per_unit.csv`, `phase3_revisions.csv`, and `phase3_no_total_mass.csv` when products lack a mass.

---

## Mass phase: masses missing from the reconciliation

747 products that passed Phase 2 have no row in `total_mass.csv`. All of them have supplying activities; why the reconciliation left them out is not known. They get a mass in one of two ways, and the source is recorded per product.

**Products in kg (638): assumed 1 kg per kg.** This is true by definition of the reference unit, but it is not a reconciled value. Phase 3 can still check the element sum and compare with ecoinvent's stated properties.

**Products in other units (109: unit, m³, km, m², l): estimated by Claude** with `--phase mass`. Claude estimates the mass of one reference unit, following the same definition as the reconciled masses, using in this order:

1. ecoinvent's material inputs per reference unit, minus energy, consumed auxiliaries and losses (the same extract as in Phase 2);
2. web sources (datasheets, densities, unit weights), following the Phase 1 search rule;
3. engineering judgement.

It gives a minimum, best and maximum value, a grade A–D, and the basis (`INPUT_SUM`, `DENSITY`, `DATASHEET`, `ANALOGY` or `JUDGEMENT`). The composition itself is not changed in this phase. Results: `mass_estimates.csv`.

**`total_mass_with_assumed.csv`** combines the three sources, with a `mass_note` per product. It is built by one notebook cell that rebuilds the file from `total_mass.csv` and `mass_estimates.csv` each time, so it is safe to rerun. Mass sources of the products in the final matrices:

| Source | Products | `mass_note` |
|---|---|---|
| Reconciliation | 2,613 | `reconciled` |
| Assumed, kg products | 638 | `assumed 1 kg per kg (kg unit); not from the reconciliation` |
| Estimated by Claude | 109 | `estimated by Claude (mass phase), grade …, basis …; not from the reconciliation` |

`total_mass.csv` itself is never changed, so the reconciled masses stay separate.

**Caveat.** For the estimated masses, the Phase 3 check is partly circular: the mass was estimated from the same ecoinvent inputs that Phase 2 used. Most of these 109 products are infrastructure and nuclear waste with grade D compositions, and an error in the mass of a unit scales every element per unit by the same factor. Treat their per-unit values as rough.

---

## Step 4: final matrices

The post-processing section of the notebook is run from top to bottom:

1. **Final values** (the cell that defines `BASE` and `RES`): reads all phase results and writes the files with element symbols as rows.
2. **Atomic numbers** (`SYMBOLS = ...`): converts to atomic numbers and handles water and grouped rows. It overwrites the files.
3. *Inspection (optional)*: `show(product_id)` and random examples per group.
4. **Mass file** (`# ---- Build total_mass_with_assumed.csv`): rebuilds the combined mass file.
5. **Masses** (`# ---- Masses`): adds the mass, its source and whether Phase 3 checked the product, and writes the per-reference-unit file.
6. **Confidence** (`# ---- Final confidence grades`): writes the final grade of every value and of every product.
7. **Exclusion** (`# ---- Move products without any element`): moves products that have no element at all out of the final matrices. It stops with an error if cells 5 and 6 have not run.
8. *Diagnostic (optional)*: `why(product_id)`, the reason each product is or is not in the final matrices.

The final value per product and element is chosen as follows:

1. Start from the **Phase 1** value.
2. Replace it with the **Phase 2** `final_best` where Phase 2 assessed that element.
3. Replace it with the **Phase 3** `new_best` where Phase 3 revised it.

Products that are out of scope or have a total mass of 0 in `total_mass.csv` are excluded. Element symbols are converted to **atomic numbers** (1–118), and only real elements are kept as rows:

- **Water rows** (Claude used many different labels) are usually only a memo of water already counted in H and O, and are then dropped. Where the mass balance shows the water was *not* counted in H and O, it is converted to H (11.19%) and O (88.81%). If neither fits, it is left out and the product is marked as unclear.
- **"Na+K (as Na)"** is added to Na.
- **Grouped rows** (`unresolved`, `other_trace`, `ash_unresolved`, rare-earth and fission-product groups) are left out, and their mass is recorded per product. These products sum to less than 1.
- **Sums are not forced to 1.** Deviations are recorded so they can be judged case by case. In the 3.10 run, 595 products have more than 0.01 kg/kg in left-out grouped rows, and 604 have an element sum more than 0.01 away from 1 (about 18% of the final products): for those, the elements present are usable but the composition is incomplete.
- **Products without any element** (all mass in grouped rows such as `unresolved`) are moved to `final_composition_excluded.csv`. In the 3.10 run these were three energy-and-auxiliary proxy datasets ("capacitor, auxilliaries and energy use" and "energy and auxilliary inputs, metal working factory / machine"), which are not physical materials.

**Final confidence grades.** For each element, the grade is the latest one given: Phase 3 (`phase3_elements_per_unit.csv`), otherwise Phase 2 (`final_confidence` in `phase2_comparison.csv`), otherwise Phase 1. Labels such as `b` or `B (Fe balance only)` are reduced to the letter. A product's final grade follows the rubric: the worst grade among its elements above 0.10 kg/kg, or, if no element is that large, the worst grade of all its elements. The grades are Claude's own assessment with the rubric, not an independent measure of accuracy; they are most useful for ranking products. The grade of an *estimated mass* is separate and recorded in `mass_source`.

| File | Contents |
|---|---|
| `final_composition_per_kg.csv` | Rows: atomic number (`Z`). Columns: ecoinvent product ID. Values: kg element per kg product. |
| `final_composition_per_reference_unit.csv` | The same, multiplied by the mass from `total_mass_with_assumed.csv`: kg element per reference unit. |
| `final_confidence_per_element.csv` | Same layout as `final_composition_per_kg.csv`; values: the final grade A–D of each element value, empty where the element is absent. |
| `final_composition_products.csv` | One row per product: name, unit, CPC, total mass and its source (`mass_source`), whether Phase 3 checked it, element sum, which phases changed it, Phase 1 confidence, **final confidence** (`final_confidence`, with the rule used in `final_confidence_basis`), Phase 2 revisions, Phase 3 action and flags, mass left out in grouped rows, water content and how it was handled. |
| `final_composition_excluded.csv` | The same columns for products removed from the matrices, with `exclusion_reason`. |

```python
import pandas as pd
comp = pd.read_csv("final_composition_per_kg.csv", index_col="Z")
comp.loc[26, product_id]        # kg Fe per kg of the product

conf = pd.read_csv("final_confidence_per_element.csv", index_col="Z")
conf.loc[26, product_id]        # grade of that Fe value

meta = pd.read_csv("final_composition_products.csv", index_col="product_id")
meta["final_confidence"]                                         # one grade per product
reconciled = meta.index[meta["mass_source"] == "reconciled"]     # e.g. keep only reconciled masses
good = meta.index[meta["final_confidence"].isin(["A", "B"])]     # e.g. keep only A/B products
```

---

## Running the pipeline

1. Save the project prompt as `project_prompt.md` and check `CONFIG` at the top of `run_composition_pipeline.py`.
2. For the Claude Code backend: install Claude Code, make sure `claude --version` works in the terminal (its folder must be on `PATH`), and log in once by running `claude`.
3. Run:

```bat
python run_composition_pipeline.py --phase all --yes --out-dir composition_results_full --concurrency 4
```

4. For products missing from `total_mass.csv`: estimate the masses of the non-kg products, build `total_mass_with_assumed.csv` in the notebook (run the post-processing cells up to and including the mass-file cell), then run Phase 3 for them:

```bat
python run_composition_pipeline.py --phase mass --yes --out-dir composition_results_full --concurrency 4
```

```bat
python run_composition_pipeline.py --phase 3 --yes --out-dir composition_results_full --total-mass-csv total_mass_with_assumed.csv --concurrency 4
```

5. Run the post-processing cells (Step 4).

**Useful options**

| Option | Effect |
|---|---|
| `--phase 1`, `2`, `3`, `all` or `mass` | Which phases to run (`all` = 1–3). Phases need the previous phase's results; `mass` needs Phase 2. |
| `--total-mass-csv file` | Mass file for Phase 3, the zero-mass skip and the mass phase. |
| `--limit N`, `--batches 0001 0002`, `--products id …` | Run on a subset (useful for pilots). |
| `--concurrency N` | Calls in parallel. More is faster but uses memory and reaches usage limits sooner; 4 worked well. |
| `--model claude-opus-5-5` | Use a different model. |
| `--rebuild-only` | Rebuild the CSVs from the saved responses without calling Claude. |
| `--no-wait` | Stop at a usage limit instead of waiting for the reset. |
| `--backend api` (with `--sync`) | Use the Anthropic API instead of Claude Code. |

**Resuming.** Every response is saved under `<out-dir>/phaseN/raw/` (per product) and `<out-dir>/phaseN/groups/` (per call). Running the same command again skips finished products and retries failed ones. Ctrl+C is safe; at most the calls in progress are redone.

**Usage limits.** After 3 failed calls in a row, the script assumes a usage limit, waits until the reset time stated in the error (or retries every 30 minutes), and continues by itself, for up to 168 hours of waiting in total. The computer must stay awake and the terminal open.

---

## Configuration

Main settings in `CONFIG` (all can also be given on the command line, e.g. `--group-size 4`):

| Setting | Value used | Meaning |
|---|---|---|
| `backend` | `claude-code` | `claude-code` (subscription) or `api`. |
| `model` | `claude-sonnet-5-5` | Model for all phases. |
| `group_size` / `group_size_phase2` | 6 / 2 | Products per call in Phases 1 and 3 / Phase 2. |
| `max_turns` | 30 | Maximum agent turns per call. |
| `extract_char_budget` | 40,000 | Length of the ecoinvent extract per product in Phase 2. |
| `auto_out_of_scope_units` | see Phase 1 | Units marked `OUT_OF_SCOPE` without a call. |
| `auto_scope_exceptions` | `trellis system;green manure` | Name fragments never skipped by unit. |
| `skip_zero_mass` | `True` | Skip Phases 2 and 3 for products with total mass 0. |
| `total_mass_csv` / `total_mass_value_col` | `total_mass.csv` / `Mass` | Mass file and its mass column (`total_mass_with_assumed.csv` was passed on the command line for the final Phase 3 run). |
| `mass_method` | see Phase 3 | Description of the masses, sent with Phase 3. |
| `properties_pickle` | `master_properties.csv` | Master-data properties (CSV or pickle). |

---

## Output files

Per phase, in `<out-dir>/`:

| File | One row per | Key columns |
|---|---|---|
| `phase1_elements.csv` | product × element | `kg_per_kg_min/best/max`, `confidence`, `route`, `source_ids`, `recall_suspected` |
| `phase1_summary.csv` | product | `scope_status`, `overall_confidence`, `water_content_kg_per_kg_wet`, `sum_best_kg`, `key_assumptions` |
| `phase2_comparison.csv` | product × element | `phase1_best`, `ecoinvent_value`, `ecoinvent_label`, `decision`, `final_best`, `reason` |
| `phase3_mass_check.csv` | product | `total_mass_kg_per_unit`, `composition_sum_kg_per_kg`, `action`, `flags`, `explanation` |
| `phase3_revisions.csv` | revised element | `old_best`, `new_best`, `method`, `reason` |
| `phaseN_search_log.csv` | search reported by Claude | `query`, `result`, `url`, `value_extracted` |
| `phaseN_search_log_actual.csv` | search or fetch actually made | `query`, `url` |
| `phaseN_status.csv` | product | whether a usable result was returned |
| `skipped_zero_total_mass.csv` | product | services skipped in Phases 2 and 3 |
| `phase3_no_total_mass.csv` | product | products Phase 3 skipped for lack of a mass |
| `mass_estimates.csv` | product | `mass_kg_per_unit_min/best/max`, `confidence`, `basis`, `notes` |
| `mass_search_log.csv`, `phase4_search_log_actual.csv`, `phase4_status.csv` | | search logs and status of the mass phase (stored as phase 4) |

Compare `search_log` with `search_log_actual` to check that cited sources were actually opened.

---

## Dashboard and public version

`composition_dashboard.html` reads the result files in the browser (nothing is uploaded) and shows each phase, the decision rules with counts, the total masses, a product explorer and definitions of every label. Open it, choose `composition_results_full`, and add `product_list.csv` from `composition_prep`.

**Public version.** After loading, *Create public version* downloads one HTML file with the data built in. It needs no other files and leaves out ecoinvent data:

- ecoinvent's own values, unit conversions and differences in the Phase 2 comparison;
- element values taken from ecoinvent (`KEEP_ECOINVENT`, or a final value equal to ecoinvent's), shown as *withheld*, and any sum from which they could be recalculated;
- all free text written after Claude saw ecoinvent data: Phase 2 reasons, notes and context, Phase 3 reasons and explanations, mass-phase notes;
- the producer and user activity names from `product_list.csv`;
- total masses per unit, unless you tick the box (they derive from a mass balance over ecoinvent).

Columns are kept by a whitelist, so a column added later is left out until it is added deliberately. Product names, units, CPC codes and product IDs are kept. Phase 1 values, assumptions and search logs are kept, since Phase 1 never saw ecoinvent data.

**Public CSVs.** The last notebook cell writes `public_results/` with the same rules: the final per-kg matrix with withheld cells empty, `withheld_values.csv` listing them, the confidence matrix and a whitelisted products table (masses only with `INCLUDE_MASSES = True`).

---

## Coverage of the 3.10 run

| Products | Count |
|---|---|
| Unique products in the master data | 4,036 |
| Skipped by unit (no physical mass) | 330 |
| Total mass 0 in `total_mass.csv` (services; 611 in total, the rest already counted above or below) | 222 |
| `OUT_OF_SCOPE` (Claude) | 113 |
| No element estimate | 7 |
| Only non-element rows (moved to `final_composition_excluded.csv`) | 3 |
| **In the final matrices** | **3,360** |
| … checked in Phase 3 | 3,360 |
| … with a reconciled / assumed / estimated mass | 2,613 / 638 / 109 |
| … with final grade A / B / C / D | 519 / 228 / 1,584 / 1,029 |

No product failed in Phase 1: every product is either in the final matrices or excluded for one of the reasons above. The diagnostic cell in the post-processing section of the notebook (`why(pid)`) gives this breakdown.

**How Phases 2 and 3 changed the grades** (products in the final matrices; rows: Phase 1 grade, columns: final grade):

| Phase 1 \ final | A | B | C | D |
|---|---|---|---|---|
| **A** | 507 | 18 | 4 | 0 |
| **B** | 8 | 154 | 34 | 1 |
| **C** | 3 | 43 | 1,101 | 87 |
| **D** | 1 | 13 | 445 | 941 |

513 products moved to a better grade, 144 to a worse one, and 2,703 kept their grade. Most upgrades are grade D products that became C once ecoinvent's own data supported the estimate (445); most downgrades are C products that became D (87).

---

## Design decisions and how they were tested

**Model choice.** On 29 varied products, Sonnet and Opus agreed within 25% on 87% of major elements (≥ 0.05 kg/kg). The large disagreements were all on products both models graded D (infrastructure such as a "gluing mill", sewer grids and power lines, and generic chemicals such as "nitrile-compound"). Opus used about 2.4 times more of the usage limit. Sonnet was chosen.

**Search rule.** With a "search sparingly" instruction, Sonnet made only 3 searches for 29 products. The stricter rule raised this to 27 and moved, for example, the gluing mill estimate from "80% iron" (a machine) to a composition consistent with a plant including its building. It increased Phase 1 usage by about 45%.

**Grouping.** Sending several similar products per call spreads the fixed instruction overhead. It initially caused identical compositions to be copied across similar products; the individual-assessment rule removed this.

**Measured usage** (share of a 5-hour Claude subscription session, Sonnet, grouped):

| Phase | Per product |
|---|---|
| 1 (with search) | ~0.25% |
| 2 | ~0.95% |
| 3 | ~0.27% |

**Product count.** 4,036 unique products → about 330 skipped by unit → 3,340 estimated in Phase 1 → 455 skipped before Phase 2 (out of scope or no estimate), plus the zero-mass services.

---

## Limitations

- **Model estimates, not measurements.** Final grade D (1,029 of 3,360 products, about 31%) means weak or no direct evidence; treat those values as order-of-magnitude.
- **Concentrated uncertainty.** Grade D dominates for infrastructure and devices (in Phase 1, 466 of 561 products measured in "unit" were grade D) and for generic chemicals, wastes and mixtures.
- **Self-assessed grades.** The confidence grades are Claude's own assessment with the rubric. Phases 2 and 3 regraded about a fifth of the products, mostly upwards; an upgrade means the estimate became consistent with ecoinvent's data, which is not the same as being independently verified.
- **Ambiguous products.** For processing services measured in kg, "process-specific burdens" placeholders, and infrastructure per length and year (m·year, km·year), "composition" is a modelling choice. The zero-mass rule settles most services; check the remaining `SCOPE_UNCLEAR` products individually.
- **Phase 1 blindness is not absolute.** Training data may contain ecoinvent documentation; see `recall_suspected`.
- **Self-reported sources.** Claude's search logs are self-reported. The `_actual` logs record the searches and fetches made, but not the content Claude read.
- **Inconsistent labels.** Claude labelled water and grouped rows in many different ways, which the post-processing handles heuristically. A rerun should require element symbols only (plus `unresolved` and `other_trace`) and report water only in the summary.
- **Incomplete compositions.** About 18% of the final products have more than 0.01 kg/kg in grouped rows that could not be assigned to elements, or an element sum more than 0.01 away from 1; see `non_element_mass_left_out` and `element_sum_kg_per_kg`.
- **Masses not from the reconciliation.** 747 products have an assumed (638) or Claude-estimated (109) mass instead of a reconciled one; see `mass_source`. Why the reconciliation left them out is not known.
- **Model and date dependence.** Results depend on the model version, the web at the time of the run, and the prompt. Record the model and run date with any published results.

---

## Planned for the review: qualitative firewall in Phase 2

Not applied yet. The code is in `run_composition_pipeline.py` and switched off (`phase2_firewall = False`); run with `--firewall` to use it.

Under the current rules, Phase 2 may reason from ecoinvent's inputs and amounts (`INFERRED_FROM_INPUTS`), including setting an element to 0 because no input seems to carry it. That uses ecoinvent to shape the estimate that is then compared with ecoinvent. The firewall removes this:

- Phase 2 receives only composition data ecoinvent states for the product itself (properties and explicit documentation statements), plus the names of inputs and outputs and the documentation text, for context only. No amounts.
- Claude first describes what one unit physically comprises, then follows a fixed decision tree per element: `ECOINVENT_SILENT` (estimate stays), `AGREE` (estimate stays), and on disagreement only evidence independent of ecoinvent decides: `KEEP_PHASE1`, `KEEP_ECOINVENT`, `REVISED_EVIDENCE`, or `UNRESOLVED` (estimate stays, ecoinvent value recorded).
- The final composition adopts an ecoinvent value only with independent support.
- Rerun: keep a copy of the results, reset Phases 2 and 3, run a pilot of about 40 products, then all of them (about 3,400 products; roughly 7–10 sessions with a 5x limit, 35–50 with the base limit).

---

## Licensing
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
