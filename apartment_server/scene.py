"""The scene folder the page shows, made from a flat (layout.py's data).

build(apartment, scene_folder) writes scene.json and one mesh per floor, ceiling, wall,
window pane and object, and one per wall for its doors and window frames, as scene_view.html
reads them: lengths in metres, a mesh as a binary PLY of triangles. The shapes are simple
enough to mesh here: boxes, upright cylinders, balls, walls with rectangular holes and
floors with any outline. A mesh's triangles run counterclockwise seen from outside.

What a flat's data does not say is drawn one way for all flats (the sizes below): a door as
a lining with a leaf standing open, a window as a frame with a sill board and, if it is
wide, a post in the middle.
"""

import json
import math
import os
import shutil
import struct
import tempfile
import threading

from . import layout

type Vertex = tuple[float, float, float]  # mm
type Mesh = tuple[list[Vertex], list[tuple[int, int, int]]]  # corners, and triangles as three of their numbers

FLOOR_THICKNESS = 100.0
GLASS_THICKNESS = 20.0
GLASS = "#bcd9e8"  # a window pane's colour; the page shows the material "glass" see-through
LINING = 45.0  # how wide a door's lining and a window's frame are, seen from the front
PROUD = 12.0  # how far a door's lining stands out of the wall on each side
LEAF = 40.0  # a door leaf's thickness
TWO_LEAVES = 1300.0  # a door wider than this has two leaves
WINDOW_DEPTH = 70.0  # a window frame's depth, in the middle of its wall
POST = 1000.0  # a window wider than this has a post in the middle
SILL = (30.0, 40.0)  # a window's sill board: its thickness, and how far it reaches past the wall and the opening
EYE = 1600.0  # mm above the floor: where the page's walk starts
AROUND = 32  # the sides of a cylinder; a ball has as many round its middle
LARGEST = 1e9  # mm: beyond this a number says nothing about a flat, and the page's numbers lose their detail
_lock = threading.Lock()  # one build at a time writes the folder


# ------------------------------------------------------------------ meshes
def _box(x0, y0, z0, x1, y1, z1) -> Mesh:
    return ([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)],
            [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6),
             (3, 0, 4), (3, 4, 7)])


def _cylinder(cx, cy, z0, z1, radius) -> Mesh:
    ring = [(cx + radius * math.cos(2 * math.pi * i / AROUND), cy + radius * math.sin(2 * math.pi * i / AROUND)) for i in range(AROUND)]
    vertices = [(x, y, z0) for x, y in ring] + [(x, y, z1) for x, y in ring] + [(cx, cy, z0), (cx, cy, z1)]
    faces = []
    for i in range(AROUND):
        j = (i + 1) % AROUND
        faces += [(i, j, AROUND + j), (i, AROUND + j, AROUND + i), (2 * AROUND, j, i), (2 * AROUND + 1, AROUND + i, AROUND + j)]
    return vertices, faces


def _ball(cx, cy, cz, radius) -> Mesh:
    rings = AROUND // 2  # from pole to pole
    vertices = [(cx, cy, cz - radius)]
    for k in range(1, rings):
        z, r = -radius * math.cos(math.pi * k / rings), radius * math.sin(math.pi * k / rings)
        vertices += [(cx + r * math.cos(2 * math.pi * i / AROUND), cy + r * math.sin(2 * math.pi * i / AROUND), cz + z) for i in range(AROUND)]
    vertices.append((cx, cy, cz + radius))
    top, faces = len(vertices) - 1, []
    at = lambda k, i: 1 + (k - 1) * AROUND + i % AROUND
    for i in range(AROUND):
        faces += [(0, at(1, i + 1), at(1, i)), (top, at(rings - 1, i), at(rings - 1, i + 1))]
        for k in range(1, rings - 1):
            faces += [(at(k, i), at(k, i + 1), at(k + 1, i + 1)), (at(k, i), at(k + 1, i + 1), at(k + 1, i))]
    return vertices, faces


def _join(meshes: list[Mesh]) -> Mesh:
    vertices, faces = [], []
    for v, f in meshes:
        faces += [(a + len(vertices), b + len(vertices), c + len(vertices)) for a, b, c in f]
        vertices += v
    return vertices, faces


