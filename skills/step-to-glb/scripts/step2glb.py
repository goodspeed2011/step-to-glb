#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""step-to-glb driver: check a STEP file, convert it to glb (FreeCAD or Mayo,
headless), and health-check / orient / compare the result.
Start it through step2glb.cmd (Windows) or step2glb.sh (macOS/Linux): they find
a working Python, or use the one inside FreeCAD.

  python step2glb.py doctor
  python step2glb.py check   <file.stp | folder | archive.zip>
  python step2glb.py tree    <file.stp> [--out names.tree.txt]
  python step2glb.py convert <file.stp> [--out model.glb | --out folder] [--linear MM] [--angular RAD]
                             [--engine auto|freecad|mayo] [--mayo-quality PRESET] [--up AXIS]
                             [--no-tree] [--overwrite] [--expect A,B] [--locate A,B]
  python step2glb.py inspect <model.glb> [--expect A,B] [--locate A,B] [--tree DEPTH]
  python step2glb.py orient  <model.glb> --up <+y|-y|+z|-z|+x|-x> [--out other.glb] [--locate A,B]
  python step2glb.py compare <old.tree.txt | old.glb> <new.tree.txt | new.glb>

Engines: FreeCAD (default; keeps names + hierarchy, drops colours) and Mayo
(mayo-conv; keeps colours). "auto" picks Mayo only when the STEP has colours.
Both are found on PATH or in the usual install folders; override with
--freecad / --mayo (before the command) or FREECADCMD / MAYOCONV.
Standard library only, so FreeCAD's own bin/python.exe can run this file too.
"""
import argparse
import collections
import glob
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
JOB = os.path.join(HERE, "freecad_job.py")
DEFAULT_LINEAR_MM = 0.3
DEFAULT_ANGULAR_RAD = 0.3
MAYO_QUALITY = ("VeryCoarse", "Coarse", "Normal", "Precise", "VeryPrecise")
STEP_EXT = (".stp", ".step")
MIN_FACE_MM2 = 0.01  # a missing face below this area is degenerate: nothing visible is lost

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def mb(n):
    return "%.1f MB" % (n / 1e6)


def num(n):
    return "{:,}".format(n)


# --------------------------------------------------------------------- check

SCHEMAS = [  # (FILE_SCHEMA marker, name, can the schema carry colours)
    ("CONFIG_CONTROL_DESIGN", "AP203 edition 1", False),
    ("AP203_CONFIGURATION_CONTROLLED", "AP203 edition 2", True),
    ("AUTOMOTIVE_DESIGN", "AP214", True),
    ("AP242_MANAGED_MODEL_BASED", "AP242", True),
]
CAD_UP = [  # (text in the CAD system name, its default up axis)
    ("CREO", "Y"), ("PRO/ENGINEER", "Y"), ("SOLIDWORKS", "Y"), ("INVENTOR", "Y"),
    ("CATIA", "Z"), ("UNIGRAPHICS", "Z"), ("SIEMENS", "Z"),
]
COUNTED = [
    "PRODUCT", "NEXT_ASSEMBLY_USAGE_OCCURRENCE", "MANIFOLD_SOLID_BREP", "BREP_WITH_VOIDS",
    "SHELL_BASED_SURFACE_MODEL", "ADVANCED_FACE", "STYLED_ITEM", "OVER_RIDING_STYLED_ITEM",
    "COLOUR_RGB", "DRAUGHTING_PRE_DEFINED_COLOUR", "PRESENTATION_LAYER_ASSIGNMENT",
    "PLANE", "CYLINDRICAL_SURFACE", "CONICAL_SURFACE", "SPHERICAL_SURFACE", "TOROIDAL_SURFACE",
    "B_SPLINE_SURFACE_WITH_KNOTS", "SURFACE_OF_REVOLUTION", "SURFACE_OF_LINEAR_EXTRUSION",
]
TOKEN = re.compile(rb"([A-Z][A-Z0-9_]*)\s*\(")
SI_LENGTH = re.compile(rb"SI_UNIT\s*\(\s*(\.[A-Z]+\.|\$)\s*,\s*\.METRE\.\s*\)")
CONV_UNIT = re.compile(rb"CONVERSION_BASED_UNIT\s*\(\s*'([^']*)'")


def scan_step(path):
    counts = collections.Counter()
    units = set()
    with open(path, "rb") as f:
        head = f.read(65536)
        f.seek(0)
        rest = b""
        while True:
            block = f.read(16 * 1024 * 1024)
            if not block:
                data, rest = rest, b""
            else:
                data = rest + block
                cut = data.rfind(b";") + 1  # never split an entity between blocks
                data, rest = data[:cut], data[cut:]
            counts.update(TOKEN.findall(data))
            for m in SI_LENGTH.finditer(data):
                units.add((m.group(1).strip(b".").decode("latin-1").replace("$", "") + " METRE").strip())
            for m in CONV_UNIT.finditer(data):
                units.add(m.group(1).decode("latin-1"))
            if not block:
                break
    text = head.decode("latin-1")
    header = {}
    for key in ("FILE_DESCRIPTION", "FILE_NAME", "FILE_SCHEMA"):
        m = re.search(key + r"\s*\((.*?)\)\s*;", text, re.S)
        header[key] = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
    return {k: counts.get(k.encode(), 0) for k in COUNTED}, units, header


def colour_counts(c):
    styled = c["STYLED_ITEM"] + c["OVER_RIDING_STYLED_ITEM"]
    colours = c["COLOUR_RGB"] + c["DRAUGHTING_PRE_DEFINED_COLOUR"]
    return styled, colours, styled > 0 and colours > 0


def step_has_colour(path):
    return colour_counts(scan_step(path)[0])[2]


def check_file(path):
    c, units, header = scan_step(path)
    schema_raw = header.get("FILE_SCHEMA", "")
    schema, colour_ok = "unknown schema", True
    for marker, name, can in SCHEMAS:
        if marker in schema_raw.upper():
            schema, colour_ok = name, can
            break
    # FILE_NAME(name, time, (authors), (organisations), preprocessor, originating system, authorisation)
    quoted = re.findall(r"'((?:[^']|'')*)'", header.get("FILE_NAME", ""))
    origin = quoted[-2] if len(quoted) >= 5 else ""
    preproc = quoted[-3] if len(quoted) >= 5 else ""
    people = [q for q in quoted[2:-3] if q.strip()] if len(quoted) >= 5 else []
    written = origin or "?"
    if preproc and preproc != origin:
        written += " | " + preproc
    if people:
        written += " | author/org: " + ", ".join(people)[:80]
    styled, colours, has_colour = colour_counts(c)

    print("STEP: %s (%s)" % (path, mb(os.path.getsize(path))))
    print("  schema      : %s -> %s" % (schema_raw[:120], schema))
    print("  written by  : %s" % written)
    print("  units       : %s" % (", ".join(sorted(units)) or "not found"))
    print("  structure   : products %s | assembly links %s | solids %s | shells %s | B-rep faces %s" % (
        num(c["PRODUCT"]), num(c["NEXT_ASSEMBLY_USAGE_OCCURRENCE"]),
        num(c["MANIFOLD_SOLID_BREP"] + c["BREP_WITH_VOIDS"]), num(c["SHELL_BASED_SURFACE_MODEL"]),
        num(c["ADVANCED_FACE"])))
    print("  surfaces    : plane %s | cylinder %s | cone %s | sphere %s | torus %s | b-spline %s | revolved %s | extruded %s" % tuple(
        num(c[k]) for k in ("PLANE", "CYLINDRICAL_SURFACE", "CONICAL_SURFACE", "SPHERICAL_SURFACE",
                            "TOROIDAL_SURFACE", "B_SPLINE_SURFACE_WITH_KNOTS", "SURFACE_OF_REVOLUTION",
                            "SURFACE_OF_LINEAR_EXTRUSION")))
    print("  colour data : styled items %s | colours %s | layers %s" % (
        num(styled), num(colours), num(c["PRESENTATION_LAYER_ASSIGNMENT"])))
    if has_colour:
        print("  COLOURS     : yes - convert with Mayo to keep them (FreeCAD headless drops colours);")
        print("                'convert' does that by default (--engine auto) when mayo-conv is installed.")
    elif not colour_ok:
        print("  COLOURS     : no - %s has no colour entities at all; no converter can recover them." % schema)
        print("                Fix at the source: ask for an AP214 or AP242 export (one option in the CAD export dialog).")
    else:
        print("  COLOURS     : no - the schema allows colours but this file has none.")
    system = (origin + " " + preproc).upper()
    up = next((axis for key, axis in CAD_UP if key in system), None)
    if up == "Y":
        print("  up hint     : this CAD models Y-up by default -> FreeCAD output usually lies with up = -Z,"
              " Mayo output is upright. Verify with inspect --locate.")
    elif up == "Z":
        print("  up hint     : this CAD models Z-up by default -> FreeCAD output is usually upright,"
              " Mayo output lies with up = +Z. Verify with inspect --locate.")
    if c["NEXT_ASSEMBLY_USAGE_OCCURRENCE"] == 0 and c["PRODUCT"] <= 1:
        print("  NOTE        : single part, no assembly structure - the glb will have one node.")


def is_macos_metadata(name):
    """Finder's resource forks: __MACOSX/ folders in a zip and ._name files beside the real ones.
    They keep the original extension, so they would be counted as STEP files."""
    parts = name.replace("\\", "/").split("/")
    return "__MACOSX" in parts or parts[-1].startswith("._")


def check(path):
    if os.path.isdir(path):
        hits = []
        for root, dirs, files in os.walk(path):
            dirs[:] = [d for d in dirs if d != "__MACOSX"]
            for name in files:
                if is_macos_metadata(name):
                    continue
                if name.lower().endswith(STEP_EXT + (".zip", ".igs", ".iges", ".obj")):
                    full = os.path.join(root, name)
                    hits.append((os.path.getsize(full), full))
        print("Folder: %s" % path)
        for size, full in sorted(hits, key=lambda h: h[1]):
            print("  %10s  %s" % (mb(size), full))
        steps = [h for h in hits if h[1].lower().endswith(STEP_EXT)]
        print("STEP files: %d%s" % (len(steps), "" if steps else "  (look inside the zip files listed above)"))
        if len(steps) == 1:
            print()
            check_file(steps[0][1])
        return
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            infos = [i for i in z.infolist() if not i.is_dir() and not is_macos_metadata(i.filename)]
        print("Zip: %s (%d files)" % (path, len(infos)))
        for i in infos:
            mark = "  <- STEP" if i.filename.lower().endswith(STEP_EXT) else ""
            print("  %10s  %s%s" % (mb(i.file_size), i.filename, mark))
        print("Extract into a new, empty folder next to the zip, then run 'check' on the .stp/.step file.")
        return
    check_file(path)


# ------------------------------------------------------------- glb helpers

def read_gltf(path):
    with open(path, "rb") as f:
        if path.lower().endswith(".gltf"):
            return json.load(f), 0
        magic, _, _ = struct.unpack("<4sII", f.read(12))
        if magic != b"glTF":
            raise SystemExit("%s is not a binary glTF (.glb) file" % path)
        clen, _ = struct.unpack("<I4s", f.read(8))
        return json.loads(f.read(clen).decode("utf-8")), clen


def rewrite_glb_json(path, mutate, out=None):
    """Apply mutate(gltf) to the JSON chunk; the binary chunk is copied unchanged."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"glTF":
        sys.exit("%s is not a .glb file" % path)
    clen = struct.unpack_from("<I", data, 12)[0]
    g = json.loads(data[20:20 + clen].decode("utf-8"))
    if not mutate(g):
        return False
    js = json.dumps(g, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    js += b" " * (-len(js) % 4)
    body = struct.pack("<I4s", len(js), b"JSON") + js + data[20 + clen:]
    target = os.path.abspath(out or path)
    tmp = target + ".tmp"
    with open(tmp, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, 12 + len(body)))
        f.write(body)
    os.replace(tmp, target)
    return True


