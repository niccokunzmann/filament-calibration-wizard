# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nicco Kunzmann
"""Step 2 of `make guides`: render the measuring pictures in Blender (headless, Workbench).

blender --background --python tools/guides/render.py -- build/guides

Reads build/guides/spec.json (from models.py), writes build/guides/<name>.png and
build/guides/<name>.json (the 2D positions of the numbered marks and labels for compose.py).
Units are millimetres. The caliper is drawn here (a digital caliper that shows the reading)."""

import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector

OUT = Path(sys.argv[sys.argv.index("--") + 1])
SPEC = json.loads((OUT / "spec.json").read_text())
ONLY = SPEC.pop("_only", None)  # make guides STEPS=a,b: only these pictures
W, H = 800, 520

PRINT = (0.78, 0.62, 0.45, 1)
STEEL = (0.72, 0.74, 0.77, 1)
DARK = (0.12, 0.13, 0.14, 1)
LCD = (0.62, 0.72, 0.58, 1)
GREEN = (0.15, 0.68, 0.25, 1)
RED = (0.85, 0.16, 0.14, 1)
EXTRUDER = (0.25, 0.27, 0.30, 1)


# ------------------------------------------------------------------ scene helpers
def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x, sc.render.resolution_y = W, H
    sc.render.film_transparent = True
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA"
    sh = sc.display.shading
    sh.light = "STUDIO"
    sh.color_type = "OBJECT"
    sh.show_cavity = True
    sh.cavity_type = "BOTH"
    sh.show_object_outline = True
    sh.show_specular_highlight = True
    sc.display.render_aa = "16"
    sc.unit_settings.system = "NONE"
    return sc


def obj_from_bm(name, bm, color):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.color = color
    bpy.context.scene.collection.objects.link(ob)
    return ob


def box(name, x0, x1, y0, y1, z0, z1, color, parent=None):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector(
            ((x0 + x1) / 2 + v.co.x * (x1 - x0), (y0 + y1) / 2 + v.co.y * (y1 - y0), (z0 + z1) / 2 + v.co.z * (z1 - z0))
        )
    ob = obj_from_bm(name, bm, color)
    if parent:
        ob.parent = parent
    return ob


def cylinder(name, p0, p1, r, color, segs=48):
    p0, p1 = Vector(p0), Vector(p1)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=segs, radius1=r, radius2=r, depth=(p1 - p0).length)
    ob = obj_from_bm(name, bm, color)
    ob.location = (p0 + p1) / 2
    ob.rotation_mode = "QUATERNION"
    ob.rotation_quaternion = Vector((0, 0, 1)).rotation_difference((p1 - p0).normalized())
    return ob


def ring(name, center, rx, ry, thick, color, axis=(0, 0, 1)):
    """An elliptical ring (the green 'this one' mark) around center, in the plane normal to axis."""
    bm = bmesh.new()
    bmesh.ops.create_circle(bm, cap_ends=False, segments=96, radius=1.0)
    ob = obj_from_bm(name, bm, color)
    me = ob.data
    for v in me.vertices:
        v.co = Vector((v.co.x * rx, v.co.y * ry, 0))
    cu = bpy.data.curves.new(name + "-c", "CURVE")
    cu.dimensions = "3D"
    sp = cu.splines.new("POLY")
    pts = [v.co.copy() for v in me.vertices] + [me.vertices[0].co.copy()]
    sp.points.add(len(pts) - 1)
    for p, c in zip(sp.points, pts):
        p.co = (c.x, c.y, c.z, 1)
    cu.bevel_depth = thick
    cu.bevel_resolution = 4
    bpy.data.objects.remove(ob)
    rob = bpy.data.objects.new(name, cu)
    rob.color = color
    bpy.context.scene.collection.objects.link(rob)
    rob.location = center
    rob.rotation_mode = "QUATERNION"
    rob.rotation_quaternion = Vector((0, 0, 1)).rotation_difference(Vector(axis))
    return rob


def tube(name, points, r, color):
    """A thin curve through points (strings of filament)."""
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    sp = cu.splines.new("NURBS")
    sp.points.add(len(points) - 1)
    for p, c in zip(sp.points, points):
        p.co = (c[0], c[1], c[2], 1)
    sp.use_endpoint_u = True
    sp.order_u = 3
    cu.bevel_depth = r
    cu.bevel_resolution = 2
    ob = bpy.data.objects.new(name, cu)
    ob.color = color
    bpy.context.scene.collection.objects.link(ob)
    return ob


