"""Step 4d: reviewer tags, case groups, material groups and sectors on flow_decisions.

Adds to flow_decisions.parquet / .csv (decision itself unchanged):
  sector          ISIC section of the activity (letter + name)
  material_group  product family of the input (metals, glass, construction minerals, ...)
  sub_reason      two new needs_EOL sub-reasons replace capital_good / other / tool_or_wear_part:
                    material_standin_for_device : a material that is embedded wherever there is a product to carry
                        it, but needs EOL here because the dataset lists it in place of a device or equipment part
                        (cast iron, steel, concrete, glass in electricity, irrigation, landfills, services).
                        Not a capital good.
                    product_and_EOL_dataset : input of a dataset whose product has no mass in the mass model
                        because it delivers the product together with its end of life
                        ('No mass because all eol flows included' / shell products). Not a capital good.
  sub_reason_before_tags   the sub_reason before this step
  case_group      one reviewer group per pair (see CASE_GROUPS)
Products used in several case groups across sectors are summarised in cache/product_case_summary.parquet.
"""
import re

import pandas as pd

from config import CACHE, HERE

ISIC = [(1, 3, 'A', 'Agriculture, forestry and fishing'), (5, 9, 'B', 'Mining and quarrying'),
        (10, 33, 'C', 'Manufacturing'), (35, 35, 'D', 'Electricity, gas, steam'),
        (36, 39, 'E', 'Water, sewerage, waste'), (41, 43, 'F', 'Construction'), (45, 47, 'G', 'Trade'),
        (49, 53, 'H', 'Transport and storage'), (55, 56, 'I', 'Accommodation and food'),
        (58, 63, 'J', 'Information and communication'), (64, 66, 'K', 'Finance'), (68, 68, 'L', 'Real estate'),
        (69, 75, 'M', 'Professional and technical'), (77, 82, 'N', 'Administrative services'),
        (84, 84, 'O', 'Public administration'), (85, 85, 'P', 'Education'), (86, 88, 'Q', 'Health'),
        (90, 93, 'R', 'Arts and recreation'), (94, 96, 'S', 'Other services')]

MATERIAL_GROUPS = [  # (group, name regex) - first match wins; applied before the role/CPC fallback
    ('ion-exchange, adsorbent, catalyst', r'ion exchange|anionic resin|cationic resin|zeolite|activated carbon|catalyst|molecular sieve'),
    ('refractory, ceramic', r'refractory|ceramic|porcelain|fireclay'),
    ('ferrous metal', r'\b(steel|iron|cast iron|ferro)'),
    ('non-ferrous metal', r'\b(aluminium|copper|brass|bronze|lead|zinc|nickel|tin|titanium|chromium|magnesium|silver|gold|platinum|tungsten|molybdenum)\b'),
    ('glass, mineral wool', r'glass|stone wool|rock wool|mineral wool'),
    ('construction mineral', r'concrete|cement|mortar|gravel|sand|clay|brick|gypsum|lime|plaster|bitumen|asphalt|pitch|stone|tile|aggregate'),
    ('polymer, rubber, resin', r'poly|nylon|rubber|resin|plastic|epoxy|pvc|polyester|silicone|foam|fibre reinforced'),
    ('wood, paper, board', r'wood|timber|sawnwood|paper|board|carton|cardboard|kraft|pulp|particle'),
    ('textile', r'textile|fibre|yarn|fabric|cotton|jute'),
    ('electronics, electrical', r'electronic|printed wiring|cable|wire|integrated circuit|display|battery|transformer|inverter|capacitor|keyboard|LED'),
]
ROLE_GROUP = {'capital_good': 'machinery, building, infrastructure', 'tool': 'tool', 'fuel': 'fuel',
              'service': 'service', 'process_chemical': 'process chemical', 'component': 'component, device',
              'consumable': 'consumable', 'packaging': 'packaging', 'waste': 'waste'}

# case groups: (key, label, definition)
CASE_GROUPS = [
    ('N1', 'Capital good used', 'A machine, vehicle, building or infrastructure share is used by the activity and not built into its output. Needs EOL (capital_good).'),
    ('N2', 'Material stand-in for a device', 'A material (cast iron, steel, concrete, glass, rubber...) that is embedded wherever a product carries it, but here the dataset lists it in place of a device, equipment or infrastructure part of a service or treatment activity. Needs EOL so that its mass leaves; not a capital good.'),
    ('N3', 'Device or component used and discarded', 'A discrete device or part (keyboard, display, pump...) used by a service or non-assembly activity and discarded. Needs EOL.'),
    ('N4', 'Consumable replaced', 'Ion-exchange resins, catalysts, refractories, anodes, filters: worn out and replaced. Needs EOL (used_and_discarded).'),
    ('N5', 'Tool or wear part', 'Tools and wear parts replaced regularly. Needs EOL (tool_or_wear_part).'),
    ('N6', 'Product-and-EOL dataset', "Input of a dataset whose product has no mass in the mass model because it delivers the product together with its end of life ('No mass because all eol flows included' / shell). The parts must leave here as EOL; not a capital good."),
    ('N7', 'Packaging or material discarded on site', 'Packaging, paper, board or wood used where no product leaves to carry it, discarded on site. Needs EOL (used_and_discarded).'),
    ('E1', 'Capital good built into the output', 'A capital good (machine, tank, building part) installed into the plant, vehicle or structure this activity produces. Embedded.'),
    ('E2', 'Component assembled', 'A discrete part assembled into the output (engine in car, transformer on a board). Embedded.'),
    ('E3', 'Material ingredient', 'Material converted into or dissolved in the output (cement in concrete, steel in a glider, feedstock). Embedded.'),
    ('E4', 'Adjoining (installed in a structure)', 'Becomes part of a structure the output is attached to or installed in. Embedded.'),
    ('E5', 'Packaging leaving with the product', 'Packaging that leaves with the product. Embedded.'),
    ('X1', 'Carried by a waste or used-product output', 'The activity already has a waste or used-product output carrying this input. No EOL.'),
    ('X2', 'Fuel burned', 'Fuel combusted in the activity. No EOL (destroyed).'),
    ('X3', 'Chemical or material consumed', 'Process chemical, water or material reacted, evaporated or sent to waste water / emissions. No EOL (destroyed).'),
    ('X4', 'Service or no mass', 'Energy, transport, processing services and products without mass in the mass model. No EOL.'),
]
CG_LABEL = {k: l for k, l, _ in CASE_GROUPS}


