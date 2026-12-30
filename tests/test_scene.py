"""What apartment_server.scene is to do, one capability a test: the meshes of an object, a
wall, a wall's doors and windows and a floor, and the scene folder made of them.

    pixi run python tests/test_scene.py      # exits 0 when it passes

Every expected value is worked out by hand from the flat format's conventions and the sizes
below, never taken from what the code gives. A mesh is measured three ways: whether it is
closed, its volume, and the box around it.
"""

import collections, json, math, os, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from apartment_server import scene  # noqa: E402

SIDES = 32  # of a cylinder

failures = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        failures.append(what)


def test(what):
    """Runs the function under it as one check: it passes unless something in it raises."""
    def run(body):
        try:
            body()
        except Exception as e:
            check(False, f"{what}: {type(e).__name__}: {e}")
        else:
            check(True, what)
    return run


def near(got, want):
    if isinstance(want, (list, tuple)):
        return isinstance(got, (list, tuple)) and len(got) == len(want) and all(near(g, w) for g, w in zip(got, want))
    return abs(got - want) <= 1e-6 * max(1.0, abs(want))


def between(value, least, most):
    return least - 1e-6 <= value <= most + 1e-6


def same(got, want, what):
    if not near(got, want):
        raise AssertionError(f"{what}: got {got}, expected {want}")


def expect(ok, what):
    if not ok:
        raise AssertionError(what)


# ------------------------------------------------------------------ measures of a mesh
def closed(mesh):
    """Whether every edge is shared by exactly two triangles, which run along it in opposite directions."""
    vertices, faces = mesh
    edges = collections.Counter()
    for a, b, c in faces:
        if len({a, b, c}) < 3 or not all(0 <= n < len(vertices) for n in (a, b, c)):
            return False
        edges.update([(a, b), (b, c), (c, a)])
    return bool(faces) and all(n == 1 and edges[(b, a)] == 1 for (a, b), n in edges.items())


def volume(mesh):
    """Signed, by the divergence theorem: above zero if the triangles run counterclockwise seen from outside."""
    vertices, faces = mesh
    total = 0.0
    for a, b, c in faces:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = vertices[a], vertices[b], vertices[c]
        total += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
    return total / 6


def spans(*meshes):
    """The box around the meshes: [(least, most)] along x, y and z."""
    return [(min(v[k] for m in meshes for v in m[0]), max(v[k] for m in meshes for v in m[0])) for k in range(3)]


def extent(mesh):
    return [most - least for least, most in spans(mesh)]


def middle(span):
    return (span[0] + span[1]) / 2


def solid(mesh, what):
    expect(closed(mesh), f"{what} is not closed")
    expect(volume(mesh) > 0, f"{what} is inside out or flat: its volume is {volume(mesh)}")


def pierced(mesh, point, axis):
    """Where the line through `point` along `axis` goes through a triangle: its coordinates along that axis."""
    u, v = [k for k in range(3) if k != axis]
    vertices, faces = mesh
    out = []
    for face in faces:
        a, b, c = (vertices[n] for n in face)
        # Each is twice the area of the triangle the point makes with one side, seen along the axis.
        with_ab, with_bc, with_ca = ((q[u] - p[u]) * (point[v] - p[v]) - (q[v] - p[v]) * (point[u] - p[u]) for p, q in ((a, b), (b, c), (c, a)))
        whole = with_ab + with_bc + with_ca
        if whole == 0 or min(with_ab, with_bc, with_ca) * max(with_ab, with_bc, with_ca) < 0:
            continue  # seen edge on, or the point is beside it
        if 0 in (with_ab, with_bc, with_ca):
            raise ValueError(f"the line through {point} runs along a triangle's edge: measure at another point")
        out.append((with_bc * a[axis] + with_ca * b[axis] + with_ab * c[axis]) / whole)
    return out


def over(mesh, x0, y0, x1, y1):
    """The triangles that, seen from above, cover some of the rectangle (by separating axes). One seen edge on covers nothing."""
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    out = []
    for face in mesh[1]:
        triangle = [mesh[0][n][:2] for n in face]
        axes = [(1.0, 0.0), (0.0, 1.0)]
        for (ax, ay), (bx, by) in zip(triangle, triangle[1:] + triangle[:1]):
            if length := math.hypot(bx - ax, by - ay):
                axes.append(((by - ay) / length, (ax - bx) / length))
        shared = lambda u, v: (min(max(x * u + y * v for x, y in triangle), max(x * u + y * v for x, y in corners))
                               - max(min(x * u + y * v for x, y in triangle), min(x * u + y * v for x, y in corners)))
        if all(shared(u, v) > 1e-6 for u, v in axes):
            out.append(face)
    return out


