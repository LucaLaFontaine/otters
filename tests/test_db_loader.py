from datetime import datetime
import json
import sqlite3
from unittest.mock import Mock

import pandas as pd
import pytest

from otters.wrangle import db_loader as db


def test_connection_preserves_sqlite_error(tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        db.create_conn(tmp_path / 'missing' / 'db')


@pytest.mark.parametrize('key', ['id', ['id', 'meter']])
def test_upsert_updates_only_matching_keys_without_staging(key):
    conn = sqlite3.connect(':memory:')
    conn.execute('CREATE TABLE transfer_tbl AS SELECT 42 AS sentinel')
    frame = pd.DataFrame({'id': [1, 2], 'meter': ['A', 'B'], 'value': [4, 5]})
    db.upsert(conn, 'readings', frame, primary_key=key)
    db.upsert(conn, 'readings', frame.iloc[:1].assign(value=9, unit='kWh'), primary_key=key)
    if isinstance(key, list):
        db.upsert(conn, 'readings', frame.iloc[:1].assign(meter='B'), primary_key=key)
        assert conn.execute("SELECT value FROM readings WHERE id=1 AND meter='B'").fetchone() == (4,)
    assert conn.execute("SELECT value, unit FROM readings WHERE meter='A'").fetchall() == [(9, 'kWh')]
    assert conn.execute('SELECT * FROM transfer_tbl').fetchall() == [(42,)]


def test_upsert_empty_and_failed_batches_leave_database_intact():
    conn = sqlite3.connect(':memory:')
    db.upsert(conn, 'empty', pd.DataFrame(columns=['id', 'value']))
    assert not conn.execute('SELECT name FROM sqlite_master').fetchall()
    conn.execute('CREATE TABLE transfer_tbl AS SELECT 42 AS sentinel')
    conn.execute('CREATE TABLE readings (id INTEGER PRIMARY KEY, value REAL CHECK (value >= 0))')
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        db.upsert(conn, 'readings', pd.DataFrame({'id': [1, 2], 'value': [5, -1]}))
    assert not conn.execute('SELECT * FROM readings').fetchall()
    assert conn.execute('SELECT * FROM transfer_tbl').fetchall() == [(42,)]


@pytest.mark.parametrize('indexed', [False, True, 'both'])
def test_load_appends_one_readable_timestamp(indexed):
    conn = sqlite3.connect(':memory:')
    times = pd.date_range('2025-02-03 14:30:01', periods=2, freq='s')
    frame = pd.DataFrame({'Timestamp': times, 'value': [3, 5]})
    if indexed:
        frame = frame.set_index('Timestamp', drop=indexed is True)
    db.load(conn, 'readings', frame.iloc[:1])
    db.load(conn, 'readings', frame.iloc[1:])
    assert [c[1] for c in conn.execute('PRAGMA table_info(readings)')] == ['Timestamp', 'value']
    assert conn.execute('SELECT datetime(Timestamp) FROM readings ORDER BY value').fetchall() == [
        ('2025-02-03 14:30:01',), ('2025-02-03 14:30:02',)
    ]


@pytest.fixture
def weather(monkeypatch):
    def mock_response(**params):
        response = db.requests.Response()
        response.status_code = 200
        response._content = json.dumps({'properties': {'parameter': params}}).encode()
        get = Mock(return_value=response)
        monkeypatch.setattr(db.requests, 'get', get)
        return get

    return mock_response


@pytest.mark.parametrize('units, freezing', [('C', 0), ('F', 32)])
def test_weather_masks_missing_values_before_conversion(weather, units, freezing):
    samples = {'20250501': -999, '20250502': 0}
    weather(T2M=samples, RH2M=samples)
    result = db.getNasaWeather(coords=[45, -75], units=units)
    assert result.iloc[0].isna().all()
    assert result.iloc[1].to_dict() == {'RH2M': 0, f'Temp ({units})': freezing}


def test_humidity_only_by_plant(tmp_path, weather):
    path = tmp_path / 'sites.db'
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE plants AS SELECT 'plant A' AS plant, 45 AS latitude, -75 AS longitude")
    conn.close()
    get = weather(RH2M={'2025050100': 30})
    result = db.getNasaWeather('plant A', db_loc=path, type='Hourly', params=['RH2M'])
    assert result.loc['2025-05-01 00:00', 'RH2M'] == 30
    assert 'longitude=-75&latitude=45' in get.call_args.kwargs['url']
    with pytest.raises(ValueError, match='unknown'):
        db.getNasaWeather('unknown', db_loc=path)
    assert get.call_count == 1


def test_default_weather_dates_follow_clock(weather, monkeypatch):
    get = weather(T2M={'20250101': 0})
    clock = Mock()
    clock.today.side_effect = [datetime(2025, 3, 31, 23), datetime(2025, 4, 1)]
    monkeypatch.setattr(db, 'datetime', clock)
    for expected in ('20250331', '20250401'):
        db.getNasaWeather(coords=[45, -75])
        assert f'end={expected}' in get.call_args.kwargs['url']
    db.getNasaWeather(coords=[45, -75], dates=[datetime(2020, 1, 1), datetime(2020, 2, 1)])
    assert 'start=20200101&end=20200201' in get.call_args.kwargs['url']
