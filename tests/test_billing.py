from unittest.mock import MagicMock, Mock

import pandas as pd
import pytest

from otters.wrangle import file_loader
from otters.wrangle.time_tools import resample_irregular_monthly_events


def test_exclusive_bill_stops_before_end_date():
    bills = pd.DataFrame({
        "De": [pd.Timestamp("2024-01-01")], "À": [pd.Timestamp("2024-01-03")], "kWh": [20],
    })
    monthly = resample_irregular_monthly_events(bills, event_dates_inclusive=False)
    assert monthly.loc["2024-01-01", ["Days", "kWh"]].tolist() == [2, 20]


def test_meters_share_boundaries_without_filling_gaps_or_counting_days_twice():
    bills = pd.DataFrame({
        "De": pd.to_datetime(["2024-01-03", "2024-01-01", "2024-01-01", "2024-03-06"]),
        "À": pd.to_datetime(["2024-01-05", "2024-01-03", "2024-01-05", "2024-03-08"]),
        "meter A": [60, 20, None, None],
        "meter B": [None, None, 100, 10],
    })
    monthly = resample_irregular_monthly_events(bills, event_dates_inclusive=False)
    assert monthly.index.tolist() == [pd.Timestamp("2024-01-01"), pd.Timestamp("2024-03-01")]
    assert monthly["Days"].tolist() == [4, 2]
    assert monthly["meter A"].iloc[0] == 80
    assert pd.isna(monthly["meter A"].iloc[1])
    assert monthly["meter B"].tolist() == [100, 10]


def test_inclusive_shared_days_and_same_day_bill():
    bills = pd.DataFrame({
        "from": pd.to_datetime(["2024-01-30", "2024-01-31", "2024-02-01"]),
        "to": pd.to_datetime(["2024-01-31", "2024-02-01", "2024-02-01"]),
        "kWh": [10, 16, 2],
    })
    monthly = resample_irregular_monthly_events(bills, "from", "to", "days")
    assert monthly["days"].tolist() == [2, 1]
    assert monthly["kWh"].tolist() == [18, 10]


@pytest.mark.parametrize("end, inclusive", [
    ("2024-01-02 12:00", False), ("2024-01-02 11:00", True),
    ("2024-01-01", True), ("2024-01-01", False), (None, True),
])
def test_invalid_billing_period(end, inclusive):
    bills = pd.DataFrame({
        "De": [pd.Timestamp("2024-01-02 12:00")], "À": pd.to_datetime([end]), "kWh": [20],
    })
    with pytest.raises(ValueError, match="period|day|duration"):
        resample_irregular_monthly_events(bills, event_dates_inclusive=inclusive)


@pytest.mark.parametrize("reader, row, quantity, cost", [
    (file_loader.get_table_gaz, {
        "Période du": "30 JA 2024", "au": "03 FE 2024", "Volume (m3)": "100,0 R",
        "Montant* ($)": "25,00",
    }, "Volume (m3)", "Montant* ($)"),
    (file_loader.get_table_tarif_M, {
        "Du": "2024-01-30", "Au": "2024-02-03", "kWh": "100", "Moyenne (kWh/j)": "20",
        "Puissance facturée (kW)": "12", "Temp. ext. moyenne °C": "4",
        "Montant (taxes comprises) $": "25,00",
    }, "kWh", "Montant (taxes comprises) $"),
    (file_loader.get_table_tarif_M, {
        "Du": "2024 01 30", "Au": "2024 02 03", "kWh": 100, "Moyenne (kWh/j)": 20,
        "Puissance facturée (kW)": 12, "Temp. ext. moyenne °C": 4,
        "Montant (taxes comprises) $": 25,
    }, "kWh", "Montant (taxes comprises) $"),
])
@pytest.mark.parametrize('identifier', [int, str])
def test_pdf_prorates_only_usage_and_cost(monkeypatch, reader, row, quantity, cost, identifier):
    doc = MagicMock(page_count=1)
    doc[0].search_for.return_value = [(0, 0, 10, 10)]
    monkeypatch.setattr(file_loader.pymupdf, "open", Mock(return_value=doc))
    meter = pd.DataFrame([[identifier(123)]])
    invoice = pd.DataFrame([[identifier(456), ""]], columns=["invoice", identifier(456)])
    header = pd.DataFrame([[""] * len(row)], columns=list(row))
    tables = [[meter], [invoice], [header], [pd.DataFrame([row])]]
    monkeypatch.setattr(file_loader.tabula, "read_pdf", Mock(side_effect=tables * 2))

    raw = reader("bill.pdf")
    monthly = reader("bill.pdf", resample=True)
    assert monthly.index.tolist() == [pd.Timestamp('2024-01-01'), pd.Timestamp('2024-02-01')]
    assert monthly["Jours"].tolist() == [2, 3]
    assert monthly[quantity].tolist() == pytest.approx([40, 60])
    assert monthly[cost].tolist() == pytest.approx([10, 15])
    assert monthly["meter_number"].tolist() == [123, 123]
    assert monthly["invoice_number"].tolist() == [456, 456]
    if quantity == "kWh":
        non_additive = {"Moyenne (kWh/j)", "Puissance facturée (kW)", "Temp. ext. moyenne °C"}
        assert non_additive.issubset(raw.columns)
        assert non_additive.isdisjoint(monthly.columns)


