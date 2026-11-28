# Famille Burais website

This repository contains the Famille Burais website, built with Pelican. Content
is written in reStructuredText and rendered with the custom theme in
`themes/global`.

## Requirements

- Python 3
- Packages listed in [`requirements.txt`](requirements.txt)

## Setup

Create and activate a virtual environment, then install the project dependencies:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Build and preview

Build the development site into `output/`:

```sh
make html
```

Serve the generated site locally:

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
- `plugins/` contains the local Pelican plugins.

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
