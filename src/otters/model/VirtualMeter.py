import re

class VirtualMeter:
    def __init__(self, df):
        self.df = df
        self.AHUs = {}
    
    def cleanColNamesEMS(self, filterWords=[], index=-1, identifier=' - ', verbose=False):
        df = self.df.copy()
        replacements = [(word, '') for word in filterWords] + [
            ('Temperature', 'Temp'), ('Outside Air Temp', 'OAT'), ('Running', 'On'),
            ('Gen Assy', 'GA'), ('Percentage', '%'), ('% %', '%'),
        ]
        colNames = []
        for label in df.columns:
            label = ' - '.join(re.split(r'\s-\s', label)[-2:])
            for word, replacement in replacements:
                label = label.replace(word, replacement)
            colNames.append(label)
        df.columns = colNames

        if verbose==True:
            # Display columns
            print(df.columns)

        self.df = df
        return


    def splitEntities(self, identifiers, paddingDigits=False):
        """
        Splits a df into seperate entities (i.e AHUs, chillers, etc) based on a common identifier.  

        Example: if you have a list of tags from AHUs 1-15, all with the prefix 'BIW AHU {number}' you can separate them by ahu number.  

        The func takes the id with '*' as a wildcard and tries each number from 1 - maxNum to get the tags associated to that number. 
        There should be a trailing space on the identifier as that's the complete term. 

        There can be missing tag numbers, it'll ignore empty tags.

        **Parameters:**  
        >**identifiers:** *list of dictionaries, Required*

        >**paddingDigits:** *bool, default:* `False`  
        >>Defines whether the numbers in the tags have 0-padding. Eg: 01, 02, etc.

        **Returns:**  
        >**list of DataFrames**

        Example:

        .. code-block:: python

            identifiers = [
                {'id':'Biw Ahu * ', 'maxNum':17}
            ]
        """
        df = self.df.copy()
        entities = []
        width = 2 if paddingDigits is True else paddingDigits
        for identifier in identifiers:
            for i in range(1, identifier['maxNum']+1):
                regex = re.compile(identifier['id'].replace('*', str(i).zfill(width)).lower())
                matches = [colName for colName in df.columns if re.search(regex, colName.lower())]
                # Matches
                if not df.loc[:, matches].empty:
                    entities.append(df.loc[:, matches])

        return entities
    
    def createAHU(self, df, name=''):
        ahu = AHU(self, df, name)
        self.AHUs.update({name:ahu})

        return

class AHU():
    """
    Urmom
    """
    def __init__(self, parent, df, name):
        self.parent = parent
        self.df = df
        self.name = name
        return
