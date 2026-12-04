import pandas
import openpyxl
import numpy as np
import unicodecsv as csv
import Element_balancer_water_CO2_added_2_2 as ereb 
#import Element_balancer_disaggr as ereb
# Update 11_10

with open('ecoinvent_3-10_no_cap_used.gz.pickle', 'rb') as f:
    sut = pandas.read_pickle(f, compression='gzip')

with open('Mass_balanced_EOL_v2.gz.pickle', 'rb') as f:
    MB = pandas.read_pickle(f, compression='gzip')
# SUT with disaggregated heterogen products

el_flows = pandas.read_excel('elementary_flows.xlsx', 'Sheet1')
CAS_comp = pandas.read_excel('Data Mining ecoinvent.xlsx', 'compositionWithCAS').set_index('id')
name_comp = pandas.read_excel('Data Mining ecoinvent.xlsx', 'compositionWithName').set_index('id')
# .rename(columns={1 : 0})
noCAS_comp = pandas.read_excel('Data Mining ecoinvent.xlsx', 'NoInfoProduct_CAS').ffill().set_index('NAME')
noname_comp = pandas.read_excel('Data Mining ecoinvent.xlsx', 'NoInfoProduct_Name').set_index('id')
molc_comp = pandas.read_excel('Data Mining ecoinvent.xlsx', 'CompositionOfMolecule').set_index('Unnamed: 0')
mol_comp = pandas.read_excel('Data Mining ecoinvent.xlsx', 'CompositionMoleculeWithoutCirpy').set_index('Unnamed: 0')
el = pandas.read_excel('Data Mining ecoinvent.xlsx', 'elements').set_index('Atomic Number')
comm_comp = pandas.read_excel('Data Mining ecoinvent.xlsx', 'comments').set_index('MOY')
noprodi_comp = pandas.read_excel('Data Mining ecoinvent.xlsx', 'NoInfoProduct').set_index('Unnamed: 0')
descr_comp = pandas.read_excel('Data Mining ecoinvent.xlsx', 'Descriptif').set_index('compositionWithCAS')
# Element composition of elementary flows

# Oxygen supply for all combustion activities
#fuels = sut['products'][sut['products'].loc[:,'cpc'].str.startswith(('11', '12', '17200', '31', '32', '33', '34210', '34510', '35491')).fillna(False)].index
#carbon_ef = sut['STR'].loc[sut['STR'].loc[:,'name'].str.contains('Carbon dioxide'),'name'].index
#carbon_acts = MB['G_act'].loc[carbon_ef,:].where(MB['G_act'].loc[carbon_ef,:]!=0).dropna(how='all', axis=0).dropna(how='all', axis=1).columns
#to_del = []
#for fuel in fuels:
#    if fuel in MB['VmU'].index:
#        continue
#    else:
#        to_del.append(fuel)
#fuels = fuels.drop(to_del)
#fuels_acts = MB['VmU'].loc[fuels,:][MB['VmU'].loc[fuels,:].lt(0)].dropna(how='all', axis=1).columns
#combustion_acts = list(set(carbon_acts)&set(fuels_acts))
#MB['VmU'].loc['O2input',combustion_acts] = -MB['G_act'].loc[carbon_ef,combustion_acts].sum()*32/44

