# Device illustrations

Blender scenes behind the pictures on `/devices` (`frontend/public/devices/art`).

1. `pip install bpy`, then put these scripts and the anatomy files in `/tmp/anat` (the scripts use that path).
2. Anatomy: HuBMAP Human Reference Atlas, Visible Human male, CC BY 4.0, from
   `https://raw.githubusercontent.com/hubmapconsortium/ccf-releases/main/`:
   `v1.3/models/VH_M_Heart.glb` as `heart.glb`, `v1.4/models/3d-vh-m-blood-vasculature.glb` as `vasc.glb`,
   `v1.3/models/VH_M_Skin.glb`, `v1.3/models/VH_M_Kidney_L.glb`. All share one coordinate frame (1 unit = 1 cm here).
3. `bash all.sh` renders the set (about 20 minutes on 4 cores), except the left microaxial pump:
   `python dev_micro.py hi` and `python route.py hi`. Scenes: `dev.py` (rp, dl, m55, iabp, iabp0, hm),
   `heart2.py` (lafa, tvad, cva, ra-va, ra-vv), `body.py` (va, vv and the *-route views). Leave out `hi` for a quick draft.
4. Convert the PNGs to WebP under the names used in `frontend/src/lib/deviceArt.ts` (labels are there too).
5. `python paths.py frontend/src/data/deviceArtPaths.json` writes the blood paths.

## Live ECMO picture (inside a case)

`case_map.py` renders the patient without a device, the same patient with dark arterial blood, the pump and the
oxygenators in one shared frame (`for n in patient patient-desat pump oxygenator oxygenator-b atria; do python case_map.py $n hi; done`).
`python case_map_export.py /tmp/anat frontend/public/devices/art` writes the `ecmo-case-*.webp` layers. Cannulas, tubing,
colours and numbers are drawn live over them (`EcmoPatientPicture.tsx`, geometry in `lib/ecmoPicture.ts`, same centimetres
as the scene). The LA-FA pump picture (`PercutaneousVadCircuitMap.tsx`) uses the same layers plus the opened atria.
