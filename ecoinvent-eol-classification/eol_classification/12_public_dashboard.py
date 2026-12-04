"""Step 8b: public, static version of the dashboard that reveals no ecoinvent data.

Builds the full dashboard data (11_dashboard.build_data), keeps only WHITELISTED fields, and writes
public/dashboard_public.html. What stays: counts, shares, confidences, labels and definitions, product names,
ISIC sectors, the capital flag (the user's own data). What goes: activity names, per-dataset input lists,
amounts, masses, mass ratios, evidence texts, geographies and every ecoinvent UUID.

After writing, the file is scanned (leak_check) and the script fails if it finds:
  - a UUID,
  - the name of an ecoinvent activity (that is not also a product name),
  - a forbidden key (amount, mass, mu, ratio, evidence, activity, geo, id),
  - an exact exchange amount of an ecoinvent dataset (amounts with >= 4 significant digits).
"""
import importlib
import json
import re

import pandas as pd

from config import CACHE, HERE

dash = importlib.import_module('11_dashboard')
OUT = HERE / 'public' / 'dashboard_public.html'

KEEP = {  # list-of-records keys -> allowed fields
    'case_groups': ['key', 'label', 'decision', 'pairs', 'products', 'activities', 'pickle_eol', 'not_flagged',
                    'flagged', 'conf', 'sectors', 'mgroups', 'top'],
    'top': ['name', 'mg', 'n', 'conf', 'flag', 'sectors'],
    'specific': ['group', 'sector', 'eol', 'n', 'share', 'emb_elsewhere', 'cg', 'top'],
    'status_cg': ['status', 'case_group', 'n'],
    'dis_top': ['name', 'removed', 'added'],
    'sector_share': ['sector', 'n', 'before', 'after'],
    'flagtab': ['name', 'role', 'mg', 'n_eol', 'n_emb', 'n_act', 'conf', 'cg_eol', 'cg_no', 'sec_eol'],
    'explorer': ['name', 'mg', 'sector', 'decision', 'case_group', 'sub', 'n', 'conf', 'flag'],
    'least_products': ['name', 'mg', 'decision', 'case_group', 'n', 'conf'],
    'validation': ['case', 'expected', 'n_pairs', 'n_ok', 'share_ok', 'other_outcomes'],
}
FORBIDDEN_KEYS = {'amount', 'mass', 'mu', 'ratio', 'evidence', 'activity', 'activity_name', 'geo', 'ex', 'id',
                  'input_id', 'activity_id', 'outputs', 'inputs', 'procs', 'least'}


def pick(rows, fields):
    return [{k: r[k] for k in fields if k in r} for r in rows]


def public_data(d):
    p = {k: d[k] for k in ('defs', 'summary', 'totals', 'sectors', 'conf_hist', 'seed')}
    p['public'] = True
    p['case_groups'] = [{**{k: g[k] for k in KEEP['case_groups'] if k != 'top'}, 'top': pick(g['top'], KEEP['top'])}
                        for g in d['case_groups']]
    p['matrix'] = [{'group': r['group'], 'n': r['n'], 'eol': r['eol'],
                    'cells': {s: {k: c[k] for k in ('n', 'eol', 'emb', 'cg', 'top')} for s, c in r['cells'].items()}}
                   for r in d['matrix']]
    for k in ('specific', 'status_cg', 'dis_top', 'sector_share', 'explorer', 'least_products', 'validation'):
        p[k] = pick(d[k], KEEP[k])
    for k in ('new_vs_flag', 'removed_vs_flag', 'always'):
        p[k] = pick(d[k], KEEP['flagtab'])
    p['procs'] = []
    p['least'] = []
    return round_floats(p)


def round_floats(o):
    """Public floats are confidences and shares: 2 decimals are enough and avoid any coincidence with amounts."""
    if isinstance(o, float):
        return round(o, 2)
    if isinstance(o, dict):
        return {k: round_floats(v) for k, v in o.items()}
    if isinstance(o, list):
        return [round_floats(v) for v in o]
    return o


def walk_keys(o, found):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in FORBIDDEN_KEYS and v not in ([], None):
                found.add(k)
            walk_keys(v, found)
    elif isinstance(o, list):
        for v in o:
            walk_keys(v, found)


def leak_check(html, data):
    problems = []
    uu = re.findall(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', html)
    if uu:
        problems.append(f'{len(uu)} UUIDs, e.g. {uu[0]}')
    acts = pd.read_parquet(CACHE / 'activities.parquet')
    prods = set(pd.read_csv(HERE / 'product_roles.csv', index_col=0)['name'].str.lower())
    names = {n for n in acts.activity_name.dropna().unique() if len(n) >= 20 and n.lower() not in prods}
    low = html.lower()
    # an activity name that only appears as part of a product name ('anode slime from electrorefining of copper,
    # anode') is not a leak: strip all product names before searching
    for pn in sorted(prods, key=len, reverse=True):
        if len(pn) >= 20:
            low = low.replace(pn, ' ')
    hit = [n for n in names if n.lower() in low]
    if hit:
        problems.append(f'{len(hit)} activity names, e.g. {hit[:3]}')
    found = set()
    walk_keys({k: v for k, v in data.items() if k != 'defs'}, found)  # the glossary may define these words
    if found:
        problems.append(f'forbidden keys {sorted(found)}')
    ex = pd.read_parquet(CACHE / 'exchanges.parquet', columns=['amount'])
    amounts = {f'{a:.6g}' for a in ex.amount.abs().unique() if a and len(f'{a:.6g}'.replace('.', '').lstrip('0')) >= 4}
    nums = set(re.findall(r'(?<![\w.])\d+\.\d+(?:e-?\d+)?', json.dumps(data)))
    clash = [x for x in nums if f'{float(x):.6g}' in amounts and len(x.replace('.', '').lstrip('0')) >= 4]
    if clash:
        problems.append(f'{len(clash)} numbers equal to ecoinvent amounts, e.g. {clash[:5]}')
    return problems


def main():
    d = public_data(dash.build_data())
    OUT.parent.mkdir(exist_ok=True)
    dash.render(d, OUT)
    html = OUT.read_text(encoding='utf-8')
    problems = leak_check(html, d)
    if problems:
        OUT.unlink()
        raise SystemExit('LEAK CHECK FAILED, file removed:\n  ' + '\n  '.join(problems))
    print('leak check passed: no UUIDs, no activity names, no forbidden fields, no ecoinvent amounts')


if __name__ == '__main__':
    main()
