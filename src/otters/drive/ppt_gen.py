from datetime import date
from pathlib import PureWindowsPath
import sys

from dateutil.relativedelta import relativedelta, SU


class PPTGen():
    def __init__(self, parent):
        if sys.platform != 'win32':
            raise OSError('PowerPoint automation requires Windows and Microsoft PowerPoint')
        import win32com.client as win32

        self.parent = parent
        pptApp = win32.gencache.EnsureDispatch('PowerPoint.Application')
        pptApp.Visible = True
        self.ppt = pptApp.Presentations.Add()
        self.blank_layout = win32.constants.ppLayoutBlank
        self.slideCtr = 0

    def addSlide(self):
        
        self.slideCtr = self.slideCtr + 1
        slide = self.ppt.Slides.Add(self.ppt.Slides.Count + 1, self.blank_layout)
        return slide
    
    def savePPT(self, pptTitle):
        self.ppt.SaveAs(str(PureWindowsPath(pptTitle)))

    
    def ExPSStyleName(self):
        self.folderPath = self.parent.reportFolder
        twoSundaysAgo = (date.today() + relativedelta(weekday=SU(-2))).strftime("%b%d")
        lastSunday = (date.today() + relativedelta(weekday=SU(-1))).strftime("%b%d")
        self.pptTitle = '{}{} - Excellent Plant Shutdown Performance ({}-{})'.format(self.folderPath, self.parent.plant, twoSundaysAgo, lastSunday)

        return self.pptTitle
        
           
