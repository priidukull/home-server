"""Checks apartment_server: the flat's rules, its scene folder, and the two links
(the page and the connector, driven by a real MCP client) over HTTP.

    pixi run python tests/test_apartment_server.py      # about a minute; exits 0 when it passes
"""

import asyncio, hashlib, json, os, re, subprocess, sys, tempfile, time, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from apartment_server import layout, plan, scene  # noqa: E402
from apartment_server import server as server_module  # noqa: E402
from mcp import ClientSession  # noqa: E402
from mcp.client.streamable_http import streamablehttp_client  # noqa: E402

failures = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        failures.append(what)


def refused(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except layout.LayoutError:
        return True
    return False


with open(os.path.join(ROOT, "apartment_server", "sample_apartment.json"), encoding="utf-8") as f:
    raw = json.load(f)
apt = layout.check(raw)
CHAIR, BROWN = [450, 480, 850], "#5b4a3a"  # a size and a colour for what the checks add
# what the scene shows of the flat's shell: 4 floors, 4 ceilings, 7 walls, 3 panes, and the doors and frames of each wall that has some
SHELL = 4 + 4 + 7 + 3 + len({o["parent"] for o in layout.nodes(apt, "opening") if o["kind"] != "gap"})
obj = lambda home, i: layout.find(home, "object", i)
number = lambda home, type: len(layout.nodes(home, type))
ids = lambda found: [n["id"] for n in found]

# ---- the rules: warnings, not refusals
check(layout.warnings(apt) == [], "the sample flat has nothing to warn about")
check(layout.room_of(apt, [1400, 3780]) == "living", "the sofa's place is in the living room")
moved = layout.change(apt, "object", "sofa", position=[1400, 2700])
check(layout.warnings(moved, only="sofa") == ["sofa and coffee-table overlap"], "a sofa moved onto the coffee table overlaps it (the rug does not count)")
check(obj(apt, "sofa")["position"] == [1400, 3780], "an edit leaves the flat it was given alone")
check(any("through wall hall-wall" in w for w in layout.warnings(layout.change(apt, "object", "sofa", position=[1400, 4300]))),
      "a sofa on a wall's line goes through the wall")
check(layout.warnings(layout.change(apt, "object", "plant", position=[3450, 4300], size=[300, 300, 1300]), only="plant") == [],
      "a plant standing in the wall's open gap goes through nothing")
check(any("door bedroom-door" in w for w in layout.warnings(layout.change(apt, "object", "plant", position=[5300, 5300]))),
      "a plant behind the bedroom door is in its way")
out = layout.change(apt, "object", "sofa", position=[90000, 1000])
check(layout.warnings(out, only="sofa") == ["sofa is not inside any room"], "an object far outside the flat is allowed, with a warning")
tall = layout.change(apt, "object", "sofa", size=[2000, 900, 9000])
check(any("ceiling" in w for w in layout.warnings(tall, only="sofa")), "an object taller than the room is allowed, with a warning")
check(obj(layout.change(apt, "object", "sofa", size=[1, 20000, 0.5]), "sofa")["size"] == [1, 20000, 0.5], "an object may be any size above zero")
ODD = "<script>alert(1)</script> & \"quotes\" \x00\n 🙂 " + "x" * 500
check(obj(layout.change(apt, "object", "sofa", label=ODD), "sofa")["label"] == ODD, "a label is any text, kept as given")
check(layout.find(layout.change(apt, "room", "hall", name=ODD), "room", "hall")["name"] == ODD, "and so is a room's name")
many = apt
for n in range(200):
    many, last = layout.add_object(many, "box", [2000, 2000], [500, 500, 500], "#b0b0b0")
check(last == "box-200" and number(many, "object") == number(apt, "object") + 200, "200 more objects are added, each with its own id")
two, oid = layout.add_object(layout.add_object(apt, "chair", [2000, 2000], CHAIR, BROWN)[0], "chair", [2600, 2000], CHAIR, BROWN)
check(oid == "chair-2" and number(two, "object") == number(apt, "object") + 2, "a second chair gets the id chair-2")
front = layout.footprint({"position": [0, 0], "size": [2000, 900], "rotation": 270})
check(max(abs(a - b) for p, q in zip(front[:2], ([-450, 1000], [-450, -1000])) for a, b in zip(p, q)) < 1e-6,
      "at rotation 270 an object's front faces west")

# ---- the tree: a node is placed in its parent's frame and removed with its parent
tv = layout.placed(apt, obj(apt, "tv"))
check(obj(apt, "tv")["parent"] == "tv-cabinet" and obj(apt, "tv")["position"] == [0, 0] and (tv["position"], tv["rotation"], tv["elevation"]) == ([1400, 350], 180, 500),
      "the TV is attached to its cabinet, and stands in its middle, turned as it is, on its top")
shifted = layout.change(apt, "object", "tv-cabinet", position=[3000, 350], rotation=90)
tv = layout.placed(shifted, obj(shifted, "tv"))
check((tv["position"], tv["rotation"], tv["on"]) == ([3000, 350], 90, ["tv-cabinet"]), "an attached object moves and turns with what it is attached to")
sunk = layout.change(apt, "object", "tv", elevation=300)
loose = layout.attach(sunk, "tv", None)
check(layout.warnings(sunk) == [] and layout.warnings(loose) == ["tv-cabinet and tv overlap"] and obj(loose, "tv")["position"] == [1400, 350] and "parent" not in obj(loose, "tv"),
      "an object overlapping the one it is attached to is not warned about; taken off it, it stays in place and is")
held = layout.attach(apt, "plant", "tv")
moved = layout.attach(apt, "plant", "tv-cabinet", position=[None, 100], elevation=500)
check((obj(moved, "plant")["position"][1], obj(moved, "plant")["elevation"], obj(moved, "plant")["position"][0]) == (100, 500, obj(layout.attach(apt, "plant", "tv-cabinet"), "plant")["position"][0]),
      "values given with an attachment are in the new parent's frame, and what is not given stays")
plant = layout.placed(held, obj(held, "plant"))
check(obj(held, "plant")["elevation"] == -500 and max(abs(a - b) for a, b in zip(plant["position"], [420, 1000])) < 1e-6
      and (plant["rotation"], plant["elevation"], plant["on"]) == (0, 0, ["tv", "tv-cabinet"]), "an object given another parent stays where it stands")
check(refused(layout.change, apt, "object", "tv-cabinet", parent="tv") and refused(layout.change, apt, "object", "sofa", parent="sofa"),
      "an object attached to itself, also through another, is refused")
check(refused(layout.change, apt, "object", "sofa", parent="south") and refused(layout.change, apt, "opening", "front-door", parent="sofa")
      and refused(layout.change, apt, "opening", "front-door", parent="") and refused(layout.change, apt, "object", "sofa", parent="attic")
      and refused(layout.change, apt, "object", "sofa", parent=["tv"]), "a parent of the wrong type, or one that does not exist, is refused")
fewer, gone = layout.remove(apt, "object", "tv-cabinet")
check(ids(gone) == ["tv-cabinet", "tv"] and number(fewer, "object") == number(apt, "object") - 2, "a removed object takes what is attached to it, and both are given back")
check(refused(layout.find, apt, "wall", "sofa") and refused(layout.change, apt, "wall", "sofa", thickness=100) and refused(layout.remove, apt, "room", "south"),
      "an id is refused where a node of another type is asked for")
check(refused(layout.check, {**raw, "nodes": raw["nodes"] + [{"id": "sofa", "type": "wall", "from": [0, 0], "to": [0, 900], "thickness": 100}]})
      and refused(layout.check, {**raw, "nodes": raw["nodes"] + [{"id": "attic", "type": "loft"}]}),
      "an id is unique among all nodes, and a type is one of the four")

# ---- built-in features and structure: marked, and edited like anything else
old = layout.check({**apt, "nodes": [{**n, "colour": "#9c5a45"} if n["id"] == "east" else n for n in apt["nodes"]]
                    + [{"id": "radiator", "type": "object", "kind": "radiator", "position": [7775, 4000],
                        "rotation": 270, "built_in": True, "size": [1000, 200, 700], "colour": "#e8e6e1"}]})
check(obj(old, "radiator")["built_in"] is True and obj(apt, "sofa")["built_in"] is False,
      "an object marked built_in is a feature of the flat; furniture is not")
with_fire, fid = layout.add_object(old, "fireplace", [7700, 3000], [1300, 400, 1250], "#d9d3c8")
check(obj(with_fire, fid)["built_in"] is True, "an added fireplace is built in unless said otherwise")
moved = layout.change(old, "object", "radiator", position=[7000, 4000])
check(obj(moved, "radiator")["position"] == [7000, 4000] and number(layout.remove(old, "object", "radiator")[0], "object") == number(apt, "object"),
      "a built-in object can be moved and removed")
check(layout.find(layout.change_flat(old, wall_colour="#ffffff"), "wall", "east")["colour"] == "#9c5a45", "a wall with its own colour keeps it when the walls are recoloured")
info = layout.describe(old)
told = {n["id"]: n for n in info["nodes"]}
check("built_in" in info["structure"] and told["radiator"]["built_in"] is True and (told["front-door"]["offset"], told["south"]["length"]) == (4000, 8000)
      and info["spans_x"] == [-125, 8125] and (told["tv"]["room"], told["tv"]["stands"]["position"], "stands" in told["sofa"]) == ("living", [1400, 350], False)
      and ids(info["nodes"]) == ids(old["nodes"]),
      "the description says what is structure, and gives every node with what follows from it: a wall's length, where an attached object stands")

walled, wid = layout.add(apt, "wall", {"from": [4800, 3000], "to": [8000, 3000], "thickness": 100})
check(wid == "wall" and number(walled, "wall") == 8 and any("bed goes through wall wall" == w for w in layout.warnings(walled)),
      "a wall can be added, and the bed it runs through is warned about")
longer = layout.change(apt, "wall", "hall-wall", to=[5500, 4300], thickness=200)
check(layout.find(longer, "wall", "hall-wall") == {"id": "hall-wall", "type": "wall", "from": [0, 4300], "to": [5500, 4300], "thickness": 200},
      "a wall can be lengthened and thickened")
less, gone = layout.remove(apt, "wall", "south")
check(number(less, "wall") == 6 and ids(gone) == ["south", "living-window", "bedroom-window"] and number(less, "opening") == 5,
      "a removed wall takes its openings with it, and all are given back")
door = layout.change(apt, "opening", "bedroom-door", offset=1000)
check(layout.find(door, "opening", "bedroom-door")["offset"] == 1000 and any("door bedroom-door" in w for w in layout.warnings(door)),
      "a door can be moved along its wall, and what then stands in its way is warned about")
check(layout.find(layout.change(apt, "opening", "bedroom-door", parent="hall-wall", offset=500, kind="gap"), "opening", "bedroom-door")["parent"] == "hall-wall",
      "an opening can go to another wall and become a gap")
opened, oid = layout.add(apt, "opening", {"parent": "east", "kind": "window", "offset": 1000, "width": 1200, "height": 1400, "sill": 800})
check(oid == "window" and number(opened, "opening") == 8 and number(layout.remove(opened, "opening", "window")[0], "opening") == 7,
      "an opening can be added and removed")
roomy, rid = layout.add(apt, "room", {"name": "Balcony", "outline": [[0, -1500], [3000, -1500], [3000, 0], [0, 0]], "floor_colour": "#c9b08a"})
check(rid == "room" and layout.room_of(roomy, [1000, -700]) == "room", "a room can be added")
smaller = layout.change(apt, "room", "living", outline=[[0, 0], [4800, 0], [4800, 3000], [0, 3000]], name="Lounge")
check(layout.find(smaller, "room", "living")["name"] == "Lounge" and "sofa is not inside any room" in layout.warnings(smaller),
      "a room's outline and name can change, and the sofa left outside every room is warned about")
check("bed is not inside any room" in layout.warnings(layout.remove(apt, "room", "bedroom")[0]), "a room can be removed")
check(layout.change_flat(apt, ceiling_height=3200)["ceiling_height"] == 3200, "the ceiling height can change")
bare = layout.check({**apt, "nodes": layout.nodes(apt, "object")})
check(number(bare, "object") == number(apt, "object") and len(layout.warnings(bare)) >= number(apt, "object") - 1, "a flat may lose every wall and room")

# ---- what cannot be built is refused, with a reason to act on
check(refused(layout.change, apt, "object", "sofa", colour="red"), "a colour that is not #rrggbb is refused")
check(refused(layout.change, apt, "object", "sofa", label=5), "a label that is not text is refused")
check(refused(layout.change, apt, "object", "no-such", rotation=90), "an unknown object id is refused")
check(refused(layout.add_object, apt, "piano", [1000, 1000], CHAIR, BROWN), "an unknown kind is refused")
check(refused(layout.add_object, apt, "box", [float("nan"), 1000], CHAIR, BROWN), "a position that is not a number is refused")
without = lambda node_id, key: {**raw, "nodes": [{k: v for k, v in n.items() if k != key} if n["id"] == node_id else n for n in raw["nodes"]]}
check(all(refused(layout.check, without(*gap)) for gap in (("sofa", "size"), ("sofa", "colour"), ("south", "thickness"), ("living", "floor_colour")))
      and refused(layout.check, {k: v for k, v in raw.items() if k != "wall_colour"}) and refused(layout.check, {k: v for k, v in raw.items() if k != "ceiling_height"}),
      "a flat without an object's size or colour, a wall's thickness, a floor's colour, the walls' colour or the ceiling height is refused: none is guessed")
PIANO = [{"shape": "box", "from": [0, 0.3, 0], "to": [1, 1, 1]}, {"shape": "box", "from": [1, 0.3, 0.6], "to": [0, 0, 0.5]},
         {"shape": "cylinder", "centre": [0.5, 0.15], "bottom": 0, "top": 0.5, "radius": 0.05},
         {"shape": "ball", "centre": [0.5, 0.65, 1.1], "radius": 0.1}]
with_piano, pid = layout.add_object(apt, "box", [2000, 2000], [1500, 600, 1200], BROWN, "Piano", parts=PIANO)
piano = obj(with_piano, pid)
check(len(piano["parts"]) == 4 and piano["parts"][1] == {"shape": "box", "from": [0, 0, 0.5], "to": [1, 0.3, 0.6]},
      "an object may have a shape of its own: boxes, cylinders and balls, a box given either way round")
check("parts" not in obj(layout.change(with_piano, "object", pid, parts=[]), pid) and "parts" not in obj(apt, "sofa"),
      "without parts, or with an empty list, an object has its kind's shape")
for bad, why in (([{"shape": "cone"}], "a shape that is not on the list"), ("box", "parts that are not a list"),
                 ([{"shape": "box", "from": [0, 0, 0], "to": [1, 1, 0]}], "a box without a height"),
                 ([{"shape": "box", "from": [0, 0], "to": [1, 1, 1]}], "a box with a corner of two numbers"),
                 ([{"shape": "cylinder", "centre": [0.5, 0.5], "bottom": 0.2, "top": 0.2, "radius": 0.1}], "a cylinder without a height"),
                 ([{"shape": "ball", "centre": [0.5, 0.5, 0.5], "radius": 0}], "a ball of radius zero"),
                 ([{"shape": "ball", "centre": [0.5, 0.5, "/etc/passwd"], "radius": 1}], "a path where a number belongs")):
    check(refused(layout.change, apt, "object", "sofa", parts=bad), f"{why} is refused")
check(refused(layout.change, apt, "object", "sofa", size=[2000, 0, 800]) and refused(layout.change, apt, "object", "sofa", size=[2000, -5, 800])
      and refused(layout.change, apt, "object", "sofa", size=[2000, float("inf"), 800]), "a size of zero, below zero or without end is refused")
check(refused(layout.change, apt, "wall", "south", to=[0, 0]), "a wall without length is refused")
check(refused(layout.change, apt, "wall", "south", thickness=0), "a wall without thickness is refused")
check(refused(layout.change_flat, apt, ceiling_height=0), "a ceiling at height zero is refused")
check(refused(layout.check, {k: v for k, v in raw.items() if k != "name"}) and refused(layout.check, {**raw, "name": " "}) and refused(layout.check, {**raw, "name": 42}),
      "a flat without a name, with an empty one or with one that is not text is refused")
check(refused(layout.change, apt, "room", "hall", outline=[[0, 0], [1000, 1000], [2000, 2000]]), "a room without an area is refused")
check(refused(layout.change, apt, "room", "hall", outline=[[0, 0], [1000, 1000]]), "a room of two corners is refused")
check(refused(layout.add, apt, "opening", {"parent": "attic", "kind": "door", "offset": 0, "width": 800, "height": 2000}), "an opening in a wall that does not exist is refused")
check(refused(layout.change, apt, "opening", "front-door", kind="hatch"), "an opening of an unknown kind is refused")
check(refused(layout.change, apt, "opening", "front-door", width=0), "an opening without width is refused")
for what, edit in (("an opening wider than what is left of its wall", lambda: layout.change(apt, "opening", "front-door", width=5000)),
                   ("an opening before its wall's start", lambda: layout.change(apt, "opening", "front-door", offset=-10)),
                   ("a wall shortened to less than its openings", lambda: layout.change(apt, "wall", "south", to=[3000, 0])),
                   ("a ceiling lower than a door", lambda: layout.change_flat(apt, ceiling_height=2000))):
    try:
        edit()
        reason = ""
    except layout.LayoutError as e:
        reason = str(e)
    check("does not fit in wall" in reason and "first" in reason, f"{what} is refused, naming the opening and what to do: {reason[:60]}")

# ---- the scene folder
def box_of(mesh):
    """(xmin, xmax, ymin, ymax, zmin, zmax) of a mesh."""
    return tuple(f(v[i] for v in mesh[0]) for i in range(3) for f in (min, max))


def volume(mesh):
    """A closed mesh's volume; above zero if its triangles run counterclockwise seen from outside."""
    total = 0.0
    for a, b, c in ((mesh[0][i] for i in face) for face in mesh[1]):
        total += a[0] * (b[1] * c[2] - b[2] * c[1]) + a[1] * (b[2] * c[0] - b[0] * c[2]) + a[2] * (b[0] * c[1] - b[1] * c[0])
    return total / 6


def closed(mesh):
    """Whether every edge of the mesh joins two triangles that run the same way round."""
    edges = [(f[i], f[(i + 1) % 3]) for f in mesh[1] for i in range(3)]
    return len(set(edges)) == len(edges) and all((b, a) in set(edges) for a, b in edges)


with tempfile.TemporaryDirectory() as tmp:
    folder = os.path.join(tmp, "scene")
    named = layout.change(layout.change({**apt, "name": "Flat <b>& co</b>"}, "object", "sofa", label="Glass mirror <i>sofa</i> \x00\n🙂"),
                          "object", "tv", label="")
    scene.build(named, folder)
    with open(os.path.join(folder, "scene.json"), encoding="utf-8") as f:
        built = json.load(f)
    count = SHELL + len(layout.nodes(apt, "object"))
    check(len(built["objects"]) == count and all(os.path.isfile(os.path.join(folder, o["ply"])) for o in built["objects"]),
          "the scene folder has each floor, ceiling, wall, window pane, wall's doors and frames, and object, with its mesh")
    by_label = {o["label"]: o for o in built["objects"]}
    sofa = next((o for o in built["objects"] if "sofa" in o["label"]), {})
    check(built["document"] == "Flat <b>& co</b>" and sofa.get("material") == "matte",
          "the scene carries the flat's name, and a label's words do not make its object glass or a mirror")
    check(sofa.get("label") == "Glass mirror <i>sofa</i> \x00\n🙂" and "" in by_label, "a label is in the scene exactly as typed, also an empty one")
    check(sum(o["material"] == "glass" for o in built["objects"]) == 3 and [round(c * 255) for c in sofa["color"]] == [0x8a, 0x8f, 0x98],
          "only the three window panes are glass, and an object has its colour")
    with open(os.path.join(folder, sofa["ply"]), "rb") as f:
        ply = f.read()
    head, _, body = ply.partition(b"end_header\n")
    import struct
    sofa_mesh = scene.object_mesh(layout.placed(apt, obj(apt, "sofa")))
    check(f"element vertex {len(sofa_mesh[0])}\n".encode() in head and f"element face {len(sofa_mesh[1])}\n".encode() in head
          and len(body) == 12 * len(sofa_mesh[0]) + 13 * len(sofa_mesh[1])
          and max(abs(a * 1000 - b) for a, b in zip(struct.unpack("<3f", body[:12]), sofa_mesh[0][0])) < 0.01,
          "a mesh file is a binary PLY of the object's corners in metres and its triangles")
    empty = layout.check({**apt, "nodes": []})
    try:
        scene.build(empty, folder)
        failed = False
    except RuntimeError:
        failed = True
    scene.build(named, folder)
    check(failed and os.path.isfile(os.path.join(folder, "scene.json")), "a flat with nothing to show can't be built, and the next build works again")
    cam = built["camera"]
    check(layout.room_of(apt, [cam["origin"][0] * 1000, cam["origin"][1] * 1000]) == "living" and abs(cam["origin"][2] - 1.6) < 1e-6
          and abs(cam["target"][2] - 1.6) < 1e-3, "the scene's camera stands in the first room at eye height, looking level")
    check(max(abs(a - b) for a, b in zip(box_of(sofa_mesh), (400, 2400, 3330, 4230, 0, 800))) < 0.01 and closed(sofa_mesh) and volume(sofa_mesh) > 0,
          "the sofa is where the layout puts it, as a closed mesh")
    wall, panes = scene.wall_meshes(layout.find(apt, "wall", "south"), layout.nodes(apt, "opening", "south"), apt["ceiling_height"])
    solid = (8000 + 250) * 250 * 2600 - 250 * 1400 * (2000 + 1400)
    check(abs(volume(wall) - solid) < 1 and closed(wall) and len(panes) == 2 and all(closed(p) for p in panes),
          "the south wall has its two windows left out, each with a pane")
    flags = {o["label"]: o for o in built["objects"]}
    check(flags["Ceiling Bedroom"].get("ceiling") is True and all(o.get("daylight") is True for o in built["objects"] if o["material"] == "glass")
          and "ceiling" not in flags["Floor Bedroom"], "a ceiling and a pane are marked for the page: one shows only to a walker, the other lets light in")
    door = layout.find(apt, "opening", "bedroom-door")
    wall_of = layout.find(apt, "wall", door["parent"])
    hung = [box_of(m) for m in scene.trim_meshes(wall_of, [door])]
    other = [box_of(m) for m in scene.trim_meshes(wall_of, [{**door, "hinge": "to", "opens": "right"}])]
    leaf, leaf2 = hung[-1], other[-1]  # the wall runs north along x = 4800, the door from y 4900 to 5700
    check(len(hung) == 4 and door["hinge"] == "from" and door["opens"] == "left"
          and abs(leaf[2] - 4945) < 0.01 and abs(leaf[3] - 4985) < 0.01 and leaf[1] < 4800 - 59 and abs(leaf[1] - leaf[0] - 710) < 0.01
          and abs(leaf2[3] - 5655) < 0.01 and leaf2[0] > 4800 + 59,
          "a door has a lining and a leaf that stands open at its hinge end, on the side it opens to")
    wide = scene.trim_meshes(wall_of, [{**door, "width": 1600}])
    sash = scene.trim_meshes(layout.find(apt, "wall", "south"), [layout.find(apt, "opening", "living-window")])
    check(len(wide) == 5 and len(sash) == 6 and scene.trim_meshes(layout.find(apt, "wall", "hall-wall"), layout.nodes(apt, "opening", "hall-wall")) == [],
          "a wide door has two leaves, a wide window a frame, a post and a sill board, a gap nothing")
    check(refused(layout.change, apt, "opening", "bedroom-door", hinge="top") and "hinge" not in layout.find(apt, "opening", "living-window")
          and layout.change_flat(apt, trim_colour="#FFFFFF")["trim_colour"] == "#ffffff" and "trim_colour" not in apt,
          "a door's hinge is one of two ends, a window has none, and the flat's trim colour is its own or the walls'")
    askew, _ = scene.wall_meshes({"id": "w", "type": "wall", "from": [1000, 1000], "to": [4000, 5000], "thickness": 200},
                                 [{"id": "d", "type": "opening", "parent": "w", "kind": "door", "offset": 1000, "width": 900, "height": 2100, "sill": 0}], 2600)
    check(abs(volume(askew) - ((5000 + 200) * 200 * 2600 - 900 * 200 * 2100)) < 1 and closed(askew), "so has a wall that runs askew, with a door")
    ell = {"id": "l", "type": "room", "name": "L", "floor_colour": BROWN,
           "outline": [[0, 0], [0, 3000], [1000, 3000], [1000, 1000], [4000, 1000], [4000, 0]]}  # an L, given clockwise
    floors = [scene.slab_mesh(r["outline"], -100, 0) for r in layout.nodes(apt, "room") + [ell]]
    check(all(closed(f) and abs(volume(f) - layout.area(r["outline"]) * 100) < 1 for f, r in zip(floors, layout.nodes(apt, "room") + [ell])),
          "a floor is a slab under its room's outline, also under an outline with an inside corner")
    before = open(os.path.join(folder, "scene.json"), encoding="utf-8").read()
    try:
        scene.build(layout.change(apt, "object", "sofa", size=[1e200, 1e200, 1e200]), folder)
        reason = ""
    except RuntimeError as e:
        reason = str(e)
    check(reason and open(os.path.join(folder, "scene.json"), encoding="utf-8").read() == before and os.listdir(tmp) == ["scene"],
          f"a flat too large to show raises its reason and leaves the scene as it was: {reason[:40]}")
    tv = box_of(scene.object_mesh(layout.placed(shifted, obj(shifted, "tv"))))
    check(max(abs(a - b) for a, b in zip((tv[0], tv[1], tv[3] - tv[2], tv[4]), (2940, 3060, 1250, 500))) < 0.01,  # its stand is 120 mm deep
          "the TV is built where its moved and turned cabinet carries it")
    scene.build(less, folder)
    with open(os.path.join(folder, "scene.json"), encoding="utf-8") as f:
        check(len(json.load(f)["objects"]) == count - 4, "without the south wall the scene has one wall, two panes and their frames less")
    check(len([d for d in os.listdir(folder) if d.startswith("meshes-")]) == 1, "the scene folder keeps only the meshes of its last build")
    shape = scene.object_mesh(piano)
    box = box_of(shape)
    check(len(layout.parts_of(piano)) == 4 and closed(shape) and abs(box[1] - box[0] - 1500) < 1 and abs(box[3] - box[2] - 600) < 1
          and abs(box[5] - (1.1 * 1200 + 0.1 * 600)) < 1, "an object's own parts are built at shares of its size")
    wide = box_of(scene.object_mesh({**piano, "size": [3000, 600, 1200]}))
    check(abs(wide[1] - wide[0] - 3000) < 1 and abs(wide[3] - wide[2] - 600) < 1, "and follow when it is resized")
    ball = scene.object_mesh(layout.check_object({"id": "b", "kind": "box", "position": [0, 0], "size": [1000, 1000, 1000], "colour": BROWN,
                                                  "parts": [{"shape": "ball", "centre": [0.5, 0.5, 0.5], "radius": 0.5}]}))
    check(closed(ball) and 0.97 < volume(ball) / (4 / 3 * 3.14159265 * 500 ** 3) < 1, "a ball is round to within a few per cent")
    shapes = {kind: scene.object_mesh(layout.check_object({"id": "a", "kind": kind, "position": [0, 0], "size": CHAIR, "colour": BROWN})) for kind in layout.CATALOGUE}
    check(all(closed(s) and volume(s) > 0 for s in shapes.values()) and len(shapes["sofa"][0]) == 4 * 8 and len(shapes["fridge"][0]) == 8,
          "every kind in the catalogue builds: a sofa of four parts, a fridge as one box")
    check(plan.plan_png(layout.change(apt, "room", "hall", name=ODD))[:4] == b"\x89PNG" and plan.plan_png(bare)[:4] == b"\x89PNG",
          "the plan draws a room of any name, and a flat without walls")


# ---- the reference of the tools
from apartment_server import reference  # noqa: E402
with open(reference.PATH, encoding="utf-8") as f:
    check(f.read() == reference.tools_markdown(), "docs/tools.md is what the server's tools say (else: pixi run python -m apartment_server.reference)")
check(all(f"### `{t}`" in reference.tools_markdown() for t in ("get_layout", "add_object", "remove_wall", "reset_to_original")),
      "and it lists the tools")
import logging  # noqa: E402
logging.getLogger().setLevel(logging.WARNING)  # making the tools here turned on the MCP library's logging of every request


# ---- the server, as a browser and as an AI model's connector reach it
def get(url, method="GET"):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method=method, data=b"{}" if method != "GET" else None), timeout=10) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, b"", e.headers


