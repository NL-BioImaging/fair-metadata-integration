"""Render a Mermaid diagram (.mmd) to PNG with a headless Chromium browser (Edge or Chrome).

    python docs/diagrams/render_mermaid.py docs/diagrams/metadata-flow.mmd

writes docs/diagrams/metadata-flow.png next to it (or the path given with --output).

Needs no Node or Mermaid CLI: the browser loads mermaid.js from the jsDelivr CDN, and Font
Awesome (for icons written as <i class='fa fa-...'>) from cdnjs (only the libraries are
downloaded; the diagram stays local) and takes a screenshot, which is then cropped
to the diagram. The background is transparent, so the diagram sits on a light or a dark page,
and arrows without a colour of their own are mid-grey, to show on either.
Needs Pillow for the cropping, and Edge or Chrome (or --browser).
"""
import argparse
import html
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MERMAID_URL = 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs'
BROWSERS = [
    r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
    r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
    r'C:\Program Files\Google\Chrome\Application\chrome.exe',
    '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    'microsoft-edge', 'google-chrome', 'chromium', 'chromium-browser',
]
PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8">
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/css/all.min.css">
<style>body {{ margin: 0; padding: 24px; background: transparent; font-family: "Segoe UI", Arial, sans-serif; }}</style>
</head><body>
<pre class="mermaid">{diagram}</pre>
<script type="module">
import mermaid from "{mermaid_url}";
mermaid.initialize({{startOnLoad: false, theme: "default", themeVariables: {{lineColor: "#8a8a8a"}}, flowchart: {{curve: "basis", htmlLabels: true}}}});
await mermaid.run();
</script>
</body></html>
"""


def find_browser():
    for browser in BROWSERS:
        if Path(browser).is_file():
            return browser
        found = shutil.which(browser)
        if found:
            return found
    return None


def render(diagram_path, output_path, browser, width=1600, height=1200, scale=2, margin=30):
    from PIL import Image

    diagram = Path(diagram_path).read_text(encoding='utf-8')
    with tempfile.TemporaryDirectory() as folder:
        page = Path(folder) / 'diagram.html'
        page.write_text(PAGE.format(diagram=html.escape(diagram), mermaid_url=MERMAID_URL), encoding='utf-8')
        screenshot = Path(folder) / 'screenshot.png'
        subprocess.run([browser, '--headless=new', '--disable-gpu', f'--force-device-scale-factor={scale}',
                        '--default-background-color=00000000',
                        f'--window-size={width},{height}', '--virtual-time-budget=15000',
                        f'--screenshot={screenshot}', page.as_uri()],
                       check=True, capture_output=True)
        image = Image.open(screenshot).convert('RGBA')
    box = image.getchannel('A').getbbox()
    if box is None:
        raise RuntimeError('Nothing was rendered: is the CDN reachable, and is the diagram valid Mermaid?')
    if box[2] >= image.width - 1 or box[3] >= image.height - 1:
        print('The diagram may be cut off: give a larger --width or --height', file=sys.stderr)
    box = (max(box[0] - margin, 0), max(box[1] - margin, 0),
           min(box[2] + margin, image.width), min(box[3] + margin, image.height))
    image.crop(box).save(output_path)


def main(args=None):
    parser = argparse.ArgumentParser(description='Render a Mermaid diagram to PNG with a headless browser.')
    parser.add_argument('diagram', help='the Mermaid file (.mmd)')
    parser.add_argument('--output', help='the PNG to write (default: the diagram with .png)')
    parser.add_argument('--browser', help='path of Edge or Chrome (default: found where they are usually installed)')
    parser.add_argument('--width', type=int, default=1600, help='window width in CSS pixels (default: 1600)')
    parser.add_argument('--height', type=int, default=1200, help='window height in CSS pixels (default: 1200)')
    args = parser.parse_args(args)
    browser = args.browser or find_browser()
    if browser is None:
        parser.error('no Edge or Chrome found: give its path with --browser')
    output = args.output or str(Path(args.diagram).with_suffix('.png'))
    render(args.diagram, output, browser, args.width, args.height)
    print(f'Written {output}')


if __name__ == '__main__':
    main()
