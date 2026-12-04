import streamlit as st
import pandas
import plotly.graph_objects as go
import gzip

st.header('Element flows in ecoinvent', divider='rainbow')
st.write("""
Discover the composition of products and the element conservation of activities.""")

@st.cache_data
def load_sut():
    with gzip.open(r'streamlit_sut.gz.pickle', 'rb') as f:
        sut = pandas.read_pickle(f)  # pickle.load(f)
    return sut
sut = load_sut()

@st.cache_data
def read_in_data():

    path = 'imb_unscaled100000018_water_nl.csv'
    path1 = 'lay_unscaled100000018_water_nl.csv'
    path2 = 'lay_f_unscaled100000018_water_nl.csv'
    path3 = 'Mass_balanced_EOL_v2.gz.pickle'
    path4 = 'coef_unscaled100000018_water_nl.csv'

    imb = pandas.read_csv(path, header=0, index_col=0)
    lay = pandas.read_csv(path1, header=0, index_col=0)
    lay_f = pandas.read_csv(path2, header=0, index_col=0)
    coef = pandas.read_csv(path4, header=0, index_col=0)
    with gzip.open(path3, 'rb') as f:
        #MB = pickle.load(f)
        MB = pandas.read_pickle(f)
    MB['VmU'] = MB['VmU'].loc[~MB['VmU'].index.str.startswith('mf'),:]
    for act in MB['VmU'].columns:
        if not act in sut['activities'].index and act.replace('#','_').split('_')[0] in sut['activities'].index:
            sut['activities'].loc[act,:] = sut['activities'].loc[act.replace('#','_').split('_')[0],:]
    for prod in MB['VmU'].index:
        if not prod in sut['products'].index and prod.split('_')[0] in sut['products'].index:
            sut['products'].loc[prod,:] = sut['products'].loc[prod.split('_')[0],:]
        elif not prod in sut['products'].index and prod.split('EOL')[0] in sut['products'].index:
            sut['products'].loc[prod, :] = sut['products'].loc[prod.split('EOL')[0], :]
    # Add coef to G_act and water and carbon composition to lay_f
    flow_init = pandas.DataFrame(index=[1, 6, 8], columns=['water', 'carbon'],
                                 data=[[2 / 18, 0], [0, 12 / 44], [16 / 18, 32 / 44]])
    for prod in ['water', 'carbon']:
        MB['G_act'].loc[prod,:] = coef.loc[prod,:]
        lay_f.loc[:,prod] = flow_init.loc[:,prod]
        sut['STR'].loc[prod,['name','unit']] = [prod+'added', 'kg']
    lay_f = lay_f.fillna(0)
    return imb, lay, lay_f, MB['VmU'], MB['G_act'], sut

imb, lay, lay_f, VmU, F, sut = read_in_data()
elements = {
    1: "Hydrogen",
    2: "Helium",
    3: "Lithium",
    4: "Beryllium",
    5: "Boron",
    6: "Carbon",
    7: "Nitrogen",
    8: "Oxygen",
    9: "Fluorine",
    10: "Neon",
    11: "Sodium",
    12: "Magnesium",
    13: "Aluminum",
    14: "Silicon",
    15: "Phosphorus",
    16: "Sulfur",
    17: "Chlorine",
    18: "Argon",
    19: "Potassium",
    20: "Calcium",
    21: "Scandium",
    22: "Titanium",
    23: "Vanadium",
    24: "Chromium",
    25: "Manganese",
    26: "Iron",
    27: "Cobalt",
    28: "Nickel",
    29: "Copper",
    30: "Zinc",
    31: "Gallium",
    32: "Germanium",
    33: "Arsenic",
    34: "Selenium",
    35: "Bromine",
    36: "Krypton",
    37: "Rubidium",
    38: "Strontium",
    39: "Yttrium",
    40: "Zirconium",
    41: "Niobium",
    42: "Molybdenum",
    43: "Technetium",
    44: "Ruthenium",
    45: "Rhodium",
    46: "Palladium",
    47: "Silver",
    48: "Cadmium",
    49: "Indium",
    50: "Tin",
    51: "Antimony",
    52: "Tellurium",
    53: "Iodine",
    54: "Xenon",
    55: "Cesium",
    56: "Barium",
    57: "Lanthanum",
    58: "Cerium",
    59: "Praseodymium",
    60: "Neodymium",
    61: "Promethium",
    62: "Samarium",
    63: "Europium",
    64: "Gadolinium",
    65: "Terbium",
    66: "Dysprosium",
    67: "Holmium",
    68: "Erbium",
    69: "Thulium",
    70: "Ytterbium",
    71: "Lutetium",
    72: "Hafnium",
    73: "Tantalum",
    74: "Tungsten",
    75: "Rhenium",
    76: "Osmium",
    77: "Iridium",
    78: "Platinum",
    79: "Gold",
    80: "Mercury",
    81: "Thallium",
    82: "Lead",
    83: "Bismuth",
    84: "Polonium",
    85: "Astatine",
    86: "Radon",
    87: "Francium",
    88: "Radium",
    89: "Actinium",
    90: "Thorium",
    91: "Protactinium",
    92: "Uranium"
}
# (Pre?)Calculate all flows and elements for all activities:
# Or dictionary per activity so no opening all to plot