def isic_section(s):
    try:
        d = int(str(s)[:2])
    except ValueError:
        return 'unknown'
    return next((f'{c} {n}' for lo, hi, c, n in ISIC if lo <= d <= hi), 'unknown')


def material_group(name, role, cpc):
    if role in ('capital_good', 'tool', 'fuel', 'service', 'waste'):
        return ROLE_GROUP[role]
    for g, pat in MATERIAL_GROUPS:
        if re.search(pat, name, re.I):
            return g
    if role in ROLE_GROUP:
        return ROLE_GROUP[role]
    c = str(cpc or '')[:2]
    if c[:1] in ('0', '2') or c in ('21', '22', '23'):
        return 'agricultural, food'
    if c in ('33', '34', '35'):
        return 'chemical'
    if c[:1] == '1':
        return 'mineral, ore'
    return 'other material'


def case_group(r):
    d, rs, role, ot = r.decision, r.reason, r.input_role, r.output_type
    if d == 'needs_EOL':
        if ot == 'no_mass_shell':
            return 'N6'
        if role == 'consumable':
            return 'N4'
        if role == 'tool' or (r.sub_reason_before_tags == 'tool_or_wear_part' and role != 'material'):
            return 'N5'
        if role == 'capital_good':
            return 'N1'
        if role == 'component':
            return 'N3'
        if role == 'packaging' or (role == 'material' and r.material_group == 'wood, paper, board'):
            return 'N7'
        return 'N2'
    if d == 'embedded':
        if rs == 'component' and role == 'capital_good':
            return 'E1'
        return {'component': 'E2', 'ingredient': 'E3', 'adjoining': 'E4', 'packaging': 'E5'}[rs]
    if rs == 'waste_flow_present':
        return 'X1'
    if rs == 'service':
        return 'X4'
    return 'X2' if role == 'fuel' else 'X3'


NEW_SUB = {'N2': 'material_standin_for_device', 'N6': 'product_and_EOL_dataset'}


def main():
    f = pd.read_parquet(HERE / 'flow_decisions.parquet')
    roles = pd.read_csv(HERE / 'product_roles.csv', index_col=0)
    acts = pd.read_parquet(CACHE / 'activities.parquet')
    if 'sub_reason_before_tags' not in f:
        f['sub_reason_before_tags'] = f.sub_reason
    f['sub_reason'] = f.sub_reason_before_tags
    f['sector'] = f.activity_id.map(acts.isic).map(isic_section)
    mg = {p: material_group(n, ro, c) for p, n, ro, c in zip(roles.index, roles['name'], roles.role, roles.cpc)}
    f['material_group'] = f.input_id.map(mg)
    f['case_group'] = [case_group(r) for r in f.itertuples()]
    for k, s in NEW_SUB.items():
        f.loc[f.case_group == k, 'sub_reason'] = s
    f['case_group_label'] = f.case_group.map(CG_LABEL)
    f.to_parquet(HERE / 'flow_decisions.parquet', index=False)
    f.to_csv(HERE / 'flow_decisions.csv', index=False)
    roles['material_group'] = roles.index.map(mg)
    roles.to_csv(HERE / 'product_roles.csv')
    pd.DataFrame(CASE_GROUPS, columns=['case_group', 'label', 'definition']).to_csv(
        CACHE / 'case_groups.csv', index=False)

    print(f.groupby(['case_group', 'case_group_label']).size().to_string())
    print(f[f.decision == 'needs_EOL'].sub_reason.value_counts().to_string())
    n = f[(f.decision == 'needs_EOL') & (f.capital_flag == 0)]
    print('new vs capital flag by case group:', n.case_group.value_counts().to_dict())
    print('material groups of N2:', f[f.case_group == 'N2'].material_group.value_counts().to_dict())
    print('N7 examples:', f[f.case_group == 'N7'].input_name.value_counts().head(8).to_dict())


if __name__ == '__main__':
    main()
