"""Step 4b: group low-confidence pairs (< 0.7) by (input product, output family) and write review batches.

family = output_type | first 3 digits of the reference product CPC.
Output: cache/pair_review/keys.parquet, cache/pair_review/input_<k>.csv
"""
import numpy as np
import pandas as pd

from config import CACHE

N_PARTS = 8
CONF_MAX = 0.7


def family(p):
    return p.output_type + '|' + p.ref_cpc.fillna('').str[:3]


def main():
    p = pd.read_parquet(CACHE / 'pair_decisions_rules.parquet')
    p['family'] = family(p)
    low = p[p.confidence < CONF_MAX]
    g = low.groupby(['product_id', 'family'])
    k = g.agg(input_name=('product_name', 'first'), unit=('unit', 'first'), role=('role', 'first'),
              output_type=('output_type', 'first'), ref_cpc=('ref_cpc', 'first'), n_pairs=('activity_id', 'size'),
              median_ratio=('mass_ratio', 'median'), kg_masses=('mass_reliable', 'mean'),
              decision=('decision', lambda s: s.value_counts().index[0]),
              reason=('reason', lambda s: s.value_counts().index[0]),
              sub_reason=('sub_reason', lambda s: s.value_counts().index[0]),
              confidence=('confidence', 'mean'), capital_flag=('capital_flag', 'first'),
              evidence=('evidence', 'first'),
              example_activities=('activity_name', lambda s: ' | '.join(s.value_counts().index[:4])),
              example_ref_products=('ref_product', lambda s: ' | '.join(s.value_counts().index[:3])),
              example_waste_outputs=('waste_outputs', lambda s: next((x for x in s if isinstance(x, str)), '')))
    k = k.reset_index()
    k['key_id'] = ['K%04d' % i for i in range(len(k))]
    k['median_ratio'] = k.median_ratio.round(4)
    k['confidence'] = k.confidence.round(2)
    k['kg_masses'] = k.kg_masses.round(2)
    k['example_waste_outputs'] = k.example_waste_outputs.str[:200]
    out = CACHE / 'pair_review'
    out.mkdir(exist_ok=True)
    k.to_parquet(out / 'keys.parquet', index=False)
    cols = ['key_id', 'input_name', 'unit', 'role', 'capital_flag', 'output_type', 'ref_cpc', 'example_ref_products',
            'example_activities', 'n_pairs', 'median_ratio', 'kg_masses', 'example_waste_outputs', 'decision',
            'reason', 'sub_reason', 'confidence', 'evidence']
    k = k.sort_values(['input_name', 'family'])
    for i, part in enumerate(np.array_split(k[cols], N_PARTS)):
        part.to_csv(out / f'input_{i}.csv', index=False)
    print(len(low), 'low-confidence pairs ->', len(k), 'keys ->', N_PARTS, 'parts')


if __name__ == '__main__':
    main()
