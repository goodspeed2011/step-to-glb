# -*- coding: utf-8 -*-
"""FreeCAD-side worker for step2glb.py. Runs inside FreeCADCmd (headless).

FreeCADCmd tries to open every command-line argument as a document, so the
parameters arrive through environment variables (step2glb.py sets them):

    S2G_STEP         input STEP file (required)
    S2G_MODE         "convert" (default) or "tree" (import + name tree only)
    S2G_OUT          output .glb path (convert mode)
    S2G_TREE         optional: write the part-name tree here (UTF-8 text)
    S2G_STATS        optional: write a JSON summary here
    S2G_LINEAR_MM    max distance between mesh and true surface, mm (default 0.3)
    S2G_ANGULAR_RAD  max angle between neighbouring facets, radians (default 0.3)

FreeCAD itself still updates its own cache (%TEMP%/FreeCAD) and user.cfg on
every run; the one preference changed here is put back at the end.
"""
import json
import os
import time
import traceback

import FreeCAD as App
import Import

STEP_PREFS = "User parameter:BaseApp/Preferences/Mod/Import/hSTEP"
COMPOUND_MODE = "ReadShapeCompoundMode"


def env(name, default=""):
    value = os.environ.get(name, "")
    return value if value else default


def log(msg):
    print("[s2g] " + msg)


def children(obj):
    if hasattr(obj, "Group"):
        return list(obj.Group)
    if hasattr(obj, "Links"):
        return list(obj.Links)
    linked = getattr(obj, "LinkedObject", None)
    return [linked] if linked is not None and linked is not obj else []


def write_tree(step, doc, roots, path):
    seen = set()
    lines = []

    def walk(obj, depth):
        pad = "  " * depth
        if obj.Name in seen:  # shared part used by several links
            lines.append("%s%s  [instance of a part listed above]" % (pad, obj.Label))
            return
        seen.add(obj.Name)
        info = ""
        if obj.isDerivedFrom("Part::Feature"):
            try:
                shape = obj.Shape
                info = "  solids=%d faces=%d" % (len(shape.Solids), len(shape.Faces))
            except Exception:
                pass
        lines.append("%s%s  <%s>%s" % (pad, obj.Label, obj.TypeId, info))
        for child in children(obj):
            walk(child, depth + 1)

    for root in roots:
        walk(root, 0)
    with open(path, "w", encoding="utf-8") as f:
        f.write("STEP: %s\nTotal objects: %d\nRoot nodes: %d\n\n" % (step, len(doc.Objects), len(roots)))
        f.write("\n".join(lines) + "\n")


def overall_bbox_mm(roots):
    import Part
    lo, hi = None, None
    for root in roots:
        try:
            box = Part.getShape(root).BoundBox
        except Exception:
            continue
        if not box.isValid():
            continue
        a = (box.XMin, box.YMin, box.ZMin)
        b = (box.XMax, box.YMax, box.ZMax)
        lo = a if lo is None else tuple(min(x, y) for x, y in zip(lo, a))
        hi = b if hi is None else tuple(max(x, y) for x, y in zip(hi, b))
    return None if lo is None else list(lo) + list(hi)


# Other (linear, angular) settings, as multiples of the requested ones, for a part in which some
# faces got no triangles. On a 1,600-part assembly 58 of 105k faces stayed empty at 0.3/0.3; meshing
# just those parts again with these recovered 30 of them (a coarser angle did most of it). A finer
# mesh for the whole model made it worse: 72 empty faces at 0.05/0.1.
RETRY = ((1.0, 5.0 / 3), (5.0 / 3, 1.0), (1.0, 2.0 / 3), (1.0 / 3, 1.0), (10.0 / 3, 5.0 / 3))


def mesh_shape(shape, linear, angular):
    import MeshPart
    MeshPart.meshFromShape(Shape=shape, LinearDeflection=linear, AngularDeflection=angular, Relative=False)


def empty_faces(shape):
    """Faces with no triangles: the glTF writer leaves them out of the glb without a message."""
    return [f for f in shape.Faces if f.countTriangles() == 0]


def clean_copy(shape):
    """The geometry without its triangulation (Shape.copy(copyGeom, copyMesh) in FreeCAD 1.x)."""
    try:
        return shape.copy(True, False)
    except TypeError:
        return shape.copy()


