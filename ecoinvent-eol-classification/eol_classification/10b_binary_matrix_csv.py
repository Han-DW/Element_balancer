"""Step 6b: write the binary EOL matrix as CSV.

Reads EOL_matrix.npz (+ EOL_matrix_rows.txt / EOL_matrix_cols.txt) from 10_apply_to_pickle.py and writes
EOL_binary_matrix.csv: rows = product rows of the base pickle (incl. variants), columns = activity columns (incl.
variants), 1 where the product of the row needs an EOL flow in the activity of the column, 0 elsewhere.
"""
import numpy as np
import pandas as pd
import scipy.sparse as sp

from config import HERE


def main():
    M = sp.load_npz(HERE / 'EOL_matrix.npz').tocsr()
    rows = (HERE / 'EOL_matrix_rows.txt').read_text(encoding='utf-8').split('\n')
    cols = (HERE / 'EOL_matrix_cols.txt').read_text(encoding='utf-8').split('\n')
    B = pd.DataFrame((M > 0).astype(np.int8).toarray(), index=pd.Index(rows, name='product_row'), columns=cols)
    out = HERE / 'EOL_binary_matrix.csv'
    B.to_csv(out)
    print(f'{out.name}: {B.shape[0]} products x {B.shape[1]} activities, {int(B.values.sum())} ones')


if __name__ == '__main__':
    main()
