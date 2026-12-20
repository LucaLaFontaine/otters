import numpy as np
import pandas as pd
import pytest
from scipy.stats import linregress, t
from sklearn.linear_model import LinearRegression as SklearnRegression

from otters.model.Regression import LinearRegression, Regression


@pytest.fixture
def observations():
    index = pd.date_range('2025-01-01', periods=12)
    x = pd.DataFrame({'temperature': np.arange(12)}, index=index)
    y = 7 + 1.5 * x['temperature'] + np.array([0, 1, 0, -1] * 3)
    return x, y.rename('kW')


@pytest.mark.parametrize('one_dimensional', [True, False])
def test_fit_options_and_target_shapes(observations, one_dimensional):
    x, y = observations
    target = y.to_numpy() if one_dimensional else y.to_frame()
    estimator = LinearRegression(fit_intercept=False, copy_X=False, n_jobs=2).fit(x, target)
    expected = SklearnRegression(fit_intercept=False).fit(x, target)
    assert estimator.fit_intercept is False and estimator.copy_X is False and estimator.n_jobs == 2
    np.testing.assert_allclose(estimator.predict(x), expected.predict(x))
    assert estimator.intercept_ == 0
    assert estimator.p.shape == estimator.t.shape == (1, 1)
    model = Regression(x, target, 'test', fit_intercept=False)
    assert model.df.index.equals(x.index)
    assert (model.df['intercept'] == 0).all().all()
    np.testing.assert_allclose(model.df['Y_hat']['Model'], expected.predict(x).ravel())


def test_statistics_account_for_intercept_and_translation(observations):
    x, y = observations
    expected = linregress(x.iloc[:, 0], y)
    for offset in [0, 300, 1_000_000_000]:
        model = LinearRegression().fit(x + offset, y.to_frame())
        assert model.p[0, 0] == pytest.approx(expected.pvalue, rel=1e-8, abs=1e-20)
        assert model.t[0, 0] == pytest.approx(expected.slope / expected.stderr)
        shifted = linregress(x.iloc[:, 0] + offset, y)
        p = 2 * t.sf(abs(shifted.intercept / shifted.intercept_stderr), len(y) - 2)
        assert model.intercept_p[0] == pytest.approx(p, rel=1e-8, abs=1e-20)
    model = Regression(x, y, 'test')
    assert model.score == pytest.approx(1 - (1 - expected.rvalue ** 2) * 11 / 10)
    assert model.getCV() == pytest.approx(Regression(x, y.rename(None), 'anonymous').getCV())


def test_unidentifiable_designs_fail_explicitly(observations):
    x, y = observations
    with pytest.raises(ValueError, match='rank'):
        LinearRegression().fit(x.assign(copy=x.iloc[:, 0] * 2), y)
    with pytest.raises(ValueError, match='observations'):
        LinearRegression().fit(x.iloc[:2], y.iloc[:2])


def test_response_is_paired_by_timestamp_not_row_order(observations):
    x, y = observations
    result = Regression(x, y.iloc[::-1], 'reordered')
    pd.testing.assert_series_equal(result.Y.iloc[:, 0], y)
    assert result.reg.coef_.item() == pytest.approx(linregress(x.iloc[:, 0], y).slope)
    with pytest.raises(ValueError, match='index|timestamp'):
        Regression(x, y.shift(1, freq='D'), 'wrong dates')
    with pytest.raises(ValueError, match='index|timestamp'):
        Regression(x, pd.concat([y.iloc[:11], y.iloc[:1]]), 'repeated dates')


def test_standalone_estimator_pairs_observations_for_fit_and_scoring(observations):
    x, y = observations
    reversed_y = y.iloc[::-1]
    fit = LinearRegression().fit(x, reversed_y)
    assert fit.coef_.item() == pytest.approx(linregress(x.iloc[:, 0], y).slope)
    assert fit.score(x, reversed_y) == pytest.approx(fit.score(x, y))
    with pytest.raises(ValueError, match='timestamp'):
        LinearRegression().fit(x, y.shift(1, freq='D'))


@pytest.mark.parametrize('start,end', [(2, None), (None, 8), (2, 8)])
def test_baseline_selection_for_fitting_frames_and_graphs(observations, start, end):
    x, y = observations
    options = {k: x.index[i] for k, i in [('start', start), ('end', end)] if i is not None}
    model = Regression(x, y, 'test', **options)
    baseline = x.index[start:None if end is None else end + 1]
    assert model.x.index.equals(baseline) and model.y.index.equals(baseline)
    assert model.to_frame().index.equals(baseline)
    for option, dates in [(False, x.index), (True, baseline), (None, baseline)]:
        graph = model.model_component_graph(just_baseline=option)
        assert graph.df.index.equals(dates)
        assert all(len(trace.x) == len(dates) for trace in graph.plot.fig.data)
    full = Regression(x, y, 'all', just_baseline=False, **options)
    assert full.to_frame().index.equals(x.index)
    assert full.model_component_graph().df.index.equals(x.index)


def test_cvrmse_counts_constant_bias_outside_training_period(observations):
    x, _ = observations
    y = (2 * x.iloc[:, 0] + 10).rename('kW')
    y.iloc[6:] += 5
    model = Regression(x, y, 'test', end=x.index[5])
    assert model.getCVRMSE(just_baseline=True) == pytest.approx(0, abs=1e-12)
    assert model.getCVRMSE(just_baseline=False) == pytest.approx(np.sqrt(6 * 25 / 12) / y.mean())
