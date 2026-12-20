from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.worksheet.table import Table, TableStyleInfo


def regression_to_excel(reg, name):
    """Export a fitted regression without modifying its report frame."""
    def excel_date(value):
        if getattr(value, 'tzinfo', None) is not None:
            return pd.Timestamp(value).tz_convert('UTC').tz_localize(None)
        return value

    wb = Workbook()
    ws_chart = wb.active
    ws_chart.title = "Graphique"
    ws_data = wb.create_sheet(title="Données")

    frame = reg.df.drop(columns='intercept', level=0)
    ws_data.append([None, 'Modèle', 'Réelle', 'Variables'])
    labels = ['Modèle' if col == ('Y_hat', 'Model') else col[1] for col in frame.columns]
    ws_data.append(['Date', *labels])
    for index, *values in frame.itertuples(name=None):
        ws_data.append([excel_date(index), *values])
    last_row = ws_data.max_row
    if isinstance(frame.index, pd.DatetimeIndex):
        for row in range(3, last_row + 1):
            ws_data.cell(row, 1).number_format = 'yyyy-mm-dd'

    chart = LineChart()
    chart.title = name
    chart.style = 2
    chart.y_axis.title = ''
    chart.x_axis.title = ''
    chart.width = 30
    chart.height = 13.5

    chart.x_axis.delete = False
    chart.y_axis.delete = False

    data = Reference(ws_data, min_col=2, max_col=3, min_row=2, max_row=last_row)
    cats = Reference(ws_data, min_col=1, min_row=3, max_row=last_row)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    ws_chart.add_chart(chart, "B5")
    ws_chart['C31'] = getattr(reg, 'equation', None) or reg.getRegEquation()
    stats = {
        'début': excel_date(reg.start),
        'fin': excel_date(reg.end),
        'R2': reg.score,
        'CV-RMSE': f"{reg.cvrmse:.1%}",
    }
    ws_chart['T4'] = "Statistique"
    ws_chart['U4'] = "Valeur"
    for row, (label, value) in enumerate(stats.items(), start=5):
        ws_chart[f'T{row}'] = label
        ws_chart[f'U{row}'] = value
    table = Table(displayName="stats", ref="T4:U8")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium9", showRowStripes=True)
    ws_chart.add_table(table)

    fit = reg.reg
    rows = [('Variable', 'Coefficient', 'Valeurs P')]
    rows.extend(zip(frame['X'].columns, fit.coef_[0], fit.p[0]))
    intercept_p = fit.intercept_p.item() if fit.intercept_p is not None else None
    rows.append(('intercept', np.asarray(fit.intercept_).item(), intercept_p))
    for i, row in enumerate(rows, start=10):
        for j, value in enumerate(row, start=20):
            ws_chart.cell(row=i, column=j, value=value)

    output = Path('model_outputs') / f'{name}.xlsx'
    output.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output)
