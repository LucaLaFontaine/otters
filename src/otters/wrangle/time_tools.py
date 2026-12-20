from datetime import datetime, timedelta, date, time

import pandas as pd

def str2dt(df, timeCol='', drop=True, index_name="Timestamp", **datetime_args):
    """
    Finds the timestamp in a dataframe, translates it to_datetime, renames it "Timestamp", and sets it as the index
    Unless timeCol is specified, an existing DatetimeIndex takes precedence.
    When replacing the index, pass drop=False to retain it as a column.

    df: DataFrame, required
    timeCol: string, Default: empty
    
    :param df: DataFrame with the time column to be put as the index.
    :type df: DataFrame, required 

    :param timeCol: Column with the start date for the period,
    :type timeCol: str, default None
    
    :return:  DataFrame
    """
    if timeCol in ('', None) and isinstance(df.index, pd.DatetimeIndex):
        df = df.copy()
        df.columns = df.columns.map(str)
        df.index = pd.to_datetime(df.index, **datetime_args).rename(index_name)
        return df

    names = {'timestamp', 'date/time', 'date', 'time', 'date and time', 'date & time'}
    if timeCol not in ('', None):
        names = {str(timeCol).lower()}
    df = df.reset_index(drop=drop)
    df.columns = [str(col) for col in df.columns]
    matches = [col for col in df.columns if col.lower() in names]
    if not matches:
        raise ValueError('No timestamp columns found.')
    if len(matches) > 1:
        raise ValueError(f'Multiple possible timestamp columns: {matches}')
    df.index = pd.to_datetime(df.pop(matches[0]), **datetime_args).rename(index_name)
    return df

def time2timedelta(s, format='%H%M'):
    if isinstance(s, pd.DataFrame):
        s = s.squeeze(axis='columns')
    # A missing cell can turn integer HHMM values into floats, e.g. 930.0.
    values = s.astype('string').str.replace(r'\.0+$', '', regex=True).str.zfill(4)
    timestamps = pd.to_datetime(values, format=format)
    return timestamps - timestamps.dt.normalize()

def getLastNWeeks(df, n, weekday=0, hour=0, minute=0):
    """
Get the last n weeks of data starting this past 'weekday' where (0=Monday, 6=Sunday)
It's important that the timestamp is already in the index

Parameters:
df: DataFrame, required
n: int, required
weekday: int, Default 0 (0=Monday, 6=Sunday)

Returns: DataFrame
    """
    today = date.today() if df.index.tz is None else datetime.now(df.index.tz).date()
    dayOne = today - timedelta(days=(today.weekday() - weekday) % 7, weeks=n)
    startDatetime = pd.Timestamp(datetime.combine(dayOne, time(hour, minute)), tz=df.index.tz)
    if isinstance(df, pd.Series):
        df = df.to_frame()

    df = df.loc[df.index >= startDatetime, :]
    return df

def overlayPast(df, nDays):
    """
    Run if you want to overlay last year's consumption on the graph. Controlled in the config.
    Currently the figure is not supplied/returned, that'll have to change for abstraction
    """
    dfPast = df.copy()
    dfPast.index = df.index+pd.Timedelta(days=nDays)
    dfPast.columns = dfPast.columns+'_past'
    # df = df.join(dfPast, how='outer', rsuffix='_past')

    return dfPast


def selectiveResample(df, freq, meanCols, sumCols, colOrder=None):

    df = df.copy()

    dfMean = df.loc[:, meanCols].resample(freq).mean()
    dfSum = df.loc[:, sumCols].resample(freq).sum()

    df = pd.concat([dfMean, dfSum], axis=1)

    if colOrder:
        df = df[colOrder] 
        
    return df

def resample_irregular_monthly_events(df, start_col = 'De', end_col = 'À', day_col = 'Days', event_dates_inclusive=True):
    """Prorate additive numeric columns by each period's calendar days per month.

    Start dates are included. End dates are included unless
    ``event_dates_inclusive`` is false. Overlapping bills contribute their own
    amounts, but each covered day counts only once in ``day_col``. Unbilled
    months are omitted. Exclude numeric identifiers and rates before calling.
    """
    starts = pd.DatetimeIndex(df[start_col])
    ends = pd.DatetimeIndex(df[end_col])
    if not (starts <= ends).all():
        raise ValueError("Each billing period needs valid start and end dates in chronological order")

    starts, ends = starts.normalize(), ends.normalize()
    if event_dates_inclusive:
        ends = ends + pd.DateOffset(days=1)
    elif (starts == ends).any():
        raise ValueError("An end-exclusive billing period must cover at least one day")

    # In start order, only dates beyond the furthest previous end are new.
    covered_until = starts.min()
    parts = []
    for row in starts.argsort():
        start, end = starts[row], ends[row]
        duration = (end.date() - start.date()).days
        while start < end:
            month = start.replace(day=1)
            stop = min(end, month + pd.offsets.MonthBegin())
            share = (stop.date() - start.date()).days / duration
            new_days = max(0, (stop.date() - max(start, covered_until).date()).days)
            parts.append((row, month, share, new_days))
            covered_until = max(covered_until, stop)
            start = stop

    parts = pd.DataFrame(parts, columns=["row", "month", "share", "days"])
    amounts = df.drop(columns=[start_col, end_col]).select_dtypes("number")
    allocated = amounts.iloc[parts["row"]].reset_index(drop=True).mul(parts["share"], axis=0)
    allocated[day_col] = parts["days"]
    allocated.index = pd.DatetimeIndex(parts["month"], name=start_col)
    return allocated.groupby(level=0).sum(min_count=1)