# Oxygen in/output for all activities interacting with NOX, SOX, COX
CO2 = sut['STR'][sut['STR'].loc[:,'name'].str.contains('Carbon dioxide')].index
CO = sut['STR'][sut['STR'].loc[:,'name'].str.contains('Carbon monoxide')].index
# Sulfur oxides
SO2 = sut['STR'][sut['STR'].loc[:,'name'].str.startswith('Sulfur')&sut['STR'].loc[:,'name'].str.contains('dioxide')].index
SO3 = sut['STR'][sut['STR'].loc[:,'name'].str.startswith('Sulfur')&sut['STR'].loc[:,'name'].str.contains('trioxide')].index
SOX = sut['STR'][sut['STR'].loc[:,'name'].str.startswith('Sulfur')&sut['STR'].loc[:,'name'].str.contains('oxides')].index
# Nitrogen oxides
N2O = sut['STR'][sut['STR'].loc[:,'name'].str.contains('nitrogen')&sut['STR'].loc[:,'name'].str.contains('monoxide')].index
N2O4 = sut['STR'][sut['STR'].loc[:,'name'].str.contains('nitrogen')&sut['STR'].loc[:,'name'].str.contains('tetroxide')].index
NO2 = sut['STR'][sut['STR'].loc[:,'name'].str.contains('Nitrogen')&sut['STR'].loc[:,'name'].str.contains('dioxide')].index
NOX = sut['STR'][sut['STR'].loc[:,'name'].str.contains('Nitrogen')&sut['STR'].loc[:,'name'].str.contains('oxides')].index
MB['VmU'].loc['O2input',:] += -MB['G_act'].loc[CO2,:].sum()*32/44 - MB['G_act'].loc[CO,:].sum()*16/28-MB['G_act'].loc[SO2,:].sum()*32/64-MB['G_act'].loc[SO3,:].sum()*48/80-MB['G_act'].loc[SOX,:].sum()*(32/64+48/80)/2-MB['G_act'].loc[N2O,:].sum()*16/44-MB['G_act'].loc[N2O4,:].sum()*64/92-MB['G_act'].loc[NO2,:].sum()*32/46-MB['G_act'].loc[NOX,:].sum()*(32/46+16/30)/2

# Initializing composition data
guess_excel = pandas.Series(dtype = np.dtype(np.int32))
import csv
with open(r'Mass_3_10_validated.csv') as csv_file:
    reader = csv.reader(csv_file,dialect='excel')
    for row in reader:
        guess_excel[row[0]] = float(row[4])

# ï»¿ in key so add manually
guess_excel['4c2b1cc3-84e5-4e35-b74e-8815eadbc674'] = float(1)

comp = pandas.DataFrame(index=el.index, columns=sut['STR'].index)
for prod in sut['STR'].index:
    if prod in CAS_comp.index:
        comp.loc[:, prod] = CAS_comp.loc[prod, :].transpose()
    elif prod in name_comp.index:
        comp.loc[:, prod] = name_comp.loc[prod, :].transpose()
    elif sut['STR'].loc[prod, 'name'] in noCAS_comp.index:
        name = sut['STR'].loc[prod, 'name']
        for j in noCAS_comp.loc[noCAS_comp.index == name]['Element']:
            comp.loc[el.loc[el['Symbol'] == j].index[0], prod] = (noCAS_comp.loc[noCAS_comp.index == name].where(
                noCAS_comp.loc[noCAS_comp.index == name].loc[:, 'Element'] == j).dropna(how='all')[
                                                                      'Weight of each element'] /
                                                                  noCAS_comp.loc[noCAS_comp.index == name].where(
                                                                      noCAS_comp.loc[noCAS_comp.index == name].loc[:,
                                                                      'Element'] == j).dropna(how='all')[
                                                                      'Molecular weight'])[0]
    elif prod in noname_comp.index:
        for j in range(15):
            if j == 0:
                if str(noname_comp.loc[prod, 'Element']) == 'nan':
                    break
                else:
                    if (el['Symbol'] == noname_comp.loc[prod, 'Element']).sum() == False:
                        comp.loc[noname_comp.loc[prod, 'Element'], prod] = noname_comp.loc[prod, 'Fraction']
                    else:
                        comp.loc[el.loc[el['Symbol'] == noname_comp.loc[prod, 'Element']].index[0], prod] = \
                        noname_comp.loc[prod, 'Fraction']
            elif str(noname_comp.loc[prod, 'Element.' + str(j)]) == 'nan':
                break
            else:
                if (el['Symbol'] == noname_comp.loc[prod, 'Element']).sum() == False:
                    comp.loc[noname_comp.loc[prod, 'Element'], prod] = noname_comp.loc[prod, 'Fraction.' + str(j)]
                else:
                    comp.loc[el.loc[el['Symbol'] == noname_comp.loc[prod, 'Element.' + str(j)]].index[0], prod] = \
                    noname_comp.loc[prod, 'Fraction.' + str(j)]

