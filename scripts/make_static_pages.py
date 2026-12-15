#!/usr/bin/env python3
"""Write every static page of the site and the sitemap.

The map and the ranking are drawn by JavaScript from JSON; these pages are plain
HTML that a search engine can read and that match what people search for — a
gmina, a Warsaw district, one school. All of them come from the same two exports
(docs/data/schools-base.json and schools-mean.json), prepared once:

  docs/gminy/     one page per gmina and per Warsaw district, their index and
                  pages.json for the app      (scripts/make_gmina_pages.py)
  docs/szkoly/    one page per school          (scripts/make_school_pages.py)
  docs/sitemap.xml  the three main pages and every page above

Run it after every export, and after any change to the two modules. Files are
rewritten only when their content changes, so a run that changes nothing leaves
git clean. Pages on disk that are no longer generated are reported, never
deleted. The run stops with an error if the copy of the app's colour rule no
longer matches docs/app.js, or if a powiat or gmina name has two spellings.

Usage
  uv run python scripts/make_static_pages.py
  uv run python scripts/make_static_pages.py --docs-dir /tmp/site   # write elsewhere, to look
"""

from __future__ import annotations

import argparse
from pathlib import Path

import make_gmina_pages as gmina_pages
import make_school_pages as school_pages

MAIN_PAGE_URLS = [
    f'{gmina_pages.SITE_URL}/',
    f'{gmina_pages.SITE_URL}/ranking.html',
    f'{gmina_pages.SITE_URL}/about.html',
]


def render_sitemap(gmina_slugs: list[str], school_rspos: list[int]) -> str:
    """Every page a search engine should know: main pages, gmina index, gmina and school pages."""
    urls = [
        *MAIN_PAGE_URLS,
        f'{gmina_pages.PAGES_URL}/',
        *(f'{gmina_pages.PAGES_URL}/{slug}.html' for slug in gmina_slugs),
        *(f'{school_pages.SCHOOL_PAGES_URL}/{rspo}.html' for rspo in school_rspos),
    ]
    lines = '\n'.join(f'  <url><loc>{url}</loc></url>' for url in urls)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- Written by scripts/make_static_pages.py: the three main pages, the gmina
     index, every gmina and district page and every school page, at their
     canonical addresses. help.html and methodology.html are redirect stubs and
     are left out on purpose. A hand-written page belongs in MAIN_PAGE_URLS in
     that script. No <lastmod>: Google trusts it only when it is kept accurate. -->
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{lines}
</urlset>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument(
        '--docs-dir',
        type=Path,
        default=gmina_pages.DOCS_DIRECTORY,
        help='where to write gminy/, szkoly/ and sitemap.xml (default: docs/)',
    )
    arguments = parser.parse_args()

    data = gmina_pages.prepare_page_data()
    gmina_slugs = gmina_pages.write_gmina_pages(data, arguments.docs_dir / 'gminy')
    school_rspos = school_pages.write_school_pages(data, arguments.docs_dir / 'szkoly')

    sitemap = render_sitemap(gmina_slugs, school_rspos)
    changed = gmina_pages.write_if_changed(arguments.docs_dir / 'sitemap.xml', sitemap)
    print(
        f'sitemap.xml: {sitemap.count("<loc>")} addresses '
        f'({"rewritten" if changed else "unchanged"})'
    )


if __name__ == '__main__':
    main()
