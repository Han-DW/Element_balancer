"""Step 3c: merge the rule draft and the LLM role review into product_roles.csv.

Final role = LLM role. Confidence:
  agree with rule   -> min(0.95, max(llm_conf, rule_conf) + 0.05)
  disagree          -> llm_conf * 0.9
Optional manual overrides: cache/role_overrides.csv (product_id, role, confidence, reasoning).
"""
import glob

import pandas as pd

from config import CACHE, HERE

ROLES = {'material', 'component', 'packaging', 'fuel', 'process_chemical', 'capital_good', 'tool', 'consumable',
         'service'}


def main():
    d = pd.read_csv(CACHE / 'product_roles_draft.csv').set_index('product_id')
    parts = sorted(glob.glob(str(CACHE / 'role_review' / 'output_*.csv')))
    llm = pd.concat([pd.read_csv(p) for p in parts]).drop_duplicates('product_id').set_index('product_id')
    llm['role'] = llm.role.str.strip().str.lower()
    bad = llm[~llm.role.isin(ROLES)]
    if len(bad):
        print('invalid roles:', bad.role.value_counts().to_dict())
    llm = llm[llm.role.isin(ROLES)]
    d = d.join(llm.rename(columns={'role': 'llm_role', 'confidence': 'llm_conf', 'reasoning': 'llm_reasoning'}))
    has = d.llm_role.notna()
    d['role'] = d.llm_role.where(has, d.rule_role)
    agree = d.llm_role == d.rule_role
    d['confidence'] = d.rule_conf
    d.loc[has & agree, 'confidence'] = (d[['llm_conf', 'rule_conf']].max(axis=1) + 0.05).clip(upper=0.95)
    d.loc[has & ~agree, 'confidence'] = d.llm_conf * 0.9
    d['source'] = 'rule_only'
    d.loc[has & agree, 'source'] = 'llm_agrees_rule'
    d.loc[has & ~agree, 'source'] = 'llm_overrides_rule'
    d['reasoning'] = d.llm_reasoning.fillna('') + ' [rule: ' + d.rule_role + ' - ' + d.rule_evidence + ']'
    # products that are only ever the (negative) reference of a treatment activity and never an input are
    # treated wastes: give them the output type 'waste' (reviewers split them between material and service)
    acts = pd.read_parquet(CACHE / 'activities.parquet')
    treated = set(acts[acts.is_treatment].ref_product_id)
    w = d.index.isin(treated) & (d.n_using_activities == 0)
    d.loc[w, 'role'] = 'waste'
    d.loc[w, 'confidence'] = 0.95
    d.loc[w, 'source'] = 'treated_waste'
    d.loc[w, 'reasoning'] = 'reference product of a treatment activity only (treated waste), never used as input'
    ov = CACHE / 'role_overrides.csv'
    if ov.exists():
        o = pd.read_csv(ov).set_index('product_id')
        d.loc[o.index, ['role', 'confidence', 'reasoning']] = o[['role', 'confidence', 'reasoning']].values
        d.loc[o.index, 'source'] = 'manual_override'
    d['confidence'] = d.confidence.round(2)
    cols = ['name', 'unit', 'cpc', 'capital_flag', 'has_mass_flag', 'role', 'confidence', 'source', 'reasoning',
            'rule_role', 'llm_role', 'producing_activity', 'n_using_activities']
    d[cols].to_csv(HERE / 'product_roles.csv')
    print(f'{len(d)} products, LLM-reviewed {int(has.sum())}')
    print(d.source.value_counts().to_string())
    print(d.role.value_counts().to_string())
    print(pd.crosstab(d.rule_role, d.role))


if __name__ == '__main__':
    main()
