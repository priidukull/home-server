"""A flat as plain data: one tree of nodes, and the edits the holder of its edit link may make.

The flat's and the nodes' values are named below (Flat, Wall, Opening, Room, Object). A node's
`id` is unique among all nodes, whatever their type; an opening and an attached object have a
`parent`, another node's id:

    wall
      opening   in a wall: a door, a window or a gap
    room        a floor and a name
    object      on the floor
      object    attached to another object (a lamp on a table)

Two rules hold for a node with a parent: it is placed in its parent's frame, so it moves
with its parent, and it is removed with its parent.

The coordinates and what each value means are written out in describe()'s `conventions`,
the text an AI model gets, and in docs/flat-format.md.

Walls, openings, rooms and the ceiling height are the flat's structure; an object with
`built_in: true` (a radiator, a fireplace) is a feature of the flat. Both can be edited like
furniture: the marks only tell an AI model what not to touch while rearranging.

An edit returns a new flat or raises LayoutError with a reason the asker can act on. Only
what could not be built is refused (see check). Everything else is allowed, and what looks
wrong is reported by warnings().
"""

import json
import math
import os
import re
from collections.abc import Mapping
from typing import Any, Literal, NotRequired, TypedDict, overload

TINY = 1e-6  # mm: a size must be above this, or there is nothing to build
COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
ID = re.compile(r"[a-z0-9][a-z0-9-]*")  # ids are given by the author or made here, never by a visitor
OPENING_KINDS = ("door", "window", "gap")
# The type of a node's parent. An opening needs its wall; an object without a parent stands on the floor.
PARENT = {"opening": "wall", "object": "object"}

# kind: {"built_in": a feature of the flat unless said otherwise, "parts": its shape (see
# check_parts; without them it is a plain box)}. A kind has no size or colour of its own, and
# neither has a wall or a floor: each is given with the thing, so no flat gets guessed values.
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalogue.json"), encoding="utf-8") as _f:
    CATALOGUE = json.load(_f)
WHOLE = [{"shape": "box", "from": [0, 0, 0], "to": [1, 1, 1]}]  # the shape of a kind without parts
SHAPES = ("A shape is a list of parts, each placed by shares of the object's own size, so the shape follows "
          "when the object is resized: x from 0 (its left, seen from the front) to 1, y from 0 (front) to 1 "
          "(back), z from 0 (underside) to 1 (top). "
          '{"shape": "box", "from": [x, y, z], "to": [x, y, z]}; '
          '{"shape": "cylinder", "centre": [x, y], "bottom": z, "top": z, "radius": r} (upright); '
          '{"shape": "ball", "centre": [x, y, z], "radius": r}. A radius is a share of the smaller of width '
          "and depth (0.5 fills it). Values beyond 0 to 1 stick out of the object's size, which is what the "
          "warnings and the plan go by.")


class LayoutError(ValueError):
    """What is wrong with a flat or an edit, in words for whoever asked."""


# ------------------------------------------------------------------ the shapes of the data
# What a checked flat holds (see check). Nothing reads these when the program runs: they are
# for the reader and the editor. A flat or a node that is not checked yet is a plain `dict`.
type Mm = float  # a length in millimetres
type Degrees = float  # counterclockwise, seen from above
type Point = list[Mm]  # [x, y]
type Polygon = list[Point]  # its corners
type NodeType = Literal["wall", "opening", "room", "object"]
type ShapePart = dict[str, Any]  # one part of an object's shape (see SHAPES)

Wall = TypedDict("Wall", {"id": str, "type": Literal["wall"], "from": Point, "to": Point, "thickness": Mm,
                          "colour": NotRequired[str]})  # this form because `from` is a word of Python's


class Opening(TypedDict):
    id: str
    type: Literal["opening"]
    parent: str  # its wall
    kind: str  # one of OPENING_KINDS
    offset: Mm
    width: Mm
    height: Mm
    sill: Mm
    hinge: NotRequired[Literal["from", "to"]]  # a door's: the end of the opening its leaf hangs at
    opens: NotRequired[Literal["left", "right"]]  # a door's: the side of the wall its leaf opens to, seen from `from` to `to`


