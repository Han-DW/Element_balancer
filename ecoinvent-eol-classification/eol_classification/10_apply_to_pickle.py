"""Step 6: apply the flow decisions to the pickle ids (all '_' / '#' variants) and build the EOL matrix.

For every input entry of the base VmU (value < 0, rows without 'EOL', pseudo rows excluded):
  1. decision of (base activity, base product) from flow_decisions            -> match = 'exact'
  2. the product is the treated waste (reference) of a treatment activity     -> no_EOL / destroyed
     or a waste input not in the ecospold inputs (clinker co-processing)      -> no_EOL / destroyed
  3. otherwise: majority decision of that product over all activities        -> match = 'product_fallback'
     (confidence x 0.7), or role default if the product never appears        -> match = 'role_default'
EOL amount = -VmU (the input amount, mirrored as in the previous approach).

Outputs (eol_classification/):
  EOL_matrix.parquet               rows = product row ids with >= 1 EOL entry, columns = all pickle activities
  EOL_matrix_confidence.parquet    same shape: decision confidence for every input cell (NaN where no input)
  EOL_matrix.npz + EOL_matrix_rows.txt + EOL_matrix_cols.txt   full shape (all non-EOL rows x all columns), sparse
  cache/pickle_flow_decisions.parquet   one row per pickle input entry with its decision
"""
import re

import numpy as np
import pandas as pd
import scipy.sparse as sp

from config import BASE_PICKLE, CACHE, HERE, PSEUDO_ROWS, base_id

WASTE_LIKE = re.compile(r'(ash|slag|sludge|dust|residue|wastewater|contaminated)', re.I)
ROLE_DEFAULT = {'capital_good': ('needs_EOL', 'needs_EOL', 'capital_good'),
                'tool': ('needs_EOL', 'needs_EOL', 'tool_or_wear_part'),
                'consumable': ('needs_EOL', 'needs_EOL', 'used_and_discarded')}