# Activity selector for sankey
activity = st.multiselect("Choose an activity",
    list(sut['activities'].loc[VmU.columns, 'activityName']), "2-butanol production by hydration of butene", max_selections=1)
if len(sut['activities'].loc[VmU.columns,:].loc[sut['activities'].loc[VmU.columns, 'activityName'] == activity[0], :].index)>1:
    UUID = st.multiselect("Choose a UUID",
    sut['activities'].loc[VmU.columns,:].loc[sut['activities'].loc[VmU.columns, 'activityName'] == activity[0], :].index, max_selections=1)
    UUID = UUID[0]
else:
    UUID = sut['activities'].loc[VmU.columns,:].loc[sut['activities'].loc[VmU.columns, 'activityName'] == activity[0], :].index[0]

@st.cache_data
def calculate_flows(act):
    complete_init = pandas.concat([VmU.loc[:,act].mul(lay, axis=0),F.loc[:,act].mul(lay_f, axis=0),imb.loc[:,act].rename('imb')],axis=1)
    complete_init = complete_init[complete_init!=0].dropna(how='all',axis=0).dropna(how='all',axis=1)
    complete_init = complete_init.rename(elements).rename(sut['STR']['name'].to_dict(),axis=1).rename(sut['products']['productName'].to_dict(),axis=1)
    return complete_init

def cutoff_els(complete_el, cutoff_el):
    small_els = complete_el.index[(abs(complete_el) / (abs(complete_el).sum().sum())).T.sum() < cutoff_el]
    complete_el.loc['other_els_in', :] = complete_el.loc[small_els, :][complete_el.loc[small_els, :].lt(0)].sum()
    complete_el.loc['other_els_out', :] = complete_el.loc[small_els, :][complete_el.loc[small_els, :].gt(0)].sum()
    complete_el = complete_el.drop(small_els, axis=0)
    return complete_el

cutoff_el = st.slider("Select a cutoff range for the elements", 0.0, 0.5, 0.0001)
st.write("Elements that have less than", cutoff_el*100, "% mass contribution are combined.")
complete_el = cutoff_els(calculate_flows(UUID), cutoff_el)

def cutoff_prods(complete_prod, cutoff_prod):
    small_prods = complete_prod.columns[(abs(complete_prod) / (abs(complete_prod).sum().sum())).sum() < cutoff_prod]
    complete_prod.loc[:, 'other_prods_in'] = complete_prod.loc[:, small_prods][complete_prod.loc[:, small_prods].lt(0)].T.sum()
    complete_prod.loc[:, 'other_prods_out'] = complete_prod.loc[:, small_prods][complete_prod.loc[:, small_prods].gt(0)].T.sum()
    complete_prod = complete_prod.drop(small_prods, axis=1)
    return complete_prod

cutoff_prod = st.slider("Select a cutoff range for the products", 0.0, 0.5, 0.0001)
st.write("Products that have less than", cutoff_el*100, "% mass contribution are combined.")

# Create unique column names for complete_el, otherwise flows change magnitude
cols = pandas.Series(complete_el.columns)
for dup in complete_el.columns[complete_el.columns.duplicated()].unique():
    cols[complete_el.columns == dup] = [f'{dup}_{i}' for i in range(1, cols[complete_el.columns == dup].size + 1)]
complete_el.columns = cols

complete = cutoff_prods(complete_el, cutoff_prod)
# Add the possibility to select certain elements
response = st.radio('Do you want to select particular elements?', ['yes', 'no'], index=None)
if response == 'yes':
    els = st.multiselect("Choose the elements you want to look at", [i for i in elements.values() if i in complete.index])
    complete = complete.loc[els, :]