def inside(mesh, point, axis):
    return sum(1 for at in pierced(mesh, point, axis) if at > point[axis]) % 2 == 1


# ------------------------------------------------------------------ what the tests are given
# Each node in full. A test that needs another value says so: {**DOOR, "hinge": "to"}.
BOX = {"id": "box", "type": "object", "kind": "box", "label": "Blue box", "position": [2000, 3000], "size": [1000, 500, 800],
       "rotation": 0, "elevation": 0, "colour": "#3366cc", "built_in": False}
WALL = {"id": "w", "type": "wall", "from": [1000, 3000], "to": [5000, 3000], "thickness": 200}  # runs east: its left is north
NORTH_WALL = {"id": "w", "type": "wall", "from": [1000, 3000], "to": [1000, 7000], "thickness": 200}  # its left is west
ASKEW_WALL = {"id": "w", "type": "wall", "from": [1000, 2000], "to": [3400, 5200], "thickness": 200}
DOOR = {"id": "door", "type": "opening", "parent": "w", "kind": "door", "offset": 1500, "width": 900, "height": 2100, "sill": 0,
        "hinge": "from", "opens": "left"}
WINDOW = {"id": "window", "type": "opening", "parent": "w", "kind": "window", "offset": 1500, "width": 1000, "height": 1200, "sill": 900}
GAP = {"id": "gap", "type": "opening", "parent": "w", "kind": "gap", "offset": 1500, "width": 900, "height": 2100, "sill": 0}
ROOM = {"id": "kitchen", "type": "room", "name": "Kitchen", "outline": [[0, 0], [4000, 0], [4000, 3000], [0, 3000]],
        "floor_colour": "#996633"}
FLAT = {"name": "A flat", "notes": "", "ceiling_height": 2600, "wall_colour": "#336699", "nodes": []}
WALL_RGB = [0x33 / 255, 0x66 / 255, 0x99 / 255]  # FLAT's wall colour, as scene.json gives a colour
HEIGHT = 2600
WALL_VOLUME = (4000 + 200) * 200 * 2600  # half a thickness past each end


# ------------------------------------------------------------------ object_mesh
@test("O1 a plain box stands where it is put")
def _():
    mesh = scene.object_mesh(BOX)
    solid(mesh, "the box")
    same(spans(mesh), [(2000 - 1000 / 2, 2000 + 1000 / 2), (3000 - 500 / 2, 3000 + 500 / 2), (0, 800)], "it spans")
    same(volume(mesh), 1000 * 500 * 800, "its volume")


@test("O2 rotation turns it")
def _():
    mesh = scene.object_mesh({**BOX, "rotation": 90})
    solid(mesh, "the box")
    same(spans(mesh), [(2000 - 500 / 2, 2000 + 500 / 2), (3000 - 1000 / 2, 3000 + 1000 / 2), (0, 800)], "it spans")
    # Counterclockwise: a part in one corner of a square object goes a quarter turn round the middle, (x, y) to (-y, x).
    corner = {**BOX, "size": [1000, 1000, 800], "parts": [{"shape": "box", "from": [0, 0, 0], "to": [0.5, 0.5, 1]}]}

    def from_middle(obj):
        across, deep, _ = spans(scene.object_mesh(obj))
        return middle(across) - 2000, middle(deep) - 3000

    x, y = from_middle(corner)
    same([abs(x), abs(y)], [1000 / 4, 1000 / 4], "the corner part's middle, from the object's, before turning")
    same(from_middle({**corner, "rotation": 90}), (-y, x), "the corner part's middle, from the object's, turned")


@test("O3 elevation lifts it")
def _():
    mesh = scene.object_mesh({**BOX, "elevation": 900})
    solid(mesh, "the box")
    same(spans(mesh), [(2000 - 1000 / 2, 2000 + 1000 / 2), (3000 - 500 / 2, 3000 + 500 / 2), (900, 900 + 800)], "it spans")