def text(name, body, size, color, parent=None, loc=(0, 0, 0)):
    cu = bpy.data.curves.new(name, "FONT")
    cu.body = body
    cu.size = size
    cu.align_x = "CENTER"
    cu.align_y = "CENTER"
    cu.extrude = 0.05
    ob = bpy.data.objects.new(name, cu)
    ob.color = color
    bpy.context.scene.collection.objects.link(ob)
    if parent:
        ob.parent = parent
    ob.location = loc
    return ob


def import_stl(path, color=PRINT):
    bpy.ops.wm.stl_import(filepath=path)
    ob = bpy.context.selected_objects[0]
    ob.color = color
    return ob


def verts(ob):
    return [ob.matrix_world @ v.co for v in ob.data.vertices]


def bbox(points):
    xs, ys, zs = zip(*[(p.x, p.y, p.z) for p in points])
    return Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs)))


def face_parts(ob, keep, gap=0.6):
    """X ranges of the parts made of the faces for which keep(list of vertices) is true."""
    mw = ob.matrix_world
    me = ob.data
    spans = []
    for f in me.polygons:
        pts = [mw @ me.vertices[i].co for i in f.vertices]
        if keep(pts):
            spans.append([min(p.x for p in pts), max(p.x for p in pts)])
    spans.sort()
    out = [spans[0]]
    for a, b in spans[1:]:
        if a - out[-1][1] > gap:
            out.append([a, b])
        else:
            out[-1][1] = max(out[-1][1], b)
    return out


def clusters(values, gap):
    """Groups of sorted 1D values separated by more than gap: [(lo, hi), ...]."""
    vs = sorted(values)
    out = [[vs[0], vs[0]]]
    for v in vs[1:]:
        if v - out[-1][1] > gap:
            out.append([v, v])
        else:
            out[-1][1] = v
    return out


# ------------------------------------------------------------------ the caliper
def caliper(reading, show="%.2f", flip=False):
    """A digital caliper in local coordinates: measures along +X; the outer jaws point to -Y with
    their measuring faces at x=0 (fixed) and x=reading (slider); the inner knives point to +Y.
    Returns the root object; place it with place()."""
    g = reading
    root = bpy.data.objects.new("caliper", None)
    bpy.context.scene.collection.objects.link(root)
    box("beam", -12, 200, 0, 16, 0, 3, STEEL, root)
    box("jaw-fixed", -8, 0, -42, 0, 0, 3, STEEL, root)
    box("jaw-slide", g, g + 8, -42, 0, 0.0, 3, STEEL, root)
    box("knife-fixed", 0, 3, 16, 32, 0, 1.4, STEEL, root)
    box("knife-slide", g - 3, g, 16, 32, 1.6, 3, STEEL, root)
    box("slider", g, g + 66, -4, 22, -1.5, 7, STEEL, root)
    box("lcd-frame", g + 14, g + 58, 1, 17, 7, 7.4, DARK, root)
    box("lcd", g + 16, g + 56, 3, 15, 7.4, 7.6, LCD, root)
    box("button-on", g + 4, g + 11, 2, 7, 7, 8.5, DARK, root)
    box("button-zero", g + 4, g + 11, 11, 16, 7, 8.5, (0.7, 0.15, 0.12, 1), root)
    for i in range(0, 200, 5):  # scale on the beam
        box("tick%d" % i, i, i + 0.35, 11 if i % 10 else 8, 16, 3, 3.15, DARK, root)
    t = text("reading", (show % reading) + " mm", 6.5, DARK, root, (g + 36, 9, 7.7))
    if flip:  # upside down as seen from the camera
        t.rotation_euler = (0, 0, math.pi)
    root["g"] = g
    return root


def cal_points(root):
    """Points that must be in the picture: jaw tips, knives and the display."""
    g = root["g"]
    bpy.context.view_layer.update()
    loc = [(0, -42, 0), (g + 8, -42, 0), (g + 14, 1, 7.6), (g + 58, 17, 7.6), (0, 32, 0), (g, 32, 0)]
    return [root.matrix_world @ Vector(p) for p in loc]


