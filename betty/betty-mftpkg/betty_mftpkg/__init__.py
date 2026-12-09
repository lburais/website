"""
Load MacFamilyTree ``.mftpkg`` packages into Betty.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, final

from typing_extensions import override

from betty.locale.localizable import _, static
from betty.plugin import ShorthandPluginBase
from betty.project.extension import ConfigurableExtension
from betty.project.load import LoadAncestryEvent

from betty_mftpkg.config import MftpkgConfiguration
from betty_mftpkg.loader import MftpkgLoader

if TYPE_CHECKING:
    from betty.event_dispatcher import EventHandlerRegistry


async def _load_ancestry(event: LoadAncestryEvent) -> None:
    project = event.project
    extensions = await project.extensions
    file_path = extensions[Mftpkg].configuration.file_path
    if not file_path:
        return
    await MftpkgLoader(
        project.ancestry, genders=project.gender_repository
    ).load(file_path)


@final
class Mftpkg(ShorthandPluginBase, ConfigurableExtension[MftpkgConfiguration]):
    """
    Load a MacFamilyTree package each time the ancestry is loaded.
    """

    _plugin_id = "mftpkg"
    _plugin_label = static("MacFamilyTree")
    _plugin_description = _("Load MacFamilyTree .mftpkg packages.")

    @override
    @classmethod
    def new_default_configuration(cls) -> MftpkgConfiguration:
        return MftpkgConfiguration()

    @override
    def register_event_handlers(self, registry: EventHandlerRegistry) -> None:
        registry.add_handler(LoadAncestryEvent, _load_ancestry)
