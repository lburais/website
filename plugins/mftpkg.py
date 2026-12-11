"""Generate a Pelican genealogy from a MacFamilyTree package."""

from __future__ import annotations

import logging
import re
import shutil
import sqlite3
import unicodedata
from contextlib import closing
from datetime import date
from pathlib import Path

from jinja2 import select_autoescape
from pelican import signals
from pelican.generators import Generator

logger = logging.getLogger(__name__)

PERSON, FAMILY, PERSON_EVENT, FAMILY_EVENT = 14, 13, 25, 24
SOURCE, NOTE, CITATION, PLACE = 10, 5, 32, 28
MEDIA_COLUMNS = {
    17: "ZAUDIOFILEIDENTIFIER",
    18: "ZPDFFILEIDENTIFIER",
    19: "ZPICTUREFILEIDENTIFIER",
    21: "ZVIDEOFILEIDENTIFIER",
}
MEDIA_SUFFIXES = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".pdf",
    ".mp3", ".m4a", ".wav", ".ogg", ".mp4", ".mov", ".webm",
}
EVENT_LABELS = {
    "BIRT": "Naissance", "BAPM": "Baptême", "CHR": "Baptême",
    "DEAT": "Décès", "BURI": "Sépulture", "CREM": "Crémation",
    "MARR": "Mariage", "DIV": "Divorce", "OCCU": "Profession",
    "RESI": "Résidence", "IMMI": "Immigration", "EMIG": "Émigration",
}
MONTHS = {
    name: month
    for month, names in enumerate((
        ("jan", "january", "janv", "janvier"),
        ("feb", "february", "fev", "fevr", "fevrier"),
        ("mar", "march", "mars"),
        ("apr", "april", "avr", "avril"),
        ("may", "mai"),
        ("jun", "june", "juin"),
        ("jul", "july", "juil", "juillet"),
        ("aug", "august", "aou", "aout"),
        ("sep", "sept", "september", "septembre"),
        ("oct", "october", "octobre"),
        ("nov", "november", "novembre"),
        ("dec", "december", "decembre"),
    ), 1)
    for name in names
}


def _birth_year(value):
    """Only unqualified dates with exactly one four-digit year are evidence."""
    if not value:
        return None
    value = value.strip()
    if re.fullmatch(r"\d{4}", value):
        year = int(value)
        return year if year > 0 else None
    match = re.fullmatch(r"(?:(\d{1,2})\s+)?([^\W\d_]+)\.?\s+(\d{4})", value)
    if not match:
        return None
    day, month, year_text = match.groups()
    month = unicodedata.normalize("NFKD", month).encode("ascii", "ignore").decode().lower()
    if month not in MONTHS:
        return None
    year = int(year_text)
    try:
        date(year, MONTHS[month], int(day or 1))
    except ValueError:
        return None
    return year


def _name(row):
    return " ".join(str(row[column]).strip() for column in
                    ("ZFIRSTNAME", "ZNAMEMIDDLE", "ZLASTNAME") if row[column]) or "Sans nom"


def _media_file(package, row):
    identifier = row[MEDIA_COLUMNS[row["Z_ENT"]]]
    if not identifier:
        return None
    resources = (package / "resources").resolve()
    path = (resources / identifier).resolve()
    if not path.is_relative_to(resources) or path.suffix.lower() not in MEDIA_SUFFIXES:
        logger.warning("Skipped media with an unsupported or unsafe path (id %s)", row["Z_PK"])
        return None
    if not path.is_file():
        logger.warning("Missing media file (id %s)", row["Z_PK"])
        return None
    return {"title": row["ZTITLE"] or path.name, "path": path,
            "url": f"media/{row['Z_PK']}{path.suffix.lower()}",
            "image": path.suffix.lower() in {".jpg", ".jpeg", ".png", ".gif", ".webp"}}


