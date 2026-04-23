"""
Install-time bootstrap for LSCP.

Copies the DzScript files shipped inside the Cinema 4D plugin to the
user-writable LSCP folder, where ``DazRunner`` can launch them by
absolute path.

This keeps the scripts in sync with the Python plugin without relying on
the DAZ scripts search path (which varies by install).
"""

import os
import shutil

from ..Definitions import LSCP_DIR, LSCP_SCRIPTS_DIR


_SCRIPT_NAMES = (
    "lscp_write_pose.dsa",
    "lscp_import_context.dsa",
)


def _find_plugin_scripts_source():
    """Locate the DzScript source shipping inside the repo.

    The DazStudioPlugin/Resources/Scripts folder holds the canonical
    copies; we traverse upward from this file to find it so the layout
    works whether the plugin was installed by hand or via the DAZ
    installer.
    """
    here = os.path.dirname(os.path.abspath(__file__))  # .../lib/LSCP
    # .../DazToC4D/lib/LSCP -> .../DazToC4D -> .../plugins -> ...
    candidates = [
        os.path.normpath(os.path.join(here, "..", "..", "..", "..",
                                      "DazStudioPlugin", "Resources", "Scripts")),
        # sibling layout in dev checkouts
        os.path.normpath(os.path.join(here, "..", "..", "..", "..", "..",
                                      "DazStudioPlugin", "Resources", "Scripts")),
    ]
    for c in candidates:
        if os.path.isdir(c):
            return c
    return None


def install_scripts(force=False):
    """Copy the DAZ scripts into the user LSCP folder, return dest dir."""
    src = _find_plugin_scripts_source()
    if not os.path.isdir(LSCP_SCRIPTS_DIR):
        os.makedirs(LSCP_SCRIPTS_DIR)
    if src is None:
        return LSCP_SCRIPTS_DIR

    for name in _SCRIPT_NAMES:
        src_path = os.path.join(src, name)
        dst_path = os.path.join(LSCP_SCRIPTS_DIR, name)
        if not os.path.exists(src_path):
            continue
        if force or not os.path.exists(dst_path) or \
                os.path.getmtime(src_path) > os.path.getmtime(dst_path):
            try:
                shutil.copy2(src_path, dst_path)
            except Exception as e:
                print("LSCP: cannot copy {0}: {1}".format(name, e))
    return LSCP_SCRIPTS_DIR


def bootstrap():
    """Idempotent - safe to call at plugin load."""
    if not os.path.isdir(LSCP_DIR):
        os.makedirs(LSCP_DIR)
    install_scripts(force=False)
