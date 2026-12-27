"""A flat as plain data, and the edits the holder of its edit link may make. No FreeCAD here.

Lengths are millimetres. x runs east and y north on the plan, z is up; the origin is a
corner of the plan. An object's `position` is the middle of its footprint, `size` is
[width, depth, height] before turning, `rotation` is degrees counterclockwise seen from
above, and `elevation` is how far its underside is above the floor.

Walls, openings (doors, windows, gaps) and rooms are the flat's structure; an object with
`built_in: true` (a radiator, a fireplace) is a feature of the flat. Both can be edited like
furniture: the marks only tell an AI model what not to touch while rearranging.

An edit returns a new flat or raises LayoutError with a reason the asker can act on. Only
what could not be built is refused (see check). Everything else is allowed, and what looks
wrong is reported by warnings().
"""

import copy
import json
import math
import os
import re

TINY = 1e-6  # mm: a size must be above this, or FreeCAD cannot build it
COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
ID = re.compile(r"[a-z0-9][a-z0-9-]*")  # ids are given by the author or made here, never by a visitor
OPENING_KINDS = ("door", "window", "gap")

# kind: {"size": the usual [width, depth, height], "colour", "built_in" (a feature of the flat
# unless said otherwise), "parts": its shape (see check_parts; without them it is a plain box)}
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


# ------------------------------------------------------------------ small geometry
def _number(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise LayoutError(f"{what} must be a finite number")
    return float(v)


def _point(v, what):
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise LayoutError(f"{what} must be [x, y] in millimetres")
    return [_number(v[0], what), _number(v[1], what)]


def footprint(obj):
    """The four corners of an object's footprint on the plan, counterclockwise."""
    (cx, cy), (w, d) = obj["position"], obj["size"][:2]
    a = math.radians(obj["rotation"])
    c, s = math.cos(a), math.sin(a)
    return [[cx + x * c - y * s, cy + x * s + y * c]
            for x, y in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2))]


def wall_footprint(wall, start=None, end=None):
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


def wall_length(wall):
    return math.dist(wall["from"], wall["to"])


def overlap(p, q, slack=1.0):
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


def inside(point, outline):
    """Whether a point is inside a polygon (even-odd rule)."""
    x, y = point
    hit = False
    for i in range(len(outline)):
        (x1, y1), (x2, y2) = outline[i], outline[(i + 1) % len(outline)]
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def area(outline):
    return abs(sum(outline[i][0] * outline[(i + 1) % len(outline)][1]
                   - outline[(i + 1) % len(outline)][0] * outline[i][1] for i in range(len(outline)))) / 2


def bounds(apartment):
    """(xmin, ymin, xmax, ymax) of the walls and room outlines; of the objects, if there are neither."""
    pts = [p for w in apartment["walls"] for p in wall_footprint(w)]
    pts += [p for r in apartment["rooms"] for p in r["outline"]]
    pts = pts or [p for o in apartment["objects"] for p in footprint(o)] or [[0, 0], [1000, 1000]]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def room_of(apartment, point):
    """The id of the room a point is in, or None."""
    for room in apartment["rooms"]:
        if inside(point, room["outline"]):
            return room["id"]
    return None


def opening_centre(apartment, opening):
    wall = find(apartment, "walls", opening["wall"])
    f = (opening["offset"] + opening["width"] / 2) / wall_length(wall)
    return [wall["from"][0] + (wall["to"][0] - wall["from"][0]) * f,
            wall["from"][1] + (wall["to"][1] - wall["from"][1]) * f]


def door_clearance(apartment, opening):
    """The area in front of and behind a door that should stay free: its width each way."""
    wall = find(apartment, "walls", opening["wall"])
    reach = {"id": "", "from": wall["from"], "to": wall["to"],
             "thickness": wall["thickness"] + 2 * opening["width"]}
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


def check_parts(parts):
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


def parts_of(obj):
    """The parts an object is built from: its own, else its kind's, else one box."""
    return obj.get("parts") or CATALOGUE[obj["kind"]].get("parts") or WHOLE


