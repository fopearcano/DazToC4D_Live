"""
DAZ -> C4D incremental apply.

Consumes a pose_v<N>.dtu produced by ``lscp_write_pose.dsa`` and re-poses
the already-imported C4D character in place. No LoadDocument, no
MERGESCENE, no re-conversion of materials, no rebuild of morph
drivers.

Coordinate convention matches ``DtC4DPosing.Poses.restore_pose``: DAZ
X/Y/Z rotations map to C4D REL_ROTATION X/Y/(-Z), and Z-translation is
negated.
"""

import json
import math
import os
import time

import c4d
from c4d import documents

from ..CustomIterators import ObjectIterator
from .Identity import find_character_root, find_bone, get_identity
from . import Transport
from . import SYNC_POSE_ONLY, SYNC_POSE_PLUS_MORPHS


# --------------------------------------------------------------------------
# Character discovery (duplicate prevention)
# --------------------------------------------------------------------------

def ensure_single_character(doc, session):
    """Return the existing root null for this session, or None if absent.

    Callers use this to branch between the full-import path and the
    incremental-update path. If a root is returned, the caller MUST skip
    the MERGESCENE import to avoid producing a duplicate rig.
    """
    root = find_character_root(doc, session.character_id)
    return root


def find_all_duplicates(doc, character_id):
    """Defensive scan - find any extra roots that share a character_id."""
    found = []
    obj = doc.GetFirstObject()
    while obj:
        for node in ObjectIterator(obj):
            ident = get_identity(node)
            if (ident.get("role") == "root" and
                    ident.get("character_id") == character_id):
                found.append(node)
        obj = obj.GetNext()
    return found


# --------------------------------------------------------------------------
# Pose / morph application
# --------------------------------------------------------------------------

def _apply_bone_pose(joint, bone_data):
    """Set REL rotation + position on a C4D joint from DAZ pose data.

    The sign convention mirrors DtC4DPosing.Poses.restore_pose().
    """
    if joint is None or bone_data is None:
        return False
    rot = bone_data.get("Rotation", [0.0, 0.0, 0.0])
    pos = bone_data.get("Position", [0.0, 0.0, 0.0])
    try:
        joint[c4d.ID_BASEOBJECT_REL_ROTATION, c4d.VECTOR_X] =  1.0 * math.radians(rot[0])
        joint[c4d.ID_BASEOBJECT_REL_ROTATION, c4d.VECTOR_Y] =  1.0 * math.radians(rot[1])
        joint[c4d.ID_BASEOBJECT_REL_ROTATION, c4d.VECTOR_Z] = -1.0 * math.radians(rot[2])
    except Exception:
        pass
    try:
        # Translation only for root-ish bones; leaving others untouched
        # matches what DAZ actually drives.
        if "hip" in joint.GetName().lower() or "pelvis" in joint.GetName().lower():
            joint[c4d.ID_BASEOBJECT_REL_POSITION, c4d.VECTOR_X] =  pos[0]
            joint[c4d.ID_BASEOBJECT_REL_POSITION, c4d.VECTOR_Y] =  pos[1]
            joint[c4d.ID_BASEOBJECT_REL_POSITION, c4d.VECTOR_Z] = -pos[2]
    except Exception:
        pass
    return True


def _apply_morph_values(root, morph_values):
    """Drive PoseMorph slider values on meshes carrying pose-morph tags."""
    if not morph_values:
        return 0
    applied = 0
    for obj in ObjectIterator(root):
        tag = obj.GetTag(c4d.Tposemorph)
        if tag is None:
            continue
        for idx, morph_id in enumerate(tag.GetMorphs()):
            morph = tag.GetMorph(idx)
            if morph is None:
                continue
            name = morph.GetName()
            if name in morph_values:
                try:
                    tag[tag.GetMorphID(idx)] = float(morph_values[name])
                    applied += 1
                except Exception:
                    pass
    return applied


def apply_pose_dtu(session, payload, doc=None):
    """Apply an LSCP pose payload (already parsed JSON) to its character."""
    if doc is None:
        doc = documents.GetActiveDocument()

    pose_data    = payload.get("PoseData", {}) or {}
    morph_values = payload.get("MorphValues", {}) or {}

    root = find_character_root(doc, session.character_id)
    if root is None:
        print("LSCP: apply_pose_dtu: no tagged character for {0}; "
              "falling back to name-based resolution".format(session.character_id))

    doc.StartUndo()
    try:
        applied_bones = 0
        for bone_name, bone_data in pose_data.items():
            joint = find_bone(doc, session.character_id, bone_name)
            if joint is None:
                continue
            doc.AddUndo(c4d.UNDOTYPE_CHANGE, joint)
            if _apply_bone_pose(joint, bone_data):
                applied_bones += 1

        applied_morphs = 0
        if root is not None and morph_values:
            applied_morphs = _apply_morph_values(root, morph_values)
    finally:
        doc.EndUndo()

    c4d.EventAdd()
    c4d.DrawViews(
        c4d.DRAWFLAGS_ONLY_ACTIVE_VIEW |
        c4d.DRAWFLAGS_NO_THREAD |
        c4d.DRAWFLAGS_STATICBREAK
    )

    session.touch()
    session.update_scene_hash(doc)
    session.write_to_document(doc)
    session.write_sidecar()

    print("LSCP: applied pose v{0} - bones={1}, morphs={2}".format(
        payload.get("LSCP", {}).get("version", "?"),
        applied_bones,
        applied_morphs,
    ))
    return {"bones": applied_bones, "morphs": applied_morphs}


def apply_latest_pose(session, doc=None):
    """Poll <session>/pose/latest.json and apply the pointed-to file."""
    pose_dir = Transport.pose_dir(session.session_id)
    latest = Transport.read_latest_pointer(pose_dir)
    if not latest or "file" not in latest:
        print("LSCP: apply_latest_pose: no latest.json at " + pose_dir)
        return None
    path = os.path.join(pose_dir, latest["file"]).replace("\\", "/")
    if not os.path.exists(path):
        print("LSCP: apply_latest_pose: file missing " + path)
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
    except Exception as e:
        print("LSCP: apply_latest_pose: JSON parse failed: " + str(e))
        return None
    return apply_pose_dtu(session, payload, doc=doc)


# --------------------------------------------------------------------------
# Relink: bind an untagged / legacy rig to a session
# --------------------------------------------------------------------------

def relink_active_selection(session, doc=None):
    """
    Stamp LSCP identity onto the user-selected root null so subsequent
    incremental updates know where to go. Used when the C4D document
    predates LSCP or the tag was lost.
    """
    from .Identity import tag_character

    if doc is None:
        doc = documents.GetActiveDocument()
    sel = doc.GetActiveObject()
    if sel is None:
        print("LSCP: relink_active_selection: nothing selected")
        return False
    session.bone_map = tag_character(
        sel, session.session_id, session.character_id, session.bone_map)
    session.touch()
    session.write_to_document(doc)
    session.write_sidecar()
    print("LSCP: relinked selection '{0}' to session {1}".format(
        sel.GetName(), session.session_id))
    return True
