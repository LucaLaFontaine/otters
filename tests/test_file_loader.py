import importlib
import os
import sys
from unittest.mock import MagicMock, Mock

import openpyxl
import pandas as pd
import pytest
import yaml

from otters.wrangle import file_loader


@pytest.mark.parametrize("key", [None, "configured"])
def test_import_preserves_xlwings_environment(monkeypatch, key):
    if key is None:
        monkeypatch.delenv("XLWINGS_LICENSE_KEY", raising=False)
    else:
        monkeypatch.setenv("XLWINGS_LICENSE_KEY", key)
    importlib.reload(file_loader)
    assert os.environ.get("XLWINGS_LICENSE_KEY") == key


@pytest.mark.parametrize("recursive", [False, True])
def test_config_and_excel_discovery(tmp_path, monkeypatch, recursive):
    monkeypatch.chdir(tmp_path)
    child = tmp_path / "nested"
    child.mkdir()
    for folder, label in [(tmp_path, "root"), (child, "child")]:
        (folder / "config.yaml").write_text(f"{label}: true")
        pd.DataFrame({label + "_book": ["value", 7]}).to_excel(folder / "config.xlsx", index=False)

    expected = {"root": True, "root_book": {1: {"value": 7}}}
    if recursive:
        expected.update({"child": True, "child_book": {1: {"value": 7}}})
    assert file_loader.import_config(recursive=recursive) == expected
    assert file_loader.import_config(tmp_path, recursive=recursive) == expected
    for path in ("*", tmp_path, str(tmp_path / "*")):
        frames = file_loader.getExcelDFs(path, recursive=recursive)
        assert {frame.columns[0] for frame in frames} == {k for k in expected if k.endswith("_book")}


def test_empty_yaml_and_mixed_list(tmp_path):
    (tmp_path / "empty.config.yaml").touch()
    (tmp_path / "paths.config.yaml").write_text(r"paths: ['a\b', 1, null, false, {file: 'c\d'}]")
    assert file_loader.import_config(tmp_path) == {"paths": ["a/b", 1, None, False, {"file": "c/d"}]}


@pytest.mark.parametrize("text, cause", [("[]", TypeError), ("bad: [", yaml.YAMLError)])
def test_invalid_yaml_reports_file_and_original_error(tmp_path, text, cause):
    (tmp_path / "broken.config.yaml").write_text(text)
    with pytest.raises(ValueError, match="broken.config.yaml") as error:
        file_loader.import_config(tmp_path)
    assert isinstance(error.value.__cause__, cause)


def test_yaml_does_not_catch_interrupts(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").touch()
    monkeypatch.setattr(yaml, "load", Mock(side_effect=KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        file_loader.import_config(tmp_path)


def test_invoice_amounts_keep_numeric_cells_and_normalize_strings():
    amounts = pd.DataFrame({
        "volume": pd.Series(["1 234,50 Réelle", "2,50"], dtype="string"),
        "cost": pd.Series([12.5, "5 467,25 $"], dtype=object),
    })
    result = file_loader.standardize_num_format(amounts)
    assert result["volume"].tolist() == [1234.5, 2.5]
    assert result["cost $"].tolist() == [12.5, 5467.25]


def test_format_data_wraps_header_and_last_row(tmp_path):
    path = tmp_path / "wrap.xlsx"
    pd.DataFrame({"title": ["first", "last"]}).to_excel(path, index=False)
    file_loader.formatData(path)
    book = openpyxl.load_workbook(path)
    assert book.active["A1"].alignment.wrap_text
    assert book.active["A3"].alignment.wrap_text
    book.close()


def test_save2xl_fails_before_opening_excel(tmp_path, monkeypatch):
    excel = MagicMock()
    monkeypatch.setitem(sys.modules, "xlwings", excel)
    path = tmp_path / "unsupported.xlsx"
    with pytest.raises(NotImplementedError, match="save2xl"):
        file_loader.save2xl(pd.DataFrame(), file=str(path))
    excel.Book.assert_not_called()
    assert not path.exists()