def check_object(obj):
    """A clean copy of one object, or LayoutError."""
    if not isinstance(obj, dict):
        raise LayoutError("an object must be a JSON object")
    kind = obj.get("kind")
    if kind not in CATALOGUE:
        raise LayoutError(f"kind must be one of: {', '.join(CATALOGUE)}")
    size = obj.get("size", CATALOGUE[kind]["size"])
    if not isinstance(size, (list, tuple)) or len(size) != 3:
        raise LayoutError("size must be [width, depth, height] in millimetres")
    built_in = obj.get("built_in", obj.get("fixed", False))  # `fixed` is the older name
    if not isinstance(built_in, bool):
        raise LayoutError("built_in must be true or false")
    parts = check_parts(obj.get("parts") or [])
    return {
        **({"parts": parts} if parts else {}),  # its own shape; without one, its kind's
        "id": obj["id"], "kind": kind, "label": _text(obj.get("label", kind), "label"),
        "position": _point(obj.get("position"), "position"),
        "size": [_size(s, f"an object's {side}") for s, side in zip(size, ("width", "depth", "height"))],
        "rotation": _number(obj.get("rotation", 0), "rotation") % 360,
        "elevation": _number(obj.get("elevation", 0), "elevation"),
        "colour": _colour(obj.get("colour", CATALOGUE[kind]["colour"]), "colour"),
        "built_in": built_in,
    }


def check(data):
    """A clean copy of a whole flat, or LayoutError saying what is wrong with it.

    Refused is only what could not be built: a value of the wrong type, a size that is not a
    finite number above zero, a wall without length, an opening that does not fit in its
    wall, a room without an area."""
    if not isinstance(data, dict):
        raise LayoutError("the flat must be a JSON object")
    apt = {"name": _text(data.get("name", ""), "name"), "notes": _text(data.get("notes", ""), "notes"),
           "wall_height": _size(data.get("wall_height"), "the ceiling height (wall_height)"),
           "wall_colour": _colour(data.get("wall_colour", "#f2efe8"), "wall_colour"),
           "walls": [], "openings": [], "rooms": [], "objects": []}

    def new_id(item, seen, what):
        i = item.get("id") if isinstance(item, dict) else None
        if not isinstance(i, str) or not ID.fullmatch(i):
            raise LayoutError(f"every {what} needs an id of lower-case letters, digits or hyphens")
        if i in seen:
            raise LayoutError(f"two {what}s have the id {i}")
        seen.add(i)
        return i

    seen = set()
    for w in data.get("walls") or []:
        i = new_id(w, seen, "wall")
        wall = {"id": i, "from": _point(w.get("from"), f"wall {i}'s start"), "to": _point(w.get("to"), f"wall {i}'s end"),
                "thickness": _size(w.get("thickness", 150), f"wall {i}'s thickness")}
        if w.get("colour") is not None:  # a wall of its own colour, e.g. bare brick
            wall["colour"] = _colour(w["colour"], f"wall {i}'s colour")
        if wall_length(wall) <= TINY:
            raise LayoutError(f"wall {i} has no length: it starts and ends at the same point")
        apt["walls"].append(wall)
    walls = {w["id"]: w for w in apt["walls"]}

    seen = set()
    for o in data.get("openings") or []:
        i = new_id(o, seen, "opening")
        op = {"id": i, "wall": o.get("wall"), "kind": o.get("kind"),
              "offset": _number(o.get("offset"), f"opening {i}'s offset"),
              "width": _size(o.get("width"), f"opening {i}'s width"),
              "height": _size(o.get("height"), f"opening {i}'s height"),
              "sill": _number(o.get("sill", 0), f"opening {i}'s sill")}
        if op["kind"] not in OPENING_KINDS:
            raise LayoutError(f"opening {i}: kind must be one of: {', '.join(OPENING_KINDS)}")
        if op["wall"] not in walls:
            raise LayoutError(f"opening {i} names the wall {op['wall']!r}, which does not exist. "
                              f"Walls: {', '.join(walls) or 'none'}")
        length, end, top = wall_length(walls[op["wall"]]), op["offset"] + op["width"], op["sill"] + op["height"]
        fix = f"Move, shrink or remove opening {i} first, or change it in the same way."
        if op["offset"] < 0 or end > length + TINY:
            raise LayoutError(f"opening {i} does not fit in wall {op['wall']}: it runs from {op['offset']:g} to {end:g} mm "
                              f"along the wall, which is {length:g} mm long. {fix}")
        if op["sill"] < 0 or top > apt["wall_height"] + TINY:
            raise LayoutError(f"opening {i} does not fit in wall {op['wall']}: it reaches from {op['sill']:g} to {top:g} mm "
                              f"above the floor, and the wall is {apt['wall_height']:g} mm high. {fix}")
        apt["openings"].append(op)

    seen = set()
    for r in data.get("rooms") or []:
        i = new_id(r, seen, "room")
        outline = r.get("outline")
        if not isinstance(outline, (list, tuple)) or len(outline) < 3:
            raise LayoutError(f"room {i} needs an outline of at least three [x, y] corners")
        room = {"id": i, "name": _text(r.get("name", i), "a room's name"),
                "outline": [_point(p, f"a corner of room {i}") for p in outline],
                "floor_colour": _colour(r.get("floor_colour", "#c9b08a"), "floor_colour")}
        if area(room["outline"]) <= TINY:
            raise LayoutError(f"room {i} has no area: its corners lie on one line, or its outline crosses itself")
        apt["rooms"].append(room)

    seen = set()
    for o in data.get("objects") or []:
        new_id(o, seen, "object")
        apt["objects"].append(check_object(o))
    return apt


