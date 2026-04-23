"""
LSCP panel for Cinema 4D.

Provides a lightweight dialog with:

* Session inspector (list of tagged characters in the current doc).
* Sync-mode dropdown.
* "Send Context" button (C4D -> DAZ).
* "Update From DAZ" button (DAZ -> C4D, incremental pose/morph).
* "Relink Selection" button (bind a legacy/untagged rig to a session).
* "New Session" button.
* "Open Session Folder" button.

The dialog is intentionally independent of GuiImportDaz so that LSCP can
be used on C4D scenes that already have a DAZ character without going
through the legacy import panel first.
"""

import os
import subprocess
import sys

import c4d
from c4d import documents, gui

from . import (
    SYNC_POSE_ONLY,
    SYNC_POSE_PLUS_MORPHS,
    SYNC_FULL_CHARACTER,
    SYNC_CONTEXT_UPDATE,
    SYNC_CAMERA_UPDATE,
    SYNC_MODES,
)
from . import Transport
from .Session import Session
from . import ContextExport
from . import IncrementalApply
from . import Identity
from . import DazRunner


# Gadget IDs
_ID_TITLE            = 1001
_ID_SESSION_LIST     = 1010
_ID_SYNC_MODE        = 1020
_ID_INCLUDE_MORPHS   = 1021
_ID_DECIMATE         = 1022
_ID_INCLUDE_CAMERA   = 1023
_ID_BTN_SEND_CONTEXT = 1030
_ID_BTN_SEND_CAMERA  = 1031
_ID_BTN_UPDATE_POSE  = 1032
_ID_BTN_RELINK       = 1033
_ID_BTN_NEW_SESSION  = 1034
_ID_BTN_OPEN_FOLDER  = 1035
_ID_BTN_LAUNCH_DAZ   = 1036
_ID_STATUS           = 1040


_SYNC_MODE_INDEX = list(SYNC_MODES)


def _open_in_file_browser(path):
    if sys.platform.startswith("win"):
        try:
            os.startfile(path)
        except Exception:
            subprocess.Popen(["explorer", path])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


