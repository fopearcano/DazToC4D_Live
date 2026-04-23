"""
Persistent object identity for LSCP.

C4D objects carry a string user-data field ``LSCP_IDENTITY`` whose value
is a JSON blob::

    {"session_id": "...", "character_id": "...", "role": "root|bone|mesh", "daz_name": "..."}

This survives renames and makes the "find the already-imported rig"
lookup deterministic. Name-based fallback is preserved so legacy
characters imported before LSCP still work.
"""

import json
import uuid

import c4d
from c4d import documents

from ..CustomIterators import ObjectIterator

LSCP_IDENTITY_KEY = "LSCP_IDENTITY"
ROLE_ROOT = "root"
ROLE_BONE = "bone"
ROLE_MESH = "mesh"


# -------- user-data helpers --------------------------------------------------

def _find_userdata_id(obj, name):
    """Return the DescID of a string user-data entry named `name` or None."""
    if obj is None:
        return None
    for did, bc in obj.GetUserDataContainer():
        if bc[c4d.DESC_NAME] == name and bc[c4d.DESC_DTYPE] == c4d.DTYPE_STRING:
            return did
    return None


def _ensure_userdata(obj, name):
    did = _find_userdata_id(obj, name)
    if did is not None:
        return did
    bc = c4d.GetCustomDataTypeDefault(c4d.DTYPE_STRING)
    bc[c4d.DESC_NAME] = name
    bc[c4d.DESC_SHORT_NAME] = name
    bc[c4d.DESC_ANIMATE] = c4d.DESC_ANIMATE_OFF
    return obj.AddUserData(bc)


def set_identity(obj, payload):
    """Write a dict to the object's LSCP identity user-data slot."""
    if obj is None:
        return
    did = _ensure_userdata(obj, LSCP_IDENTITY_KEY)
    obj[did] = json.dumps(payload, separators=(",", ":"))


def get_identity(obj):
    """Read the identity dict, or {} if not present."""
    if obj is None:
        return {}
    did = _find_userdata_id(obj, LSCP_IDENTITY_KEY)
    if did is None:
        return {}
    raw = obj[did]
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except Exception:
        return {}


# -------- tagging ------------------------------------------------------------

def new_character_id():
    return str(uuid.uuid4())


def tag_character(root_null, session_id, character_id, bone_map=None):
    """Stamp identity onto the root null, every bone, and every mesh.

    Args:
        root_null: the null holding the imported figure (Variables.skeleton's
            parent, or the whole "Daz Character Geometry" group).
        session_id: LSCP session UUID.
        character_id: the character's own UUID (stable across re-syncs).
        bone_map: optional dict bone_name -> persistent bone_id. Any bone not
            in the map receives its own freshly-minted UUID.
    """
    if root_null is None:
        return
    bone_map = dict(bone_map or {})

    set_identity(root_null, {
        "session_id": session_id,
        "character_id": character_id,
        "role": ROLE_ROOT,
        "daz_name": root_null.GetName(),
    })

    for obj in ObjectIterator(root_null):
        t = obj.GetType()
        role = None
        if t == 1019362:        # joint
            role = ROLE_BONE
        elif t == 5100:         # polygon mesh
            role = ROLE_MESH
        if role is None:
            continue
        name = obj.GetName()
        bid = bone_map.get(name)
        if bid is None:
            bid = new_character_id()
            bone_map[name] = bid
        set_identity(obj, {
            "session_id": session_id,
            "character_id": character_id,
            "role": role,
            "daz_name": name,
            "id": bid,
        })
    return bone_map


# -------- lookup -------------------------------------------------------------

def find_character_root(doc, character_id):
    """Return the root null tagged with character_id, or None."""
    obj = doc.GetFirstObject()
    while obj:
        for node in ObjectIterator(obj):
            ident = get_identity(node)
            if (ident.get("role") == ROLE_ROOT and
                    ident.get("character_id") == character_id):
                return node
        # ObjectIterator starts from obj; walking siblings handled by next
        obj = obj.GetNext()
    return None


def find_bone(doc, character_id, bone_name):
    """Find a bone by (character_id, bone_name) with fallback to doc search."""
    root = find_character_root(doc, character_id)
    if root is not None:
        for node in ObjectIterator(root):
            ident = get_identity(node)
            if (ident.get("role") == ROLE_BONE and
                    ident.get("character_id") == character_id and
                    ident.get("daz_name") == bone_name):
                return node
    return doc.SearchObject(bone_name)


def iter_characters(doc):
    """Yield every tagged character root in the active document."""
    obj = doc.GetFirstObject()
    while obj:
        for node in ObjectIterator(obj):
            ident = get_identity(node)
            if ident.get("role") == ROLE_ROOT and ident.get("character_id"):
                yield ident, node
        obj = obj.GetNext()


def list_sessions_in_document(doc=None):
    """Return [(session_id, character_id, name)] for every LSCP-tagged rig."""
    if doc is None:
        doc = documents.GetActiveDocument()
    out = []
    for ident, node in iter_characters(doc):
        out.append((ident.get("session_id"), ident.get("character_id"), node.GetName()))
    return out
