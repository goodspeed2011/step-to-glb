"""Tests for the parts of step2glb.py that need no FreeCAD. Standard library only.

    python3 -m unittest discover -s tests -v
"""
import json
import os
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "step-to-glb", "scripts", "step2glb.py")

STEP = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('test'),'2;1');
FILE_NAME('part','2026-01-01T00:00:00',('me'),('org'),'pre','Some CAD 1.0',' ');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));
ENDSEC;
DATA;
#1 = PRODUCT('a','a','',(#2));
#3 = ( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.) );
ENDSEC;
END-ISO-10303-21;
"""


def run(*args, env=None):
    """Run the driver; returns (exit code, stdout + stderr)."""
    full_env = dict(os.environ)
    full_env.pop("FREECADCMD", None)
    full_env.pop("MAYOCONV", None)
    full_env.update(env or {})
    p = subprocess.run([sys.executable, SCRIPT] + list(args), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, env=full_env, timeout=180)
    return p.returncode, p.stdout.decode("utf-8", "replace")


def fake_program(folder, name, lines_out, exit_code):
    """A stand-in for FreeCADCmd that prints some lines and exits with a code."""
    if os.name == "nt":
        path = os.path.join(folder, name + ".cmd")
        body = "@echo off\r\n" + "".join("echo %s\r\n" % line for line in lines_out) + "exit /b %d\r\n" % exit_code
    else:
        path = os.path.join(folder, name)
        body = "#!/bin/sh\n" + "".join("echo '%s'\n" % line for line in lines_out) + "exit %d\n" % exit_code
    with open(path, "w", newline="") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


def fake_freecad_job(folder, stats):
    """A stand-in for FreeCADCmd that 'converts' by copying the glb in $FAKE_GLB to $S2G_OUT and
    writing `stats` where the driver expects the job's JSON summary."""
    stats_src = os.path.join(folder, "fake_stats.json")
    with open(stats_src, "w") as f:
        json.dump(stats, f)
    if os.name == "nt":
        path = os.path.join(folder, "freecadcmd.cmd")
        body = ('@echo off\r\ncopy /y "%FAKE_GLB%" "%S2G_OUT%" >nul\r\n'
                'copy /y "{0}" "%S2G_STATS%" >nul\r\nexit /b 0\r\n').format(stats_src)
    else:
        path = os.path.join(folder, "freecadcmd")
        body = '#!/bin/sh\ncp "$FAKE_GLB" "$S2G_OUT"\ncp "{0}" "$S2G_STATS"\n'.format(stats_src)
    with open(path, "w", newline="") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


def job_stats(faces, unmeshed=(), remeshed=()):
    return {"mode": "convert", "freecad": "1.1.4", "linear_mm": 0.3, "angular_rad": 0.3, "t_import": 0.1,
            "objects": 2, "roots": ["root"], "part_features": 1, "bbox_mm": [0, 0, 0, 1000, 2000, 0],
            "meshed": 1, "faces": faces, "t_mesh": 0.1, "t_export": 0.1,
            "unmeshed": list(unmeshed), "remeshed": list(remeshed)}


def write_glb(path, gltf, binary=b""):
    js = json.dumps(gltf).encode("utf-8")
    js += b" " * (-len(js) % 4)
    binary += b"\x00" * (-len(binary) % 4)
    body = struct.pack("<I4s", len(js), b"JSON") + js
    if binary:
        body += struct.pack("<I4s", len(binary), b"BIN\x00") + binary
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body)


def triangle_glb(path):
    """One named node with one triangle: 1 m along X, 2 m along Y, flat in Z."""
    pos = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 2, 0)
    idx = struct.pack("<3H", 0, 1, 2)
    write_glb(path, {
        "asset": {"version": "2.0"},
        "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "root", "children": [1]}, {"name": "plate", "mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 2, 0]},
            {"bufferView": 1, "componentType": 5123, "count": 3, "type": "SCALAR"}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 36},
                        {"buffer": 0, "byteOffset": 36, "byteLength": 6}],
        "buffers": [{"byteLength": 42}],
    }, pos + idx)


