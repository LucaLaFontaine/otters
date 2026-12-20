from datetime import datetime, timedelta
from math import isfinite
import pkgutil

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import yaml


class Graph():
    def __init__(self, df=pd.DataFrame(), plot=True, **kwargs):

        # An apparently good way to load a static file in the tree of the package, not the caller. 
            # This is the default config for plots and is overwritten by everything
        default_conf_binary = pkgutil.get_data(__name__, "conf.yaml")
        default_conf = yaml.load(default_conf_binary, Loader=yaml.FullLoader)
        

        # correct a series to a df
        if isinstance(df, pd.Series):
            df = df.to_frame()
        
        # Enforce numeric
        try:
            df = df.apply(pd.to_numeric, errors='raise')
        except: 
            raise TypeError("Can't cast df to numeric")

        # Default kwarg values, later updated with the passed kwargs
        options = {
            'title' : '',
            'df' : df,
            # This will tank if the df is a series.
            'graphCols' : list(df.columns),
            'xTitle' : '',
            'yTitle' : '',     
        }
        options.update(default_conf)
        options.update(kwargs)
        
        # unpack the arguments and assign them to self.{argName}
        for arg in options.keys():
            self.__setattr__(arg, options[arg])
        self.config = options

        if plot:
            self.plot = Plot(self)

        return
    
    def __repr__(self):
            return f"Graph(name='{self.title}', cols={self.df.columns})"
    
    def show(self):
        self.plot.fig.show()
        return

