import logging
from datetime import datetime, timezone

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

from otters.wrangle.wrangler import _collect_children, resample_jool_data as resample_jool_data

def jool_db_conn(database="jool_data",
                        host="localhost",
                        user="postgres",
                        password=None,
                        port="5432"):
    """Connect using an explicit password or libpq's configured credentials."""
    return psycopg2.connect(database=database,
                        host=host,
                        user=user,
                        password=password,
                        port=port)

def open_equipment_csv(equipment_csv='all_conns_in_pub.csv', delimiter=';', decimal=','):
    df = pd.read_csv(equipment_csv, delimiter=delimiter, decimal=decimal)
    df.columns = [col.replace("METER.", "") for col in df.columns]
    return df
    
def change_children_to_parents(df):
    edges = df[['PARENT_CHILD', 'REFERENCE']].dropna().drop_duplicates()
    if edges['PARENT_CHILD'].duplicated().any():
        raise ValueError("There are multiple parents for one of the rows in the supplied equipment list")
    parents = edges.set_index('PARENT_CHILD')['REFERENCE']
    df = df.drop(columns=['PARENT_CHILD', 'ATTACHED_SYSTEM'])
    df['PARENT'] = df['REFERENCE'].map(parents)
    return df.drop_duplicates(ignore_index=True)

def update_equipment_from_csv(conn):
    """Import equipment rows with both a name and a reference."""
    df = open_equipment_csv()[['REFERENCE', 'NAME']].dropna().drop_duplicates('REFERENCE')
    sql = """
        INSERT INTO Equipment (reference, name)
        VALUES %s
        ON CONFLICT (reference) DO NOTHING
    """
    with conn, conn.cursor() as cur:
        execute_values(cur, sql, df.itertuples(index=False, name=None))

def update_equipment_parents(conn):
    df = open_equipment_csv()

    # Add the reference as the name if it's empty:
    df['NAME'] = df.apply(lambda x: x['NAME'] if x['NAME'] else x['REFERENCE'], axis=1)
    # return df
    df = change_children_to_parents(df)
    df = df.fillna('')
    # return df
    records = df.to_dict("records")

    sql = """
        UPDATE Equipment t1
        SET parent = t2.EquipmentID
        FROM (values %s) f(v1, v2)
        LEFT JOIN Equipment as t2 on t2.reference = f.v1 
        WHERE t1.reference = f.v2;
    """
    values = [(col['PARENT'], col['REFERENCE']) for col in records]
    # return values
    with conn.cursor() as cur:
        # cur.execute(sql, values)
        execute_values(cur, sql, values)
        conn.commit()
    
    return

def update_equipment_connections(conn):
    """Import complete attachment pairs where both equipment references are known."""
    pairs = open_equipment_csv()[['REFERENCE', 'ATTACHED_SYSTEM']].dropna().drop_duplicates()
    sql = """
        INSERT INTO EquipmentConnections (equipment, equipment_connection)
        SELECT e.equipmentid, a.equipmentid FROM (VALUES %s) AS pair(base, attached)
        JOIN equipment e ON e.reference = pair.base
        JOIN equipment a ON a.reference = pair.attached
        ON CONFLICT (equipment, equipment_connection) DO NOTHING
    """
    with conn, conn.cursor() as cur:
        execute_values(cur, sql, pairs.itertuples(index=False, name=None))

def _check_timestamp_type(cur):
    cur.execute("""SELECT atttypid = 'timestamptz'::regtype FROM pg_attribute
                   WHERE attrelid = 'timedatavalues'::regclass AND attname = 'timestamp'""")
    column = cur.fetchone()
    if not column or not column[0]:
        raise ValueError('TimeDataValues.timestamp requires timestamp with time zone; migrate separately')


def get_stream_max_date(conn, reference):
    """Resume at the oldest stream watermark, including streams without readings."""
    sql = """
    SELECT MAX(td.timestamp) AS latest
    FROM DataStreams ds
    JOIN equipment e ON e.equipmentid = ds.equipment
    LEFT JOIN TimeDataValues td ON td.data_stream = ds.datastreamid
    WHERE e.reference = %s
    GROUP BY ds.datastreamid
    ORDER BY latest NULLS FIRST LIMIT 1
    """
    with conn.cursor() as cur:
        cur.execute(sql, (reference,))
        row = cur.fetchone()
    if row and row[0] is not None:
        return row[0]
    return datetime(2000, 1, 1, tzinfo=timezone.utc)

