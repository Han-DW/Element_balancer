"""Step 1b: summarise the parsed sample and the id match rates with the pickles (read-only)."""
from pathlib import Path
import re
import pandas as pd
from lxml import etree
ROOT = Path(__file__).resolve().parent.parent
C = Path(__file__).resolve().parent / 'cache'
pd.set_option('display.width', 250); pd.set_option('display.max_colwidth', 60)
df = pd.read_parquet(C / 'exchanges_sample.parquet')
base = lambda s: s.split('_')[0]

print('== system model:', df.groupby('file').system_model.first().value_counts().to_dict(),
      '| dataset_type:', df.groupby('file').dataset_type.first().value_counts().to_dict(),
      '| activityLinkId present:', df.activity_link_id.notna().sum())
print('== special types:', df.groupby('file').special_type.first().value_counts().to_dict())
print('== exchange rows', len(df), 'columns', list(df.columns))
print('\n== direction x group x sign')
df['sign'] = df.amount.apply(lambda x: 'neg' if x < 0 else ('zero' if x == 0 else 'pos'))
print(pd.crosstab([df.direction, df.group], df.sign))
print('\n== output by-product classification x sign (outputs only)')
o = df[df.direction == 'output']
print(pd.crosstab([o.group, o.byproduct_class.fillna('-')], o.sign))
print('\n== reference products per activity:', df[df.is_reference].groupby('file').size().value_counts().to_dict(),
      '| treatment (ref amount<0):', df[df.is_treatment].file.nunique())
print('\n== waste outputs (amount<0) examples'); print(df[df.is_waste_output][['activity_name', 'group', 'product_name', 'unit', 'amount', 'byproduct_class']].head(12).to_string(index=False))
print('\n== inputs with negative amount (should be none or few):', ((df.direction == 'input') & (df.amount < 0)).sum())
print('\n== input units'); print(df[df.direction == 'input'].unit.value_counts().to_string())
print('\n== mass properties present: dry', df.dry_mass.notna().mean().round(3), 'wet', df.wet_mass.notna().mean().round(3))
print('\n== CPC sections of inputs (first digit)'); print(df[df.direction == 'input'].cpc.str[:1].value_counts().to_string())
print('\n== 6 sample activities')
for f in df.file.drop_duplicates().head(6):
    d = df[df.file == f]
    print(f"\n# {d.activity_name.iloc[0]} [{d.geography.iloc[0]}] type={d.special_type.iloc[0]}")
    print(d[['direction', 'group', 'product_name', 'unit', 'amount', 'dry_mass', 'cpc', 'byproduct_class']].to_string(index=False, max_colwidth=45))

# ---- id match with pickles
A = pd.read_pickle(ROOT / 'Mass_balanced.gz.pickle', compression='gzip')
S = pd.read_pickle(ROOT / 'ecoinvent_3-10_no_cap_used.gz.pickle', compression='gzip')
m = pd.read_csv(ROOT / 'Mass_3_10.csv', header=None)
files = [f.name for f in (ROOT / 'datasets').glob('*.spold')]
f_act = {f.split('_')[0] for f in files}
f_prod = {f.split('_')[1].replace('.spold', '') for f in files}
cols = list(A['VmU'].columns); rows = [r for r in A['VmU'].index if not r.endswith('EOL')]
cb, rb = {base(c) for c in cols}, {base(r) for r in rows}
print('\n== ID MATCH (sample: parsed ids)')
sa, sp = set(df.activity_id), set(df.product_id)
print(f'sample activities in pickle VmU cols: {len(sa & cb)}/{len(sa)}  | in S.activities: {len(sa & set(S["activities"].index))}/{len(sa)}')
print(f'sample products in pickle VmU rows: {len(sp & rb)}/{len(sp)}  | in S.products: {len(sp & set(S["products"].index))}/{len(sp)} | in Mass_3_10.csv: {len(sp & set(m[0]))}/{len(sp)}')
tr = df[(df.special_type == 'ordinary transforming')]
print(f'sample transforming activities in VmU: {len(set(tr.activity_id) & cb)}/{tr.activity_id.nunique()}; markets in VmU: {len(set(df[df.special_type != "ordinary transforming"].activity_id) & cb)}/{df[df.special_type != "ordinary transforming"].activity_id.nunique()}')
print('\n== ID MATCH (all files, ids from file names <activityId>_<refProductId>.spold)')
print(f'pickle VmU columns: {len(cols)} ({sum("_" in c for c in cols)} variants), base ids {len(cb)} -> matched to a file: {len(cb & f_act)} ({len(cb & f_act)/len(cb):.1%})')
print(f'S.activities: {len(S["activities"])} -> matched: {len(set(S["activities"].index) & f_act)}')
print(f'pickle VmU product rows (non-EOL): {len(rows)} ({sum("_" in r for r in rows)} variants), base ids {len(rb)}; non-uuid: {[r for r in rb if not re.match(r"^[0-9a-f-]{36}$", r)]}')
mi = etree.parse(str(ROOT / 'MasterData' / 'IntermediateExchanges.xml'))
md_prod = {e.get('id') for e in mi.getroot()}
print(f'  ... in MasterData IntermediateExchanges: {len(rb & md_prod)}/{len(rb)} ({len(rb & md_prod)/len(rb):.1%}); as reference product of a file: {len(rb & f_prod)}')
print(f'files whose activity is in VmU: {len(f_act & cb)}/{len(f_act)}; files not in S.activities: {len(f_act - set(S["activities"].index))}')
bad = {l.strip().split('_')[0] for l in open(ROOT / 'datasets' / 'thebadones.txt') if l.strip()}
print(f'thebadones.txt: {len(bad)} activities; in VmU cols: {len(bad & cb)}; in S.activities: {len(bad & set(S["activities"].index))}')
print('S.activities activityType counts:', S['activities'].activityType.value_counts().to_dict(),
      '| VmU cols by S.activityType:', S['activities'].loc[list(cb & set(S['activities'].index)), 'activityType'].value_counts().to_dict())