def reading_at(root):
    return root.matrix_world @ Vector((root["g"] + 36, 9, 8))


def place(root, contact, axis, jaws, depth=-30.0):
    """Put the caliper so that the fixed outer jaw touches contact, measuring along axis, with the
    outer jaws pointing in direction jaws (depth: where on the jaw, local y, the contact is)."""
    x = Vector(axis).normalized()
    y = -Vector(jaws).normalized()
    z = x.cross(y)
    rot = Matrix((x, y, z)).transposed().to_4x4()
    local = Vector((0, depth, 1.5))
    root.matrix_world = Matrix.Translation(Vector(contact) - (rot.to_3x3() @ local)) @ rot


def place_inner(root, contact, axis, knives, depth=26.0):
    """Like place() for the inner knives (holes): the fixed knife's face touches contact."""
    x = Vector(axis).normalized()
    y = Vector(knives).normalized()
    z = x.cross(y)
    rot = Matrix((x, y, z)).transposed().to_4x4()
    local = Vector((0, depth, 0.7))
    root.matrix_world = Matrix.Translation(Vector(contact) - (rot.to_3x3() @ local)) @ rot


# ------------------------------------------------------------------ camera and output
def camera(target, direction, objs=None, points=None, lens=50, margin=1.12):
    sc = bpy.context.scene
    cam_data = bpy.data.cameras.new("cam")
    cam_data.lens = lens
    cam_data.clip_start, cam_data.clip_end = 1, 20000
    cam = bpy.data.objects.new("cam", cam_data)
    sc.collection.objects.link(cam)
    sc.camera = cam
    d = Vector(direction).normalized()
    target = Vector(target)
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = (-d).to_track_quat("-Z", "Y")
    pts = list(points or [])
    for ob in objs or []:
        pts += [ob.matrix_world @ Vector(c) for c in ob.bound_box]
    dist = 100.0
    for _ in range(30):  # move until everything fits
        cam.location = target + d * dist
        bpy.context.view_layer.update()
        xs = [world_to_camera_view(sc, cam, p) for p in pts]
        span = max(max(abs(v.x - 0.5), abs(v.y - 0.5)) for v in xs) * 2
        if 0.80 < span * margin < 0.92:
            break
        dist *= max(0.5, min(2.0, span * margin / 0.86))
    return cam


def render(name, anchors, notes):
    sc = bpy.context.scene
    bpy.context.view_layer.update()
    sc.render.filepath = str(OUT / (name + ".png"))
    bpy.ops.render.render(write_still=True)
    pts = {}
    for k, p in anchors.items():
        v = world_to_camera_view(sc, sc.camera, Vector(p))
        pts[k] = [round(v.x * W, 1), round((1 - v.y) * H, 1)]
    (OUT / (name + ".json")).write_text(json.dumps({"anchors": pts, "notes": notes}, indent=1))
    print("rendered", name, flush=True)


def level_z(lo, hi, n, i):
    h = (hi - lo) / n
    return lo + (i + 0.5) * h, h


# ------------------------------------------------------------------ the pictures
def diameter():
    reset()
    r = 0.875
    pts = [(5 * math.sin(i / 6), -60 + i * 5, 0) for i in range(40)]
    tube("filament", pts, r, PRINT)
    anchors = {}
    for i, y in enumerate([-40, -10, 20, 50, 80]):
        x = 5 * math.sin((y + 60) / 5 / 6)
        anchors["p%d" % (i + 1)] = (x - 4, y, 1)
        box("tick-%d" % i, x - 1.8, x + 1.8, y - 0.3, y + 0.3, -0.3, 0.3, RED)
    x0 = 5 * math.sin((-40 + 60) / 5 / 6)
    c = caliper(1.75)
    place(c, (x0 - r, -40, 0), (1, 0, 0), (0, 0, -1), depth=-36)
    anchors["reading"] = reading_at(c)
    camera((x0 + 25, -10, 20), (0.05, -1.0, 0.75), points=cal_points(c)[:4] + [Vector(p) for p in anchors.values()], margin=1.05)
    render("diameter", {"reading": anchors["reading"]}, {})
    for ob in [c, *c.children_recursive]:
        bpy.data.objects.remove(ob)
    camera(
        (x0, 20, 0),
        (0.55, -0.35, 1.0),
        points=[Vector(anchors["p%d" % i]) for i in range(1, 6)] + [Vector((0, -60, 0)), Vector((0, 135, 0))],
        margin=1.1,
    )
    render("diameter-places", {k: v for k, v in anchors.items() if k.startswith("p")}, {})