class Room(TypedDict):
    id: str
    type: Literal["room"]
    name: str
    outline: Polygon
    floor_colour: str


class Object(TypedDict):
    id: str
    type: Literal["object"]
    parent: NotRequired[str]  # the object it is attached to
    kind: str  # one of CATALOGUE
    label: str
    position: Point
    size: list[Mm]  # [width, depth, height]
    rotation: Degrees
    elevation: Mm
    colour: str
    built_in: bool
    parts: NotRequired[list[ShapePart]]


class Placed(Object):
    """An object as it stands in the flat (see placed)."""
    on: list[str]


type Node = Wall | Opening | Room | Object


class Flat(TypedDict):
    name: str
    notes: str
    ceiling_height: Mm
    wall_colour: str
    trim_colour: NotRequired[str]  # of doors, their linings, window frames and sills; without one, wall_colour
    nodes: list[Node]


# ------------------------------------------------------------------ small geometry
def _number(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise LayoutError(f"{what} must be a finite number")
    return float(v)


def _point(v, what):
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise LayoutError(f"{what} must be [x, y] in millimetres")
    return [_number(v[0], what), _number(v[1], what)]


def _turn(x, y, degrees):
    """The point turned counterclockwise about the origin."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return x * c - y * s, x * s + y * c


def footprint(obj: Object) -> Polygon:
    """The four corners of an object's footprint on the plan, counterclockwise."""
    (cx, cy), (w, d) = obj["position"], obj["size"][:2]
    corners = [_turn(x, y, obj["rotation"]) for x, y in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2))]
    return [[cx + x, cy + y] for x, y in corners]


def wall_footprint(wall: Wall, start: Mm | None = None, end: Mm | None = None) -> Polygon:
    """The rectangle a wall (or the stretch from `start` to `end` mm along it) covers.

    The whole wall reaches half its thickness past each end, as it is built, to fill corners."""
    (x1, y1), (x2, y2) = wall["from"], wall["to"]
    length = math.hypot(x2 - x1, y2 - y1)
    ux, uy = (x2 - x1) / length, (y2 - y1) / length
    nx, ny, t = -uy, ux, wall["thickness"] / 2
    a = -t if start is None else start
    b = length + t if end is None else end
    return [[x1 + ux * a - nx * t, y1 + uy * a - ny * t], [x1 + ux * b - nx * t, y1 + uy * b - ny * t],
            [x1 + ux * b + nx * t, y1 + uy * b + ny * t], [x1 + ux * a + nx * t, y1 + uy * a + ny * t]]


def wall_length(wall: Wall) -> Mm:
    return math.dist(wall["from"], wall["to"])


def overlap(p: Polygon, q: Polygon, slack: Mm = 1.0) -> bool:
    """Whether two convex polygons overlap by more than `slack` mm (separating axes)."""
    for poly in (p, q):
        for i in range(len(poly)):
            (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % len(poly)]
            nx, ny = y2 - y1, x1 - x2
            n = math.hypot(nx, ny)
            if n < 1e-9:
                continue
            nx, ny = nx / n, ny / n
            a = [x * nx + y * ny for x, y in p]
            b = [x * nx + y * ny for x, y in q]
            if min(a) >= max(b) - slack or min(b) >= max(a) - slack:
                return False
    return True


def inside(point: Point, outline: Polygon) -> bool:
    """Whether a point is inside a polygon (even-odd rule)."""
    x, y = point
    hit = False
    for i in range(len(outline)):
        (x1, y1), (x2, y2) = outline[i], outline[(i + 1) % len(outline)]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def area(outline: Polygon) -> float:
    return abs(sum(outline[i][0] * outline[(i + 1) % len(outline)][1]
                   - outline[(i + 1) % len(outline)][0] * outline[i][1] for i in range(len(outline)))) / 2


