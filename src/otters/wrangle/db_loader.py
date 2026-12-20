from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from sqlite3 import Error

import pandas as pd
import requests

def create_db(db_file: str) -> None:
    """
    Create an SQLite database if none exists.  
    Does not open a connection.
    
    **Parameters:**
    > **db_file:** *string, required*  
    >> The path to where the db will be created. Can be relative or absolute path. 

    **Returns:**  
    > **None**
    """
        
    conn = None
    try:
        conn = sqlite3.connect(db_file)
    except Error as e:
        print(e)
    finally:
        if conn:
            conn.close()


def create_conn(db_file: str) -> sqlite3.Connection:
    """
    Create a connection (conn) to a SQLite database.  
    
    **Parameters:**
    > **db_file:** *string, required*  
    >> The path to the db. Can be relative or absolute path. 

    **Returns:**  
    > **SQLite Connection**
    """
    return sqlite3.connect(db_file)

def upsert(conn: sqlite3.Connection, table_name: str, df: pd.DataFrame, primary_key: list | str='id', PK_type: str='INTEGER', verbose: bool = False) -> None:
    """Insert rows, updating supplied columns on a single or composite key conflict.

    Missing tables and columns are created with inferred types. An empty batch
    leaves the database untouched. Existing primary keys are not changed.
    """
    if df.empty:
        return

    def quote(name):
        return '"' + str(name).replace('"', '""') + '"'

    keys = [primary_key] if isinstance(primary_key, str) else primary_key
    if not keys or not set(keys).issubset(df.columns):
        raise ValueError('The primary key must be present in the input columns')
    table = quote(table_name)
    columns = [quote(col) for col in df.columns]
    conflict = ', '.join(map(quote, keys))
    sql = (f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)}) "
           f"ON CONFLICT ({conflict}) DO UPDATE SET " + ', '.join(f'{c}=excluded.{c}' for c in columns))

    def insert_rows(_table, cursor, _keys, rows):
        return cursor.executemany(sql, rows).rowcount

    types = {'integer': 'INTEGER', 'boolean': 'INTEGER', 'floating': 'REAL',
             'mixed-integer-float': 'REAL', 'date': 'DATE', 'time': 'TIME',
             'datetime': 'TIMESTAMP', 'datetime64': 'TIMESTAMP', 'timedelta64': 'INTEGER'}
    with conn:
        if not conn.in_transaction:
            conn.execute('BEGIN')  # Include schema changes in the batch rollback.
        existing = {row[1].lower() for row in conn.execute(f'PRAGMA table_info({table})')}
        definitions = []
        for col in df.columns:
            if str(col).lower() not in existing:
                dtype = types.get(pd.api.types.infer_dtype(df[col]), 'TEXT')
                definitions.append(f'{quote(col)} {dtype}')
        if not existing:
            conn.execute(f"CREATE TABLE {table} ({', '.join(definitions)}, PRIMARY KEY ({conflict}))")
        else:
            for definition in definitions:
                conn.execute(f'ALTER TABLE {table} ADD COLUMN {definition}')
        if verbose:
            print(sql)
        # Let pandas adapt nulls and datetimes, but write directly to the destination.
        df.to_sql(table_name, conn, if_exists='append', index=False, method=insert_rows)

def load(conn: sqlite3.Connection, table_name: str, df: pd.DataFrame) -> None:
    """Append readings with a single copy of the index, excluding generated row numbers."""
    generated = isinstance(df.index, pd.RangeIndex) and df.index.name is None
    repeated = (isinstance(df.index, pd.DatetimeIndex) and df.index.name in df.columns
                and df.index.equals(pd.Index(df[df.index.name])))
    df = df.reset_index(drop=generated or repeated)
    df.columns = [str(col).replace(' ', '_') for col in df.columns]
    for col in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            df[col] = ts2str(df[col])
    df.to_sql(table_name, conn, if_exists='append', index=False)
    
def ts2str(col: pd.Series) -> pd.Series:
    """
    Turn a pd.datetime(I'm pretty sure) into a SQLite-readable string.  
    Most SQL flvaours have timestamps data types but sqlite3 does not.  
    
    **Parameters:**
    > **col:** *pd.Series, required*  
    >> The column object to be changed into a string. Pretty sure you can send a Series or DataFrame

    **Returns:**  
    > **pd.Series**
    """
    if col.dt.tz is not None:
        col = col.dt.tz_convert('UTC')
    return col.dt.strftime("%Y-%m-%d %H:%M:%S")

def getNasaWeather(plant: str = '', dates: list = None,
                   params=('T2M', 'RH2M'), type='Daily', units='C',
                   db_loc=r"Z:\Data Governance\Databases\leidos_meta.db", coords=None) -> pd.DataFrame:
    r"""
    Get the weather at a given plant from Nasa.  
    Assumes said plant is in the db.  

    <a href="https://power.larc.nasa.gov/#resources">Parameters can be found here</a>  
    Check the Resources > Parameter Dictionary dropdown  

    **Parameters:**  
    > **plant:** *str, required*  
    >> The name of the plant in the database  

    > **dates:** *list of dates, default: `[today-timedelta(days=365), today()]`*  
    >> Follows format: [start_date, end_date]. Pretty sure it can be a python date, a pd date, but not a string  

    > **params:** *list of strs, default: `['T2M', 'RH2M']`*  
    >> The type of data you want to receive from NASA. These can be found in the resources section of the Power LARC website.
    default: [temperature_at_2_meters, relative_humidity_at_2_meters]  

    > **type:** *String, default: `'Daily'`*  
    >> The frequency of the data. Pretty sure the options are `Daily` and `Hourly`

    > **units:** *String, default: `'C'`*  
    >> The units for temperatures. Only works for T2M right now. Can be `'C'` or `'F'`  

    > **db_loc:** *String, default: `"Z:\Data Governance\Databases\leidos_meta.db"`*  
    >> Path to the database with plant coordinates

    **Returns:**  
    > **pd.DataFrame**
    """

    if dates is None:
        today = datetime.today()
        dates = [today - timedelta(days=365), today]
    if coords is None or len(coords) == 0:
        with closing(create_conn(db_loc)) as conn:
            coords = conn.execute('SELECT latitude, longitude FROM plants WHERE plant = ?',
                                  (plant,)).fetchone()
        if coords is None:
            raise ValueError(f'Unknown plant: {plant}')
    lat, long = coords

    requestURL = f"""
    https://power.larc.nasa.gov/api/temporal/{type.lower()}/point?
    parameters={','.join(params)}&community=RE&
    longitude={long}&latitude={lat}
    &start={dates[0].strftime('%Y%m%d')}
    &end={dates[1].strftime('%Y%m%d')}&format=JSON
    """.replace('\n', '').replace(' ', '')
    
    response = requests.get(url=requestURL, verify=True, timeout=30.00)
    response.raise_for_status()
    dfWeather = pd.DataFrame(response.json()['properties']['parameter'])
    dfWeather = dfWeather.mask(dfWeather == -999)
    if type.lower() == 'daily':
        dfWeather.index = pd.to_datetime(dfWeather.index)
    elif type.lower() == 'hourly':
        dfWeather.index = pd.to_datetime(dfWeather.index, format="%Y%m%d%H")

    dfWeather.index.name = 'Timestamp'

    if 'T2M' in dfWeather:
        temperature = dfWeather.pop('T2M')
        if units.lower() == 'f':
            dfWeather['Temp (F)'] = temperature * 9 / 5 + 32
        else:
            dfWeather['Temp (C)'] = temperature

    return dfWeather