TOOLS = ["get_layout", "get_plan", "add_object", "move_object", "change_object", "remove_object",
         "add_wall", "change_wall", "remove_wall", "add_opening", "change_opening", "remove_opening",
         "add_room", "change_room", "remove_room", "change_flat", "reset_to_original"]


async def connector(url, scene_now):
    async with streamablehttp_client(url) as (read, write, _), ClientSession(read, write) as s:
        await s.initialize()
        tools = {t.name: t for t in (await s.list_tools()).tools}
        check(sorted(tools) == sorted(TOOLS), "the connector offers its seventeen tools, and no undo")
        structure = [n for n in TOOLS if n.split("_")[-1] in ("wall", "opening", "room", "flat")]
        check(len(structure) == 10 and all("only when the person says the plan is wrong" in tools[n].description for n in structure)
              and all("built_in" in tools[n].description for n in ("add_object", "move_object", "change_object", "remove_object")),
              "every structure tool says to use it only when the plan is wrong, and the object tools say so of built-in objects")
        allowed = {"number", "string", "boolean", "array", "null", "integer"}
        kinds = lambda p: ({p.get("type")} | {q.get("type") for q in p.get("anyOf", [])}) - {None}
        check(all(kinds(p) <= allowed for t in tools.values() for p in t.inputSchema.get("properties", {}).values()),
              "every tool takes only numbers, text, yes/no and lists of points")

        async def call(tool, **args):
            r = await s.call_tool(tool, args)
            return r.isError, (json.loads(r.content[0].text) if not r.isError and r.content[0].type == "text" else r.content)

        seen = [scene_now()]

        def scene_changed():
            seen.append(scene_now())
            return seen[-1] != seen[-2]

        err, data = await call("get_layout")
        check(not err and ids(data["nodes"]) == ids(apt["nodes"]) and data["view"].endswith("/") and "/e/" not in json.dumps(data)
              and not scene_changed(), "get_layout lists the nodes and the view link, not the edit link, and changes nothing")
        first = data
        err, content = await call("get_plan")
        check(not err and content[0].type == "image" and content[0].mimeType == "image/png", "get_plan gives a PNG image")
        err, result = await call("move_object", object_id="sofa", y=2700)
        check(not err and result["object"]["position"] == [1400, 2700] and result["warnings"] == ["sofa and coffee-table overlap"]
              and scene_changed(), "move_object moves the sofa, keeps its x, warns of the overlap, and the scene changes")
        err, result = await call("move_object", object_id="sofa", x=99999)
        check(not err and result["warnings"][0] == "sofa is not inside any room" and scene_changed(),
              "a move out of the flat is made, with a warning")
        err, result = await call("add_object", kind="lamp", x=2500, y=3900, label=ODD, width=300, depth=350, height=1550, colour="#d8c79a")
        check(not err and result["object"]["id"] == "lamp" and result["object"]["size"] == [300, 350, 1550] and result["object"]["label"] == ODD
              and scene_changed(), "add_object adds a lamp of the size and colour given, with any label")
        err, _ = await call("add_object", kind="lamp", x=2500, y=3900)
        check(err and not scene_changed() and {"width", "depth", "height", "colour"} <= set(tools["add_object"].inputSchema["required"])
              and "thickness" in tools["add_wall"].inputSchema["required"] and "floor_colour" in tools["add_room"].inputSchema["required"],
              "an object's size and colour, a wall's thickness and a floor's colour must be given: nothing has a usual one")
        err, result = await call("change_object", object_id="lamp", height=1800, colour="#112233")
        check(not err and result["object"]["size"] == [300, 350, 1800] and result["object"]["colour"] == "#112233" and scene_changed(),
              "change_object resizes one side and recolours")
        err, result = await call("add_object", kind="box", x=2000, y=2000, label="Piano", width=1500, depth=600, height=1200, colour=BROWN, parts=PIANO)
        check(not err and len(result["object"]["parts"]) == 4 and scene_changed(), "add_object takes a shape of boxes, cylinders and balls for a thing of no kind")
        err, result = await call("change_object", object_id="box", parts=[])
        check(not err and "parts" not in result["object"] and scene_changed(), "and change_object gives it its kind's shape again")
        err, content = await call("change_object", object_id="box", parts=[{"shape": "cone"}])
        check(err and "box, cylinder, ball" in content[0].text and not scene_changed(), "a shape that is not on the list comes back with the list")
        err, _ = await call("remove_object", object_id="box")
        check(not err and scene_changed(), "the piano is removed again")
        err, content = await call("change_object", object_id="lamp", height=0)
        check(err and "above zero" in content[0].text and not scene_changed(), "a height of zero comes back as an error that says why, and the scene stays")
        err, content = await call("change_object", object_id="fridge", width=1e200, depth=1e200, height=1e200)
        check(err and "could not be built" in content[0].text and not scene_changed(), "so does a size too large to show")
        err, content = await call("change_object", object_id="lamp", colour="/etc/passwd")
        check(err and "colour like" in content[0].text, "a path where a colour belongs is refused")
        err, result = await call("add_object", kind="radiator", x=7775, y=4000, width=1000, depth=200, height=700, colour="#e8e6e1", rotation=270)
        err2, moved = await call("move_object", object_id="radiator", y=4500)
        check(not (err or err2) and result["object"]["built_in"] and "built-in" in result["note"] and moved["object"]["position"] == [7775, 4500],
              "a radiator is added as built in, and can be moved all the same")
        err, result = await call("change_flat", wall_colour="#ddeeff")
        check(not err and (result["wall_colour"], result["ceiling_height"]) == ("#ddeeff", 2600) and scene_changed(), "change_flat colours the walls and leaves the ceiling")
        err, result = await call("move_object", object_id="plant", parent_id="tv-cabinet")
        err2, _ = await call("move_object", object_id="tv-cabinet", x=1500)
        err3, data = await call("get_layout")
        stands = {n["id"]: n.get("stands", {}).get("position") for n in data["nodes"]}
        check(not (err or err2 or err3) and result["object"]["parent"] == "tv-cabinet" and result["warnings"] == [] and stands["plant"] == [520, 1000]
              and stands["tv"] == [1500, 350] and scene_changed(), "move_object attaches the plant to the cabinet where it stands, and it and the TV then move with the cabinet")
        err, content = await call("move_object", object_id="tv-cabinet", parent_id="plant")
        check(err and "attached to itself" in content[0].text and not scene_changed(), "attaching the cabinet to the plant on it is refused")
        err, result = await call("remove_object", object_id="tv-cabinet")
        check(not err and ids(result["removed"]) == ["tv-cabinet", "tv", "plant"] and scene_changed(), "remove_object takes the cabinet with what is attached to it")
        err, result = await call("add_object", kind="lamp", parent_id="sofa", x=0, y=0, elevation=800, width=200, depth=200, height=400, colour=BROWN)
        err2, off = await call("move_object", object_id="lamp-2", parent_id="")
        check(not (err or err2) and result["object"]["parent"] == "sofa" and "parent" not in off["object"]
              and off["object"]["position"] == [99999, 2700] and scene_changed(), "an object is added on another, and taken off it where it stands")

        err, result = await call("change_opening", opening_id="bedroom-door", offset=1000)
        check(not err and result["opening"]["offset"] == 1000 and any("bedroom-door" in w for w in result["warnings"]) and scene_changed(),
              "change_opening moves the bedroom door, and warns of what now stands in its way")
        err, content = await call("change_opening", opening_id="bedroom-door", offset=6000)
        check(err and "does not fit in wall bedroom-wall" in content[0].text and not scene_changed(),
              "a door moved past its wall's end is refused with the reason")
        err, result = await call("add_opening", wall_id="east", kind="window", offset=1000, width=1200, height=1400, sill=800)
        added = scene_changed()
        err2, gone = await call("remove_opening", opening_id="window")
        check(not (err or err2) and result["opening"]["id"] == "window" and gone["removed"][0]["parent"] == "east" and added and scene_changed(),
              "an opening is added and removed")
        err, result = await call("add_wall", x1=4800, y1=3000, x2=8000, y2=3000, thickness=150)
        err2, changed = await call("change_wall", wall_id="wall", y1=3500, y2=3500, thickness=80, colour="#9c5a45")
        check(not (err or err2) and result["wall"]["thickness"] == 150 and changed["wall"] == {"id": "wall", "type": "wall", "from": [4800, 3500], "to": [8000, 3500],
                                                                                           "thickness": 80, "colour": "#9c5a45"} and scene_changed(),
              "a wall is added, then moved, thinned and coloured")
        err, result = await call("remove_wall", wall_id="south")
        check(not err and ids(result["removed"]) == ["south", "living-window", "bedroom-window"] and scene_changed(),
              "remove_wall deletes the south wall with its two windows, and gives them back")
        err, result = await call("add_room", name="Balcony", outline=[[0, -1500], [3000, -1500], [3000, 0], [0, 0]], floor_colour="#c9b08a")
        err2, changed = await call("change_room", room_id="living", name="Lounge", outline=[[0, 0], [4800, 0], [4800, 3000], [0, 3000]])
        err3, gone = await call("remove_room", room_id="room")
        check(not (err or err2 or err3) and result["room"]["id"] == "room" and changed["room"]["name"] == "Lounge"
              and gone["removed"][0]["name"] == "Balcony" and scene_changed(), "a room is added, another renamed and reshaped, the first removed")
        err, _ = await call("change_flat", ceiling_height=3000)
        raised = scene_changed()
        err2, content = await call("change_flat", ceiling_height=1500)
        check(not err and err2 and "does not fit" in content[0].text and raised and not scene_changed(), "the ceiling is raised; lowering it below the doors is refused")
        for n in range(310):  # more than the prototype's 300 an hour
            err, _ = await call("change_room", room_id="hall", floor_colour=f"#{n:06x}")
            if err:
                break
        check(not err and n == 309, "310 more edits in a row are all made")

        err, _ = await call("reset_to_original")
        err2, data = await call("get_layout")
        check(not (err or err2) and data == first and scene_changed(), "reset_to_original puts everything back: get_layout answers as at the start")
        check(seen[-1] == seen[0], "and the scene is the first one again")