class Plot(Graph):
    def __init__(self, parent):
        self.parent = parent
        self.config = self.parent.config   
        self.df = self.parent.df 
        self.title = self.parent.title
        self.xTitle	= self.parent.xTitle
        self.yTitle	= self.parent.yTitle
        self.width = self.config['plotWidth']
        self.height = self.config['plotHeight'] or (self.width*self.config['aspectRatio'])
        self.lineColours = self.config['lineColours']
        self.margin = self.config['margin']
        self.full_setup()


    def __repr__(self):
                return f"Plot(name='{self.title}', cols={self.df.columns})"

    def full_setup(self, fig=None):
        self.createPlot(fig)
        self.setYAxisRange()
        self.formatYAxis()
        if self.df.index.inferred_type == "datetime64":
            self.timeFormatXAxis()
        else:
            self.formatXAxis()
        return
    def createPlot(self, fig=None):
        """
        Creates a plot in the EPS style. Most of this crap is formatting
        We add here the trendline(s), the legend, x/y axes.
        """
        if fig:
            self.fig = fig
        else:
            self.fig = make_subplots(specs=[[{"secondary_y": True}]])
        
        self.fig.update_layout(
            colorway=self.lineColours,
            width=self.width,
            height=self.height,
            margin=self.margin,
            paper_bgcolor="white", 
            plot_bgcolor="white",
            title_text=self.parent.title, 
            title_x=0.5,
        )
        self.fig.update_legends(
            title='', 
            orientation='h',
            yanchor='top', 
            xanchor='center', 
            xref='container', 
            # Changing this to 'paper' squeezes the graphto the side for some reason
            yref='container',
 
            y=0.90, x=0.5
        )
        return
    
    def addLines(self, cols=[], level=-1, **kwargs):
        if len(cols) == 0:
            cols = self.df.columns
        df = self.df.loc[:, cols]
        for col in cols:
            name = col[level] if isinstance(col, tuple) else col
            if isinstance(name, tuple):
                name = "_".join(map(str, name))
            self.fig.add_trace(
                go.Scatter(
                    y=df[col],
                    x=df.index,
                    mode='lines+markers' if len(df) == 1 else 'lines',
                    name=str(name),
                    showlegend=True,
                    **kwargs
                )
            )
        self.formatYAxis()
        return
    
    def addAreaLines(self, cols=[], stack_group='one', level=-1, **kwargs):
        kwargs.setdefault('line', dict(width=0.5))
        self.addLines(cols, level=level, stackgroup=stack_group, **kwargs)
    
    def addScatter(self, x, y, **kwargs):
        """
        You're gonna need to add an x and y. You should be able to add 2 Ys, and so those are a list. With the Xs idk suck a lemon.

        """
        # df = self.df.loc[:, y.append(x)]
        for var in y:
            self.fig.add_trace(
                go.Scatter(
                    y=self.df[var],
                    x=self.df[x],
                    mode='markers',
                    name=var,
                    showlegend=True,
                    **kwargs
                )
            )
        self.formatYAxis()
        return
    
    def formatXAxis(self):

        self.fig.update_xaxes(
        showline=True, linewidth=1, 
        linecolor='#262626', 
        showgrid=True, 
        gridwidth=0.75, 
        gridcolor='rgba(235, 235, 235, 1)', 
        title_text=self.xTitle,
        )

        return
    def timeFormatXAxis(self, scaleTimestamps=False):
        self.formatXAxis()
        self.tickFormat = self.config['tickFormat']
        self.xTickAngle = self.config['xTickAngle']
        self.xMaxTicks = self.config['xMaxTicks']
        self.dTick = self.config['dTick']
        self.tick0 = self.config['tick0']

        # This is only really for ExPS. This should arguably be replaced by just passing an **args thing into update_xaxes
        if scaleTimestamps:
            scaleDTick = self.scaleDTick()
        else:
            scaleDTick = None
        self.fig.update_xaxes(
            tickformat=self.tickFormat,
            tickangle=self.xTickAngle,
            tick0=datetime(self.tick0['year'], self.tick0['month'], self.tick0['day'], self.tick0['hour'], self.tick0['minute']),
            dtick=scaleDTick,
            )

    def formatYAxis(self):
        self.fig.update_yaxes(
            showline=True, 
            linewidth=1, 
            linecolor='#262626', 
            showgrid=True, 
            gridwidth=0.75, 
            gridcolor='rgba(235, 235, 235, 1)', 
            title_text=self.yTitle,
            tickformat=",",
            )
        
        self.fig.update_yaxes(selector=lambda axis: axis.overlaying, title_text='', showgrid=False)
        self._set_y_ranges(*self.yAxisRange)

    def boundYAxis(self):
        """Bound each axis to include zero and the full range of its traces."""
        if self.fig.data:
            self._set_y_ranges(0, 1)

    def _set_y_ranges(self, lower, scale):
        bounds = {}
        if not self.fig.data and not self.df.empty:
            bounds['yaxis'] = (self.df.min().min(), self.df.max().max())
        stacks = {}
        for trace in self.fig.data:
            if getattr(trace, 'y', None) is None:
                continue
            axis = 'yaxis' + (trace.yaxis or 'y')[1:]
            values = pd.Series(trace.y, index=trace.x, dtype=float)
            if getattr(trace, 'stackgroup', None):
                # Align stack layers by x, keeping each intermediate peak.
                key = (axis, trace.xaxis or 'x', trace.stackgroup)
                if key in stacks:
                    values = stacks[key].add(values, fill_value=0)
                stacks[key] = values
            minimum, maximum = values.min(), values.max()
            if pd.notna(maximum):
                low, high = bounds.get(axis, (minimum, maximum))
                bounds[axis] = min(low, minimum), max(high, maximum)

        for axis, (minimum, peak) in bounds.items():
            if pd.notna(peak):
                bottom = min(lower, minimum * scale) if lower == 0 else lower
                top = max(0, peak * scale)
                self.fig.update_layout({axis: dict(range=[bottom, top], autorange=False)})
    
    def scaleDTick(self):
        dateDifference = (self.df.index[-1]-self.df.index[0]).days
        if dateDifference < 1:
            dTick=86400000.0/24
        elif dateDifference < 2:
            dTick=86400000.0*0.25
        elif dateDifference < 7:
            dTick=86400000.0*1
        elif dateDifference < 14:
            dTick=86400000.0*1
        elif dateDifference < 24:
            dTick='D1'
        elif dateDifference < 32:
            dTick=86400000.0*3
        elif dateDifference < 168:
            dTick=86400000.0*7
        else:
            dTick='M1'
        return dTick
    
    def setYAxisRange(self):
        bounds = self.config['yAxisRange']
        if isinstance(bounds, str):
            bounds = bounds.split(',')
        error = 'yAxisRange must contain two finite numbers'
        if (not isinstance(bounds, (list, tuple)) or len(bounds) != 2
                or any(isinstance(x, bool) for x in bounds)):
            raise ValueError(error)
        try:
            lower, scale = map(float, bounds)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(error) from exc
        if not isfinite(lower) or not isfinite(scale):
            raise ValueError(error)
        self.yAxisRange = [lower, scale]

    def createTimeline(self, df):
        """Plot the first two event columns, using the datetime index or first column for dates."""
        import textwrap

        dates = df.index if isinstance(df.index, pd.DatetimeIndex) else pd.to_datetime(df.iloc[:, 0])
        if df.shape[1] == 1:
            details, names = dates, df.iloc[:, 0]
        else:
            details, names = df.iloc[:, 0], df.iloc[:, 1]
        start, end = dates.min(), dates.max()
        # Add just the time series
        self.fig.add_trace(
            go.Scatter(
                y=[0],
                x=[start],
                mode='lines',
                name=self.title,
                showlegend=False
            )
        )
        padding = timedelta(days=30)
        self.fig.update_xaxes(
            range=[start-padding, end+padding],
            tickfont=dict(
                size=15,
            ),
            ticklabelposition = 'outside right',
            title=self.xTitle,
        )

        yPos = [0, 0.3, 0.60, 0.9]
        for i, (timestamp, detail, name) in enumerate(zip(dates, details, names)):
            colour = 'rgba(8, 84, 158,1)'
            colour2 = 'rgba(255, 136, 62,1)'
            lines = textwrap.wrap(str(detail), width=13, break_long_words=False)
            self.fig.add_vline(x=timestamp, line_width=5, line_color=colour)
            self.fig.add_annotation(y=1-(yPos[i%4]),
                            yref='paper',
                            x=timestamp,
                            text=f"<b>{name}:<br>{'<br>'.join(lines)}</b>",
                            showarrow=False,
                            # yshift=20, 
                            xshift=-2.5,
                            xanchor='left',
                            font=dict(color = colour),
                            # xref="paper",
                            align='left',
                            bgcolor=f'rgba(255, 255, 255, 1)',
                            bordercolor=colour2,
                            borderwidth=3,
                            borderpad=2,
                            )
            
        self.fig.update_yaxes(
            visible = False,
            
        )
        return
    
    def sparklines(self, cols=None, colWidth=3, yTitles=None, **kwargs):
        if cols is None or len(cols) == 0:
            cols = self.df.columns
        if yTitles is None or len(yTitles) == 0:
            yTitles = ['' for col in cols]
        elif type(yTitles) is str:
            yTitles = [yTitles for col in cols]

        from math import ceil
        numRows = ceil(len(cols)/colWidth)
        fig = make_subplots(
            rows=numRows, 
            cols=colWidth,
            subplot_titles=[str(col) for col in cols]
        )
        
        self.full_setup(fig=fig)

        ctr = 0
        for row in range(1, numRows+1):
            for i, col in enumerate(cols[row*colWidth-colWidth:row*colWidth]):
                self.fig.add_trace(
                    go.Scatter(
                        x=self.df[col].dropna().index, 
                        y=self.df[col].dropna(),
                        name=str(col)
                    ),
                    row=row, 
                    col=i+1
                    )
                try:
                    self.fig.update_yaxes(title_text=yTitles[ctr], row=row, col=i+1)
                    # Simple and dirty, but also readable lol
                    ctr += 1
                except Exception as e:
                    raise IndexError("It's likely that you passed a list of the wrong length for your 'yTitles'") from e

        self.fig.update_layout(
            height=numRows*400, 
            width=self.config['plotWidth'],
            title_text=self.title,
        )

        self.fig.update_yaxes(autorange="max", autorangeoptions_include=0)
        return
