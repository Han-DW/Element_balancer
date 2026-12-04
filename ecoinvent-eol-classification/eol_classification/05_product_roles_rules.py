"""Step 3a: rule-based draft role for every product used as input or reference product of a transforming activity.

Roles: material, component, packaging, fuel, process_chemical, capital_good, tool, consumable, service.
Output: cache/product_roles_draft.csv (product_id, name, unit, cpc, flags, producing activity, rule role, rule
confidence, rule evidence). The LLM review (step 3b) starts from this draft.
"""
import re

import pandas as pd

from config import CACHE, load_mass_csv

SERVICE_UNITS = {'kWh', 'MJ', 'metric ton*km', 'person*km', 'kg*day', 'm2*year', 'm*year', 'km*year', 'm3*year',
                 'hour', 'unit*year', 'guest night', 'ha'}
R = lambda *w: re.compile(r'\b(' + '|'.join(w) + r')', re.I)
PAT = [  # (role, pattern, confidence) -- first match wins
    ('service', R('transport', 'electricity', 'heat,', 'heat ', 'steam', 'process-specific burden', 'maintenance',
                  'drawing', 'rolling', 'metal working', 'blasting', 'tillage', 'sowing', 'harvesting', 'fertilising',
                  'irrigation', 'application of', 'mowing', 'baling', 'hoeing', 'ploughing', 'combine harvest',
                  'processing', 'impregnation', 'coating', 'anodis', 'welding', 'extrusion', 'injection moulding',
                  'moulding', 'thermoforming', 'calendering', 'zinc coat', 'cleaning', 'operation,', 'disposal',
                  'service', 'planting', 'drying', 'storage', 'treatment', 'mining,', 'excavation', 'hydraulic digger',
                  'skidder', 'skidding', 'forwarding', 'felling', 'loading', 'spraying', 'mulching', 'internet',
                  'printing', 'construction work'), 0.75),
    ('fuel', R('diesel', 'petrol', 'gasoline', 'kerosene', 'natural gas', 'hard coal', 'lignite', 'coke', 'fuel oil',
               'light fuel', 'heavy fuel', 'liquefied petroleum gas', 'biogas', 'wood pellet', 'wood chips',
               'charcoal', 'fuel', 'propane', 'butane', 'methane', 'sweet gas', 'sour gas', 'refinery gas',
               'blast furnace gas', 'coal', 'peat', 'bagasse'), 0.7),
    ('packaging', R('packaging', 'pallet', 'carton', 'corrugated board box', 'box', 'sack', 'crate', 'bag', 'drum',
                    'liquid packaging board'), 0.75),
    ('tool', R('mould', 'tool', 'drill bit', 'saw blade', 'die ', 'cutting', 'grinding wheel', 'abrasive'), 0.6),
    ('consumable', R('catalyst', 'zeolite', 'activated carbon', 'ion exchange', 'resin, ion', 'filter', 'membrane',
                     'refractory', 'electrode', 'anode', 'cathode', 'adsorbent', 'molecular sieve', 'glove'), 0.6),
    ('process_chemical', R('lubricat', 'solvent', 'pesticide', 'herbicide', 'insecticide', 'fungicide', 'detergent',
                           'explosive', 'flotation', 'refrigerant', 'antifreeze', 'hydraulic oil', 'acaricide',
                           'growth regulator', 'nitrification', 'chemical, organic', 'chemical, inorganic',
                           'cleaning agent', 'flux', 'surfactant', 'tensid', 'blasting agent'), 0.6),
    ('capital_good', R('building', 'factory', 'plant', 'machine', 'machinery', 'lorry', 'vehicle', 'tractor',
                       'locomotive', 'train', 'ship', 'vessel', 'aircraft', 'road', 'railway', 'track', 'pipeline',
                       'network', 'facility', 'well,', 'well ', 'landfill', 'harvester', 'excavator', 'trailer',
                       'barge', 'infrastructure', 'mine', 'quarry', 'hall', 'station', 'terminal', 'airport', 'port',
                       'dam', 'reservoir', 'tank', 'silo', 'greenhouse', 'stable', 'barn', 'housing system',
                       'installation', 'platform', 'rig', 'tanker', 'bus', 'tram', 'conveyor', 'crane', 'forklift',
                       'loader', 'dozer', 'reactor', 'incineration', 'hydropower', 'power plant', 'wind turbine',
                       'heat pump', 'boiler', 'furnace', 'kiln', 'unit,', 'system,', 'fleet', 'passenger car',
                       'scooter', 'bicycle', 'motorcycle', 'drilling', 'water works', 'sewer', 'cogen'), 0.6),
    ('component', R('engine', 'motor', 'inverter', 'charger', 'transformer', 'battery', 'printed wiring board',
                    'capacitor', 'resistor', 'diode', 'transistor', 'integrated circuit', 'cable', 'pump', 'fan',
                    'glider', 'powertrain', 'tyre', 'panel', 'module', 'cell,', 'frame', 'connector', 'switch',
                    'valve', 'display', 'chassis', 'gear', 'bearing', 'sensor', 'controller', 'converter',
                    'compressor', 'heat exchanger', 'radiator', 'window', 'door', 'pipe', 'fitting', 'wire',
                    'electronic', 'LCD', 'LED', 'keyboard', 'mouse', 'hard disk', 'power supply', 'mounting system',
                    'collector', 'wafer', 'solar', 'photovoltaic'), 0.6),
]
CPC_ROLE = [  # (CPC prefix, role, confidence) used when no name pattern matched
    ('53', 'capital_good', 0.75), ('54', 'service', 0.7), ('6', 'service', 0.7), ('7', 'service', 0.7),
    ('8', 'service', 0.65), ('9', 'service', 0.7), ('17', 'fuel', 0.5), ('12', 'fuel', 0.65), ('11', 'fuel', 0.65),
    ('33', 'fuel', 0.5), ('49', 'capital_good', 0.55), ('43', 'component', 0.45), ('44', 'capital_good', 0.5),
    ('45', 'component', 0.5), ('46', 'component', 0.55), ('47', 'component', 0.55), ('48', 'component', 0.5),
    ('42', 'component', 0.45), ('3', 'material', 0.55), ('0', 'material', 0.65), ('1', 'material', 0.55),
    ('2', 'material', 0.65), ('4', 'material', 0.5),
]