@test("O4 parts are shares of the size")
def _():
    # Two boxes, each half the width: one the whole height, the other half of it.
    parts = [{"shape": "box", "from": [0, 0, 0], "to": [0.5, 1, 1]}, {"shape": "box", "from": [0.5, 0, 0], "to": [1, 1, 0.5]}]
    for width in (1000, 2000):
        mesh = scene.object_mesh({**BOX, "size": [width, 500, 800], "parts": parts})
        solid(mesh, f"the shape {width} wide")
        same(spans(mesh), [(2000 - width / 2, 2000 + width / 2), (3000 - 500 / 2, 3000 + 500 / 2), (0, 800)], f"{width} wide, it spans")
        same(volume(mesh), width / 2 * 500 * 800 + width / 2 * 500 * 400, f"{width} wide, its volume")
        top = [v[0] for v in mesh[0] if near(v[2], 800)]  # only the higher box reaches it
        same(max(top) - min(top), width / 2, f"{width} wide, the higher box's width")


@test("O5 a cylinder part is upright and round")
def _():
    part = {"shape": "cylinder", "centre": [0.5, 0.5], "bottom": 0, "top": 1, "radius": 0.5}
    for (width, depth), radius in (((600, 400), 0.5 * 400), ((300, 600), 0.5 * 300)):
        mesh = scene.object_mesh({**BOX, "size": [width, depth, 1000], "parts": [part]})
        solid(mesh, f"the cylinder in {width} x {depth}")
        same(spans(mesh)[2], (0, 1000), f"in {width} x {depth}, it stands from and to")
        from_axis = [math.hypot(x - 2000, y - 3000) for x, y, _ in mesh[0]]
        same(max(from_axis), radius, f"in {width} x {depth}, its furthest corner from the axis")
        # A prism on a regular polygon: `SIDES` triangles with two sides of the radius and the angle 2 pi / SIDES between them.
        same(volume(mesh), SIDES * (radius * radius * math.sin(2 * math.pi / SIDES) / 2) * 1000, f"in {width} x {depth}, its volume")


@test("O6 a ball part spans its centre plus and minus its radius")
def _():
    mesh = scene.object_mesh({**BOX, "size": [600, 400, 1000], "parts": [{"shape": "ball", "centre": [0.5, 0.5, 0.5], "radius": 0.5}]})
    radius, height = 0.5 * 400, 0.5 * 1000
    solid(mesh, "the ball")
    same(spans(mesh), [(2000 - radius, 2000 + radius), (3000 - radius, 3000 + radius), (height - radius, height + radius)], "it spans")
    furthest = max(math.dist(v, (2000, 3000, height)) for v in mesh[0])
    expect(furthest <= radius + 1e-6, f"a corner is {furthest} from the centre, more than the radius {radius}")
    expect(volume(mesh) <= 4 / 3 * math.pi * radius ** 3, f"its volume {volume(mesh)} is more than a ball's")


@test("O7 every kind in the catalogue gives a closed mesh, as large as its parts say")
def _():
    with open(os.path.join(ROOT, "apartment_server", "catalogue.json"), encoding="utf-8") as f:
        catalogue = json.load(f)
    expect(catalogue, "the catalogue is empty")
    width, depth, height = 1200, 600, 900

    def reach(part):
        """The part's shares of the size along x, y and z: [(least, most)]. A radius is a share of the smaller of width and depth."""
        if part["shape"] == "box":
            return list(zip(part["from"], part["to"]))
        r = part["radius"] * min(width, depth)
        (x, y), levels = part["centre"][:2], ((part["bottom"], part["top"]) if part["shape"] == "cylinder" else
                                             (part["centre"][2] - r / height, part["centre"][2] + r / height))
        return [(x - r / width, x + r / width), (y - r / depth, y + r / depth), levels]

    wrong = []
    for kind, entry in catalogue.items():
        try:
            mesh = scene.object_mesh({**BOX, "id": kind, "kind": kind, "label": kind, "size": [width, depth, height]})
            solid(mesh, "it")
            parts = [reach(p) for p in entry.get("parts") or [{"shape": "box", "from": [0, 0, 0], "to": [1, 1, 1]}]]
            # A share beyond 0 to 1 sticks out of the size on purpose (a bed's headboard, a tv's foot).
            shares = [(min(p[k][0] for p in parts), max(p[k][1] for p in parts)) for k in range(3)]
            want = [(2000 + (shares[0][0] - 0.5) * width, 2000 + (shares[0][1] - 0.5) * width),
                    (3000 + (shares[1][0] - 0.5) * depth, 3000 + (shares[1][1] - 0.5) * depth),
                    (shares[2][0] * height, shares[2][1] * height)]
            for (least, most), (lowest, highest), axis in zip(spans(mesh), want, "xyz"):
                expect(abs(least - lowest) < 0.01 and abs(most - highest) < 0.01,
                       f"along {axis} it spans {least:g} to {most:g}, its parts say {lowest:g} to {highest:g}")
        except Exception as e:
            wrong.append(f"{kind} ({e})")
    expect(not wrong, "; ".join(wrong))


