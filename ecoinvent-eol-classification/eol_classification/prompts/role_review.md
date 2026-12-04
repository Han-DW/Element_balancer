# Prompt: product role review (step 3b)

Used with `cache/role_review/input_<k>.csv` written by `05_product_roles_rules.py` (products split into 8 parts of
~500, sorted by name). Each part was given to one LLM agent (Claude) with file access; the agent wrote
`cache/role_review/output_<k>.csv`, which `06_merge_roles.py` merges. Replace `<k>` by the part number.

---

You are classifying ecoinvent 3.10 products into a physical ROLE, for a study that decides whether an input to an
activity ends up embedded in the activity's output or must leave it as an end-of-life (EOL) flow.

Input file: `cache/role_review/input_<k>.csv` (CSV with header). Columns: product_id, name, unit, cpc (CPC code:
description), capital_flag (1 = the researcher flagged it as a capital product earlier; known to be imperfect),
has_mass_flag (0 = product has no mass in the researcher's mass model; ignore it for the role), producing_activity,
n_using_activities, example_users (activities that use it as input), rule_role and rule_conf (a keyword-based draft,
often wrong; do not trust it blindly).

Output file: `cache/role_review/output_<k>.csv` with header `product_id,role,confidence,reasoning` and exactly one row
for every product_id of the input. Quote fields with the csv module conventions. reasoning = one short sentence
(max ~20 words) saying why. confidence = 0..1 (how sure you are of the role; lower it for generic names like
"chemical, organic" or ambiguous products).

Roles (pick exactly one; describe what the product physically IS and how it is typically used when it appears as an
input):
- material: bulk substance that is converted into or becomes part of products (metals, polymers, minerals, chemicals
  used as feedstock, crops, feed, water, wood, intermediates, fertilisers).
- component: discrete manufactured part that is assembled into a larger product (engine, glider, powertrain,
  inverter, charger, transformer, printed wiring board, battery cell, tyre, cable, pump, panel, PV module, window,
  electronic parts).
- packaging: packaging items (boxes, pallets, films for packaging, sacks, drums).
- fuel: burned for energy (diesel, natural gas, coal, wood chips, "X, burned in Y" which is fuel combustion in a
  machine).
- process_chemical: auxiliary chemical consumed in a process but not part of the product (lubricating oil, solvents,
  pesticides, detergents, explosives, flotation agents, refrigerants, cleaning agents).
- capital_good: durable machines, vehicles, buildings, infrastructure, plants, networks, roads, mines, wells,
  landfills (e.g. "industrial machine, heavy", "passenger car", "lorry", "building, hall", "wafer factory",
  "distribution network"). A passenger car used for transport is a capital good. Note: an engine or a powertrain is a
  component, not a capital good.
- tool: tools, moulds, dies, wear parts replaced regularly.
- consumable: items with mass used up and discarded (catalysts, adsorbents, filters, membranes, refractories,
  electrodes, gloves).
- service: no mass of its own — energy carriers like electricity/heat/steam as energy, transport (t*km, p*km),
  processing services in kg (sheet rolling, wire drawing, metal working, blasting, coating, extrusion, injection
  moulding), field operations (tillage, harvesting, per ha), maintenance, treatment services, "process-specific
  burdens", land occupation, construction/installation work services.

Process the file in batches of about 50 rows: read a batch, decide, append to the output file, continue until all
rows are done. Use a small script only for reading/writing the CSV, but make every role decision yourself by reading
the names — do NOT write a keyword classifier. Keep temporary files in a private folder. Do not modify any other file.
When done, verify the output has one unique row per input product_id, and report the count per role and the products
you found hardest.
