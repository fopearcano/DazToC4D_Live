"""
Launch DAZ Studio headlessly to run an LSCP DzScript.

DAZ Studio exposes ``-scriptArg`` for passing key=value pairs to any
``.dsa``/``.dsc`` script. We use this to trigger two flows from the
C4D side without requiring the user to leave their session:

* ``run_import_context(session, daz_exe)`` - ask DAZ to pull the
  latest context_v<N>.fbx into its scene.
* ``run_write_pose(session, daz_exe)`` - ask DAZ to dump a pose_v<N>.dtu
  for the currently-selected figure (rarely used from C4D, but useful
  for automation).

Both commands are best-effort; the primary user workflow is still
driven from the DAZ Studio script pane with a visible DAZ window so the
artist can see and pose.
"""

import os
import platform
import subprocess

from .. import Definitions


def _script_path(name):
    # Scripts ship with the DazStudioPlugin embedded resource; when the user
    # manually installs them to ~/DAZ 3D/Studio4/scripts/, the DSA engine will
    # find them on its search path. We also keep a copy inside the plugin
    # Exports folder so an absolute path is always available.
    candidate = os.path.join(Definitions.ROOT_DIR, "LSCP", "scripts", name)
    return candidate.replace("\\", "/")


def default_daz_executable():
    sys_ = platform.system()
    if sys_ == "Windows":
        return r"C:\Program Files\DAZ 3D\DAZStudio4\DAZStudio.exe"
    if sys_ == "Darwin":
        return "/Applications/DAZ 3D/DAZStudio4/DAZStudio.app/Contents/MacOS/DAZStudio"
    return "DAZStudio"


def _run(daz_exe, script, args, wait=False):
    if not os.path.exists(daz_exe):
        print("LSCP: DAZ executable not found: " + daz_exe)
        return False
    if not os.path.exists(script):
        print("LSCP: script not found: " + script)
        return False
    argv = [daz_exe, "-noPrompt"]
    for k, v in args.items():
        argv.extend(["-scriptArg", "{0}={1}".format(k, v)])
    argv.extend(["-script", script])
    try:
        if wait:
            subprocess.check_call(argv)
        else:
            subprocess.Popen(argv, close_fds=True)
        return True
    except Exception as e:
        print("LSCP: DAZ launch failed: " + str(e))
        return False


def run_import_context(session, daz_exe=None):
    daz_exe = daz_exe or default_daz_executable()
    return _run(daz_exe,
                _script_path("lscp_import_context.dsa"),
                {"session_id": session.session_id},
                wait=False)


def run_write_pose(session, include_morphs=False, daz_exe=None):
    daz_exe = daz_exe or default_daz_executable()
    return _run(daz_exe,
                _script_path("lscp_write_pose.dsa"),
                {"session_id":     session.session_id,
                 "include_morphs": "1" if include_morphs else "0"},
                wait=True)