class CheckTests(unittest.TestCase):
    def test_reads_schema_colour_and_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            step = os.path.join(tmp, "part.stp")
            with open(step, "w") as f:
                f.write(STEP)
            code, out = run("check", step)
        self.assertEqual(code, 0, out)
        self.assertIn("AP214", out)
        self.assertIn("MILLI METRE", out)
        self.assertIn("products 1", out)

    def test_zip_listing_skips_macos_resource_forks(self):
        # Zips made with Finder carry __MACOSX/._name.step entries: metadata, not STEP files.
        with tempfile.TemporaryDirectory() as tmp:
            archive = os.path.join(tmp, "delivery.zip")
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("machine.step", STEP)
                z.writestr("__MACOSX/._machine.step", b"\x00\x05\x16\x07")
            code, out = run("check", archive)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("<- STEP"), 1, out)
        self.assertNotIn("__MACOSX", out)
        self.assertIn("(1 files)", out)

    def test_folder_listing_skips_macos_resource_forks(self):
        # After unzipping such an archive the folder holds one real STEP, so it is checked directly.
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "__MACOSX"))
            for name, data in (("machine.step", STEP.encode()), ("._other.stp", b"\x00\x05\x16\x07"),
                               (os.path.join("__MACOSX", "._machine.step"), b"\x00\x05\x16\x07")):
                with open(os.path.join(tmp, name), "wb") as f:
                    f.write(data)
            code, out = run("check", tmp)
        self.assertEqual(code, 0, out)
        self.assertIn("STEP files: 1", out)
        self.assertNotIn("__MACOSX", out)
        self.assertNotIn("._other", out)
        self.assertIn("AP214", out)  # the single real STEP was checked


class DoctorTests(unittest.TestCase):
    def test_ready_when_freecad_reports_a_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            fc = fake_program(tmp, "freecadcmd", ["FreeCAD 1.1.4 Revision: 1 (Git)"], 0)
            code, out = run("--freecad", fc, "doctor")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip().splitlines()[-1], "READY")
        self.assertIn("FreeCAD 1.1.4", out)

    def test_not_ready_when_freecad_cannot_run(self):
        # Found on disk but it dies on start (blocked by the OS, broken install, wrong file).
        with tempfile.TemporaryDirectory() as tmp:
            fc = fake_program(tmp, "freecadcmd", ["killed"], 137 if os.name != "nt" else 1)
            code, out = run("--freecad", fc, "doctor")
        self.assertEqual(code, 4, out)
        self.assertIn("NOT READY", out)
        self.assertNotIn("\nREADY", out)
        self.assertIn(fc, out)

    def test_convert_failure_shows_what_freecad_printed(self):
        with tempfile.TemporaryDirectory() as tmp:
            fc = fake_program(tmp, "freecadcmd", ["dyld: something specific went wrong"], 1)
            step = os.path.join(tmp, "part.stp")
            with open(step, "w") as f:
                f.write(STEP)
            code, out = run("--freecad", fc, "convert", step, "--out", os.path.join(tmp, "out.glb"))
        self.assertNotEqual(code, 0, out)
        self.assertIn("something specific went wrong", out)


