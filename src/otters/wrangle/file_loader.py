"""
The file_loader module provides functions used to load data from files (excel, csv, pdf, etc) or into files.
"""
from copy import copy
from glob import glob
import warnings
import re
from pathlib import Path

import pandas as pd
import yaml
import pymupdf
import tabula
import openpyxl
from openpyxl.worksheet.dimensions import ColumnDimension, DimensionHolder
from openpyxl.utils import get_column_letter

from .wrangler import two_letter_month_to_number
from .time_tools import resample_irregular_monthly_events


def replace_backslashes_in_dict(dictionary):
    if isinstance(dictionary, str):
        return dictionary.replace('\\', '/')
    if isinstance(dictionary, list):
        return [replace_backslashes_in_dict(value) for value in dictionary]
    if isinstance(dictionary, dict):
        for key, value in dictionary.items():
            dictionary[key] = replace_backslashes_in_dict(value)
    return dictionary

def import_config(config_folder='', recursive=True):
    """
    MUST USE SINGLE QUOTES IN YAML FILES FOR BACKSLASHES TO WORK
    Import all config files from the supplied folder. Defaults to the root folder  
    Any files ending in 'config.yaml' or 'config.xlsx' will be treated. So you could have a formatting config called 'format.config.yaml'  
    
    **Parameters:**
    > **config_folder:** *string, default: empty*  
    >> The relative path to the config folder. 

    > **recursive:** *boolean, default: `True`* 
    >> Returns all files in dir and sub-dirs if `True`. Only files in root dir if `False`.

    **Returns:**  
    > **dict**
    """

    pattern = Path(config_folder).expanduser().resolve() / '*'
    yamlFiles = getFiles(pattern, recursive, ['config.yaml'])
    xlFiles = [file for file in getFiles(pattern, recursive, ['config.xlsx']) if '~' not in Path(file).name]

    if yamlFiles or xlFiles:
        print(f'Loading config files: {yamlFiles+xlFiles}')
    else:
        print("There doesn't appear to be a config file in the supplied folder. No config was imported")

    config = {}
    for file in yamlFiles:
        print(f"file: {file}")
        with open(file, encoding='utf8') as f:
            try:
                data = yaml.load(f, Loader=yaml.FullLoader)
                if data is None:
                    continue
                if not isinstance(data, dict):
                    raise TypeError("Expected a YAML mapping")
                config.update(data)
            except (yaml.YAMLError, TypeError) as exc:
                raise ValueError(f"Invalid configuration in {file}: {exc}") from exc

    for file in xlFiles:
        df = pd.read_excel(file)
        dictName = df.columns[0]
        df.columns = df.iloc[0 ,:]
        df = df.iloc[1: ,:]
        config.update({dictName: df.T.to_dict()})

    config = replace_backslashes_in_dict(config)

    return config

def getFiles(path='*', recursive=False, fileTypes=['']):
    """
    Get list of all files in a supplied path. Can pass file types  

    **Parameters:**  
    > **path: *string, default: empty***  
    >> Pass a relative or absolute path

    > **recursive: *bool, default: False***  
    >> If True search recursively, meaning it will search the folder supplied and any subfolders.

    > **fileTypes: *list, default: empty list***  
    >> Example: ['.xlsx', '.xls']

    <a href="https://www.youtube.com/watch?v=dQw4w9WgXcQ">Click here for more info</a>

    **Returns:**  
    > **list**  
    """
    path = Path(path).expanduser()
    if path.is_dir():
        path = path / '*'
    if recursive and '**' not in path.parts:
        path = path.parent / '**' / path.name

    files = []
    for fileType in fileTypes:
        files.extend(glob(f'{path}{fileType}', recursive=recursive))

    return list(dict.fromkeys(file for file in files if Path(file).is_file()))

def getExcelDFs(path='*', recursive=False, verbose=False,):
    """
    Import all Excel files from a path into a list of DataFrames  

    **Parameters:**
    > **path: *string, default: "/*"***  
    >> Pass a relative or absolute path

    > **recursive: *bool, default: False***  
    >> If True search recursively, meaning it will search the folder supplied and any subfolders.

    > **verbose: *bool, default: False***  
    >> If True prints each file as it's being imported.

    **Returns:**  
    > **list of DataFrames**  
    """
    fileTypes = ['.xlsx', '.xlsm' , '.xls',]
    files = getFiles(path=path, recursive=recursive, fileTypes=fileTypes)

    if verbose:
        print(f'File list:\n{files}\n')

    dfList = []
    for file in files:
        if verbose:
            print(f'Importing file: {file}')
        chunk = pd.read_excel(file,)
        dfList.append(chunk)
    return dfList

