from datetime import date

import pandas as pd
import pytest

from otters.wrangle import time_tools as time, wrangler
from otters.wrangle.time_tools import str2dt


def test_str2dt_cols_are_strings():
    df = pd.DataFrame({1: [1, 2, 3], None: [4, 5, 6], 'C': [7, 8, 9]})
    # df['time'] = ['2021-01-01 00:00:00', '2021-01-01 01:00:00', '2021-01-01 02:00:00']
    df['Time'] = ['2021-01-01 00:00:00', '2021-01-01 01:00:00', '2021-01-01 02:00:00']
    
    df = str2dt(df)
    for col in df.columns:
        assert type(col) == str


def test_existing_timestamp_and_measurement_are_both_preserved():
    index = pd.date_range('2025-01-01', periods=2, tz='UTC', name='old')
    frame = pd.DataFrame({'Timestamp': [1, 2]}, index=index)
    pd.testing.assert_frame_equal(str2dt(frame), frame.rename_axis('Timestamp'))
    result = str2dt(frame.reset_index(), timeCol='Old', drop=False)
    assert result.index.equals(index)
    assert result.to_dict('list') == {'index': [0, 1], 'Timestamp': [1, 2]}
    assert frame.index.name == 'old'


def test_explicit_time_column_can_replace_index_without_overwriting_data():
    frame = pd.DataFrame({'start': ['2024-04-05'], 'kW': [9]}, index=pd.Index([8], name='id'))
    result = str2dt(frame, timeCol='start', index_name='kW')
    assert result.index.name == 'kW'
    assert result.loc['2024-04-05', 'kW'] == 9
    assert 'id' not in result.columns


def test_single_times_and_gaps():
    series = pd.Series([930], index=[4])
    assert time.time2timedelta(series).loc[4] == pd.Timedelta(hours=9, minutes=30)
    assert time.time2timedelta(pd.DataFrame({'t': [30, None]})).tolist() == [pd.Timedelta(minutes=30), pd.NaT]
    pd.testing.assert_series_equal(wrangler.gapAndIsland(series)[0], series)
    assert [x.tolist() for x in wrangler.gapAndIsland(pd.DataFrame({'t': [1, 1, 0]}))] == [[1, 1], [0]]


def test_weekday_anchor_precedes_today(monkeypatch):
    class Tuesday(date):
        @classmethod
        def today(cls):
            return cls(2025, 1, 14)

    monkeypatch.setattr(time, 'date', Tuesday)
    readings = pd.Series(1, index=pd.date_range('2025-01-01', '2025-01-14', freq='h'))
    assert time.getLastNWeeks(readings, 1, weekday=6, hour=9).index[0] == pd.Timestamp('2025-01-05 09:00')
    assert time.getLastNWeeks(readings, 0, weekday=6).index[0] == pd.Timestamp('2025-01-12')


@pytest.mark.parametrize('offsets, expected', [([0, 3, 6], 3), ([0, 2, 5], 2)])
def test_merge_threshold_is_used_for_every_gap(offsets, expected):
    hours = pd.date_range('2025', periods=8, freq='h')
    events = [[hours[i], hours[i + 1]] for i in offsets]
    assert len(wrangler.mergeCloseEvents(events, mergeWithinHours=1)) == expected


def test_merge_keeps_first_valid_per_timestamp_and_column():
    left = pd.DataFrame({'a': [0, 9, None], 'b': [3, 4, 5]}, index=[1, 0, 2])
    right = pd.Series([2, 6, 1], name='a')
    result = wrangler.merge_dfs([left, right])
    assert result.to_dict('list') == {'a': [9, 0, 1], 'b': [4, 3, 5]}
    duplicated = pd.concat([left.sort_index(), right], axis=1)
    pd.testing.assert_frame_equal(wrangler.merge_df_cols(duplicated), result, check_dtype=False)


def test_find_strs_ignores_missing_and_numeric_values():
    assert wrangler.find_strs(pd.Series([1, 2])) == []
    assert wrangler.find_strs(pd.Series([1, 'bad', '2', None, 'bad'])) == ['bad']