# ------------------------------------------------------------------ what to warn about
def warnings(apartment, only=None):
    """Things a person would want to know: overlaps, walls, blocked doors, objects outside
    every room or the room's height. `only` is an object id."""
    out = []
    objs = apartment["objects"]
    for i, a in enumerate(objs):
        fa = footprint(a)
        za = (a["elevation"], a["elevation"] + a["size"][2])
        if only in (None, a["id"]):
            if room_of(apartment, a["position"]) is None:
                out.append(f"{a['id']} is not inside any room")
            if za[0] < -1 or za[1] > apartment["wall_height"] + 1:
                out.append(f"{a['id']} reaches from {za[0]:g} to {za[1]:g} mm above the floor; "
                           f"the ceiling is at {apartment['wall_height']:g} mm")
            for w in apartment["walls"]:
                if overlap(fa, wall_footprint(w)):
                    gaps = [o for o in apartment["openings"] if o["wall"] == w["id"]
                            and o["sill"] <= za[0] and za[1] <= o["sill"] + o["height"]]
                    solid, at = [], 0.0
                    for o in sorted(gaps, key=lambda o: o["offset"]):
                        solid.append((at, o["offset"]))
                        at = max(at, o["offset"] + o["width"])
                    solid.append((at, wall_length(w)))
                    if any(e - s > 1 and overlap(fa, wall_footprint(w, s, e)) for s, e in solid):
                        out.append(f"{a['id']} goes through wall {w['id']}")
            if a["kind"] != "rug":
                for o in apartment["openings"]:
                    if o["kind"] == "door" and overlap(fa, door_clearance(apartment, o)):
                        out.append(f"{a['id']} stands in the way of door {o['id']}")
        for b in objs[i + 1:]:
            if only not in (None, a["id"], b["id"]) or "rug" in (a["kind"], b["kind"]):
                continue
            zb = (b["elevation"], b["elevation"] + b["size"][2])
            if za[0] < zb[1] - 1 and zb[0] < za[1] - 1 and overlap(fa, footprint(b)):
                out.append(f"{a['id']} and {b['id']} overlap")
    return out


# ------------------------------------------------------------------ edits
NAMES = {"objects": "object", "walls": "wall", "openings": "opening", "rooms": "room"}


def find(apartment, group, item_id):
    """The object, wall, opening or room (`group` is "objects", "walls", ...) with that id."""
    for item in apartment[group]:
        if item["id"] == item_id:
            return item
    known = ", ".join(i["id"] for i in apartment[group]) or "none"
    raise LayoutError(f"there is no {NAMES[group]} with the id {item_id!r}. {NAMES[group].capitalize()}s: {known}")


def _new_id(apartment, group, base):
    taken = {i["id"] for i in apartment[group]}
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def add(apartment, group, item, base=None):
    """A new flat with one more object, wall, opening or room. Returns (flat, the new id).
    `item` is as in the flat's JSON, without an id; values that are None take their default."""
    new = copy.deepcopy(apartment)
    item = {k: v for k, v in item.items() if v is not None}
    item["id"] = _new_id(new, group, base or NAMES[group])
    new[group].append(item)
    return check(new), item["id"]


def change(apartment, group, item_id, **changes):
    """A new flat with some values of one object, wall, opening or room replaced (None leaves
    a value alone)."""
    new = copy.deepcopy(apartment)
    find(new, group, item_id).update({k: v for k, v in changes.items() if v is not None})  # empty parts: the kind's shape
    return check(new)