def scene_roots(g):
    nodes = g.get("nodes", [])
    scenes = g.get("scenes", [])
    if scenes:
        return scenes[g.get("scene", 0)].get("nodes", [])
    children = {c for n in nodes for c in n.get("children", [])}
    return [i for i in range(len(nodes)) if i not in children]


def glb_tree_lines(g, max_depth=None):
    """Indented node list in the same line format as the FreeCAD name tree."""
    nodes, meshes = g.get("nodes", []), g.get("meshes", [])
    lines = []
    stack = [(r, 0) for r in reversed(scene_roots(g))]
    while stack:
        i, depth = stack.pop()
        if max_depth is not None and depth > max_depth:
            continue
        n = nodes[i]
        info = "<mesh faces=%d>" % len(meshes[n["mesh"]].get("primitives", [])) if "mesh" in n else "<group>"
        lines.append("%s%s  %s" % ("  " * depth, n.get("name", "#%d" % i), info))
        for c in reversed(n.get("children", [])):
            stack.append((c, depth + 1))
    return lines


def write_glb_tree(glb, path):
    g, _ = read_gltf(glb)
    lines = glb_tree_lines(g)
    with open(path, "w", encoding="utf-8") as f:
        f.write("glb: %s\nTotal nodes: %d\n\n" % (glb, len(g.get("nodes", []))))
        f.write("\n".join(lines) + "\n")


