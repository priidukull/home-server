# The connector's tools

<!-- Written by `pixi run python -m apartment_server.reference` from the server's tool list. Don't edit: change the tool in apartment_server/tools.py and run it again. -->

The edit link (`/e/<edit secret>/mcp`) is an MCP server over streamable HTTP. An AI model
that connects to it is given the instructions and the tools below, word for word. The
flat's data and what is refused or warned about are in [flat-format.md](flat-format.md).

## What the AI model is told on connecting

A rough 3D model of the person's flat, which these tools read and edit. Call get_layout before the first edit to learn the rooms, the coordinates and every id; call get_plan to see the floor plan as an image. The flat is a tree of nodes: a wall holds its openings, and an object can hold other objects, which move and go with it. All lengths are millimetres: convert feet and inches yourself. Furniture can be added, moved, changed and removed freely. Walls, openings (doors, windows, gaps), rooms, the ceiling height and objects marked built_in (radiators, fireplaces) are the flat itself: change them only when the person says the plan is wrong or asks for that change, never to make furniture fit. Each edit returns warnings (overlaps, objects through walls, blocked doors, objects outside every room): tell the person about them or fix them. An edit that could not be built is refused with the reason. Edits show within seconds on the 3D page whose address get_layout gives; there is no undo, and reset_to_original discards every change.

## How the tools are named

`get_` reads. `add_`, `change_` and `remove_` edit a node of the type named (`object`,
`wall`, `opening`, `room`), and `change_flat` the values of the flat itself. One exception
is deliberate: an object has `move_object` beside `change_object`, because moving
furniture is what the tools are mostly used for. `move_object` changes where an object
stands and what it is attached to; `change_object` everything else about it.

## What a tool answers

- **An edit that was made** answers with `done` (what was done, in words), `view` (the
  view link), `warnings` (a list of texts, empty when nothing looks wrong) and the changed
  node under its type: `object`, `wall`, `opening` or `room`. A removal answers
  with `removed` instead: the list of the nodes taken out, the named one first and then
  everything under it, so that they can be added again. `change_flat` answers with the
  flat's `ceiling_height` and `wall_colour`. An edit of an object lists that object's
  warnings; an edit of structure lists the whole flat's.
- **An edit that is refused** answers as an MCP tool error (`isError`) whose text is the
  reason. The flat, its file and its scene are then as they were.
- `get_layout` answers with the whole flat, and `get_plan` with a PNG image.

## The tools

### `get_layout`

The whole flat: how its tree, coordinates and units work, and its nodes (rooms, walls, openings and objects), each with its id, type, place and size; what is structure or built in, the kinds of object that can be added, the current warnings, a note on the model's accuracy, and the address of the 3D page.

No inputs.

### `get_plan`

The floor plan as an image: north up, a grid line every metre numbered in mm, each object outlined with its id (the thick side is its front), doors and windows named.

No inputs.

### `add_object`