def main():
    D = pd.read_pickle(BASE_PICKLE, compression='gzip')
    V = D['VmU']
    rows = [r for r in V.index if not r.endswith('EOL')]
    V = V.loc[rows]
    f = pd.read_parquet(HERE / 'flow_decisions.parquet')
    roles = pd.read_csv(HERE / 'product_roles.csv', index_col=0)
    acts = pd.read_parquet(CACHE / 'activities.parquet')
    treated = acts[acts.is_treatment].ref_product_id.to_dict()

    ex1 = f.drop_duplicates(['activity_id', 'input_id'])
    exact = dict(zip(zip(ex1.activity_id, ex1.input_id),
                     zip(ex1.decision, ex1.reason, ex1.sub_reason, ex1.confidence)))
    g = f.groupby('input_id')
    maj = g.apply(lambda d: d.groupby(['decision', 'reason', 'sub_reason']).size().idxmax())
    majconf = g.confidence.mean().to_dict()
    maj = maj.to_dict()
    role_of = roles.role.to_dict()
    names = roles.name.to_dict()

    vals = V.values
    ri, ci = np.nonzero(vals < 0)
    recs = []
    for i, j in zip(ri, ci):
        r, c = rows[i], V.columns[j]
        if r in PSEUDO_ROWS:
            continue
        a, b = base_id(c), base_id(r)
        amt = -vals[i, j]
        key = (a, b)
        if key in exact:
            recs.append((r, c, a, b, amt, *exact[key], 'exact'))
        elif treated.get(a) == b:
            recs.append((r, c, a, b, amt, 'no_EOL', 'destroyed', '', 0.9, 'treated_waste'))
        elif role_of.get(b) == 'waste' or names.get(b, '').startswith(('waste ', 'used ', 'spent ', 'scrap '))                 or WASTE_LIKE.search(names.get(b, '')):
            # waste treated by this activity (e.g. alternative fuels / raw materials co-processed in clinker kilns)
            recs.append((r, c, a, b, amt, 'no_EOL', 'destroyed', '', 0.8, 'waste_input'))
        elif b in maj:
            d, rs, s = maj[b]
            recs.append((r, c, a, b, amt, d, rs, s, round(0.7 * majconf[b], 2), 'product_fallback'))
        else:
            role = role_of.get(b, 'material')
            d, rs, s = ROLE_DEFAULT.get(role, ('no_EOL', 'service' if role == 'service' else 'destroyed', ''))
            recs.append((r, c, a, b, amt, d, rs, s, 0.4, 'role_default'))
    pf = pd.DataFrame(recs, columns=['row_id', 'col_id', 'activity_id', 'input_id', 'input_amount', 'decision',
                                     'reason', 'sub_reason', 'confidence', 'match'])
    # reviewer case group (see 09c_tags_and_groups.py): exact pairs take theirs, the rest follow the same logic
    cg_exact = dict(zip(zip(ex1.activity_id, ex1.input_id), ex1.case_group))
    cg_major = f.groupby('input_id').case_group.agg(lambda s: s.value_counts().index[0]).to_dict()
    other_cg = {('needs_EOL', 'capital_good'): 'N1', ('needs_EOL', 'tool_or_wear_part'): 'N5',
                ('needs_EOL', 'used_and_discarded'): 'N4'}
    pf['case_group'] = [cg_exact.get((a, b)) if m == 'exact' else
                        cg_major.get(b) if m == 'product_fallback' else
                        other_cg.get((d, s), 'X4' if rs == 'service' else 'X3')
                        for a, b, m, d, rs, s in zip(pf.activity_id, pf.input_id, pf.match, pf.decision, pf.reason,
                                                     pf.sub_reason)]
    pf['eol_amount'] = np.where(pf.decision == 'needs_EOL', pf.input_amount, 0.0)
    mu = D['mu'].iloc[:, 0]
    pf['eol_mass'] = pf.eol_amount * pf.row_id.map(mu).fillna(0)
    pf.to_parquet(CACHE / 'pickle_flow_decisions.parquet', index=False)

    # sparse full-shape matrices
    rpos = {r: k for k, r in enumerate(rows)}
    cpos = {c: k for k, c in enumerate(V.columns)}
    e = pf[pf.eol_amount > 0]
    M = sp.csr_matrix((e.eol_amount, (e.row_id.map(rpos), e.col_id.map(cpos))), shape=(len(rows), V.shape[1]))
    sp.save_npz(HERE / 'EOL_matrix.npz', M)
    Cf = sp.csr_matrix((pf.confidence, (pf.row_id.map(rpos), pf.col_id.map(cpos))), shape=(len(rows), V.shape[1]))
    sp.save_npz(HERE / 'EOL_matrix_confidence.npz', Cf)
    (HERE / 'EOL_matrix_rows.txt').write_text('\n'.join(rows), encoding='utf-8')
    (HERE / 'EOL_matrix_cols.txt').write_text('\n'.join(V.columns), encoding='utf-8')
    # dense parquet for the rows that have at least one EOL entry
    er = sorted(set(e.row_id), key=rpos.get)
    sub = pd.DataFrame(M[[rpos[r] for r in er]].toarray(), index=er, columns=V.columns)
    sub.index.name = 'product_row'
    sub.to_parquet(HERE / 'EOL_matrix.parquet')
    conf = pd.DataFrame(np.nan, index=er, columns=V.columns)
    pc = pf[pf.row_id.isin(set(er))]
    epos = {r: k for k, r in enumerate(er)}
    conf.values[pc.row_id.map(epos).values, pc.col_id.map(cpos).values] = pc.confidence.values
    conf.index.name = 'product_row'
    conf.to_parquet(HERE / 'EOL_matrix_confidence.parquet')

    print(f'pickle input entries: {len(pf)} | match: {pf.match.value_counts().to_dict()}')
    print(f'EOL entries: {len(e)} in {e.row_id.nunique()} product rows x {e.col_id.nunique()} activity columns')
    print('decisions:', pf.groupby('decision').size().to_dict())
    un = pf[pf.match.isin(['product_fallback', 'role_default'])]
    print('not matched exactly: activities', un.activity_id.nunique(), '| products', un.input_id.nunique())
    print('cols with no ecospold decision at all:',
          len(set(V.columns) - set(pf[pf.match == 'exact'].col_id)))


if __name__ == '__main__':
    main()
