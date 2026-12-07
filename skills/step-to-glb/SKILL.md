---
name: step-to-glb
description: Convert STEP/STP CAD files (single parts or whole assemblies) into glb/glTF that keeps every part's name and the assembly hierarchy, headless with FreeCAD (or Mayo when the STEP carries colours), then health-check the result - names, node/mesh/triangle counts, file size, real-world size, which axis is up - and report it. Use this whenever someone wants a STEP/STP file or a CAD zip turned into a model for Unity, Unreal, Blender, three.js or a digital twin; asks whether a STEP has colours (AP203 vs AP214/AP242); wants a CAD-derived glb smaller, lighter or smoother; needs to know what changed between two CAD revisions; finds a converted model lying on its back or with holes / missing faces; or hits FreeCAD headless trouble such as an almost empty glb or "skipped node ... without triangulation". Also for requests like "stp 转 glb", "CAD 转 glb", "STEP 파일을 glb로 변환".
---

# STEP → glb

Turns a STEP file into a glb that keeps each part's name and the assembly tree, so the engine side
(pivots, colours per part, animation, picking, signal mapping) can find parts by name. Everything
runs headless from the command line. Nothing is written into a game-engine project unless the user
asks for it.

## Running the script

Everything goes through `scripts/step2glb.py`, started by a launcher that finds a working Python
3, or falls back to the Python that ships inside FreeCAD. So FreeCAD is the only thing a machine
really needs. Below, **`s2g`** stands for the launcher:

- Windows (PowerShell, cmd or Git Bash): `"<skill>\scripts\step2glb.cmd"`
- macOS / Linux: `sh "<skill>/scripts/step2glb.sh"`

