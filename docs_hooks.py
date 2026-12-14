"""MkDocs hooks for the docs site (see mkdocs.yml)."""
import re

# :func:`name` and the like, as mkdocstrings renders them: the role's text, then the name as code
ROLE = re.compile(r':(?:func|meth|class|mod|attr|data|obj):(<code>[^<]*</code>)')


def on_page_content(html, **kwargs):
    """Show a Sphinx role in a docstring as just its name, in code."""
    return ROLE.sub(r'\1', html)