def esteps(before):
    reset()
    box("extruder", -22, 22, -20, 20, -45, 0, EXTRUDER)
    box("lever", 10, 18, -24, 24, -12, -4, (0.8, 0.3, 0.1, 1))
    cylinder("inlet", (0, 0, -2), (0, 0, 6), 2.5, DARK)
    mark = 120 if before else 20
    cylinder("filament", (0, 0, -40), (0, 0, 175), 0.875, PRINT)
    cylinder("mark", (0, 0, mark - 1.2), (0, 0, mark + 1.2), 1.15, RED)
    anchors = {"entry": (0, -4, 6), "mark": (0, -3, mark)}
    if before:
        box("ruler", 6, 12, -1, 1, 0, 150, (0.95, 0.9, 0.7, 1))
        for i in range(0, 151, 10):
            box("rt%d" % i, 6, 8.5 if i % 50 else 10, -1.2, -1, i - 0.3, i + 0.3, DARK)
        camera((0, 0, 75), (0.6, -1.0, 0.25), points=[Vector((0, 0, -45)), Vector((0, 0, 175)), Vector((20, 0, 0))])
    else:
        c = caliper(20.0, "%.1f")
        place(c, (-0.9, 0, 6), (0, 0, 1), (1, 0, 0), depth=-20)
        camera((-20, 0, 30), (0.15, -1.0, 0.3), points=cal_points(c)[:4] + [Vector((0, 0, -45)), Vector((25, 0, 0))], margin=1.05)
        anchors["reading"] = reading_at(c)
    render("esteps-mark" if before else "esteps-measure", anchors, {"mark": mark})


def em():
    reset()
    s, w = 40.0, 0.45
    box("bottom", -s / 2, s / 2, -s / 2, s / 2, 0, 0.6, PRINT)
    box("wall-front", -s / 2, s / 2, -s / 2, -s / 2 + w, 0, s, PRINT)
    box("wall-back", -s / 2, s / 2, s / 2 - w, s / 2, 0, s, PRINT)
    box("wall-left", -s / 2, -s / 2 + w, -s / 2, s / 2, 0, s, PRINT)
    box("wall-right", s / 2 - w, s / 2, -s / 2, s / 2, 0, s, PRINT)
    anchors = {"s1": (0, -s / 2, s + 2), "s2": (s / 2, 0, s + 2), "s3": (0, s / 2, s + 2), "s4": (-s / 2, 0, s + 2)}
    c = caliper(w, "%.2f")
    place(c, (s / 2 - w, 0, s - 6), (1, 0, 0), (0, 0, -1), depth=-36)
    anchors["reading"] = reading_at(c)
    camera(
        (s / 2, 0, s * 0.8),
        (-0.25, -1.0, 0.75),
        points=cal_points(c)[:4] + [Vector((-s / 2, -s / 2, 0)), Vector((s / 2, s / 2, s))],
        margin=1.05,
    )
    render("em-walls", anchors, {})


def shrinkage(spec):
    reset()
    ob = import_stl(spec["stl"])
    lo, hi = bbox(verts(ob))
    arm = float(spec["params"]["arm_length"])
    c = caliper(hi.x - lo.x, "%.1f")
    place(c, (lo.x, (lo.y + hi.y) / 2 if hi.y - lo.y < 15 else 0, hi.z * 0 + 5), (1, 0, 0), (0, 0, -1), depth=-36)
    anchors = {
        "X": Vector((hi.x - 4, 0, 12)),
        "Y": Vector((0, hi.y - 4, 12)),
        "Z": Vector((0, 0, hi.z + 3)),
        "reading": c.matrix_world @ Vector((hi.x - lo.x + 36, 9, 8)),
    }
    camera(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, hi.z / 3), (0.7, -1.0, 0.9), objs=[ob], points=cal_points(c)[:4])
    render("shrinkage", anchors, {"arm": arm, "size": [hi.x - lo.x, hi.y - lo.y, hi.z - lo.z]})