def tessellate(doc, linear, angular):
    meshed = faces = 0
    unmeshed, remeshed = [], []
    for obj in doc.Objects:
        if not obj.isDerivedFrom("Part::Feature"):
            continue
        shape = obj.Shape
        if shape.isNull() or not shape.Faces:
            continue
        # Headless FreeCAD has no 3D view, so nothing is triangulated yet and the
        # glTF writer would skip every part (an almost empty glb). Mesh with both
        # limits - Shape.tessellate() only takes the linear one and then the angular
        # default makes small round features very dense - and write the shape back.
        mesh_shape(shape, linear, angular)
        empty = empty_faces(shape)
        if empty:
            first, used = len(empty), None
            for ml, ma in RETRY:
                trial = clean_copy(shape)
                mesh_shape(trial, linear * ml, angular * ma)
                trial_empty = empty_faces(trial)
                if len(trial_empty) < len(empty):
                    shape, empty, used = trial, trial_empty, (linear * ml, angular * ma)
                if not empty:
                    break
            if used:
                remeshed.append({"part": obj.Label, "linear_mm": round(used[0], 4), "angular_rad": round(used[1], 4),
                                 "recovered": first - len(empty)})
        if empty:
            unmeshed.append({"part": obj.Label, "faces": [
                {"area_mm2": round(abs(f.Area), 4), "type": f.Surface.__class__.__name__} for f in empty]})
        obj.Shape = shape
        meshed += 1
        faces += len(shape.Faces)
    return meshed, faces, unmeshed, remeshed


def main():
    step = env("S2G_STEP")
    mode = env("S2G_MODE", "convert")
    out = env("S2G_OUT")
    tree_path = env("S2G_TREE")
    stats_path = env("S2G_STATS")
    linear = float(env("S2G_LINEAR_MM", "0.3"))
    angular = float(env("S2G_ANGULAR_RAD", "0.3"))
    stats = {"mode": mode, "step": step, "freecad": ".".join(App.Version()[:3]),
             "linear_mm": linear, "angular_rad": angular}

    prefs = App.ParamGet(STEP_PREFS)
    had_pref = COMPOUND_MODE in prefs.GetBools()
    old_pref = prefs.GetBool(COMPOUND_MODE, False)
    # Keep the assembly tree (one node per part) instead of one flat compound.
    prefs.SetBool(COMPOUND_MODE, False)
    try:
        t0 = time.time()
        doc = App.newDocument("s2g")
        Import.insert(step, doc.Name)
        stats["t_import"] = round(time.time() - t0, 1)
        roots = [o for o in doc.Objects if not o.InList]
        stats["objects"] = len(doc.Objects)
        stats["roots"] = [r.Label for r in roots]
        stats["part_features"] = sum(1 for o in doc.Objects if o.isDerivedFrom("Part::Feature"))
        log("imported %d objects in %.1fs" % (len(doc.Objects), stats["t_import"]))

        if tree_path:
            write_tree(step, doc, roots, tree_path)
            stats["tree"] = tree_path
            log("wrote name tree")
        stats["bbox_mm"] = overall_bbox_mm(roots)

        if mode == "convert":
            t0 = time.time()
            stats["meshed"], stats["faces"], stats["unmeshed"], stats["remeshed"] = tessellate(doc, linear, angular)
            stats["t_mesh"] = round(time.time() - t0, 1)
            log("meshed %d shapes (%d faces) at %.3f mm / %.3f rad in %.1fs"
                % (stats["meshed"], stats["faces"], linear, angular, stats["t_mesh"]))
            if stats["remeshed"]:
                log("re-meshed %d part(s) with other settings because some faces got no triangles"
                    % len(stats["remeshed"]))
            if stats["unmeshed"]:
                log("%d face(s) still have no triangles" % sum(len(p["faces"]) for p in stats["unmeshed"]))
            t0 = time.time()
            Import.export(roots, out)
            stats["t_export"] = round(time.time() - t0, 1)
            stats["out_bytes"] = os.path.getsize(out) if os.path.exists(out) else 0
            log("exported %.1f MB in %.1fs" % (stats["out_bytes"] / 1e6, stats["t_export"]))
        App.closeDocument(doc.Name)
    except Exception:
        stats["error"] = traceback.format_exc()
        print(stats["error"])
    finally:
        if had_pref:
            prefs.SetBool(COMPOUND_MODE, old_pref)
        else:
            prefs.RemBool(COMPOUND_MODE)
        if stats_path:
            with open(stats_path, "w", encoding="utf-8") as f:
                json.dump(stats, f, ensure_ascii=False, indent=1)


main()