def _placed(mesh: Mesh, x, y, z, degrees) -> Mesh:
    """The mesh turned counterclockwise about the z axis, then moved."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return [(x + px * c - py * s, y + px * s + py * c, z + pz) for px, py, pz in mesh[0]], mesh[1]


def _part(part: layout.ShapePart, w, d, h) -> Mesh:
    """One part of an object (layout.SHAPES) in the object's own frame: x across (-w/2..w/2),
    y from front (-d/2) to back, z from 0."""
    at = lambda x, y, z=0: ((x - 0.5) * w, (y - 0.5) * d, z * h)
    if part["shape"] == "box":
        return _box(*at(*part["from"]), *at(*part["to"]))
    radius = part["radius"] * min(w, d)
    if part["shape"] == "cylinder":
        return _cylinder(*at(*part["centre"])[:2], part["bottom"] * h, part["top"] * h, radius)
    return _ball(*at(*part["centre"]), radius)


def object_mesh(obj: layout.Placed) -> Mesh:
    """An object's shape in the flat: its parts, turned and put in place. `obj` is as it stands
    there (layout.placed)."""
    return _placed(_join([_part(p, *obj["size"]) for p in layout.parts_of(obj)]),
                   *obj["position"], obj["elevation"], obj["rotation"])


def wall_meshes(wall: layout.Wall, openings: list[layout.Opening], height: layout.Mm) -> tuple[Mesh, list[Mesh]]:
    """(the wall with its openings left out, [window panes])."""
    (x1, y1), (x2, y2) = wall["from"], wall["to"]
    length, t = layout.wall_length(wall), wall["thickness"]
    # In the wall's own frame: x along it, y across. Half a thickness longer at each end,
    # so that walls meeting at a corner fill it. The wall's face is cut into a grid at the
    # openings' edges; a cell of the grid is wall unless its middle lies in an opening.
    xs = sorted({-t / 2, length + t / 2, *(e for o in openings for e in (o["offset"], o["offset"] + o["width"]))})
    zs = sorted({0.0, height, *(e for o in openings for e in (o["sill"], o["sill"] + o["height"]))})
    solid = lambda i, k: (0 <= i < len(xs) - 1 and 0 <= k < len(zs) - 1 and not any(
        o["offset"] < (xs[i] + xs[i + 1]) / 2 < o["offset"] + o["width"] and o["sill"] < (zs[k] + zs[k + 1]) / 2 < o["sill"] + o["height"]
        for o in openings))
    numbers, faces = {}, []

    def quad(*corners):  # counterclockwise seen from outside
        a, b, c, d = (numbers.setdefault(p, len(numbers)) for p in corners)
        faces.extend([(a, b, c), (a, c, d)])

    y0, y1_ = -t / 2, t / 2
    for i in range(len(xs) - 1):
        for k in range(len(zs) - 1):
            if not solid(i, k):
                continue
            xa, xb, za, zb = xs[i], xs[i + 1], zs[k], zs[k + 1]
            quad((xa, y0, za), (xb, y0, za), (xb, y0, zb), (xa, y0, zb))
            quad((xb, y1_, za), (xa, y1_, za), (xa, y1_, zb), (xb, y1_, zb))
            if not solid(i - 1, k):
                quad((xa, y1_, za), (xa, y0, za), (xa, y0, zb), (xa, y1_, zb))
            if not solid(i + 1, k):
                quad((xb, y0, za), (xb, y1_, za), (xb, y1_, zb), (xb, y0, zb))
            if not solid(i, k - 1):
                quad((xa, y0, za), (xa, y1_, za), (xb, y1_, za), (xb, y0, za))
            if not solid(i, k + 1):
                quad((xa, y0, zb), (xb, y0, zb), (xb, y1_, zb), (xa, y1_, zb))
    turn = math.degrees(math.atan2(y2 - y1, x2 - x1))
    panes = [_box(o["offset"], -GLASS_THICKNESS / 2, o["sill"], o["offset"] + o["width"], GLASS_THICKNESS / 2, o["sill"] + o["height"])
             for o in openings if o["kind"] == "window"]
    return _placed((list(numbers), faces), x1, y1, 0, turn), [_placed(p, x1, y1, 0, turn) for p in panes]


def _signed(outline: layout.Polygon) -> float:
    """Twice the polygon's area, above zero if its corners run counterclockwise."""
    return sum(outline[i][0] * outline[(i + 1) % len(outline)][1] - outline[(i + 1) % len(outline)][0] * outline[i][1]
               for i in range(len(outline)))


