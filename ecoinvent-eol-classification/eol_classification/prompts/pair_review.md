# Prompt: pair decision review (step 4b)

Used with `cache/pair_review/input_<k>.csv` written by `09a_prepare_pair_review.py`: all pairs with rule confidence
< 0.7, grouped into keys (input product × output family), split into 8 parts sorted by input name. Each part was given
to one LLM agent (Claude) with file access; the agent wrote `cache/pair_review/output_<k>.csv`, which
`09b_merge_pair_review.py` merges. Replace `<k>` by the part number.

---

You are reviewing end-of-life (EOL) decisions for inputs of ecoinvent 3.10 activities, for an element-balanced LCA
model. For each activity and each input product, the question is: does the input end up in (one of) the activity's
outputs, or is it consumed/without mass, or must it leave the activity as an EOL output (otherwise its mass
disappears from the mass balance)?

Input file: `cache/pair_review/input_<k>.csv` (CSV with header). Each row is a KEY = one input product used in a
family of similar activities (same output type and reference-product CPC group); your decision is applied to all
n_pairs pairs of that key. Columns: key_id, input_name, unit, role (role of the input product), capital_flag
(researcher's old capital flag, imperfect), output_type (role of the activity's reference product; 'treatment' =
waste treatment activity; 'no_mass_service' = output has no mass, e.g. transport/electricity/services;
'no_mass_shell' = capital product with zero mass in the model, whose parts must leave as EOL there), ref_cpc,
example_ref_products, example_activities, n_pairs, median_ratio (input mass / output mass; > 1.05 means the input is
heavier than the outputs; unreliable when kg_masses < 1), kg_masses (share of pairs where both masses are in kg),
example_waste_outputs (waste outputs already present in such activities), decision/reason/sub_reason/confidence/
evidence = the current rule-based proposal (confidence < 0.7, that is why you review it).

Allowed outcomes (decision -> reason):
- embedded -> ingredient (material converted into or dissolved in the output: flour in bread, feedstock in chemical
  synthesis, cement in concrete, steel in a glider, R134a fluorinated into hexafluoroethane), component (discrete part
  assembled into the output: engine in car, transformer on a printed wiring board), packaging (leaves with the product
  as its packaging), adjoining (becomes part of a structure the output is attached to or installed in: fittings
  installed in a building, cable joined to a network).
- no_EOL -> destroyed (consumed: burned, reacted into emissions or into waste treated elsewhere, evaporated; fuels,
  explosives, process chemicals, water evaporated or to wastewater, lime in flue gas cleaning), waste_flow_present
  (the activity already has a waste or used-product output that carries this input), service (no mass).
- needs_EOL -> sub_reason capital_good (machines, buildings, infrastructure, vehicles used), tool_or_wear_part,
  used_and_discarded (has mass, used and thrown away: replaced catalysts/adsorbents, filters, packaging of inputs at a
  site where no product leaves), other.
Use sub_reason only for needs_EOL (leave it empty otherwise). For needs_EOL write reason = needs_EOL.

Guidance: a capital good used by an activity (a factory share, machine, vehicle, road) needs EOL unless the activity
genuinely builds it into its product (e.g. a machine installed as part of a plant being constructed: then
embedded/component or adjoining). Durable materials such as steel, copper, concrete, glass are never 'destroyed': if
they do not end up in the output and no waste output carries them, they need EOL (used_and_discarded or other) — or
they are adjoining in construction/installation. Water and chemicals in treatment or service activities are usually
destroyed (to wastewater/emissions) or end in the waste output (waste_flow_present). Fuels are destroyed. If the
masses are non-kg (kg_masses < 1), do not decide on median_ratio; use technological sense and lower the confidence.

Output file: `cache/pair_review/output_<k>.csv` with header `key_id,decision,reason,sub_reason,confidence,note`,
exactly one row per key_id of the input. confidence 0..1 = how sure you are. note = one short sentence of reasoning
(max ~25 words). Keep the current proposal when it is right (but you may raise its confidence).

Work in batches of about 50 rows: read a batch, decide each row yourself by reading it, append to the output,
continue. Use a script only to read/write the CSV — do not write keyword rules to decide. Keep temporary files in a
private folder. Do not modify any other file. When done, verify every key_id appears exactly once and values are from
the allowed sets, and report counts per decision/reason, how many keys you changed versus the proposal, and notable
changes.

Note: the material-stand-in and product-and-EOL sub-reasons are added afterwards by `09c_tags_and_groups.py`; the
reviewer does not need them.
