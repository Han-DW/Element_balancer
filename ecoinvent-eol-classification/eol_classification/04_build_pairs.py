"""Step 2a: one row per (transforming activity, intermediate input) with masses and matching waste outputs.

Input : cache/exchanges.parquet (step 1), base pickle mu, Mass_3_10.csv flags
Output: cache/pairs_base.parquet, cache/activities.parquet

Masses
  mu(p)          kg per reference unit of p, from the base pickle (non-variant row of the base id;
                 first variant if only variants exist).
  input_mass     amount * mu(p). mass_reliable = (unit == 'kg').
  out_mass_prod  sum(amount * mu) over positive outputs classified 'allocatable product' or 'Recyclable'
                 (reference products + by-products).
  out_mass_all   out_mass_prod + positive 'Waste' outputs + |amount*mu| of a negative reference
                 (treated waste) -> everything physical that leaves the activity.
  mass_ratio     input_mass / out_mass_prod (production) or / out_mass_all (treatment).
"""
import re

import numpy as np
import pandas as pd

from config import BASE_PICKLE, CACHE, PSEUDO_ROWS, base_id, load_mass_csv

STOP = {'and', 'of', 'for', 'in', 'from', 'with', 'the', 'a', 'to', 'at', 'by', 'production', 'unspecified',
        'used', 'waste', 'scrap', 'average', 'mix', 'market', 'treatment', 'product', 'products'}
WASTE_WORDS = {'waste', 'scrap', 'used', 'spent'}


def load_mu():
    A = pd.read_pickle(BASE_PICKLE, compression='gzip')
    mu = A['mu'].iloc[:, 0]
    mu = mu[[i for i in mu.index if not i.endswith('EOL') and i not in PSEUDO_ROWS]]
    s = pd.Series(mu.values, index=[base_id(i) for i in mu.index])
    exact = mu[mu.index.isin(s.index.unique())]           # non-variant rows win
    return pd.concat([exact, s[~s.index.isin(exact.index)].groupby(level=0).first()])


def core_tokens(name):
    seg = name.lower().split(',')[0]
    return {t for t in re.findall(r'[a-z0-9]+', seg) if t not in STOP and len(t) > 2}


def match_waste(inp_name, inp_mass, wastes):
    """Return (waste name, waste mass, strength) of the best matching waste/used output, or None."""
    toks = core_tokens(inp_name)
    if not toks:
        return None
    best = None
    for w_name, w_mass in wastes:
        wl = w_name.lower()
        wt = set(re.findall(r'[a-z0-9]+', wl))
        if not toks <= wt:
            continue
        strong = wl.startswith('used ') or wl.startswith('waste ' + inp_name.lower().split(',')[0])
        # a material match needs an explicit waste word ('hard coal ash', 'wastewater from ...' do not count)
        if not strong and not (WASTE_WORDS & wt):
            continue
        if inp_mass and w_mass and np.isfinite(inp_mass) and np.isfinite(w_mass) and inp_mass > 0:
            cover = w_mass / inp_mass
        else:
            cover = np.nan
        cand = (w_name, w_mass, cover, 'strong' if strong else 'material')
        if best is None or (strong and best[3] != 'strong'):
            best = cand
    return best