def update_equipment_data(conn, reference, jool, config, start_date=None, end_date=None):
    """Import all channels for one meter atomically. Legacy local times need a separate migration.

    Current values are refreshed in place: the readings upsert names jool_v2's
    partial unique index on (data_stream, "timestamp") WHERE superseded_at IS NULL
    as its conflict arbiter, so it needs no full unique index to plan. The supersede
    machinery (superseded_at, quality, upload) stays reserved for a future writer
    that inserts a new row and stamps the old one. The get_stream_max_date fallback
    is not supersede-aware; jool_v2 callers should pass start_date explicitly.
    """
    with conn, conn.cursor() as cur:
        _check_timestamp_type(cur)
        cur.execute('SELECT equipmentid FROM Equipment WHERE reference = %s', (reference,))
        if cur.fetchone() is None:
            raise RuntimeError(f'Reference {reference} has no equipment row')
        if start_date is None:
            start_date = get_stream_max_date(conn, reference)

        df = jool.get_reference_data(reference, start_date=start_date, end_date=end_date, config=config)
        if df.empty:
            return
        if not df['METER.REFERENCE'].eq(reference).fillna(False).all():
            raise ValueError('Response contains readings for another meter')
        if df.index.tz is None or df.index.hasnans or df['CHANNEL.REFERENCE'].isna().any():
            raise ValueError('Each reading needs a timezone-aware timestamp and a channel')

        for channel, group in df.groupby('CHANNEL.REFERENCE', sort=False):
            unit = group['CHANNEL.CNL_DAC_UNIT'].iloc[0]
            cur.execute("""
                INSERT INTO DataStreams (name, equipment, unit)
                SELECT %s, equipmentid, %s FROM Equipment WHERE reference = %s
                ON CONFLICT (name, equipment) DO UPDATE SET unit = EXCLUDED.unit
                RETURNING datastreamid
            """, (channel, None if pd.isna(unit) else unit, reference))
            stream = cur.fetchone()
            if not stream:
                raise ValueError(f'Unknown meter: {reference}')

            # Use the exact stream just resolved, never a name shared by other meters.
            readings = group['RAWDATA.VALUE'].reset_index().drop_duplicates()
            if readings.iloc[:, 0].duplicated().any():
                raise ValueError(f'Conflicting readings for {reference}/{channel}')
            values = [(ts.to_pydatetime(), value, stream[0])
                      for ts, value in readings.itertuples(index=False, name=None)]
            execute_values(cur, """
                INSERT INTO TimeDataValues ("timestamp", value, data_stream)
                VALUES %s
                ON CONFLICT (data_stream, "timestamp") WHERE superseded_at IS NULL
                DO UPDATE SET value = EXCLUDED.value;
            """, values)
    logging.info('Update of %s complete', reference)

def get_all_equipment(conn):
    cur = conn.cursor()

    equipment_sql = """
    SELECT e.reference as reference from equipment e
    """
    cur.execute(equipment_sql, ())
    df = pd.DataFrame(cur.fetchall(), columns=[desc.name for desc in cur.description])

    return df

def get_all_children(conn, ref, recursive=False, connections=None):
    with conn.cursor() as cur:
        def lookup(parent):
            cur.execute('''SELECT child.reference FROM equipment parent
                           JOIN equipment child ON child.parent = parent.equipmentid
                           WHERE parent.reference = %s ORDER BY child.equipmentid''', (parent,))
            return [row[0] for row in cur.fetchall()]

        return _collect_children(ref, lookup, recursive, connections)

def get_all_connections(conn, ref, recursive=False, get_attachments=True, connections=None):
    connections = get_all_children(conn, ref, recursive=recursive, connections=connections)
    attached = connections.setdefault('attached', [])
    if get_attachments:
        with conn.cursor() as cur:
            cur.execute('''SELECT a.reference FROM equipmentconnections ec
                           JOIN equipment e ON ec.equipment = e.equipmentid
                           JOIN equipment a ON ec.equipment_connection = a.equipmentid
                           WHERE e.reference = %s AND a.reference IS NOT NULL''', (ref,))
            attached.extend(row[0] for row in cur.fetchall() if row[0] not in attached)
    return connections

def get_equipment_data(conn, reference, start_date="", end_date=""):
    """Return a UTC-indexed frame. Bounds without an explicit offset are UTC."""
    sql = """
    SELECT
        e.reference AS equipment,
        ds.name AS datastream,
        tdv.timestamp,
        tdv.value
    FROM
        equipment e
    JOIN
        datastreams ds ON ds.equipment = e.equipmentid
    JOIN
        timedatavalues tdv ON tdv.data_stream = ds.datastreamid
    WHERE
        e.reference = %s
        AND tdv.timestamp >= %s
        AND tdv.timestamp <= %s
    ORDER BY
        tdv.timestamp;
    """
    start = pd.to_datetime(start_date or '2000-01-01', utc=True).to_pydatetime()
    end = pd.to_datetime(end_date or datetime.now(timezone.utc), utc=True).to_pydatetime()
    with conn.cursor() as cur:
        _check_timestamp_type(cur)
        cur.execute(sql, (reference, start, end))
        df = pd.DataFrame(cur.fetchall(), columns=[col.name for col in cur.description])
    df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True)
    return df.pivot(index='timestamp', columns='datastream', values='value')

def get_list_connections(conn, reference, children=True, attachments=True):
    if not children and not attachments:
        return []
    connections = get_all_connections(conn, reference, get_attachments=attachments)
    refs = connections['children'] if children else []
    return list(dict.fromkeys(refs + connections['attached']))
