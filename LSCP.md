# LSCP — Live Scene Context Posing

Semi-live iterative loop between Cinema 4D (the authoritative scene) and
DAZ Studio (the posing interface). Built on top of the existing
`DazToC4D` one-shot bridge; the original import/export flow is left
fully intact and is opted into / out of on a per-session basis.

## Why

The stock bridge exports an FBX + DTU from DAZ and merges them into
Cinema 4D with `LoadDocument(SCENEFILTER_MERGESCENE)`. Re-exporting the
same character produces a **duplicate** rig because nothing identifies
the already-imported instance, and materials, weighting, xpresso
morph-driver networks and any user customisation are thrown away on
every iteration. The artist also poses **blind** in DAZ — no camera, no
scene context, no environment.

LSCP solves this by:

1. **Stamping a persistent UUID** on every imported character (root,
   every bone, every mesh) so subsequent syncs can find the existing
   rig deterministically.
2. **Short-circuiting** `CustomImports.genesis_import` when the incoming
   DTU carries an `LSCP.session_id` that matches an existing document
   session — applies pose/morph deltas in place, no FBX merge.
3. **Pushing context C4D → DAZ** (selected geometry + camera, optionally
   decimated) so the artist poses with reference visible in DAZ.
4. **Pulling lightweight pose DTUs DAZ → C4D** via a DzScript that
   writes per-bone rotation/translation and optional morph sliders — no
   geometry, no materials, no rebuild.

## Architecture

```
Cinema 4D (authoritative)                 DAZ Studio (posing)
─────────────────────────                  ───────────────────
DazToC4D.pyp                               DzC4DAction (existing)
├── GuiImportDaz (existing)                lscp_write_pose.dsa (NEW)
├── GuiGenesisTracking (existing)          lscp_import_context.dsa (NEW)
└── GuiLSCP (NEW, id=1057463)
     └── lib/LSCP/
         ├── Session.py          persistence (doc BC + sidecar json)
         ├── Identity.py         LSCP_IDENTITY user-data + lookup
         ├── Transport.py        versioned file transport layout
         ├── ContextExport.py    C4D → DAZ (selection, camera, decimate)
         ├── IncrementalApply.py DAZ → C4D (pose delta, duplicate block)
         ├── DazRunner.py        headless DzScript launcher
         ├── Bootstrap.py        first-run script install
         └── Ui.py               GuiLSCP panel
```

### Transport layout

```
~/Documents/DAZ 3D/Bridges/Daz To Cinema 4D/LSCP/
  scripts/
    lscp_write_pose.dsa
    lscp_import_context.dsa
  sessions/
    <session_uuid>/
      session.json           # sidecar (C4D authoritative copy)
      context/
        context_v1.fbx       # C4D → DAZ reference geometry
        context_v1.json      # camera, display-mode, selection
        latest.json          # {"fbx": "context_v3.fbx", ...}
      pose/
        pose_v1.dtu          # DAZ → C4D incremental (no geo)
        latest.json
      full/                  # reserved for full-character rebuild
```

Files are versioned monotonically (`*_v<N>.*`). `latest.json` lets
the consumer poll a stable filename. Old versions are pruned to 3 /
5 newest on write.

### Sync modes

| Mode                 | Direction | Payload                                                 | Speed (target) |
| -------------------- | --------- | ------------------------------------------------------- | -------------- |
| `pose_only`          | DAZ → C4D | Per-bone REL rotation + hip/pelvis REL position         | **< 2 s**      |
| `pose_plus_morphs`   | DAZ → C4D | Same as above + `MorphValues { name: weight }`          | 2 – 5 s        |
| `full_character`     | DAZ → C4D | Legacy FBX + full DTU — uses existing `genesis_import`  | 30 – 90 s      |
| `context_update`     | C4D → DAZ | Proxy FBX of selected objects + camera JSON             | 1 – 8 s        |
| `camera_update`      | C4D → DAZ | Camera JSON only                                        | **< 0.5 s**    |

### Identity (3-level fallback)

1. Object-level `LSCP_IDENTITY` string user-data (json blob with
   `session_id`, `character_id`, `role`, `id`, `daz_name`).