# ------------------------------------------------------------------ wall_meshes
def in_wall(mesh, x, z):
    """Whether WALL is solid there: asked along y, across the wall, from its middle line."""
    return inside(mesh, (x, 3000, z), 1)


@test("W1 a wall without openings is a slab that runs half a thickness past each end")
def _():
    mesh, _ = scene.wall_meshes(WALL, [], HEIGHT)
    solid(mesh, "the wall")
    same(spans(mesh), [(1000 - 200 / 2, 5000 + 200 / 2), (3000 - 200 / 2, 3000 + 200 / 2), (0, 2600)], "it spans")
    same(volume(mesh), (4000 + 200) * 200 * 2600, "its volume")


@test("W2 a door leaves a hole from the floor")
def _():
    mesh, _ = scene.wall_meshes(WALL, [DOOR], HEIGHT)  # the door: x 2500 to 3400, z 0 to 2100
    solid(mesh, "the wall")
    same(volume(mesh), WALL_VOLUME - 900 * 200 * 2100, "its volume")
    expect(not in_wall(mesh, 2950.3, 7.7), "there is wall in the door, at the floor")
    expect(not in_wall(mesh, 2950.3, 2088.3), "there is wall in the door, at its top")
    expect(in_wall(mesh, 2950.3, 2411.3), "there is no wall above the door")
    expect(in_wall(mesh, 1700.3, 611.3), "there is no wall beside the door")


@test("W3 a window leaves a hole above its sill")
def _():
    mesh, _ = scene.wall_meshes(WALL, [WINDOW], HEIGHT)  # the window: x 2500 to 3500, z 900 to 2100
    solid(mesh, "the wall")
    same(volume(mesh), WALL_VOLUME - 1000 * 200 * 1200, "its volume")
    expect(in_wall(mesh, 3000.3, 411.3), "there is no wall under the sill")
    expect(not in_wall(mesh, 3000.3, 1511.3), "there is wall in the window")
    expect(in_wall(mesh, 3000.3, 2411.3), "there is no wall above the window")


@test("W4 an opening as high as the ceiling leaves no wall above it")
def _():
    mesh, _ = scene.wall_meshes(WALL, [{**GAP, "height": 2600}], HEIGHT)  # the gap: x 2500 to 3400
    solid(mesh, "the wall")
    same(volume(mesh), WALL_VOLUME - 900 * 200 * 2600, "its volume")
    same(pierced(mesh, (2950.3, 3000, 2593.7), 1), [], "the wall's faces at the top of the gap")
    expect(in_wall(mesh, 1700.3, 2593.7), "there is no wall beside the gap")


@test("W5 two openings in one wall are both left out")
def _():
    door, window = {**DOOR, "offset": 500}, {**WINDOW, "offset": 2500}  # x 1500 to 2400, and x 3500 to 4500
    mesh, _ = scene.wall_meshes(WALL, [door, window], HEIGHT)
    solid(mesh, "the wall")
    same(volume(mesh), WALL_VOLUME - 900 * 200 * 2100 - 1000 * 200 * 1200, "its volume")
    expect(not in_wall(mesh, 1950.3, 611.3), "there is wall in the door")
    expect(not in_wall(mesh, 4000.3, 1511.3), "there is wall in the window")
    expect(in_wall(mesh, 2950.3, 1511.3), "there is no wall between the two")


