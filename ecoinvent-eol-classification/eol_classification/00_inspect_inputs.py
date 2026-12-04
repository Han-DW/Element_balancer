"""Step 0: inspect input files (read-only). Prints structure of CSVs and pickles."""
import pandas as pd, numpy as np, scipy.sparse as sp
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

def desc(name, obj, depth=0):
    pad = '  ' * depth
    if isinstance(obj, pd.DataFrame):
        sparse = any(isinstance(d, pd.SparseDtype) for d in obj.dtypes[:5])
        print(f"{pad}{name}: DataFrame {obj.shape} sparse={sparse} dtypes={obj.dtypes.value_counts().to_dict()}")
        print(f"{pad}  index[:3]={list(obj.index[:3])} name={obj.index.name}  cols[:3]={list(obj.columns[:3])}")
    elif isinstance(obj, pd.Series):
        print(f"{pad}{name}: Series {obj.shape} dtype={obj.dtype} head={obj.head(3).to_dict()}")
    elif isinstance(obj, dict):
        print(f"{pad}{name}: dict keys={list(obj.keys())}")
        for k, v in obj.items():
            desc(str(k), v, depth + 1)
    elif sp.issparse(obj):
        print(f"{pad}{name}: sparse {type(obj).__name__} {obj.shape} nnz={obj.nnz}")
    elif isinstance(obj, np.ndarray):
        print(f"{pad}{name}: ndarray {obj.shape} {obj.dtype}")
    elif isinstance(obj, (list, tuple, set)):
        print(f"{pad}{name}: {type(obj).__name__} len={len(obj)} first={list(obj)[:3]}")
    else:
        print(f"{pad}{name}: {type(obj).__name__} {str(obj)[:100]}")

if __name__ == '__main__':
    m = pd.read_csv(ROOT / 'Mass_3_10.csv', header=None)
    print('Mass_3_10.csv', m.shape); print(m.head(8).to_string())
    for c in m.columns:
        print(f"  col {c}: nunique={m[c].nunique()} nan={m[c].isna().sum()} sample_vals={m[c].dropna().unique()[:6]}")
    print(m[m[0].astype(str).str.len() != 36].head())
    e = pd.read_csv(ROOT / 'EOL_decisions.csv')
    print('\nEOL_decisions.csv', e.shape); print(e['decision'].value_counts().to_string())
    for f in ['Mass_balanced.gz.pickle', 'Mass_balanced_EOL_added.gz.pickle', 'ecoinvent_3-10_no_cap_used.gz.pickle']:
        print('\n=====', f)
        desc(f, pd.read_pickle(ROOT / f, compression='gzip'))
