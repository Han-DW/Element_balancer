"""Build Mass_balanced_EOL_v2.gz.pickle = Mass_balanced.gz.pickle without its EOL rows + the new EOL matrix.

Format learned from the existing pickles (see README, section "Pickle format"):
  dict with keys VmU, G_act, mu, mu_f (same order). VmU rows: product rows, then the EOL block, then the pseudo
  rows (O2input, airoutput, tailing_input) and the variant rows. An EOL row is named '<product row id>EOL' and holds
  +input amount (VmU of the input is negative) in the activity column, 0 elsewhere (no NaN).
  mu has one column '0', index sorted alphabetically; mu(<row>EOL) = mu(<row>) (as for the rows added in
  Mass_balanced_EOL_added.gz.pickle). G_act and mu_f are unchanged.

Usage: python build_EOL_pickle.py [--keep-old-eol-mu] [--drop-sub=material_standin_for_device,product_and_EOL_dataset]
  --drop-sub=...    : leave the inputs with these needs_EOL sub-reasons without an EOL flow (sensitivity runs)
  --keep-old-eol-mu : for EOL rows that already existed in Mass_balanced.gz.pickle, keep their old mu value
                      (31 % of them differ from the product mu there).
Writes eol_classification/Mass_balanced_EOL_v2.gz.pickle and cache/mass_balance_changed.csv. Originals untouched.
"""
import sys

import numpy as np
import pandas as pd
import scipy.sparse as sp

from config import BASE_PICKLE, CACHE, HERE, PREVIOUS_EOL_PICKLE

OUT = HERE / 'Mass_balanced_EOL_v2.gz.pickle'


def mass_balance(V, mu):
    M = V.fillna(0).mul(mu.reindex(V.index).fillna(0), axis=0)
    out, inp = M.clip(lower=0).sum(), -M.clip(upper=0).sum()
    return pd.DataFrame({'in_mass': inp, 'out_mass': out, 'out_in': out / inp.replace(0, np.nan)})


def eol_entries(V):
    E = V.loc[[i for i in V.index if i.endswith('EOL')]].fillna(0)
    return int((E.values != 0).sum())


def main():
    keep_old = '--keep-old-eol-mu' in sys.argv
    A = pd.read_pickle(BASE_PICKLE, compression='gzip')
    V0 = A['VmU']
    old_eol = [i for i in V0.index if i.endswith('EOL')]
    V = V0.drop(index=old_eol)
    rows = (HERE / 'EOL_matrix_rows.txt').read_text(encoding='utf-8').split('\n')
    cols = (HERE / 'EOL_matrix_cols.txt').read_text(encoding='utf-8').split('\n')
    assert cols == list(V.columns) and set(rows) == set(V.index), 'EOL matrix ids do not match the base pickle'
    M = sp.load_npz(HERE / 'EOL_matrix.npz').tocsr()
    drop = [x.split('=', 1)[1] for x in sys.argv if x.startswith('--drop-sub=')]
    if drop:  # e.g. --drop-sub=material_standin_for_device : leave those inputs without EOL flow
        drop = set(','.join(drop).split(','))
        pf = pd.read_parquet(CACHE / 'pickle_flow_decisions.parquet')
        pf = pf[(pf.eol_amount > 0) & pf.sub_reason.isin(drop)]
        rp, cp = {r: k for k, r in enumerate(rows)}, {c: k for k, c in enumerate(cols)}
        M = M.tolil()
        for r, c in zip(pf.row_id, pf.col_id):
            M[rp[r], cp[c]] = 0
        M = M.tocsr()
        M.eliminate_zeros()
        print(f'dropped {len(pf)} EOL entries with sub_reason in {sorted(drop)}')
    nz_rows = np.unique(M.nonzero()[0])
    pos = {r: k for k, r in enumerate(V.index)}
    eol_rows = sorted((rows[i] for i in nz_rows), key=pos.get)
    E = pd.DataFrame(M[[rows.index(r) for r in eol_rows]].toarray(), index=[r + 'EOL' for r in eol_rows],
                     columns=V.columns)
    # insert the EOL block before the pseudo rows, as in the original file
    cut = V.index.get_loc('O2input') if 'O2input' in V.index else len(V)
    V2 = pd.concat([V.iloc[:cut], E, V.iloc[cut:]])
    mu0 = A['mu']
    mu_col = mu0.columns[0]
    mu_base = mu0.drop(index=[i for i in mu0.index if i.endswith('EOL')])
    mu_eol = pd.DataFrame({mu_col: [mu_base[mu_col].get(r, 0.0) for r in eol_rows]}, index=E.index)
    if keep_old:
        old = mu0[mu_col].reindex(E.index)
        mu_eol[mu_col] = old.fillna(mu_eol[mu_col])
    mu2 = pd.concat([mu_base, mu_eol]).sort_index()
    out = {'VmU': V2, 'G_act': A['G_act'], 'mu': mu2, 'mu_f': A['mu_f']}
    out = {k: out[k] for k in A.keys()}
    pd.to_pickle(out, OUT, compression='gzip')

    # ---- report
    B = pd.read_pickle(PREVIOUS_EOL_PICKLE, compression='gzip')
    print(f'EOL rows / entries: base pickle {len(old_eol)} / {eol_entries(V0)}; '
          f'EOL_added pickle {sum(i.endswith("EOL") for i in B["VmU"].index)} / {eol_entries(B["VmU"])}; '
          f'v2 {len(E)} / {int((E.values != 0).sum())}')
    eB = B['VmU'].loc[[i for i in B['VmU'].index if i.endswith('EOL')]].fillna(0)
    eB = eB.reindex(columns=V.columns, fill_value=0)
    eN = E.reindex(eB.index.union(E.index), fill_value=0)
    eB = eB.reindex(eN.index, fill_value=0)
    changed = eN.columns[(np.abs(eN.values - eB.values) > 1e-15).any(axis=0)]
    mbB = mass_balance(B['VmU'][changed], B['mu'].iloc[:, 0])
    mb2 = mass_balance(V2[changed], mu2.iloc[:, 0])
    mb = mbB.add_suffix('_previous').join(mb2.add_suffix('_v2'))
    mb.to_csv(CACHE / 'mass_balance_changed.csv')
    print(f'activities whose EOL changed vs EOL_added pickle: {len(changed)}')
    within = lambda s: float(((s - 1).abs() <= 0.05).mean())
    print(f'out/in mass of those activities: previous median {mb.out_in_previous.median():.3f} '
          f'(share within 5 %: {within(mb.out_in_previous):.1%}); v2 median {mb.out_in_v2.median():.3f} '
          f'(share within 5 %: {within(mb.out_in_v2):.1%})')
    print('written', OUT)


if __name__ == '__main__':
    main()