def load_package(package, *, include_living=False, minimum_age=120, today=None):
    """Read only publishable entities; never expose private people or records."""
    package = Path(package).expanduser()
    database = package / "database"
    if not database.is_file():
        raise FileNotFoundError("MacFamilyTree package has no database")
    if type(include_living) is not bool:
        raise ValueError("MFTPKG_INCLUDE_LIVING must be a boolean")
    if type(minimum_age) is not int or minimum_age < 1:
        raise ValueError("MFTPKG_MINIMUM_AGE must be a positive integer")
    today = today or date.today()
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("SELECT * FROM ZBASEOBJECT ORDER BY Z_PK").fetchall()
        by_type = {}
        for row in rows:
            by_type.setdefault(row["Z_ENT"], []).append(row)
        types = {row["Z_PK"]: row for row in db.execute("SELECT * FROM ZCONCLUSIONTYPE")}
        person_events = {}
        for row in by_type.get(PERSON_EVENT, []):
            person_events.setdefault(row["ZPERSON1"], []).append(row)

        people = {}
        for row in by_type.get(PERSON, []):
            if row["ZISPRIVATE"]:
                continue
            events = person_events.get(row["Z_PK"], [])
            deceased = False
            for event in events:
                kind = types.get(event["ZCONCLUSIONTYPE2"])
                if event["ZISPRIVATE"] or kind is None:
                    continue
                tag = kind["ZGEDCOMTAG"]
                year = _birth_year(event["ZDATE2"])
                if tag in {"DEAT", "BURI", "CREM"}:
                    deceased = True
                elif tag == "BIRT" and year is not None and year < today.year - minimum_age:
                    deceased = True
            if not (include_living or deceased):
                continue
            people[row["Z_PK"]] = {
                "id": row["Z_PK"], "name": _name(row), "surname": row["ZLASTNAME"] or "",
                "events": [], "parents": [], "children": [], "spouses": [],
                "notes": [], "media": [], "sources": [],
            }

        places = {row["Z_PK"]: row["ZCACHED_NORMALLOCATIONSTRING"]
                  for row in by_type.get(PLACE, [])
                  if not row["ZISPRIVATE"] and row["ZCACHED_NORMALLOCATIONSTRING"]}
        owners = dict(people)
        family_rows = {row["Z_PK"]: row for row in by_type.get(FAMILY, [])
                       if not row["ZISPRIVATE"]}
        children = {}
        for relation in db.execute("SELECT * FROM ZCHILDRELATION ORDER BY ZCUSTOMORDER, Z_PK"):
            children.setdefault(relation["ZFAMILY"], []).append(relation["ZCHILD"])
        safe_families = set()
        for family_id, row in family_rows.items():
            parent_ids = [pk for pk in (row["ZMAN"], row["ZWOMAN"]) if pk is not None]
            member_ids = parent_ids + children.get(family_id, [])
            if member_ids and all(pk in people for pk in member_ids):
                safe_families.add(family_id)
            for parent_id in parent_ids:
                parent = people.get(parent_id)
                if parent is None:
                    continue
                for other_id in parent_ids:
                    if other_id != parent_id and other_id in people and other_id not in parent["spouses"]:
                        parent["spouses"].append(other_id)
                for child_id in children.get(family_id, []):
                    if child_id in people:
                        if child_id not in parent["children"]:
                            parent["children"].append(child_id)
                        if parent_id not in people[child_id]["parents"]:
                            people[child_id]["parents"].append(parent_id)

        def add_event(row, type_column, recipients):
            if row["ZISPRIVATE"] or not recipients:
                return
            kind = types.get(row[type_column])
            tag = kind["ZGEDCOMTAG"] if kind else None
            label = EVENT_LABELS.get(tag) or (kind["ZTYPENAME"] if kind else None) or tag or "Événement"
            event = {"label": label, "date": row["ZDATE2"] or "",
                     "place": places.get(row["ZASSIGNEDPLACE"], ""),
                     "description": " — ".join(str(row[col]) for col in
                                                 ("ZUSERDESCRIPTION1", "ZCAUSE") if row[col]),
                     "notes": [], "sources": [], "media": []}
            owners[row["Z_PK"]] = event
            for person in recipients:
                person["events"].append(event)

        for row in by_type.get(PERSON_EVENT, []):
            person = people.get(row["ZPERSON1"])
            add_event(row, "ZCONCLUSIONTYPE2", [person] if person else [])
        for row in by_type.get(FAMILY_EVENT, []):
            family = family_rows.get(row["ZFAMILY"])
            if family is not None and row["ZFAMILY"] in safe_families:
                recipients = [people[pk] for pk in (family["ZMAN"], family["ZWOMAN"]) if pk in people]
                add_event(row, "ZCONCLUSIONTYPE1", recipients)

        for row in by_type.get(NOTE, []):
            owner = owners.get(row["ZOBJECT"])
            if owner is not None and not row["ZISPRIVATE"] and row["ZTEXT"]:
                owner["notes"].append(row["ZTEXT"])

        sources = {row["Z_PK"]: {"id": row["Z_PK"], "title": row["ZCACHED_TITLE"] or "Source sans titre",
                                 "author": row["ZAUTHORNAME"] or "", "date": row["ZCACHED_DATE"] or ""}
                   for row in by_type.get(SOURCE, []) if not row["ZISPRIVATE"]}
        for row in by_type.get(CITATION, []):
            owner = owners.get(row["ZSOURCECONTAINER"])
            source = sources.get(row["ZSOURCE"])
            if owner is not None and source is not None and not row["ZISPRIVATE"]:
                owner["sources"].append(source)

        media_rows = {row["Z_PK"]: row for entity in MEDIA_COLUMNS for row in by_type.get(entity, [])
                      if not row["ZISPRIVATE"]}
        media = {}
        for relation in db.execute("SELECT * FROM ZMEDIARELATION ORDER BY Z_PK"):
            owner = owners.get(relation["ZMEDIACONTAINER"])
            row = media_rows.get(relation["ZBASEMEDIA"])
            if owner is None or row is None:
                continue
            pk = row["Z_PK"]
            if pk not in media:
                media[pk] = _media_file(package, row)
            if media[pk] is not None:
                owner["media"].append(media[pk])

    ordered = sorted(people.values(), key=lambda p: (p["surname"].casefold(), p["name"].casefold(), p["id"]))
    place_index, source_index = {}, {}
    for person in ordered:
        for event in person["events"]:
            if event["place"]:
                place_index.setdefault(event["place"], {})[person["id"]] = person
        for owner in [person, *person["events"]]:
            for source in owner["sources"]:
                entry = source_index.setdefault(source["id"], {"source": source, "people": {}})
                entry["people"][person["id"]] = person
    return {"people": people, "ordered": ordered,
            "places": sorted(place_index.items(), key=lambda item: item[0].casefold()),
            "sources": sorted(source_index.values(), key=lambda entry: entry["source"]["title"].casefold()),
            "media": [item for item in media.values() if item is not None]}