# ------------------------------------------------------------------ the tree
@overload
def nodes(apartment: Flat, type: Literal["wall"], parent: str | None = None) -> list[Wall]: ...
@overload
def nodes(apartment: Flat, type: Literal["opening"], parent: str | None = None) -> list[Opening]: ...
@overload
def nodes(apartment: Flat, type: Literal["room"], parent: str | None = None) -> list[Room]: ...
@overload
def nodes(apartment: Flat, type: Literal["object"], parent: str | None = None) -> list[Object]: ...
@overload
def nodes(apartment: Flat, type: str, parent: str | None = None) -> list[Node]: ...
def nodes(apartment, type, parent=None):
    """The nodes of a type, in the flat's order; with `parent`, only that node's children."""
    return [n for n in apartment["nodes"] if n["type"] == type and parent in (None, n.get("parent"))]


@overload
def find(apartment: Flat, type: Literal["wall"], node_id: str) -> Wall: ...
@overload
def find(apartment: Flat, type: Literal["opening"], node_id: str) -> Opening: ...
@overload
def find(apartment: Flat, type: Literal["room"], node_id: str) -> Room: ...
@overload
def find(apartment: Flat, type: Literal["object"], node_id: str) -> Object: ...
@overload
def find(apartment: Flat, type: str, node_id: str) -> Node: ...
def find(apartment, type, node_id):
    """The node with that id, or LayoutError if there is none or it is of another type."""
    for n in apartment["nodes"]:
        if n["id"] == node_id:
            if n["type"] == type:
                return n
            raise LayoutError(f"{node_id!r} is a node of type {n['type']}, not {type}")
    known = ", ".join(n["id"] for n in nodes(apartment, type)) or "none"
    raise LayoutError(f"there is no {type} with the id {node_id!r}. There is: {known}")


def placed(apartment: Flat, obj: Object) -> Placed:
    """An object as it stands in the flat, whatever it is attached to: `position`, `rotation` and
    `elevation` on the plan and above the floor, with `on` (the objects it is attached to, nearest
    first)."""
    if "parent" not in obj:
        return {**obj, "on": []}
    p = placed(apartment, find(apartment, "object", obj["parent"]))
    x, y = _turn(*obj["position"], p["rotation"])
    return {**obj, "position": [p["position"][0] + x, p["position"][1] + y],
            "rotation": (p["rotation"] + obj["rotation"]) % 360, "elevation": p["elevation"] + obj["elevation"],
            "on": [p["id"]] + p["on"]}


def bounds(apartment: Flat) -> tuple[Mm, Mm, Mm, Mm]:
    """(xmin, ymin, xmax, ymax) of the walls and room outlines; of the objects, if there are neither."""
    pts = [p for w in nodes(apartment, "wall") for p in wall_footprint(w)]
    pts += [p for r in nodes(apartment, "room") for p in r["outline"]]
    pts = pts or [p for o in nodes(apartment, "object") for p in footprint(placed(apartment, o))] or [[0, 0], [1000, 1000]]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def room_of(apartment: Flat, point: Point) -> str | None:
    """The id of the room a point is in, or None."""
    for room in nodes(apartment, "room"):
        if inside(point, room["outline"]):
            return room["id"]
    return None


def opening_centre(apartment: Flat, opening: Opening) -> Point:
    wall = find(apartment, "wall", opening["parent"])
    f = (opening["offset"] + opening["width"] / 2) / wall_length(wall)
    return [wall["from"][0] + (wall["to"][0] - wall["from"][0]) * f,
            wall["from"][1] + (wall["to"][1] - wall["from"][1]) * f]


def door_clearance(wall: Wall, opening: Opening) -> Polygon:
    """The area in front of and behind a door in that wall that should stay free: its width each way."""
    reach: Wall = {**wall, "thickness": wall["thickness"] + 2 * opening["width"]}
    return wall_footprint(reach, opening["offset"], opening["offset"] + opening["width"])


# ------------------------------------------------------------------ checking
def _colour(v, what):
    if not isinstance(v, str) or not COLOUR.fullmatch(v):
        raise LayoutError(f"{what} must be a colour like #c8a87a")
    return v.lower()