@test("W6 a wall that runs askew has the same volume as a straight one of its length")
def _():
    mesh, _ = scene.wall_meshes(ASKEW_WALL, [], HEIGHT)  # 2400 east and 3200 north: 4000 long, along (0.6, 0.8)
    solid(mesh, "the wall")
    same(volume(mesh), (4000 + 200) * 200 * 2600, "its volume")
    # Its corners lie 100 past each end along (0.6, 0.8) and 100 to each side along (-0.8, 0.6).
    same(spans(mesh), [(1000 - 100 * 0.6 - 100 * 0.8, 3400 + 100 * 0.6 + 100 * 0.8),
                       (2000 - 100 * 0.8 - 100 * 0.6, 5200 + 100 * 0.8 + 100 * 0.6), (0, 2600)], "it spans")


@test("W7 a window gets one pane, 20 thick, in the middle of the wall; a door and a gap get none")
def _():
    _, panes = scene.wall_meshes(WALL, [WINDOW], HEIGHT)
    same(len(panes), 1, "a window's panes")
    solid(panes[0], "the pane")
    same(spans(panes[0]), [(1000 + 1500, 1000 + 1500 + 1000), (3000 - 20 / 2, 3000 + 20 / 2), (900, 900 + 1200)], "the pane spans")
    same(volume(panes[0]), 1000 * 20 * 1200, "the pane's volume")
    same(len(scene.wall_meshes(WALL, [DOOR], HEIGHT)[1]), 0, "a door's panes")
    same(len(scene.wall_meshes(WALL, [GAP], HEIGHT)[1]), 0, "a gap's panes")
    same(len(scene.wall_meshes(WALL, [], HEIGHT)[1]), 0, "a bare wall's panes")


# ------------------------------------------------------------------ trim_meshes
# Which piece is which is told by its size alone, not by its place in the list: a lining is
# 45 long along the wall, a head 45 high, a leaf 40 thick, a sill board 30 thick.
def along(piece, axis, length):
    return near(extent(piece)[axis], length)


def linings(pieces, axis=0):
    return [p for p in pieces if along(p, axis, 45)]


def boards(pieces):
    return [p for p in pieces if along(p, 2, 30)]


def leaves(pieces):
    return [p for p in pieces if along(p, 0, 40) or along(p, 1, 40)]


def leaf(door, wall=WALL):
    found = leaves(scene.trim_meshes(wall, [door]))
    same(len(found), 1, f"leaves of a door hung at {door['hinge']}, opening {door['opens']}")
    return found[0]


@test("T1 a door has two linings, a head and one leaf: 4 pieces")
def _():
    pieces = scene.trim_meshes(WALL, [DOOR])  # the door: x 2500 to 3400
    same(len(pieces), 4, "pieces")
    for piece in pieces:
        solid(piece, "a piece")
    same(sorted(spans(p)[0] for p in linings(pieces)), [(2500, 2500 + 45), (3400 - 45, 3400)], "the linings, along the wall")
    same([spans(p)[2] for p in pieces if along(p, 2, 45)], [(2100 - 45, 2100)], "the head, in height")
    same(len(leaves(pieces)), 1, "leaves")


@test("T2 the lining stands 12 proud of the wall on each side")
def _():
    same([spans(p)[1] for p in linings(scene.trim_meshes(WALL, [DOOR]))], [(3000 - 200 / 2 - 12, 3000 + 200 / 2 + 12)] * 2, "the linings, across the wall")


@test("T3 the leaf stands at its hinge end")
def _():
    (a0, a1), (b0, b1) = (spans(leaf({**DOOR, "hinge": hinge}))[0] for hinge in ("from", "to"))
    door = 1000 + 1500 + 900 / 2  # its middle, along the wall
    # At its hinge end the leaf begins at that end's lining, and it lies in that half of the door.
    expect(between(a0, 2500, 2500 + 45) and middle((a0, a1)) < door,
           f"hung at `from`, the leaf spans {a0:g} to {a1:g} along the wall: not from the lining at 2500 to 2545, in that half of the door")
    expect(between(b1, 3400 - 45, 3400) and middle((b0, b1)) > door,
           f"hung at `to`, the leaf spans {b0:g} to {b1:g} along the wall: not from the lining at 3355 to 3400, in that half of the door")


@test("T4 the leaf stands on the side the door opens to")
def _():
    # The wall runs east, so its left is north: beyond its face at y = 3100; its right beyond the one at y = 2900.
    (a0, a1), (b0, b1) = (spans(leaf({**DOOR, "opens": opens}))[1] for opens in ("left", "right"))
    # It begins in the wall or its lining (12 proud) and reaches out on that side only.
    expect(a1 > 3100 + 12 and between(a0, 2900, 3100 + 12), f"opening left, the leaf spans y {a0:g} to {a1:g}: not from the wall out to the north")
    expect(b0 < 2900 - 12 and between(b1, 2900 - 12, 3100), f"opening right, the leaf spans y {b0:g} to {b1:g}: not from the wall out to the south")


