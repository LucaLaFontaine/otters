import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

from otters.vis.graph import Graph


@pytest.mark.parametrize("method", ["addLines", "addAreaLines"])
@pytest.mark.parametrize("name, values", [(None, [5]), (42, [3, 5])])
def test_line_traces_with_numeric_or_unnamed_series(method, name, values):
    series = pd.Series(values, name=name)
    plot = Graph(series).plot
    getattr(plot, method)()

    trace, = plot.fig.data
    assert trace.name == ("0" if name is None else "42")
    assert list(trace.x) == list(series.index)
    assert list(trace.y) == values
    if len(values) == 1:
        assert 'markers' in trace.mode
    assert plot.fig.layout.yaxis.range == (0, 5.5)


def test_line_names_with_numeric_multiindex_levels():
    plot = Graph(pd.DataFrame({("meter", 7): [3, 4]})).plot
    plot.addAreaLines()
    plot.addLines(level=slice(0, 2))
    assert [trace.name for trace in plot.fig.data] == ["7", "meter_7"]


def test_bound_y_axis_uses_traces_on_each_axis():
    plot = Graph(pd.DataFrame({"unused": [100, 200]}), yTitle="Power").plot
    plot.fig.add_trace(go.Scatter(y=(1, 4)))
    plot.fig.add_trace(go.Scatter(y=np.array([np.nan, 8]), yaxis="y"))
    plot.fig.add_trace(go.Scatter(y=(2, 6), yaxis="y2"))
    plot.boundYAxis()

    assert plot.fig.layout.yaxis.range == (0, 8)
    assert plot.fig.layout.yaxis2.range == (0, 6)
    assert plot.fig.layout.yaxis.title.text == "Power"
    assert plot.fig.layout.yaxis2.showgrid is False


@pytest.mark.parametrize("width", [1, 2])
def test_sparkline_axes_are_independent_primary_axes(width):
    df = pd.DataFrame({"small": [1, 2], "large": [10, 20]})
    plot = Graph(df).plot
    columns = df.columns[:width]
    plot.sparklines(cols=columns, colWidth=width, yTitles=columns)
    plot.boundYAxis()

    axes = list(plot.fig.select_yaxes())
    assert len(axes) == width
    for axis, trace, col in zip(axes, plot.fig.data, columns):
        assert axis.showgrid is True
        assert axis.title.text == col
        assert axis.range == (0, df[col].max())
        assert list(trace.y) == list(df[col])


def test_numeric_sparkline_label():
    plot = Graph(pd.Series([1, 2], name=42)).plot
    plot.sparklines(colWidth=1)
    assert plot.fig.layout.annotations[0].text == "42"
    assert plot.fig.data[0].name == "42"


def test_stack_ranges_follow_cumulative_heights_by_axis_and_group():
    df = pd.DataFrame({"a": [10, 1], "b": [10, 1], "c": [6, 1], "d": [2, 7]})
    plot = Graph(df).plot
    plot.addAreaLines(["a", "b"])
    plot.addAreaLines(["c", "d"], yaxis="y2")
    plot.addAreaLines(["c"], stack_group="other")
    plot.addLines(["d"])

    assert plot.fig.layout.yaxis.range == pytest.approx((0, 22))
    assert plot.fig.layout.yaxis2.range == pytest.approx((0, 8.8))
    plot.boundYAxis()
    assert plot.fig.layout.yaxis.range == (0, 20)
    assert plot.fig.layout.yaxis2.range == (0, 8)


def test_single_axis_stack_aligns_points_and_includes_intermediate_heights():
    plot = Graph().plot
    fig = go.Figure([
        go.Scatter(x=[1, 2], y=[8, 2], stackgroup="power"),
        go.Scatter(x=[2, 3], y=[7, 0], stackgroup="power"),
        go.Scatter(x=[2, 3], y=[-2, 5], stackgroup="power"),
    ])
    plot.full_setup(fig)
    plot.boundYAxis()
    assert fig.layout.yaxis.range == (0, 9)