class MftpkgGenerator(Generator):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        package = self.settings.get("MFTPKG_PATH")
        if not package:
            raise ValueError("Set MFTPKG_PATH to a MacFamilyTree .mftpkg package")
        if not self.settings.get("DELETE_OUTPUT_DIRECTORY"):
            raise ValueError("MFTPKG requires DELETE_OUTPUT_DIRECTORY=True to prevent stale private pages")
        self.data = load_package(package,
                                 include_living=self.settings.get("MFTPKG_INCLUDE_LIVING", False),
                                 minimum_age=self.settings.get("MFTPKG_MINIMUM_AGE", 120))
        self.env.autoescape = select_autoescape(("html", "xml"), default_for_string=True)

    def generate_output(self, writer):
        target = Path(self.output_path) / "genealogie"
        if target.exists():
            raise RuntimeError("The genealogy output directory was not cleaned; refusing to publish stale data")
        template = self.get_template("genealogie")
        relative = self.settings.get("RELATIVE_URLS", False)
        common = {"genealogy": self.data, "banner_title": "Généalogie"}
        for page, title in (("index", "Personnes"), ("lieux", "Lieux"), ("sources", "Sources")):
            writer.write_file(f"genealogie/{page}.html", template, self.context,
                              relative_urls=relative, section=page, heading=title, **common)
        for person in self.data["ordered"]:
            writer.write_file(f"genealogie/personnes/{person['id']}.html", template, self.context,
                              relative_urls=relative, section="personne", heading=person["name"],
                              person=person, **common)
        for media in self.data["media"]:
            destination = target / media["url"]
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(media["path"], destination)
        logger.info("Generated genealogy with %d people", len(self.data["ordered"]))


def get_generators(_):
    return MftpkgGenerator


def register():
    signals.get_generators.connect(get_generators)
