"""
LSCP - Live Scene Context Posing
================================

A semi-live iterative loop between Cinema 4D (authoritative scene) and
DAZ Studio (posing interface). The original DazToC4D bridge is a
one-shot FBX/DTU importer that creates a duplicate rig on every send.
LSCP adds:

* Session tracking (persistent UUIDs linking a C4D figure to its DAZ
  source).
* A file transport layer scoped per-session under
  ~/Documents/DAZ 3D/Bridges/Daz To Cinema 4D/LSCP/sessions/<uuid>.
* Multiple sync modes - pose_only, pose_plus_morphs, full_character,
  context_update, camera_update - each exchanging the minimum data
  needed.
* Incremental update path that re-uses the already-imported C4D
  character instead of re-running LoadDocument(MERGESCENE), so
  materials, weighting and user rigging survive.
* Context export (C4D -> DAZ) so the artist poses with reference
  geometry visible in DAZ instead of posing blind.

The one-shot pipeline (CustomImports.genesis_import) is left fully
intact. LSCP hooks into it at two points only:

  1. After a successful genesis_import, Session.tag_imported_character
     stamps persistent identity on the rig.
  2. Before LoadDocument, IncrementalApply.ensure_single_character
     short-circuits into the pose-delta path if a matching rig is
     already in the scene.
"""

PROTOCOL_VERSION = 1

SYNC_POSE_ONLY        = "pose_only"
SYNC_POSE_PLUS_MORPHS = "pose_plus_morphs"
SYNC_FULL_CHARACTER   = "full_character"
SYNC_CONTEXT_UPDATE   = "context_update"
SYNC_CAMERA_UPDATE    = "camera_update"

SYNC_MODES = (
    SYNC_POSE_ONLY,
    SYNC_POSE_PLUS_MORPHS,
    SYNC_FULL_CHARACTER,
    SYNC_CONTEXT_UPDATE,
    SYNC_CAMERA_UPDATE,
)
