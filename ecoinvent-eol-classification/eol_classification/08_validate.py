"""Step 5: check the validation cases of the task on a decision table.

Usage: python 08_validate.py [cache/pair_decisions_rules.parquet | flow_decisions.parquet]
Writes cache/validation_<stem>.csv and prints agreement.
"""
import sys
from pathlib import Path

import pandas as pd

from config import CACHE, HERE

# (label, input regex, activity regex, expected: reason or 'needs_EOL:<sub>')
CASES = [
    ('engine in car', r'^(?:internal combustion engine|engine), .*passenger car', r'^passenger car production', 'component'),
    ('glider in car', r'^glider, passenger car', r'^passenger car production', 'component'),
    ('powertrain in electric car', r'^powertrain, for electric passenger car', r'^passenger car production, electric', 'component'),
    ('inverter in powertrain', r'^inverter, for electric passenger car', r'^powertrain production', 'component'),
    ('charger in powertrain', r'^charger, (?:for )?electric passenger car', r'^powertrain production', 'component'),
    ('transformer in PWB', r'^transformer', r'^printed wiring board production', 'component'),
    ('R134a in perfluoro/hexafluoroethane', r'^refrigerant R134a', r'(?:perfluoropentane|hexafluoroethane) production', 'ingredient'),
    ('corrugated box', r'^corrugated board box', r'.', 'packaging'),
    ('steel in glider', r'^steel', r'^glider production', 'ingredient'),
    ('cement in concrete', r'^cement', r'^concrete production', 'ingredient'),
    ('diesel anywhere', r'^diesel(,|$)', r'.', 'destroyed'),
    ('lubricating oil in machining', r'^lubricating oil', r'(?:turning|milling|drilling|machining|metal working)', 'destroyed'),
    ('sheet rolling', r'^sheet rolling', r'.', 'service'),
    ('blasting', r'^blasting$', r'.', 'service'),
    ('electricity', r'^electricity', r'.', 'service'),
    ('transport', r'^transport', r'.', 'service'),
    ('heavy machine in quarry/mine', r'^industrial machine, heavy', r'(?:quarry|mine|mining) operation', 'needs_EOL:capital_good'),
    ('passenger car in transport', r'^passenger car, ', r'^transport, passenger car', 'needs_EOL:capital_good'),
]


def got(d):
    return 'needs_EOL:' + d.sub_reason if d.decision == 'needs_EOL' else d.reason


def main():
    f = Path(sys.argv[1]) if len(sys.argv) > 1 else CACHE / 'pair_decisions_rules.parquet'
    p = pd.read_parquet(f).rename(columns={'input_name': 'product_name'})
    rows = []
    for label, ri, ra, exp in CASES:
        s = p[p.product_name.str.contains(ri, case=False, regex=True) &
              p.activity_name.str.contains(ra, case=False, regex=True)]
        g = s.apply(got, axis=1) if len(s) else pd.Series(dtype=str)
        ok = (g == exp)
        rows.append({'case': label, 'expected': exp, 'n_pairs': len(s), 'n_ok': int(ok.sum()),
                     'share_ok': round(ok.mean(), 3) if len(s) else None,
                     'other_outcomes': '; '.join(f'{k}:{v}' for k, v in g[~ok].value_counts().items()),
                     'examples_wrong': ' | '.join((s[~ok].product_name + ' @ ' + s[~ok].activity_name).head(3))})
    # any input with a matching used/waste output
    s = p[p.waste_match_kind == 'strong']
    ok = s.reason == 'waste_flow_present'
    rows.append({'case': "matching 'used ...' output", 'expected': 'waste_flow_present', 'n_pairs': len(s),
                 'n_ok': int(ok.sum()), 'share_ok': round(ok.mean(), 3),
                 'other_outcomes': '; '.join(f'{k}:{v}' for k, v in s[~ok].reason.value_counts().items()),
                 'examples_wrong': ' | '.join((s[~ok].product_name + ' @ ' + s[~ok].activity_name).head(3))})
    v = pd.DataFrame(rows)
    v.to_csv(CACHE / f'validation_{f.stem}.csv', index=False)
    pd.set_option('display.width', 250)
    print(v.to_string(index=False, max_colwidth=70))
    print(f'pairs agreeing: {v.n_ok.sum()}/{v.n_pairs.sum()} ({v.n_ok.sum() / v.n_pairs.sum():.1%}); '
          f'cases fully correct: {(v.share_ok == 1).sum()}/{len(v)}')


if __name__ == '__main__':
    main()
