"""Report whether chat storage is under a separate mounted data volume."""
import os
from pathlib import Path


def data_volume_mounted(database):
    if os.name != 'posix':
        return None
    directory = Path(database).resolve().parent
    # The container's root filesystem is ephemeral; a mounted ancestor is required.
    return any(os.path.ismount(parent) for parent in (directory, *directory.parents) if parent != Path('/'))
