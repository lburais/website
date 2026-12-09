"""
Load a MacFamilyTree ``.mftpkg`` package into a Betty ancestry.

A package is a directory with a Core Data SQLite store (``database``) and a
``resources`` directory holding the media files.
"""

from __future__ import annotations

import mimetypes
import re
import sqlite3
import unicodedata
from contextlib import closing
from logging import getLogger
from pathlib import Path
from typing import TYPE_CHECKING, Any

from geopy import Point

from betty.ancestry.citation import Citation
from betty.ancestry.event import Event
from betty.ancestry.event_type.event_types import (
    Adoption,
    BarMitzvah,
    BatMitzvah,
    Baptism,
    Birth,
    Burial,
    Confirmation,
    Cremation,
    Death,
    Divorce,
    DivorceAnnouncement,
    Emigration,
    Engagement,
    Funeral,
    Immigration,
    Marriage,
    MarriageAnnouncement,
    Occupation,
    Residence,
    Retirement,
    Unknown as UnknownEventType,
    Will,
)
from betty.ancestry.file import File
from betty.ancestry.file_reference import FileReference
from betty.ancestry.gender.genders import Female, Male
from betty.ancestry.gender.genders import Unknown as UnknownGender
from betty.ancestry.link import Link
from betty.ancestry.name import Name
from betty.ancestry.note import Note
from betty.ancestry.person import Person
from betty.ancestry.person_name import PersonName
from betty.ancestry.place import Place
from betty.ancestry.presence import Presence
from betty.ancestry.presence_role.presence_roles import Subject
from betty.ancestry.source import Source
from betty.date import Date, DateRange
from betty.media_type import InvalidMediaType, MediaType

if TYPE_CHECKING:
    from betty.ancestry import Ancestry
    from betty.date import Datey
    from betty.model import Entity
    from betty.plugin import PluginRepository
    from betty.ancestry.gender import Gender

# Entity numbers in the Core Data store (``Z_PRIMARYKEY``).
_NOTE, _SOURCE, _FAMILY, _PERSON = 5, 10, 13, 14
_MEDIA_PDF, _MEDIA_PICTURE, _MEDIA_URL = 18, 19, 20
_MEDIA_AUDIO, _MEDIA_VIDEO = 17, 21
_FAMILY_EVENT, _PERSON_EVENT = 24, 25

_MEDIA_FILE_COLUMNS = {
    _MEDIA_PICTURE: "ZPICTUREFILEIDENTIFIER",
    _MEDIA_PDF: "ZPDFFILEIDENTIFIER",
    _MEDIA_AUDIO: "ZAUDIOFILEIDENTIFIER",
    _MEDIA_VIDEO: "ZVIDEOFILEIDENTIFIER",
}

_EVENT_TYPES = {
    "ADOP": Adoption,
    "BAPM": Baptism,
    "BARM": BarMitzvah,
    "BASM": BatMitzvah,
    "BIRT": Birth,
    "BURI": Burial,
    "CHR": Baptism,
    "CHRA": Baptism,
    "CONF": Confirmation,
    "CREM": Cremation,
    "DEAT": Death,
    "DIV": Divorce,
    "DIVF": DivorceAnnouncement,
    "EMIG": Emigration,
    "ENGA": Engagement,
    "FUNE": Funeral,
    "IMMI": Immigration,
    "MARB": MarriageAnnouncement,
    "MARR": Marriage,
    "MRCI": Marriage,
    "MRRE": Marriage,
    "OCCU": Occupation,
    "RESI": Residence,
    "RETI": Retirement,
    "WILL": Will,
}

_MONTHS = {
    "jan": 1,
    "janv": 1,
    "feb": 2,
    "fev": 2,
    "fevr": 2,
    "mar": 3,
    "mars": 3,
    "apr": 4,
    "avr": 4,
    "may": 5,
    "mai": 5,
    "jun": 6,
    "juin": 6,
    "jul": 7,
    "juil": 7,
    "aug": 8,
    "aou": 8,
    "aout": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}
_MONTH_NAMES = {
    "january": 1,
    "janvier": 1,
    "february": 2,
    "fevrier": 2,
    "april": 4,
    "avril": 4,
    "june": 6,
    "july": 7,
    "juillet": 7,
    "august": 8,
    "september": 9,
    "septembre": 9,
    "october": 10,
    "octobre": 10,
    "november": 11,
    "novembre": 11,
    "december": 12,
    "decembre": 12,
}
_FUZZY = {"about", "abt", "circa", "ca", "est", "env", "environ", "vers"}
_AFTER = {"aft", "after", "apres", ">"}
_BEFORE = {"bef", "before", "avant", "<"}