@test("T5 the leaf is as long as the door is wide inside its linings")
def _():
    same(sorted(extent(leaf(DOOR))[:2]), [40, 900 - 2 * 45], "the leaf's thickness and length")


@test("T6 a door wider than 1300 has two leaves, one at each end: 5 pieces")
def _():
    pieces = scene.trim_meshes(WALL, [{**DOOR, "width": 1400}])  # x 2500 to 3900
    same(len(pieces), 5, "pieces of a door 1400 wide")
    found = sorted(spans(p)[0] for p in leaves(pieces))
    same(len(found), 2, "leaves of a door 1400 wide")
    (a0, a1), (b0, b1) = found
    door = 1000 + 1500 + 1400 / 2  # its middle, along the wall
    # Each begins at its end's lining and lies in that half of the door.
    expect(between(a0, 2500, 2500 + 45) and a1 <= door + 1e-6 and between(b1, 3900 - 45, 3900) and b0 >= door - 1e-6,
           f"the leaves span {a0:g} to {a1:g} and {b0:g} to {b1:g} along the wall: not one from each end's lining, each in its half")
    at_most = scene.trim_meshes(WALL, [{**DOOR, "width": 1300}])
    same([len(at_most), len(leaves(at_most))], [4, 1], "pieces and leaves of a door 1300 wide")


@test("T7 a window has a frame of four and a sill board: 5 pieces")
def _():
    pieces = scene.trim_meshes(WALL, [WINDOW])  # the window: x 2500 to 3500, z 900 to 2100
    same(len(pieces), 5, "pieces")
    for piece in pieces:
        solid(piece, "a piece")
    frame = [p for p in pieces if not along(p, 2, 30)]  # all but the sill board
    same([spans(p)[1] for p in frame], [(3000 - 70 / 2, 3000 + 70 / 2)] * 4, "the frame's four pieces, across the wall")
    same(sorted(spans(p)[0] for p in frame if along(p, 0, 45)), [(2500, 2500 + 45), (3500 - 45, 3500)], "the frame's two uprights, along the wall")
    same(sorted(spans(p)[2] for p in frame if along(p, 2, 45)), [(900, 900 + 45), (2100 - 45, 2100)], "the frame's two rails, in height")
    (x0, x1), _, (z0, z1) = spans(*frame)
    same([(x0, x1), (z0, z1)], [(2500, 2500 + 1000), (900, 900 + 1200)], "the frame, along the wall and in height")
    # The board lies under the opening, 40 past its ends and 40 past the wall's faces.
    same([spans(p) for p in boards(pieces)],
         [[(2500 - 40, 3500 + 40), (3000 - 200 / 2 - 40, 3000 + 200 / 2 + 40), (900 - 30, 900)]], "the sill board spans")


def posts(pieces, at):
    """The upright pieces in the middle of an opening, by its place along a wall that runs east."""
    return [p for p in pieces if near(middle(spans(p)[0]), at) and extent(p)[2] > extent(p)[0]]


@test("T8 a window wider than 1000 has a post in the middle: 6 pieces")
def _():
    pieces = scene.trim_meshes(WALL, [{**WINDOW, "width": 1200}])  # x 2500 to 3700
    same(len(pieces), 6, "pieces of a window 1200 wide")
    same(len(posts(pieces, 1000 + 1500 + 1200 / 2)), 1, "posts of a window 1200 wide")
    at_most = scene.trim_meshes(WALL, [WINDOW])
    same([len(at_most), len(posts(at_most, 1000 + 1500 + 1000 / 2))], [5, 0], "pieces and posts of a window 1000 wide")


@test("T9 a window from the floor has no sill board")
def _():
    pieces = scene.trim_meshes(WALL, [{**WINDOW, "sill": 0}])
    same(len(pieces), 4, "pieces")
    same(len(boards(pieces)), 0, "sill boards")
    same(spans(*pieces)[2], (0, 1200), "the pieces together, in height")


@test("T10 a gap has nothing")
def _():
    same(len(scene.trim_meshes(WALL, [GAP])), 0, "pieces")