class GuiLSCP(gui.GeDialog):

    PLUGIN_ID = 1057463   # separate from DazToC4DPlugin (1057457)

    def __init__(self):
        super(GuiLSCP, self).__init__()
        self._active_session = None

    # -------------- layout ---------------------------------------------

    def CreateLayout(self):
        self.SetTitle("Live Scene Context Posing")

        self.AddStaticText(_ID_TITLE, c4d.BFH_SCALEFIT, 0, 16,
                           "LSCP - Live Scene Context Posing", 0)
        self.AddSeparatorH(c4d.BFH_SCALEFIT)

        # Session list
        self.GroupBegin(0, c4d.BFH_SCALEFIT, 1, 0, "Sessions in this document")
        self.GroupBorder(c4d.BORDER_THIN_OUT)
        self.GroupBorderSpace(6, 6, 6, 6)
        self.AddComboBox(_ID_SESSION_LIST, c4d.BFH_SCALEFIT, 280, 14)
        self.GroupEnd()

        # Sync options
        self.GroupBegin(0, c4d.BFH_SCALEFIT, 2, 0, "Sync options")
        self.GroupBorder(c4d.BORDER_THIN_OUT)
        self.GroupBorderSpace(6, 6, 6, 6)

        self.AddStaticText(0, c4d.BFH_LEFT, 0, 0, "Sync mode:", 0)
        self.AddComboBox(_ID_SYNC_MODE, c4d.BFH_SCALEFIT, 160, 14)
        for i, m in enumerate(_SYNC_MODE_INDEX):
            self.AddChild(_ID_SYNC_MODE, i, m)

        self.AddCheckbox(_ID_INCLUDE_MORPHS, c4d.BFH_LEFT, 0, 14,
                         "Include morph values on pose pull")
        self.AddCheckbox(_ID_INCLUDE_CAMERA, c4d.BFH_LEFT, 0, 14,
                         "Include camera in context push")

        self.AddStaticText(0, c4d.BFH_LEFT, 0, 0, "Decimate (0..1):", 0)
        self.AddEditNumberArrows(_ID_DECIMATE, c4d.BFH_SCALEFIT)
        self.GroupEnd()

        # Actions
        self.GroupBegin(0, c4d.BFH_SCALEFIT, 2, 0, "Actions")
        self.GroupBorder(c4d.BORDER_THIN_OUT)
        self.GroupBorderSpace(6, 6, 6, 6)
        self.AddButton(_ID_BTN_SEND_CONTEXT, c4d.BFH_SCALEFIT, name="Send Context to DAZ")
        self.AddButton(_ID_BTN_SEND_CAMERA,  c4d.BFH_SCALEFIT, name="Send Camera Only")
        self.AddButton(_ID_BTN_UPDATE_POSE,  c4d.BFH_SCALEFIT, name="Update Pose From DAZ")
        self.AddButton(_ID_BTN_LAUNCH_DAZ,   c4d.BFH_SCALEFIT, name="Tell DAZ to Load Context")
        self.AddButton(_ID_BTN_RELINK,       c4d.BFH_SCALEFIT, name="Relink Selection to Session")
        self.AddButton(_ID_BTN_NEW_SESSION,  c4d.BFH_SCALEFIT, name="New Session For Selection")
        self.AddButton(_ID_BTN_OPEN_FOLDER,  c4d.BFH_SCALEFIT, name="Open Session Folder")
        self.GroupEnd()

        self.AddSeparatorH(c4d.BFH_SCALEFIT)
        self.AddMultiLineEditText(_ID_STATUS, c4d.BFH_SCALEFIT,
                                  initw=0, inith=80,
                                  style=c4d.DR_MULTILINE_READONLY)
        return True

    def InitValues(self):
        self.SetInt32(_ID_SYNC_MODE, _SYNC_MODE_INDEX.index(SYNC_POSE_ONLY))
        self.SetBool(_ID_INCLUDE_MORPHS, False)
        self.SetBool(_ID_INCLUDE_CAMERA, True)
        self.SetFloat(_ID_DECIMATE, 0.0, min=0.0, max=1.0, step=0.05)
        self._refresh_session_list()
        return True

    # -------------- session list --------------------------------------

    def _refresh_session_list(self):
        self.FreeChildren(_ID_SESSION_LIST)
        doc = documents.GetActiveDocument()
        sessions = Identity.list_sessions_in_document(doc)
        if not sessions:
            self.AddChild(_ID_SESSION_LIST, 0, "<no LSCP characters in doc>")
            self.SetInt32(_ID_SESSION_LIST, 0)
            self._active_session = None
            return

        for i, (sid, cid, name) in enumerate(sessions):
            label = "{0}  [sid={1}]".format(name, (sid or "?")[:8])
            self.AddChild(_ID_SESSION_LIST, i, label)
        self.SetInt32(_ID_SESSION_LIST, 0)
        self._active_session = self._load_session_for_index(0)

    def _load_session_for_index(self, index):
        doc = documents.GetActiveDocument()
        sessions = Identity.list_sessions_in_document(doc)
        if not sessions or index >= len(sessions):
            return None
        sid, cid, _ = sessions[index]
        s = Session.read_from_document(doc)
        if s and s.session_id == sid and s.character_id == cid:
            return s
        # Fallback - rebuild from sidecar
        s = Session.read_sidecar(sid)
        if s is None:
            s = Session(session_id=sid, character_id=cid)
        s.write_to_document(doc)
        return s

    # -------------- helpers -------------------------------------------

    def _log(self, text):
        prev = self.GetString(_ID_STATUS) or ""
        self.SetString(_ID_STATUS, (prev + text + "\n")[-4000:])
        print("LSCP: " + text)

    def _current_session(self):
        if self._active_session is None:
            gui.MessageDialog("No LSCP session available in this document.\n"
                              "Use 'New Session For Selection' to create one.",
                              c4d.GEMB_OK)
        return self._active_session

    def _current_sync_mode(self):
        return _SYNC_MODE_INDEX[self.GetInt32(_ID_SYNC_MODE)]

    # -------------- command dispatch ----------------------------------

    def Command(self, id_, msg):
        if id_ == _ID_SESSION_LIST:
            self._active_session = self._load_session_for_index(self.GetInt32(_ID_SESSION_LIST))
            if self._active_session:
                self._log("active session: " + self._active_session.session_id)

        elif id_ == _ID_BTN_SEND_CONTEXT:
            s = self._current_session()
            if s is None:
                return True
            s.sync_mode = self._current_sync_mode()
            path = ContextExport.export_context(
                s,
                include_camera=self.GetBool(_ID_INCLUDE_CAMERA),
                decimate_ratio=self.GetFloat(_ID_DECIMATE),
            )
            self._log("context -> " + str(path))

        elif id_ == _ID_BTN_SEND_CAMERA:
            s = self._current_session()
            if s is None:
                return True
            s.sync_mode = SYNC_CAMERA_UPDATE
            path = ContextExport.export_camera_only(s)
            self._log("camera -> " + str(path))

        elif id_ == _ID_BTN_UPDATE_POSE:
            s = self._current_session()
            if s is None:
                return True
            res = IncrementalApply.apply_latest_pose(s)
            self._log("pose applied: " + str(res))

        elif id_ == _ID_BTN_LAUNCH_DAZ:
            s = self._current_session()
            if s is None:
                return True
            DazRunner.run_import_context(s)
            self._log("DAZ import_context launched for " + s.session_id)

        elif id_ == _ID_BTN_RELINK:
            s = self._current_session()
            if s is None:
                s = Session()
                self._active_session = s
            IncrementalApply.relink_active_selection(s)
            self._refresh_session_list()

        elif id_ == _ID_BTN_NEW_SESSION:
            s = Session()
            s.touch()
            s.write_to_document()
            s.write_sidecar()
            IncrementalApply.relink_active_selection(s)
            self._active_session = s
            self._refresh_session_list()
            self._log("new session created: " + s.session_id)

        elif id_ == _ID_BTN_OPEN_FOLDER:
            s = self._current_session()
            if s is None:
                return True
            _open_in_file_browser(Transport.session_dir(s.session_id))

        return True