def trim_meshes(wall: layout.Wall, openings: list[layout.Opening]) -> list[Mesh]:
    """What stands in a wall's doors and windows: linings, leaves, frames and sills. A gap has nothing."""
    (x1, y1), (x2, y2) = wall["from"], wall["to"]
    t, out = wall["thickness"], []
    for o in openings:
        a, b, z0, z1 = o["offset"], o["offset"] + o["width"], o["sill"], o["sill"] + o["height"]
        if o["kind"] == "door":
            y = t / 2 + PROUD
            out += [_box(a, -y, z0, a + LINING, y, z1), _box(b - LINING, -y, z0, b, y, z1), _box(a + LINING, -y, z1 - LINING, b - LINING, y, z1)]
            # A leaf stands open, square to the wall, on the side it opens to; two leaves hang one at each end.
            leaves = 2 if o["width"] > TWO_LEAVES else 1
            reach = (o["width"] - 2 * LINING) / leaves
            ya, yb = (t / 2, t / 2 + reach) if o["opens"] == "left" else (-t / 2 - reach, -t / 2)
            if leaves == 2 or o["hinge"] == "from":
                out.append(_box(a + LINING, ya, z0, a + LINING + LEAF, yb, z1 - LINING))
            if leaves == 2 or o["hinge"] == "to":
                out.append(_box(b - LINING - LEAF, ya, z0, b - LINING, yb, z1 - LINING))
        elif o["kind"] == "window":
            y = WINDOW_DEPTH / 2
            out += [_box(a, -y, z0, a + LINING, y, z1), _box(b - LINING, -y, z0, b, y, z1),
                    _box(a + LINING, -y, z1 - LINING, b - LINING, y, z1), _box(a + LINING, -y, z0, b - LINING, y, z0 + LINING)]
            if o["width"] > POST:
                out.append(_box((a + b - LINING) / 2, -y, z0 + LINING, (a + b + LINING) / 2, y, z1 - LINING))
            if z0 >= SILL[0]:  # a window from the floor has no sill board
                out.append(_box(a - SILL[1], -t / 2 - SILL[1], z0 - SILL[0], b + SILL[1], t / 2 + SILL[1], z0))
    turn = math.degrees(math.atan2(y2 - y1, x2 - x1))
    return [_placed(m, x1, y1, 0, turn) for m in out]


def _triangles(outline: layout.Polygon) -> list[tuple[int, int, int]]:
    """A polygon cut into triangles (its corners' numbers, counterclockwise), by cutting off
    one corner at a time. An outline that crosses itself comes out roughly."""
    turn = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    left = list(range(len(outline)))
    if _signed(outline) < 0:
        left.reverse()  # now counterclockwise
    out = []
    while len(left) > 3:
        for n in range(len(left)):
            a, b, c = left[n - 1], left[n], left[(n + 1) % len(left)]
            pa, pb, pc = outline[a], outline[b], outline[c]
            if turn(pa, pb, pc) > 0 and not any(turn(pa, pb, outline[m]) >= 0 and turn(pb, pc, outline[m]) >= 0 and turn(pc, pa, outline[m]) >= 0
                                               for m in left if m not in (a, b, c)):
                break
        else:
            n = 0  # no corner can be cut cleanly: cut any
            a, b, c = left[-1], left[0], left[1]
        out.append((a, b, c))
        del left[n]
    return out + [tuple(left)]


def slab_mesh(outline: layout.Polygon, bottom: layout.Mm, top_at: layout.Mm) -> Mesh:
    """A slab of a room's outline between two heights: its floor, or its ceiling."""
    n = len(outline)
    top = _triangles(outline)
    vertices = [(x, y, top_at) for x, y in outline] + [(x, y, bottom) for x, y in outline]
    faces = top + [(n + c, n + b, n + a) for a, b, c in top]
    for i in range(n):
        a, b = (i, (i + 1) % n) if _signed(outline) > 0 else ((i + 1) % n, i)  # counterclockwise round the outline
        faces += [(n + a, n + b, b), (n + a, b, a)]
    return vertices, faces