# --------------------------------------------------------------- conversion

def find_freecad(explicit=None):
    cands = [explicit, os.environ.get("FREECADCMD")]
    cands += [shutil.which(n) for n in ("FreeCADCmd", "freecadcmd")]
    if os.name == "nt":
        bases = [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"),
                 os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", "")]
        for base in bases:
            if base:
                for d in sorted(glob.glob(os.path.join(base, "FreeCAD*")), reverse=True):
                    cands.append(os.path.join(d, "bin", "FreeCADCmd.exe"))
    else:
        for apps in ("/Applications", os.path.expanduser("~/Applications")):
            for app in sorted(glob.glob(os.path.join(apps, "FreeCAD*.app")), reverse=True):
                cands += [os.path.join(app, "Contents", "Resources", "bin", "freecadcmd"),
                          os.path.join(app, "Contents", "Resources", "bin", "FreeCADCmd"),
                          os.path.join(app, "Contents", "MacOS", "FreeCADCmd")]
        cands += ["/usr/bin/freecadcmd", "/usr/local/bin/freecadcmd", "/usr/bin/FreeCADCmd"]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


INSTALL = {
    ("freecad", "win32"): "winget install --id FreeCAD.FreeCAD -e --accept-package-agreements --accept-source-agreements",
    ("freecad", "darwin"): "brew install --cask freecad  (needs Homebrew; otherwise the .dmg from freecad.org,"
                           " dragged into Applications)",
    ("freecad", "linux"): "FreeCAD 1.x from the distribution or freecad.org (needs sudo, so the user runs it)",
    ("mayo", "win32"): "winget install --id Fougue.Mayo -e --accept-package-agreements --accept-source-agreements",
    ("mayo", "darwin"): "none - Mayo has no official macOS build (only from source), so colours are lost on a Mac",
    ("mayo", "linux"): "AppImage from github.com/fougue/mayo/releases (a machine without a display may need xvfb-run)",
}


def install_hint(tool):
    return INSTALL.get((tool, sys.platform), INSTALL[(tool, "linux")])


def freecad_version(fc):
    """(what `FreeCADCmd --version` said, whether the program runs at all)."""
    try:
        proc = subprocess.run([fc, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    except Exception as e:
        return "could not run it: %s" % e, False
    lines = [line.strip() for line in proc.stdout.decode("utf-8", "replace").splitlines() if line.strip()]
    for line in lines:
        if re.search(r"FreeCAD\s+\d+\.", line):
            return line, True
    if proc.returncode == 0:
        return (lines[0] if lines else "version unknown"), True
    return "could not run it: exit %s%s" % (proc.returncode, ", " + lines[0] if lines else ""), False


def doctor(args):
    """What is installed, what is missing, and how to install it.
    Exit 3 without FreeCAD, 4 when FreeCAD is there but does not start."""
    import platform
    print("system  : %s" % platform.platform())
    print("python  : %s (%s)" % (sys.executable, sys.version.split()[0]))
    fc = find_freecad(args.freecad)
    runs = False
    if fc:
        version, runs = freecad_version(fc)
        print("FreeCAD : %s  (%s)" % (fc, version))
        m = re.search(r"FreeCAD (\d+)\.", version)
        if m and int(m.group(1)) < 1:
            print("          note: tested with FreeCAD 1.x; older versions may behave differently")
        if not runs:
            print("          it was found but does not start. --freecad / FREECADCMD must point at FreeCADCmd"
                  " (freecadcmd), not at the FreeCAD GUI program.")
            if sys.platform == "darwin":
                print("          macOS may be blocking it: open FreeCAD.app once from Finder (right-click > Open),"
                      " then run doctor again.")
    else:
        print("FreeCAD : NOT FOUND (required). Install: %s" % install_hint("freecad"))
        if sys.platform == "darwin":
            print("          if it is installed somewhere else: --freecad <path to .../Contents/Resources/bin/freecadcmd>")
    mayo = find_mayo(args.mayo)
    print("Mayo    : %s" % (mayo or "not found - only needed for STEP files with colours. Install: %s"
                            % install_hint("mayo")))
    if not fc:
        print("NOT READY: FreeCAD is missing")
        sys.exit(3)
    if not runs:
        print("NOT READY: FreeCAD was found but does not run")
        sys.exit(4)
    print("READY")


def find_mayo(explicit=None):
    cands = [explicit, os.environ.get("MAYOCONV"), shutil.which("mayo-conv")]
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
            cands += glob.glob(os.path.join(base, "Fougue", "Mayo*", "mayo-conv.exe"))
            cands += glob.glob(os.path.join(base, "Mayo*", "mayo-conv.exe"))
    else:
        for apps in ("/Applications", os.path.expanduser("~/Applications")):
            cands += glob.glob(os.path.join(apps, "Mayo*.app", "Contents", "MacOS", "mayo-conv"))
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def run_freecad(freecad, env_extra):
    fc = find_freecad(freecad)
    if not fc:
        sys.exit("FreeCADCmd not found. Install FreeCAD 1.x: %s. If it is installed, pass --freecad <path>"
                 " (before the command) or set FREECADCMD." % install_hint("freecad"))
    print("FreeCADCmd: %s" % fc)
    t0 = time.time()
    skipped = 0
    unshown = collections.deque(maxlen=15)  # FreeCAD's last lines that were filtered out below
    with tempfile.TemporaryDirectory(prefix="s2g_") as tmp:
        stats_path = os.path.join(tmp, "stats.json")
        env = dict(os.environ)
        env.update(env_extra)
        env["S2G_STATS"] = stats_path
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        job = os.path.join(tmp, "freecad_job.py")  # run a copy: FreeCAD imports it and would leave
        shutil.copyfile(JOB, job)                   # a __pycache__ in the skill folder otherwise
        proc = subprocess.Popen([fc, job], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip()
            if "skipped node" in line.lower():
                skipped += 1
                if skipped <= 3:
                    print("  ! " + line)
                continue
            if line.startswith("[s2g]") or "error" in line.lower() or "traceback" in line.lower():
                print("  " + line)
            elif line.strip():
                unshown.append(line)
        proc.wait()
        stats = {}
        if os.path.exists(stats_path):
            with open(stats_path, encoding="utf-8") as f:
                stats = json.load(f)
    stats["skipped_nodes"] = skipped
    stats["t_total"] = round(time.time() - t0, 1)
    if "error" in stats or len(stats) <= 2:
        if unshown:
            print("  last output of FreeCADCmd:")
            for line in unshown:
                print("  | " + line)
        sys.exit("FreeCAD job failed (exit %s). See the messages above; 'doctor' checks whether FreeCAD"
                 " starts at all." % proc.returncode)
    return stats


def run_mayo(mayo, step, out, quality):
    exe = find_mayo(mayo)
    if not exe:
        sys.exit("mayo-conv not found. Mayo: %s. Or pass --mayo <path> (before the command)." % install_hint("mayo"))
    print("mayo-conv: %s (quality %s)" % (exe, quality))
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="s2g_") as tmp:
        ini = os.path.join(tmp, "mayo.ini")
        # Mayo's presets, not its UserDefined mode: UserDefined ignored the angular value and meshed
        # far denser than FreeCAD at the same numbers. The ini applies to this run only.
        with open(ini, "w", encoding="ascii") as f:
            f.write("[meshing]\nmeshingQuality=%s\n" % quality)
        proc = subprocess.run([exe, os.path.abspath(step), "--use-settings", ini, "--no-progress", "-e", out],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    text = proc.stdout.decode("utf-8", "replace")
    for line in text.splitlines():
        if "error" in line.lower() or "warning" in line.lower():
            print("  " + line.strip())
    print("Timing: total %.1fs (Mayo)" % (time.time() - t0))
    if proc.returncode != 0 or not os.path.exists(out):
        sys.exit("Mayo conversion failed (exit %s):\n%s" % (proc.returncode, text[-2000:]))


def fix_mayo_materials(path):
    """Mayo writes baseColorFactor only, and glTF's default metallicFactor is 1:
    Blender and Unity would show every part as dark metal."""
    fixed = []

    def mutate(g):
        for m in g.get("materials", []):
            pbr = m.setdefault("pbrMetallicRoughness", {})
            if "metallicFactor" not in pbr or "roughnessFactor" not in pbr:
                pbr.setdefault("metallicFactor", 0.0)
                pbr.setdefault("roughnessFactor", 0.5)
                fixed.append(m.get("name", "?"))
        return bool(fixed)

    if rewrite_glb_json(path, mutate):
        print("materials: set metallic 0 / roughness 0.5 on %d material(s) Mayo left unset "
              "(glTF would default to fully metallic)" % len(fixed))


def env_for(step, mode, **kw):
    e = {"S2G_STEP": os.path.abspath(step), "S2G_MODE": mode}
    for key, value in kw.items():
        if value is not None:
            e["S2G_" + key.upper()] = str(value)
    return e


def resolve_out(step, out_arg, ext):
    """--out may be a file or a folder; default is next to the STEP."""
    stem = os.path.splitext(os.path.basename(step))[0]
    if not out_arg:
        return os.path.abspath(os.path.join(os.path.dirname(step), stem + ext))
    if os.path.isdir(out_arg) or out_arg.endswith(("\\", "/")):
        os.makedirs(out_arg, exist_ok=True)
        return os.path.abspath(os.path.join(out_arg, stem + ext))
    os.makedirs(os.path.dirname(os.path.abspath(out_arg)), exist_ok=True)
    return os.path.abspath(out_arg)


def print_freecad_stats(s):
    print("FreeCAD %s: %s objects, %s shapes (one per placed part), roots: %s" % (
        s.get("freecad", "?"), num(s.get("objects", 0)), num(s.get("part_features", 0)),
        ", ".join(s.get("roots", []))[:200]))
    box = s.get("bbox_mm")
    if box:
        size = [box[i + 3] - box[i] for i in range(3)]
        print("CAD extent: %.1f x %.1f x %.1f mm (X x Y x Z, CAD axes)" % tuple(size))


def suggest_linear(stats, linear):
    box = stats.get("bbox_mm")
    if not box:
        return
    diag = sum((box[i + 3] - box[i]) ** 2 for i in range(3)) ** 0.5
    rec = diag / 6000.0  # ~0.3 mm for a 2 m machine
    if rec > 0 and not rec / 3 <= linear <= rec * 3:
        print("NOTE: --linear %.3g mm is %s for a model with a %.0f mm diagonal; about %.2g mm would fit better."
              % (linear, "coarse" if linear > rec else "very fine", diag, rec))


def tree(args):
    if not os.path.isfile(args.step):
        sys.exit("No such file: %s" % args.step)
    out = resolve_out(args.step, args.out, ".tree.txt")
    stats = run_freecad(args.freecad, env_for(args.step, "tree", tree=out))
    print_freecad_stats(stats)
    print("Name tree: %s (import %.0fs)" % (out, stats.get("t_import", 0)))


def convert(args):
    step = args.step
    if not os.path.isfile(step):
        sys.exit("No such file: %s" % step)
    out = resolve_out(step, args.out, ".glb")
    if os.path.exists(out) and not args.overwrite:
        sys.exit("%s already exists. Choose another --out, or pass --overwrite if replacing it is intended." % out)
    tree_path = None if args.no_tree else os.path.splitext(out)[0] + ".tree.txt"
    engine = args.engine
    if engine == "auto":
        coloured = step_has_colour(step)
        engine = "mayo" if coloured and find_mayo(args.mayo) else "freecad"
        if coloured and engine == "freecad":
            print("WARNING: the STEP has colours but mayo-conv is not installed, so they will be lost "
                  "(FreeCAD headless drops colours). Mayo: %s" % install_hint("mayo"))
        print("engine: %s (%s)" % (engine, "STEP has colours" if coloured else "no colours in the STEP"))

    cad = None  # the FreeCAD job's face counts; Mayo does not report them
    if engine == "mayo":
        run_mayo(args.mayo, step, out, args.mayo_quality)
        fix_mayo_materials(out)
        density = "Mayo quality " + args.mayo_quality
        skipped = 0
        if tree_path:
            write_glb_tree(out, tree_path)
    else:
        stats = run_freecad(args.freecad, env_for(step, "convert", out=out, tree=tree_path,
                                                  linear_mm=args.linear, angular_rad=args.angular))
        print_freecad_stats(stats)
        print("Timing: import %.0fs, mesh %.0fs, export %.0fs, total %.0fs" % (
            stats.get("t_import", 0), stats.get("t_mesh", 0), stats.get("t_export", 0), stats.get("t_total", 0)))
        suggest_linear(stats, args.linear)
        density = "linear %g mm, angular %g rad (FreeCAD)" % (args.linear, args.angular)
        remeshed = stats.get("remeshed", [])
        if remeshed:
            density += "; %d part(s) re-meshed, see above" % len(remeshed)
            print("re-meshed %d part(s) with other settings, recovering %d face(s) that got no triangles:"
                  % (len(remeshed), sum(r["recovered"] for r in remeshed)))
            for r in remeshed[:12]:
                print("  %s: %g mm / %g rad, recovered %d" % (r["part"], r["linear_mm"], r["angular_rad"], r["recovered"]))
            if len(remeshed) > 12:
                print("  ... %d more parts" % (len(remeshed) - 12))
        cad = stats
        skipped = stats["skipped_nodes"]
        if not os.path.exists(out):
            sys.exit("No glb was written.")
    if tree_path:
        print("Name tree: %s" % tree_path)
    if args.up:
        orient_glb(out, args.up)
    print()
    inspect_glb(out, args.expect, args.locate, skipped=skipped, density=density, cad=cad)


# ------------------------------------------------------------------- inspect

def node_matrix(n):
    if "matrix" in n:
        m = n["matrix"]
        return [[m[c * 4 + r] for c in range(4)] for r in range(4)]
    tx, ty, tz = n.get("translation", [0, 0, 0])
    x, y, z, w = n.get("rotation", [0, 0, 0, 1])
    sx, sy, sz = n.get("scale", [1, 1, 1])
    r = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    return [[r[0][0] * sx, r[0][1] * sy, r[0][2] * sz, tx],
            [r[1][0] * sx, r[1][1] * sy, r[1][2] * sz, ty],
            [r[2][0] * sx, r[2][1] * sy, r[2][2] * sz, tz],
            [0.0, 0.0, 0.0, 1.0]]


def mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def merge(box, other):
    if other is None:
        return box
    if box is None:
        return list(other)
    return [min(box[i], other[i]) for i in range(3)] + [max(box[i + 3], other[i + 3]) for i in range(3)]


def transform_box(m, lo, hi):
    out = None
    for p in [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]:
        q = [m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2] + m[i][3] for i in range(3)]
        out = merge(out, q + q)
    return out


def analyse(g):
    acc = g.get("accessors", [])
    meshes = g.get("meshes", [])
    nodes = g.get("nodes", [])
    mesh_tris, mesh_box = [], []
    prims = 0
    vert_acc = set()
    for m in meshes:
        tris, box = 0, None
        for p in m.get("primitives", []):
            prims += 1
            pos = p.get("attributes", {}).get("POSITION")
            if p.get("mode", 4) == 4:
                if "indices" in p:
                    tris += acc[p["indices"]]["count"] // 3
                elif pos is not None:
                    tris += acc[pos]["count"] // 3
            if pos is not None:
                vert_acc.add(pos)
                a = acc[pos]
                if "min" in a and "max" in a:
                    box = merge(box, list(a["min"][:3]) + list(a["max"][:3]))
        mesh_tris.append(tris)
        mesh_box.append(box)

    parent = {}
    for i, n in enumerate(nodes):
        for c in n.get("children", []):
            parent[c] = i
    roots = scene_roots(g)
    ident = [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]
    world_box = {}
    scene_tris = 0
    order = []
    stack = [(r, ident) for r in roots]
    while stack:
        i, pm = stack.pop()
        order.append(i)
        n = nodes[i]
        m = mat_mul(pm, node_matrix(n))
        if "mesh" in n:
            scene_tris += mesh_tris[n["mesh"]]
            b = mesh_box[n["mesh"]]
            if b:
                world_box[i] = transform_box(m, b[:3], b[3:])
        for c in n.get("children", []):
            stack.append((c, m))
    for i in reversed(order):  # children before parents: roll boxes up the tree
        if i in parent and i in world_box:
            world_box[parent[i]] = merge(world_box.get(parent[i]), world_box[i])
    total = None
    for r in roots:
        total = merge(total, world_box.get(r))
    return {
        "nodes": len(nodes),
        "named": sum(1 for n in nodes if n.get("name")),
        "meshes": len(meshes),
        "primitives": prims,
        "materials": len(g.get("materials", [])),
        "textures": len(g.get("textures", [])),
        "triangles": sum(mesh_tris),
        "scene_triangles": scene_tris,
        "vertices": sum(acc[i]["count"] for i in vert_acc),
        "bbox": total,
        "world_box": world_box,
        "roots": roots,
        "extensions": g.get("extensionsUsed", []),
    }


def face_check(cad, primitives):
    """Print how many CAD faces reached the glb; return a problem text or None.
    The glb has one primitive per CAD face that got triangles, so the two counts must match."""
    total = cad.get("faces") or 0
    if not total:
        return None
    missing = total - primitives
    if missing <= 0:
        print("  faces       : all %s CAD faces have triangles in the glb" % num(total))
        return None
    parts = cad.get("unmeshed", [])
    listed = [f for p in parts for f in p["faces"]]
    print("  faces       : %s of %s CAD faces have no triangles, so they are missing from the glb"
          % (num(missing), num(total)))
    for p in sorted(parts, key=lambda p: -max(f["area_mm2"] for f in p["faces"]))[:12]:
        faces = sorted(p["faces"], key=lambda f: -f["area_mm2"])
        print("    %s: %d (%s%s)" % (p["part"], len(faces),
              ", ".join("%s %.3g mm2" % (f["type"], f["area_mm2"]) for f in faces[:4]),
              ", ..." if len(faces) > 4 else ""))
    if len(parts) > 12:
        print("    ... %d more parts" % (len(parts) - 12))
    real = [f for f in listed if f["area_mm2"] >= MIN_FACE_MM2]
    if missing > len(listed):
        print("    %d of them were not reported by the FreeCAD job" % (missing - len(listed)))
    elif not real:
        print("    all of them have zero area (degenerate CAD faces): nothing visible is missing")
        return None
    largest = max([f["area_mm2"] for f in real] or [0])
    return "%d CAD faces are missing from the glb%s - FreeCAD could not mesh them (see 'faces' above)" % (
        missing, ", the largest %.3g mm2" % largest if real else "")


def inspect_glb(path, expect=None, locate=None, skipped=0, density=None, tree_depth=None, cad=None):
    g, json_bytes = read_gltf(path)
    a = analyse(g)
    size = os.path.getsize(path)
    nodes = g.get("nodes", [])
    print("glb: %s" % path)
    print("  size        : %s (JSON part %s)" % (mb(size), mb(json_bytes)))
    print("  nodes       : %s (named %s), roots %d" % (num(a["nodes"]), num(a["named"]), len(a["roots"])))
    print("  meshes      : %s, primitives %s (one per CAD face of each exported part)" % (
        num(a["meshes"]), num(a["primitives"])))
    print("  materials   : %s, textures %s" % (num(a["materials"]), num(a["textures"])))
    inst = "" if a["scene_triangles"] == a["triangles"] else " (%s drawn, counting reused meshes)" % num(a["scene_triangles"])
    print("  triangles   : %s%s, vertices %s" % (num(a["triangles"]), inst, num(a["vertices"])))
    if density:
        print("  density     : %s" % density)
    if a["extensions"]:
        print("  extensions  : %s" % ", ".join(a["extensions"]))
    up_fixed = g.get("asset", {}).get("extras", {}).get("step2glb_up_fixed")
    if up_fixed:
        print("  oriented    : yes (up was %s, now +Y)" % up_fixed)
    box = a["bbox"]
    if box:
        ext = [box[i + 3] - box[i] for i in range(3)]
        print("  extent      : X %.3f  Y %.3f  Z %.3f m  (glTF axes; min %s)" % (
            ext[0], ext[1], ext[2], ", ".join("%.3f" % v for v in box[:3])))

    face_problem = face_check(cad, a["primitives"]) if cad else None
    problems = [face_problem] if face_problem else []
    if skipped:
        problems.append("%d parts skipped by the glTF writer (not triangulated)" % skipped)
    if a["meshes"] == 0 or a["triangles"] == 0:
        problems.append("no geometry in the glb")
    if a["nodes"] and a["named"] < 0.9 * a["nodes"]:
        problems.append("only %d of %d nodes have names" % (a["named"], a["nodes"]))
    if box:
        biggest = max(box[i + 3] - box[i] for i in range(3))
        if biggest > 500 or biggest < 0.005:
            problems.append("overall size %.4g m looks wrong - check the STEP units" % biggest)
    metal = [m.get("name", "?") for m in g.get("materials", [])
             if "metallicFactor" not in m.get("pbrMetallicRoughness", {"metallicFactor": 0})]
    if metal:
        problems.append("%d material(s) have no metallicFactor, so viewers show them fully metallic" % len(metal))

    def matches(pattern):
        p = pattern.lower()
        return [i for i, n in enumerate(nodes) if p in n.get("name", "").lower()]

    for pattern in [p.strip() for p in (expect or "").split(",") if p.strip()]:
        hits = matches(pattern)
        print("  expect %-20s -> %d node(s) containing it%s" % (pattern, len(hits), "" if hits else "  MISSING"))
        if not hits:
            problems.append("expected name '%s' not found" % pattern)
    for pattern in [p.strip() for p in (locate or "").split(",") if p.strip()]:
        hits = matches(pattern)
        print("  locate %s: %d match(es)" % (pattern, len(hits)))
        for i in hits[:5]:
            b = a["world_box"].get(i)
            if b:
                c = [(b[k] + b[k + 3]) / 2 for k in range(3)]
                s = [b[k + 3] - b[k] for k in range(3)]
                print("    %-40s centre (%.3f, %.3f, %.3f)  size (%.3f, %.3f, %.3f) m" % (
                    nodes[i].get("name", "#%d" % i)[:40], c[0], c[1], c[2], s[0], s[1], s[2]))
    if tree_depth is not None:
        lines = glb_tree_lines(g, tree_depth)
        print("  tree (depth %d, %d lines):" % (tree_depth, len(lines)))
        for line in lines[:300]:
            print("    " + line)
        if len(lines) > 300:
            print("    ... %d more lines (lower --tree)" % (len(lines) - 300))
    print("HEALTH: %s" % ("OK" if not problems else "PROBLEMS"))
    for p in problems:
        print("  - " + p)


def inspect(args):
    inspect_glb(args.glb, args.expect, args.locate, tree_depth=args.tree)


# -------------------------------------------------------------------- orient

H = 0.5 ** 0.5
UP_FIX = {  # quaternion (x, y, z, w) that turns the axis currently pointing up into +Y
    "+y": None,
    "-y": (0.0, 0.0, 1.0, 0.0),  # 180 deg about Z (front stays front)
    "+z": (-H, 0.0, 0.0, H),     # -90 deg about X
    "-z": (H, 0.0, 0.0, H),      # +90 deg about X
    "+x": (0.0, 0.0, H, H),      # +90 deg about Z
    "-x": (0.0, 0.0, -H, H),     # -90 deg about Z
}


def quat_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz]


def orient_glb(path, up, out=None, force=False):
    """Rotate the scene roots so that the axis that currently points up becomes +Y."""
    up = up.lower() if up[0] in "+-" else "+" + up.lower()
    if up not in UP_FIX:
        sys.exit("--up must be one of %s" % ", ".join(UP_FIX))
    q = UP_FIX[up]
    if q is None:
        print("orient: +Y is already up, nothing to do")
        return
    rq = node_matrix({"rotation": q})
    count = []

    def mutate(g):
        extras = g.setdefault("asset", {}).setdefault("extras", {})
        if extras.get("step2glb_up_fixed") and not force:
            sys.exit("%s was already re-oriented (up was %s). Not rotating it twice."
                     % (path, extras["step2glb_up_fixed"]))
        nodes = g.get("nodes", [])
        for r in scene_roots(g):
            n = nodes[r]
            if "matrix" in n:
                m = mat_mul(rq, node_matrix(n))
                n["matrix"] = [m[row][col] for col in range(4) for row in range(4)]
            else:
                t = n.get("translation", [0.0, 0.0, 0.0])
                n["translation"] = [sum(rq[i][k] * t[k] for k in range(3)) for i in range(3)]
                n["rotation"] = quat_mul(q, n.get("rotation", [0.0, 0.0, 0.0, 1.0]))
            count.append(r)
        extras["step2glb_up_fixed"] = up
        return True

    rewrite_glb_json(path, mutate, out)
    print("orient: rotated %d root node(s) so that %s is now +Y -> %s" % (len(count), up, os.path.abspath(out or path)))


def orient(args):
    orient_glb(args.glb, args.up, args.out, args.force)
    inspect_glb(args.out or args.glb, args.expect, args.locate)


# ------------------------------------------------------------------- compare

TREE_LINE = re.compile(r"^( *)(\S.*?)  (<[^>]*>|\[[^\]]*\])(.*)$")
FACES = re.compile(r"faces=(\d+)")
AUTO_NAME = re.compile(r"^(SOLID|SHELL|COMPOUND|COMPSOLID|FACE|BODY|PART)[-_]?\d+$", re.I)
TRAILING_NUMBER = re.compile(r"^(.*?)[-_.]?\d+$")


def base_name(name):
    m = TRAILING_NUMBER.match(name)
    return m.group(1) if m and m.group(1) else name


def load_tree(path):
    """Nodes of a .tree.txt dump or a glb: dicts with name, kind, faces, section, parent."""
    if path.lower().endswith((".glb", ".gltf")):
        lines = glb_tree_lines(read_gltf(path)[0])
    else:
        with open(path, encoding="utf-8") as f:
            lines = [line.rstrip("\n") for line in f]
    entries, stack = [], []
    for line in lines:
        m = TREE_LINE.match(line)
        if not m:
            continue
        depth = len(m.group(1)) // 2
        name, tag, tail = m.group(2), m.group(3), m.group(4)
        del stack[depth:]
        stack.append(name)
        if tag.startswith("["):
            kind = "instance"
        elif "Part::Feature" in tag or tag.startswith("<mesh"):
            kind = "part"
        else:
            kind = "group"
        f = FACES.search(tag + tail)
        entries.append({
            "name": name, "kind": kind, "faces": int(f.group(1)) if f else -1, "depth": depth,
            "section": stack[1] if len(stack) > 1 else "(root)",
            "parent": stack[-2] if len(stack) > 1 else "",
        })
    return entries


def describe(e):
    faces = "" if e[3] < 0 else ", %d faces" % e[3]
    where = e[0] if e[1] in ("", e[0]) else "%s > %s" % (e[0], e[1])
    return "%s (%s%s)" % (where, e[2], faces)


def compare(args):
    old, new = load_tree(args.old), load_tree(args.new)
    print("old: %s nodes  %s" % (num(len(old)), args.old))
    print("new: %s nodes  %s" % (num(len(new)), args.new))

    top_old = collections.Counter(e["name"] for e in old if e["depth"] <= 1)
    top_new = collections.Counter(e["name"] for e in new if e["depth"] <= 1)
    print("\nTop level: +%d added, -%d removed" % (sum((top_new - top_old).values()), sum((top_old - top_new).values())))
    for sign, diff in (("+", top_new - top_old), ("-", top_old - top_new)):
        for name in sorted(diff):
            print("  %s %s" % (sign, name))

    # Per assembly, with trailing counters stripped: renumbering alone does not count as a change.
    def signatures(entries):
        sig = collections.defaultdict(list)
        for e in entries:
            sig[(e["section"], base_name(e["name"]), e["kind"], e["faces"])].append(e["name"])
        return sig

    s_old, s_new = signatures(old), signatures(new)
    by_section = collections.defaultdict(list)
    for key in set(s_old) | set(s_new):
        n_old, n_new = len(s_old.get(key, [])), len(s_new.get(key, []))
        if n_old != n_new:
            names = s_new.get(key) if n_new > n_old else s_old.get(key)
            by_section[key[0]].append(("+" if n_new > n_old else "-", abs(n_new - n_old), key, names))
    sections = sorted({e["section"] for e in old} | {e["section"] for e in new})
    print("\nChanges per assembly (trailing numbers ignored, so pure renumbering is not listed): %d of %d assemblies"
          % (len(by_section), len(sections)))
    for section in sorted(by_section):
        print("  %s" % section)
        rows = sorted(by_section[section], key=lambda r: (r[0], r[2][1]))
        for sign, n, key, names in rows[:25]:
            faces = "" if key[3] < 0 else ", %d faces" % key[3]
            count = "" if n == 1 else " x%d" % n
            print("    %s %s%s  (%s%s)  names in %s: %s" % (sign, key[1], count, key[2], faces,
                  "new" if sign == "+" else "old", ", ".join(sorted(set(names))[:4])))
        if len(rows) > 25:
            print("    ... %d more" % (len(rows) - 25))

    # Exact names that now stand for something else (another place, type or shape).
    where_old = collections.defaultdict(list)
    where_new = collections.defaultdict(list)
    for e in old:
        where_old[e["name"]].append((e["section"], e["parent"], e["kind"], e["faces"]))
    for e in new:
        where_new[e["name"]].append((e["section"], e["parent"], e["kind"], e["faces"]))
    moved = []
    for name in sorted(set(where_old) & set(where_new)):
        a, b = sorted(where_old[name]), sorted(where_new[name])
        if a != b:
            moved.append((name, a, b))
    cad_moved = [m for m in moved if not AUTO_NAME.match(m[0])]
    auto_moved = [m for m in moved if AUTO_NAME.match(m[0])]
    print("\nSame name, different part or place: %d CAD names, %d auto-generated names" % (len(cad_moved), len(auto_moved)))
    if moved:
        print("  (anything that finds parts by these names - scripts, scene references - must be re-checked)")
    for name, a, b in cad_moved[:40]:
        more = "" if len(a) == 1 and len(b) == 1 else "  [%d -> %d nodes]" % (len(a), len(b))
        print("  %s: %s  ->  %s%s" % (name, describe(a[0]), describe(b[0]), more))
    if len(cad_moved) > 40:
        print("  ... %d more" % (len(cad_moved) - 40))
    if auto_moved:
        print("  auto-generated, renumbered: %s ..." % ", ".join(m[0] for m in auto_moved[:6]))

    bases = collections.Counter(base_name(e["name"]) for e in new if not AUTO_NAME.match(e["name"]))
    auto = sum(1 for e in new if AUTO_NAME.match(e["name"]))
    repeats = sum(1 for e in new if not AUTO_NAME.match(e["name"])
                  and base_name(e["name"]) != e["name"] and bases[base_name(e["name"])] > 1)
    print("\nNames to avoid in scripts (new version, %d nodes): %d auto-generated (SOLID/SHELL/COMPOUND + number)"
          " - pure counters that shift between revisions; %d numbered repeats (X, X001, X_053 ...) - these"
          " shift too when parts are added or removed, as listed above. Prefer assembly and part names." % (
              len(new), auto, repeats))


# ---------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="STEP -> glb with headless FreeCAD or Mayo, plus checks.")
    ap.add_argument("--freecad", help="path to FreeCADCmd(.exe)")
    ap.add_argument("--mayo", help="path to mayo-conv(.exe)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor", help="show what is installed and how to install what is missing")
    p = sub.add_parser("check", help="read the STEP header: schema, colours, units, structure")
    p.add_argument("path")
    p = sub.add_parser("tree", help="import only and write the part-name tree (FreeCAD)")
    p.add_argument("step")
    p.add_argument("--out", help="tree file or folder (default: next to the STEP)")
    p = sub.add_parser("convert", help="STEP -> glb, then inspect")
    p.add_argument("step")
    p.add_argument("--out", help="glb file or folder (default: next to the STEP); the .tree.txt goes beside it")
    p.add_argument("--linear", type=float, default=DEFAULT_LINEAR_MM, help="FreeCAD: max chord error, mm")
    p.add_argument("--angular", type=float, default=DEFAULT_ANGULAR_RAD, help="FreeCAD: max facet angle, rad")
    p.add_argument("--engine", choices=("auto", "freecad", "mayo"), default="auto",
                   help="auto = Mayo when the STEP has colours, otherwise FreeCAD")
    p.add_argument("--mayo-quality", choices=MAYO_QUALITY, default="Precise",
                   help="Mayo mesh preset (--linear/--angular apply to FreeCAD only)")
    p.add_argument("--up", help="axis that points up in the converted glb; rotate it to +Y (see orient)")
    p.add_argument("--no-tree", action="store_true")
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--expect", help="comma-separated name fragments that must exist")
    p.add_argument("--locate", help="comma-separated name fragments to print positions for")
    p = sub.add_parser("inspect", help="health-check a glb")
    p.add_argument("glb")
    p.add_argument("--expect")
    p.add_argument("--locate")
    p.add_argument("--tree", type=int, metavar="DEPTH", help="print the node tree down to this depth")
    p = sub.add_parser("orient", help="stand a lying glb up: rotate so that --up becomes +Y")
    p.add_argument("glb")
    p.add_argument("--up", required=True, help="axis that currently points up: +y -y +z -z +x -x")
    p.add_argument("--out", help="write here instead of replacing the file")
    p.add_argument("--force", action="store_true", help="rotate even if already re-oriented once")
    p.add_argument("--expect")
    p.add_argument("--locate")
    p = sub.add_parser("compare", help="compare part names of two versions")
    p.add_argument("old")
    p.add_argument("new")
    argv = sys.argv[1:]
    for i in range(len(argv) - 1):  # let "--up -z" through (argparse would read -z as an option)
        if argv[i] == "--up" and argv[i + 1].lower() in ("-x", "-y", "-z"):
            argv[i:i + 2] = ["--up=" + argv[i + 1], ""]
    args = ap.parse_args([a for a in argv if a != ""])
    if args.cmd in ("tree", "convert") and not args.step.lower().endswith(STEP_EXT):
        print("warning: %s does not end in .stp/.step" % args.step)
    {"doctor": lambda: doctor(args),
     "check": lambda: check(args.path), "tree": lambda: tree(args), "convert": lambda: convert(args),
     "inspect": lambda: inspect(args), "orient": lambda: orient(args),
     "compare": lambda: compare(args)}[args.cmd]()


if __name__ == "__main__":
    main()