def main():
    ex = pd.read_parquet(CACHE / 'exchanges.parquet')
    ex = ex[ex.special_type == 'ordinary transforming'].copy()
    mu = load_mu()
    flags = load_mass_csv().drop(columns='product_name')
    ex['mu'] = ex.product_id.map(mu)
    # fallback for products missing in the pickle: kg -> 1 (or wet mass property), otherwise unknown
    fb = np.where(ex.unit == 'kg', ex.wet_mass.fillna(1.0), np.nan)
    ex['mu_source'] = np.where(ex.mu.notna(), 'pickle', np.where(np.isfinite(fb), 'ecospold', 'none'))
    ex['mu'] = ex.mu.fillna(pd.Series(fb, index=ex.index))
    ex['mass'] = ex.amount * ex.mu

    out = ex[ex.direction == 'output']
    pos = out.amount > 0
    prod_cls = out.byproduct_class.isin(['allocatable product', 'Recyclable'])
    acts = ex.groupby('activity_id').agg(activity_name=('activity_name', 'first'), geography=('geography', 'first'),
                                         isic=('isic', 'first'))
    ref = out[out.is_reference].groupby('activity_id').agg(
        ref_product_id=('product_id', 'first'), ref_product=('product_name', 'first'), ref_unit=('unit', 'first'),
        ref_cpc=('cpc', 'first'), ref_amount=('amount', 'first'), n_ref=('product_id', 'size'),
        ref_mass_reliable=('unit', lambda u: bool((u == 'kg').all())))
    acts = acts.join(ref)
    acts['is_treatment'] = acts.ref_amount < 0
    acts['out_mass_prod'] = out[pos & prod_cls].groupby('activity_id').mass.sum(min_count=1)
    # Some production datasets output the product's own end of life ('used lorry' in lorry production,
    # 'used desktop computer' in computer production) and the product then has mu ~ 0 in the mass model.
    # That output carries the product mass: count it as product mass.
    cand = out[pos & ~out.is_reference & out.product_name.str.match(r'^used ')].join(
        acts[['ref_product']], on='activity_id')
    own = [core_tokens(rp) <= set(re.findall(r'[a-z0-9]+', n.lower())) and bool(core_tokens(rp))
           for n, rp in zip(cand.product_name, cand.ref_product.fillna(''))]
    own = cand[own]
    acts['ref_eol_output'] = own.groupby('activity_id').product_name.first()
    acts['ref_eol_mass'] = own.groupby('activity_id').mass.sum(min_count=1)
    has_own = acts.ref_eol_mass > 0
    acts.loc[has_own, 'out_mass_prod'] = acts.loc[has_own, 'out_mass_prod'].fillna(0) + acts.loc[has_own, 'ref_eol_mass']
    acts.loc[has_own, 'ref_mass_reliable'] = True
    acts['out_mass_waste'] = out[pos & (out.byproduct_class == 'Waste')].groupby('activity_id').mass.sum(min_count=1)
    acts['treated_mass'] = (-out[out.is_reference & (out.amount < 0)].groupby('activity_id').mass.sum(min_count=1))
    acts['out_mass_all'] = acts[['out_mass_prod', 'out_mass_waste', 'treated_mass']].sum(axis=1, min_count=1)
    acts['out_mass_unknown'] = out[pos & prod_cls & out.mass.isna()].groupby('activity_id').size()
    acts['out_mass_unknown'] = acts.out_mass_unknown.fillna(0).astype(int)
    wl = out[(out.byproduct_class.isin(['Waste', 'Recyclable']) & pos) | out.product_name.str.startswith('used ')]
    wastes = wl.groupby('activity_id').apply(lambda d: list(zip(d.product_name, d.mass)))
    acts['waste_outputs'] = wastes.map(lambda l: ' | '.join(n for n, _ in l))
    acts['ref_has_mass'] = acts.ref_product_id.map(flags.has_mass_flag)

    inp = ex[ex.direction == 'input'].drop(columns=['is_treatment', 'is_reference', 'is_waste_output', 'is_byproduct']).copy()
    inp = inp[inp.amount != 0]
    inp = inp.join(acts[['ref_product_id', 'ref_product', 'ref_unit', 'ref_cpc', 'n_ref', 'is_treatment',
                         'out_mass_prod', 'out_mass_all', 'out_mass_unknown', 'ref_mass_reliable',
                         'waste_outputs', 'ref_has_mass', 'ref_eol_output']], on='activity_id')
    inp = inp.join(flags, on='product_id')
    denom = np.where(inp.is_treatment, inp.out_mass_all, inp.out_mass_prod)
    with np.errstate(divide='ignore', invalid='ignore'):
        inp['mass_ratio'] = np.where(denom > 0, inp.mass / denom, np.nan)
    inp['mass_reliable'] = (inp.unit == 'kg') & inp.ref_mass_reliable & (inp.out_mass_unknown == 0)
    m = [match_waste(n, ms, wastes.get(a, [])) for n, ms, a in zip(inp.product_name, inp.mass, inp.activity_id)]
    inp['waste_match'] = [x[0] if x else None for x in m]
    inp['waste_match_cover'] = [x[2] if x else np.nan for x in m]
    inp['waste_match_kind'] = [x[3] if x else None for x in m]
    keep = ['activity_id', 'activity_name', 'geography', 'isic', 'ref_product_id', 'ref_product', 'ref_unit',
            'ref_cpc', 'n_ref', 'is_treatment', 'ref_has_mass', 'ref_eol_output', 'product_id', 'product_name', 'unit', 'cpc',
            'amount', 'mu', 'mu_source', 'mass', 'out_mass_prod', 'out_mass_all', 'mass_ratio', 'mass_reliable',
            'capital_flag', 'has_mass_flag', 'waste_outputs', 'waste_match', 'waste_match_cover', 'waste_match_kind']
    inp[keep].reset_index(drop=True).to_parquet(CACHE / 'pairs_base.parquet', index=False)
    acts.drop(columns=['waste_outputs']).to_parquet(CACHE / 'activities.parquet')
    print(f'{len(inp)} pairs, {inp.activity_id.nunique()} activities, {inp.product_id.nunique()} input products')
    print('mu source:', inp.mu_source.value_counts().to_dict(), '| mass_reliable:', int(inp.mass_reliable.sum()))
    print('waste match:', inp.waste_match_kind.value_counts().to_dict())
    print('mass_ratio > 1.05:', int((inp.mass_ratio > 1.05).sum()), '| ratio NaN:', int(inp.mass_ratio.isna().sum()))


if __name__ == '__main__':
    main()
