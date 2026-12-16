"""High-resolution PNG renders of a crate's ro-crate-preview.html, in three parts to place on slides: the root with
the inputs and folders, the other files, and the contextual entities. Rendered by a Chromium-based browser (Edge,
Chrome or Chromium) in headless mode, which is the only thing it needs besides FMI."""
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .preview import STYLE

PREVIEW_NAME = 'ro-crate-preview.html'
METADATA_NAME = 'ro-crate-metadata.json'
# The parts and their file names, in page order
PART_NAMES = ('root-inputs-and-folders', 'files', 'contextual-entities')
# Chromium cannot capture an image taller than this, in device pixels
MAX_RENDER_HEIGHT = 16384

# Edge first: every Windows has it, and a Chrome an organisation manages can hang in headless mode
BROWSER_NAMES = ('msedge', 'microsoft-edge', 'chrome', 'google-chrome', 'google-chrome-stable', 'chromium',
                 'chromium-browser')
BROWSER_PATHS = (
    r'%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe',
    r'%ProgramFiles%\Microsoft\Edge\Application\msedge.exe',
    r'%ProgramFiles%\Google\Chrome\Application\chrome.exe',
    r'%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe',
    r'%LocalAppData%\Google\Chrome\Application\chrome.exe',
    '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
)
# Seconds a browser gets to lay out or capture one page
BROWSER_TIMEOUT = 60

# The page as it prints: light colours whatever the system's, every collapsed part open, no Copy URL buttons
RENDER_STYLE = re.sub(r'@media \(prefers-color-scheme: dark\) \{.*?\}\n\}\n', '', STYLE, flags=re.DOTALL) + """\
button.copy { display: none; }
main > h2:first-child { margin-top: 0; }
table, .table-view { overflow: visible; max-height: none; }
"""

# Writes the page's height into the DOM, for --dump-dom to report
MEASURE_SCRIPT = ('<script>document.body.dataset.height = '
                  'Math.ceil(document.documentElement.getBoundingClientRect().height);</script>')

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
{style}</style>
</head>
<body>
<main>
{body}
</main>
{script}</body>
</html>
"""


def find_browser(browser=None):
    """The path of a Chromium-based browser: *browser* if given, else Edge, Chrome or Chromium on the PATH or in
    their usual install folders."""
    if browser:
        return str(browser)
    for name in BROWSER_NAMES:
        found = shutil.which(name)
        if found:
            return found
    for path in BROWSER_PATHS:
        expanded = os.path.expandvars(path)
        if '%' not in expanded and Path(expanded).is_file():
            return expanded
    raise FileNotFoundError('No Edge, Chrome or Chromium found to render the preview with: '
                            'install one, or pass its path as browser')


def split_preview(page, inputs=()):
    """The body of each part of a preview page, as (part name, HTML), leaving out parts with nothing in them.

    The root, inputs and folders: the title and description, the root dataset, any studies and assays, and among the
    files and folders the *inputs* (their @ids) and the folders (Datasets). The files: the rest of the files and
    folders. The contextual entities: the rest of the page.
    """
    body = page.split('<main', 1)[1].split('>', 1)[1].rsplit('</main>', 1)[0]
    # the title, description and link to the metadata, before the first heading
    preamble, _, rest = body.partition('<h2>')
    parts = {name: [] for name in PART_NAMES}
    parts['root-inputs-and-folders'].append(preamble.strip())
    # each chunk a heading and the sections under it
    chunks = [chunk for chunk in re.split(r'(?=<h2>)', '<h2>' + rest) if chunk] if rest else []
    for chunk in chunks:
        heading = re.match(r'<h2>(.*?)</h2>', chunk)
        sections = re.findall(r'<section class="entity".*?</section>', chunk, flags=re.DOTALL)
        title = heading.group(1)
        if title == 'Contextual entities':
            parts['contextual-entities'] += [heading.group(0)] + sections
        elif title == 'Files and folders':
            first = [section for section in sections if is_folder(section) or is_one_of(section, inputs)]
            files = [section for section in sections if section not in first]
            if first:
                parts['root-inputs-and-folders'] += [heading.group(0)] + first
            if files:
                parts['files'] += [heading.group(0)] + files
        else:
            parts['root-inputs-and-folders'] += [heading.group(0)] + sections
    return [(name, '\n'.join(part)) for name, part in parts.items() if part]


def is_folder(section):
    """Whether an entity's section is of a Dataset: a folder, such as an OME-Zarr store."""
    meta = re.search(r'<p class="meta">(.*?)</p>', section, flags=re.DOTALL)
    return meta is not None and 'href="http://schema.org/Dataset"' in meta.group(1)