names = sut['STR'].loc[comp.columns, 'name'].values
vals = comp.values
sums = vals.sum(0)

for n in np.unique(names):
    idx = np.where(names == n)[0]
    if len(idx) < 2: continue
    ref = idx[sums[idx] != 0]
    if len(ref) == 0: continue
    vals[:, idx[sums[idx] == 0]] = vals[:, ref[0], None]

comp.values[:] = vals
som = comp.sum()
for i in comp.columns:
    for j in comp.columns:
        if sut['STR'].loc[i, 'name'] == sut['STR'].loc[j, 'name'] and som[i] == 0 and som[j] != 0:
            comp.loc[:, i] = comp.loc[:, j]
            break
# Copy the composition to flows with the same name

comp = comp.fillna(0)
MB['mu_f'].loc[sut['STR'][sut['STR'].loc[:,'unit']=='Sm3'].index,'0'] = 1
comp = comp.mul(MB['mu_f'].loc[:,'0'], axis=1)  # Making sure comp is scaled to ef mass

comp_prod = pandas.read_csv('final_composition_per_reference_unit.csv', index_col=[0])
comp_prod = comp_prod.loc[:92,:]
# Set guesses to 0 for products with 0 mass
for i in MB['VmU'].index:
    if (i == 'O2input'):
        comp_prod.loc[:,i] = 0
        comp_prod.loc[8,i] = 1
    elif (i=='tailing_input'):
        continue
    elif (i == 'airoutput'):
        comp_prod.loc[:,i] = 0
        comp_prod.loc[7,i] = 0.78
        comp_prod.loc[8,i] = 0.21
        comp_prod.loc[18,i] = 0.01
    elif '_' in i:
        if not guess_excel[i.split('_')[0]]:
            comp_prod.loc[:,i] = 0
    elif 'EOL' in i:
        if not guess_excel.index.str.startswith(i.split('EOL')[0]).any():
            comp_prod.loc[:,i] = 0
    elif not guess_excel[i]:
        comp_prod.loc[:,i] = 0
# Make sure guesses for products with '_' or 'EOL' are also initiated
for i in MB['VmU'].index:
    if i in comp_prod.columns:
        continue
    elif '_' in i and i != 'tailing_input':
        if i.split('_')[0] in comp_prod.T.index:
            comp_prod.loc[:, i] = comp_prod.loc[:, i.split('_')[0]]
    elif 'EOL' in i:
        if i.split('EOL')[0] in comp_prod.columns:
            comp_prod.loc[:, i] = comp_prod.loc[:, i.split('EOL')[0]]
        elif comp_prod.columns.str.startswith(i.split('EOL')[0]).any():
            comp_prod.loc[:,i] = comp_prod.loc[:,comp_prod.columns.str.startswith(i.split('EOL')[0])].mean(axis=1)
        else:
            comp_prod.loc[:,i] = 0

to_del = []
for prod in comp_prod.columns:
    if not prod in MB['VmU'].index:
        to_del.append(prod)

comp_prod = comp_prod.drop(to_del, axis=1)

comp_prod = comp_prod.reindex(range(1, 93), fill_value=0)

#===================== NEW: mass per unit of non-kg products from their bill of materials (BOM) =====================
import numpy as np
import pandas

APPLY = True
GUESS_FILE = 'final_composition_per_reference_unit.csv'
BOM_PASSES = 6
MIN_KNOWN = 0.7          # >= 70 % of the input mass must come from products with a known mass
MIN_CHANGE = 2.0         # BOM replaces the reference only when they differ by more than this factor
SPECIAL = ['O2input', 'airoutput', 'tailing_input']
NOT_MATERIAL = ('electricity|heat|steam|diesel|petrol|gasoline|natural gas|fuel|coal|lignite|coke|kerosene|propane|'
                'butane|biogas|biomethane|hydrogen|lubricating oil|water|waste|oxygen|nitrogen, liquid|compressed air|'
                'refrigerant|transport|maintenance|operation|service|treatment')
