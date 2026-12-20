import locale

import numpy as np
import pandas as pd
import pytest
from openpyxl import load_workbook

from otters.drive.excel import regression_to_excel
from otters.model.Regression import Regression


def test_equation_formats_locally(monkeypatch):
    x = pd.DataFrame({'X1': np.arange(6)})
    model = Regression(x, 1234.5 + 1.25 * x['X1'], 'example', mapping=None)
    monkeypatch.setattr(locale, 'setlocale', lambda *_: pytest.fail('Changed the process locale'))
    assert '1 234,5 + [X1]*1,25' in model.getRegEquation()
    assert '1234.5 + [heat]*1.25' in model.getRegEquation({'X1': 'heat'}, language='en_US', grouping=False)


@pytest.mark.parametrize('intercept', [True, False])
def test_repeatable_workbook_preserves_labels_statistics_and_all_observations(tmp_path, monkeypatch, intercept):
    monkeypatch.chdir(tmp_path)
    index = pd.date_range('2025-02-01', periods=12, tz='UTC')
    values = np.arange(12)
    x = pd.DataFrame({'Year': values, 'TX_1': values % 2, 7: values ** 2}, index=index)
    y = pd.Series(12 + values + (values % 3), index=index, name='XY usage')
    model = Regression(x, y, 'usage', start=index[0], end=index[-1], fit_intercept=intercept)
    original = model.df.copy(deep=True)

    for _ in range(2):
        regression_to_excel(model, 'usage')
        pd.testing.assert_frame_equal(model.df, original)
    book = load_workbook(tmp_path / 'model_outputs' / 'usage.xlsx')
    chart, data = book.worksheets
    assert data.max_row == 14 and data.max_column == 6
    assert data['C2'].value == 'XY usage'
    assert data['A14'].number_format == 'yyyy-mm-dd'
    assert data['A14'].value == index[-1].tz_localize(None)
    assert data['C14'].value == y.iloc[-1]
    assert len(chart._charts[0].series) == 2
    for column, series in zip('BC', chart._charts[0].series):
        assert series.val.numRef.f.endswith(f'${column}$3:${column}$14')
        assert series.cat.numRef.f.endswith('$A$3:$A$14')
        assert series.tx.strRef.f.split('!')[-1].replace('$', '') == f'{column}2'
    assert [chart[f'T{i}'].value for i in range(11, 15)] == ['Year', 'TX_1', 7, 'intercept']
    assert '[Year]' in chart['C31'].value and '[TX_1]' in chart['C31'].value
    if intercept:
        assert chart['V14'].value == pytest.approx(model.reg.intercept_p.item(), abs=1e-20)
    else:
        assert chart['U14'].value == 0 and chart['V14'].value is None
    book.close()