def formatData(wb_name, sheet='Sheet1'):
    """
    This will format an outputted excel file so it doesn't make your eyes bleed.  
    Most useful for outputting DataFrames to Excel.  
    Stole it from StackOverflow. It's not super optimal but it's concise which I like.

    **Parameters:**  
    > **wb_name: *str, Required***  
    >> The name of the file. Can be relative and prolly absolute

    > **sheet: *string, default: "Sheet1"*** 
    >> The name of the sheet. Leave blank if you didn't rename the sheet and it's the first/only one in the workbook.

    **Returns:**  
    > **None**
    """
    wb = openpyxl.load_workbook(wb_name)
    ws = wb[sheet]
    
    dim_holder = DimensionHolder(worksheet=ws)
    
    for col in range(ws.min_column, ws.max_column + 1):
        dim_holder[get_column_letter(col)] = ColumnDimension(ws, min=col, max=col, width=19)
    
    ws.column_dimensions = dim_holder

    for row in ws.iter_rows():
        for cell in row:
            alignment = copy(cell.alignment)
            alignment.wrap_text = True
            cell.alignment = alignment

    wb.save(wb_name)
    wb.close()
    return

def save2xl(df, file='', sheet='Data', startCell=[3, 2], table=True, visible=False):
    """The experimental xlwings writer is not supported."""
    raise NotImplementedError("save2xl is not supported; use DataFrame.to_excel instead")

def standardize_num_format(df):
    """Normalize invoice amounts and units without losing existing numeric cells."""
    df = df.copy()
    labels = {}
    for col in df.select_dtypes(include=['object', 'string']):
        values = df[col].replace({r'\s+|Réelle': '', ',': '.'}, regex=True)
        for symbol in ('%', '$', '¢', '°C'):
            if any(isinstance(value, str) and symbol in value for value in values):
                values = values.replace(re.escape(symbol), '', regex=True)
                if symbol not in str(col):
                    labels[col] = f"{labels.get(col, col)} {symbol}"
        try:
            df[col] = pd.to_numeric(values)
        except (TypeError, ValueError):
            df[col] = values
    return df.rename(columns=labels)


def _bill_identifier(value):
    return int(''.join(value.split()) if isinstance(value, str) else value)


def get_table_gaz(file_name, resample=False):
    """Read a gas bill, optionally prorating volume and cost over inclusive dates."""
    doc = pymupdf.open(file_name)
    number_pages = doc.page_count
    for i in range(number_pages):
        page = doc[i]

        ## Find METER NUMBER
        meter_locations = page.search_for("Numéro de compte")
        if len(meter_locations)>0:
            ## Take only the first meter 
            meter_location = meter_locations[0]

            top = meter_location[1]
            left = meter_location[0]
            bottom = meter_location[3]+40
            right = meter_location[2]+20
            meter_number_list = tabula.read_pdf(file_name, lattice=False,stream = True,  pages=i+1, area=(top, left, bottom, right))
            meter_number = _bill_identifier(meter_number_list[0].iloc[0, 0])
        else: 
            warnings.warn(f"No meter was found for the file:\n {file_name}\nContinuing with meter number: 0")
            meter_number = 0

        ## Find Invoice number so that the invoices can be sorted
        invoice_locations = page.search_for("Facture n°")
        if len(invoice_locations)>0:
            ## Take only the first invoice number location
            invoice_location = invoice_locations[0]
            top = invoice_location[1]-5
            left = invoice_location[0]+25
            bottom = invoice_location[3]+5
            right = invoice_location[2]+100
            invoice_number_list = tabula.read_pdf(file_name, lattice=False,stream = True,  pages=i+1, area=(top, left, bottom, right))
            invoice_number_df = invoice_number_list[0]
            invoice_number = _bill_identifier(invoice_number_df.columns[1])
        else: 
            warnings.warn(f"No invoice number was found for the file:\n {file_name}\nContinuing with invoice number: 0")
            invoice_number = 0
    
        tables_historique = page.search_for("Historique de consommation")
        if len(tables_historique)==0:
            tables_historique = page.search_for("Consommations antérieures")

        if len(tables_historique)>0:
            table_historique = tables_historique[0]

            ## SHift the box down to get the headers of the actual table
            top = table_historique[1]+20
            left = table_historique[0]-20
            bottom = table_historique[3]+30
            right = table_historique[2]+95
            headers = tabula.read_pdf(file_name, lattice=False,stream = True,  pages=i+1, area=(top, left, bottom, right))

            header = headers[0]
            columns = list(zip(header.columns, header.iloc[0,:]))
            columns = [(' '.join(str(i) for i in x)) for x in columns]
            columns = [col.replace('Unnamed: 0', '').strip() for col in columns]
            header = columns
            top = bottom-10
            left = left
            bottom = bottom+120
            right = right
            table = tabula.read_pdf(file_name, lattice=False,stream = True,  pages=i+1,area=(top, left, bottom, right))[0].fillna("")
            table.columns = header

            table['Début'] = table.apply(lambda x: (' ').join(x["Période du"].split(' ')[:3]), axis=1).astype('unicode')
            table['Début'] = pd.to_datetime(table['Début'].apply(lambda x: two_letter_month_to_number(x)), format='%d %m %Y')
            table['Fin'] = table.apply(lambda x: (' ').join(x["au"].split(' ')[:3]), axis=1).astype('unicode')
            table['Fin'] = pd.to_datetime(table['Fin'].apply(lambda x: two_letter_month_to_number(x)), format='%d %m %Y')

            table['Volume (m3)'] = table['Volume (m3)'].replace(r"Réelle|[A-Z]", "", regex=True)
            table = standardize_num_format(table)
            table = table[['Début', 'Fin', 'Volume (m3)', 'Montant* ($)']]
            if resample:
                table = resample_irregular_monthly_events(
                    table, start_col='Début', end_col='Fin', day_col='Jours'
                ).rename_axis(None)
            else:
                table = table.set_index('Début')

            table['invoice_number'] = invoice_number
            table['meter_number'] = meter_number
            return table
        