def _fold(word: str) -> str:
    return (
        unicodedata.normalize("NFKD", word)
        .encode("ascii", "ignore")
        .decode()
        .lower()
        .rstrip(".")
    )


def _parse_date(text: str | None) -> Date | None:
    if not text:
        return None
    day = month = year = None
    for token in re.findall(r"\d+|[^\W\d_]+", text):
        if token.isdigit():
            if len(token) >= 3:
                year = int(token)
            elif day is None:
                day = int(token)
        else:
            folded = _fold(token)
            month = _MONTH_NAMES.get(folded, _MONTHS.get(folded, month))
    if year is None:
        return None
    if month is None:
        day = None
    return Date(year, month, day)


def parse_datey(text: str | None) -> Datey | None:
    """
    Parse a MacFamilyTree date string.

    Supports plain dates (``12 janv. 1900``, ``mars 1900``, ``1900``),
    fuzzy dates, ``before``/``after`` and ``between X and Y`` ranges, in
    English and French.
    """
    if not text:
        return None
    words = [_fold(word) for word in re.findall(r"[<>]|[^\W\d_]+", text)]
    lowered = text.lower()
    between = re.match(r"\s*(?:bet|between|entre|from|de)\b\.?(.+?)\b(?:and|et|to|a)\b(.+)", lowered)
    if between:
        return DateRange(_parse_date(between.group(1)), _parse_date(between.group(2)))
    date = _parse_date(text)
    if date is None:
        return None
    leading = words[0] if words else ""
    if leading in _AFTER:
        return DateRange(date, start_is_boundary=True)
    if leading in _BEFORE:
        return DateRange(None, date, end_is_boundary=True)
    if leading in _FUZZY:
        date.fuzzy = True
    return date


def _label_from_identifier(identifier: str | None) -> str | None:
    if not identifier:
        return None
    label = identifier.rsplit("_", 1)[-1]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", label)


def _decimal_degrees(
    degrees: str | None, minutes: str | None, seconds: str | None, negative: bool
) -> float:
    value = (
        float(degrees or 0) + float(minutes or 0) / 60 + float(seconds or 0) / 3600
    )
    return -value if negative else value