def draft_role(name, unit, cpc, capital, has_mass):
    cpc = (cpc or '').split(':')[0].strip()
    ev = []
    # the role describes what the product physically is; has_mass = 0 is handled in the pair decisions
    if unit in SERVICE_UNITS and not re.search(r'burned in', name):
        if unit == 'MJ' and re.search(R('gas', 'coal', 'oil', 'wood', 'diesel', 'fuel', 'biogas', 'lignite').pattern,
                                      name, re.I) and not name.startswith('heat'):
            return 'fuel', 0.7, f'fuel name in MJ'
        return 'service', 0.85, f'service unit {unit}'
    if re.search('burned in', name):
        return 'fuel', 0.8, "'burned in' = fuel combustion in a machine"
    for role, pat, conf in PAT:
        m = pat.search(name)
        if m:
            ev.append(f"name keyword '{m.group(0)}'")
            if role in ('capital_good', 'tool', 'component') and capital == 1:
                conf += 0.1
                ev.append('capital flag = 1')
            if role == 'material' and capital == 1:
                conf -= 0.2
            return role, round(min(conf, 0.9), 2), '; '.join(ev)
    for pre, role, conf in CPC_ROLE:
        if cpc.startswith(pre):
            if capital == 1 and role in ('material', 'component'):
                role, conf = ('capital_good' if unit == 'unit' else role), 0.45
                ev.append('capital flag = 1')
            ev.append(f'CPC {cpc}')
            return role, conf, '; '.join(ev)
    if capital == 1:
        return 'capital_good', 0.45, 'capital flag = 1, no keyword'
    return 'material', 0.4, 'default'


def main():
    ex = pd.read_parquet(CACHE / 'exchanges.parquet')
    tr = ex[ex.special_type == 'ordinary transforming']
    used = set(tr[(tr.direction == 'input') & (tr.amount != 0)].product_id) | set(tr[tr.is_reference].product_id)
    prod = ex[ex.product_id.isin(used)].groupby('product_id').agg(
        name=('product_name', 'first'), unit=('unit', 'first'), cpc=('cpc', 'first'))
    ref = tr[tr.is_reference]
    prod['producing_activity'] = ref.groupby('product_id').activity_name.agg(lambda s: s.value_counts().index[0])
    prod['n_producers'] = ref.groupby('product_id').activity_id.nunique()
    ti = tr[(tr.direction == 'input') & (tr.amount != 0)]
    prod['n_using_activities'] = ti.groupby('product_id').activity_id.nunique()
    prod['example_users'] = ti.groupby('product_id').activity_name.agg(
        lambda s: ' | '.join(s.value_counts().index[:3]))
    prod = prod.join(load_mass_csv().drop(columns='product_name'))
    prod['n_using_activities'] = prod.n_using_activities.fillna(0).astype(int)
    r = [draft_role(n, u, c, k, h) for n, u, c, k, h in
         zip(prod.name, prod.unit, prod.cpc, prod.capital_flag, prod.has_mass_flag)]
    prod['rule_role'], prod['rule_conf'], prod['rule_evidence'] = zip(*r)
    prod.index.name = 'product_id'
    prod.to_csv(CACHE / 'product_roles_draft.csv')
    print(len(prod), 'products')
    print(prod.rule_role.value_counts().to_string())
    print('inputs only:', prod[prod.n_using_activities > 0].rule_role.value_counts().to_dict())
    print(pd.crosstab(prod.rule_role, prod.capital_flag))


if __name__ == '__main__':
    main()