Add a piece of furniture or another object. `kind` is one of get_layout's kinds; x, y (mm) is the middle of its footprint. For a thing that is none of the kinds (a piano, a bicycle), use kind "box", give its real size and a label, and its shape as `parts`: a list of boxes, cylinders and balls placed by shares of that size, as get_layout's `shapes` explains. Width, depth and height (mm) and `colour` (like #8a8f98) are the real thing's: no kind has a usual size or colour, so ask the person, or estimate and tell them what you assumed. `rotation` in degrees counterclockwise (at 0 the front faces south); `elevation` mm above the floor; `label` any text. `parent_id` attaches it to an object it belongs to and moves with (a lamp on a table): x, y are then from the middle of that object's footprint and `elevation` above its underside (a table's height puts a thing on it), as get_layout's conventions explain. `built_in` marks a feature of the flat (the default for a radiator or a fireplace): add one only when the person says the flat has it. Returns the new object with its id.

| Input | Type | |
|---|---|---|
| `kind` | text | required |
| `x` | number | required |
| `y` | number | required |
| `width` | number | required |
| `depth` | number | required |
| `height` | number | required |
| `colour` | text | required |
| `label` | text | optional |
| `rotation` | number | default 0 |
| `elevation` | number | default 0 |
| `built_in` | true or false | optional |
| `parts` | list of object | optional |
| `parent_id` | text | optional |

### `move_object`

Move or turn an object, with the objects attached to it. Give only what changes: x, y (mm, the middle of its footprint), rotation (degrees counterclockwise; at 0 the front faces south) or elevation (mm above the floor); for an attached object these are in its parent's frame, as get_layout's conventions explain. `parent_id` attaches it to another object, or with an empty text to none: it stays where it stands, and from then on moves with that object; x, y, rotation and elevation given with it are in the new parent's frame. Move an object marked built_in only when the person says the plan has it in the wrong place.

| Input | Type | |
|---|---|---|
| `object_id` | text | required |
| `x` | number | optional |
| `y` | number | optional |
| `rotation` | number | optional |
| `elevation` | number | optional |
| `parent_id` | text | optional |

### `change_object`

Resize, recolour, rename, retype or reshape an object. Give only what changes: width, depth, height (mm), colour (like #8a8f98), label (any text), kind (one of get_layout's kinds), built_in (whether it is a feature of the flat) or parts (its whole shape, as get_layout's `shapes` explains; an empty list gives it its kind's usual shape again). Objects attached to it stay where they are on it. Change an object marked built_in only when the person says the plan has it wrong.

| Input | Type | |
|---|---|---|
| `object_id` | text | required |
| `width` | number | optional |
| `depth` | number | optional |
| `height` | number | optional |
| `colour` | text | optional |
| `label` | text | optional |
| `kind` | text | optional |
| `built_in` | true or false | optional |
| `parts` | list of object | optional |

### `remove_object`

Take an object out of the flat, with the objects attached to it (to keep those, attach them elsewhere with move_object first). Remove one marked built_in only when the person says the flat does not have it. The answer holds the removed nodes, so that they can be added again.

| Input | Type | |
|---|---|---|
| `object_id` | text | required |

### `add_wall`

Add a wall from x1, y1 to x2, y2 (mm, along its middle line), `thickness` mm thick, as high as the ceiling. `colour` like #9c5a45 gives it a colour of its own. Returns the new wall with its id. This changes the flat's structure: do it only when the person says the plan is wrong or asks for this change, never to make furniture fit.

| Input | Type | |
|---|---|---|
| `x1` | number | required |
| `y1` | number | required |
| `x2` | number | required |
| `y2` | number | required |
| `thickness` | number | required |
| `colour` | text | optional |

### `change_wall`

Move, lengthen, shorten, thicken or recolour a wall. Give only what changes: x1, y1 (its `from` end), x2, y2 (its `to` end), thickness (mm) or colour. Its openings keep their offset from the `from` end; a change that leaves an opening outside the wall is refused. This changes the flat's structure: do it only when the person says the plan is wrong or asks for this change, never to make furniture fit.

| Input | Type | |
|---|---|---|
| `wall_id` | text | required |
| `x1` | number | optional |
| `y1` | number | optional |
| `x2` | number | optional |
| `y2` | number | optional |
| `thickness` | number | optional |
| `colour` | text | optional |

### `remove_wall`

Remove a wall, with the openings in it. The answer holds the removed nodes, so that they can be added again. This changes the flat's structure: do it only when the person says the plan is wrong or asks for this change, never to make furniture fit.

| Input | Type | |
|---|---|---|
| `wall_id` | text | required |

### `add_opening`

Add an opening to a wall. `kind` is door, window (it gets a pane) or gap (an open passage); `offset` is the distance in mm from the wall's `from` end to the opening's near edge; `width` and `height` in mm; `sill` is its underside above the floor (0 for a door). It must fit in the wall. For a door, `hinge` (from or to: the end of the opening its leaf hangs at) and `opens` (left or right of the wall, seen from its `from` end to its `to` end), as get_layout's conventions explain; ask the person if it matters. Returns the new opening with its id. This changes the flat's structure: do it only when the person says the plan is wrong or asks for this change, never to make furniture fit.

| Input | Type | |
|---|---|---|
| `wall_id` | text | required |
| `kind` | text | required |
| `offset` | number | required |
| `width` | number | required |
| `height` | number | required |
| `sill` | number | default 0 |
| `hinge` | text | optional |
| `opens` | text | optional |

### `change_opening`

Move or change a door, window or gap. Give only what changes: offset (mm from its wall's `from` end to its near edge), width, height, sill (mm), kind (door, window or gap), wall_id (to put it in another wall), or for a door hinge (from or to) and opens (left or right), which the person may ask for freely: they say how its leaf hangs, not where the door is. It must still fit in its wall. This changes the flat's structure: do it only when the person says the plan is wrong or asks for this change, never to make furniture fit.

| Input | Type | |
|---|---|---|
| `opening_id` | text | required |
| `offset` | number | optional |
| `width` | number | optional |
| `height` | number | optional |
| `sill` | number | optional |
| `kind` | text | optional |
| `wall_id` | text | optional |
| `hinge` | text | optional |
| `opens` | text | optional |

### `remove_opening`

Remove a door, window or gap; the wall closes there. The answer holds the removed opening, so that it can be added again. This changes the flat's structure: do it only when the person says the plan is wrong or asks for this change, never to make furniture fit.

| Input | Type | |
|---|---|---|
| `opening_id` | text | required |

### `add_room`

Add a room: its floor and its name. `outline` is its corners in order, [[x, y], ...] in mm, at least three; `floor_colour` like #c9b08a. A room has no walls of its own: add those with add_wall. Returns the new room with its id. This changes the flat's structure: do it only when the person says the plan is wrong or asks for this change, never to make furniture fit.

| Input | Type | |
|---|---|---|
| `name` | text | required |
| `outline` | list of list of number | required |
| `floor_colour` | text | required |

### `change_room`

Rename a room or recolour its floor (colour like #c8a87a), which the person may ask for freely, or change its outline (all its corners in order, [[x, y], ...] in mm). Give only what changes. Walls do not follow an outline: change them with change_wall. The outline is the flat's structure: change it only when the person says the plan is wrong or asks for this change, never to make furniture fit.

| Input | Type | |
|---|---|---|
| `room_id` | text | required |
| `name` | text | optional |
| `outline` | list of list of number | optional |
| `floor_colour` | text | optional |

### `remove_room`

Remove a room: its floor and its name. Its walls and objects stay. The answer holds the removed room, so that it can be added again. This changes the flat's structure: do it only when the person says the plan is wrong or asks for this change, never to make furniture fit.

| Input | Type | |
|---|---|---|
| `room_id` | text | required |

### `change_flat`

Change what belongs to the whole flat. Give only what changes: wall_colour (like #c8a87a; a wall with a colour of its own keeps it: recolour that one with change_wall; ceilings have the walls' colour) or trim_colour (of doors, their linings, window frames and sills), which the person may ask for freely, or ceiling_height (mm: every wall becomes that high; refused if an opening would no longer fit under it). The ceiling height is the flat's structure: change it only when the person says the plan is wrong or asks for this change, never to make furniture fit.

| Input | Type | |
|---|---|---|
| `ceiling_height` | number | optional |
| `wall_colour` | text | optional |
| `trim_colour` | text | optional |

### `reset_to_original`

Put the whole flat back exactly as it was first given: every change since is lost, and this cannot be taken back. Only when the person asks for it.

No inputs.