# A product counts as an assembled good (its BOM may replace the reference) when it is counted per unit / m / m2 / km
# and is not biological or a service, or when it is counted per m3 and made by a "construction" activity (buildings).
# Decided on the unit and the PRODUCER, not on words like "air" or "water" in the product name.
DISCRETE_UNITS = ('unit', 'm', 'm2', 'km')
BIOLOGICAL = (r'seedling|for planting|\btree\b|animal|\blog\b|cutting|\bseed\b|sapling|piglet|calf|chick|\begg\b|fish|'
              r'orchard|rhizome')          # NOT "plant": power plants, digestion plants etc. are assembled goods
# m3 products that are not gases: when their reference density is implausible (< DENSITY_MIN kg/m3) and the BOM gives
# a plausible density, the BOM is used even if the producer is not called "construction" (fibreboard, MDF, silos)
DENSITY_MIN, DENSITY_MAX = 50.0, 1.0e4
GAS_LIKE = r'gas|\bair\b|steam|vapour|vapor|biogas|methane|hydrogen|oxygen|nitrogen|carbon dioxide'
NOT_A_GOOD = r'^maintenance|^operation|^treatment|^excavation|^irrigation|^transport|^processing|^sputtering|^establishing'
MANUAL_MASS = {                       # kg per unit, checked by hand; overrides everything
    '6eabd178-3f87-5399-a0e9-1875d44bfe28': 470.0,    # glued laminated timber, PUR-glue (m3)
    'd16a46cf-4cbd-592c-8b46-f91333d63b5d': 470.0,    # glued laminated timber, average glue mix (m3)
    'eedc0baf-8370-4ad6-91c8-9f22aeddb0e9': 1000.0,   # condensate from light oil boiler (m3 of water)
    'f0994392-5748-4bf9-87e3-da2d5e356817': 1250.0,   # particleboard, cement bonded (m3): estimate 13,425 kg/m3
    '0e4b14c0-1ca8-4b85-81d9-0fe263803719': 2000.0,   # low level radioactive waste (m3, conditioned): estimate 19,500
    'da0a552f-5a2e-4a1c-b3ed-dd52439b3d84': 2000.0,   # low level radioactive waste for final repository (m3): 19,859
}
def bom_base(p):
    return p.split('_')[0].split('EOL')[0]
def bom_info(p, col, default=''):
    b = bom_base(p)
    return str(sut['products'].loc[b, col]) if b in sut['products'].index else default
V_ = MB['VmU'].loc[~MB['VmU'].index.str.startswith('mf')]
mu_s = MB['mu'].loc[:, '0'].astype(float).reindex(V_.index).fillna(0)
names = pandas.Series({p: bom_info(p, 'productName', p) for p in V_.index})
units = pandas.Series({p: bom_info(p, 'unitName', 'kg') for p in V_.index})
act_name = {a: (str(sut['activities'].loc[a, 'activityName']) if a in sut['activities'].index else a) for a in V_.columns}
is_water = (units == 'm3') & names.str.contains('water', case=False) & ~names.str.contains('storage|works|treatment')
material = ~names.str.contains(NOT_MATERIAL, case=False, regex=True) & (mu_s > 0) & ~V_.index.isin(SPECIAL) & ~is_water
nonkg = [p for p in V_.index if mu_s[p] > 0 and mu_s[p] != 1 and not p.endswith('EOL') and p not in SPECIAL
         and not is_water[p]]
# reference mass = sum of the composition estimate per reference unit (by base id), else the mass file
gf = pandas.read_csv(GUESS_FILE, index_col=0)
gf = gf.loc[[i for i in gf.index if str(i).isdigit() and int(i) <= 92]].apply(pandas.to_numeric, errors='coerce').fillna(0)
guess_sum = gf.sum()
guess_sum.index = [bom_base(str(c)) for c in guess_sum.index]
guess_sum = guess_sum.groupby(level=0).first()
ref = pandas.Series({p: (guess_sum.get(bom_base(p), 0) if guess_sum.get(bom_base(p), 0) > 0 else mu_s[p])
                     for p in V_.index})