def test_stack_does_not_overflow_or_change_narrow_integer_readings():
    plot = Graph(pd.DataFrame([[150, 150]], dtype=np.uint8)).plot
    plot.addAreaLines()
    assert plot.fig.layout.yaxis.range == (0, 330)
    assert [trace.y[0] for trace in plot.fig.data] == [150, 150]


@pytest.mark.parametrize('first, bounds', [([-4, -2], (-13, 0)), ([-4, 10], (-13, 10))])
def test_stacked_bounds_include_negative_layers(first, bounds):
    plot = Graph(pd.DataFrame({'first': first, 'second': [-9, -2]})).plot
    plot.addAreaLines()
    lower, upper = plot.fig.layout.yaxis.range
    assert lower <= bounds[0] and upper >= bounds[1]
    plot.boundYAxis()
    assert plot.fig.layout.yaxis.range == bounds


@pytest.mark.parametrize("bounds", [[-1, 1.25], "-1, 1.25", "-1,1.25"])
def test_y_axis_range_accepts_two_numbers(bounds):
    plot = Graph(pd.Series([4, 8]), yAxisRange=bounds).plot
    assert plot.fig.layout.yaxis.range == (-1, 10)


@pytest.mark.parametrize("bounds", ["0, 1+2", "0, 1, 2", [0], [0, np.nan], "0, inf", [False, 1]])
def test_y_axis_range_rejects_invalid_values(bounds):
    with pytest.raises(ValueError, match="yAxisRange"):
        Graph(pd.Series([4, 8]), yAxisRange=bounds)


@pytest.mark.parametrize("layout", ["timestamp_column", "date_index", "name_only"])
def test_timeline_uses_supplied_events_without_mutating_them(layout):
    readings = pd.DataFrame({"kW": [1, 2]}, index=pd.date_range("2000-01-01", periods=2))
    dates = pd.to_datetime(["2025-04-03", "2025-04-01"])
    events = pd.DataFrame({"Timestamp": dates, "Name": ["Stop", "Start"], "extra": [1, 2]})
    if layout == "date_index":
        events.index = dates
        events["Timestamp"] = ["Thursday", "Tuesday"]
    elif layout == "name_only":
        events = events.set_index("Timestamp")[["Name"]]
    original = events.copy()

    plot = Graph(readings).plot
    plot.createTimeline(events)

    pd.testing.assert_frame_equal(events, original)
    padding = pd.Timedelta(days=30)
    assert plot.fig.layout.xaxis.range == (dates.min() - padding, dates.max() + padding)
    assert list(plot.fig.data[0].x) == [dates.min()]
    assert [line.x0 for line in plot.fig.layout.shapes] == list(dates)
    annotations = plot.fig.layout.annotations
    assert [label.x for label in annotations] == list(dates)
    assert "Stop" in annotations[0].text
    assert "Start" in annotations[1].text
    if layout == "date_index":
        assert "Thursday" in annotations[0].text


def test_timeline_labels_use_relative_height_not_reading_units():
    plot = Graph(pd.Series([0.01, 0.02]), xTitle='Date').plot
    plot.createTimeline(pd.DataFrame({'Timestamp': ['2025-01-01'], 'Name': ['Start']}))
    assert plot.fig.layout.annotations[0].yref == 'paper'
    assert plot.fig.layout.xaxis.title.text == 'Date'


def test_dash_callback_applies_tick_format_and_uses_all_observations():
    from otters.drive.dash import RegressionViewer
    from otters.model.Regression import Models

    x = pd.Series(range(8), index=pd.date_range('2025', periods=8, tz='UTC'), name='load')
    models = Models()
    models.regression(x, 2 * x.rename('kW') + 7, name='meter', end=x.index[5])
    viewer = RegressionViewer(models)
    callback = viewer.callback_map['bar-chart-card.children']['callback'].__wrapped__
    fig = callback({}, 'meter').children[0].figure
    assert fig.layout.xaxis.tickformat == '%Y-%m-%d'
    assert all(len(trace.x) == len(x) for trace in fig.data)