class MftpkgLoader:
    """
    Load a ``.mftpkg`` package into an ancestry.
    """

    def __init__(self, ancestry: Ancestry, *, genders: PluginRepository[Gender]):
        self._ancestry = ancestry
        self._genders = genders
        self._logger = getLogger(__name__)
        self._persons: dict[int, Person] = {}
        self._places: dict[int, Place] = {}
        self._sources: dict[int, Source] = {}
        self._files: dict[int, File] = {}
        self._owners: dict[tuple[int, int], Entity] = {}
        self._family_events: dict[int, list[Event]] = {}
        self._package = Path()

    def _add(self, entity: Entity) -> None:
        self._ancestry.add(entity)

    async def load(self, package: Path) -> None:
        """
        Load the package at the given path.
        """
        database = package / "database"
        if not database.is_file():
            raise FileNotFoundError(f"{package} is not a MacFamilyTree package: no database found.")
        self._package = package
        with closing(
            sqlite3.connect(f"file:{database}?mode=ro", uri=True)
        ) as connection:
            connection.row_factory = sqlite3.Row
            self._db = connection
            await self._load_persons()
            self._load_additional_names()
            self._load_places()
            self._load_sources()
            self._load_files()
            self._load_families()
            self._load_person_events()
            self._load_notes()
            self._load_citations()
            self._load_media_relations()

    def _rows(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        return self._db.execute(sql, args).fetchall()

    def _own(self, entity_type: int, pk: int, entity: Entity) -> None:
        self._owners[(entity_type, pk)] = entity

    async def _load_persons(self) -> None:
        male = await self._genders.new_target(Male)
        female = await self._genders.new_target(Female)
        unknown = await self._genders.new_target(UnknownGender)
        for row in self._rows(
            "SELECT * FROM ZBASEOBJECT WHERE Z_ENT = ? ORDER BY Z_PK", _PERSON
        ):
            person = Person(
                id=f"I{row['ZGEDCOMID']}",
                gender={0: male, 1: female}.get(row["ZGENDER"], unknown),
                private=True if row["ZISPRIVATE"] else None,
            )
            individual = " ".join(
                part for part in (row["ZFIRSTNAME"], row["ZNAMEMIDDLE"]) if part
            )
            if individual or row["ZLASTNAME"]:
                PersonName(
                    person=person,
                    individual=individual or None,
                    affiliation=row["ZLASTNAME"] or None,
                )
            self._persons[row["Z_PK"]] = person
            self._own(_PERSON, row["Z_PK"], person)
            self._add(person)

    def _load_additional_names(self) -> None:
        for row in self._rows("SELECT * FROM ZADDITIONALNAME ORDER BY Z_PK"):
            person = self._persons.get(row["ZPERSON"])
            individual = " ".join(
                part for part in (row["ZFIRSTNAME"], row["ZNAMEMIDDLE"]) if part
            )
            if person is None or not (individual or row["ZLASTNAME"]):
                continue
            PersonName(
                person=person,
                individual=individual or None,
                affiliation=row["ZLASTNAME"] or None,
            )

    def _load_places(self) -> None:
        coordinates = {
            row["ZPLACE"]: row
            for row in self._rows(
                "SELECT * FROM ZCOORDINATE WHERE ZPLACE IS NOT NULL"
            )
        }
        for row in self._rows(
            "SELECT * FROM ZBASEOBJECT WHERE Z_ENT = 28 ORDER BY Z_PK"
        ):
            name = row["ZCACHED_NORMALLOCATIONSTRING"]
            names = [Name(name)] if name else []
            names.extend(
                Name(alternate.strip())
                for alternate in (row["ZALTERNATEPLACENAMES"] or "").split("\n")
                if alternate.strip()
            )
            place = Place(id=f"L{row['ZGEDCOMID']}", names=names)
            coordinate = coordinates.get(row["Z_PK"])
            if coordinate is not None and coordinate["ZLATITUDEDEGREES"]:
                place.coordinates = Point(
                    _decimal_degrees(
                        coordinate["ZLATITUDEDEGREES"],
                        coordinate["ZLATITUDEMINUTES"],
                        coordinate["ZLATITUDESECONDS"],
                        bool(coordinate["ZLATITUDEISSOUTH"]),
                    ),
                    _decimal_degrees(
                        coordinate["ZLONGITUDEDEGREES"],
                        coordinate["ZLONGITUDEMINUTES"],
                        coordinate["ZLONGITUDESECONDS"],
                        bool(coordinate["ZLONGITUDEISWEST"]),
                    ),
                )
            self._places[row["Z_PK"]] = place
            self._add(place)

    def _load_sources(self) -> None:
        for row in self._rows(
            "SELECT * FROM ZBASEOBJECT WHERE Z_ENT = ? ORDER BY Z_PK", _SOURCE
        ):
            source = Source(
                row["ZCACHED_TITLE"],
                id=f"S{row['ZGEDCOMID']}",
                author=row["ZAUTHORNAME"] or None,
                date=parse_datey(row["ZCACHED_DATE"]),
            )
            self._sources[row["Z_PK"]] = source
            self._own(_SOURCE, row["Z_PK"], source)
            self._add(source)
            if row["ZTEXT1"]:
                self._add(Note(str(row["ZTEXT1"]), id=f"NS{row['ZGEDCOMID']}", entity=source))

    def _load_files(self) -> None:
        resources = self._package / "resources"
        missing = 0
        for entity_type, column in _MEDIA_FILE_COLUMNS.items():
            for row in self._rows(
                "SELECT * FROM ZBASEOBJECT WHERE Z_ENT = ? ORDER BY Z_PK", entity_type
            ):
                identifier = row[column]
                if not identifier:
                    continue
                path = resources / identifier
                if not path.is_file():
                    missing += 1
                    continue
                file = File(path, id=f"M{row['ZGEDCOMID']}")
                guessed, _ = mimetypes.guess_type(path.name)
                if guessed:
                    try:
                        file.media_type = MediaType(guessed)
                    except InvalidMediaType:
                        pass
                if "ZTITLE" in row.keys() and row["ZTITLE"]:
                    file.description = row["ZTITLE"]
                self._files[row["Z_PK"]] = file
                self._own(entity_type, row["Z_PK"], file)
                self._add(file)
        if missing:
            self._logger.warning(
                f"{missing} media files are missing from the package's resources directory and were skipped."
            )

    def _event_type(self, type_pk: int | None) -> tuple[Any, str | None]:
        row = self._db.execute(
            "SELECT ZGEDCOMTAG, ZIDENTIFIER, ZTYPENAME FROM ZCONCLUSIONTYPE WHERE Z_PK = ?",
            (type_pk,),
        ).fetchone()
        if row is None:
            return UnknownEventType(), None
        event_type_class = _EVENT_TYPES.get(row["ZGEDCOMTAG"])
        if event_type_class is not None:
            return event_type_class(), None
        label = row["ZTYPENAME"] or _label_from_identifier(row["ZIDENTIFIER"])
        if label == "Residence":
            return Residence(), None
        return UnknownEventType(), label

    def _build_event(self, row: sqlite3.Row, prefix: str, type_column: str) -> Event:
        event_type, label = self._event_type(row[type_column])
        description = " - ".join(
            part
            for part in (row["ZUSERDESCRIPTION1"], row["ZCAUSE"] if "ZCAUSE" in row.keys() else None)
            if part
        )
        event = Event(
            id=f"{prefix}{row['ZGEDCOMID']}",
            event_type=event_type,
            name=label,
            description=description or None,
            date=parse_datey(row["ZDATE2"]),
            place=self._places.get(row["ZASSIGNEDPLACE"]),
        )
        self._add(event)
        return event

    def _load_families(self) -> None:
        families = {
            row["Z_PK"]: row
            for row in self._rows(
                "SELECT * FROM ZBASEOBJECT WHERE Z_ENT = ?", _FAMILY
            )
        }
        for relation in self._rows(
            "SELECT * FROM ZCHILDRELATION ORDER BY ZFAMILY, ZCUSTOMORDER"
        ):
            family = families.get(relation["ZFAMILY"])
            child = self._persons.get(relation["ZCHILD"])
            if family is None or child is None:
                continue
            for parent_pk in (family["ZMAN"], family["ZWOMAN"]):
                parent = self._persons.get(parent_pk)
                if parent is not None:
                    child.parents.add(parent)
        for row in self._rows(
            "SELECT * FROM ZBASEOBJECT WHERE Z_ENT = ? ORDER BY Z_PK", _FAMILY_EVENT
        ):
            family = families.get(row["ZFAMILY"])
            if family is None:
                continue
            event = self._build_event(row, "EF", "ZCONCLUSIONTYPE1")
            for spouse_pk in (family["ZMAN"], family["ZWOMAN"]):
                spouse = self._persons.get(spouse_pk)
                if spouse is not None:
                    Presence(spouse, Subject(), event)
            self._family_events.setdefault(row["ZFAMILY"], []).append(event)
            self._own(_FAMILY_EVENT, row["Z_PK"], event)
        for family_pk in families:
            for event in self._family_events.get(family_pk, [])[:1]:
                self._own(_FAMILY, family_pk, event)

    def _load_person_events(self) -> None:
        for row in self._rows(
            "SELECT * FROM ZBASEOBJECT WHERE Z_ENT = ? ORDER BY Z_PK", _PERSON_EVENT
        ):
            person = self._persons.get(row["ZPERSON1"])
            if person is None:
                continue
            event = self._build_event(row, "E", "ZCONCLUSIONTYPE2")
            Presence(person, Subject(), event)
            self._own(_PERSON_EVENT, row["Z_PK"], event)

    def _owner_of(self, owner_pk: int | None) -> Entity | None:
        if owner_pk is None:
            return None
        row = self._db.execute(
            "SELECT Z_ENT FROM ZBASEOBJECT WHERE Z_PK = ?", (owner_pk,)
        ).fetchone()
        return None if row is None else self._owners.get((row["Z_ENT"], owner_pk))

    def _load_notes(self) -> None:
        for row in self._rows(
            "SELECT * FROM ZBASEOBJECT WHERE Z_ENT = ? ORDER BY Z_PK", _NOTE
        ):
            if not row["ZTEXT"]:
                continue
            owner = self._owner_of(row["ZOBJECT"])
            if owner is None:
                self._logger.warning(f"Note {row['ZGEDCOMID']} has no supported owner and was skipped.")
                continue
            self._add(Note(row["ZTEXT"], id=f"N{row['ZGEDCOMID']}", entity=owner))

    def _load_citations(self) -> None:
        for row in self._rows(
            "SELECT * FROM ZBASEOBJECT WHERE Z_ENT = 32 ORDER BY Z_PK"
        ):
            source = self._sources.get(row["ZSOURCE"])
            owner = self._owner_of(row["ZSOURCECONTAINER"])
            if source is None or owner is None:
                continue
            citation = Citation(
                source=source,
                id=f"C{row['ZGEDCOMID']}",
                facts=[owner] if hasattr(owner, "citations") else None,
            )
            self._add(citation)

    def _load_media_relations(self) -> None:
        for row in self._rows("SELECT * FROM ZMEDIARELATION ORDER BY Z_PK"):
            owner = self._owner_of(row["ZMEDIACONTAINER"])
            if owner is None:
                continue
            file = self._files.get(row["ZBASEMEDIA"])
            if file is not None and hasattr(owner, "file_references"):
                self._add(FileReference(owner, file))
                continue
            url = self._db.execute(
                "SELECT ZURL, ZTITLE FROM ZBASEOBJECT WHERE Z_PK = ? AND Z_ENT = ?",
                (row["ZBASEMEDIA"], _MEDIA_URL),
            ).fetchone()
            if url is not None and url["ZURL"] and hasattr(owner, "links"):
                owner.links.append(Link(url["ZURL"], label=url["ZTITLE"] or None))
