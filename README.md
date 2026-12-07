# step-to-glb

[中文说明](README.zh-CN.md) · [한국어](README.ko.md)

![An assembly drawing of the sample part: numbered balloons point at five parts, a parts list gives the names kept in the glb, and the STEP line that holds the name of the rod is highlighted](docs/step-to-glb.png)

An agent skill that converts STEP / STP CAD files into glb and keeps every part's name and the
assembly hierarchy, so the model can be scripted by part name in Unity, Unreal, Blender, three.js
or a digital twin. It then health-checks the result and reports it.

Tell your coding agent "convert this .stp to glb" and it will:

1. read the STEP header: schema (AP203 / AP214 / AP242), whether it has colours, units, part count;
2. convert headless with [FreeCAD](https://www.freecad.org/), or with
   [Mayo](https://github.com/fougue/mayo) when the STEP has colours;
3. check the glb: named nodes, meshes, triangles, file size, real-world size, and that every CAD
   face made it in;
4. work out which axis is up from two named parts, and stand a lying model upright;
5. write a part-name tree beside the glb, and compare the names of two CAD revisions on request.

## Requirements

- An agent that runs commands on your own machine, for example Claude Code. A cloud-only chat
  cannot run FreeCAD.
- **FreeCAD 1.x.** Nothing else: the scripts use the standard library only and fall back to the
  Python inside FreeCAD when the machine has none. If FreeCAD is missing the skill asks before
  installing it.
- **Mayo** (optional) keeps STEP colours. Windows and Linux only; there is no macOS build, so on a
  Mac colours are dropped and the conversion says so.

## Install

With the [skills CLI](https://github.com/vercel-labs/skills):

```
npx skills add goodspeed2011/step-to-glb
```

Or copy the folder into your agent's skills directory. For Claude Code:

```
git clone https://github.com/goodspeed2011/step-to-glb
mkdir -p ~/.claude/skills
cp -R step-to-glb/skills/step-to-glb ~/.claude/skills/
```

On Windows (PowerShell):

```
git clone https://github.com/goodspeed2011/step-to-glb
Copy-Item -Recurse step-to-glb\skills\step-to-glb "$env:USERPROFILE\.claude\skills\"
```

Start a new session afterwards so the agent picks the skill up.

## Use

Ask in plain words, in any language:

- "Convert `~/cad/machine.stp` to glb for Blender, put it in `~/models/`"
- "Does this STEP have colours?"
- "The converted model is lying on its back"
- "What changed between these two CAD revisions?"
- "把这个 stp 转成 glb"

The scripts also work on their own. `s2g` below stands for
`sh skills/step-to-glb/scripts/step2glb.sh` (macOS / Linux) or
`skills\step-to-glb\scripts\step2glb.cmd` (Windows):

| Command | What it does |
|---|---|
| `s2g doctor` | Lists Python, FreeCAD and Mayo; ends with `READY` or `NOT READY` |
| `s2g check <file.stp \| folder \| archive.zip>` | Reads the STEP header in about a second |
| `s2g convert <file.stp> --out <model.glb \| folder>` | Converts, writes the name tree, prints the health report |
| `s2g inspect <model.glb> --tree 2 --expect A,B --locate A,B` | Health report for any glb |
| `s2g orient <model.glb> --up -z` | Rotates the root so the given axis becomes +Y |
| `s2g compare <old> <new>` | Compares part names of two revisions (`.tree.txt` or `.glb`) |
| `s2g tree <file.stp>` | Writes the name tree without converting |

Mesh density, colours, orientation and the pitfalls of headless FreeCAD are explained in
[SKILL.md](skills/step-to-glb/SKILL.md); Unity import notes are in
[references/unity-import.md](skills/step-to-glb/references/unity-import.md).

## Tested on

| System | FreeCAD | Notes |
|---|---|---|
| Windows 11 | 1.1.1 | with Mayo 0.10; an 85 MB assembly converts in about 50 s |
| macOS 27, Apple Silicon | 1.1.4 (Homebrew cask) | a 185 MB assembly converts in about 190 s |
| Linux | not yet tried | install paths are built in; reports welcome |

A public sample to try it with (AP214, five colours, 0.4 MB) is
[`as1-oc-214.stp`](https://github.com/tpaviot/pythonocc-demos/blob/master/assets/models/as1-oc-214.stp).
It should give 28 named nodes, 18 meshes and 7,300 triangles.

## Known limits

- Colours need Mayo, which has no macOS build.
- `compare` works best on two files of the same kind (two `.tree.txt` or two `.glb`). A tree counts
  CAD faces and a glb counts meshed faces, so mixing them can report parts as changed that are not.
- FreeCAD cannot mesh some CAD faces, and the glTF writer leaves them out. `convert` meshes the
  affected parts again with other settings, then lists the faces still missing (part, surface type,
  area) and reports `HEALTH: PROBLEMS`. On a 105,000-face assembly the retry recovered 30 of 58;
  28 stayed missing, up to 123 mm2 each. Mayo output is not checked.

## Development

```
python3 -m unittest discover -s tests -v
```

The tests need no FreeCAD and run on Windows, macOS and Linux in CI.

To build a `.skill` package (a zip of the skill folder):

```
cd skills && zip -r ../step-to-glb.skill step-to-glb
```

## License

[MIT](LICENSE)