def _text(v, what):
    if not isinstance(v, str):
        raise LayoutError(f"{what} must be text")
    return v


def _size(v, what):
    v = _number(v, what)
    if v <= TINY:
        raise LayoutError(f"{what} must be above zero, it is {v:g} mm")
    return v


def check_parts(parts: list[dict]) -> list[ShapePart]:
    """A clean copy of an object's own shape (see SHAPES), or LayoutError."""
    if not isinstance(parts, (list, tuple)) or not all(isinstance(p, dict) for p in parts):
        raise LayoutError("parts must be a list of parts. " + SHAPES)
    clean = []
    for n, p in enumerate(parts, 1):
        what = f"part {n}"
        numbers = lambda key, count: [_number(v, f"{what}'s {key}") for v in _list(p.get(key), count, f"{what}'s {key}")]
        radius = lambda: _share(p.get("radius"), f"{what}'s radius")
        if p.get("shape") == "box":
            start, end = numbers("from", 3), numbers("to", 3)
            for a, b, axis in zip(start, end, "xyz"):
                if abs(a - b) <= TINY:
                    raise LayoutError(f"{what} (a box) has no size along {axis}: its from and to are both {a:g} there")
            clean.append({"shape": "box", "from": [min(a, b) for a, b in zip(start, end)],
                          "to": [max(a, b) for a, b in zip(start, end)]})
        elif p.get("shape") == "cylinder":
            bottom, top = _number(p.get("bottom"), f"{what}'s bottom"), _number(p.get("top"), f"{what}'s top")
            if abs(top - bottom) <= TINY:
                raise LayoutError(f"{what} (a cylinder) has no height: its bottom and top are both {top:g}")
            clean.append({"shape": "cylinder", "centre": numbers("centre", 2), "bottom": min(bottom, top),
                          "top": max(bottom, top), "radius": radius()})
        elif p.get("shape") == "ball":
            clean.append({"shape": "ball", "centre": numbers("centre", 3), "radius": radius()})
        else:
            raise LayoutError(f"{what}'s shape must be one of: box, cylinder, ball")
    return clean


def _list(v, count, what):
    if not isinstance(v, (list, tuple)) or len(v) != count:
        raise LayoutError(f"{what} must be {count} numbers")
    return v


def _share(v, what):
    v = _number(v, what)
    if v <= TINY:
        raise LayoutError(f"{what} must be above zero, it is {v:g}")
    return v


def parts_of(obj: Object) -> list[ShapePart]:
    """The parts an object is built from: its own, else its kind's, else one box."""
    return obj.get("parts") or CATALOGUE[obj["kind"]].get("parts") or WHOLE


def check_object(obj: dict) -> Object:
    """A clean copy of one object, or LayoutError."""
    kind = obj.get("kind")
    if kind not in CATALOGUE:
        raise LayoutError(f"kind must be one of: {', '.join(CATALOGUE)}")
    size = obj.get("size")
    if not isinstance(size, (list, tuple)) or len(size) != 3:
        raise LayoutError("an object needs its size: [width, depth, height] in millimetres")
    built_in = obj.get("built_in", False)
    if not isinstance(built_in, bool):
        raise LayoutError("built_in must be true or false")
    parts = check_parts(obj.get("parts") or [])
    return {
        "id": obj["id"], "type": "object",
        **({} if obj.get("parent") is None else {"parent": obj["parent"]}),  # without one it stands on the floor
        "kind": kind, "label": _text(obj.get("label", kind), "label"),
        "position": _point(obj.get("position"), "position"),
        "size": [_size(s, f"an object's {side}") for s, side in zip(size, ("width", "depth", "height"))],
        "rotation": _number(obj.get("rotation", 0), "rotation") % 360,
        "elevation": _number(obj.get("elevation", 0), "elevation"),
        "colour": _colour(obj.get("colour"), "an object's colour"),
        "built_in": built_in,
        **({"parts": parts} if parts else {}),  # its own shape; without one, its kind's
    }


