# The flat's data

A flat is one JSON object: the file given to `--apartment`, and what the tools read and
change. `apartment_server/sample_apartment.json` is a complete, made-up example, and
`apartment_server/layout.py` holds the rules described here.

## Conventions

- Lengths are millimetres. x runs east (right on the plan), y north (up on the plan), z
  up. The origin is any corner of the plan you choose.
- A colour is `#rrggbb`.
- An id is lower-case letters, digits and hyphens, and is unique among its group (walls,
  openings, rooms, objects). You give the ids in the authored flat; the server makes one
  for what a tool adds.
- A label, a name and the notes are any text. They are shown as text, never as markup.

## The flat

| Key | Value | |
|---|---|---|
| `name` | text | The page's title. Give one that says nothing about the owner. Empty if left out. |
| `notes` | text | One note on how accurate the model is; the AI model is given it. Empty if left out. |
| `wall_height` | number | The ceiling height. Every wall is this high. Required. |
| `wall_colour` | colour | The colour of walls without one of their own. Required. |
| `walls` | list | See below. |
| `openings` | list | See below. |
| `rooms` | list | See below. |
| `objects` | list | See below. |

Any of the four lists may be empty or left out, but a flat with nothing to show at all
can't be built.

## A wall

```json
{"id": "south", "from": [0, 0], "to": [8000, 0], "thickness": 250}
```

| Key | Value | |
|---|---|---|
| `id` | id | Required. |
| `from`, `to` | [x, y] | The ends of its middle line. Required; they must differ. |
| `thickness` | number | Required, above zero. |
| `colour` | colour | Optional: a colour of its own, e.g. bare brick. |

## An opening

```json
{"id": "front-door", "wall": "north", "kind": "door", "offset": 4000, "width": 900, "height": 2100}
```

| Key | Value | |
|---|---|---|
| `id` | id | Required. |
| `wall` | a wall's id | The wall it is in. Required. |
| `kind` | `door`, `window` or `gap` | A window gets a glass pane; a gap is an open passage. Required. |
| `offset` | number | From the wall's `from` end to the opening's near edge. Required. |
| `width`, `height` | number | Required, above zero. |
| `sill` | number | Its underside above the floor. 0 if left out. |

An opening must fit in its wall: `offset` at least 0, `offset + width` at most the wall's
length, `sill` at least 0 and `sill + height` at most `wall_height`.

## A room

```json
{"id": "living", "name": "Living room and kitchen", "outline": [[0, 0], [4800, 0], [4800, 4300], [0, 4300]], "floor_colour": "#c9a878"}
```

| Key | Value | |
|---|---|---|
| `id` | id | Required. |
| `name` | text | The id if left out. |
| `outline` | list of [x, y] | Its corners in order, at least three, enclosing an area. Required. |
| `floor_colour` | colour | Required. |

A room is a floor and a name. It has no walls of its own: walls are separate, and do not
follow when an outline changes. The first room is where the page's walk starts.

## An object

```json
{"id": "sofa", "kind": "sofa", "label": "Sofa", "position": [1400, 3780], "size": [2000, 900, 800], "colour": "#8a8f98"}
```

| Key | Value | |
|---|---|---|
| `id` | id | Required. |
| `kind` | one of the kinds | Chooses the shape. Required. |
| `position` | [x, y] | The middle of its footprint. Required. |
| `size` | [width, depth, height] | Before turning. Required, each above zero. |
| `colour` | colour | Required. |
| `label` | text | The kind if left out. |
| `rotation` | number | Degrees counterclockwise seen from above. At 0 the front (a sofa's seat side) faces south. 0 if left out. |
| `elevation` | number | Its underside above the floor. 0 if left out. |
| `built_in` | true or false | A feature of the flat, such as a radiator, not furniture. False if left out. It blocks nothing: it tells the AI model what not to move while rearranging. |
| `parts` | list of parts | Optional: a shape of its own instead of its kind's. |

No kind has a size or a colour of its own, and neither has a wall or a floor: each is
given with the thing, so that no flat gets guessed values.

### Kinds and shapes

`apartment_server/catalogue.json` lists the kinds, each with its shape; a kind without one
is a plain box. `get_layout` gives the list to the AI model.

A shape is a list of parts, each placed by shares of the object's own size, so the shape
follows when the object is resized. x runs from 0 (its left, seen from the front) to 1, y
from 0 (front) to 1 (back), z from 0 (underside) to 1 (top).

```json
{"shape": "box", "from": [0, 0.75, 0], "to": [1, 1, 1]}
{"shape": "cylinder", "centre": [0.5, 0.5], "bottom": 0, "top": 0.28, "radius": 0.275}
{"shape": "ball", "centre": [0.5, 0.5, 0.8356], "radius": 0.475}
```

A cylinder stands upright. A radius is a share of the smaller of width and depth, so 0.5
fills it. Values beyond 0 to 1 stick out of the object's size; the warnings and the plan
go by the size alone. A thing that is none of the kinds is a `box` with parts of its own.

## What is refused

Only what can't be built, with the reason:

- a value of the wrong type: text where a number belongs, a colour that is not `#rrggbb`,
  a kind that is not on the list;
- a required value that is missing;
- a size, thickness or radius that is not a finite number above zero;
- a wall whose ends are the same point;
- an opening that names no existing wall or does not fit in its wall;
- a room with fewer than three corners or without an area;
- a part of an unknown shape, a box without a size along an axis, a cylinder without a
  height;
- a model that FreeCAD fails to build, or a flat with nothing to show.

A refused edit changes nothing. Removing a wall removes its openings with it.

## What is warned about

Everything else is done. An edit's answer lists what looks wrong:

- `sofa and tv overlap`: two objects' footprints and heights overlap (a rug overlaps
  nothing);
- `sofa goes through wall south`: an object crosses a wall where the wall is solid;
- `sofa stands in the way of door front-door`: an object stands within a door's width in
  front of or behind it (a rug doesn't);
- `sofa is not inside any room`: its middle is in no room's outline;
- `shelf reaches from 0 to 2700 mm above the floor; the ceiling is at 2600 mm`.

There is no undo. `reset_to_original` returns the flat exactly as it was authored.
