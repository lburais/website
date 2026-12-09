"""
Configuration for the MFTPKG extension.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from typing_extensions import override

from betty.assertion import OptionalField, assert_path, assert_record, assert_setattr
from betty.config import Configuration

if TYPE_CHECKING:
    from betty.serde.dump import Dump, DumpMapping


class MftpkgConfiguration(Configuration):
    """
    Configure the MFTPKG extension.
    """

    def __init__(self, file_path: Path | None = None):
        super().__init__()
        self._file_path = file_path

    @property
    def file_path(self) -> Path | None:
        """
        The path to the ``.mftpkg`` package.
        """
        return self._file_path

    @file_path.setter
    def file_path(self, file_path: Path | None) -> None:
        self.assert_mutable()
        self._file_path = file_path

    @override
    def load(self, dump: Dump) -> None:
        self.assert_mutable()
        assert_record(
            OptionalField("file", assert_path() | assert_setattr(self, "file_path"))
        )(dump)

    @override
    def dump(self) -> DumpMapping[Dump]:
        return {"file": str(self.file_path) if self.file_path else None}
