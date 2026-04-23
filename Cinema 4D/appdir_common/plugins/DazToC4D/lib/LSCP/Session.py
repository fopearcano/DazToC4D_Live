"""
LSCP Session descriptor.

A Session is the link between one C4D document and one DAZ character. It
persists across saves by being serialized into:

* the C4D document's BaseContainer (plugin id LSCP_DOC_BC_ID)
* a JSON sidecar at <session_dir>/session.json

The C4D side is authoritative - DAZ reads the JSON sidecar but never
writes the session record; that keeps both processes stateless.
"""

import hashlib
import json
import os
import time
import uuid

import c4d
from c4d import documents

from . import (
    PROTOCOL_VERSION,
    SYNC_POSE_ONLY,
    SYNC_POSE_PLUS_MORPHS,
    SYNC_FULL_CHARACTER,
    SYNC_MODES,
)
from . import Transport
from . import Identity


# Document-level BaseContainer key; must not collide with Variables.unique_id
# (1057461). We pick 1057462 to stay adjacent for easy debugging.
LSCP_DOC_BC_ID = 1057462

_BC_KEY_SESSION_ID   = 10000
_BC_KEY_CHARACTER_ID = 10001
_BC_KEY_SYNC_MODE    = 10002
_BC_KEY_LAST_SYNC    = 10003
_BC_KEY_SCENE_HASH   = 10004
_BC_KEY_BONE_MAP     = 10005


def new_session_id():
    return str(uuid.uuid4())


class Session(object):
    """Value object representing one linked C4D<->DAZ character."""

    def __init__(self,
                 session_id=None,
                 character_id=None,
                 sync_mode=SYNC_POSE_ONLY,
                 last_sync_time=None,
                 scene_hash="",
                 bone_map=None,
                 linked_daz_scene=""):
        self.session_id      = session_id or new_session_id()
        self.character_id    = character_id or Identity.new_character_id()
        self.sync_mode       = sync_mode if sync_mode in SYNC_MODES else SYNC_POSE_ONLY
        self.last_sync_time  = last_sync_time
        self.scene_hash      = scene_hash
        self.bone_map        = dict(bone_map or {})
        self.linked_daz_scene = linked_daz_scene

    # ---------- serialization ----------------------------------------------

    def to_dict(self):
        return {
            "protocol_version": PROTOCOL_VERSION,
            "session_id":       self.session_id,
            "character_id":     self.character_id,
            "sync_mode":        self.sync_mode,
            "last_sync_time":   self.last_sync_time,
            "scene_hash":       self.scene_hash,
            "bone_map":         self.bone_map,
            "linked_daz_scene": self.linked_daz_scene,
        }

    @classmethod
    def from_dict(cls, d):
        return cls(
            session_id=d.get("session_id"),
            character_id=d.get("character_id"),
            sync_mode=d.get("sync_mode", SYNC_POSE_ONLY),
            last_sync_time=d.get("last_sync_time"),
            scene_hash=d.get("scene_hash", ""),
            bone_map=d.get("bone_map") or {},
            linked_daz_scene=d.get("linked_daz_scene", ""),
        )

    # ---------- persistence: JSON sidecar ----------------------------------

    def write_sidecar(self):
        path = os.path.join(Transport.session_dir(self.session_id),
                            "session.json").replace("\\", "/")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=2)
        return path

    @classmethod
    def read_sidecar(cls, session_id):
        path = os.path.join(Transport.session_dir(session_id),
                            "session.json").replace("\\", "/")
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return cls.from_dict(json.load(fh))
        except Exception:
            return None

    # ---------- persistence: C4D document ----------------------------------

    def write_to_document(self, doc=None):
        if doc is None:
            doc = documents.GetActiveDocument()
        bc = doc.GetDataInstance()
        sub = c4d.BaseContainer()
        sub[_BC_KEY_SESSION_ID]   = self.session_id
        sub[_BC_KEY_CHARACTER_ID] = self.character_id
        sub[_BC_KEY_SYNC_MODE]    = self.sync_mode
        sub[_BC_KEY_LAST_SYNC]    = str(self.last_sync_time or "")
        sub[_BC_KEY_SCENE_HASH]   = self.scene_hash
        sub[_BC_KEY_BONE_MAP]     = json.dumps(self.bone_map or {})
        bc.SetContainer(LSCP_DOC_BC_ID, sub)
        doc.SetData(bc)

    @classmethod
    def read_from_document(cls, doc=None):
        if doc is None:
            doc = documents.GetActiveDocument()
        sub = doc.GetDataInstance().GetContainer(LSCP_DOC_BC_ID)
        if sub is None:
            return None
        session_id = sub[_BC_KEY_SESSION_ID]
        if not session_id:
            return None
        try:
            bone_map = json.loads(sub[_BC_KEY_BONE_MAP] or "{}")
        except Exception:
            bone_map = {}
        return cls(
            session_id=session_id,
            character_id=sub[_BC_KEY_CHARACTER_ID] or None,
            sync_mode=sub[_BC_KEY_SYNC_MODE] or SYNC_POSE_ONLY,
            last_sync_time=sub[_BC_KEY_LAST_SYNC] or None,
            scene_hash=sub[_BC_KEY_SCENE_HASH] or "",
            bone_map=bone_map,
        )

    # ---------- scene hashing ---------------------------------------------

    def update_scene_hash(self, doc=None):
        """Cheap scene fingerprint - doc path + char root mg + obj count."""
        if doc is None:
            doc = documents.GetActiveDocument()
        h = hashlib.sha1()
        h.update((doc.GetDocumentPath() or "").encode("utf-8"))
        h.update(b"|")
        h.update((doc.GetDocumentName() or "").encode("utf-8"))
        root = Identity.find_character_root(doc, self.character_id)
        if root:
            m = root.GetMg()
            for v in (m.off, m.v1, m.v2, m.v3):
                h.update("{0:.4f},{1:.4f},{2:.4f}|".format(v.x, v.y, v.z).encode("utf-8"))
        self.scene_hash = h.hexdigest()
        return self.scene_hash

    # ---------- bookkeeping ------------------------------------------------

    def touch(self):
        self.last_sync_time = time.strftime("%Y-%m-%dT%H:%M:%S")


# ---------- lookup helpers ---------------------------------------------------

def get_or_create_for_character(doc, character_id, root_null):
    """Load the session for a C4D character or synthesize a fresh one."""
    existing = Session.read_from_document(doc)
    if existing and existing.character_id == character_id:
        return existing
    s = Session(character_id=character_id)
    s.touch()
    s.write_to_document(doc)
    s.write_sidecar()
    return s


def ensure_session_for_imported_root(root_null, dtu=None, doc=None):
    """
    Stamp persistent identity + create/retrieve the Session for a character
    that has just been imported by the legacy pipeline.
    """
    if doc is None:
        doc = documents.GetActiveDocument()

    # Existing identity wins (re-import of a session-linked character).
    existing_ident = Identity.get_identity(root_null)
    character_id = existing_ident.get("character_id")
    existing_session = Session.read_from_document(doc)

    if existing_session and character_id == existing_session.character_id:
        session = existing_session
    else:
        character_id = character_id or Identity.new_character_id()
        session = Session(character_id=character_id)

    bone_map = Identity.tag_character(
        root_null, session.session_id, character_id, session.bone_map)
    session.bone_map = bone_map
    session.touch()
    session.update_scene_hash(doc)
    session.write_to_document(doc)
    session.write_sidecar()
    return session
