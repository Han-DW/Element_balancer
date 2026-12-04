# Element balancing of ecoinvent 3.10

This code gives every product and elementary flow of ecoinvent 3.10 an elemental composition (kg of each element,
Z = 1–92, per reference unit) such that every activity is as close as possible to balanced, element by element.

It starts from the composition estimates of the *Composition_estimates* project and the mass-balanced supply–use
model with end-of-life (EOL) rows from the *ecoinvent-eol-classification* project. A quadratic program, solved with
CPLEX, then adjusts the compositions as little as possible while it minimises the remaining imbalance of every
activity.

## No ecoinvent database in this folder
ecoinvent is licensed and may not be redistributed. The two pickles that hold the ecoinvent supply–use tables are
**not included**. To rerun the balancing you need your own ecoinvent 3.10 licence and must build them yourself
(see [Data you need](#data-you-need-not-included)).

The input tables and results in this folder identify products, activities and elementary flows by their ecoinvent
UUIDs, and some of them also give names (see [Files in this folder](#files-in-this-folder)). They contain no exchange
amounts from the database.

## Method in short
For every activity *a* and element *e*:

  Σ<sub>p</sub> lay[e,p] · (V−U)[p,a] + Σ<sub>f</sub> lay_f[e,f] · F[f,a] + coef terms + imb⁺[e,a] − imb⁻[e,a] = 0

- `lay[e,p]`: kg of element *e* per reference unit of product *p*. This is a variable, starting from the initial guess.
- `lay_f[e,f]`: the same for elementary flow *f*.
- `V−U`: the supply minus use table (`VmU`); `F` holds the elementary flows (`G_act`).
- `imb⁺`, `imb⁻`: the imbalance that remains, per element and activity.

The objective minimises the squared relative change of every composition value with respect to its initial guess,
plus the squared imbalances, weighted by how much of the element passes through the activity.

The main constraints are:
- **Mass.** For products and flows counted in kg, the element masses add up to the mass per reference unit (`mu`,
  `mu_f`). For water (m³), the sum is within ±5% of 1000 kg, with 10.5–11.2% H and 85–88.9% O. For other non-kg
  products, the sum stays within 0.5–2× the initial guess.
- **Fixed compositions.** Products with a known stoichiometry (`fixed_products.csv`) are not changed. The element
  values graded A in `fixed_elements.csv` are lower bounds.
- **EOL rows** have the same composition per kg as the product they mirror.
- **Water and CO₂.** For the activities marked `x` in `activities_validated.csv` (chemical processes,
  photosynthesis, combustion, smelting, anaerobic digestion), an amount of CO₂ and of water is added to the balance.
  These amounts are fixed before solving from the carbon, hydrogen and oxygen imbalance of the initial guess. A
  positive value is an output of the activity and a negative value is an input. They are reported in the `coef_*`
  file.
- **Oxygen.** A pseudo-product `O2input` supplies the oxygen in the CO₂, CO, SOₓ and NOₓ emitted by each activity.
  `airoutput` and `tailing_input` are the other pseudo-products.

Before solving, the driver script:
1. builds the compositions of the elementary flows from `Data Mining ecoinvent.xlsx`;
2. corrects the mass per unit of non-kg products (unit, m, m², km, m³) from their bill of materials where that
   differs from the reference by more than a factor of 2, and writes the result to `bom_mass.csv`;
3. rescales the matrices with `rescaling.py` (rows and columns with very large or small values) and then
   `rescaling_geo.py` (geometric mean), to make the problem numerically easier for CPLEX. The results are scaled back
   afterwards.

## Data you need (not included)
Place these next to the scripts:

| File | Content |
|---|---|
| `ecoinvent_3-10_no_cap_used.gz.pickle` | gzip pickle of a dict built from ecoinvent 3.10. The script uses `STR` (elementary flows: `name`, `unit`), `products` (`productName`, `unitName`, `cpc`) and `activities` (`activityName`), each indexed by ecoinvent UUID. |
| `Mass_balanced_EOL_v2.gz.pickle` | gzip pickle of a dict with `VmU` (products × activities, outputs positive, inputs negative, with EOL rows), `G_act` (elementary flows × activities), `mu` and `mu_f` (kg per reference unit, column `'0'`). It is built by `build_EOL_pickle.py` of the *ecoinvent-eol-classification* project. |

Rows and columns of `VmU` can be disaggregated variants of an ecoinvent id (`<id>_…`), and EOL rows are named
`<id>EOL`. Rows starting with `mf` are removed.

## Files in this folder
**Code**

| File | Role |
|---|---|
| `balance_those_elements_disaggr_2.py` | driver: reads all inputs, builds the initial guesses, rescales, solves and writes the results |
| `Element_balancer_water_CO2_added_2_2.py` | the Pyomo model (`RebalancingSystem`) and its CPLEX call |
| `rescaling.py`, `rescaling_geo.py` | rescaling of the matrices before solving, and back afterwards |

**Inputs (included)**

| File | Content |
|---|---|
| `final_composition_per_reference_unit.csv` | initial guess: kg element per reference unit (rows Z, columns product UUIDs), from *Composition_estimates* |
| `Mass_3_10_validated.csv` | per product, no header: column 0 = UUID, 1 = name, 4 = has-mass flag (products without mass get a zero guess) |
| `activities_validated.csv` | per activity (UUID, name): `x` = the activity may use the water/CO₂ terms |
| `fixed_products.csv` | products whose composition is kept as given (UUID, name) |
| `fixed_elements.csv` | single element values graded A, used as lower bounds (product, Z, grade, value) |
| `Data Mining ecoinvent.xlsx` | compositions of elementary flows (by CAS number, by name, by molecule) and the element table |
| `elementary_flows.xlsx` | list of elementary flows (UUID, name, unit). The driver reads it but does not use it. |

**Results of the published run** (`div` = 1000000, `pen` = 18, hence `100000018` in the names)

| File | Rows × columns | Content |
|---|---|---|
| `lay_unscaled100000018_water_nl.csv` | Z × products | balanced composition, kg element per reference unit of product |
| `lay_f_unscaled100000018_water_nl.csv` | Z × elementary flows | balanced composition, kg element per reference unit of flow |
| `imb_unscaled100000018_water_nl.csv` | Z × activities | remaining imbalance = inputs − outputs, kg element per reference amount of the activity (positive = more of the element enters than leaves) |
| `coef_unscaled100000018_water_nl.csv` | activities × {carbon, water} | kg CO₂ and kg water added to each activity's balance (positive = output, negative = input) |

## Requirements
- Python 3.10 and the packages in [`requirements.txt`](requirements.txt) (`pyomo==6.5.0`, `pandas`, `numpy`,
  `scipy`, `openpyxl`, `unicodecsv`, `docplex`, `matplotlib`).
- **IBM ILOG CPLEX**, with the `cplex` executable on the `PATH` (Pyomo calls `SolverFactory('cplex')`). CPLEX is not
  installed by pip. It is free for academic use through the IBM Academic Initiative.
- A machine with plenty of memory: the full model has tens of thousands of products and activities × 92 elements.
  The CPLEX time limit is set to 250,000 s (about 70 hours) in `Element_balancer_water_CO2_added_2_2.py`; the
  published run was done on a computing cluster.

## Running
From this folder, with the two pickles in place:

```
python balance_those_elements_disaggr_2.py
```

The settings are at the end of the driver: `div` (divides the imbalance penalty `_big`), `tol` (scales the penalty on
changes to the composition) and `pen` (now only used in the file names; the penalty on the water/CO₂ terms it
belonged to is commented out). The run writes, in this folder:

- `lay_unscaled…`, `lay_f_unscaled…`, `imb_unscaled…`, `coef_unscaled…`: the results above (overwritten);
- `lay<div>.csv`, `lay_f<div>.csv`, `imb<div>.csv`: the same results in the rescaled units;
- `bom_mass.csv`, `comp_prod_0_validated.csv`, `comp_0_validated.csv`: the corrected masses and the initial guesses
  actually used;
- `cplex_<div><pen>.log`, `my_log.log`: solver and progress logs.

These intermediate files are listed in [`.gitignore`](.gitignore).

## Licence
MIT License, Copyright (c) 2026 Han De Wachter.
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