def _wall(n: dict) -> Wall:
    i = n["id"]
    wall: Wall = {"id": i, "type": "wall",
            "from": _point(n.get("from"), f"wall {i}'s start"), "to": _point(n.get("to"), f"wall {i}'s end"),
            "thickness": _size(n.get("thickness"), f"wall {i}'s thickness")}
    if n.get("colour") is not None:  # a wall of its own colour, e.g. bare brick
        wall["colour"] = _colour(n["colour"], f"wall {i}'s colour")
    if wall_length(wall) <= TINY:
        raise LayoutError(f"wall {i} has no length: it starts and ends at the same point")
    return wall


def _opening(n: dict) -> Opening:
    i = n["id"]
    if n.get("kind") not in OPENING_KINDS:
        raise LayoutError(f"opening {i}: kind must be one of: {', '.join(OPENING_KINDS)}")
    opening = {"id": i, "type": "opening", "parent": n.get("parent"), "kind": n["kind"],
               "offset": _number(n.get("offset"), f"opening {i}'s offset"),
               "width": _size(n.get("width"), f"opening {i}'s width"),
               "height": _size(n.get("height"), f"opening {i}'s height"),
               "sill": _number(n.get("sill", 0), f"opening {i}'s sill")}
    if n["kind"] == "door":  # how its leaf hangs; nothing else has one
        opening["hinge"], opening["opens"] = n.get("hinge", "from"), n.get("opens", "left")
        if opening["hinge"] not in ("from", "to") or opening["opens"] not in ("left", "right"):
            raise LayoutError(f"door {i}: hinge must be from or to (the end of the opening the leaf hangs at), "
                              "and opens must be left or right (of the wall, seen from its `from` end to its `to` end)")
    return opening


def _room(n: dict) -> Room:
    i, outline = n["id"], n.get("outline")
    if not isinstance(outline, (list, tuple)) or len(outline) < 3:
        raise LayoutError(f"room {i} needs an outline of at least three [x, y] corners")
    room: Room = {"id": i, "type": "room", "name": _text(n.get("name", i), "a room's name"),
            "outline": [_point(p, f"a corner of room {i}") for p in outline],
            "floor_colour": _colour(n.get("floor_colour"), f"room {i}'s floor_colour")}
    if area(room["outline"]) <= TINY:
        raise LayoutError(f"room {i} has no area: its corners lie on one line, or its outline crosses itself")
    return room


CLEAN = {"wall": _wall, "opening": _opening, "room": _room, "object": check_object}


