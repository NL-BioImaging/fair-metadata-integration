"""Tests for rendering a crate's preview to PNGs, one per part of the page."""
import re
import struct
import subprocess

import pytest

from fair_metadata_integration.cli import fmi_main
from fair_metadata_integration import preview_render
from fair_metadata_integration.preview_render import RENDER_STYLE, find_browser, run_inputs, split_preview
from test_metadata_integration import make_example_crate, make_segmentation_crate


def png_size(path):
    """The width and height of a PNG, from its header."""
    header = path.read_bytes()[:24]
    assert header[:8] == b'\x89PNG\r\n\x1a\n'
    return struct.unpack('>II', header[16:24])


def test_split_preview(tmp_path):
    crate = make_example_crate(tmp_path)
    parts = dict(split_preview((crate / 'ro-crate-preview.html').read_text(encoding='utf-8')))

    assert list(parts) == ['root-inputs-and-folders', 'files', 'contextual-entities']
    root_and_folders, files, contextual = parts.values()
    # the title and the root, then the folders: the OME-Zarr output, and the input outside the crate
    assert root_and_folders.startswith('<h1>')
    assert '<h2>Root dataset</h2>' in root_and_folders
    assert 'id="segmentation.ome.zarr"' in root_and_folders
    assert 'id="cells.ome.zarr"' in root_and_folders
    assert 'id="Nuclei.csv"' not in root_and_folders
    # the files, under the same heading
    assert files.startswith('<h2>Files and folders</h2>')
    assert 'id="Nuclei.csv"' in files
    assert 'id="config.yaml"' in files
    assert 'ome.zarr"' not in files
    assert contextual.startswith('<h2>Contextual entities</h2>')
    assert 'id="run"' in contextual
    # every section of the page in exactly one part
    page = (crate / 'ro-crate-preview.html').read_text(encoding='utf-8')
    assert sum(part.count('<section class="entity"') for part in parts.values()) == page.count(
        '<section class="entity"')
    # light colours whatever the system's
    assert 'prefers-color-scheme' not in RENDER_STYLE

    # an input that is a file goes with the root too, ahead of the folders as on the page
    crate = make_segmentation_crate(tmp_path / 'segmentation')
    inputs = run_inputs(crate)
    assert inputs == ['#tile.tif']
    first, files, _ = dict(split_preview((crate / 'ro-crate-preview.html').read_text(encoding='utf-8'),
                                         inputs)).values()
    assert re.findall(r'<section class="entity" id="([^"]+)"', first) == [
        'root', 'tile.tif', 'tile.ome.zarr', 'tile.ome.zarr-labels-mito']
    assert re.findall(r'<section class="entity" id="([^"]+)"', files) == [
        'mito_measurements.csv', 'config.yaml', 'parameters.yaml', 'README.md']


def test_render_preview(tmp_path):
    try:
        find_browser()
    except FileNotFoundError:
        pytest.skip('no Edge, Chrome or Chromium to render with')
    crate = make_example_crate(tmp_path)
    dest = tmp_path / 'renders'

    fmi_main(['render-preview', str(crate), str(dest), '--scale', '2', '--width', '800'])

    pngs = sorted(dest.iterdir())
    assert [png.name for png in pngs] == ['ro-crate-preview-1-root-inputs-and-folders.png',
                                          'ro-crate-preview-2-files.png', 'ro-crate-preview-3-contextual-entities.png']
    for png in pngs:
        width, height = png_size(png)
        assert width == 1600
        assert height > 400


def test_browser_without_its_sandbox_on_linux(tmp_path, monkeypatch):
    """On Linux without the browser's sandbox set up, as on a CI runner, it runs again without it."""
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        failed = '--no-sandbox' not in command
        return subprocess.CompletedProcess(command, 1 if failed else 0, stdout='<body data-height="42">',
                                           stderr='FATAL: The SUID sandbox helper binary was found, but is not '
                                                  'configured correctly.' if failed else '')

    monkeypatch.setattr(preview_render.subprocess, 'run', fake_run)
    monkeypatch.setattr(preview_render.sys, 'platform', 'linux')
    monkeypatch.setattr(preview_render.os, 'geteuid', lambda: 1000, raising=False)

    assert preview_render.measure_height('edge', tmp_path / 'page.html', 1000, tmp_path) == 42
    assert ['--no-sandbox' in command for command in commands] == [False, True]
    # any other failure is reported, not retried
    commands.clear()
    monkeypatch.setattr(preview_render.subprocess, 'run', lambda command, **kwargs: commands.append(command) or
                        subprocess.CompletedProcess(command, 1, stdout='', stderr='no display'))
    with pytest.raises(RuntimeError, match='no display'):
        preview_render.measure_height('edge', tmp_path / 'page.html', 1000, tmp_path)
    assert len(commands) == 1