def scene_text(folder):
    """The scene the folder shows: scene.json without the names of its mesh folders (new at
    every export), and the meshes it names."""
    with open(os.path.join(folder, "scene", "scene.json"), encoding="utf-8") as f:
        text = f.read()
    meshes = []
    for o in json.loads(text)["objects"]:
        with open(os.path.join(folder, "scene", o["ply"]), "rb") as f:
            meshes.append(hashlib.sha256(f.read()).hexdigest())
    return re.sub(r"meshes-\w+", "meshes", text), meshes


with tempfile.TemporaryDirectory() as tmp:
    port = 8793
    authored = os.path.join(tmp, "authored.json")
    data = os.path.join(tmp, "data")
    with open(os.path.join(ROOT, "apartment_server", "sample_apartment.json"), encoding="utf-8") as f:
        raw = json.load(f)
    raw["notes"] = "n" * 5000  # longer than the prototype kept
    with open(authored, "w", encoding="utf-8") as f:
        json.dump(raw, f)
    start = lambda: subprocess.Popen([sys.executable, "-m", "apartment_server", "--apartment", authored, "--data", data, "--port", str(port)],
                                     cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def links(server):
        urls = {}
        while len(urls) < 2:
            line = server.stdout.readline()
            if not line:
                sys.exit("the server stopped before printing its links")
            if m := re.search(r":\s+(http://\S+/(e|v)/\S+)", line):  # the lines that name the links
                urls[m.group(2)] = m.group(1)
        for _ in range(50):
            try:
                get(urls["v"])
                break
            except OSError:
                time.sleep(0.2)
        return urls

    server = start()
    try:
        urls = links(server)
        edit_token, view_token = urls["e"].split("/e/")[1].split("/")[0], urls["v"].split("/v/")[1].strip("/")
        check(len(edit_token) >= 32 and len(view_token) >= 32 and edit_token != view_token and "127.0.0.1" in urls["v"],
              "the two links hold two different long secrets, on this machine")
        status, body, headers = get(urls["v"])
        check(status == 200 and b"Overview" in body and edit_token.encode() not in body and headers["Referrer-Policy"] == "no-referrer",
              "the view link shows the walk-through page, without the edit secret, and sends no referrer")
        status, body, headers = get(urls["v"] + "scene/scene.json")
        shown = json.loads(body)
        again = urllib.request.Request(urls["v"] + "scene/scene.json", headers={"If-None-Match": headers["ETag"]})
        try:
            unchanged = urllib.request.urlopen(again, timeout=10).status
        except urllib.error.HTTPError as e:
            unchanged = e.code
        check(unchanged == 304, "a page that asks again gets the unchanged scene as 304, not the file")
        check(status == 200 and len(shown["objects"]) == SHELL + number(apt, "object") and get(urls["v"] + "scene/" + shown["objects"][0]["ply"])[1][:3] == b"ply",
              "it serves the scene and its meshes")
        check(get(urls["v"] + "scene/../state.json")[0] == 404 and get(urls["v"] + "scene/%2e%2e/state.json")[0] == 404
              and get(urls["v"] + "state.json")[0] == 404, "and nothing else of the data folder")
        check(all(get(urls["v"] + path, method)[0] in (404, 405) for path in ("", "scene/scene.json", "mcp") for method in ("POST", "PUT", "DELETE")),
              "the view link takes no POST, PUT or DELETE, and has no connector")
        base = urls["v"].split("/v/")[0]
        check(get(base + "/")[0] == 404 and get(base + "/v/wrong/")[0] == 404 and get(base + "/e/wrong/mcp", "POST")[0] == 404
              and get(f"{base}/e/{view_token}/mcp", "POST")[0] == 404 and get(f"{base}/v/{edit_token}/")[0] == 404,
              "the root and a wrong secret give 404, and neither secret opens the other link")
        names = sorted(os.listdir(data)) + sorted(os.listdir(os.path.join(data, "scene")))
        check(names[:2] == ["scene", "state.json"] and not any("sample" in n.lower() or "apartment" in n.lower() for n in names),
              "no file in the data folder is named after the flat")
        text = server_module.agent_text({"edit": urls["e"], "view": urls["v"]})
        check(urls["e"] in text and urls["v"] in text and "get_layout" in text, "the text for the person's AI agent names both links and the first tool to call")
        asyncio.run(connector(urls["e"], lambda: scene_text(data)))
        with open(os.path.join(data, "state.json"), encoding="utf-8") as f:
            state = json.load(f)
        check(state["authored"] == raw and state["current"] == layout.check(raw) and sorted(state) == ["authored", "current", "edit_token", "view_token"],
              "the state on disk holds the flat exactly as authored and no history; after the reset the current flat is that one")
        check(get(urls["v"] + "scene/" + shown["objects"][0]["ply"])[0] == 404, "the first export's meshes are gone from the view link")

        # the server comes back with the same links and the flat as it was left
        async def one(tool, **args):
            async with streamablehttp_client(urls["e"]) as (read, write, _), ClientSession(read, write) as s:
                await s.initialize()
                r = await s.call_tool(tool, args)
                return r.isError, r.content[0].text
        asyncio.run(one("remove_wall", wall_id="hall-wall"))
        server.terminate()
        server.wait()
        server = start()
        again = links(server)
        err, text = asyncio.run(one("get_layout"))
        check(again == urls and not err and "hall-wall" not in ids(json.loads(text)["nodes"]),
              "started again, the server has the same links and the flat as it was left")
        err, _ = asyncio.run(one("reset_to_original"))
        err2, text = asyncio.run(one("get_layout"))
        check(not (err or err2) and sum(n["type"] == "wall" for n in json.loads(text)["nodes"]) == 7 and json.loads(text)["accuracy"] == "n" * 5000,
              "and reset still returns it to the authored flat, its long note whole")
    finally:
        server.terminate()
        server.wait()

print("\nAll passed." if not failures else f"\n{len(failures)} failed:\n  " + "\n  ".join(failures))
sys.exit(1 if failures else 0)