ref[mu_s == 1] = 1.0
ref_src = pandas.Series({p: ('estimate' if guess_sum.get(bom_base(p), 0) > 0 else 'mass file') for p in nonkg})

# producing activity (largest positive output, markets excluded) and its material inputs, once
prod_of = {}
for p in nonkg:
    row = V_.loc[p]
    acts = [a for a in row.index[row > 0] if not act_name[a].startswith('market')]
    if acts:
        a = max(acts, key=lambda x: row[x])
        col = V_[a]
        inp = col[(col < 0) & material.to_numpy()].drop(p, errors='ignore')
        prod_of[p] = (a, row[a], -inp)
producer_name = pandas.Series({p: act_name.get(prod_of[p][0], '') if p in prod_of else '' for p in nonkg}, dtype=object)
nm = names[nonkg]
assembled = (~nm.str.contains(NOT_A_GOOD, case=False, regex=True)
             & ((units[nonkg].isin(DISCRETE_UNITS) & ~nm.str.contains(BIOLOGICAL, case=False, regex=True))
                | ((units[nonkg] == 'm3') & producer_name.str.contains('construction', case=False))))
solid_m3 = (units[nonkg] == 'm3') & ~nm.str.contains(GAS_LIKE, case=False, regex=True)

est = ref.copy()
for p, m in MANUAL_MASS.items():
    if p in est.index:
        est[p] = m
known_mass = pandas.Series((mu_s == 1) | est.index.isin(list(MANUAL_MASS)), index=V_.index)
bom = pandas.Series(np.nan, index=V_.index)
accepted = pandas.Series(False, index=V_.index)
for bom_pass in range(BOM_PASSES):
    n_new = 0
    for p, (a, out_amt, inp) in prod_of.items():
        if known_mass[p]:
            continue
        if inp.empty:                        # no material inputs (logs, crops, extracted raw materials):
            known_mass[p] = True             # the reference mass is all there is, pass it on as is
            n_new += 1
            continue
        m_in = inp * est.reindex(inp.index).fillna(0)
        m = m_in.sum() / out_amt
        if m <= 0:
            continue
        if m_in[known_mass.reindex(inp.index).fillna(False).to_numpy()].sum() / out_amt / m < MIN_KNOWN:
            continue
        bom[p] = m
        f = m / ref[p]
        bad_density = solid_m3[p] and ref[p] < DENSITY_MIN and DENSITY_MIN <= m <= DENSITY_MAX
        if (assembled[p] and (f > MIN_CHANGE or f < 1 / MIN_CHANGE)) or bad_density:
            est[p] = m
            accepted[p] = True
        known_mass[p] = True                 # either the BOM mass or the (confirmed) reference is passed on
        n_new += 1
    if n_new == 0:
        break
tab = pandas.DataFrame({'name': nm, 'unit': units[nonkg], 'mu_file': mu_s[nonkg], 'reference': ref[nonkg],
                        'reference_from': ref_src, 'bom_mass': bom[nonkg], 'new_mass': est[nonkg],
                        'assembled': assembled, 'producer': producer_name})
tab['factor'] = tab['bom_mass'] / tab['reference']
tab['rule'] = np.select(
    [tab.index.isin(list(MANUAL_MASS)), accepted[nonkg] & (tab['factor'] > 1), accepted[nonkg],
    tab['bom_mass'].notna() & ~tab['assembled'] & ((tab['factor'] > MIN_CHANGE) | (tab['factor'] < 1 / MIN_CHANGE))],
    ['manual', 'BOM higher (applied)', 'BOM lower (applied)', 'BOM differs, not an assembled good: kept reference'],
    'within factor 2 or no BOM: kept reference')