def check(data: dict) -> Flat:
    """A clean copy of a whole flat (it shares nothing with `data`), or LayoutError saying what is
    wrong with it.

    Refused is only what could not be built: a flat without a name, a value of the wrong type, a parent that does
    not exist or is of the wrong type, an object attached to itself, a size that is not a
    finite number above zero, a wall without length, an opening that does not fit in its
    wall, a room without an area."""
    if not isinstance(data, dict):
        raise LayoutError("the flat must be a JSON object")
    raw = data.get("nodes") or []
    if not isinstance(raw, (list, tuple)):
        raise LayoutError("the flat's nodes must be a list")
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        raise LayoutError("the flat needs a name: any text, it is the page's title")
    apartment: Flat = {"name": data["name"], "notes": _text(data.get("notes", ""), "notes"),
            "ceiling_height": _size(data.get("ceiling_height"), "ceiling_height"),
            "wall_colour": _colour(data.get("wall_colour"), "wall_colour"), "nodes": []}
    if data.get("trim_colour") is not None:
        apartment["trim_colour"] = _colour(data["trim_colour"], "trim_colour")
    by_id: dict[str, Any] = {}
    for n in raw:
        if not isinstance(n, dict) or n.get("type") not in CLEAN:
            raise LayoutError(f"every node needs a type, one of: {', '.join(CLEAN)}")
        i = n.get("id")
        if not isinstance(i, str) or not ID.fullmatch(i):
            raise LayoutError(f"every {n['type']} needs an id of lower-case letters, digits or hyphens")
        if i in by_id:
            raise LayoutError(f"two nodes have the id {i}: a {by_id[i]['type']} and a {n['type']}. An id is unique among all nodes")
        by_id[i] = CLEAN[n["type"]](n)
        apartment["nodes"].append(by_id[i])

    for n in apartment["nodes"]:
        if "parent" in n and (not isinstance(n["parent"], str) or by_id.get(n["parent"], {}).get("type") != PARENT[n["type"]]):
            known = ", ".join(m["id"] for m in nodes(apartment, PARENT[n["type"]])) or "none"
            raise LayoutError(f"{n['type']} {n['id']} needs as its parent the id of a {PARENT[n['type']]}; "
                              f"{n['parent']!r} is not one. There is: {known}")
    for n in nodes(apartment, "object"):
        trail, at = [n["id"]], n
        while "parent" in at:
            at = by_id[at["parent"]]
            if at["id"] in trail:
                raise LayoutError(f"object {n['id']} would be attached to itself ({' on '.join(trail + [at['id']])}). "
                                  "Attach one of them to another object, or to none")
            trail.append(at["id"])
    for op in nodes(apartment, "opening"):
        i, wall = op["id"], by_id[op["parent"]]
        length, end, top = wall_length(wall), op["offset"] + op["width"], op["sill"] + op["height"]
        height = apartment["ceiling_height"]
        fix = f"Move, shrink or remove opening {i} first, or change it in the same way."
        if op["offset"] < 0 or end > length + TINY:
            raise LayoutError(f"opening {i} does not fit in wall {wall['id']}: it runs from {op['offset']:g} to {end:g} mm "
                              f"along the wall, which is {length:g} mm long. {fix}")
        if op["sill"] < 0 or top > height + TINY:
            raise LayoutError(f"opening {i} does not fit in wall {wall['id']}: it reaches from {op['sill']:g} to {top:g} mm "
                              f"above the floor, and the wall is {height:g} mm high. {fix}")
    return apartment


# ------------------------------------------------------------------ what to warn about
def warnings(apartment: Flat, only: str | None = None) -> list[str]:
    """Things a person would want to know: overlaps, walls, blocked doors, objects outside
    every room or the room's height. `only` is an object id."""
    out = []
    objs = [placed(apartment, o) for o in nodes(apartment, "object")]
    walls = [(w, nodes(apartment, "opening", w["id"])) for w in nodes(apartment, "wall")]
    for i, a in enumerate(objs):
        fa = footprint(a)
        za = (a["elevation"], a["elevation"] + a["size"][2])
        if only in (None, a["id"]):
            if room_of(apartment, a["position"]) is None:
                out.append(f"{a['id']} is not inside any room")
            if za[0] < -1 or za[1] > apartment["ceiling_height"] + 1:
                out.append(f"{a['id']} reaches from {za[0]:g} to {za[1]:g} mm above the floor; "
                           f"the ceiling is at {apartment['ceiling_height']:g} mm")
            for w, openings in walls:
                if overlap(fa, wall_footprint(w)):
                    gaps = [o for o in openings if o["sill"] <= za[0] and za[1] <= o["sill"] + o["height"]]
                    solid, at = [], 0.0
                    for o in sorted(gaps, key=lambda o: o["offset"]):
                        solid.append((at, o["offset"]))
                        at = max(at, o["offset"] + o["width"])
                    solid.append((at, wall_length(w)))
                    if any(e - s > 1 and overlap(fa, wall_footprint(w, s, e)) for s, e in solid):
                        out.append(f"{a['id']} goes through wall {w['id']}")
            if a["kind"] != "rug":
                for w, openings in walls:
                    for o in openings:
                        if o["kind"] == "door" and overlap(fa, door_clearance(w, o)):
                            out.append(f"{a['id']} stands in the way of door {o['id']}")
        for b in objs[i + 1:]:
            if only not in (None, a["id"], b["id"]) or "rug" in (a["kind"], b["kind"]):
                continue
            if a["id"] in b["on"] or b["id"] in a["on"]:  # one is attached to the other, as its owner put it
                continue
            zb = (b["elevation"], b["elevation"] + b["size"][2])
            if za[0] < zb[1] - 1 and zb[0] < za[1] - 1 and overlap(fa, footprint(b)):
                out.append(f"{a['id']} and {b['id']} overlap")
    return out


