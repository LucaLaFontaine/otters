from importlib import resources
import sys
from unittest.mock import Mock

import pytest


def test_package_exports_and_graph_config():
    import otters
    from otters import formatData, import_config, str2dt

    exports = {}
    exec('from otters import *', exports)
    assert set(otters.__all__) <= exports.keys()
    assert [exports[k] for k in ('formatData', 'import_config', 'str2dt')] == [formatData, import_config, str2dt]
    assert resources.files('otters.vis').joinpath('conf.yaml').is_file()


@pytest.mark.skipif(sys.platform == 'win32', reason='Windows can launch PowerPoint')
def test_powerpoint_only_requires_com_at_use():
    from otters.drive.ppt_gen import PPTGen

    with pytest.raises(OSError, match='Windows'):
        PPTGen(None)


@pytest.mark.parametrize('path, expected', [
    ('C:/reports/Power report.pptx', r'C:\reports\Power report.pptx'),
    ('//server/share/reports/data.pptx', r'\\server\share\reports\data.pptx'),
])
def test_powerpoint_passes_windows_path_to_save_as(path, expected):
    from otters.drive.ppt_gen import PPTGen

    report = PPTGen.__new__(PPTGen)
    report.ppt = Mock()
    report.savePPT(path)
    report.ppt.SaveAs.assert_called_once_with(expected)
