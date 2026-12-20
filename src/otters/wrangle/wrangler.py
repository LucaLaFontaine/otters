from collections import deque

import pandas as pd


def _collect_children(ref, lookup, recursive, connections):
    """Traverse the same JOOL hierarchy whether the source is a frame or a database."""
    if connections is None:
        connections = {}
    children = connections.setdefault('children', [])
    visited = {ref, *children}
    pending = deque([ref])
    while pending:
        for child in lookup(pending.popleft()):
            if pd.notna(child) and child not in visited:
                visited.add(child)
                children.append(child)
                if recursive:
                    pending.append(child)
    return connections


def resample_jool_data(df, period='15min'):
    """Use peak status on ETAT channels and mean values on the remaining channels."""
    if df.empty:
        return df
    status = [col for col in df if 'ETAT' in col]
    readings = [col for col in df if col not in status]
    return pd.concat([df[status].resample(period).max(), df[readings].resample(period).mean()], axis=1)


def gapAndIsland(dfCol):
    """
    Takes an np.series data type (ie. a df single column)
    returns the entire column broken up into sections where all the numbers are the same. 
    Good for iterating on an events column or tracking flags. 

    new: dfCol can be df with one column or series

    **Parameters:**  
    > **dfCol: *a single df column or series, Required***  

    **Returns:**  
    > **Series**
    """
    if isinstance(dfCol, pd.DataFrame):
        dfCol = dfCol.squeeze(axis='columns')
    islands = dfCol.ne(dfCol.shift()).fillna(True).cumsum()
    return [group for _, group in dfCol.groupby(islands)]

def mergeCloseEvents(events, mergeWithinHours=12, i=1):
    """Merge adjacent, chronologically ordered events in place using the same threshold throughout."""
    threshold = pd.Timedelta(hours=mergeWithinHours)
    while i < len(events):
        if events[i][0] - events[i - 1][-1] <= threshold:
            events[i - 1][-1] = max(events[i - 1][-1], events[i][-1])
            events.pop(i)
        else:
            i += 1
    return events

def merge_dfs(dfs):
    """
    Merge 2 or more dfs where you have some overlapping data.  
    Keep the first nonmissing value per timestamp and column in input order.

    **Parameters:**  
    > **dfs: *list of DataFrames/Series, Required***  
    >> It will take any number of dfs

    **Returns:**  
    > **Merged DataFrame**  
    """
    rows = pd.concat([df.to_frame() if isinstance(df, pd.Series) else df for df in dfs])
    return rows.groupby(level=list(range(rows.index.nlevels)), dropna=False).first()

def merge_df_cols(df):
    """Coalesce duplicate columns from left to right, preserving zeros."""
    levels = list(range(df.columns.nlevels))
    return df.T.groupby(level=levels, sort=False, dropna=False).first().T.infer_objects()

def compare_lists(strings, patterns):
    """
    IN DEVELOPMENT
    I orifinally used this in Agg Data fro ABI to get all the valid cols from a list in a df. it's easier to just show the code:  
    `sumCols = [col for col in df.columns if compareList(list(col), sumCols)]`  

    I think this would have ustility in matching a combo of strings against a series, but I didn't use it that way. 

    **Returns:**  
    > **boolean**  
    """
    for string in strings:
        for pattern in patterns:
            if pattern in string:
                return True
    return False

def find_strs(S):
    """
    Find all the unique strings in a series.  
    Usefull for finding string errors in an otherwise numeric column

    Normally you would want to search all the string columns in a df. YOu can jsut loop over all the columns with the type `object`  
    
    **Parameters:**  
    > **S: *Series, Required***  

    **Returns:**  
    > **list**  
    """
    mask = S.notna() & pd.to_numeric(S, errors='coerce').isna()
    return list(S[mask].unique())
    
def two_letter_month_to_number(date):
    """Undocumented  
    Source: C:/Users/LucaLafontaine/AKONOVIA/EMO - Documents/002-ALCOVI/22-673 VSL - Ajustement Lufa/1-Intrant/Factures/Énergir/read_JCI_data.ipynb
    """
    month_mappings = {
        "JA":"01",
        "FE":"02",
        "MR":"03",
        "AL":"04",
        "MA":"05",
        "JN":"06",
        "JL":"07",
        "AU":"08",
        "SE":"09",
        "OC":"10",
        "NO":"11",
        "DE":"12",
    }
    
    for month, number in month_mappings.items():
        date = date.replace(month, number)
    return date

def replace_partial_strings(strings, mapping):
    "Replace all partials in a list of strings with a mapping of new strings (dict)"
    new_strings = []
    for string in strings: 
        for old, new in mapping.items():
            string = string.replace(old, new)
        new_strings.append(string)
    return new_strings

def multiply_by_suffix(df, suffix1="_MODULATION", suffix2="_ETAT", suffix_new="_EMOD"):
    """
    Multiply pairs of columns in a DataFrame that share the same base name but have different suffixes.

    The thing currently doesn't ffill stuff like the _ETAT, so you have to remember to do that yourself

    :param df: Input DataFrame
    :type df: pandas.DataFrame
    :param suffix1: Suffix of the first column in the pair (e.g. ``'_MODULATION'``).
    :type suffix1: str
    :param suffix2: Suffix of the second column in the pair (e.g. ``'_ETAT'``).
    :type suffix2: str
    :param new_suffix: Suffix for the new multiplied column (e.g. ``'_EMOD'``).
    :type new_suffix: str
    :param inplace: If ``True``, modifies the DataFrame in place. Otherwise returns a copy.
    :type inplace: bool

    :returns: DataFrame with the new multiplied columns added.
    :rtype: pandas.DataFrame

    **Example**

    .. code-block:: python

        df = pd.DataFrame({
            'pump_mod': [0.5, 1.0, 0.8],
            'pump_etat': [1, 0, 1],
            'fan_mod': [0.7, 0.6, 0.9],
            'fan_etat': [1, 1, 0]
        })

        df2 = multiply_suffix_pairs(df, '_mod', '_etat', '_emod')

        # Result:
        #    pump_mod  pump_etat  fan_mod  fan_etat  pump_emod  fan_emod
        # 0       0.5          1      0.7         1        0.5       0.7
        # 1       1.0          0      0.6         1        0.0       0.6
        # 2       0.8          1      0.9         0        0.8       0.0
    """
    df = df.copy()

    cols = df.columns
    for col in cols:
        if col.endswith(suffix1):
            base = col[:-len(suffix1)]
            match = f"{base}{suffix2}"
            if match in cols:
                new_col = f"{base}{suffix_new}"
                df[new_col] = df[col] * df[match]

    return df