def get_table_tarif_M(file_name, resample=False):
    """Read a tariff M bill, optionally prorating kWh and cost over inclusive dates.

    Demand and averages are available on the original bills, not monthly totals.
    """
    doc = pymupdf.open(file_name)
    number_pages = doc.page_count
    for i in range(number_pages):
        page = doc[i]

        ## Find METER NUMBER
        meter_locations = page.search_for("Numéro de compte")
        if len(meter_locations)>0:
            ## Take only the first meter number location
            meter_location = meter_locations[0]

            top = meter_location[1]
            left = meter_location[0]
            bottom = meter_location[3]+25
            right = meter_location[2]+33
            meter_number_list = tabula.read_pdf(file_name, lattice=False,stream = True,  pages=i+1, area=(top, left, bottom, right))
            meter_number_df = meter_number_list[0]
            meter_number = _bill_identifier(meter_number_df.iloc[0, 0])
        else: 
            warnings.warn(f"No meter was found for the file:\n {file_name}\nContinuing with meter number: 0")
            meter_number = 0

        ## Find Invoice number so that the invoices can be sorted
        invoice_locations = page.search_for("Numéro de facture")
        if len(invoice_locations)>0:
            ## Take only the first invoice number location
            invoice_location = invoice_locations[0]

            top = invoice_location[1]
            left = invoice_location[0]
            bottom = invoice_location[3]+25
            right = invoice_location[2]+33
            invoice_number_list = tabula.read_pdf(file_name, lattice=False,stream = True,  pages=i+1, area=(top, left, bottom, right))
            invoice_number_df = invoice_number_list[0]
            invoice_number = _bill_identifier(invoice_number_df.iloc[0, 0])
        else: 
            warnings.warn(f"No invoice number was found for the file:\n {file_name}\nContinuing with invoice number: 0")
            invoice_number = 0
    
        tables_historique = page.search_for("HISTORIQUE DE LA CONSOMMATION D’ÉLECTRICITÉ")
        if len(tables_historique)==0:
            tables_historique = page.search_for("Consommations antérieures")

        if len(tables_historique)>0:
            table_historique = tables_historique[0]

            ## SHift the box down to get the headers of the actual table
            top = table_historique[1]+10
            left = table_historique[0]-20
            bottom = table_historique[3]+30
            right = table_historique[2]+150
            headers = tabula.read_pdf(file_name, lattice=False,stream = True,  pages=i+1, area=(top, left, bottom, right))

            header = headers[0]
            columns = list(zip(header.columns, header.iloc[0,:]))
            columns = [(' '.join(str(i) for i in x)) for x in columns]
            columns = [re.sub('Unnamed: .+? ', '', col).strip() for col in columns]
            header = columns
            top = bottom-20
            left = left
            bottom = bottom+105
            right = right
            table = tabula.read_pdf(file_name, lattice=False,stream = True,  pages=i+1,area=(top, left, bottom, right))[0].fillna("")
            table.columns = header

            # Parse before amount cleanup can turn a spaced date into an integer.
            for source, target in [('Du', 'Début'), ('Au', 'Fin')]:
                dates = table[source].astype('string').str.split().str[:3].str.join(' ')
                table[target] = pd.to_datetime(dates, format='mixed')
            table = standardize_num_format(table)
            if resample:
                table = resample_irregular_monthly_events(
                    table[['Début', 'Fin', 'kWh', 'Montant (taxes comprises) $']],
                    start_col='Début', end_col='Fin', day_col='Jours'
                ).rename_axis('Timestamp')
            else:
                table = table.set_index('Début')[[
                    'Fin', 'kWh', 'Moyenne (kWh/j)', 'Puissance facturée (kW)',
                    'Temp. ext. moyenne °C', 'Montant (taxes comprises) $'
                ]]
            table['invoice_number'] = invoice_number
            table['meter_number'] = meter_number
            return table
            
