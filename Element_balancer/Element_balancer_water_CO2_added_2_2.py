import pandas as pd
import numpy as np
import pyomo
import pyomo.environ as po
import logging


logging.basicConfig(filename='my_log.log',  # Log file name
    level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# 11_10 update
opt = po.SolverFactory('cplex')
opt.options['timelimit'] = 250000           # seconds; CPLEX stops and returns its solution before Slurm kills the job
#opt.options['barrier_crossover'] = 1
#opt.options['solutiontype'] = 1
#opt.options['emphasis_numerical'] = 'y'     # extra numerical care
#opt.options['read_scale'] = 1               # aggresive scaling of the problem data
#opt.options['bar limits iteration'] = 50
#opt.options['mip limits strongit'] = 50
#opt.options['mip limits nodes'] = 1000

def _sparse_abs(df, rows, cols):
    """|df.loc[rows, cols]| as a scipy CSC matrix, without densifying the full DataFrame."""
    import scipy.sparse as sp
    ri = df.index.get_indexer(rows)
    ci = df.columns.get_indexer(cols)
    assert (ri >= 0).all() and (ci >= 0).all(), "rows/cols missing from matrix"
    try:
        M = df.sparse.to_coo().tocsr()
    except (AttributeError, TypeError, ValueError):
        M = sp.csr_matrix(df.fillna(0).to_numpy(dtype=float))
    M = M[ri][:, ci].tocsc()
    M.data = np.abs(np.nan_to_num(M.data))
    return M

def todf(data):
    """Simple function to recast pyomo element to Pandas DataFrame
    Parameters
    --------
    data :

    Returns
    --------
    pandas DataFrame
        Data has been recast into a pandas DataFrame
    """
    try:
        out = pd.Series(data.get_values())
    except AttributeError:
        # probably already is a dataframe
        out = data
    
    if out.index.nlevels > 1:
        out = out.unstack()
    return out


class RebalancingSystem:
    # import and export functions

    """ Organize the system """

    def __init__(self, VmU, F, lay0, lay_f0, lay_bounds, lay_f_bounds, imb_bounds, lab,
                 mu, mu_f, imb_mu, kg_prods, kg_factors, water_prods, water_factors, tol=10e-06, div=1, pen=1):
        """Init function
        Parameters
        --------
        phase : int
            The phase for which the problem will be solved.
        U : pandas DataFrame
            The use matrix.
        V : pandas DataFrame
            The supply matrix.
        F : pandas DataFrame
            The elementary flow matrix.
        lay0 : pandas DataFrame
            The initial guess of the composition for all products.
        lay_f0 : pandas DataFrame
            The initial guess of the composition for all elementary flows.
        lay_bounds : pandas DataFrame
            The minimum and maximum composition for all products.
        lay_f_bounds : pandas DataFrame
            The minimum and maximum composition for all elementary flows.
        imb_bounds : pandas DataFrame
            The minimum and maximum allowable imbalance for all activities or product-activity
            interactions.
        lab : dict
            Matching between the ecoinvent id and name for every product, activity and
            elementary flow.
        mu : pandas DataFrame
            The total mass for all products.
        mu_f : pandas DataFrame
            The total mass for all elementary flows.
        imb_mu : pandas DataFrame
            The imbalance on the mass of each product for every activity.
        kg_prods : set
            The products that are defined in kg.
        kg_factors : set
            The elementary flows that are defined in kg.
        water_prods : set
            The products that are water.
        water_factors : set
            The elementary flows that are water.
        tol : int
            Parameter to set the tolerance for the solver.
        div : int
            Parameter to scale the _big parameter.
        pen : int
            Parameter to penalize coef use.

        Returns
        --------
        model
            The pyomo model to solve is built.
        """
        # opt.options["acceptable_tol"] = tol  # 10e-06
        # opt.options["tol"] = tol # 10e-08
        self.div = div
        self.tol = tol
        self.pen = pen

        # Imbalance bounds
        self.imb_bounds = imb_bounds

        # Labels
        self.lab = lab

        # Smart pandas Sets
        self.VmU = VmU
        self.F = F

        # With or without initial guess
        self.init_g = (False if lay0 is None else True)

        for prod in self.VmU.index:
            if prod in mu.index:
                if prod in lay0.columns:
                    continue
                else:
                    lay0.loc[:, prod] = [1 / len(lay0.index) for i in lay0.index]
            else:
                mu[prod] = 0
                if prod in lay0.columns:
                    continue
                else:
                    lay0.loc[:, prod] = 0

        if self.init_g:
            print('Initial composition data detected.')
            active_acts = list(set(self.VmU.loc[:, (lay0.dot(abs(self.VmU)) != 0).any()].T.index) | \
                               set(self.F.loc[:, (lay_f0.dot(abs(self.F)) != 0).any()].T.index))
        else:
            print('No initial composition data detected.')
            active_acts = list(set(self.VmU.loc[:, (mu.dot(abs(self.VmU)) != 0)].T.index))
            # | set(self.F.loc[:, (lay_f0.dot(abs(self.F)) != 0).any()].T.index))
        # activities interacting with economical mass flows
        active_prods = mu.loc[mu.loc[:,'0'] != 0].index  # products with mass
        active_factors = mu_f.loc[mu_f.loc[:,'0'] != 0].index  # el_flows with mass
        if self.init_g:
            active_elements = set(set(lay_f0.loc[:, (lay_f0 != 0).any()].index) | set(lay0.loc[:, (lay0 != 0).any()].index))
        else:
            active_elements = set(lay_f0.loc[:, (lay_f0 != 0).any()].index)

        self.pertinent_entries = {}
        self.pertinent_entriesf = {}
        # Add pertinent element entries?
        for act in active_acts:
            self.pertinent_entries[act] = set(self.VmU.loc[:, act].loc[self.VmU.loc[:, act] != 0].index) \
                                          & set(active_prods)
            # for each activity, the mass products interacting with it
            self.pertinent_entriesf[act] = set(self.F.loc[:, act].loc[self.F.loc[:, act] != 0].index) \
                                           & set(active_factors)
            # for each activity, the mass elementary flows interacting with it

        only_el = []
        for act in active_acts:
            if (self.pertinent_entriesf[act] != set()) & (self.pertinent_entries[act] == set()) | \
                    (self.pertinent_entriesf[act] == set()) & (self.pertinent_entries[act] == set()):
                # print("Activity", act, "only has elementary flows or no flows")
                only_el.append(act)
        self.active_acts = set(list(set(active_acts) - set(only_el)))

        print("Done initializing Smart Sets")
        # Model initialization
        self.model = po.ConcreteModel()
        self.res = None

        model = self.model
        print('Model')
        print(len(active_elements), len(active_prods), len(self.active_acts), len(active_factors))
        # Define optimization variables
        logging.info('Starting sets')
        self.model.elements = po.Set(initialize=active_elements)
        del active_elements
        print('Elements')
        logging.info('Elements')
        self.model.prods = po.Set(initialize=active_prods)
        del active_prods
        print('prods')
        logging.info('prods')
        # self.model.cons_prods = po.Set(initialize=[prod for prod in self.model.prods if
        #                                            (lay_bounds.loc[prod, 'max'] != None)])
        self.model.factors = po.Set(initialize=active_factors)
        del active_factors
        print('Sets')
        logging.info('Sets')
        self.model.acts = po.Set(initialize=self.active_acts)
        del active_acts, self.active_acts
        print('acts')
        logging.info('acts')
        if self.init_g:
            def init_lay0(model, el, prod):
                return lay0.loc[el, prod]

            self.model.lay0 = po.Param(model.elements, model.prods, within=po.NonNegativeReals, initialize=init_lay0)
            # {[el, prod]: lay0.loc[el, prod] for el in model.elements for prod in model.prods})
            del (lay0)

        def bounds(model, j, i):
            return (lay_bounds.loc[i, 'min'], lay_bounds.loc[i, 'max'])
        print('lay0')
        logging.info('lay0')
        if self.init_g:
            def init_lay(model, el, prod):
                return model.lay0[el, prod]

            self.model.lay = po.Var(model.elements, model.prods, within=po.NonNegativeReals,
                                    initialize=init_lay)  # , bounds=bounds)
        else:
            self.model.lay = po.Var(model.elements, model.prods, within=po.NonNegativeReals)
        # NEW: products with a defined composition are not adjusted by the optimisation
        self._fixed = []
        if self.init_g:
            # optional: fixed_products.csv (column 'product') lists products with a known stoichiometry
            # (e.g. copper oxide, PVC, barite, potassium carbonate) whose initial guess is exact
            fixed = ['O2input', 'airoutput']
            fixed += pd.read_csv('fixed_products.csv')['product'].astype(str).tolist()
            self._fixed = [p for p in fixed if p in self.model.prods]
            for p in self._fixed:
                s0 = sum(po.value(self.model.lay0[el, p]) for el in self.model.elements)
                f = mu.loc[p, '0'] / s0 if (p in kg_prods and s0 > 0) else 1.0
                for el in self.model.elements:
                    self.model.lay[el, p].fix(po.value(self.model.lay0[el, p])*f)
            # optional: fixed_elements.csv (columns 'product', 'element') = single element values graded A,
            # fixed at their initial guess; the other elements of these products stay free
            n_el = 0
            fe = pd.read_csv('fixed_elements.csv', dtype={'product': str})
            prods, els = set(self.model.prods), set(self.model.elements)
            fe = fe[fe['product'].isin(prods) & fe['element'].astype(int).isin(els) & ~fe['product'].isin(self._fixed)]
            for p, grp in fe.groupby('product'):
                lbs = {int(el): po.value(self.model.lay0[int(el), p]) for el in grp['element']}
                tot = sum(lbs.values())
                f = min(1.0, mu.loc[p, '0'] / tot) if (p in kg_prods and tot > 0) else 1.0
                for el, v in lbs.items():
                    self.model.lay[el, p].setlb(v * f)
                    n_el += 1
            print(f'{len(self._fixed)} products fixed completely, {n_el} element values with a lower bound')
            logging.info(f'{len(self._fixed)} products fixed completely, {n_el} element values with a lower bound')
        print('lay')
        logging.info('lay')
        # {[el, prod]: model.lay0[el, prod] for el in model.elements for prod in model.prods})

        def init_lay_f0(model, el, factor):
            return lay_f0.loc[el, factor]

        self.model.lay_f0 = po.Param(model.elements, model.factors, within=po.NonNegativeReals, initialize=init_lay_f0)
        # {[el, factor]: lay_f0.loc[el, factor] for el in model.elements for factor in model.factors})
        del (lay_f0)

        def boundsf(model, j, i):
            return (lay_f_bounds.loc[i, 'min'], lay_f_bounds.loc[i, 'max'])
        print('lay_f0')
        logging.info('lay_f0')
        def init_lay_f(model, el, factor):
            return model.lay_f0[el, factor]

        self.model.lay_f = po.Var(model.elements, model.factors, within=po.NonNegativeReals,
                                  initialize=init_lay_f)  # , bounds=boundsf)
        # {[el, factor]: model.lay_f0[el, factor] for el in model.elements for factor in model.factors})
        print('lay_f')
        logging.info('lay_f')
        #mu = np.abs(mu)  # Get rid of negative values

        self.model.mu = po.Param(model.prods, within=po.NonNegativeReals, initialize=
        {prod: mu.loc[prod,'0'] for prod in model.prods})
        print('mu')
        logging.info('mu')
        self.model.mu_f = po.Param(model.factors, within=po.NonNegativeReals, initialize=
        {factor: mu_f.loc[factor,'0'] for factor in model.factors})
        # def init_imb_mu(model, prod, act):
        #     return imb_mu.loc[prod, act]
        # self.model.imb_mu = po.Param(model.prods, model.acts, within=po.Reals, initialize=init_imb_mu)
        # {[prod][act]: imb_mu.loc[prod, act] for prod in model.prods for act in model.acts})
        del (mu, mu_f, imb_mu)
        
        self.model.kg_prods = po.Set(initialize=kg_prods)
        self.model.kg_factors = po.Set(initialize=kg_factors)
        self.model.water_prods = po.Set(initialize=water_prods)
        self.model.water_factors = po.Set(initialize=water_factors)
        flow_init = pd.DataFrame(index=[1,6,8], columns=['water','carbon'], data=[[2/18,0],[0,12/44],[16/18,32/44]])
        def init_flows(model,el,prod):
            return flow_init.loc[el,prod]
        self.model.flows = po.Param([1,6,8],['water','carbon'],initialize=init_flows)
        del flow_init
        # Fix variable value of all products which constitute a balanced activity with one output
        # if self.init_g:
        #     self.balanced_acts = set()
        #     for act in self.model.acts:
        #         if (sum(self.model.lay0[el, prod] * self.VmU.loc[prod, act] for prod in self.pertinent_entries[act]) + sum(
        #                 self.model.lay_f0[el, factor] * self.F.loc[factor, act] for factor in self.pertinent_entriesf[act]) \
        #                 == 0 for el in self.model.elements) and (self.VmU.loc[:, act] > 0).sum() == 1:
        #             # and sum(todf(self.model.lay0).isnull().sum() == len(self.model.prods)) == 0:
        #             # Balanced activity and all products have an initial guess and only one product is produced
        #             for i in self.pertinent_entries[act]:
        #                 for el in self.model.elements:
        #                     if self.model.lay[el, i].fixed:
        #                         continue
        #                     self.model.lay[el, i].fix(self.model.lay0[el, i])
        #             for i in self.pertinent_entriesf[act]:
        #                 for el in self.model.elements:
        #                     if self.model.lay_f[el, i].fixed:
        #                         continue
        #                     self.model.lay_f[el, i].fix(self.model.lay_f0[el, i])
        #             if act in self.balanced_acts:
        #                 continue
        #             else:
        #                 self.balanced_acts.add(act)

        print("Done initializing model")
        logging.info('Done initializing model')

    @property
    def lay(self):
        """Composition of product flows, post-rebalancing"""
        return todf(self.model.lay)

    @property
    def lay_f(self):
        """Composition of factors of production, post-rebalancing"""
        return todf(self.model.lay_f)

    @property
    def imb(self):
        """Imbalance variable"""
        return todf(self.model.imb_neg) + todf(
            self.model.imb_pos)  # todf(self.model.imb_neg_act) + todf(self.model.imb_pos_act)

    def init_obj_param_vect(self):
        """Function to initialize the parameters in the objective for 1 imbalance per activity solving.
        Parameters
        --------
        full : pandas DataFrame
            Selection of activities that interacts with mass.
        _big : float
            Penalty for the imbalance needed to balance an activity.
        tot_flows_act : dict
            The quantity of mass an activity interacts with.

        Returns
        --------
        objective parameters
            All objective parameters for 1 imbalance per activity solving are defined.
        """
        self.full = [(act) for act in self.model.acts]
        # self.model.acts instead of self.pertinent_entries.keys() because only_el activities in
        # pertinent_entries.keys()

        self._big = self.VmU.max().max() / self.div  # abs(max(self.VmU.values(), key=abs)) / self.div
        print(self._big)
        assert not np.isnan(self._big), "WATCH OUT, BIG is NAN and thus not that BIG."
        self.tot_flows_act = {}
        for act in self.model.acts:
            self.tot_flows_act[act] = 0
            for el in self.model.elements:
                for prod in self.pertinent_entries[act]:
                    self.tot_flows_act[act] += abs(self.model.lay0[el, prod]) * abs(self.VmU.loc[prod, act])
                for prod in self.pertinent_entriesf[act]:
                    self.tot_flows_act[act] += abs(self.model.lay_f0[el, prod]) * abs(self.F.loc[prod, act])
        logging.info('Done initializing objective parameters')
        print("Done initializing objective parameters")

    def init_obj_param_matr(self):
        """Function to initialize the parameters in the objective for 1 imbalance per product-activity
        interaction solving.
        Parameters
        --------
        full : pandas DataFrame
             Selection of product-activity interaction that interacts with mass.
        _big : float
            Penalty for the imbalance needed to balance an activity.
        tot_flows : dict
            The quantity of mass a product-activity interaction interacts with.

        Returns
        --------
        objective parameters
            All objective parameters for 1 imbalance per product-activity interaction
            solving are defined.
        """
        self.full = [(prod, act) for act in self.model.acts for prod in self.pertinent_entries[act]]
        # self.model.acts instead of self.pertinent_entries.keys() because only_el activities in
        # pertinent_entries.keys()

        self._big = max(self.VmU.loc[:, max(self.VmU)]) / self.div
        assert not np.isnan(self._big), "WATCH OUT, BIG is NAN and thus not that BIG."
        self.tot_flows = {}
        for act in self.model.acts:
            if self.init_g:
                for prod in self.pertinent_entries[act]:
                    self.tot_flows[prod, act] = sum(
                        abs(self.model.lay0[el, prod]) * abs(self.VmU.loc[prod, act]) for el in self.model.elements)
            for prod in self.pertinent_entriesf[act]:
                self.tot_flows[prod, act] = sum(
                    abs(self.model.lay_f0[el, prod]) * abs(self.F.loc[prod, act]) for el in self.model.elements)
        logging.info('Done initializing objective parameters')
        print("Done initializing objective parameters")

    def solve(self, how='soft_squared_vect'):
        """Simple function to choose the solving method.
        Parameters
        --------
        how : str
            The method to solve the optimization, 'strict' not allowing any imbalance,
            'soft' allowing imbalance, 'soft_squared_vect' allowing one imbalance per
             activity while squaring the objective and 'soft_squared_matr' allowing one
              imbalance per product-activity interaction while squaring the objective.

        Returns
        --------
        pandas DataFrame
            Balanced composition for each product and the remaining imbalance.
        """
        # Set up system constrained and objectives
        if how == 'soft_squared_vect':
            self.init_obj_param_vect()
            self._define_rebalance_soft_squared()
        elif how == 'soft_squared_matr':
            self.init_obj_param_matr()
            self._define_rebalance_soft_squared_matr()

        # Perform optimization
        self.res = opt.solve(self.model, tee=True, logfile='cplex_'+str(self.div)+str(self.pen)+'.log')
        print("Done solving")
        logging.info('Done solving')
        self.resultaat = {}
        self.resultaat['lay'] = todf(self.model.lay)
        if how == 'soft_squared_vect':
            self.resultaat['imb'] = todf(self.model.imb_pos_act) - todf(self.model.imb_neg_act)
            self.resultaat['coef'] = pd.Series(self.model.coef.extract_values()).unstack(level=0)
        else:
            self.resultaat['imb'] = todf(self.model.imb_pos) - todf(self.model.imb_neg)
            self.resultaat['imbprod'] = todf(self.model.imb_pos_prod) - todf(self.model.imb_neg_prod)
            self.resultaat['imbfact'] = todf(self.model.imb_pos_fact) - todf(self.model.imb_neg_fact)
        self.resultaat['lay_f'] = todf(self.model.lay_f)
        if how == 'soft_squared_vect':
            self.resultaat['lay'].to_csv('lay'+str(self.div)+'.csv')
            self.resultaat['lay_f'].to_csv('lay_f'+str(self.div)+'.csv')
            self.resultaat['imb'].to_csv('imb'+str(self.div)+'.csv')
        else:
            self.resultaat['lay'].to_csv('lay_disaggr.csv')
            self.resultaat['lay_f'].to_csv('lay_f_disaggr.csv')
            self.resultaat['imb'].to_csv('imb_disaggr.csv')
            self.resultaat['imbprod'].to_csv('imbprod_disaggr.csv')
            self.resultaat['imbprod'].to_csv('imbprod_disaggr.csv')
            self.resultaat['imbfact'].to_csv('imbfact_disaggr.csv')

        logging.info('Done saving')
        print("Done saving")
        return self.resultaat

    def _initialize_soft_balance_constraint(self):
        """Initialize imbalance variables and use them to define soft constraints on
        product-activity balance, allowing one imbalance per activity.
        Parameters
        --------
        model.imb_pos_act : pyomo variable
            The positive imbalance per activity.
        model.imb_neg_act : pyomo variable
            The negative imbalance per activity.

        Returns
        --------
        pyomo constraints
            The constraints for solving with one imbalance per activity.
        """

        # Define two slack variables, one positive, one negative
        def bounds(model, act):
            return (self.imb_bounds.loc[act, 'min'], self.imb_bounds.loc[act, 'max'])

        self.model.imb_pos_act = po.Var(self.model.elements, self.model.acts, initialize=0., within=po.NonNegativeReals)
        self.model.imb_neg_act = po.Var(self.model.elements, self.model.acts, initialize=0., within=po.NonNegativeReals)
        els = list(self.model.elements)
        prods = list(self.model.prods)
        facts = list(self.model.factors)
        acts = list(self.model.acts)
        L0 = np.nan_to_num(np.array([[po.value(self.model.lay0[e, p]) for p in prods] for e in els], dtype=float))
        Lf0 = np.nan_to_num(np.array([[po.value(self.model.lay_f0[e, f]) for f in facts] for e in els], dtype=float))
        V_abs = _sparse_abs(self.VmU, prods, acts)   # (n_prods x n_acts)
        F_abs = _sparse_abs(self.F, facts, acts)     # (n_facts x n_acts)
        inter = np.abs(np.asarray((V_abs.T @ L0.T).T) + np.asarray((F_abs.T @ Lf0.T).T))  # (n_els x n_acts)
        inter_dict = {(e, a): inter[i, j] for i, e in enumerate(els) for j, a in enumerate(acts)}
        del L0, Lf0, V_abs, F_abs, inter
        self.model.interaction = po.Param(self.model.elements, self.model.acts, within=po.NonNegativeReals, initialize=inter_dict, default=0)
        del inter_dict
        logging.info('Done computing interaction')
        selected = pd.read_csv('activities_validated.csv', header = 0, index_col=0)
        selected = selected.drop(columns=['activityName'])
        
        # Constrain the use of coef
        def coefrule(model,act,molecule):
            if act in selected[(selected=='x')].dropna().index:
                if molecule == 'carbon':
                    carbon_imbalance = sum(model.lay0[6, prod] * self.VmU.loc[prod, act] for prod in self.pertinent_entries[act]) + \
                    sum(model.lay_f0[6, factor] * self.F.loc[factor, act] for factor in self.pertinent_entriesf[act])
                    if np.isnan(carbon_imbalance):
                        return 0
                    if carbon_imbalance < 0:
                        return -carbon_imbalance*44/12
                    else:
                        return -carbon_imbalance*44/12
                elif molecule == 'water':
                    h_imbalance = sum(model.lay0[1, prod] * self.VmU.loc[prod, act] for prod in self.pertinent_entries[act]) + \
                    sum(model.lay_f0[1, factor] * self.F.loc[factor, act] for factor in self.pertinent_entriesf[act])
                    o_imbalance = sum(model.lay0[8, prod] * self.VmU.loc[prod, act] for prod in self.pertinent_entries[act]) + \
                    sum(model.lay_f0[8, factor] * self.F.loc[factor, act] for factor in self.pertinent_entriesf[act])
                    if (h_imbalance < 0) and (o_imbalance < 0):
                        minimal_water = max(h_imbalance*18 / 2, o_imbalance*18 / 16)
                        if np.isnan(minimal_water):
                            return 0
                        else:
                            return -minimal_water
                    elif (h_imbalance > 0) and (o_imbalance > 0):
                        minimal_water = min(h_imbalance*18 / 2, o_imbalance*18 / 16)
                        if np.isnan(minimal_water):
                            return 0
                        else:
                            return -minimal_water
                    else:
                        return 0
            else:
                return 0
        self.model.coef = po.Param(self.model.acts, ['water','carbon'], initialize=coefrule, default=0)

        # Define (soft) balance constraint
        def activity_balance(model, act, el):
            w = 1.0 / (po.value(model.interaction[el, act]) + 0.01)
            expr = (sum(model.lay[el, prod] * self.VmU.loc[prod, act] for prod in self.pertinent_entries[act])
                + sum(model.lay_f[el, factor] * self.F.loc[factor, act] for factor in self.pertinent_entriesf[act])
                + model.imb_pos_act[el, act] - model.imb_neg_act[el, act])
            if el in (1, 6, 8):
                expr += sum(model.flows[el, m] * model.coef[act, m] for m in ['water', 'carbon'])
            return expr * w == 0
        self.model.cons_activity_balance = po.Constraint(self.model.acts, self.model.elements, rule=activity_balance)

        # Define constraint that the sum of the compositions of products should equal their total mass
        def comp_sum(model, prod):
            return sum(model.lay[el, prod] for el in model.elements)/model.mu[prod] == 1
        self.model.cons_comp = po.Constraint([p for p in self.model.kg_prods if p not in self._fixed], rule=comp_sum)
        
        # Define constraint that the sum of the compositions of elementary flows should equal their total mass
        def comp_sumf(model, factor):
            return sum(model.lay_f[el, factor] for el in model.elements) / model.mu_f[factor] == 1
        self.model.cons_compf = po.Constraint(self.model.kg_factors, rule=comp_sumf)
        
        # Define constraint that the sum of the compositions of water flows should be close to water density
        def comp_sumw(model, prod):
            total_sum = sum(model.lay[el, prod] for el in model.elements)
            return (0.95, total_sum / model.mu[prod], 1.05)
        self.model.cons_compw = po.Constraint(self.model.water_prods, rule=comp_sumw)
        def comp_sumfw(model, factor):
            total_sum = sum(model.lay_f[el, factor] for el in model.elements)
            return (0.95, total_sum / model.mu_f[factor], 1.05)
        self.model.cons_compfw = po.Constraint(self.model.water_factors, rule=comp_sumfw)
        
        # Define constraint that the composition of water is fixed between 10.5 and 11.2% for H and 85 and 88.9% for O
        def comp_water_h(model, prod):
            if prod in self.model.water_prods:
                return (0.105, model.lay[1, prod]/model.mu[prod], 0.112)
            elif prod in self.model.water_factors:
                return (0.105, model.lay_f[1, prod]/model.mu_f[prod], 0.112)
        def comp_water_o(model, prod):
            if prod in self.model.water_prods:
                return (0.85, model.lay[8, prod]/model.mu[prod], 0.889)
            elif prod in self.model.water_factors:
                return (0.85, model.lay_f[8, prod]/model.mu_f[prod], 0.889)
                                                                                                                                                    
        self.model.cons_comp_water_h = po.Constraint(self.model.water_prods|self.model.water_factors, rule=comp_water_h)
        self.model.cons_comp_water_o = po.Constraint(self.model.water_prods|self.model.water_factors, rule=comp_water_o)
        
        # EOL row = same composition (mass fractions) as its product. Scaled by sqrt(mu) on both sides so the
        # coefficients stay close to 1 even when rescaling gave the product and its EOL row different units.
        eol_pairs = [(p, p[:-3]) for p in self.model.prods if p.endswith('EOL') and p[:-3] in self.model.prods
                    and po.value(self.model.mu[p]) > 0 and po.value(self.model.mu[p[:-3]]) > 0
                    and not (p in self._fixed and p[:-3] in self._fixed)]
        def eol_same_comp(model, pe, p, el):
            return model.lay[el, pe] * model.mu[p] == model.lay[el, p] * model.mu[pe]
        tied = {pe for pe, p in eol_pairs}
        self.model.cons_eol = po.Constraint([(pe, p, el) for pe, p in eol_pairs for el in self.model.elements],
                                            rule=eol_same_comp)
        
        # Products not in kg (unit, m2, km, MJ, ... except water): mu is unreliable, so the total mass is kept
        # within MASS_LO - MASS_HI x the sum of the initial guess. Tied EOL rows follow their product instead.
        MASS_LO, MASS_HI = 0.5, 2.0
        lay0_sum = {p: sum(po.value(self.model.lay0[el, p]) for el in self.model.elements) for p in self.model.prods}
        free_mass = [p for p in self.model.prods if p not in self.model.kg_prods and p not in self.model.water_prods
                    and p not in self._fixed and lay0_sum[p] > 0 and p not in tied]
        def comp_sum_guess(model, prod):
            return (MASS_LO, sum(model.lay[el, prod] for el in model.elements) / lay0_sum[prod], MASS_HI)
        self.model.cons_comp_guess = po.Constraint(free_mass, rule=comp_sum_guess)
        print(f'{len(eol_pairs)} EOL rows tied to their product, {len(free_mass)} non-kg products mass-limited')
        logging.info(f'{len(eol_pairs)} EOL rows tied, {len(free_mass)} non-kg products mass-limited')

        logging.info('Done initializing soft constraints')
        print("Done initializing soft constraints")

    def _initialize_soft_balance_constraint_matr(self):
        """Initialize imbalance variables and use them to define soft constraints on
        product-activity balance, allowing one imbalance per product-activity interaction.
        Parameters
        --------
        model.imb_pos : pyomo variable
            The positive imbalance per product-activity interaction.
        model.imb_neg_act : pyomo variable
            The negative imbalance per product-activity interaction.

        Returns
        --------
        pyomo constraints
            The constraints for solving with one imbalance per product-activity interaction.
        """

        # Define two slack variables, one positive, one negative
        def bounds(model, prod, act):
            return (self.imb_bounds.loc[act, 'min'], self.imb_bounds.loc[act, 'max'])

        self.model.imb_pos = po.Var(self.model.elements, self.full, initialize=0., within=po.NonNegativeReals)
        self.model.imb_neg = po.Var(self.model.elements, self.full, initialize=0., within=po.NonNegativeReals)

        # Define (soft) balance constraint
        def activity_balance(model, act, el):
            return sum(model.lay[el, prod] * self.VmU.loc[prod, act] + model.imb_pos[el, (prod, act)] -
                       model.imb_neg[el, (prod, act)] for prod in self.pertinent_entries[act]) + \
                   sum(model.lay_f[el, factor] * self.F.loc[factor, act] for factor in
                       self.pertinent_entriesf[act]) == 0

        if self.init_g:
            #unbalanced_acts = set()
            #for act in self.active_acts:
            #    if act not in self.balanced_acts:
            #        unbalanced_acts.add(act)
            #self.model.unb_acts = po.Set(initialize=unbalanced_acts)
            self.model.cons_activity_balance = po.Constraint(self.model.acts, self.model.elements,
                                                             rule=activity_balance)
        else:
            self.model.cons_activity_balance = po.Constraint(self.model.acts, self.model.elements,
                                                         rule=activity_balance)

        self.model.imb_pos_prod = po.Var(self.model.elements, self.model.prods, initialize=0.,
                                          within=po.NonNegativeReals)
        self.model.imb_neg_prod = po.Var(self.model.elements, self.model.prods, initialize=0.,
                                         within=po.NonNegativeReals)

        # Define constraint that the sum of the compositions of products should equal their total mass
        def comp_sum(model, prod):
            return sum(model.lay[el, prod] + model.imb_pos_prod[el, prod] - model.imb_neg_prod[el, prod]
                       for el in model.elements) == model.mu[prod]

        self.model.cons_comp = po.Constraint(self.model.prods, rule=comp_sum)

        self.model.imb_pos_fact = po.Var(self.model.elements, self.model.factors, initialize=0.,
                                         within=po.NonNegativeReals)
        self.model.imb_neg_fact = po.Var(self.model.elements, self.model.factors, initialize=0.,
                                         within=po.NonNegativeReals)

        # Define constraint that the sum of the compositions of elementary flows should equal their total mass
        def comp_sumf(model, factor):
            return sum(model.lay_f[el, factor] + model.imb_pos_fact[el, factor] - model.imb_neg_fact[el, factor]
                       for el in model.elements) == model.mu_f[factor]

        self.model.cons_compf = po.Constraint(self.model.factors, rule=comp_sumf)
        logging.info('Done initializing soft constraints')
        print("Done initializing soft constraints")

    def _define_rebalance_soft_squared(self):
        """Soft-constrained balanced optimization, with squared-imbalanced penalty
        on objective function for one imbalance per activity solving.
        Parameters
        --------
        model.obj : pyomo objective
            The squared objective for one imbalance per activity.

        Returns
        --------
        pyomo objective
            The squared objective for solving with one imbalance per activity.
        """

        self._initialize_soft_balance_constraint()

        # Define penalty function
        model = self.model
        self.expression = (sum(((model.lay[e, p] - model.lay0[e, p]) / ((model.lay0[e, p]+0.01)*self.tol)) ** 2#sum(po.log(model.lay[e,p]/(model.lay0[e,p]+1e-8)+1e-8)**2
                                # Only for non-zero lay0
                           #sum(((model.lay[e, p] - model.lay0[e, p]) / ((model.lay0[e, p]+0.0001)*self.tol)) ** 2
                           for e in model.elements for p in model.prods) +
                           #sum(po.log(model.lay_f[e,f]/(model.lay_f0[e,f]+1e-8)+1e-8)**2
                            sum(((model.lay_f[e, f] - model.lay_f0[e, f]) / ((model.lay_f0[e, f]+0.01)*self.tol)) ** 2
                               for e in model.elements for f in model.factors) +
                           sum(self._big * ((model.imb_pos_act[el, act]/(model.interaction[el,act]+0.01))**2 + (model.imb_neg_act[el, act]/(model.interaction[el,act]+0.01))**2)
                               for el in model.elements for act in self.full))#+
                            #sum((self.pen)*((model.coef['carbon',act]*12/44)/(model.interaction[6,act]+0.0001))**2 for act in self.full)+
                            #sum((self.pen)*((model.coef['carbon',act]*32/44)/(model.interaction[8,act]+0.0001))**2 for act in self.full)+
                            #sum((self.pen)*((model.coef['water',act]*2/18)/(model.interaction[1,act]+0.0001))**2 for act in self.full)+
                            #sum((self.pen)*((model.coef['water',act]*16/18)/(model.interaction[8,act]+0.0001))**2 for act in self.full))
                               # if not el in [7,8]
        self.expression/=10e10
        print("Done defining expression for soft squared")
        logging.info('Done defining expression for soft squared')
        # objective defined in front, then just minimize

        self.model.obj = po.Objective(expr=self.expression, sense=po.minimize)
        logging.info('Done defining objective for soft squared')
        print("Done initializing objective for soft squared")

    def _define_rebalance_soft_squared_matr(self):
        """Soft-constrained balanced optimization, with squared-imbalanced penalty on
        objective function for one imbalance per product-activity interaction solving.
        Parameters
        --------
        model.obj : pyomo objective
            The squared objective for one imbalance per product-activity interaction.

        Returns
        --------
        pyomo objective
            The squared objective for solving with one imbalance per product-activity interaction.
        """

        self._initialize_soft_balance_constraint_matr()

        # Define penalty function
        model = self.model
        # Minimize only the imbalance if no initial guess is known
        # if sum(todf(model.lay0).isnull().sum() == len(model.prods)) > 0: # check if a product has no initial guesses
        #     self.expression = (sum(((model.lay_f[e, f] - model.lay_f0[e, f]) / model.lay_f0[e, f]) ** 2
        #                        for e in model.elements for f in model.factors if model.lay_f0[e,f] != 0) +
        #               sum(self._big * (model.imb_pos[(prod, act)] + model.imb_neg[(prod, act)])
        #                   for (prod, act) in self.full))
        # else:
        if self.init_g:
            self.expression = (sum(((model.lay[e, p] - model.lay0[e, p]) / model.lay0[e, p]) ** 2
                        for e in model.elements for p in model.prods if model.lay0[e, p] != 0) +  # model.cons_prods
                    sum((model.lay[e, p])**2 for e in model.elements for p in model.prods if model.lay0[e, p] == 0) +
                    sum(((model.lay_f[e, f] - model.lay_f0[e, f]) / model.lay_f0[e, f]) ** 2
                        for e in model.elements for f in model.factors if model.lay_f0[e, f] != 0) +
                    sum(self._big * (model.imb_pos[e, (prod, act)] + model.imb_neg[e, (prod, act)])
                        for e in model.elements for (prod, act) in self.full) +
                    sum(100 * self._big * (model.imb_pos_prod[e, p] + model.imb_neg_prod[e, p])
                        for e in model.elements for p in model.prods) +
                    sum(100 * self._big * (model.imb_pos_fact[e, f] + model.imb_neg_fact[e, f])
                        for e in model.elements for f in model.factors))
        else:
            self.expression = (sum(((model.lay_f[e, f] - model.lay_f0[e, f]) / model.lay_f0[e, f]) ** 2
                                   for e in model.elements for f in model.factors if model.lay_f0[e, f] != 0) +
                               sum(self._big * (model.imb_pos[e, (prod, act)] + model.imb_neg[e, (prod, act)])
                                   for e in model.elements for (prod, act) in self.full) +
                               sum(100 * self._big * (model.imb_pos_prod[e, p] + model.imb_neg_prod[e, p])
                                   for e in model.elements for p in model.prods) +
                               sum(100 * self._big * (model.imb_pos_fact[e, f] + model.imb_neg_fact[e, f])
                                   for e in model.elements for f in model.factors))
        print("Done defining expression for soft squared")
        logging.info('Done defining expression for soft squared')
        # objective defined in front, then just minimize

        self.model.obj = po.Objective(expr=self.expression, sense=po.minimize)
        logging.info('Done initializing objective for soft squared')
        print("Done initializing objective for soft squared")

    def check_balance(self):
        """Calculate any imbalance
        Parameters
        --------

        Returns
        --------
        pandas DataFrame
            Any remaining imbalance.
        """
        return self.model.lay @ self.model.VmU + self.model.lay_f @ self.model.F

    def activity_inspector(self, act):
        """Inspect an activity.
        Parameters
        --------
        act : str
            The activity to inspect.

        Returns
        --------
        pandas DataFrame
            All mass flows interacting with the activity.
        """
        self.flows = pd.DataFrame(index=('OUT', 'El', 'imb'))
        for el in self.model.elements:
            for prod in self.model.prods:
                if self.model.lay[el, prod].value * self.model.VmU[prod, act] != 0:
                    self.flows.at['OUT', self.lab[prod]] = self.model.lay[el, prod].value * \
                                                           self.model.VmU[prod, act]
            for factor in self.model.factors:
                if self.model.lay_f0[el, factor] * self.model.F[factor, act] != 0:
                    self.flows.at['El', self.lab[factor]] = self.model.lay_f0[el, factor] * \
                                                            self.model.F[factor, act]
        if self.resultaat['imb'].loc[act] != 0:
            self.flows.at['imb', self.lab[act]] = self.resultaat['imb'].loc[act]
        return self.flows.dropna(axis=1, how='all').fillna(0)


def template_reader(file):
    """Read template and generate a RebalancingSystem.
    Parameters
    --------
    file : excel
        An excel file containing supply and use tables, initial guesses and
        their bounds, bounds on the imbalance and labels.

    Returns
    --------
    RebalancingSystem
        The system to balance
    """

    U = pd.read_excel(file, 'U', index_col=0).fillna(0)
    V = pd.read_excel(file, 'V', index_col=0).fillna(0)
    F = pd.read_excel(file, 'F', index_col=0).fillna(0)

    def raw2bounds(raw):
        bounds = raw[['min', 'max']]
        bounds = bounds.replace({np.nan: None})
        return bounds

    # Read lay and bounds on composition
    raw = pd.read_excel(file, 'lay', index_col=0)
    lay_0 = raw['iron']
    lay0 = pd.DataFrame(index=['A'], columns=lay_0.index)
    for prod in lay_0.index:
        lay0.at['A', prod] = lay_0.loc[prod]
    lay_bounds = raw2bounds(raw)

    # Read lay_f and bounds on composition
    raw = pd.read_excel(file, 'lay_f', index_col=0)
    lay_f_0 = raw['iron']
    lay_f0 = pd.DataFrame(index=['A'], columns=lay_f_0.index)
    for prod in lay_f_0.index:
        lay_f0.at['A', prod] = lay_f_0.loc[prod]
    lay_f_bounds = raw2bounds(raw)

    # bounds on imbalance, to restrict soft constraint
    imb_bounds = raw2bounds(pd.read_excel(file, 'imb_bounds', index_col=0))

    # Retrieve the labels
    raw = pd.read_excel(file, 'labels', index_col=0)
    lab = raw['name']

    return RebalancingSystem(1, U, V, F, lay0, lay_f0, lay_bounds, lay_f_bounds,
                             imb_bounds, lab)