# ------------------------------------------------------------------ edits
def add(apartment: Flat, type: NodeType, item: dict) -> tuple[Flat, str]:
    """A new flat with one more node of that type. Returns (flat, the new id): the node's kind, or
    else its type, numbered if taken. `item` is as in the flat's JSON, without id and type; values
    that are None take their default."""
    taken = {n["id"] for n in apartment["nodes"]}
    kind = item.get("kind")
    base = kind if isinstance(kind, str) and ID.fullmatch(kind) else type
    new_id, n = base, 2
    while new_id in taken:
        new_id, n = f"{base}-{n}", n + 1
    item = {**{k: v for k, v in item.items() if v is not None}, "id": new_id, "type": type}
    return check({**apartment, "nodes": apartment["nodes"] + [item]}), new_id


def _given(changes: Mapping, old: Mapping) -> dict:
    """The changes that say something: None leaves a value alone, and so does None inside a
    list (a point, a size), which keeps the old number there."""
    out = {}
    for k, v in changes.items():
        if isinstance(v, list) and None in v and isinstance(old.get(k), list) and len(v) == len(old[k]):
            v = [o if n is None else n for o, n in zip(old[k], v)]
        if v is not None:
            out[k] = v
    return out


def change(apartment: Flat, type: NodeType, node_id: str, **changes: Any) -> Flat:
    """A new flat with some values of one node replaced. None leaves a value alone, also inside a
    point or a size: position=[None, 700] moves along y only. An empty `parts` gives the kind's shape."""
    node = find(apartment, type, node_id)
    return check({**apartment, "nodes": [{**n, **_given(changes, node)} if n is node else n for n in apartment["nodes"]]})


def remove(apartment: Flat, type: NodeType, node_id: str) -> tuple[Flat, list[Node]]:
    """A new flat without that node and everything under it: a wall's openings, the objects
    attached to an object. Returns (flat, the removed nodes, that node first), so that they can
    be put back."""
    gone = [find(apartment, type, node_id)]
    for n in gone:  # grows as it goes
        gone += [m for m in apartment["nodes"] if m.get("parent") == n["id"]]
    return check({**apartment, "nodes": [n for n in apartment["nodes"] if all(n is not g for g in gone)]}), gone


def add_object(apartment: Flat, kind: str, position: Point, size: list[Mm], colour: str, label: str | None = None,
               built_in: bool | None = None, **values: Any) -> tuple[Flat, str]:
    """A new flat with one more object; with `parent`, attached to that object. `built_in` left
    out is what the kind usually is."""
    usual = CATALOGUE.get(kind, {}).get("built_in", False) if isinstance(kind, str) else False
    return add(apartment, "object", {"kind": kind, "position": position, "size": size, "colour": colour,
                                     "built_in": usual if built_in is None else built_in,
                                     "label": label if label is not None else str(kind).replace("-", " ").capitalize(),
                                     **values})


def attach(apartment: Flat, object_id: str, parent_id: str | None, **changes: Any) -> Flat:
    """A new flat with an object attached to another, or to none (`parent_id` None), standing
    where it stands: its position, rotation and elevation become those in the new parent's frame.
    `changes` then replace values as in `change`, a position in that new frame."""
    obj = find(apartment, "object", object_id)
    at = placed(apartment, obj)
    new = {k: v for k, v in obj.items() if k != "parent"}
    if parent_id is None:
        new.update(position=at["position"], rotation=at["rotation"], elevation=at["elevation"])
    else:
        p = placed(apartment, find(apartment, "object", parent_id))
        x, y = _turn(at["position"][0] - p["position"][0], at["position"][1] - p["position"][1], -p["rotation"])
        new.update(parent=parent_id, position=[x, y], rotation=(at["rotation"] - p["rotation"]) % 360,
                   elevation=at["elevation"] - p["elevation"])
    new.update(_given(changes, new))
    return check({**apartment, "nodes": [new if n is obj else n for n in apartment["nodes"]]})