(`<skill>` is this skill's folder.) Options that pick the programs go before the command:
`s2g --freecad <path> convert ...`, likewise `--mayo <path>`, or set `FREECADCMD` / `MAYOCONV`.

## Step 0: set up (first use on a machine)

```
s2g doctor
```

It lists Python, FreeCAD (with version) and Mayo and ends with `READY` or `NOT READY`.

- **READY**: carry on with step 1.
- **FreeCAD missing**: `doctor` prints `NOT READY` and exits 3, or the launcher itself stops with
  "no Python 3 and no FreeCAD found" (exit 9). Then:
  1. Tell the user that FreeCAD is needed (free; about 2 GB on disk; a few minutes to install; it
     also brings the Python the script needs) and **ask before installing**. Installing changes
     their system, so it is their call.
  2. If they agree, install it:
     - Windows: `winget install --id FreeCAD.FreeCAD -e --accept-package-agreements --accept-source-agreements`
       (per-user; Windows may show a permission prompt). Without winget, the installer from
       freecad.org.
     - macOS with Homebrew (`brew --version` works): `brew install --cask freecad`.
     - macOS without Homebrew: installing Homebrew needs the user's password, which you cannot type
       for them. Ask them to download the .dmg from freecad.org and drag FreeCAD into Applications
       (or install Homebrew themselves), then say when done.
     - Linux: a FreeCAD 1.x package needs `sudo`, so give the user the command to run themselves.
  3. Run `s2g doctor` again and continue only on `READY`.
- **FreeCAD found but it does not start**: `doctor` prints
  `NOT READY: FreeCAD was found but does not run` and exits 4. Don't reinstall. The FreeCAD line
  shows the path and what happened:
  - A path given with `--freecad` / `FREECADCMD` must be FreeCADCmd (`freecadcmd`), not the
    FreeCAD GUI program.
  - On macOS the system may be blocking a freshly downloaded app: ask the user to open FreeCAD.app
    once from Finder (right-click > Open), then run `s2g doctor` again.
- Don't install a separate Python: FreeCAD's own is enough.
- **Mayo** is optional; it only matters for STEP files with colours (step 2). Offer it only then,
  and only if the user wants the colours: Windows
  `winget install --id Fougue.Mayo -e --accept-package-agreements --accept-source-agreements`;
  Linux AppImage from github.com/fougue/mayo/releases. There is no macOS build, so on a Mac the
  colours are lost (the conversion still works and says so).

Tested on Windows 11 (FreeCAD 1.1.1, Mayo 0.10) and on macOS 27 on Apple Silicon (FreeCAD 1.1.4
from Homebrew). Linux paths are built in but not yet tried there. If FreeCAD is installed and
still not found, pass `--freecad`. On macOS it is
`/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd`
(`find /Applications/FreeCAD*.app -iname freecadcmd`).

Big assemblies take minutes with FreeCAD, most of it the import: an 85 MB STEP took ~50 s
(~35 s import + ~15 s meshing), a 185 MB one ~190 s (~155 s import + ~30 s meshing). Mayo needs
about half. Run the commands with a long timeout (10 min) or in the background. The
script deletes its own temp files; FreeCAD updates its cache and `user.cfg` as it always does, and
the one import setting the job changes is put back.

## Workflow

### 1. Find the right file

CAD deliveries often come as a zip with several formats. `check` lists what is there:

```
s2g check "<folder | archive.zip | file.stp>"
```

- Use the STEP. IGES has no usable assembly structure; OBJ/STL lose the part names (an OBJ can still
  serve as a colour reference).
- Extract a zip into a new, empty folder next to it, then work on the extracted `.stp`.
- Several STEP files: the top assembly usually has the most `assembly links`. Ask if still unclear.

### 2. Read the header

`check <file.stp>` reads the file in about a second and tells you, before any conversion:

- **Colours.** AP203 edition 1 (`CONFIG_CONTROL_DESIGN`) cannot store colours, so no converter can
  produce a coloured glb from it. The fix is at the source: ask whoever exported it for AP214 or
  AP242 (one option in the CAD export dialog). Tell the user this up front if colours matter.
- Who wrote it (CAD system, author/organisation; a converter name there means the original CAD is
  unknown), units, parts (`products`), solids and B-rep faces.
- An **up hint** when the CAD system is known (step 5).

### 3. Convert

```
s2g convert "<file.stp>" --out "<model.glb or folder>"
```

- Without `--out` the glb lands next to the STEP, which is often the customer's delivery folder.
  Prefer the user's working folder when they have one; ask if unsure. `--out` may be a folder.
- A part-name tree `<model>.tree.txt` is written beside the glb (both engines).
- An existing file is never overwritten unless `--overwrite` is passed; only pass it when replacing
  that file is what the user wants.
- Engine: `--engine auto` (default) uses Mayo when the STEP has colours, FreeCAD otherwise (see
  "Colours").
- Density: FreeCAD defaults to `--linear 0.3 --angular 0.3`, Mayo to `--mayo-quality Precise`; see
  "Mesh density" before changing them.
- Write straight into an engine project (e.g. Unity `Assets/`) only on request: the engine imports
  it at once, and replacing a model that a scene already uses can break that scene.

### 4. Health check

`convert` ends with the report that `inspect` prints for any glb. Then look at names, using the new
tree (or, for a new revision, the previous version's tree):

```
s2g inspect "<model.glb>" --tree 2 --expect "NAME,NAME" --locate "NAME,NAME"
```

`inspect` is instant, so convert first and choose names afterwards. Good result:

- `HEALTH: OK` and no `skipped` warning. About 0.1 MB for a big assembly means the parts were not
  triangulated (see Pitfalls).
- `named` equals `nodes`: the names survived.
- `faces: all <n> CAD faces have triangles in the glb` (FreeCAD engine only). If some are missing,
  see "Missing faces" before reporting.
- `extent` matches the real object in metres (glTF is always metres). 1000x off means a unit
  problem in the STEP.
- `materials 0` is normal for a STEP without colours.
- `--expect` checks that name fragments exist (substring, case-insensitive, so counts include
  longer names). Ask the user for 2-4 parts that matter to them (moving parts, parts they will
  script against), or pick obvious ones from the tree.

### 5. Find out which way is up

The glb's up direction depends on the CAD package and on the converter:

- FreeCAD's glTF export assumes the CAD model is Z-up and rotates it to glTF's Y-up.
- Mayo writes the CAD axes unchanged.
- Creo, SolidWorks and Inventor model Y-up by default; CATIA and NX Z-up. So a Y-up model
  converted with FreeCAD lies on its back (up = -Z), and a Z-up model converted with Mayo does too
  (up = +Z). `check` prints this as a hint when it recognises the CAD system.

Don't decide from the extents: two sides of a machine are often within a few percent. Locate a
part at the bottom and one at the top (feet, casters, base plate / lamp, top cover, mast):

```
s2g inspect "<model.glb>" --locate "<bottom part>,<top part>"
```

The axis on which their centres differ most is up; the sign is top minus bottom. If up is not +Y:

- **New model, nothing depends on it yet:** stand it up and say so in the report.
  `s2g orient "<model.glb>" --up -z --locate "<bottom>,<top>"`
  (`--up` = the axis that currently points up; only the root node is rotated; the file records it
  and refuses to rotate twice).
- **Replacing an earlier version in an existing scene:** keep the earlier convention (the scene may
  already rotate the instance, and a re-oriented model would then end up wrong). Don't orient;
  give the engine-side rotation instead. Ask if unsure.

Engine-side rotations: Unity with glTFast, up = -Z: `Euler(90, 0, 0)`; up = +Z: `Euler(-90, 0, 0)`
(the +Z case is derived, see references/unity-import.md). Blender, up = -Z: rotate X +90 deg;
up = +Z: X -90 deg (both checked in Blender 4.0).

### 6. Report

Short, in the user's language:

```
<STEP file>: <schema>, colours yes/no, <unit>, <products> parts in the CAD (check)
-> <glb path>: <size> MB, <nodes> nodes (all named), <meshes> placed parts, <triangles> triangles
   engine <FreeCAD|Mayo>, density <...>, <time> s; name tree: <path>
   up: +Y | was <axis>, oriented | <axis>, rotate <...> in <engine>
   faces: all in the glb | <n> missing in <parts> (largest <area> mm2), <what it means>
   expected parts: found / missing ...
   changes since <previous version>: <from compare, if asked>
   problems: none | ...
   next: <what to do in the engine, or what to ask the CAD author>
```

## Missing faces

FreeCAD's mesher sometimes makes no triangles for a face, and the glTF writer then leaves that face
out of the glb without a message: a hole in the model, while everything else looks fine. `convert`
(FreeCAD engine) deals with it in two steps:

- After meshing, every part with empty faces is meshed again with up to five other settings
  (coarser or finer angle and chord), keeping the result with the fewest empty faces. Only those
  parts change; `convert` lists them under `re-meshed`, with the settings used.
- Then it compares the CAD face count with the sub-meshes in the glb (one per face) and prints
  `faces`: all present, or how many are missing, per part with surface type and area. Missing faces
  with zero area (degenerate CAD faces) lose nothing visible and are not a problem; any other
  missing face makes `HEALTH: PROBLEMS`.

Measured on a 1,595-part assembly (104,928 faces): at 0.3 mm / 0.3 rad, 58 faces in 26 parts got no
triangles, mostly cone faces (chamfers, countersinks, screw heads). Re-meshing those parts recovered
30. The other 28 got no triangles with any setting, after `Shape.fix`, or meshed as a face on its
own: FreeCAD cannot mesh them. A finer mesh for the whole model made it worse (72 empty faces at
0.05 mm / 0.1 rad).

When `faces` still reports missing faces:

1. Don't re-convert finer or coarser for the whole model; the retry has already tried what helps.
2. Size them against the part: a few mm2 on a screw head is a pinhole; tens of mm2 on a housing,
   panel or anything seen up close will show.
3. Tell the user how many, in which parts, and the largest area, and that the rest of the model is
   complete. Then, by what they need:
   - small faces or unimportant parts (fasteners, hidden internals): accept, and say so;
   - faces that matter: ask the CAD author to repair those features or export the parts again,
     then convert again. Name the parts and the surface types (usually cones).
   - Mayo is another converter, but it meshes with the same OpenCASCADE library; whether it meshes
     these faces is untested, and it does not report missing faces.

## Mesh density

FreeCAD takes two limits:

- **linear** (mm): the largest gap allowed between mesh and true surface. Governs big curved
  surfaces.
- **angular** (rad): the largest angle allowed between neighbouring facets. Governs small round
  features (holes, fillets, knobs, screw heads), which hold most of the triangles in machine CAD.

The default 0.3 mm + 0.3 rad comes from close-up renders of a real ~1.3 m machine assembly
(~1,000 parts, ~53k CAD faces), comparing 30-80 mm round parts:

| angular | file size | triangles | close-up |
|---|---|---|---|
| 0.5 rad | 0.8x | 0.6x | rims of small round parts visibly polygonal |
| **0.3 rad** | **1x (~50 MB)** | **1x (~2 M)** | smooth |
| 0.2 rad | 1.4x | 1.7x | same as 0.3 |
| 0.1 rad | 2.7x | 4.4x | same as 0.3 |

- 0.1 rad is what FreeCAD's `Shape.tessellate()` uses when only the linear value is given; that
  is why scripts that set "0.3 mm" alone produce huge files.
- At whole-machine viewing distance all four look identical; the difference is close-ups only.
- Scale linear with the model: ~0.3 mm for a 1-3 m machine, ~0.05 mm for a hand-sized part, a few
  mm for a building. `convert` prints a NOTE when the value looks off for the model's size.
- Smaller file: raise angular to 0.5 first (only small round features get coarser), then linear.
- Each placed part is exported as its own mesh, with one primitive (sub-mesh) per CAD face. The
  JSON describing them costs ~0.3 KB per primitive (~17 MB for ~53k) however coarse the mesh.
  Engines see one sub-mesh per face: handy for colouring single faces, many draw calls on huge
  assemblies.
- Mayo ignores these numbers. Its "user defined" mode ignored the angle and meshed far denser than
  FreeCAD at the same values, so the script uses Mayo's presets:
  `--mayo-quality VeryCoarse|Coarse|Normal|Precise|VeryPrecise`. `Precise` (default) gave ~1.4x
  the triangles of the FreeCAD default on the same assembly; `Normal` ~0.5x, coarser than FreeCAD
  at 0.5 rad.

## Colours

- FreeCAD headless drops STEP colours: an AP214 sample with 5 colours came out with 0 materials.
  Mayo kept all 5. So: colours in the STEP -> Mayo (`auto` does it); no colours -> FreeCAD.
- Mayo writes only base colours, and glTF's default metallic value is 1, so Blender and Unity would
  show every part as dark metal. `convert` adds metallic 0 / roughness 0.5 where missing and says
  so; `inspect` flags any glb that still lacks them.
- Part names survive in both engines; Mayo's material names are generic (`mat_0`, `mat_1`, ...).
- Other Mayo differences: repeated instances get the product name (four identical casters all get
  the same name; FreeCAD makes them unique: `X`, `X001`, ...), fewer nodes on big assemblies, and
  the axes (step 5). If unique names matter more than colours, convert with both and `compare`.
- No colours at all (AP203): colour on the engine side by part name. Not part of this skill. CAD
  colours rarely match the real machine anyway (button caps are often plain white in CAD).

## Comparing CAD revisions

```
s2g compare "<old.tree.txt | old.glb>" "<new.tree.txt | new.glb>"
```

Prints, per top-level assembly, what was added or removed and what changed type (group <-> single
part), ignoring trailing numbers so that pure renumbering is not reported as a change. Then the
names that still exist but now stand for a different part or place, and how many names are
unstable.

Why this matters: names without a CAD name (`SOLID053`, `SHELL040`, `COMPOUND097`) are counters
the importer assigns, and numbered repeats (`X001`, screws like `X_053`) follow the order of parts
in the file. When the CAD author adds one screw, everything after it is renumbered, so the same
name can point at a different part in the next revision. Tell the user which names their scripts
or scenes should not rely on, and list the real changes per assembly in the report.
`s2g tree <file.stp>` writes a name tree without converting (about as slow as an import).

## Pitfalls (each of these cost real time once)

| Symptom | Cause | Fix |
|---|---|---|
| glb ~0.1 MB, nothing visible, log full of `skipped node ... without triangulation` | Headless FreeCAD has no 3D view, so nothing gets triangulated and the glTF writer skips every part | `freecad_job.py` meshes each part and writes the shape back; seeing this means the script was changed |
| Small holes in the model, `faces: <n> of <m> CAD faces have no triangles` | FreeCAD's mesher made no triangles for those faces, and the glTF writer drops such faces silently | `convert` re-meshes those parts and reports what is still missing; see "Missing faces" |
| FreeCADCmd tries to open your arguments as files, odd errors | FreeCADCmd treats every command-line argument as a document to open | Pass parameters as environment variables (the driver does); never add CLI args to `freecad_job.py` |
| `python3` on Windows opens the Microsoft Store or says "Python was not found" | A Store placeholder, not a real Python | Use the launcher; it skips the placeholder |
| Colours missing with an AP214/AP242 STEP | FreeCAD headless | Mayo |
| Colours via FreeCAD GUI macros | `FreeCAD.exe` runs `.py`/`.FCMacro` before the GUI exists | Dead end, use Mayo |
| Coloured parts look like dark metal | glTF default metallic = 1, Mayo writes none | `convert` fixes it; for other files see `inspect` |
| One node, no part names | STEP import set to "single compound" | The job turns compound mode off for the run and restores the user's setting |
| Hundreds of MB / millions of triangles at "0.3 mm" | Only linear deflection given; angular falls back to 0.1 rad | Always pass both (the driver does) |
| Model lying down or upside down | Axis conventions (step 5) | `orient`, or rotate in the engine |
| A script finds the wrong part after a CAD update | Counter names renumbered | `compare`; script against assembly/part names |
| Unity: a new material on a part "doesn't apply" | Each CAD face is a separate material slot | Assign all slots (references/unity-import.md) |

## Files

- `scripts/step2glb.cmd` / `scripts/step2glb.sh`: launchers (pick a Python, or FreeCAD's own).
- `scripts/step2glb.py`: driver with `doctor`, `check`, `tree`, `convert`, `inspect`, `orient`,
  `compare`. Standard library only.
- `scripts/freecad_job.py`: runs inside FreeCADCmd; parameters come in as `S2G_*` environment
  variables.
- `references/unity-import.md`: Unity (glTFast) import, orientation, materials, re-import of a new
  CAD revision. Read it when the glb goes into Unity.