def tolerance(spec, holes):
    reset()
    ob = import_stl(spec["stl"])
    vs = verts(ob)
    lo, hi = bbox(vs)
    tall = [v for v in vs if v.z > lo.z + (hi.z - lo.z) * 0.6]  # the pegs
    peg_x = [(a + b) / 2 for a, b in clusters([v.x for v in tall], 2.0)]
    peg_y = sum(v.y for v in tall) / len(tall)
    hole_y = lo.y + (hi.y - lo.y) * (0.25 if peg_y > (lo.y + hi.y) / 2 else 0.75)
    plate_top = max(v.z for v in vs if abs(v.y - hole_y) < 3)
    ds = [float(x) for x in spec["params"]["diameters"].split(",")]
    anchors = {}
    for i, x in enumerate(peg_x):
        anchors["h%d" % (i + 1)] = (x, hole_y - ds[i] / 2 - 4, plate_top + 1)
        anchors["p%d" % (i + 1)] = (x, peg_y - ds[i] / 2 - 4, hi.z + 3)
    k = min(3, len(peg_x) - 1)
    d = ds[k]
    if holes:
        c = caliper(d - 0.1, flip=True)
        place_inner(c, (peg_x[k] + d / 2, hole_y, plate_top - min(2.5, (plate_top - lo.z) / 2)), (-1, 0, 0), (0, 0, -1), depth=27)
    else:
        c = caliper(d + 0.1)
        place(c, (peg_x[k] - d / 2, peg_y, lo.z + (hi.z - lo.z) * 0.7), (1, 0, 0), (0, 0, -1), depth=-34)
    anchors["reading"] = reading_at(c)
    camera(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, 5), (0.1, -1.0, 0.8), objs=[ob], points=cal_points(c)[:4], margin=1.03)
    render("tolerance-holes" if holes else "tolerance-pegs", anchors, {"diameters": ds, "measured": k + 1})


def tower(step, spec, best, base, bad=(), strings=None, ring_pad=None, view=(0.45, -1.0, 0.45)):
    """A test print with levels: a green ring around the best level, marks on bad ones."""
    reset()
    ob = import_stl(spec["stl"])
    vs = verts(ob)
    lo, hi = bbox(vs)
    n = len(spec["levels"])
    anchors, notes = {}, {"levels": spec["levels"], "best": best}

    def band(i):
        z, h = level_z(lo.z + base, hi.z, n, i)
        sel = [v for v in vs if abs(v.z - z) <= h / 2]
        if len(sel) < 8:  # a smooth tower has corners only at its ends
            sel = [v for v in vs if v.z > lo.z + base + 0.05]
        a, b = bbox(sel)
        a.z, b.z = z - h / 2, z + h / 2
        return z, h, a, b

    z, h, a, b = band(best)
    ring_pad = ring_pad if ring_pad is not None else 3 + 0.05 * max(b.x - a.x, b.y - a.y)
    ring(
        "ring",
        ((a.x + b.x) / 2, (a.y + b.y) / 2, z),
        (b.x - a.x) / 2 * 1.08 + ring_pad,
        (b.y - a.y) / 2 * 1.08 + ring_pad,
        max(0.5, min(1.2, h / 5)),
        GREEN,
    )
    anchors["best"] = Vector((b.x + ring_pad + 2, (a.y + b.y) / 2, z))
    for j, i in enumerate(bad):
        zb, hb, ab, bb = band(i)
        anchors["bad%d" % j] = Vector((ab.x - 2, (ab.y + bb.y) / 2, zb))
    if strings:
        strings(vs, lo, hi, band)
    camera(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, (lo.z + hi.z) / 2), view, objs=[ob], margin=1.0)
    render(step + "-best", anchors, notes)


def temperature_strings(vs, lo, hi, band):
    """Too hot: strings across the gap from the block to the pin on the two hottest (bottom) levels."""
    up = [v for v in vs if v.z > lo.z + 2.0]
    xs = sorted({round(v.x, 2) for v in up})
    gaps = [(xs[i + 1] - xs[i], xs[i], xs[i + 1]) for i in range(len(xs) - 1)]
    _, x_a, x_b = max(gaps)  # the empty space between the two parts
    left = [v for v in up if v.x <= x_a]
    right = [v for v in up if v.x >= x_b]
    pin = (
        left if (max(v.y for v in left) - min(v.y for v in left)) < (max(v.y for v in right) - min(v.y for v in right)) else right
    )
    yc = (max(v.y for v in pin) + min(v.y for v in pin)) / 2
    for i in range(2):
        z, h, a, b = band(i)
        for k in range(3):
            sag = 1.2 + 0.8 * k
            zz = z + h * (0.3 - 0.25 * k)
            tube(
                "s%d%d" % (i, k),
                [(x_a, yc + 0.6 * (k - 1), zz), ((x_a + x_b) / 2, yc + 0.6 * (k - 1), zz - sag), (x_b, yc + 0.6 * (k - 1), zz)],
                0.15,
                PRINT,
            )