@test("T11 the pieces follow the wall's direction")
def _():
    pieces = scene.trim_meshes(NORTH_WALL, [DOOR])  # the door: y 4500 to 5400, in a wall along x = 1000
    same(len(pieces), 4, "pieces")
    along_y = sorted((spans(p) for p in linings(pieces, axis=1)), key=lambda s: s[1])
    same([s[1] for s in along_y], [(3000 + 1500, 3000 + 1500 + 45), (3000 + 1500 + 900 - 45, 3000 + 1500 + 900)], "the linings, along the wall")
    same([s[0] for s in along_y], [(1000 - 200 / 2 - 12, 1000 + 200 / 2 + 12)] * 2, "the linings, across the wall")
    same(spans(*pieces)[1], (3000 + 1500, 3000 + 1500 + 900), "the pieces together, along the wall")
    heads = [extent(p) for p in pieces if along(p, 2, 45)]
    expect(len(heads) == 1 and heads[0][1] > heads[0][0], f"the head is not one piece that lies along y: {heads}")
    x0, x1 = spans(leaf(DOOR, NORTH_WALL))[0]  # it opens left: west of a wall that runs north
    expect(x0 < 900 - 12 and between(x1, 900 - 12, 1100), f"opening left, the leaf spans x {x0:g} to {x1:g}: not from the wall out to the west")


# ------------------------------------------------------------------ slab_mesh
RECTANGLE = [[1000, 2000], [5000, 2000], [5000, 5000], [1000, 5000]]  # counterclockwise


@test("S1 a rectangle's slab has the outline's area times its thickness, between the two heights given")
def _():
    mesh = scene.slab_mesh(RECTANGLE, -100, 0)
    solid(mesh, "the slab")
    same(spans(mesh), [(1000, 5000), (2000, 5000), (-100, 0)], "it spans")
    same(volume(mesh), 4000 * 3000 * 100, "its volume")


@test("S2 an outline given clockwise comes out the same, right side out")
def _():
    mesh = scene.slab_mesh(RECTANGLE[::-1], -100, 0)
    solid(mesh, "the slab")
    same(spans(mesh), [(1000, 5000), (2000, 5000), (-100, 0)], "it spans")
    same(volume(mesh), 4000 * 3000 * 100, "its volume")


@test("S3 an L-shaped outline has the L's area times the thickness, and no triangle covers the corner that is cut out")
def _():
    # 4000 x 3000 without its north-east corner, 2000 x 1000.
    mesh = scene.slab_mesh([[0, 0], [4000, 0], [4000, 2000], [2000, 2000], [2000, 3000], [0, 3000]], -100, 0)
    solid(mesh, "the slab")
    same(volume(mesh), (4000 * 3000 - 2000 * 1000) * 100, "its volume")
    same(over(mesh, 2000, 2000, 4000, 3000), [], "the triangles over the corner that is cut out")
    expect(inside(mesh, (1000.3, 511.7, -50), 2), "there is no slab in the L")
    expect(inside(mesh, (1000.3, 2511.7, -50), 2), "there is no slab in the L's north arm")


# ------------------------------------------------------------------ build
def built(flat):
    """What build wrote as scene.json."""
    with tempfile.TemporaryDirectory() as folder:
        scene.build(flat, folder)
        with open(os.path.join(folder, "scene.json"), encoding="utf-8") as f:
            return json.load(f)


def thing(written, label):
    found = [o for o in written["objects"] if o["label"] == label]
    same(len(found), 1, f"things labelled {label!r} among {[o['label'] for o in written['objects']]}")
    return found[0]


def refused(flat):
    """Passes if build refuses the flat and says why."""
    try:
        built(flat)
    except RuntimeError as e:
        expect(str(e).strip(), "it is refused without a reason")
    else:
        raise AssertionError("it is not refused")


@test("B1 a room gives a floor in its floor colour and a ceiling in the wall colour, only the ceiling marked so")
def _():
    written = built({**FLAT, "nodes": [ROOM]})
    floor, ceiling = thing(written, "Floor Kitchen"), thing(written, "Ceiling Kitchen")
    same(floor["color"], [0x99 / 255, 0x66 / 255, 0x33 / 255], "the floor's colour")
    same(ceiling["color"], WALL_RGB, "the ceiling's colour")
    expect(ceiling.get("ceiling") is True, f"the ceiling's mark is {ceiling.get('ceiling')!r}")
    expect(not floor.get("ceiling"), f"the floor is marked as a ceiling: {floor.get('ceiling')!r}")