@pytest.mark.parametrize("reader", [file_loader.get_table_gaz, file_loader.get_table_tarif_M])
def test_missing_pdf_identifiers_name_the_file(monkeypatch, reader):
    doc = MagicMock(page_count=1)
    doc[0].search_for.return_value = []
    monkeypatch.setattr(file_loader.pymupdf, "open", Mock(return_value=doc))
    with pytest.warns(UserWarning) as warnings:
        reader("missing.pdf")
    assert len(warnings) == 2
    assert all("missing.pdf" in str(w.message) for w in warnings)


@pytest.mark.parametrize("resample", [False, True])
@pytest.mark.parametrize("date_format", [None, "%m/%d/%Y %H:%M:%S"])
def test_supplier_sheets_and_exclusive_end_dates(tmp_path, resample, date_format):
    path = tmp_path / "bills.xlsx"
    bills = pd.DataFrame({
        "Fournisseur": ["Énergir", "Hydro", "Hydro", "Hydro"],
        "# Compteur": [1, 2, 3, 2], "Consommation": [20, 10, 25, 5],
        "Coût Hors Taxe": [5, 2, 4, 1], "Puissance Facturée": [8, 12, 9, 12],
    })
    fmt = date_format or "%d/%m/%Y %H:%M:%S"
    start = pd.Timestamp("2024-02-01")
    bills["De"] = start.strftime(fmt)
    bills["À"] = pd.Timestamp("2024-02-03").strftime(fmt)
    bills.to_excel(path, index=False)
    file_loader.create_sheets_for_each_energy_type(path, resample=resample, format=date_format)

    sheets = pd.read_excel(path, sheet_name=None)
    expected = {"Sheet1", "Énergir", "Hydro"}
    if resample:
        expected.update({"Énergir- resampled", "Hydro- resampled"})
        assert sheets["Énergir- resampled"].to_dict("records") == [{
            "De": start, "Days": 2, "Consommation-1": 20, "Coût Hors Taxe-1": 5,
        }]
        assert sheets["Hydro- resampled"].to_dict("records") == [{
            "De": start, "Days": 2, "Consommation-2": 15, "Consommation-3": 25,
            "Coût Hors Taxe-2": 3, "Coût Hors Taxe-3": 4,
        }]
    assert set(sheets) == expected
    for supplier in ("Énergir", "Hydro"):
        assert sheets[supplier]["De"].iloc[0] == start
        assert any(c.startswith("Puissance Facturée") for c in sheets[supplier].columns)


def test_split_workbook_preserves_comma_formatted_amounts(tmp_path):
    path = tmp_path / 'decimal.xlsx'
    pd.DataFrame({
        'De': ['01/01/2024 00:00:00'], 'À': ['04/01/2024 00:00:00'], 'Fournisseur': ['Other'],
        '# Compteur': [42], 'Consommation': ['1 234,50'], 'Coût Hors Taxe': ['18,75'],
    }).to_excel(path, index=False)
    file_loader.create_sheets_for_each_energy_type(path, resample=True)
    monthly = pd.read_excel(path, sheet_name='Other- resampled')
    assert monthly['Consommation-42'].tolist() == [1234.5]
    assert monthly['Coût Hors Taxe-42'].tolist() == [18.75]
