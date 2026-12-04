"""Step 7: build dashboard.html, a reviewer-focused single self-contained file (data inlined, Chart.js from cdnjs).

Every label shown in the dashboard is defined once in DEFS (below) and summarised with its counts in the
"Label summary" section; hovering any label chip shows its definition and clicking it opens the glossary entry.
"""
import json
import random

import numpy as np
import pandas as pd

from config import CACHE, HERE, PREVIOUS_EOL_PICKLE, base_id

SEED = 42
POOL = 600

DEFS = {
    'decision': {
        '_title': 'Decision',
        '_about': 'What happens to the input. One decision per (activity, input) pair.',
        'embedded': 'The input ends up in (one of) the outputs of the activity, so no EOL flow is added.',
        'no_EOL': 'The input has no mass, is consumed in the process (burned, reacted, evaporated) or already leaves through a waste / used-product output of the activity. No EOL flow.',
        'needs_EOL': 'The input has mass, is not embedded and nothing carries it out. An EOL output of the same amount is added to the activity (row "<product>EOL" in VmU).',
    },
    'reason': {
        '_title': 'Reason',
        '_about': 'The single primary reason behind the decision.',
        'ingredient': 'Embedded: material converted into or dissolved in the output (flour in bread, cement in concrete, feedstock in a synthesis).',
        'component': 'Embedded: discrete part assembled into the output (engine in car, transformer on a printed wiring board).',
        'packaging': 'Embedded: packaging that leaves the activity together with the product.',
        'adjoining': 'Embedded: becomes part of a structure the output is attached to or installed in (fittings in a building, cable in a network).',
        'destroyed': 'No EOL: consumed in the process (burned, reacted into emissions or into waste treated elsewhere, evaporated).',
        'waste_flow_present': 'No EOL: the activity already has a waste or "used ..." output that carries this input.',
        'service': 'No EOL: the input has no mass of its own (energy, transport, processing services, has-mass flag 0).',
        'needs_EOL': 'Needs EOL: see the needs-EOL sub-reason.',
    },
    'sub_reason': {
        '_title': 'Needs-EOL sub-reason',
        '_about': 'Why an input that needs an EOL flow is not embedded. Only for decision needs_EOL.',
        'capital_good': 'A genuine capital good (machine, vehicle, building, infrastructure share) used by the activity.',
        'material_standin_for_device': 'A material (cast iron, steel, concrete, glass, rubber...) that is embedded wherever a product carries it, but that this dataset lists in place of a device, equipment or infrastructure part of a service or treatment activity. Needs EOL so its mass leaves; NOT a capital good.',
        'product_and_EOL_dataset': 'Input of a dataset whose product has no mass in the mass model because the dataset delivers the product together with its end of life ("No mass because all eol flows included" / shell products: housing systems, CHP units, collector fields, roads). The parts leave here as EOL; NOT a capital good.',
        'used_and_discarded': 'Has mass, used and thrown away: replaced resins, catalysts, refractories, anodes, packaging or paper discarded where no product leaves.',
        'tool_or_wear_part': 'Tool or wear part replaced regularly.',
        'other': 'Needs EOL for another reason (see evidence).',
    },
    'case_group': {
        '_title': 'Case group',
        '_about': 'Reviewer grouping of all pairs. N = needs EOL, E = embedded, X = no EOL. Each pair has exactly one.',
    },
    'role': {
        '_title': 'Input role',
        '_about': 'What the input product physically is (one role per product, from rules + LLM review, see product_roles.csv).',
        'material': 'Bulk substance converted into or becoming part of products (metals, polymers, minerals, chemicals, crops, water).',
        'component': 'Discrete manufactured part assembled into a larger product.',
        'packaging': 'Packaging item (box, pallet, film, sack).',
        'fuel': 'Burned for energy ("X, burned in Y" included).',
        'process_chemical': 'Auxiliary chemical consumed in a process (lubricant, solvent, pesticide, refrigerant, detergent).',
        'capital_good': 'Durable machine, vehicle, building, plant, network, road, mine, well, landfill.',
        'tool': 'Tool, mould, die.',
        'consumable': 'Item with mass used up and replaced (catalyst, ion-exchange resin, refractory, anode, filter).',
        'service': 'No mass of its own (energy, transport, processing service, field operation, treatment service).',
        'waste': 'Treated waste: only ever the (negative) reference product of a treatment activity.',
    },
    'output_type': {
        '_title': 'Output type',
        '_about': 'What the activity produces, used to judge whether an input can end up in it. Equal to the role of the reference product when the output has mass in the mass model.',
        'material': 'The output is a material with mass.', 'component': 'The output is a discrete part or device.',
        'capital_good': 'The output is a capital good (machine, building, vehicle, plant).',
        'fuel': 'The output is a fuel.', 'process_chemical': 'The output is an auxiliary chemical.',
        'packaging': 'The output is packaging.', 'consumable': 'The output is a consumable.', 'tool': 'The output is a tool.',
        'service': 'The reference product is a service but carries mass in the mass model.',
        'treatment': 'Waste treatment activity (negative reference product = the treated waste).',
        'no_mass_service': 'The output has no mass in the mass model (electricity, heat, transport, services): nothing can be embedded in it.',
        'no_mass_shell': 'A capital or component product with no mass in the mass model (shell: its parts must leave as EOL in its own dataset).',
    },
    'material_group': {
        '_title': 'Material group',
        '_about': 'Product family of the input, from its name, role and CPC code. Used to regroup cases across sectors.',
        'ferrous metal': 'Steel, iron, cast iron, ferro-alloys.', 'non-ferrous metal': 'Aluminium, copper, brass, bronze, lead, zinc, nickel, precious metals...',
        'glass, mineral wool': 'Flat glass, glass fibre, stone and glass wool.', 'construction mineral': 'Concrete, cement, mortar, gravel, sand, clay, brick, gypsum, lime, bitumen, pitch, stone, tiles.',
        'polymer, rubber, resin': 'Plastics, synthetic rubber, nylon, epoxy and other resins, foams.', 'wood, paper, board': 'Wood, sawnwood, paper, board, cartons, pulp.',
        'textile': 'Fibres, yarns, fabrics.', 'electronics, electrical': 'Cables, wires, printed wiring boards, displays, batteries, electronic parts.',
        'ion-exchange, adsorbent, catalyst': 'Ion-exchange resins, zeolites, activated carbon, catalysts.', 'refractory, ceramic': 'Refractories and ceramics.',
        'chemical': 'Other chemicals (CPC 33-35).', 'mineral, ore': 'Ores, minerals, natural water and other CPC section 1 products.',
        'agricultural, food': 'Crops, animals, food and feed (CPC sections 0 and 2).', 'other material': 'Material not covered by the groups above.',
        'machinery, building, infrastructure': 'Products with role capital_good.', 'component, device': 'Products with role component not in the groups above.',
        'packaging': 'Products with role packaging.', 'fuel': 'Products with role fuel.', 'process chemical': 'Products with role process_chemical.',
        'consumable': 'Products with role consumable not in the groups above.', 'tool': 'Products with role tool.', 'service': 'Products with role service.',
        'waste': 'Treated wastes.',
    },
    'decision_source': {
        '_title': 'Decision source',
        '_about': 'Where the final decision of a pair comes from.',
        'rule': 'Deterministic rule (07_pair_decisions.py), confidence >= 0.7, not reviewed.',
        'llm_confirmed': 'Rule confidence < 0.7; the LLM review of its key (input product x output family) kept the rule decision.',
        'llm_changed': 'Rule confidence < 0.7; the LLM review of its key changed the decision, reason or sub-reason.',
    },
    'match': {
        '_title': 'Pickle match type',
        '_about': 'How a pickle input entry (VmU < 0, incl. "_" / "#" variants) got its decision.',
        'exact': 'Decision of the same (base activity id, base product id) pair in flow_decisions.',
        'treated_waste': 'The input is the treated waste (reference product) of a treatment activity: no EOL.',
        'waste_input': 'A waste that the activity treats or co-processes (mainly clinker kilns) but that is not an ecospold input: no EOL (destroyed).',
        'product_fallback': 'No exact pair: majority decision of that product over all activities, confidence x 0.7.',
        'role_default': 'Product never classified: default from its role (capital/tool/consumable -> needs EOL, else no EOL), confidence 0.4.',
    },
    'flag_status': {
        '_title': 'Comparison with the previous EOL inclusion',
        '_about': 'Pickle entries compared with Mass_balanced_EOL_added.gz.pickle (EOL mirrored from the capital flag).',
        'kept': 'Previous EOL entry that is still needs_EOL.', 'removed': 'Previous EOL entry that is now embedded or no EOL.',
        'added': 'New EOL entry where there was none before.', 'neither': 'No EOL before or after.',
    },
    'confidence_band': {
        '_title': 'Confidence band',
        '_about': 'Confidence (0-1) of a decision: agreement of rules and review, reliability of masses (kg vs other units), specificity of the product.',
        'high (>= 0.85)': 'Rule and evidence agree, kg masses or unambiguous product.',
        'medium (0.7-0.85)': 'Sound rule, some uncertainty (non-kg masses, generic product).',
        'low (0.5-0.7)': 'Reviewed by LLM or ambiguous; worth a look.', 'very low (< 0.5)': 'Doubtful; review first.',
    },
    'term': {
        '_title': 'Other terms',
        '_about': 'Columns and words used in the tables.',
        'pair': 'One (transforming activity, intermediate input) combination of the ecospold files. 92,560 in total.',
        'pickle entry': 'One input cell of VmU in Mass_balanced.gz.pickle (row = product incl. variant, column = activity incl. variant).',
        'variant': 'Disaggregated pickle row or column ("<id>_from~...", "<id>_to~...", "<id>#RU"); it takes the decision of its base id.',
        'transforming activity': 'Ordinary production or treatment dataset (markets and market groups excluded).',
        'reference product': 'Output in outputGroup 0 of the ecospold dataset.',
        'capital flag': 'Column 2 of Mass_3_10.csv: the previous per-product capital flag.',
        'has-mass flag': 'Column 4 of Mass_3_10.csv: 0 = product without mass in the mass model.',
        'mass ratio': 'Input mass / output mass of the activity (mu from the pickle). > 1.05 means the input cannot be embedded, but only decided on when both masses are in kg.',
        'evidence': 'Rule evidence, then "|| LLM review: ..." when reviewed.',
        'new vs capital flag': 'Product NOT flagged as capital that needs EOL in at least one activity.',
        'removed vs capital flag': 'Product flagged as capital that is embedded or no EOL in at least one activity.',
        'always EOL': 'Product that needs EOL in every activity that uses it.',
        'validation case': 'Row of the expected-outcome table of the task, checked automatically: all pairs whose input and activity names match the case patterns are compared with the expected outcome (n pairs / n ok / share ok).',
        'sector': 'ISIC rev.4 section of the activity (letter + name).',
        'share EOL': 'Share of pairs in the cell that need EOL.',
    },
}


