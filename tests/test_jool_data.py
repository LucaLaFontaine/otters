from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import Mock

import pandas as pd
import psycopg2
import pytest

from otters.drive import connectors
from otters.model import jool_data as db


@pytest.fixture(scope='module')
def postgres(tmp_path_factory):
    pgserver = pytest.importorskip('pgserver')
    with pgserver.get_server(tmp_path_factory.mktemp('postgres')) as server:
        yield server.get_uri()


@pytest.fixture
def conn(postgres):
    with closing(psycopg2.connect(postgres)) as connection:
        with connection, connection.cursor() as cur:
            cur.execute("""
                SET TIME ZONE 'America/Toronto';
                CREATE TEMP TABLE equipment (equipmentid serial PRIMARY KEY, reference text UNIQUE,
                                             name text, parent int);
                CREATE TEMP TABLE equipmentconnections (equipment int, equipment_connection int,
                                                       UNIQUE(equipment, equipment_connection));
                CREATE TEMP TABLE datastreams (datastreamid serial PRIMARY KEY, name text,
                                               equipment int, unit text, UNIQUE(name, equipment));
                CREATE TEMP TABLE timedatavalues (timestamp timestamptz, value float CHECK (value >= 0),
                                                   data_stream int, superseded_at timestamptz);
                CREATE UNIQUE INDEX ON timedatavalues (data_stream, "timestamp") WHERE superseded_at IS NULL;
                INSERT INTO equipment (reference) VALUES ('A'), ('B');
                INSERT INTO datastreams (name, equipment) VALUES ('power', 2);
                INSERT INTO timedatavalues VALUES ('2025-11-02 05:30Z', 99, 1);
            """)
        yield connection


def test_database_password_has_no_embedded_default(monkeypatch):
    connect = Mock()
    monkeypatch.setattr(db.psycopg2, 'connect', connect)
    db.jool_db_conn()
    assert connect.call_args.kwargs.get('password') is None
    db.jool_db_conn(password='explicit-test-setting')
    assert connect.call_args.kwargs['password'] == 'explicit-test-setting'


@pytest.fixture
def client(monkeypatch):
    post = Mock()
    monkeypatch.setattr(connectors.requests, 'post', post)
    post.return_value.status_code = 200
    table = {
        'columns': [{'reference': name} for name in (
            'RAWDATA.LOCAL_TIME_STAMP', 'RAWDATA.VALUE', 'CHANNEL.REFERENCE', 'CHANNEL.CNL_DAC_UNIT'
        )],
        'rows': [['2025-11-02T05:30:00Z', 1, 'power', 'kW'],
                 ['2025-11-02T06:30:00Z', 2, 'power', 'kW']],
    }
    post.return_value.json.return_value = {'tables': [table]}
    jool = connectors.JoolConnector(config={'api_url': 'https://example.invalid', 'dataset': '/readings',
                                            'timezone': 'America/Toronto'})
    monkeypatch.setattr(jool, 'get_bearer_auth', Mock(return_value='test'))
    return jool, post, table['rows']


def test_pivot_preserves_instants_but_rejects_real_duplicates(client):
    jool, _, rows = client
    data = {'selection': ['A']}
    result = jool.data_call(data, 'test', jool.config)
    assert result['power'].tolist() == [1, 2]
    assert result.index.tz_convert('UTC').hour.tolist() == [5, 6]
    assert result.index.tz_convert('America/Toronto').hour.tolist() == [1, 1]
    rows.append(rows[0])
    with pytest.raises(ValueError, match='duplicate'):
        jool.data_call(data, 'test', jool.config)


def test_request_bounds_are_real_utc_instants(client):
    jool, post, _ = client
    result = jool.get_reference_data('A', datetime(2025, 7, 1, 12, 15, 30),
                                     pd.Timestamp('2025-07-01 18:20:00+01:00'))
    assert post.call_args.kwargs['json'] == {
        'selection': ['A'], 'from': '2025-07-01T16:15:30.000Z', 'to': '2025-07-01T17:20:00.000Z'
    }
    assert str(result.index.tz) == 'UTC'
    with pytest.raises(ValueError, match='ambiguous'):
        jool.get_reference_data('A', datetime(2025, 11, 2, 1, 30))
    assert post.call_count == 1


