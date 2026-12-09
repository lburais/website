# betty-mftpkg

A [Betty](https://betty.readthedocs.io/) extension that loads a MacFamilyTree
`.mftpkg` package into Betty's ancestry each time `betty generate` runs.

## Install

```sh
uv tool install betty --with-editable ./betty/betty-mftpkg --force
```

## Configure

In `betty.yaml`, Betty extension settings go under `configuration`:

```yaml
extensions:
  mftpkg:
    configuration:
      file: /path/to/Family.mftpkg
```

If `file` is not set, nothing is loaded. The path must be a package directory
containing a `database` file; media are read from its `resources/` directory.

## What is imported

| MacFamilyTree | Betty |
| --- | --- |
| Person (names, gender, private flag) | Person, PersonName |
| Additional names | PersonName |
| Family parent/child relations | Person parents |
| Person and family events | Event with Presence (subject role) |
| Places, alternate names, coordinates | Place, Name, Point |
| Sources and their citations | Source, Citation |
| Notes | Note |
| Pictures, PDFs, audio, video | File, FileReference |
| Web links | Link |

Known event types map to Betty types through their GEDCOM tags (for example
`BIRT`, `MARR`); others become the unknown type with the MacFamilyTree label as
the event name. Dates support English and French month names and the
about/before/after/between qualifiers.

Not imported: place hierarchies, citations on families, and notes on families
without events (family notes attach to the family's first event). Media files
absent from `resources/` are skipped with a single warning.

## Test

```sh
$(uv tool dir)/betty/bin/python -m unittest discover -s tests
```
