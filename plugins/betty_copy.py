"""Copy a generated Betty site into Pelican's static content."""

import logging
import subprocess
from pathlib import Path
from shutil import copytree

from pelican import signals

logger = logging.getLogger(__name__)


def copy_betty_site(generator):
    source = Path(generator.settings["BETTY_OUTPUT_PATH"])
    destination = Path(generator.settings["PATH"]) / "genealogie"
    if not (source / "index.html").is_file():
        project = Path(generator.settings["BETTY_PROJECT_PATH"])
        logger.info("Betty output is missing index.html; generating the site in %s", project)
        subprocess.run(["betty", "generate"], cwd=project, check=True)
        if not (source / "index.html").is_file():
            raise FileNotFoundError(f"Betty output is missing index.html after generation: {source}")
    copytree(source, destination, dirs_exist_ok=True)
    logger.info("Copied Betty output from %s to %s", source, destination)


def register():
    signals.static_generator_init.connect(copy_betty_site)