class GlbTests(unittest.TestCase):
    def test_inspect_reports_counts_and_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            glb = os.path.join(tmp, "m.glb")
            triangle_glb(glb)
            code, out = run("inspect", glb, "--expect", "plate,missing-part")
        self.assertEqual(code, 0, out)
        self.assertIn("nodes       : 2 (named 2)", out)
        self.assertIn("triangles   : 1", out)
        self.assertIn("X 1.000  Y 2.000  Z 0.000", out)
        self.assertIn("MISSING", out)
        self.assertIn("HEALTH: PROBLEMS", out)

    def test_orient_turns_minus_z_up_and_refuses_a_second_turn(self):
        with tempfile.TemporaryDirectory() as tmp:
            glb = os.path.join(tmp, "m.glb")
            triangle_glb(glb)
            code, out = run("orient", glb, "--up", "-z")
            self.assertEqual(code, 0, out)
            self.assertIn("X 1.000  Y 0.000  Z 2.000", out)  # old Y now lies along Z
            self.assertIn("oriented    : yes", out)
            code, out = run("orient", glb, "--up", "-z")
            self.assertNotEqual(code, 0, out)
            self.assertIn("already re-oriented", out)

    def test_compare_ignores_renumbering(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = os.path.join(tmp, "old.tree.txt"), os.path.join(tmp, "new.tree.txt")
            with open(old, "w") as f:
                f.write("top  <App::Part>\n  arm  <App::Part>\n    screw  <Part::Feature>  solids=1 faces=5\n"
                        "    screw001  <Part::Feature>  solids=1 faces=5\n")
            with open(new, "w") as f:
                f.write("top  <App::Part>\n  arm  <App::Part>\n    screw001  <Part::Feature>  solids=1 faces=5\n"
                        "    screw002  <Part::Feature>  solids=1 faces=5\n    cover  <Part::Feature>  solids=1 faces=9\n")
            code, out = run("compare", old, new)
        self.assertEqual(code, 0, out)
        self.assertIn("+ cover", out)
        self.assertNotIn("- screw", out)


class FaceCheckTests(unittest.TestCase):
    """convert compares the CAD faces FreeCAD meshed with the sub-meshes that reached the glb.
    The fixture glb has one part ('plate') with one sub-mesh."""

    def convert(self, stats):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src.glb")
            triangle_glb(src)
            step = os.path.join(tmp, "part.stp")
            with open(step, "w") as f:
                f.write(STEP.replace("AUTOMOTIVE_DESIGN", "CONFIG_CONTROL_DESIGN"))  # no colours: FreeCAD engine
            fc = fake_freecad_job(tmp, stats)
            return run("--freecad", fc, "convert", step, "--out", os.path.join(tmp, "out.glb"), "--no-tree",
                       env={"FAKE_GLB": src})

    def test_all_faces_present(self):
        code, out = self.convert(job_stats(faces=1))
        self.assertEqual(code, 0, out)
        self.assertIn("faces       : all 1 CAD faces have triangles in the glb", out)
        self.assertIn("HEALTH: OK", out)

    def test_missing_faces_are_a_problem_and_are_listed(self):
        stats = job_stats(faces=3, unmeshed=[{"part": "motor", "faces": [
            {"area_mm2": 34.1, "type": "Cone"}, {"area_mm2": 0.4, "type": "Plane"}]}])
        code, out = self.convert(stats)
        self.assertEqual(code, 0, out)
        self.assertIn("faces       : 2 of 3 CAD faces have no triangles, so they are missing from the glb", out)
        self.assertIn("motor: 2 (Cone 34.1 mm2, Plane 0.4 mm2)", out)
        self.assertIn("HEALTH: PROBLEMS", out)
        self.assertIn("2 CAD faces are missing from the glb, the largest 34.1 mm2", out)

    def test_only_zero_area_faces_missing_is_not_a_problem(self):
        stats = job_stats(faces=2, unmeshed=[{"part": "toolhead", "faces": [{"area_mm2": 0.0, "type": "Plane"}]}])
        code, out = self.convert(stats)
        self.assertEqual(code, 0, out)
        self.assertIn("1 of 2 CAD faces have no triangles", out)
        self.assertIn("all of them have zero area", out)
        self.assertIn("HEALTH: OK", out)

    def test_missing_faces_the_job_did_not_list_are_a_problem(self):
        code, out = self.convert(job_stats(faces=2))
        self.assertIn("1 of 2 CAD faces have no triangles", out)
        self.assertIn("HEALTH: PROBLEMS", out)

    def test_remeshed_parts_are_reported(self):
        stats = job_stats(faces=1, remeshed=[{"part": "plate", "linear_mm": 0.3, "angular_rad": 0.5, "recovered": 3}])
        code, out = self.convert(stats)
        self.assertEqual(code, 0, out)
        self.assertIn("re-meshed 1 part(s) with other settings, recovering 3 face(s)", out)
        self.assertIn("plate: 0.3 mm / 0.5 rad, recovered 3", out)


if __name__ == "__main__":
    unittest.main()