def retraction_strings(best):
    """Strings across the gap between the tower and the pin on the levels below the best one."""

    def f(vs, lo, hi, band):
        for i in range(best):
            z, h, a, b = band(i)
            pts = [v for v in vs if abs(v.z - z) <= h / 2]
            if len(pts) < 2:
                continue
            # the gap runs along the axis with the widest empty stretch (y for tower + pin)
            best_gap = None
            for ax in ("x", "y"):
                s = sorted(getattr(v, ax) for v in pts)
                g = max(zip(s, s[1:]), key=lambda p: p[1] - p[0])
                if best_gap is None or g[1] - g[0] > best_gap[1][1] - best_gap[1][0]:
                    best_gap = (ax, g)
            ax, (p0, p1) = best_gap
            across = [v for v in pts if getattr(v, ax) > p1 - 0.01]
            other = "y" if ax == "x" else "x"
            mid = sum(getattr(v, other) for v in across) / len(across)
            for k in range(3 if i < best - 1 else 1):
                sag = 1.5 + k
                c = mid + k - 1
                along = [p0, (p0 + p1) / 2, p1]
                zs = [z, z - sag, z]
                pts = [(u, c, w) if ax == "x" else (c, u, w) for u, w in zip(along, zs)]
                tube("st%d%d" % (i, k), pts, 0.15, PRINT)

    return f


def drop_verts(ob, gone):
    """Delete the vertices for which gone(world position) is true (splits a plate into its parts)."""
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    mw = ob.matrix_world
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if gone(mw @ v.co)], context="VERTS")
    bm.to_mesh(ob.data)
    bm.free()


def press_fit(spec, reading=0.2):
    """The wedge pushed into the block's slot; the scale on the wedge is read at the block's front edge."""
    reset()
    n = spec["press"]
    lb, w0, rail, top, wh = n["block_length"], n["slot_width"], n["rail"], n["top"], n["wedge_height"]
    block = import_stl(spec["stl"])
    wedge = import_stl(spec["stl"], (0.88, 0.74, 0.56, 1))
    # The plate sits anywhere on the bed and may be turned by 180°: put it back in the model's coordinates
    # (block front at x = 0, slot along +X, wedge behind the block's closed end, everything centred on y = 0).
    vs = verts(block)
    lo, hi = bbox(vs)
    tall = [v.x for v in vs if v.z > wh + 0.3]  # only the block is taller than the wedge
    turned = sum(tall) / len(tall) > (lo.x + hi.x) / 2
    for ob in (block, wedge):
        ob.rotation_euler.z = math.pi if turned else 0.0
        ob.location = (hi.x if turned else -lo.x, (lo.y + hi.y) / 2 if turned else -(lo.y + hi.y) / 2, -lo.z)
    bpy.context.view_layer.update()
    drop_verts(block, lambda v: v.x > lb + 1)
    drop_verts(wedge, lambda v: v.x < lb + 1)
    xr = reading / (2 * n["taper"])  # where on the wedge this reading's mark is
    wedge.location.x -= n["wedge_shift"] + xr
    fl = n.get("floor", 0.0)
    wedge.location.z += fl  # it stands on the slot's floor, its top below the block's top
    hw = w0 / 2 - n["taper"] * xr
    anchors = {
        "mark": (0, hw - 1.2, fl + wh),  # the wedge's mark at the block's front edge
        "edge": (0, w0 / 2 + rail / 2, top),
    }
    bw = w0 / 2 + rail
    pts = [Vector((x, y, z)) for x in (-15, 9) for y in (-bw, bw) for z in (0, top)]
    camera((-3, 0, 3), (-0.55, -0.35, 1.0), points=pts, lens=60, margin=1.0)
    render("press-fit", anchors, {"reading": reading})