def remove(apartment, group, item_id):
    """A new flat without that object, wall, opening or room. A wall takes its openings with
    it. Returns (flat, what was removed: {"wall": {...}, "openings": [...]} and the like), so
    that it can be put back."""
    gone = {NAMES[group]: copy.deepcopy(find(apartment, group, item_id))}
    new = copy.deepcopy(apartment)
    new[group] = [i for i in new[group] if i["id"] != item_id]
    if group == "walls":
        gone["openings"] = [o for o in new["openings"] if o["wall"] == item_id]
        new["openings"] = [o for o in new["openings"] if o["wall"] != item_id]
    return check(new), gone


def add_object(apartment, kind, position, label=None, size=(None, None, None), built_in=None, **values):
    """A new flat with one more object. A side of `size` that is None is the kind's usual one;
    `built_in` left out is what the kind usually is."""
    if kind not in CATALOGUE:
        raise LayoutError(f"kind must be one of: {', '.join(CATALOGUE)}")
    size = [usual if side is None else side for side, usual in zip(size, CATALOGUE[kind]["size"])]
    return add(apartment, "objects", {"kind": kind, "position": position, "size": size,
                                      "built_in": CATALOGUE[kind].get("built_in", False) if built_in is None else built_in,
                                      "label": label if label is not None else kind.replace("-", " ").capitalize(),
                                      **values}, base=kind)


def set_wall_height(apartment, height):
    new = copy.deepcopy(apartment)
    new["wall_height"] = height
    return check(new)


def set_surface_colour(apartment, surface, colour):
    """Recolour the walls (`surface` = "walls") or one room's floor (`surface` = the room's id).

    A wall with a colour of its own (e.g. bare brick) keeps it."""
    new = copy.deepcopy(apartment)
    colour = _colour(colour, "colour")
    if surface == "walls":
        new["wall_colour"] = colour
        return new
    for room in new["rooms"]:
        if room["id"] == surface:
            room["floor_colour"] = colour
            return new
    raise LayoutError(f"surface must be 'walls' or a room id: {', '.join(r['id'] for r in new['rooms'])}")


# ------------------------------------------------------------------ telling a model about it
def describe(apartment):
    """The flat as a model needs it to plan an edit: places, sizes and what is where."""
    x1, y1, x2, y2 = bounds(apartment)
    rooms = []
    for r in apartment["rooms"]:
        xs, ys = [p[0] for p in r["outline"]], [p[1] for p in r["outline"]]
        rooms.append({"id": r["id"], "name": r["name"], "outline": r["outline"],
                      "spans_x": [min(xs), max(xs)], "spans_y": [min(ys), max(ys)],
                      "area_m2": round(area(r["outline"]) / 1e6, 1), "floor_colour": r["floor_colour"]})
    openings = []
    for o in apartment["openings"]:
        cx, cy = opening_centre(apartment, o)
        openings.append({**o, "centre": [round(cx), round(cy)]})
    objects = [{**o, "room": room_of(apartment, o["position"])} for o in apartment["objects"]]
    return {
        "name": apartment["name"],
        "conventions": ("Millimetres. x runs east (right on the plan), y north (up on the plan), z up. "
                        "An object's position is the middle of its footprint; size is [width, depth, height] "
                        "before turning; rotation is degrees counterclockwise seen from above, and at rotation 0 "
                        "the object's front (a sofa's seat side, a wardrobe's doors) faces south (-y); elevation "
                        "is its underside above the floor. A wall runs from `from` to `to` along its middle line; "
                        "an opening's offset is the distance from the wall's `from` end to the opening's near "
                        "edge, its sill the height of its underside above the floor."),
        "structure": ("Walls, openings, rooms and the ceiling height are the flat's structure, and objects with "
                      "built_in: true (radiators, fireplaces) are features of the flat. Change these only when "
                      "the person says the plan is wrong or asks for that change, never to make furniture fit."),
        "accuracy": apartment["notes"],
        "spans_x": [x1, x2], "spans_y": [y1, y2], "wall_height": apartment["wall_height"],
        "wall_colour": apartment["wall_colour"], "rooms": rooms,
        "walls": [{**w, "length": round(wall_length(w), 1)} for w in apartment["walls"]],
        "openings": openings, "objects": objects,
        "kinds": {k: {"default_size": v["size"]} for k, v in CATALOGUE.items()},
        "shapes": ("A kind has its usual shape; an object with `parts` has its own. " + SHAPES),
        "opening_kinds": list(OPENING_KINDS),
        "warnings": warnings(apartment),
    }