# '_' variants without their own BOM (regional copies, e.g. hard coal power plant_IE at 4e10 kg) get the mass of
# their product family when they differ from it by more than MIN_CHANGE
n_var = 0
for b, g in tab.groupby(tab.index.map(bom_base)):
    solid = g[g['bom_mass'].notna() | g.index.isin(list(MANUAL_MASS))]
    if solid.empty or len(g) == 1:
        continue
    fam_mass = solid.loc[b, 'new_mass'] if b in solid.index else solid['new_mass'].median()
    for q in g.index[g['bom_mass'].isna() & ~g.index.isin(list(MANUAL_MASS))]:
        f = tab.at[q, 'new_mass'] / fam_mass
        if f > MIN_CHANGE or f < 1 / MIN_CHANGE:
            tab.at[q, 'new_mass'] = fam_mass
            tab.at[q, 'rule'] = 'variant aligned to its product family'
            n_var += 1
tab.to_csv('bom_mass.csv')
if APPLY:
    target = tab['new_mass']
    n_mu = n_cols = 0
    for q in V_.index:
        p = q[:-3] if q.endswith('EOL') else q            # EOL rows follow their product
        if p not in target.index:
            continue
        m = float(target[p])
        if m <= 0:
            continue
        if abs(MB['mu'].loc[q, '0'] - m) > 1e-9 * m:
            MB['mu'].loc[q, '0'] = m
            n_mu += 1
        if q in comp_prod.columns:
            s = comp_prod[q].sum()
            if s > 0 and abs(s - m) > 0.01 * m:
                comp_prod[q] = comp_prod[q] * (m / s)     # keep the fractions, set the total
                n_cols += 1
print(f'APPLY: mu changed for {n_mu} products, initial guess rescaled for {n_cols} columns (incl. variants/EOL)')
# ======================================================================================================================


tol = [1]
div = [1000000] #10e10
pen = 18
# Loop through penalty functions until the solver (hopefully) succeeds
MB['VmU'] = MB['VmU'].loc[~MB['VmU'].index.str.startswith('mf'),:]
MB['mu'] = MB['mu'].loc[~MB['mu'].index.str.startswith('mf'),'0']
MB['mu'] = MB['mu'].to_frame()
comp_prod = comp_prod.loc[:,~comp_prod.columns.str.startswith('mf')]

#TINY = 1e-12
#MB['VmU'] = MB['VmU'].where(MB['VmU'].abs() > TINY * MB['VmU'].abs().max(), 0)
#MB['G_act'] = MB['G_act'].where(MB['G_act'].abs() > TINY * MB['G_act'].abs().max(), 0)
#comp_prod = comp_prod.where(comp_prod > TINY * comp_prod.sum(), 0)

# ================================ NEW: save the (unscaled) initial guesses for the checks ================================
comp_prod.to_csv('comp_prod_0_validated.csv')
comp.loc[:92, :].to_csv('comp_0_validated.csv')
# =========================================================================================================================

import rescaling as resc
U_serv = MB['VmU'].where(MB['VmU']<0).fillna(0)
U_serv = abs(U_serv)
V_serv = MB['VmU'].where(MB['VmU']>0).fillna(0)
F_serv = MB['G_act']
schaal = resc.Rescale(U_serv, V_serv, F_serv)
#scaling on products
schaal.scale()

import rescaling_geo as resc_g
schaal_g = resc_g.Rescale(schaal.U, schaal.V, schaal.F)
#scaling on products
schaal_g.scale()
schaal.adapt_bounds_guesses(comp_prod, comp, comp_prod, comp)
schaal_g.adapt_bounds_guesses(schaal.mu_bounds, schaal.mu_f_bounds, schaal.mu0, schaal.mu_f0)
comp_prod = schaal_g.mu0.copy(deep=True)
comp = schaal_g.mu_f0.copy(deep=True)

