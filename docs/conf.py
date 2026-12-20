import os
import sys
from pathlib import Path
# sys.path.insert(0, os.path.abspath('..'))
sys.path.insert(0, str(Path('..', 'src').resolve()))

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

_pyproject = tomllib.loads(Path('..', 'pyproject.toml').read_text(encoding='utf-8'))

# Configuration file for the Sphinx documentation builder.
#
# For the full list of built-in configuration values, see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

# -- Project information -----------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#project-information

project = 'Otters'
copyright = '2025, Luca LaFontaine'
author = 'Luca LaFontaine'
release = _pyproject['project']['version']
version = release

# -- General configuration ---------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#general-configuration

extensions = ["myst_parser", "sphinx.ext.autodoc", "sphinx.ext.viewcode", "sphinx.ext.autosummary", "sphinx_design"] 
myst_enable_extensions = ["colon_fence"]
suppress_warnings = ["myst.header"]

templates_path = ['_templates']

exclude_patterns = [
    '_build',
    'Thumbs.db',
    '.DS_Store',
    "**.ipynb_checkpoints",
    # to ensure that include files (partial pages) aren't built, exclude them
    # https://github.com/sphinx-doc/sphinx/issues/1965#issuecomment-124732907
    "**/includes/**",
    "__pycache__",
    "*.pyc",
]

autodoc_mock_imports = ["win32com", "win32com.client"]

# -- Options for HTML output -------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#options-for-html-output

html_theme = "pydata_sphinx_theme"
html_theme_options = {
  "show_nav_level": 2
}
html_static_path = ['_static']
html_css_files = [
    'css/custom.css',
]
html_baseurl = "https://lucaclafontaine.github.io/otters/"
