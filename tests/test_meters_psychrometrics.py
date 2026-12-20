from unittest.mock import patch

import pandas as pd
import pytest

from otters.model.VirtualMeter import VirtualMeter
from otters.wrangle import psychrometrics


def test_clean_meter_labels_preserves_periods_and_original_frame():
    df = pd.DataFrame({"Site - AHU.01 - Outside Air Temperature": [12],
                       "Site - AHU.02 - Fan Running": [1]})
    original = df.copy()
    meter = VirtualMeter(df)
    meter.cleanColNamesEMS(filterWords=["Fan "])

    assert list(meter.df.columns) == ["AHU.01 - OAT", "AHU.02 - On"]
    pd.testing.assert_frame_equal(df, original)


@pytest.mark.parametrize("padding, number", [(False, "1"), (True, "01"), (3, "001")])
def test_meter_matching_respects_digit_padding(padding, number):
    df = pd.DataFrame({"AHU 1 Temp": [1], "AHU 01 Temp": [2], "AHU 001 Temp": [3]})
    entities = VirtualMeter(df).splitEntities([{"id": "ahu * ", "maxNum": 2}], paddingDigits=padding)
    entity, = entities
    pd.testing.assert_frame_equal(entity, df[[f"AHU {number} Temp"]])


@pytest.fixture
def psychro():
    # Switching units also rebinds the compiled functions when Numba is present.
    with patch.dict(vars(psychrometrics)):
        yield psychrometrics


def test_dew_point_cannot_exceed_dry_bulb(psychro):
    psychro.SetUnitSystem(psychro.SI)
    with pytest.raises(ValueError, match="Dew point temperature is above dry bulb"):
        psychro.CalcPsychrometricsFromTDewPoint(20.0, 25.0, 101325.0)

    result = psychro.CalcPsychrometricsFromTDewPoint(20.0, 20.0, 101325.0)
    assert result[1] == pytest.approx(20.0)
    assert result[2] == pytest.approx(1.0)


def test_unit_system_getter_stays_scalar(psychro):
    if psychro.has_numba:
        assert "GetUnitSystem" not in dict(psychro.func_list)
    for units in (psychro.SI, psychro.IP):
        psychro.SetUnitSystem(units)
        assert psychro.GetUnitSystem() is units