def peg_fit(spec):
    """Stage 2: the middle peg pushed into the hole from the top (turned over, tab up) and the next one
    into the hole from the side."""
    reset()
    n = spec["pegs"]
    d, (bx, by, bz) = n["hole"], n["block"]
    tab_w, tab_d = n["tab"]
    tt, pl = n["tab_t"], n["peg_length"]
    gaps = n["gaps"]
    i_top = len(gaps) // 2
    i_side = min(i_top + 1, len(gaps) - 1)
    obs = [
        import_stl(spec["stl"]),
        import_stl(spec["stl"], (0.88, 0.74, 0.56, 1)),
        import_stl(spec["stl"], (0.88, 0.74, 0.56, 1)),
    ]
    vs = verts(obs[0])
    lo, hi = bbox(vs)
    tall = [v.x for v in vs if v.z > tt + pl + 0.5]  # only the block is taller than the pegs
    turned = sum(tall) / len(tall) > (lo.x + hi.x) / 2
    for ob in obs:
        ob.rotation_euler.z = math.pi if turned else 0.0
        ob.location = (hi.x if turned else -lo.x, (lo.y + hi.y) / 2 if turned else -(lo.y + hi.y) / 2, -lo.z)
    bpy.context.view_layer.update()

    def tab_x(i):
        return n["first_tab_x"] + i * n["pitch"]

    drop_verts(obs[0], lambda v: v.x > bx + 1)
    for ob, i in ((obs[1], i_top), (obs[2], i_side)):
        x0 = tab_x(i)
        drop_verts(ob, lambda v, x0=x0: not (x0 - 0.5 < v.x < x0 + tab_w + 0.5))
    tab_y0 = -(lo.y + hi.y) / 2 * 0  # tabs are centred on y = 0 in the model

    def peg_axis(i):
        pd = d - gaps[i]
        return tab_x(i) + tab_w / 2, tab_d / 2 - pd / 2 - n["peg_y_from_tab_back"] + tab_y0

    # top: turn the peg over (tab up) and push it 7 mm into the hole from the top
    cx, cy = peg_axis(i_top)
    flip = Matrix.Rotation(math.pi, 4, "X")
    tip = bz - 7.0
    obs[1].matrix_world = Matrix.Translation((n["top_x"] - cx, cy, tip + tt + pl)) @ flip @ obs[1].matrix_world
    # side: the peg lies along +Y and goes 6 mm into the hole from the front (-Y) face, towards the camera
    cx, cy = peg_axis(i_side)
    turn = Matrix.Rotation(-math.pi / 2, 4, "X")  # +Z (the peg) -> +Y
    obs[2].matrix_world = (
        Matrix.Translation((n["side_x"] - cx, -by / 2 + 6.0 - tt - pl, bz / 2 + cy)) @ turn @ obs[2].matrix_world
    )
    bpy.context.view_layer.update()
    anchors = {
        "top": (n["top_x"], 0, tip + pl + tt),  # the turned-over tab, with its gap
        "side": (n["side_x"], -by / 2 - pl + 6.0 - tt, bz / 2),
    }
    pts = [Vector((x, y, z)) for x in (-2, bx + 2) for y in (-by / 2 - pl - 2, by / 2 + 2) for z in (0, bz + pl + 2)]
    camera((bx / 2, 0, bz / 2), (-1.0, -0.55, 0.8), points=pts, lens=60, margin=1.08)
    render("peg-fit", anchors, {"top": gaps[i_top], "side": gaps[i_side]})