kg_prods = set()
water_prods = set()
for prod in MB['mu'].index:
    if MB['mu'].loc[prod,'0'] == 1:
        kg_prods.add(prod)
    elif sut['products'].loc[prod.split('_')[0].split('EOL')[0],'unitName'] == 'm3':
        if 'water' in sut['products'].loc[prod.split('_')[0].split('EOL')[0],'productName']:
            MB['mu'].loc[prod,'0'] = 1000
            water_prods.add(prod)
kg_factors = set()
water_factors = set()
for factor in MB['mu_f'].index:
    if MB['mu_f'].loc[factor,'0'] == 1:
        kg_factors.add(factor)
    elif sut['STR'].loc[factor,'unit'] == 'm3':
        if (('water' in sut['STR'].loc[factor, 'name']) or ('Water' in sut['STR'].loc[factor, 'name'])):
            MB['mu_f'].loc[factor,'0'] = 1000
            water_factors.add(factor)

schaal.adapt_bounds_guesses(MB['mu'].T, MB['mu_f'].T, MB['mu'].T, MB['mu_f'].T)
schaal_g.adapt_bounds_guesses(schaal.mu_bounds, schaal.mu_f_bounds, schaal.mu0, schaal.mu_f0)

for delen in div:
    for tl in tol:
        try:
            bal = ereb.RebalancingSystem((schaal_g.V-schaal_g.U).fillna(0).astype(pandas.SparseDtype("float64",0)), schaal_g.F.fillna(0).astype(pandas.SparseDtype("float64",0)), comp_prod.fillna(0).astype(pandas.SparseDtype("float64",0)).loc[:92,:], comp.fillna(0).astype(pandas.SparseDtype("float64",0)).loc[:92,:], lay_bounds=None, lay_f_bounds=None, imb_bounds=None, lab=None, mu=schaal_g.mu0.T.astype(pandas.SparseDtype("float64",0)), mu_f=schaal_g.mu_f0.T.astype(pandas.SparseDtype("float64",0)), imb_mu=None, kg_prods=kg_prods, kg_factors=kg_factors, water_prods=water_prods, water_factors=water_factors, tol=tl, div=delen, pen=pen)
            #bal = ereb.RebalancingSystem(MB['VmU'].astype(pandas.SparseDtype("float64",np.nan)).fillna(0), MB['G_act'].astype(pandas.SparseDtype("float64",np.nan)).fillna(0), comp_prod.astype(pandas.SparseDtype("float64",np.nan)).fillna(0).loc[:92,:], comp.astype(pandas.SparseDtype("float64",np.nan)).fillna(0).loc[:92,:], lay_bounds=None, lay_f_bounds=None, imb_bounds=None, lab=None, mu=MB['mu'].astype(pandas.SparseDtype("float64",np.nan)).fillna(0), mu_f=MB['mu_f'].astype(pandas.SparseDtype("float64",np.nan)).fillna(0), imb_mu=None, tol=tl, div=delen)
            res = bal.solve(how='soft_squared_vect')
            schaal_g.readapt_mu(bal.resultaat['lay'])
            schaal.readapt_mu(schaal_g.mu)
            schaal.mu.to_csv('lay_unscaled'+str(delen)+str(pen)+'_water_nl.csv')
            schaal_g.readapt_mu_f(bal.resultaat['lay_f'])
            schaal.readapt_mu_f(schaal_g.mu_f)
            schaal.mu_f.to_csv('lay_f_unscaled'+str(delen)+str(pen)+'_water_nl.csv')
            schaal_g.readapt_imb(bal.resultaat['imb'])
            schaal.readapt_imb(schaal_g.imb)
            schaal.imb = schaal.imb.where(abs(schaal.imb)>10e-8,0)
            schaal.imb.to_csv('imb_unscaled'+str(delen)+str(pen)+'_water_nl.csv')
            if 'coef' in bal.resultaat.keys():
                schaal_g.readapt_imb(bal.resultaat['coef'])
                schaal.readapt_imb(schaal_g.imb)
                schaal.imb.T.to_csv('coef_unscaled'+str(delen)+str(pen)+'_water_nl.csv')
        except ValueError as e:
            if (delen == div[-1]) and (tl == tol[-1]):
                raise e