2. Document-level `BaseContainer[1057462]` `bone_map` (name → UUID).
3. `doc.SearchObject(name)` — original behaviour.

Duplicate prevention: `IncrementalApply.ensure_single_character()`
returns the existing root if found; `genesis_import` checks for that
root and skips the FBX merge when the incoming DTU's `session_id`
matches.

## New workflow

1. **Open C4D scene** containing environment, lighting, staging.
2. **Initial import** from DAZ via the legacy "Send to Cinema 4D" —
   exactly as today. After import the root rig is stamped with a fresh
   LSCP session (session.json sidecar + doc `BaseContainer[1057462]`).
3. Open **Plugins → Daz 3D → LSCP** (the new panel).
4. Select the objects in C4D that should act as reference (floor, set,
   hero prop, camera). Click **Send Context to DAZ**. A proxy FBX is
   written under `LSCP/sessions/<uuid>/context/` and a `latest.json`
   pointer updates.
5. Click **Tell DAZ to Load Context**. DAZ launches with
   `lscp_import_context.dsa`, atomically replacing any previous
   `LSCP_Context` group with the new proxy; the camera is set to match
   the C4D view.
6. **Pose the character in DAZ**. The reference geometry is visible
   (wire-boxes, non-selectable), so the artist now knows exactly what
   the shot needs.
7. Run `lscp_write_pose.dsa` from the DAZ script pane — or assign it to
   a custom action — to dump `pose_v<N>.dtu`.
8. Back in C4D click **Update Pose From DAZ**. The character is
   re-posed in place. No duplicates. Materials, xpresso, subdivision
   and any downstream rigging are untouched.
9. Repeat steps 6-8 as often as needed.

## Timing expectations

- Pose-only apply (step 8): dominated by `c4d.EventAdd` + viewport
  redraw; typically **< 2 s** for a Genesis 8/9 rig (≈200 bones).
- Context push (step 4): bounded by FBX export of the selection
  (1–8 s depending on polycount). Enable `decimate_ratio` in the panel
  if the set is heavy.
- Full character rebuild: unchanged from the stock bridge (30–90 s).

## Failure cases / limitations

- **No persistent socket**. Both DAZ and C4D are run as separate
  processes; LSCP is **file-transport only**. "Live" is rapid manual
  buttons, not true real-time sync. Wiring a socket requires a QWebSocket
  server inside `DzC4DAction`, which is out of scope for a drop-in
  Python upgrade.
- **Headless DAZ launch** (`DazRunner`) is best-effort. Different DAZ
  installs live in different paths; the default executable may need to
  be edited in `DazRunner.default_daz_executable()` for some studios.
  Users can instead keep DAZ open and run the two `.dsa` scripts
  manually from the script pane — that path is always supported.
- **Pose-apply coordinate convention** mirrors the existing
  `DtC4DPosing.Poses.restore_pose`: X/Y positive, Z negated. Figures
  rigged with non-standard orientations may need a `clear_pose` pass
  before the first incremental update.
- **Morph drivers must already exist** for `pose_plus_morphs` to have
  effect: LSCP only sets slider values, it does not create new morph
  targets. Use the legacy import for new morph sets.
- **Relink is manual** when a pre-LSCP character is loaded — the user
  selects the rig root in C4D and clicks "Relink Selection to Session".
- **Protocol version** is encoded in every file (`PROTOCOL_VERSION = 1`)
  so future incompatible changes can be refused cleanly.
- If the C4D `LSCP` package is missing (partial install), the legacy
  bridge continues to work unchanged — the hooks in `CustomImports.py`
  fail soft.

## Advanced (already wired)

- **Camera sync** via `Send Camera Only` → `SYNC_CAMERA_UPDATE` — no
  geometry, sub-second.
- **Display-mode hint** (`wireframe` / `ghost` / `solid`) in the
  context JSON; `lscp_import_context.dsa` applies `WireBox` draw style
  by default.
- **Session inspector** — the dropdown at the top of the LSCP panel
  lists every LSCP-tagged character in the current document.
- **Open Session Folder** button for offline inspection / debugging.