@test("B2 a wall takes the flat's wall colour unless it has its own")
def _():
    brick = {"id": "brick", "type": "wall", "from": [1000, 6000], "to": [5000, 6000], "thickness": 200, "colour": "#aa5533"}
    written = built({**FLAT, "nodes": [WALL, brick]})
    same(thing(written, "Wall w")["color"], WALL_RGB, "the plain wall's colour")
    same(thing(written, "Wall brick")["color"], [0xaa / 255, 0x55 / 255, 0x33 / 255], "the brick wall's colour")


@test("B3 a window gives a thing of material glass, marked as daylight")
def _():
    written = built({**FLAT, "nodes": [WALL, WINDOW]})
    glass = [o for o in written["objects"] if o["material"] == "glass"]
    same(len(glass), 1, "things of glass")
    expect(glass[0].get("daylight") is True, f"the pane's daylight mark is {glass[0].get('daylight')!r}")
    without = [o["label"] for o in built({**FLAT, "nodes": [WALL]})["objects"] if o["material"] == "glass"]
    same(len(without), 0, f"things of glass without a window ({without})")


@test("B4 a wall with a door or window gives one thing for its doors and frames, in the trim colour or else the wall colour")
def _():
    flat = {**FLAT, "nodes": [WALL, DOOR]}
    same(thing(built({**flat, "trim_colour": "#112233"}), "Doors and frames w")["color"], [0x11 / 255, 0x22 / 255, 0x33 / 255],
         "a door's, in a flat with a trim colour")
    same(thing(built({**flat, "nodes": [WALL, WINDOW]}), "Doors and frames w")["color"], WALL_RGB,
         "a window's, in a flat without a trim colour")
    thing(built({**flat, "nodes": [WALL, {**DOOR, "offset": 500}, {**WINDOW, "offset": 2500}]}), "Doors and frames w")  # one, not two
    bare = [o["label"] for o in built({**flat, "trim_colour": "#112233", "nodes": [WALL]})["objects"]]
    expect(not any(label.startswith("Doors and frames") for label in bare), f"a bare wall gives {bare}")


@test("B5 an object is listed under its label, in its colour")
def _():
    written = built({**FLAT, "nodes": [BOX]})
    same(thing(written, "Blue box")["color"], [0x33 / 255, 0x66 / 255, 0xcc / 255], "its colour")


@test("B6 the walk starts in the first room's middle, 1600 above the floor, looking towards the flat's middle")
def _():
    def looks(camera):
        """Its direction over the floor, one long."""
        dx, dy = camera["target"][0] - camera["origin"][0], camera["target"][1] - camera["origin"][1]
        return dx / math.hypot(dx, dy), dy / math.hypot(dx, dy)

    # The first room's middle is (2000, 1500); with a longer room east of it, the flat's is east of that.
    hall = {"id": "hall", "type": "room", "name": "Hall", "outline": [[4000, 0], [10000, 0], [10000, 3000], [4000, 3000]],
            "floor_colour": "#996633"}
    two = built({**FLAT, "nodes": [ROOM, hall]})["camera"]
    same(two["origin"], [2000 / 1000, 1500 / 1000, 1600 / 1000], "with two rooms, it starts at")
    same(looks(two), (1, 0), "with two rooms, it looks")
    # The first room is the one named first: from the hall's middle, (7000, 1500), the flat's is west.
    turned = built({**FLAT, "nodes": [hall, ROOM]})["camera"]
    same(turned["origin"], [7000 / 1000, 1500 / 1000, 1600 / 1000], "with the hall first, it starts at")
    same(looks(turned), (-1, 0), "with the hall first, it looks")
    one = built({**FLAT, "nodes": [ROOM]})["camera"]
    same(one["origin"], [2000 / 1000, 1500 / 1000, 1600 / 1000], "with one room, it starts at")
    same(looks(one), (0, 1), "with one room, it looks")


@test("B7 a flat with nothing in it is refused, with the reason")
def _():
    refused(FLAT)


@test("B8 a number too large to show is refused, with the reason")
def _():
    refused({**FLAT, "nodes": [{**BOX, "size": [1e200, 500, 800]}]})


print(f"\n{len(failures)} failed" if failures else "\nall passed")
sys.exit(1 if failures else 0)
