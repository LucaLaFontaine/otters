"""Linear regression, inference and baseline reports for energy observations."""

import numpy as np
import pandas as pd
from babel.numbers import format_decimal
from scipy import stats
from sklearn.linear_model import LinearRegression as SklearnRegression

from ..vis.graph import Graph


def _align_target(X, y):
    if isinstance(X, (pd.DataFrame, pd.Series)) and isinstance(y, (pd.DataFrame, pd.Series)):
        if isinstance(X.index, pd.DatetimeIndex) or isinstance(y.index, pd.DatetimeIndex):
            if (len(X) != len(y) or not X.index.is_unique or not y.index.is_unique
                    or X.index.hasnans or not X.index.isin(y.index).all()):
                raise ValueError('X and Y must have unique, matching timestamps')
            return y.reindex(X.index)
    return y


class LinearRegression(SklearnRegression):
    """Ordinary least squares with a fitted intercept by default.

    ``t`` and ``p`` have one row per target and one column per predictor.
    ``intercept_p`` is unavailable when the intercept is fixed at zero.
    """

    def __init__(self, fit_intercept=True, copy_X=True, n_jobs=1):
        super().__init__(fit_intercept=fit_intercept, copy_X=copy_X, n_jobs=n_jobs)

    def fit(self, X, y):
        y = _align_target(X, y)
        design = np.asarray(X, dtype=float)
        if design.ndim != 2:
            raise ValueError('Expected a 2D array of predictors')
        if len(design) <= design.shape[1] + int(self.fit_intercept):
            raise ValueError('More observations than fitted parameters are required for inference')
        if self.fit_intercept:
            # Center before the fit: sklearn may overwrite X when copy_X=False.
            center = design.mean(axis=0)
            design = design - center
        super().fit(X, y)
        if self.rank_ < self.n_features_in_:
            raise ValueError('Regression design is rank deficient')
        self.df_resid_ = len(design) - self.rank_ - int(self.fit_intercept)
        target = np.asarray(y, dtype=float).reshape(len(design), -1)
        if self.fit_intercept:
            target = target - target.mean(axis=0)
        coefficients = np.atleast_2d(self.coef_)
        residual = target - design @ coefficients.T
        variance = np.sum(residual ** 2, axis=0) / self.df_resid_
        # Compute slope variances in centered coordinates, then transform the
        # intercept variance back to the original origin (x = 0).
        inverse = np.linalg.pinv(design)
        diagonal = np.sum(inverse ** 2, axis=1)
        if self.fit_intercept:
            diagonal = np.append(diagonal, 1 / len(design) + np.sum((center @ inverse) ** 2))
            coefficients = np.column_stack((coefficients, self.intercept_))
        with np.errstate(divide='ignore', invalid='ignore'):
            t = coefficients / np.sqrt(variance[:, None] * diagonal)
        p = 2 * stats.t.sf(np.abs(t), self.df_resid_)
        self.intercept_p = p[:, -1] if self.fit_intercept else None
        self.t = t[:, :self.n_features_in_]
        self.p = p[:, :self.n_features_in_]
        return self

    def score(self, X, y, sample_weight=None):
        return super().score(X, _align_target(X, y), sample_weight=_align_target(X, sample_weight))


class Models():
    def __init__(self):
        self.models = {}
        return
    def regression(self, x, y, name='', **kwargs):
        if not name:
            name = f'Regress{len(self.models)}'

        reg = Regression(x, y, name, parent=self, **kwargs)
        self.models.update({name: reg})
        return
    def tabulateModels(self):
        modelTable = {}
        for model in self.models.values():
            modelStructure = {
                model.name: {
                    'start' : model.start,
                    'end' : model.end,
                    'R2': model.score,
                    # 'CV (low confidence)': model.cv,
                    'CV-RMSE': f"{model.cvrmse:.1%}",
                    'Intercept': model.reg.intercept_,
                    'Coef(s)': ['{:,.2f}'.format(coef) for coef in model.reg.coef_[0]],
                    'P-Values': model.reg.p,
                    'N_Samples': model.y.shape[0],
                    # 'Description': model.description
                }
            }
            modelTable.update(modelStructure)
        pd.options.display.float_format = '{:,.3f}'.format
        dfModels = pd.DataFrame(modelTable)
        return dfModels
    
    # def cusum():


class Model():
    """
    The generic model object. Gets associate to a list of models and parents specific models such as the Regression object
    """
    def __init__(self, x, y, name, **kwargs):
        self.name = name

        # Default kwarg values, later updated with the passed kwargs
        options = {
            'start' : None,
            'end' : None,
            'description' : '',
            'fit_intercept' : True,  
            'copy_X': True,
            'n_jobs': 1,
            'just_baseline' : True,  
            'mapping' : {},
        }
        options.update(kwargs)

        # unpack the arguments and assign them to self.{argName}
        for arg in options.keys():
            self.__setattr__(arg, options[arg])
        self.mapping = self.mapping or {}

        self.X, self.Y = pd.DataFrame(x), pd.DataFrame(y)
        if len(self.X) != len(self.Y):
            raise ValueError('X and Y must have the same number of observations')
        if isinstance(self.X.index, pd.DatetimeIndex) or isinstance(self.Y.index, pd.DatetimeIndex):
            # Only unlabeled arrays may rely on row order when paired with a time series.
            if not isinstance(y, (pd.Series, pd.DataFrame)):
                self.Y.index = self.X.index
            if not isinstance(x, (pd.Series, pd.DataFrame)):
                self.X.index = self.Y.index
            self.Y = _align_target(self.X, self.Y)
        self.x, self.y = self.X, self.Y