def is_one_of(section, entity_ids):
    """Whether a section is of one of the entities *entity_ids*: its type line starts with the entity's @id."""
    meta = re.search(r'<p class="meta">(.*?)</p>', section, flags=re.DOTALL)
    starts = [(f'<code>{html.escape(entity_id)}</code>', f'<a href="{html.escape(entity_id)}"><code class="url">')
              for entity_id in entity_ids]
    return meta is not None and any(meta.group(1).startswith(start) for start in starts)


def run_inputs(crate_path):
    """The @ids of the inputs of the crate's runs: the objects of its CreateActions (none without metadata)."""
    path = Path(crate_path) / METADATA_NAME
    graph = json.loads(path.read_text(encoding='utf-8')).get('@graph', []) if path.is_file() else []
    actions = [entity for entity in graph if 'CreateAction' in as_list(entity.get('@type'))]
    return [ref['@id'] for action in actions for ref in as_list(action.get('object'))
            if isinstance(ref, dict) and '@id' in ref]


def as_list(value):
    return value if isinstance(value, list) else [] if value is None else [value]


def render_preview(crate_path, dest_path, scale=3, width=1000, browser=None):
    """Render a crate's ro-crate-preview.html to high-resolution PNGs, one per part of the page, e.g. to place on
    slides. Returns the paths of the PNGs written.

    The parts are the root dataset with the run's inputs and the folders (such as OME-Zarr stores), the other files,
    and the contextual entities: ``ro-crate-preview-1-root-inputs-and-folders.png``,
    ``ro-crate-preview-2-files.png`` and ``ro-crate-preview-3-contextual-entities.png`` in *dest_path* (created if
    needed), leaving out a part with nothing in it. Write them outside the crate's folder, or the crate holds files
    its metadata does not describe.

    *scale* is the number of pixels per CSS pixel (3: about 290 dpi on a slide), lowered for a part too tall for
    the browser to capture at it; *width* is the width of the page in CSS pixels. *browser* is the path of a
    Chromium-based browser (Edge, Chrome or Chromium), by default the one found on the PATH or in its usual folder.
    """
    page = (Path(crate_path) / PREVIEW_NAME).read_text(encoding='utf-8')
    browser = find_browser(browser)
    dest = Path(dest_path)
    dest.mkdir(parents=True, exist_ok=True)
    written = []
    with tempfile.TemporaryDirectory(prefix='fmi-render-') as work:
        work = Path(work)
        for index, (name, body) in enumerate(split_preview(page, run_inputs(crate_path)), start=1):
            # every collapsed part open, as a picture cannot open them
            body = body.replace('<details>', '<details open>')
            html_path = work / f'{name}.html'
            html_path.write_text(PAGE.format(style=RENDER_STYLE, body=body, script=MEASURE_SCRIPT),
                                 encoding='utf-8')
            height = measure_height(browser, html_path, width, work)
            part_scale = min(scale, MAX_RENDER_HEIGHT / height)
            png_path = dest / f'ro-crate-preview-{index}-{name}.png'
            run_browser(browser, work, f'--force-device-scale-factor={part_scale:g}',
                        f'--window-size={width},{height}', f'--screenshot={png_path}', html_path.as_uri())
            if not png_path.is_file():
                raise RuntimeError(f'{browser} wrote no screenshot of {name}')
            written.append(png_path)
    return written


def measure_height(browser, html_path, width, work):
    """The height in CSS pixels of a page laid out *width* wide."""
    dom = run_browser(browser, work, f'--window-size={width},100', '--dump-dom', html_path.as_uri())
    height = re.search(r'data-height="(\d+)"', dom)
    if height is None:
        raise RuntimeError(f'{browser} did not lay out {html_path.name}')
    return int(height.group(1))


def run_browser(browser, work, *args):
    """Run the browser headless with its own profile (so a browser already open is left alone); its output."""
    command = [browser, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
               '--no-default-browser-check', f'--user-data-dir={work / "profile"}', *args]
    linux = sys.platform.startswith('linux')
    if linux and hasattr(os, 'geteuid') and os.geteuid() == 0:
        # Chromium refuses to run as root, as in a container, with its sandbox on
        command.insert(1, '--no-sandbox')
    result = run_command(browser, command)
    if result.returncode != 0 and linux and '--no-sandbox' not in command and 'sandbox' in result.stderr.lower():
        # Linux without the sandbox set up (e.g. a CI runner, or user namespaces turned off): the browser only
        # opens pages FMI wrote, with every value escaped
        result = run_command(browser, [command[0], '--no-sandbox', *command[1:]])
    if result.returncode != 0:
        raise RuntimeError(f'{browser} failed: {result.stderr.strip()}')
    return result.stdout


def run_command(browser, command):
    """Run *command*, giving up after BROWSER_TIMEOUT."""
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace',
                              timeout=BROWSER_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'{browser} did not finish in headless mode within {BROWSER_TIMEOUT}s: '
                           'pass another browser') from None
