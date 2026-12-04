import pandas as pd
import numpy as np
from scipy.stats.mstats import gmean


class Rescale:
    """ Organize the system """
    def __init__(self, U, V, F):
        """Init function
        Parameters
        --------
        U : pandas DataFrame
            The use matrix.
        V : pandas DataFrame
            The supply matrix.
        F : pandas DataFrame
            The elementary flow matrix.
        """

        self.U = U
        self.V = V
        self.F = F

        self.acts = U.T.index
        self.prods = U.index
        self.factors = F.index

        # Variables RAS
        self.order = 0
        self.iterations = 5
        self.r_total = pd.DataFrame(1, index=self.prods, columns=list(range(self.iterations)))
        self.rf_total = pd.DataFrame(1, index=self.factors, columns=list(
            range(-1, self.iterations)))
        self.s_total = pd.DataFrame(1, index=self.acts, columns=list(range(self.iterations)))

        # Range for column sum, row average and cells
        self.range_col = (0.99, 1.01)
        self.range_row = (0.99, 1.01)
        self.range_cell = (0.001, 1000)

        self.performance = pd.DataFrame()

    def scale(self):
        """Scale function
        Parameters
        --------
        order : int
            Indicates the iteration the scaling algorithm is on.

        Returns
        --------
        pandas DataFrame
            Data on the performance of the rescaling algorithm.
        """
        if self.order < self.iterations:
            self.performance_check()
        else:
            print(self.performance)

    def performance_check(self):
        """Check the amount of big and small numbers.
        Parameters
        --------
        minsU : int
            Indicates the amount of numbers in U smaller than the cell range.
        maxsU : int
            Indicates the amount of numbers in U larger than the cell range.
        minsV : int
            Indicates the amount of numbers in V smaller than the cell range.
        maxsV : int
            Indicates the amount of numbers in V larger than the cell range.
        minsF : int
            Indicates the amount of numbers in F smaller than the cell range.
        maxsF : int
            Indicates the amount of numbers in F larger than the cell range.
        """
        minsU = int((abs(self.U).where(self.U != 0) < self.range_cell[0]).sum().sum())
        maxsU = int((abs(self.U) > self.range_cell[1]).sum().sum())
        minsV = int((abs(self.V).where(self.V != 0) < self.range_cell[0]).sum().sum())
        maxsV = int((abs(self.V) > self.range_cell[1]).sum().sum())
        minsF = int((abs(self.F).where(self.F != 0) < self.range_cell[0]).sum().sum())
        maxsF = int((abs(self.F) > self.range_cell[1]).sum().sum())
        self.performance.loc['minsU', self.order] = minsU
        self.performance.loc['maxsU', self.order] = maxsU
        self.performance.loc['minsV', self.order] = minsV
        self.performance.loc['maxsV', self.order] = maxsV
        self.performance.loc['minsF', self.order] = minsF
        self.performance.loc['maxsF', self.order] = maxsF
        self.bad_columns()

    def geo_mean(self, matrix, how):
        """Function to calculate the geometric mean of a DataFrame.
        Parameters
        --------
        matrix : pandas DataFrame
            The DataFrame of which the geometric mean should be calculated.
        how : str
            The manner for calculating the geometric mean, 'cols' signifying the mean along
            the columns and 'rows' the mean along the rows of the DataFrame.

        Returns
        --------
        pandas Series
            The geometric mean of the columns or rows.
        """
        matrix = abs(matrix)
        if how == 'cols':
            return pd.Series(gmean(matrix, axis=0), dtype='float64').fillna(0)
            # return pd.Series(np.exp(np.log(matrix.prod(axis=0))/matrix.notna().sum(0)), dtype='float64').fillna(0)
            # avg = pd.Series(dtype='float64')
            # for i in matrix.T.index:
            #     if not abs(matrix.loc[:, i].where(matrix.loc[:, i]!=0).dropna(how='all')).empty:
            #         avg[i] = gmean(abs(matrix.loc[:, i].where(matrix.loc[:, i]!=0)
            #                         .dropna(how='all')))
            # return avg.fillna(0)
        elif how == 'rows':
            return pd.Series(gmean(matrix, axis=1), dtype='float64').fillna(0)
            # return pd.Series(np.exp(np.log(matrix.prod(axis=1))/matrix.notna().sum(1)), dtype='float64').fillna(0)
            # avg = pd.Series(dtype='float64')
            # for i in matrix.index:
            #     if not abs(matrix.loc[i, :].where(matrix.loc[i, :] != 0).dropna(how='all')).empty:
            #         avg[i] = gmean(abs(matrix.loc[i, :].where(matrix.loc[i, :] != 0)
            #                         .dropna(how='all')))
            # return avg.fillna(0)

    def bad_columns(self):
        """Function to select the bad columns.
        Parameters
        --------
        avg_U_col : pandas DataFrame
            Gives the geometric mean for every column in U.
        avg_F_col : pandas DataFrame
            Gives the geometric mean for every column in F.
        bad_cols : pandas DataFrame
            The geometric mean of the U and F geometric means for each column which falls
            out of the column range.
        Returns
        --------
        pandas DataFrame
            The geometric mean of the U and F geometric means for each column which falls
            out of the column range.
                """
        # Row balance F first
        if self.order == 0:
            # Geometric mean instead of regular mean
            avg_F = self.geo_mean(self.F, how='rows')
            F_bad_rows = avg_F.where((avg_F > self.range_row[1]) | ((avg_F < self.range_row[0])
                                                            & (avg_F != 0))).dropna(how='all')
            for factor in F_bad_rows.index:
                self.rf_total.loc[factor, self.order-1] = 1 / (F_bad_rows[factor])
            self.F = self.F.mul(self.rf_total.loc[:, self.order-1], axis=0)

        # Column balance U and F using their average coefficients
        # Geometric mean instead of regular mean
        avg_U_col = self.geo_mean(self.U, how='cols')
        avg_F_col = self.geo_mean(self.V, how='cols')
        bad_cols_d = pd.concat([avg_U_col, avg_F_col], axis=1).where(((avg_U_col > self.range_col[1])&
                                                                (avg_F_col > self.range_col[1])) |\
                    ((avg_U_col > self.range_col[1]) & (avg_F_col == 0)) | ((avg_U_col == 0) &
                                                                (avg_F_col > self.range_col[1])) |\
            ((avg_U_col < self.range_col[0]) & (avg_F_col < self.range_col[0]) & ((avg_U_col != 0) |
                                                                (avg_F_col != 0)))).dropna(how='all')
        bad_cols = self.geo_mean(bad_cols_d, how='rows')
        self.populate_s(bad_cols)

    def populate_s(self, bad_cols):
        """Populate the S rescaling matrix.
        Parameters
        --------
        bad_cols : pandas DataFrame
            The geometric mean of the U and F geometric means for each column which falls out of
            the column range.
        s_total : pandas DataFrame
            DataFrame to rescale the bad columns using the inverse of the geometric mean of
            the U and F geometric means for each column.

        Returns
        --------
        pandas DataFrame
            DataFrame to rescale the bad columns using the inverse of the geometric mean of
            the U and F geometric means for each bad column.
        """
        for act in bad_cols.index:
            self.s_total.loc[act, self.order] = 1 / bad_cols[act]
        self.apply_s()

    def apply_s(self):
        """ Multiply the U, V and F matrix with S. """
        self.U = self.U * self.s_total.loc[:, self.order]
        self.V = self.V * self.s_total.loc[:, self.order]
        self.F = self.F * self.s_total.loc[:, self.order]
        self.bad_rows()

    def bad_rows(self):
        """Function to select the bad rows in U and V.
        Parameters
        --------
        avg_U : pandas DataFrame
            Gives the geometric mean for every row in U.
        avg_V : pandas DataFrame
            Gives the geometric mean for every row in V.
        UV_bad_rows : pandas DataFrame
            The geometric mean of the U and V geometric means for each row which falls out of
            the row range.
        Returns
        --------
        pandas DataFrame
            The geometric mean of the U and V geometric means for each row which falls out of
            the row range.
        """
        # Geometric mean instead of regular mean
        avg_U = self.geo_mean(self.U, how='rows')
        avg_V = self.geo_mean(self.V, how='rows')
        UV_bad_rows_d = pd.concat([avg_U, avg_V], axis=1).where(((avg_U > self.range_row[1])&
                                                            (avg_V > self.range_row[1]))|\
                    ((avg_U > self.range_row[1]) & (avg_V == 0)) | ((avg_U == 0) &
                                                            (avg_V > self.range_row[1])) | \
            ((avg_U < self.range_row[0]) & (avg_V < self.range_row[0]) & ((avg_U != 0) |
                                                            (avg_V != 0)))).dropna(how='all')
        UV_bad_rows = self.geo_mean(UV_bad_rows_d, how='rows')
        self.populate_r(UV_bad_rows)

    def populate_r(self, bad_rows):
        """Populate the R rescaling matrix.
        Parameters
        --------
        bad_rows : pandas DataFrame
            The geometric mean of the U and V geometric means for each row which falls out of
            the row range.
        r_total : pandas DataFrame
            DataFrame to rescale the bad rows using the inverse of the geometric mean of
            the U and V geometric means for each row.

        Returns
        --------
        pandas DataFrame
            DataFrame to rescale the bad rows using the inverse of the geometric mean of
            the U and V geometric means for each bad row.
        """
        for prod in bad_rows.index:
            self.r_total.loc[prod, self.order] = 1 / bad_rows[prod]
        self.apply_r()

    def apply_r(self):
        """Multiply the U and V matrix with R."""
        self.U = self.U.mul(self.r_total.loc[:, self.order], axis=0)
        self.V = self.V.mul(self.r_total.loc[:, self.order], axis=0)
        self.bad_rows_F()

    def bad_rows_F(self):
        """Function to select the bad rows in F.
        Parameters
        --------
        avg_F : pandas DataFrame
            Gives the geometric mean for every row in F.
        F_bad_rows : pandas DataFrame
            The geometric mean of the rows in F for each row which falls out of the row range.
        Returns
        --------
        pandas DataFrame
            The geometric mean of the rows in F for each row which falls out of the row range.
        """
        # Geometric mean instead of arithmetic mean
        avg_F = self.geo_mean(self.F, how='rows')
        F_bad_rows = avg_F.where((avg_F > self.range_row[1]) | ((avg_F < self.range_row[0]) &
                                                                (avg_F != 0))).dropna(how='all')
        self.populate_rf(F_bad_rows)

    def populate_rf(self, bad_rows):
        """Populate the Rf rescaling matrix.
        Parameters
        --------
        bad_rows : pandas DataFrame
            The geometric mean of the rows in F for each row which falls out of the row range.
        rf_total : pandas DataFrame
            DataFrame to rescale the bad rows using the inverse of the geometric mean of
            the rows in F for each bad row.

        Returns
        --------
        pandas DataFrame
            DataFrame to rescale the bad rows using the inverse of the geometric mean of
            the rows in F for each bad row.
        """
        for factor in bad_rows.index:
            self.rf_total.loc[factor, self.order] = 1 / bad_rows[factor]
        self.apply_rf()

    def apply_rf(self):
        """Multiply the F matrix with Rf."""
        self.F = self.F.mul(self.rf_total.loc[:, self.order], axis=0)
        self.order += 1
        self.scale()

    def adapt_bounds_guesses(self, mu_bounds, mu_f_bounds, mu0, mu_f0):
        """Function to rescale the bounds and initial guess.
        Parameters
        --------
        mu_bounds : pandas DataFrame
            The bounds on the iron content for each product.
        mu_f_bounds : pandas DataFrame
            The bounds on the iron content for each elementary flow.
        mu0 : pandas DataFrame
            The initial guess of the iron content for each product.
        mu_f0 : pandas DataFrame
            The initial guess of the iron content for each elementary flow.

        Returns
        --------
        pandas DataFrame
            Rescaled bounds and initial guess.
        """
        # Adapt bounds and guesses with rescaling factors
        self.resc_fact = pd.DataFrame(1, index=self.prods, columns=['factor'])
        for i in self.r_total.index:
            for j in self.r_total.T.index:
                self.resc_fact.loc[i] *= self.r_total.loc[i, j]
        self.mu_bounds = mu_bounds.mul(1 / self.resc_fact.loc[:, 'factor'], axis=0)\
            .where(pd.notnull(mu_bounds), None)
        self.mu0 = mu0.T.mul(1 / self.resc_fact.loc[:, 'factor'], axis=0).T.fillna(0)
        self.resc_factf = pd.DataFrame(1, index=self.factors, columns=['factor'])
        for i in self.rf_total.index:
            for j in self.rf_total.T.index:
                self.resc_factf.loc[i] *= self.rf_total.loc[i, j]
        self.mu_f_bounds = mu_f_bounds.mul(1 / self.resc_factf.loc[:, 'factor'], axis=0)\
            .where(pd.notnull(mu_f_bounds), None)
        self.mu_f0 = mu_f0.T.mul(1 / self.resc_factf.loc[:, 'factor'], axis=0).T.fillna(0)

    def readapt_mu(self, mu):
        """Function to descale the iron content for each product.
        Parameters
        --------
        mu : pandas DataFrame
            The iron content for each product, as calculated by the rebalancing algorithm.

        Returns
        --------
        pandas DataFrame
            Descaled iron content for each product.
        """
        if hasattr(self, 'resc_fact'):
            pass
        else:
            self.resc_fact = pd.DataFrame(1, index=self.prods, columns=['factor'])
            for i in self.r_total.index:
                for j in self.r_total.T.index:
                    self.resc_fact.loc[i] *= self.r_total.loc[i, j]
        self.mu = mu.T.mul(self.resc_fact.loc[:, 'factor'], axis=0).T.fillna(0)

    def readapt_mu_f(self, mu_f):
        """Function to descale the iron content for each elementary flow.
        Parameters
        --------
        mu_f : pandas DataFrame
            The iron content for each elementary flow, as calculated by the
            rebalancing algorithm.

        Returns
        --------
        pandas DataFrame
            Descaled iron content for each elementary flow.
        """
        if hasattr(self, 'resc_factf'):
            pass
        else:
            self.resc_factf = pd.DataFrame(1, index=self.factors, columns=['factor'])
            for i in self.rf_total.index:
                for j in self.rf_total.T.index:
                    self.resc_factf.loc[i] *= self.rf_total.loc[i, j]
        self.mu_f = mu_f.T.mul(self.resc_factf.loc[:, 'factor'], axis=0).T.fillna(0)

    def readapt_imb(self, imb):
        """Function to descale the remaining imbalance.
        Parameters
        --------
        imb : pandas DataFrame or Series
            The imbalance, as calculated by the rebalancing algorithm.

        Returns
        --------
        pandas DataFrame
            Descaled remaining imbalance.
        """
        # imbalance only needs to be corrected for activity scaling since defined in
        # reference to mu*VmU
        self.s_total.loc[:, 'rescale'] = 1
        for factor in range(self.iterations):
            self.s_total.loc[:, 'rescale'] *= self.s_total.loc[:, factor]
        if isinstance(imb, pd.DataFrame):
            self.imb = imb.div(self.s_total.loc[:, 'rescale'], axis=1).fillna(0)
        else: # Pandas Series
            self.imb = imb.div(self.s_total.loc[:, 'rescale']).fillna(0)