class Regression(Model):
    def __init__(self, x, y, name, parent=None, **kwargs):
        self.parent = parent
        super().__init__(x, y, name, **kwargs)
        if self.Y.shape[1] != 1:
            raise ValueError('A regression report requires exactly one target')
        self.regress()
        self.getR2()
        self.getCV()
        self.getCVRMSE()
        return 
    
    def regress(self):

        mask = np.ones(len(self.X), dtype=bool)
        if self.start is not None:
            mask &= self.X.index >= self.start
        if self.end is not None:
            mask &= self.X.index <= self.end
        self.x, self.y = self.X.loc[mask], self.Y.loc[mask]
        self.reg = LinearRegression(fit_intercept=self.fit_intercept, copy_X=self.copy_X, n_jobs=self.n_jobs)
        # Keep potentially mixed numeric and text labels in the report, not in sklearn.
        self.reg.fit(self.x.to_numpy(dtype=float, copy=not self.copy_X), self.y)
    
    def getR2(self):
        r2 = self.reg.score(self.x.to_numpy(), self.y)
        self.score = 1 - (1 - r2) * (len(self.y) - 1) / self.reg.df_resid_

    def getCVRMSE(self, just_baseline=None):
        """Return root mean squared prediction error divided by the observed mean."""
        frame = self.to_frame(just_baseline=just_baseline)
        observed = frame['Y'].iloc[:, 0]
        residual = observed - frame['Y_hat'].iloc[:, 0]
        mean = observed.mean()
        self.cvrmse = np.sqrt((residual ** 2).mean()) / mean if mean else np.nan
        return self.cvrmse
    
    def stats(self):
        string = f"""
        R2: {self.score}
        CV-RMSE: {self.cvrmse}
        Intercept: {self.reg.intercept_}
        Coef(s): {self.reg.coef_}
        """.replace(' ', '')
        print(string)
        return
    
    def getCV(self):
        mean = self.y[self.y != 0].mean()
        std = self.y[self.y != 0].std()

        self.cv = (std / mean * 100).iloc[0]
        return self.cv
    
    def to_frame(self, just_baseline=None, mapping=None):
        if just_baseline is None:
            just_baseline = self.just_baseline
        X, Y = (self.x, self.y) if just_baseline else (self.X, self.Y)
        prediction = pd.DataFrame(self.reg.predict(X.to_numpy()), index=X.index, columns=['Model'])
        intercept = pd.DataFrame({'intercept': np.asarray(self.reg.intercept_).item()}, index=X.index)
        self.df = pd.concat({'Y_hat': prediction, 'Y': Y, 'X': X, 'intercept': intercept}, axis=1)
        if mapping:
            self.mapping = mapping
        if self.mapping:
            self.df = self.df.rename(columns=self.mapping, level=-1)
        return self.df

    def model_component_graph(self, mapping=None, title='Model Component Graph', just_baseline=None, **kwargs):
        df = self.to_frame(just_baseline=just_baseline, mapping=mapping).copy()
        for col, coefficient in zip(df['X'].columns, self.reg.coef_[0]):
            df['X', col] = df['X', col] * coefficient
        lp = Graph(df, title=title, **kwargs)
        lp.plot.addAreaLines(df.loc[:, (['intercept', 'X'], slice(None))].columns)
        lp.plot.addLines(df.loc[:, ('Y', slice(None))].columns, level=slice(0, 2), line=dict(width=5, color="rgba(196, 30, 58, 1)"))
        lp.plot.addLines(df.loc[:, ('Y_hat', slice(None))].columns, line=dict(width=5, color="rgba(68, 114, 96, 1)"))
        return lp
    
    def getRegEquation(self, mapping=None, language="fr_FR", grouping=True):
        """Format model terms with the requested locale, without changing process settings."""
        if mapping:
            self.mapping = mapping
        def number(value):
            mantissa, marker, exponent = f'{value:.6g}'.partition('e')
            text = format_decimal(mantissa, locale=language, group_separator=grouping,
                                  decimal_quantization=False)
            return text.replace('\u202f', ' ') + marker + exponent

        terms = [number(np.asarray(self.reg.intercept_).item())]
        for name, coefficient in zip(self.x.columns, self.reg.coef_[0]):
            terms.append(f'[{self.mapping.get(name, name)}]*{number(coefficient)}')
        self.equation = 'Modèle = ' + ' + '.join(terms)
        return self.equation