# ------------------------------------------------------------------ the folder
def _ply(mesh: Mesh) -> bytes:
    """The mesh as a binary PLY in metres. Raises RuntimeError if a number is too large."""
    vertices, faces = mesh
    if not all(math.isfinite(c) and abs(c) < LARGEST for v in vertices for c in v):
        raise RuntimeError("a size or a position is too large to show")
    head = (f"ply\nformat binary_little_endian 1.0\nelement vertex {len(vertices)}\nproperty float x\nproperty float y\n"
            f"property float z\nelement face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n")
    return (head.encode("ascii") + b"".join(struct.pack("<3f", *(c / 1000 for c in v)) for v in vertices)
            + b"".join(struct.pack("<B3i", 3, *f) for f in faces))


def _rgb(colour):
    return [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]


def _camera(apartment: layout.Flat) -> dict:
    """Where the page's walk starts: in the first room at eye height, looking level towards
    the middle of the flat (north, if it stands there)."""
    x1, y1, x2, y2 = layout.bounds(apartment)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    rooms = layout.nodes(apartment, "room")
    ox, oy = cx, cy
    if rooms:
        outline = rooms[0]["outline"]
        ox, oy = sum(p[0] for p in outline) / len(outline), sum(p[1] for p in outline) / len(outline)
    dx, dy = cx - ox, cy - oy
    far = math.hypot(dx, dy)
    dx, dy = (dx / far, dy / far) if far > 1 else (0.0, 1.0)
    return {"origin": [ox / 1000, oy / 1000, EYE / 1000], "target": [(ox + dx * 1000) / 1000, (oy + dy * 1000) / 1000, EYE / 1000],
            "up": [0, 0, 1], "fov": 45}


def build(apartment: layout.Flat, scene_folder: str) -> None:
    """Write the flat's scene folder. Raises RuntimeError with the reason if the flat can't be
    shown (nothing in it, or a number too large); the folder's scene then stays as it was."""
    things = []  # (label, mesh, colour, material, what else the page is told about it)
    height, walls, trim = apartment["ceiling_height"], apartment["wall_colour"], apartment.get("trim_colour", apartment["wall_colour"])
    for room in layout.nodes(apartment, "room"):
        things.append((f"Floor {room['name']}", slab_mesh(room["outline"], -FLOOR_THICKNESS, 0.0), room["floor_colour"], "matte", {}))
        # The page shows a ceiling only to a walker: from above it would hide its room.
        things.append((f"Ceiling {room['name']}", slab_mesh(room["outline"], height, height + FLOOR_THICKNESS), walls, "matte", {"ceiling": True}))
    for wall in layout.nodes(apartment, "wall"):
        openings = layout.nodes(apartment, "opening", wall["id"])
        mesh, panes = wall_meshes(wall, openings, height)
        things.append((f"Wall {wall['id']}", mesh, wall.get("colour", walls), "matte", {}))
        # A pane lets daylight in: the page puts a light at it.
        things += [(f"Glass {wall['id']} {n}", pane, GLASS, "glass", {"daylight": True}) for n, pane in enumerate(panes, 1)]
        if fittings := trim_meshes(wall, openings):
            things.append((f"Doors and frames {wall['id']}", _join(fittings), trim, "matte", {}))
    for o in layout.nodes(apartment, "object"):
        # The finish is said outright, never taken from a label: a label is whatever a person typed.
        things.append((o["label"], object_mesh(layout.placed(apartment, o)), o["colour"], "matte", {}))
    if not things:
        raise RuntimeError("the flat has nothing to show")
    files = [_ply(mesh) for _, mesh, *_ in things]
    with _lock:
        os.makedirs(scene_folder, exist_ok=True)
        # A new folder of meshes for every build: the page keeps the files it has loaded, by their address.
        meshes = tempfile.mkdtemp(prefix="meshes-", dir=scene_folder)
        os.chmod(meshes, 0o755)
        objects = []
        for n, ((label, _, colour, material, more), data) in enumerate(zip(things, files)):
            name = f"{os.path.basename(meshes)}/mesh_{n:03d}.ply"
            with open(os.path.join(scene_folder, name), "wb") as f:
                f.write(data)
            objects.append({"label": label, "ply": name, "color": _rgb(colour), "material": material, **more})
        tmp = os.path.join(scene_folder, "scene.json.new")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"document": apartment["name"], "camera": _camera(apartment), "objects": objects}, f)
        os.replace(tmp, os.path.join(scene_folder, "scene.json"))  # the scene is never half written
        for old in os.listdir(scene_folder):
            if old.startswith("meshes-") and old != os.path.basename(meshes):
                shutil.rmtree(os.path.join(scene_folder, old), ignore_errors=True)