def visualize_mass_flow_by_element_with_ef(complete, UUID):
    color_map = {elements[el]: f"hsl({i * 4 % 360},70%,60%)" for i, el in enumerate(elements)}
    # Initialize nodes and links
    nodes = []
    node_lookup = {}
    sources = []
    targets = []
    values = []
    colors = []

    def add_node(name):
        if name not in node_lookup:
            node_lookup[name] = len(nodes)
            nodes.append(name)
        return node_lookup[name]

    # Add activity node
    activity_node = add_node(sut['activities'].loc[UUID, 'activityName'])

    # Add in flows
    for prod in complete[complete.lt(0)].dropna(how='all',axis=1).columns:
        product_node = add_node(f'IN_{prod}')
        for ele in complete.loc[:,prod][complete.loc[:,prod].lt(0)].index:
            el_mass = abs(complete.loc[ele, prod])
            el_node = add_node(f'{ele}_IN')
            sources.append(el_node)
            targets.append(product_node)
            values.append(el_mass)
            colors.append(color_map.get(str(ele), "grey"))
            sources.append(product_node)
            targets.append(activity_node)
            values.append(el_mass)
            colors.append(color_map.get(str(ele), "grey"))

    # Add out flows
    for prod in complete[complete.gt(0)].dropna(how='all',axis=1).columns:
        product_node = add_node(f'OUT_{prod}')
        for ele in complete.loc[:,prod][complete.loc[:,prod].gt(0)].index:
            el_mass = abs(complete.loc[ele, prod])
            el_node = add_node(f'{ele}_OUT')
            sources.append(activity_node)
            targets.append(product_node)
            values.append(el_mass)
            colors.append(color_map.get(str(ele), "grey"))
            sources.append(product_node)
            targets.append(el_node)
            values.append(el_mass)
            colors.append(color_map.get(str(ele), "grey"))

    # Create Sankey diagram
    fig = go.Figure(data=[go.Sankey(
        node=dict(
            pad=15,
            thickness=20,
            line=dict(color="black", width=0.5),
            label=nodes,
            color=["lightgray" if "Element" not in n else color_map.get(n.split('_')[-1], "grey") for n in nodes]
        ),
        link=dict(
            source=sources,
            target=targets,
            value=values,
            color=colors
        )
    )])

    fig.update_layout(
        title_text=f"Elemental and Mass Flows for Activity {sut['activities'].loc[UUID, 'activityName']}, {UUID}",
        font_size=10)
    return fig, colors

# Visualize activity
st.subheader('Sankey diagram for your selection')
fig, colors = visualize_mass_flow_by_element_with_ef(complete, UUID)
st.plotly_chart(fig)

# Provide used_by and produced_by of produced products
produced_prods = VmU.loc[:, UUID][VmU.loc[:, UUID] > 0].index
products = st.multiselect("Choose a product to further investigate", list(sut['products'].loc[produced_prods,'productName']), max_selections=1)
products_UUID = sut['products'].loc[sut['products'].loc[:, 'productName'] == products[0], :].index[0]
producers_UUID = VmU.loc[products_UUID, :][VmU.loc[products_UUID, :] > 0].index
#producers_UUID = producers_UUID.remove(UUID)
users_UUID = VmU.loc[products_UUID, :][VmU.loc[products_UUID, :] < 0].index
user = st.multiselect("Choose using activities", list(sut['activities'].loc[users_UUID, 'activityName']))
producers = st.multiselect("Choose producing activities", list(sut['activities'].loc[producers_UUID, 'activityName']))

def calc_sankey(UUID):
    complete_init = calculate_flows(UUID)
    complete_el = cutoff_els(complete_init, cutoff_el)
    # Create unique column names for complete_el, otherwise flows change magnitude
    cols = pandas.Series(complete_el.columns)
    for dup in complete_el.columns[complete_el.columns.duplicated()].unique():
        cols[complete_el.columns == dup] = [f'{dup}_{i}' for i in range(1, cols[complete_el.columns == dup].size + 1)]
    complete_el.columns = cols
    complete = cutoff_prods(complete_el, cutoff_prod)
    st.subheader('Sankey diagram for your selected users and producers')
    fig, colors = visualize_mass_flow_by_element_with_ef(complete, UUID)
    st.plotly_chart(fig)

if user:
    users_UUID = list()
    if len(user) > 1:
        for name in user:
            users_UUID.append(
                sut['activities'].loc[VmU.columns,:].loc[sut['activities'].loc[VmU.columns, 'activityName'] == name, :].index[0])
        for UUID in users_UUID:
            calc_sankey(UUID)
    else:
        users_UUID = sut['activities'].loc[VmU.columns,:].loc[sut['activities'].loc[VmU.columns, 'activityName'] == user[0], :].index[0]
        calc_sankey(users_UUID)
if producers:
    producers_UUID = list()
    if len(producers) > 1:
        for name in producers:
            producers_UUID.append(
                sut['activities'].loc[VmU.columns,:].loc[sut['activities'].loc[VmU.columns, 'activityName'] == name, :].index[0])
        for UUID in producers_UUID:
            calc_sankey(UUID)
    else:
        producers_UUID = sut['activities'].loc[VmU.columns,:].loc[sut['activities'].loc[VmU.columns, 'activityName'] == producers[0], :].index[0]
        calc_sankey(producers_UUID)
