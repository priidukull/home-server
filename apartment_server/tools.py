"""The connector's tools: what a person's AI model can call (MCP), and what it is told about each.

This file is the API and nothing else. A tool turns its typed inputs into one edit of
layout.py, has the store make it (store.py), and answers with the result and the warnings.
What an edit may do, and what is refused, is layout.py's; docs/tools.md is written from
the names, inputs and descriptions here (reference.py).
"""

from mcp.server.fastmcp import FastMCP, Image
from mcp.server.transport_security import TransportSecuritySettings

from . import layout, plan
from .store import Store

STRUCTURE = ("This changes the flat's structure: do it only when the person says the plan is wrong or asks for "
             "this change, never to make furniture fit.")


def make_mcp(store: Store, view_url: str, public: bool) -> FastMCP:
    """The connector: the tools a person's AI model gets."""
    mcp = FastMCP(
        "Flat model",
        instructions=(
            "A rough 3D model of the person's flat, which these tools read and edit. Call get_layout before the "
            "first edit to learn the rooms, the coordinates and every id; call get_plan to see the floor plan as "
            "an image. The flat is a tree of nodes: a wall holds its openings, and an object can hold other "
            "objects, which move and go with it. All lengths are millimetres: convert feet and inches yourself. "
            "Furniture can be added, moved, changed and removed freely. Walls, openings (doors, windows, gaps), "
            "rooms, the ceiling height and objects marked built_in (radiators, fireplaces) are the flat itself: "
            "change them only when the "
            "person says the plan is wrong or asks for that change, never to make furniture fit. Each edit "
            "returns warnings (overlaps, objects through walls, blocked doors, objects outside every room): tell "
            "the person about them or fix them. An edit that could not be built is refused with the reason. "
            "Edits show within seconds on the 3D page whose address get_layout gives; there is no undo, and "
            "reset_to_original discards every change."),
        stateless_http=True, json_response=True,
        # The Host check guards a server on localhost against rebound DNS names. A public
        # address is guarded by the secret in its path instead.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=not public,
                                                     allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*"]),
    )

    # ---- what a tool answers
    def done(what: str, type: layout.NodeType | None = None, node_id: str | None = None, **more) -> dict:
        """What an edit answers: for an object its own warnings, for structure the whole flat's."""
        result = {"done": what, "view": view_url, **more,
                  "warnings": layout.warnings(store.current, only=node_id if type == "object" else None)}
        if type:
            result[type] = node = layout.find(store.current, type, node_id)
            if node.get("built_in"):
                result["note"] = "This object is a built-in feature of the flat, not furniture."
        return result

    def applied(new: layout.Flat, what: str, type: layout.NodeType, node_id: str) -> dict:
        """Make `new` the flat, and answer for the node that was added or changed."""
        store.apply(new)
        return done(what, type, node_id)

    def removed(type: layout.NodeType, node_id: str) -> dict:
        """Take a node out with everything under it, and answer with what went."""
        new, gone = layout.remove(store.current, type, node_id)
        store.apply(new)
        under = f" and the {len(gone) - 1} under it" if len(gone) > 1 else ""
        return done(f"removed {type} {node_id}{under}", removed=gone)

    # ---- reading
    @mcp.tool()
    def get_layout() -> dict:
        """The whole flat: how its tree, coordinates and units work, and its nodes (rooms, walls, openings
        and objects), each with its id, type, place and size; what is structure or built in, the kinds of
        object that can be added, the current warnings, a note on the model's accuracy, and the address of
        the 3D page."""
        return {**layout.describe(store.current), "view": view_url}

    @mcp.tool()
    def get_plan() -> Image:
        """The floor plan as an image: north up, a grid line every metre numbered in mm, each object
        outlined with its id (the thick side is its front), doors and windows named."""
        return Image(data=plan.plan_png(store.current), format="png")

    # ---- objects
    @mcp.tool()
    def add_object(kind: str, x: float, y: float, width: float, depth: float, height: float, colour: str,
                   label: str | None = None, rotation: float = 0, elevation: float = 0, built_in: bool | None = None,
                   parts: list[dict] | None = None, parent_id: str | None = None) -> dict:
        """Add a piece of furniture or another object. `kind` is one of get_layout's kinds; x, y (mm) is the
        middle of its footprint. For a thing that is none of the kinds (a piano, a bicycle), use kind "box",
        give its real size and a label, and its shape as `parts`: a list of boxes, cylinders and balls placed
        by shares of that size, as get_layout's `shapes` explains. Width, depth and height (mm) and `colour`
        (like #8a8f98) are the real thing's: no kind has a usual size or colour, so ask the person, or
        estimate and tell them what you assumed. `rotation` in degrees counterclockwise (at 0 the front faces
        south); `elevation` mm above the floor; `label` any text. `parent_id` attaches it to an object it
        belongs to and moves with (a lamp on a table): x, y are then from the middle of that object's
        footprint and `elevation` above its underside (a table's height puts a thing on it), as get_layout's
        conventions explain. `built_in` marks a feature of the flat (the default for a radiator or a
        fireplace): add one only when the person says the flat has it. Returns the new object with its id."""
        new, oid = layout.add_object(store.current, kind, [x, y], [width, depth, height], colour, label, built_in=built_in,
                                     rotation=rotation, elevation=elevation, parts=parts, parent=parent_id)
        return applied(new, f"added {oid}", "object", oid)

    @mcp.tool()
    def move_object(object_id: str, x: float | None = None, y: float | None = None, rotation: float | None = None,
                    elevation: float | None = None, parent_id: str | None = None) -> dict:
        """Move or turn an object, with the objects attached to it. Give only what changes: x, y (mm, the
        middle of its footprint), rotation (degrees counterclockwise; at 0 the front faces south) or
        elevation (mm above the floor); for an attached object these are in its parent's frame, as
        get_layout's conventions explain. `parent_id` attaches it to another object, or with an empty text
        to none: it stays where it stands, and from then on moves with that object; x, y, rotation and
        elevation given with it are in the new parent's frame. Move an object marked built_in only when the
        person says the plan has it in the wrong place."""
        place = {"position": [x, y], "rotation": rotation, "elevation": elevation}
        new = (layout.change(store.current, "object", object_id, **place) if parent_id is None
               else layout.attach(store.current, object_id, parent_id or None, **place))
        return applied(new, f"moved {object_id}", "object", object_id)

    @mcp.tool()
    def change_object(object_id: str, width: float | None = None, depth: float | None = None,
                      height: float | None = None, colour: str | None = None, label: str | None = None,
                      kind: str | None = None, built_in: bool | None = None,
                      parts: list[dict] | None = None) -> dict:
        """Resize, recolour, rename, retype or reshape an object. Give only what changes: width, depth, height
        (mm), colour (like #8a8f98), label (any text), kind (one of get_layout's kinds), built_in (whether it is
        a feature of the flat) or parts (its whole shape, as get_layout's `shapes` explains; an empty list
        gives it its kind's usual shape again). Objects attached to it stay where they are on it. Change an
        object marked built_in only when the person says the plan has it wrong."""
        return applied(layout.change(store.current, "object", object_id, size=[width, depth, height], colour=colour,
                                     label=label, kind=kind, built_in=built_in, parts=parts),
                       f"changed {object_id}", "object", object_id)

    @mcp.tool()
    def remove_object(object_id: str) -> dict:
        """Take an object out of the flat, with the objects attached to it (to keep those, attach them
        elsewhere with move_object first). Remove one marked built_in only when the person says the flat does
        not have it. The answer holds the removed nodes, so that they can be added again."""
        return removed("object", object_id)

    # ---- structure
    @mcp.tool(description="Add a wall from x1, y1 to x2, y2 (mm, along its middle line), `thickness` mm thick, "
                          "as high as the ceiling. `colour` like #9c5a45 gives it a colour of its own. "
                          "Returns the new wall with its id. " + STRUCTURE)
    def add_wall(x1: float, y1: float, x2: float, y2: float, thickness: float,
                 colour: str | None = None) -> dict:
        new, wid = layout.add(store.current, "wall", {"from": [x1, y1], "to": [x2, y2], "thickness": thickness, "colour": colour})
        return applied(new, f"added wall {wid}", "wall", wid)

    @mcp.tool(description="Move, lengthen, shorten, thicken or recolour a wall. Give only what changes: x1, y1 (its "
                          "`from` end), x2, y2 (its `to` end), thickness (mm) or colour. Its openings keep their "
                          "offset from the `from` end; a change that leaves an opening outside the wall is refused. "
                          + STRUCTURE)
    def change_wall(wall_id: str, x1: float | None = None, y1: float | None = None, x2: float | None = None,
                    y2: float | None = None, thickness: float | None = None, colour: str | None = None) -> dict:
        return applied(layout.change(store.current, "wall", wall_id, thickness=thickness, colour=colour,
                                     **{"from": [x1, y1], "to": [x2, y2]}), f"changed wall {wall_id}", "wall", wall_id)

    @mcp.tool(description="Remove a wall, with the openings in it. The answer holds the removed nodes, so that they "
                          "can be added again. " + STRUCTURE)
    def remove_wall(wall_id: str) -> dict:
        return removed("wall", wall_id)

    @mcp.tool(description="Add an opening to a wall. `kind` is door, window (it gets a pane) or gap (an open "
                          "passage); `offset` is the distance in mm from the wall's `from` end to the opening's near "
                          "edge; `width` and `height` in mm; `sill` is its underside above the floor (0 for a door). "
                          "It must fit in the wall. For a door, `hinge` (from or to: the end of the opening its leaf hangs "
                          "at) and `opens` (left or right of the wall, seen from its `from` end to its `to` end), as "
                          "get_layout's conventions explain; ask the person if it matters. Returns the new opening "
                          "with its id. " + STRUCTURE)
    def add_opening(wall_id: str, kind: str, offset: float, width: float, height: float, sill: float = 0,
                    hinge: str | None = None, opens: str | None = None) -> dict:
        new, oid = layout.add(store.current, "opening", {"parent": wall_id, "kind": kind, "offset": offset, "width": width,
                                                         "height": height, "sill": sill, "hinge": hinge, "opens": opens})
        return applied(new, f"added opening {oid}", "opening", oid)

    @mcp.tool(description="Move or change a door, window or gap. Give only what changes: offset (mm from its wall's "
                          "`from` end to its near edge), width, height, sill (mm), kind (door, window or gap), "
                          "wall_id (to put it in another wall), or for a door hinge (from or to) and opens (left or "
                          "right), which the person may ask for freely: they say how its leaf hangs, not where the "
                          "door is. It must still fit in its wall. " + STRUCTURE)
    def change_opening(opening_id: str, offset: float | None = None, width: float | None = None,
                       height: float | None = None, sill: float | None = None, kind: str | None = None,
                       wall_id: str | None = None, hinge: str | None = None, opens: str | None = None) -> dict:
        return applied(layout.change(store.current, "opening", opening_id, offset=offset, width=width, height=height,
                                     sill=sill, kind=kind, parent=wall_id, hinge=hinge, opens=opens), f"changed opening {opening_id}", "opening", opening_id)

    @mcp.tool(description="Remove a door, window or gap; the wall closes there. The answer holds the removed "
                          "opening, so that it can be added again. " + STRUCTURE)
    def remove_opening(opening_id: str) -> dict:
        return removed("opening", opening_id)

    @mcp.tool(description="Add a room: its floor and its name. `outline` is its corners in order, [[x, y], ...] in "
                          "mm, at least three; `floor_colour` like #c9b08a. A room has no walls of its own: add "
                          "those with add_wall. Returns the new room with its id. " + STRUCTURE)
    def add_room(name: str, outline: list[list[float]], floor_colour: str) -> dict:
        new, rid = layout.add(store.current, "room", {"name": name, "outline": outline, "floor_colour": floor_colour})
        return applied(new, f"added room {rid}", "room", rid)

    @mcp.tool(description="Rename a room or recolour its floor (colour like #c8a87a), which the person may ask for "
                          "freely, or change its outline (all its corners in order, [[x, y], ...] in mm). Give only "
                          "what changes. Walls do not follow an outline: change them with change_wall. The outline "
                          "is the flat's structure: change it only when the person says the plan is wrong or asks "
                          "for this change, never to make furniture fit.")
    def change_room(room_id: str, name: str | None = None, outline: list[list[float]] | None = None,
                    floor_colour: str | None = None) -> dict:
        return applied(layout.change(store.current, "room", room_id, name=name, outline=outline, floor_colour=floor_colour),
                       f"changed room {room_id}", "room", room_id)

    @mcp.tool(description="Remove a room: its floor and its name. Its walls and objects stay. The answer holds the "
                          "removed room, so that it can be added again. " + STRUCTURE)
    def remove_room(room_id: str) -> dict:
        return removed("room", room_id)

    @mcp.tool(description="Change what belongs to the whole flat. Give only what changes: wall_colour (like #c8a87a; "
                          "a wall with a colour of its own keeps it: recolour that one with change_wall; ceilings "
                          "have the walls' colour) or trim_colour (of doors, their linings, window frames and sills), "
                          "which the person may ask for freely, or ceiling_height (mm: every wall becomes that high; refused "
                          "if an opening would no longer fit under it). The ceiling height is the flat's structure: "
                          "change it only when the person says the plan is wrong or asks for this change, never to "
                          "make furniture fit.")
    def change_flat(ceiling_height: float | None = None, wall_colour: str | None = None,
                    trim_colour: str | None = None) -> dict:
        store.apply(layout.change_flat(store.current, ceiling_height=ceiling_height, wall_colour=wall_colour, trim_colour=trim_colour))
        return done("changed the flat", **{k: store.current[k] for k in ("ceiling_height", "wall_colour", "trim_colour") if k in store.current})

    @mcp.tool()
    def reset_to_original() -> dict:
        """Put the whole flat back exactly as it was first given: every change since is lost, and this
        cannot be taken back. Only when the person asks for it."""
        store.reset()
        return done("the flat is as it was at the start")

    return mcp
