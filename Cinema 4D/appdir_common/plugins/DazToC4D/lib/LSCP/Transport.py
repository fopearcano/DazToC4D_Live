"""LSCP file transport layout and versioning helpers."""

import json
import os
import re
import time

from ..Definitions import ROOT_DIR

LSCP_ROOT        = os.path.join(ROOT_DIR, "LSCP").replace("\\", "/")
LSCP_SESSIONS    = os.path.join(LSCP_ROOT, "sessions").replace("\\", "/")

# Subfolders within each session
CONTEXT_DIR_NAME = "context"   # C4D -> DAZ
POSE_DIR_NAME    = "pose"      # DAZ -> C4D (incremental)
FULL_DIR_NAME    = "full"      # DAZ -> C4D (first import / rebuild)

_VERSIONED_RE = re.compile(r"^(?P<prefix>[a-zA-Z_]+)_v(?P<ver>\d+)\.(?P<ext>[a-zA-Z0-9]+)$")


def ensure_dir(path):
    if not os.path.isdir(path):
        os.makedirs(path)
    return path


def session_dir(session_id):
    return ensure_dir(os.path.join(LSCP_SESSIONS, session_id).replace("\\", "/"))


def context_dir(session_id):
    return ensure_dir(os.path.join(session_dir(session_id), CONTEXT_DIR_NAME).replace("\\", "/"))


def pose_dir(session_id):
    return ensure_dir(os.path.join(session_dir(session_id), POSE_DIR_NAME).replace("\\", "/"))


def full_dir(session_id):
    return ensure_dir(os.path.join(session_dir(session_id), FULL_DIR_NAME).replace("\\", "/"))


def next_version(directory, prefix, ext):
    """Return the next integer version for files like <prefix>_v<N>.<ext>."""
    if not os.path.isdir(directory):
        return 1
    max_v = 0
    for name in os.listdir(directory):
        m = _VERSIONED_RE.match(name)
        if not m:
            continue
        if m.group("prefix") != prefix or m.group("ext") != ext:
            continue
        v = int(m.group("ver"))
        if v > max_v:
            max_v = v
    return max_v + 1


def versioned_path(directory, prefix, ext, version=None):
    if version is None:
        version = next_version(directory, prefix, ext)
    name = "{0}_v{1}.{2}".format(prefix, version, ext)
    return os.path.join(directory, name).replace("\\", "/"), version


def write_latest_pointer(directory, payload):
    """Write a small latest.json so the consumer can poll a stable name."""
    path = os.path.join(directory, "latest.json").replace("\\", "/")
    payload.setdefault("timestamp", time.time())
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    return path


def read_latest_pointer(directory):
    path = os.path.join(directory, "latest.json").replace("\\", "/")
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def prune_old_versions(directory, prefix, ext, keep=5):
    """Cache hygiene - retain the <keep> newest versions, delete the rest."""
    if not os.path.isdir(directory):
        return
    entries = []
    for name in os.listdir(directory):
        m = _VERSIONED_RE.match(name)
        if not m:
            continue
        if m.group("prefix") != prefix or m.group("ext") != ext:
            continue
        entries.append((int(m.group("ver")), os.path.join(directory, name)))
    entries.sort(reverse=True)
    for _, path in entries[keep:]:
        try:
            os.remove(path)
        except OSError:
            pass