def main():
    if ONLY is None:  # pictures without a test print
        diameter()
        esteps(True)
        esteps(False)
        em()
    if "shrinkage" in SPEC:
        shrinkage(SPEC["shrinkage"])
    if "tolerance" in SPEC:
        tolerance(SPEC["tolerance"], True)
        tolerance(SPEC["tolerance"], False)
    if "press_fit" in SPEC:
        press_fit(SPEC["press_fit"])
    if "peg_fit" in SPEC:
        peg_fit(SPEC["peg_fit"])
    if "temperature" in SPEC:
        t = SPEC["temperature"]
        tower("temperature", t, best=len(t["levels"]) // 2, base=1.0, bad=(0, len(t["levels"]) - 1), strings=temperature_strings)
    side = (1.0, -0.7, 0.35)  # the numbers on the front and the gap to the pin beside it
    if "retraction" in SPEC:
        rt = SPEC["retraction"]
        nb = max(2, len(rt["levels"]) * 2 // 5)
        tower("retraction", rt, best=nb, base=1.0, strings=retraction_strings(nb), view=side)
    if "retraction_speed" in SPEC:
        rs = SPEC["retraction_speed"]
        tower(
            "retraction_speed",
            rs,
            best=len(rs["levels"]) // 3,
            base=1.0,
            strings=retraction_strings(len(rs["levels"]) // 3),
            view=side,
        )
    if "volumetric_flow" in SPEC:
        fl = SPEC["volumetric_flow"]
        tower("volumetric_flow", fl, best=len(fl["levels"]) * 2 // 3, base=0.0, bad=(len(fl["levels"]) * 2 // 3 + 1,))
    if "cooling" in SPEC:
        co = SPEC["cooling"]
        tower("cooling", co, best=len(co["levels"]) // 2, base=1.0)
    if "linear_advance" in SPEC:
        pa = SPEC["linear_advance"]
        tower("linear_advance", pa, best=len(pa["levels"]) // 3, base=0.0)
    for sid in ("overhang", "bridging"):
        if sid in SPEC:
            side_by_side(sid, SPEC[sid])


def side_by_side(step, spec):
    """Overhang and bridge tests: the parts stand side by side along X; ring around one."""
    reset()
    ob = import_stl(spec["stl"])
    vs = verts(ob)
    lo, hi = bbox(vs)
    if step == "overhang":  # the wall is the most common pair of y values; the surfaces stick out
        from collections import Counter

        up = [v for v in vs if v.z > lo.z + 1.5]
        wall = [y for y, _ in Counter(round(v.y, 2) for v in up).most_common(2)]
        side = 1 if sum(1 for v in up if v.y > max(wall) + 0.5) >= sum(1 for v in up if v.y < min(wall) - 0.5) else -1
        sel = [v for v in up if (v.y > max(wall) + 0.5 if side > 0 else v.y < min(wall) - 0.5)]
        edge = max(wall) + 0.5 if side > 0 else min(wall) - 0.5
        parts = face_parts(
            ob, lambda p: all((q.y > edge if side > 0 else q.y < edge) for q in p) and max(q.z for q in p) > lo.z + 1.5
        )
    else:  # the bridges: one bar on pillars that neighbours share; a part is the bar over one gap
        side = -1
        up = [v for v in vs if v.z > lo.z + 2]
        under = max(z for z in {round(v.z, 2) for v in up} if z < hi.z - 0.2)  # the bar's underside
        edges = []
        # the outer sides of the end pillars are one face with the bar's ends: add them
        for x in sorted({round(v.x, 2) for v in up if abs(v.z - under) < 0.02} | {round(lo.x, 2), round(hi.x, 2)}):
            if not edges or x - edges[-1] > 0.05:
                edges.append(x)
        # edges: left and right side of each pillar; the gaps are between one pillar's right and the next's left
        parts = [(edges[2 * i + 1], edges[2 * i + 2]) for i in range((len(edges) - 2) // 2)]
        sel = [v for v in vs if v.z > under - 0.05]
    n = len(spec["levels"])
    best = min(len(parts) - 1, n // 2)
    x0, x1 = parts[best]
    part = [v for v in sel if x0 - 0.1 <= v.x <= x1 + 0.1]
    a, b = bbox(part)
    zmid = (a.z + b.z) / 2
    ring("ring", ((x0 + x1) / 2, (a.y + b.y) / 2, zmid), (x1 - x0) / 2 + 3, (b.y - a.y) / 2 + 3, 0.7, GREEN)
    anchors = {"best": Vector(((x0 + x1) / 2, a.y if side < 0 else b.y, b.z + 4))}
    for i, (a, b) in enumerate(parts):
        anchors["part%d" % i] = Vector(((a + b) / 2, lo.y if side < 0 else hi.y, lo.z + 1))
    camera(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, (lo.z + hi.z) / 2), (0.3, 1.0 * side, 0.55), objs=[ob], margin=1.0)
    render(step + "-best", anchors, {"levels": spec["levels"], "best": best, "parts": len(parts)})


main()
