"""Step 1c: statistics on the full parsed table (wastes, services, scope)."""
import pandas as pd
from config import CACHE, load_mass_csv
df = pd.read_parquet(CACHE / 'exchanges.parquet')
df['sign'] = df.amount.apply(lambda x: 'neg' if x < 0 else ('zero' if x == 0 else 'pos'))
acts = df.drop_duplicates('activity_id')
print('activities', len(acts), '| system model', acts.system_model.value_counts().to_dict())
print('special types', acts.special_type.value_counts().to_dict())
print('reference products per activity', df[df.is_reference].groupby('activity_id').size().value_counts().to_dict())
o = df[df.direction == 'output']
print('\noutputs: group x by-product class x sign'); print(pd.crosstab([o.group, o.byproduct_class.fillna('-')], o.sign))
tr = df[df.special_type == 'ordinary transforming']
print('\ntransforming activities', tr.activity_id.nunique(), '| treatment (ref<0)', tr[tr.is_treatment].activity_id.nunique())
ti = tr[tr.direction == 'input']
print('transforming inputs', len(ti), '| nonzero', (ti.amount != 0).sum(), '| negative', (ti.amount < 0).sum(), '| unique input products', ti.product_id.nunique())
wo = tr[(tr.direction == 'output') & (tr.group == 2)]
used = wo[wo.product_name.str.startswith('used ')]
print('\n"used ..." group-2 outputs', len(used), used.byproduct_class.value_counts().to_dict(), used.sign.value_counts().to_dict())
print('group-2 Waste outputs in transforming acts', (wo.byproduct_class == 'Waste').sum(), 'in', wo[wo.byproduct_class == 'Waste'].activity_id.nunique(), 'activities')
print('group-2 Recyclable', (wo.byproduct_class == 'Recyclable').sum())
neg2 = o[(o.group == 2) & (o.amount < 0)]
print('\nnegative group-2 outputs', len(neg2), neg2.special_type.value_counts().to_dict()); print(neg2[['activity_name','product_name','amount','byproduct_class']].head(8).to_string(index=False))
SERV_UNITS = {'kWh','MJ','metric ton*km','person*km','kg*day','m3*year','m2*year','km*year','unit*year','guest night','hour','kilometer'}
cpc2 = ti.cpc.str[:2]
ti = ti.assign(svc_unit=ti.unit.isin(SERV_UNITS), svc_cpc=cpc2.str[0].isin(list('6789')) | (cpc2 == '54'), cpc53=cpc2 == '53')
print('\ntransforming inputs by unit'); print(ti.unit.value_counts().to_string())
print('service by unit', ti.svc_unit.sum(), '| by CPC 54/6-9', ti.svc_cpc.sum(), '| either', (ti.svc_unit | ti.svc_cpc).sum(), '| CPC 53 constructions', ti.cpc53.sum())
print('mass props on kg inputs: dry', ti[ti.unit=='kg'].dry_mass.notna().mean().round(3))
m = load_mass_csv().drop(columns='product_name')
ip = ti.drop_duplicates('product_id').set_index('product_id')
j = ip.join(m, how='left')
print('\nunique input products', len(ip), '| in Mass_3_10.csv', j.capital_flag.notna().sum(), '| capital-flagged', int((j.capital_flag == 1).sum()), '| has_mass=0', int((j.has_mass_flag == 0).sum()))
print('has_mass=0 vs service rule:'); jj = ti.drop_duplicates('product_id').set_index('product_id').join(m)
print(pd.crosstab(jj.has_mass_flag, jj.svc_unit | jj.svc_cpc))
