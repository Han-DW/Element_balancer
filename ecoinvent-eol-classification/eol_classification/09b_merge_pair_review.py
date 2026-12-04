"""Step 4c: merge the LLM pair review into the rule decisions -> flow_decisions.parquet / .csv

Pairs with rule confidence < 0.7 take the reviewed decision of their key (input product, output family).
Confidence: review agrees with the rule -> max(rule, review); review changes it -> review confidence.
Adds previous_EOL (mirrored EOL in Mass_balanced_EOL_added.gz.pickle for this activity and input) and capital_flag.
"""
import glob

import numpy as np
import pandas as pd

from config import CACHE, HERE, PREVIOUS_EOL_PICKLE, base_id

DEC = {'embedded': {'ingredient', 'component', 'packaging', 'adjoining'},
       'no_EOL': {'destroyed', 'waste_flow_present', 'service'},
       'needs_EOL': {'needs_EOL'}}
SUBS = {'capital_good', 'tool_or_wear_part', 'used_and_discarded', 'other'}


def previous_eol_pairs():
    B = pd.read_pickle(PREVIOUS_EOL_PICKLE, compression='gzip')['VmU']
    E = B.loc[[i for i in B.index if i.endswith('EOL')]].fillna(0)
    r, c = np.nonzero(E.values)
    return {(base_id(E.columns[j]), base_id(E.index[i][:-3])) for i, j in zip(r, c)}


def load_review():
    k = pd.read_parquet(CACHE / 'pair_review' / 'keys.parquet')
    parts = sorted(glob.glob(str(CACHE / 'pair_review' / 'output_*.csv')))
    rv = pd.concat([pd.read_csv(p, dtype=str) for p in parts]).drop_duplicates('key_id')
    rv['confidence'] = pd.to_numeric(rv.confidence, errors='coerce')
    rv['sub_reason'] = rv.sub_reason.fillna('')
    rv['decision'] = rv.decision.str.strip()
    rv['reason'] = rv.reason.str.strip()
    rv.loc[rv.decision == 'needs_EOL', 'reason'] = 'needs_EOL'
    rv.loc[(rv.decision == 'needs_EOL') & (rv.sub_reason == ''), 'sub_reason'] = 'other'  # 12 keys had none
    ok = rv.apply(lambda r: r.reason in DEC.get(r.decision, set()) and
                  (r.decision != 'needs_EOL' or r.sub_reason in SUBS), axis=1)
    print(f'review rows {len(rv)}, invalid {int((~ok).sum())}, keys without review {len(set(k.key_id) - set(rv.key_id))}')
    rv = rv[ok]
    return k[['key_id', 'product_id', 'family']].merge(rv, on='key_id')


def main():
    p = pd.read_parquet(CACHE / 'pair_decisions_rules.parquet')
    p['family'] = p.output_type + '|' + p.ref_cpc.fillna('').str[:3]
    p['decision_source'] = 'rule'
    p['rule_decision'] = p.decision + ':' + p.reason + np.where(p.sub_reason != '', ':' + p.sub_reason, '')
    rv = load_review().set_index(['product_id', 'family'])
    low = p.confidence < 0.7
    idx = pd.MultiIndex.from_frame(p.loc[low, ['product_id', 'family']])
    hit = idx.isin(rv.index)
    li = p.index[low][hit]
    r = rv.loc[idx[hit]]
    same = (p.loc[li, 'decision'].values == r.decision.values) & (p.loc[li, 'reason'].values == r.reason.values) & \
           (p.loc[li, 'sub_reason'].values == r.sub_reason.values)
    p.loc[li, 'confidence'] = np.where(same, np.maximum(p.loc[li, 'confidence'].values, r.confidence.values),
                                       r.confidence.values)
    p.loc[li, 'decision'] = r.decision.values
    p.loc[li, 'reason'] = r.reason.values
    p.loc[li, 'sub_reason'] = r.sub_reason.values
    p.loc[li, 'evidence'] = p.loc[li, 'evidence'].values + ' || LLM review: ' + r.note.fillna('').values
    p.loc[li, 'decision_source'] = np.where(same, 'llm_confirmed', 'llm_changed')
    p['confidence'] = p.confidence.round(2)
    p['eol_amount'] = np.where(p.decision == 'needs_EOL', p.amount, 0.0)
    p['eol_mass'] = np.where(p.decision == 'needs_EOL', p.mass, 0.0)
    prev = previous_eol_pairs()
    p['previous_EOL'] = [(a, b) in prev for a, b in zip(p.activity_id, p.product_id)]
    p['capital_flag'] = p.capital_flag.fillna(0).astype(int)
    cols = ['activity_id', 'activity_name', 'geography', 'ref_product_id', 'ref_product', 'ref_unit', 'output_type',
            'product_id', 'product_name', 'unit', 'amount', 'mu', 'mass', 'out_mass_prod', 'out_mass_all',
            'mass_ratio', 'mass_reliable', 'role', 'role_conf', 'decision', 'reason', 'sub_reason', 'confidence',
            'evidence', 'decision_source', 'rule_decision', 'eol_amount', 'eol_mass', 'previous_EOL', 'capital_flag',
            'has_mass_flag', 'waste_match', 'waste_match_kind']
    out = p[cols].rename(columns={'product_id': 'input_id', 'product_name': 'input_name', 'unit': 'input_unit',
                                  'amount': 'input_amount', 'mu': 'input_mu', 'mass': 'input_mass',
                                  'out_mass_prod': 'output_mass', 'role': 'input_role',
                                  'role_conf': 'input_role_conf'})
    out.to_parquet(HERE / 'flow_decisions.parquet', index=False)
    out.to_csv(HERE / 'flow_decisions.csv', index=False)
    print(len(out), 'rows ->', HERE / 'flow_decisions.parquet')
    print(out.decision_source.value_counts().to_string())
    print(out.groupby(['decision', 'reason', 'sub_reason']).size().to_string())
    print('confidence < 0.7 after review:', int((out.confidence < 0.7).sum()))


if __name__ == '__main__':
    main()
