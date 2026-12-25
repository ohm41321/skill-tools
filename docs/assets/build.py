# /// script
# requires-python = ">=3.9"
# dependencies = ["playwright", "pillow"]
# ///
"""Draw the README pictures: `uv run docs/assets/build.py`. Needs Google Chrome, and the fonts of macOS for the same look."""
import io
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE.parents[1] / 'examples/room-booking/OVERVIEW.html'
# name, first and last element of the example page that are in the picture
CROPS = [('page-what', 'h1', '#what'), ('page-hidden', '#hidden', '#hidden .rows > :nth-child(3)'), ('page-flow', '#works', '#flow-1')]
BOX = '''([first, last]) => {
  const top = document.querySelector(first).getBoundingClientRect().top + scrollY - 32;
  return {x: 0, y: top, width: innerWidth, height: document.querySelector(last).getBoundingClientRect().bottom + scrollY + 10 - top};
}'''


def save(png, name, frame=None):
    """A page gets round corners and a thin frame, because its background is that of GitHub. Colours stay as they are:
    with a small palette the pale boxes disappear into the paper."""
    picture = Image.open(io.BytesIO(png)).convert('RGBA')
    if frame:
        box, mask = (0, 0, picture.width - 1, picture.height - 1), Image.new('L', picture.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle(box, 24, fill=255)
        ImageDraw.Draw(picture).rounded_rectangle(box, 24, outline=frame, width=3)
        picture.putalpha(mask)
    picture.save(HERE / name, optimize=True)
    print(name, picture.size, (HERE / name).stat().st_size // 1024, 'KB')


with sync_playwright() as p:
    browser = p.chromium.launch(channel='chrome')
    for theme in ('light', 'dark'):
        page = browser.new_page(viewport={'width': 1280, 'height': 600}, color_scheme=theme, device_scale_factor=2)
        for lang in ('en', 'th'):
            page.goto(f'{(HERE / "banner.html").as_uri()}?lang={lang}&theme={theme}')
            page.wait_for_selector('body[data-ready]')
            save(page.locator('#banner').screenshot(omit_background=True), f'banner-{lang}-{theme}.png')
        page.set_viewport_size({'width': 1000, 'height': 900})
        page.goto(EXAMPLE.as_uri())
        for name, first, last in CROPS:
            save(page.screenshot(full_page=True, clip=page.evaluate(BOX, [first, last])), f'{name}-{theme}.png',
                 '#d1d9e0' if theme == 'light' else '#3d444d')
    browser.close()