def change_flat(apartment: Flat, **changes: Any) -> Flat:
    """A new flat with its own values replaced: ceiling_height, wall_colour, trim_colour (None
    leaves a value alone). A wall with a colour of its own (e.g. bare brick) keeps it."""
    return check({**apartment, **_given(changes, apartment)})


# ------------------------------------------------------------------ telling a model about it
def describe(apartment: Flat) -> dict[str, Any]:
    """The flat as a model needs it to plan an edit: its nodes as in the flat's JSON, each with
    what can be worked out about it (a room's spans, a wall's length, an opening's centre, an
    object's room)."""
    out = []
    for n in apartment["nodes"]:
        if n["type"] == "room":
            xs, ys = [p[0] for p in n["outline"]], [p[1] for p in n["outline"]]
            more = {"spans_x": [min(xs), max(xs)], "spans_y": [min(ys), max(ys)], "area_m2": round(area(n["outline"]) / 1e6, 1)}
        elif n["type"] == "wall":
            more = {"length": round(wall_length(n), 1)}
        elif n["type"] == "opening":
            more = {"centre": [round(c) for c in opening_centre(apartment, n)]}
        else:
            p = placed(apartment, n)
            more = {"room": room_of(apartment, p["position"])}
            if p["on"]:  # where that puts it in the flat
                more["stands"] = {"position": [round(c, 1) for c in p["position"]], "rotation": round(p["rotation"], 1),
                                  "elevation": round(p["elevation"], 1)}
        out.append({**n, **more})
    x1, y1, x2, y2 = bounds(apartment)
    return {
        "name": apartment["name"],
        "tree": ("The flat is a tree of nodes, each with an id (unique among all nodes) and a type: wall, opening, "
                 "room or object. An opening's `parent` is its wall. An object may have a `parent` too, the object "
                 "it belongs to (a lamp on a table, chairs at a table); without one it stands on the floor. A node "
                 "with a parent is placed in its parent's frame, so it moves and turns with its parent, and it is "
                 "removed with its parent."),
        "conventions": ("Millimetres. x runs east (right on the plan), y north (up on the plan), z up. "
                        "An object's position is the middle of its footprint; size is [width, depth, height] "
                        "before turning; rotation is degrees counterclockwise seen from above, and at rotation 0 "
                        "the object's front (a sofa's seat side, a wardrobe's doors) faces south (-y); elevation "
                        "is its underside above the floor. For an object with a parent, position is "
                        "measured from the middle of the parent's footprint, in directions turned with the parent "
                        "(at the parent's rotation 0: x east, y north), rotation is added to the parent's, and "
                        "elevation is above the parent's underside; `stands` then says where that puts it in the "
                        "flat. A wall runs from `from` to `to` along its middle line; an opening's offset is the "
                        "distance from the wall's `from` end to the opening's near edge, its sill the height of its "
                        "underside above the floor. A door's leaf hangs at its `hinge` end of the opening (the one "
                        "nearer the wall's `from` or `to` end) and opens to the `left` or `right` of the wall, seen "
                        "walking from `from` to `to`; the model shows it standing open. Both are guesses until the "
                        "person says how a door opens."),
        "structure": ("Walls, openings, rooms and the ceiling height are the flat's structure, and objects with "
                      "built_in: true (radiators, fireplaces) are features of the flat. Change these only when "
                      "the person says the plan is wrong or asks for that change, never to make furniture fit."),
        "accuracy": apartment["notes"],
        "spans_x": [x1, x2], "spans_y": [y1, y2], "ceiling_height": apartment["ceiling_height"], "wall_colour": apartment["wall_colour"],
        "trim_colour": apartment.get("trim_colour", apartment["wall_colour"]),
        "nodes": out,
        "kinds": list(CATALOGUE),
        "shapes": ("A kind has its usual shape, and no size or colour of its own; an object with `parts` has its own shape. " + SHAPES),
        "opening_kinds": list(OPENING_KINDS),
        "warnings": warnings(apartment),
    }