@pytest.mark.parametrize('cls', [connectors.JoolConnector, connectors.JoolConnectorV2])
def test_default_window_is_a_year_in_utc(client, monkeypatch, cls):
    base, post, _ = client
    jool = cls(config=base.config)
    monkeypatch.setattr(jool, 'get_bearer_auth', base.get_bearer_auth)
    clock = Mock()
    clock.now.return_value = datetime(2025, 7, 3, 16, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(connectors, 'datetime', clock)
    jool.get_reference_data('A')
    assert post.call_args.kwargs['json'] == {
        'selection': ['A'], 'from': '2024-07-03T16:00:00.000Z', 'to': '2025-07-03T16:00:00.000Z'
    }


def test_import_rolls_back_and_retries_without_crossing_meters(conn, client):
    jool, post, rows = client
    rows.append(['2025-11-02T05:30:00Z', -1, 'flow', 'm3'])
    with pytest.raises(psycopg2.errors.CheckViolation):
        db.update_equipment_data(conn, 'A', jool, jool.config)
    with conn.cursor() as cur:
        cur.execute('SELECT value FROM timedatavalues')
        assert cur.fetchall() == [(99,)]
        cur.execute('SELECT COUNT(*) FROM datastreams WHERE equipment=1')
        assert cur.fetchone() == (0,)

    rows[-1][1] = 3
    db.update_equipment_data(conn, 'A', jool, jool.config)
    assert db.get_stream_max_date(conn, 'A') == datetime(2025, 11, 2, 5, 30, tzinfo=timezone.utc)
    db.update_equipment_data(conn, 'A', jool, jool.config)
    assert post.call_args.kwargs['json']['from'] == '2025-11-02T05:30:00.000Z'
    readings = db.get_equipment_data(conn, 'A', '2025-11-02 05:00Z', '2025-11-02 07:00Z')
    assert str(readings.index.tz) == 'UTC'
    assert readings['power'].tolist() == [1, 2]
    with conn.cursor() as cur:
        cur.execute('''SELECT equipment, name, value FROM timedatavalues t JOIN datastreams d
                       ON d.datastreamid=t.data_stream ORDER BY equipment, name, timestamp''')
        assert cur.fetchall() == [(1, 'flow', 3), (1, 'power', 1), (1, 'power', 2), (2, 'power', 99)]
        cur.execute("INSERT INTO datastreams (name, equipment) VALUES ('empty', 1)")
        assert db.get_stream_max_date(conn, 'A').year == 2000


def test_import_does_not_reinterpret_legacy_local_timestamps(conn, client):
    jool, post, _ = client
    with conn, conn.cursor() as cur:
        cur.execute('ALTER TABLE timedatavalues ALTER COLUMN timestamp TYPE timestamp without time zone')
    with pytest.raises(ValueError, match='time zone'):
        db.update_equipment_data(conn, 'A', jool, jool.config)
    post.assert_not_called()


def test_import_rejects_readings_for_a_different_reference(conn, client):
    jool, post, rows = client
    post.return_value.json.return_value['tables'][0]['columns'].append({'reference': 'METER.REFERENCE'})
    for row in rows:
        row.append('B')
    with pytest.raises(ValueError, match='meter'):
        db.update_equipment_data(conn, 'A', jool, jool.config)


def test_import_conflicts_only_with_current_rows(conn, client):
    jool, _, _ = client
    with conn, conn.cursor() as cur:
        cur.execute("INSERT INTO datastreams (name, equipment) VALUES ('power', 1) RETURNING datastreamid")
        stream, = cur.fetchone()
        cur.execute("INSERT INTO timedatavalues VALUES (%s, 50, %s, NULL), (%s, 60, %s, %s)",
                    ('2025-11-02 05:30Z', stream, '2025-11-02 05:30Z', stream, '2025-11-02 06:00Z'))
    db.update_equipment_data(conn, 'A', jool, jool.config,
                             start_date=datetime(2025, 11, 2, 4, 0, tzinfo=timezone.utc))
    with conn.cursor() as cur:
        cur.execute('''SELECT value, superseded_at IS NULL FROM timedatavalues
                       WHERE data_stream = %s ORDER BY value''', (stream,))
        assert cur.fetchall() == [(1, True), (2, True), (60, False)]


def test_import_rejects_unknown_reference_before_calling_the_api(conn, client):
    jool, post, _ = client
    with pytest.raises(RuntimeError, match='equipment row'):
        db.update_equipment_data(conn, 'Z', jool, jool.config)
    post.assert_not_called()


@pytest.mark.parametrize('complete', [True, False])
def test_equipment_csv_handling(conn, monkeypatch, complete):
    frame = pd.DataFrame({'REFERENCE': ['C', 'D', 'E'], 'NAME': ['Fan', 'Pump', 'Coil' if complete else None],
                          'ATTACHED_SYSTEM': ['A', 'B', 'A' if complete else None]})
    monkeypatch.setattr(db, 'open_equipment_csv', lambda: frame.copy())
    db.update_equipment_from_csv(conn)
    db.update_equipment_connections(conn)
    with conn.cursor() as cur:
        cur.execute('SELECT name FROM equipment WHERE name IS NOT NULL ORDER BY reference')
        assert cur.fetchall() == [('Fan',), ('Pump',)] + ([('Coil',)] if complete else [])
    assert db.get_list_connections(conn, 'C') == ['A']
    assert db.get_list_connections(conn, 'E') == (['A'] if complete else [])


def test_leaf_with_multiple_parents_is_rejected():
    frame = pd.DataFrame({'REFERENCE': ['A', 'A'], 'PARENT_CHILD': ['C', 'C'], 'ATTACHED_SYSTEM': None})
    assert len(db.change_children_to_parents(frame)) == 1
    frame.loc[1, 'REFERENCE'] = 'B'
    with pytest.raises(ValueError, match='multiple parents'):
        db.change_children_to_parents(frame)


def test_database_traversal_and_relationship_flags(conn):
    with conn, conn.cursor() as cur:
        cur.execute("""
            INSERT INTO equipment (reference, parent) VALUES ('C', 2), ('D', NULL);
            UPDATE equipment SET parent=1 WHERE reference='B';
            UPDATE equipment SET parent=3 WHERE reference='A';
            INSERT INTO equipmentconnections VALUES (1, 4);
        """)
    assert db.get_all_children(conn, 'A', recursive=True)['children'] == ['B', 'C']
    assert db.get_all_connections(conn, 'A', recursive=True) == {'children': ['B', 'C'], 'attached': ['D']}
    assert db.get_list_connections(conn, 'A', children=False, attachments=False) == []
    assert db.get_list_connections(conn, 'A', children=False) == ['D']
    assert db.get_list_connections(conn, 'A', attachments=False) == ['B']
    assert set(db.get_list_connections(conn, 'A')) == {'B', 'D'}


def test_dataframe_traversal_visits_each_meter_once():
    frame = pd.DataFrame({'METER.REFERENCE': ['A', 'B', 'C', 'A', 'D', 'C'],
                          'METER.PARENT_CHILD': ['B', 'C', 'A', 'D', 'C', None],
                          'METER.ATTACHED_SYSTEM': ['E', 'F', None, 'E', None, None]})
    jool = connectors.JoolConnector()
    assert jool.get_all_children('A', frame)['children'] == ['B', 'D']
    assert jool.get_all_children('A', frame, recursive=True)['children'] == ['B', 'D', 'C']
    assert jool.get_all_connections('A', frame, recursive=True) == {'children': ['B', 'D', 'C'], 'attached': ['E']}
    assert jool.get_all_connections('A', frame, get_attachments=False)['attached'] == []


def test_resample_instance_matches_standalone():
    frame = pd.DataFrame({'ETAT': [0, 1], 'kW': [2, 6]}, index=pd.date_range('2025', periods=2, freq='min'))
    result = connectors.JoolConnector().resample_jool_data(frame)
    pd.testing.assert_frame_equal(result, db.resample_jool_data(frame))
    assert result.iloc[0].to_dict() == {'ETAT': 1, 'kW': 4}