def band(c):
    return 'high (>= 0.85)' if c >= 0.85 else 'medium (0.7-0.85)' if c >= 0.7 else 'low (0.5-0.7)' if c >= 0.5 \
        else 'very low (< 0.5)'


def r3(x):
    return None if x is None or (isinstance(x, float) and not np.isfinite(x)) else float(f'{x:.4g}')


def records(d):
    return [{k: (r3(v) if isinstance(v, (float, np.floating)) else (int(v) if isinstance(v, np.integer) else v))
             for k, v in row.items()} for row in d.to_dict('records')]


def build_data():
    """Collect everything the dashboard shows (full local version). 12_public_dashboard.py sanitises it."""
    f = pd.read_parquet(HERE / 'flow_decisions.parquet')
    pf = pd.read_parquet(CACHE / 'pickle_flow_decisions.parquet')
    acts = pd.read_parquet(CACHE / 'activities.parquet')
    ex = pd.read_parquet(CACHE / 'exchanges.parquet')
    roles = pd.read_csv(HERE / 'product_roles.csv', index_col=0)
    names = roles['name'].to_dict()
    cg = pd.read_csv(CACHE / 'case_groups.csv')
    val = pd.read_csv(CACHE / 'validation_flow_decisions.csv')
    for _, r in cg.iterrows():
        DEFS['case_group'][r.case_group] = f'{r.label}. {r.definition}'
    cg_label = dict(zip(cg.case_group, cg.label))
    DEFS['case_group']['not an input'] = ('Only in the comparison with the previous EOL inclusion: the previous EOL entry '
                                          'mirrors an input that is not an input (VmU < 0) of the base pickle.')
    f['band'] = f.confidence.map(band)
    f['flagged'] = np.where(f.capital_flag == 1, 'flagged', 'not flagged')

    # ---------- previous vs new on pickle entries
    B = pd.read_pickle(PREVIOUS_EOL_PICKLE, compression='gzip')
    VB = B['VmU']
    E = VB.loc[[i for i in VB.index if i.endswith('EOL')]].fillna(0)
    ri, ci = np.nonzero(E.values)
    prev = pd.DataFrame({'row_id': [E.index[i][:-3] for i in ri], 'col_id': E.columns[ci]})
    cmp_ = pf.merge(prev.assign(prev=True), on=['row_id', 'col_id'], how='outer')
    cmp_['prev'] = cmp_.prev.fillna(False).astype(bool)
    cmp_['new'] = cmp_.eol_amount.fillna(0) > 0
    cmp_['status'] = np.select([cmp_.prev & cmp_.new, cmp_.prev & ~cmp_.new, ~cmp_.prev & cmp_.new],
                               ['kept', 'removed', 'added'], 'neither')
    cmp_['case_group'] = cmp_.case_group.fillna('not an input')
    cmp_['input_id'] = cmp_.input_id.fillna(cmp_.row_id.map(base_id))
    status_cg = cmp_[cmp_.status != 'neither'].groupby(['status', 'case_group']).size().reset_index(name='n')
    dis = cmp_[cmp_.status.isin(['removed', 'added'])].groupby('input_id').agg(
        removed=('status', lambda s: int((s == 'removed').sum())), added=('status', lambda s: int((s == 'added').sum())))
    dis['total'] = dis.removed + dis.added
    dis_top = [{'name': names.get(i, i), 'removed': int(r.removed), 'added': int(r.added)}
               for i, r in dis.sort_values('total', ascending=False).head(20).iterrows()]

    # ---------- label summary counts
    def counts(col, data=f):
        return data[col].value_counts().to_dict()
    summary = {
        'decision': counts('decision'), 'reason': counts('reason'),
        'sub_reason': counts('sub_reason', f[f.decision == 'needs_EOL']),
        'case_group': counts('case_group'), 'role': counts('input_role'), 'output_type': counts('output_type'),
        'material_group': counts('material_group'), 'decision_source': counts('decision_source'),
        'match': pf.match.value_counts().to_dict(), 'flag_status': cmp_.status.value_counts().to_dict(),
        'confidence_band': counts('band'),
    }
    totals = {'pairs': len(f), 'activities': int(f.activity_id.nunique()), 'products': int(f.input_id.nunique()),
              'pickle_entries': len(pf), 'pickle_eol': int((pf.eol_amount > 0).sum()),
              'prev_eol': int(cmp_.prev.sum())}

    # ---------- case groups
    pe = pf[pf.eol_amount > 0].case_group.value_counts()
    cgs = []
    for k, lab in cg_label.items():  # 16 groups
        d = f[f.case_group == k]
        top = d.groupby('input_id').agg(name=('input_name', 'first'), mg=('material_group', 'first'),
                                        n=('activity_id', 'size'), conf=('confidence', 'mean'),
                                        flag=('capital_flag', 'first'),
                                        sectors=('sector', lambda s: ', '.join(f'{x[:1]} {v}' for x, v in
                                                                               s.value_counts().items())))
        top = top.sort_values('n', ascending=False).head(25)
        cgs.append({'key': k, 'label': lab, 'decision': d.decision.iloc[0] if len(d) else '',
                    'pairs': len(d), 'products': int(d.input_id.nunique()), 'activities': int(d.activity_id.nunique()),
                    'pickle_eol': int(pe.get(k, 0)), 'not_flagged': int((d.capital_flag == 0).sum()),
                    'flagged': int((d.capital_flag == 1).sum()), 'conf': r3(d.confidence.mean()),
                    'sectors': d.sector.value_counts().head(6).to_dict(),
                    'mgroups': d.material_group.value_counts().head(6).to_dict(),
                    'top': records(top)})

    # ---------- material group x sector matrix (material-like groups only)
    mat = f[~f.material_group.isin(['service', 'fuel', 'waste'])]
    sectors = sorted(mat.sector.unique())
    mx = []
    for g_, d in mat.groupby('material_group'):
        row = {'group': g_, 'n': len(d), 'eol': int((d.decision == 'needs_EOL').sum()), 'cells': {}}
        for s_, ds in d.groupby('sector'):
            ne = int((ds.decision == 'needs_EOL').sum())
            dom = ds[ds.decision == 'needs_EOL'].case_group.value_counts()
            row['cells'][s_] = {'n': len(ds), 'eol': ne, 'emb': int((ds.decision == 'embedded').sum()),
                                'cg': dom.index[0] if len(dom) else '',
                                'top': ', '.join(ds[ds.decision == 'needs_EOL'].input_name.value_counts().index[:4])}
        mx.append(row)
    mx.sort(key=lambda r: -r['eol'])
    # sector-specific: material groups mostly embedded overall but needing EOL in one sector
    spec = []
    for r in mx:
        tot_emb = sum(c['emb'] for c in r['cells'].values())
        for s_, c in r['cells'].items():
            other_n = r['n'] - c['n']
            other_emb = tot_emb - c['emb']
            if c['eol'] >= 10 and c['eol'] / c['n'] >= 0.3 and other_n and other_emb / other_n >= 0.5:
                spec.append({'group': r['group'], 'sector': s_, 'eol': c['eol'], 'n': c['n'],
                             'share': r3(c['eol'] / c['n']), 'emb_elsewhere': r3(other_emb / other_n),
                             'cg': c['cg'], 'top': c['top']})
    spec.sort(key=lambda r: -r['eol'])

    # ---------- flag comparison product tables
    g = f.groupby('input_id')
    t = pd.DataFrame({'name': g.input_name.first(), 'role': g.input_role.first(), 'mg': g.material_group.first(),
                      'n_act': g.activity_id.nunique(),
                      'n_eol': g.apply(lambda d: d[d.decision == 'needs_EOL'].activity_id.nunique()),
                      'n_emb': g.apply(lambda d: d[d.decision == 'embedded'].activity_id.nunique()),
                      'conf': g.confidence.mean(), 'flag': g.capital_flag.first()})
    cg_eol = f[f.decision == 'needs_EOL'].groupby('input_id').case_group.agg(
        lambda s: ', '.join(f'{k} {v}' for k, v in s.value_counts().items()))
    cg_no = f[f.decision != 'needs_EOL'].groupby('input_id').case_group.agg(
        lambda s: ', '.join(f'{k} {v}' for k, v in s.value_counts().items()))
    sec_eol = f[f.decision == 'needs_EOL'].groupby('input_id').sector.agg(
        lambda s: ', '.join(f'{x[:1]} {v}' for x, v in s.value_counts().items()))
    t['cg_eol'], t['cg_no'], t['sec_eol'] = cg_eol, cg_no, sec_eol
    t = t.fillna({'cg_eol': '', 'cg_no': '', 'sec_eol': ''})
    new_vs_flag = t[(t.n_eol > 0) & (t.flag == 0)].sort_values('n_eol', ascending=False)
    removed_vs_flag = t[(t.flag == 1) & (t.n_act > t.n_eol)].sort_values('n_act', ascending=False)
    always = t[(t.n_eol == t.n_act) & (t.n_act > 0)].sort_values('n_act', ascending=False)
    cols_t = ['name', 'role', 'mg', 'n_eol', 'n_emb', 'n_act', 'conf', 'cg_eol', 'cg_no', 'sec_eol']

    # ---------- explorer (product x sector x case group)
    xp = f.groupby(['input_id', 'sector', 'case_group']).agg(
        name=('input_name', 'first'), mg=('material_group', 'first'), decision=('decision', 'first'),
        sub=('sub_reason', 'first'), n=('activity_id', 'size'), conf=('confidence', 'mean'),
        flag=('capital_flag', 'first'), ex=('activity_name', lambda s: ' | '.join(s.value_counts().index[:3]))
    ).reset_index().drop(columns='input_id')

    # ---------- other sections
    col_act = pd.Series({c: base_id(c) for c in set(pf.col_id) | set(prev.col_id)})
    sec_of = col_act.map(f.drop_duplicates('activity_id').set_index('activity_id').sector)
    before, after = set(prev.col_id), set(pf[pf.eol_amount > 0].col_id)
    sector_share = []
    for s_, cols in sec_of.dropna().groupby(sec_of.dropna()).groups.items():
        cols = set(cols)
        sector_share.append({'sector': s_, 'n': len(cols), 'before': r3(len(cols & before) / len(cols)),
                             'after': r3(len(cols & after) / len(cols))})
    sector_share.sort(key=lambda d: d['sector'])
    least = f.nsmallest(20, 'confidence')
    in_pickle = sorted(set(pf[pf.match == 'exact'].activity_id))
    pool = random.Random(SEED).sample(in_pickle, min(POOL, len(in_pickle)))
    outs = ex[ex.activity_id.isin(pool) & (ex.direction == 'output')]
    fp = f[f.activity_id.isin(pool)]
    procs = []
    for a in pool:
        ar = acts.loc[a]
        o, i = outs[outs.activity_id == a], fp[fp.activity_id == a]
        procs.append({'name': ar.activity_name, 'geo': ar.geography, 'ref': ar.ref_product, 'ref_unit': ar.ref_unit,
                      'sector': i.sector.iloc[0] if len(i) else '',
                      'outputs': [[n, r3(x), u, c or ''] for n, x, u, c in
                                  zip(o.product_name, o.amount, o.unit, o.byproduct_class)],
                      'inputs': [[n, u, r3(x), d, rs, s, r3(c), e[:300], k] for n, u, x, d, rs, s, c, e, k in
                                 zip(i.input_name, i.input_unit, i.input_amount, i.decision, i.reason, i.sub_reason,
                                     i.confidence, i.evidence, i.case_group)]})

    data = {'defs': DEFS, 'summary': summary, 'totals': totals, 'case_groups': cgs, 'sectors': sectors,
            'matrix': mx, 'specific': spec, 'status_cg': records(status_cg), 'dis_top': dis_top,
            'sector_share': sector_share, 'conf_hist': np.histogram(f.confidence, bins=20, range=(0, 1))[0].tolist(),
            'new_vs_flag': records(new_vs_flag[cols_t]), 'removed_vs_flag': records(removed_vs_flag[cols_t]),
            'always': records(always[cols_t]), 'explorer': records(xp),
            'least': records(least[['activity_name', 'input_name', 'decision', 'reason', 'sub_reason', 'case_group',
                                    'confidence', 'evidence']]),
            'validation': records(val[['case', 'expected', 'n_pairs', 'n_ok', 'share_ok', 'other_outcomes']]),
            'procs': procs, 'seed': SEED, 'public': False}
    # product-level view of the least confident decisions (used by the public dashboard)
    lp = f.groupby(['input_id', 'case_group']).agg(name=('input_name', 'first'), mg=('material_group', 'first'),
                                                  decision=('decision', 'first'), n=('activity_id', 'size'),
                                                  conf=('confidence', 'mean')).reset_index()
    data['least_products'] = records(lp.nsmallest(30, 'conf').drop(columns='input_id'))
    return data


def render(data, out):
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, default=str).replace('</', '<\\/')
    out.write_text(TEMPLATE.replace('__DATA__', payload), encoding='utf-8')
    print(out.name, 'written,', round(len(payload) / 1e6, 2), 'MB of data')


def main():
    render(build_data(), HERE / 'dashboard.html')


TEMPLATE = (HERE / 'dashboard_template.html').read_text(encoding='utf-8') if (HERE / 'dashboard_template.html').exists() else ''

if __name__ == '__main__':
    main()