def clean_tableau_des_factures_file(file, facture_type_col = 'Fournisseur', time_cols = ['De', 'À'], format="%d/%m/%Y %H:%M:%S", verbose=False):
    """
    Method to sort the bills that come out of JOOL (Tested on Kelvin, not Pub), set them to timestamps, and split the bills by fournisseur.

    Puts this all back into the same file under new sheets for each fournisseur 
    
    returns a list of all the unique energy types found in the facture type column
    """
    if verbose:
        print(f"fixing time columns and splitting out bills by fournisseur then sorting for file:  \n{file}")
    
    df = pd.read_excel(file)
    for col in time_cols:
        df[col] = pd.to_datetime(df[col], format=format, dayfirst=format is None)

    for bill_type in df[facture_type_col].unique():
        df_bill = df.loc[df[facture_type_col] == bill_type, :]
        df_bill = df_bill.sort_values(time_cols[0])
   
        with pd.ExcelWriter(file, mode='a', engine='openpyxl', if_sheet_exists='replace') as writer:
            df_bill.to_excel(writer, sheet_name=str(bill_type))
        
        formatData(file, str(bill_type))

    if verbose:
        print('Done')
    
    return df[facture_type_col].unique()

def create_sheets_for_each_energy_type(file, facture_type_col="Fournisseur", resample=True, format=None):
    """
    Clean up JOOL exported facture sheets and then make a sheet for each energy type and then resample them all

    file: name of the excel file
    facture_type_col: Name of the column containing the energy types. "Fournisseur" for JOOL and something else for Kelvin that I forget
    resample: Add monthly consumption and cost sheets, excluding the end date
        for all suppliers. Demand stays on the original billing periods.
    format: Optional date format. Dates are day-first by default.
    """

    bill_types = clean_tableau_des_factures_file(file, facture_type_col=facture_type_col, format=format)
    if not resample:
        return

    for bill_type in bill_types:
        sheet = str(bill_type)
        df = pd.read_excel(file, sheet_name=sheet)
        aggregations = {'Consommation': 'sum', 'Coût Hors Taxe': 'sum'}
        if 'Puissance Facturée' in df:
            aggregations['Puissance Facturée'] = 'mean'
        # Parse only measures, not dates or meter identifiers. Keep the original headers.
        measures = list(aggregations)
        normalized = standardize_num_format(df[measures])
        df[measures] = normalized.apply(pd.to_numeric)
        df = df.pivot_table(columns='# Compteur', index=['De', 'À'], aggfunc=aggregations)
        additive = df.columns.get_level_values(0).isin(["Consommation", "Coût Hors Taxe"])
        df.columns = [f"{quantity}-{meter}" for quantity, meter in df.columns]
        monthly = resample_irregular_monthly_events(
            df.loc[:, additive].reset_index(), event_dates_inclusive=False
        )
        with pd.ExcelWriter(file, mode='a', engine='openpyxl', if_sheet_exists="replace") as writer:
            df.reset_index().to_excel(writer, sheet_name=sheet)
            monthly.to_excel(writer, sheet_name=sheet + "- resampled")
