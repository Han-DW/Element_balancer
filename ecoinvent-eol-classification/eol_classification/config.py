"""Shared paths and decisions confirmed by the user (2026-11-25)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
CACHE = HERE / 'cache'
DATASETS = ROOT / 'datasets'

# Base model for v2 = Mass_balanced.gz.pickle with ALL rows ending in 'EOL' removed (all were added by the user).
BASE_PICKLE = ROOT / 'Mass_balanced.gz.pickle'
# "Previous EOL inclusion" used for the previous_EOL comparison.
PREVIOUS_EOL_PICKLE = ROOT / 'Mass_balanced_EOL_added.gz.pickle'
SUT_PICKLE = ROOT / 'ecoinvent_3-10_no_cap_used.gz.pickle'
MASS_CSV = ROOT / 'Mass_3_10.csv'

# Mass_3_10.csv has no header. Only these columns are used:
MASS_CSV_COLS = {0: 'product_id', 1: 'product_name', 2: 'capital_flag', 4: 'has_mass_flag'}
# (col 3 = bounds for 0-mass products, col 5 = heterogeneous push/pull, col 6 = comment: not used)

# thebadones.txt is ignored. NaN cells in EOL rows are filled with 0.
PSEUDO_ROWS = {'O2input', 'airoutput', 'tailing_input'}


def base_id(s: str) -> str:
    """Pickle id -> ecospold id. Variants use '_' (e.g. _from~, _to~) and '#' (e.g. #RU, #from^GLO#...)."""
    return re.split('[_#]', s)[0]


def load_mass_csv():
    import pandas as pd
    m = pd.read_csv(MASS_CSV, header=None)
    return m[list(MASS_CSV_COLS)].rename(columns=MASS_CSV_COLS).set_index('product_id')
