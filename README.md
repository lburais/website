# Famille Burais website

This repository contains the Famille Burais website, built with Pelican. Content
is written in reStructuredText and rendered with the custom theme in
`themes/global`. Pelican generates the genealogy section (`/genealogie`)
directly from a MacFamilyTree package.

## Requirements

- Python 3.11 or newer
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- Packages listed in [`requirements.txt`](requirements.txt)

## Setup

Install uv using its [installation instructions](https://docs.astral.sh/uv/getting-started/installation/),
then, from the website repository, create and activate a virtual environment and
install Pelican as a uv tool:

```sh
uv venv --python 3.11
source .venv/bin/activate
uv tool install 'pelican[markdown]'
uv pip install -r requirements.txt
```

The Pelican tool is installed in an isolated environment, not in `.venv`. The
last command also installs the site's dependencies into `.venv`, including
Pelican and Invoke, so the existing build and preview commands can use them
together.
If the tool commands are not on your `PATH`, run `uv tool update-shell` and
restart your shell.

## Genealogy from MacFamilyTree

The `mftpkg` Pelican plugin reads the package's SQLite database in read-only
mode on every build. Its person index and search, individual pages, ancestor
trees, family links, place and source indexes are inspired by
[Gramps DynamicWeb](https://github.com/gramps-project/addons-source/tree/maintenance/gramps61/DynamicWeb).
This is an independent implementation; Gramps is not required.

Data flow: MacFamilyTree `.mftpkg` → `plugins/mftpkg.py` → Pelican theme →
`output/genealogie/`. The package is read again on every build; no separate
generation step or copy into `content/` is needed.

Set `MFTPKG_PATH` in `pelicanconf.py` to the package directory, not its
`database` file. The current configuration assigns this path directly. To use
an environment variable instead, replace that assignment with
`MFTPKG_PATH = os.environ.get("MFTPKG_PATH")`, then export `MFTPKG_PATH`
before running Pelican or Invoke. Exporting it alone does not override the
current direct assignment.

The directory must contain `database`; supported media are copied from its
`resources/` directory. Missing and unsupported media are reported as
warnings. People, primary names, public events, parent/child and spouse links,
places, cited sources, notes and media directly attached to published people
or events are supported. Family events are published only when all known
family members are publishable. Alternate names, family notes and citations,
place hierarchies and other relationships or media types are not imported.
The ancestor tree shows up to four generations of parents. Supported media
extensions are JPEG, PNG, GIF, WebP, PDF, MP3, M4A, WAV, OGG, MP4, MOV and
WebM; files outside the package's `resources/` directory are skipped.

### Privacy

**The current `pelicanconf.py` sets `MFTPKG_INCLUDE_LIVING = True`: people
without evidence of death can therefore be published.** Set it to `False`
to exclude them. Records marked private remain excluded in either mode.

With `MFTPKG_INCLUDE_LIVING = False`, the plugin includes a person only if a
non-private death, burial or cremation event exists, or an unqualified birth
date has a year strictly earlier than the current year minus
`MFTPKG_MINIMUM_AGE` (120 in the current configuration). The cutoff uses the
year only. A death event or old birth date is not a guarantee of death, and
free text, sources and media can contain information about other people.
Inspect and, where necessary, redact the generated site before publishing.
Previously published copies must also be removed from the deployment target.

The generator requires `DELETE_OUTPUT_DIRECTORY = True` and refuses to write
if `/genealogie` remains in the output after cleanup, to avoid retaining old
pages when privacy settings change. Do not retain that directory through
`OUTPUT_RETENTION`. Pelican cleans the output directory during the build;
do not keep manually managed files there.

## Build and preview

Build the development site into `output/`:

```sh
make html
```

Make sure `MFTPKG_PATH` points to an accessible package before building.
Build and serve the site locally:

```sh
make serve PORT=8000
```

The site is then available at <http://localhost:8000>. To build with production
settings, use:

```sh
invoke preview
```

## Project structure

- `content/pages/` contains standalone pages.
- `content/articles/` contains articles; nested source directories are mirrored
  under `output/articles/`.
- `themes/global/templates/` contains the page templates.
- `themes/global/static/` contains theme stylesheets and images.
- `plugins/mftpkg.py` generates the genealogy pages using
  `themes/global/templates/genealogie.html` and
  `themes/global/static/css/genealogie.css`.
- `plugins/` contains the other local Pelican plugins.

Trip cards open a printable trip book with a cover, contents, route and a section
for each footprint; companions appear on the cover. The contents links to each
section in trip order. Clicking the cover image returns to the corresponding
service's trip list. Footprint links point directly to their sections in the trip
book; footprint HTML pages redirect there as well.
Clicking a carousel photo opens a full-resolution viewer for that footprint's
photos, with previous/next controls and keyboard navigation.
New trip articles use the `findpenguins_trip` template; the older `trip` template
remains supported.
Route transport statistics show an icon for each transport type above its distance.
The trip book uses square pages and a table of contents with up to 20 steps per
column; columns wrap on narrow screens and long page contents can be scrolled.
The itinerary uses the trip's `TripSatelliteMap` when available, falling back
to `TripMap` for older trips or when satellite imagery could not be generated.
When the matching `.inc` file is present beside the map, its photo bubbles
link to the corresponding footprint sections. Rescrape and reconvert older
trips to generate these overlays.
Trip titles retain their original flag emoji; the trip cards and PDF headings do
not add flags to them. Country and footprint flag images are shared under
`output/flags/`, copied from `content/articles/findpenguins/flags/`. Scraped
trips provide `CountryFlags` as semicolon-separated `name|flags/path.webp` pairs
and footprint `Flag` paths for the separate country details. Rescrape older trips
and reconvert their archives to restore flags previously removed from titles.

The `weasypdf` plugin generates one PDF per `findpenguins` trip, including its
`footprint` articles. With the default filename, PDFs are written to
`output/voyages-<trip-slug>.pdf`.

The `pdfreader` plugin generates one article under `output/articles/documents/`
for each PDF in `content/documents/`; the source PDF is copied alongside its
HTML article. Extracted images are stored under `content/documents/<slug>/`
and linked from there; PDFs elsewhere in the content tree are skipped.

The production site URL is configured in `publishconf.py`. Set
`DEPLOY_TARGET=github` when building for GitHub Pages; otherwise the production
configuration uses the primary domain.
