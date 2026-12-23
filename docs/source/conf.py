"""Sphinx configuration for Marcus AI documentation."""

import os
import sys
from datetime import datetime, timezone

from sphinx.ext.autodoc.mock import _MockObject

# A mocked class cannot be used in "A | B", which stops server.py importing.
_MockObject.__or__ = lambda self, other: self

# Add project root to path for autodoc
sys.path.insert(0, os.path.abspath("../.."))

# -- Project information -----------------------------------------------------
project = "Marcus"
copyright = f"{datetime.now(timezone.utc).year}, Marcus AI Contributors"
author = "Marcus AI Team"
release = "0.4.3"  # Update from your package version

# -- General configuration ---------------------------------------------------
extensions = [
    # Core Sphinx
    "sphinx.ext.autodoc",
    "sphinx.ext.apidoc",  # Writes one page per module at build time  # Auto-generate from docstrings
    "sphinx.ext.autosummary",  # Generate summary tables
    "sphinx.ext.napoleon",  # NumPy/Google docstring support
    "sphinx.ext.intersphinx",  # Link to other projects
    "sphinx.ext.viewcode",  # Add source code links
    "sphinx.ext.githubpages",  # GitHub Pages support
    # Enhanced features
    "sphinx_autodoc_typehints",  # Type hints in docs
    "sphinx_design",  # Cards, grids, tabs
    "myst_parser",  # Markdown support
    "sphinx_copybutton",  # Copy button for code blocks
    "sphinx_tabs.tabs",  # Tabbed content
    "sphinxcontrib.mermaid",  # Diagrams
]

# The code reference is generated on every build, so it cannot miss a module
# or keep one that was deleted. The pages are not committed.
apidoc_modules = [
    {
        "path": "../../src",
        "destination": "api/auto",
        "separate_modules": True,
        "module_first": True,
        "implicit_namespaces": True,
        "max_depth": 2,
        "automodule_options": {"members", "show-inheritance", "undoc-members"},
    }
]

# Autodoc settings
autodoc_default_options = {
    "members": True,
    "member-order": "bysource",
    "special-members": "__init__",
    "undoc-members": True,
    "exclude-members": "__weakref__",
}
autodoc_typehints = "description"
autodoc_class_signature = "separated"

# Mock imports for modules that are not needed for documentation
# This prevents import errors during doc builds
autodoc_mock_imports = [
    "anthropic",
    "structlog",
    "psutil",
    "mcp",
    "aiofiles",
    "numpy",
    "rich",
]

# Autosummary settings
autosummary_generate = True
autosummary_generate_overwrite = True

# Napoleon settings (for NumPy docstrings)
napoleon_google_docstring = True
napoleon_numpy_docstring = True
napoleon_include_init_with_doc = True
napoleon_include_private_with_doc = False
napoleon_include_special_with_doc = True
napoleon_use_admonition_for_examples = True
napoleon_use_admonition_for_notes = True
napoleon_use_admonition_for_references = True
napoleon_use_ivar = False
napoleon_use_param = True
napoleon_use_rtype = True
napoleon_preprocess_types = False
napoleon_type_aliases = None
napoleon_attr_annotations = True

# MyST settings (Markdown)
myst_enable_extensions = [
    "colon_fence",  # ::: fences
    "deflist",  # Definition lists
    "fieldlist",  # Field lists
    "html_admonition",  # HTML admonitions
    "html_image",  # HTML images
    "linkify",  # Auto-link URLs
    "replacements",  # Replacements
    "smartquotes",  # Smart quotes
    "substitution",  # Substitutions
    "tasklist",  # Task lists
]
# Only text that starts with http(s):// becomes a link. Otherwise a file
# name such as server.py turns into a link to a stranger's web domain.
myst_linkify_fuzzy_links = False
myst_heading_anchors = 3

# Suppress common warnings
suppress_warnings = [
    "misc.highlighting_failure",  # Suppress Pygments highlighting warnings
]

# Mermaid configuration
mermaid_version = "latest"
# Fit the box to the diagram; the default is always 500px tall.
mermaid_height = "auto"

# Templates
templates_path = ["_templates"]
# Running the tutorials' test leaves pytest's cache, README included, here.
# "modules" is a list apidoc writes; api/index.rst has its own.
exclude_patterns = ["**/.pytest_cache", "api/auto/modules.rst"]

# -- Options for HTML output -------------------------------------------------
html_theme = "pydata_sphinx_theme"
html_static_path = ["_static"]

html_theme_options = {
    # Header
    "logo": {
        "text": "Marcus",
    },
    # Navigation
    "navbar_start": ["navbar-logo"],
    "navbar_center": ["navbar-nav"],  # Shows top-level navigation
    "navbar_end": ["navbar-icon-links", "theme-switcher"],
    "navbar_persistent": ["search-button"],
    # Icons in header
    "icon_links": [
        {
            "name": "GitHub",
            "url": "https://github.com/painted-porch/marcus",
            "icon": "fa-brands fa-github",
            "type": "fontawesome",
        },
        {
            "name": "Discord",
            "url": "https://discord.gg/DZWTbXr4",
            "icon": "fa-brands fa-discord",
            "type": "fontawesome",
        },
    ],
    # Footer
    "footer_start": ["copyright"],
    "footer_end": ["sphinx-version", "theme-version"],
    # Sidebar
    "show_toc_level": 2,
    "navigation_depth": 4,
    "show_nav_level": 2,
    "collapse_navigation": False,
    # Search
    "search_bar_text": "Search docs...",
    # Misc
    "use_edit_page_button": True,
    "show_version_warning_banner": True,
}

html_context = {
    "github_user": "painted-porch",
    "github_repo": "marcus",
    "github_version": "main",
    "doc_path": "docs/source",
}

# The home page and the gallery have no section of their own to navigate.
html_sidebars = {
    "**": ["sidebar-nav-bs", "sidebar-ethical-ads"],
    "index": [],
    "gallery": [],
}

# Custom CSS/JS
html_css_files = [
    "custom.css",
]

# -- Intersphinx configuration -----------------------------------------------
intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "numpy": ("https://numpy.org/doc/stable/", None),
    "pandas": ("https://pandas.pydata.org/docs/", None),
}

# -- Copy button configuration -----------------------------------------------
copybutton_prompt_text = r">>> |\.\.\. |\$ |In \[\d*\]: | {2,5}\.\.\.: | {5,8}: "
copybutton_prompt_is_regexp = True


def _end_at_gallery(app, pagename, templatename, context, doctree):  # type: ignore
    """Drop the gallery's "Previous" and "Next" links, which lead off topic."""
    if pagename == "gallery":
        context["prev"] = context["next"] = None


def setup(app):  # type: ignore
    """Register the page hook with Sphinx."""
    app.connect("html-page-context", _end_at_gallery)
