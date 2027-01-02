# The flat's data

A flat is one JSON object: what lies in the home template's `flat` block, and what an AI model
writes there. `src/layout.ts` holds the rules described here (`check` and `warnings`).

```json
{"name": "Sample", "notes": "How accurate this is.", "ceilingHeight": 2600, "wallColour": "#f2efe8", "nodes": [ ... ]}
```

| Key | Value | |
|---|---|---|
| `name` | text | The page's title. Give one that says nothing about the owner. Required, not empty. |
| `notes` | text | One note on how accurate the model is; the AI model is given it. Empty if left out. |
| `ceilingHeight` | number | Every wall is this high. Required, above zero. |
| `wallColour` | colour | The colour of walls without one of their own, and of the ceilings. Required. |
| `trimColour` | colour | The colour of doors, their linings, window frames and sills. The walls' colour if left out. |
| `nodes` | list of nodes | Everything in the flat. May be empty, but a flat with nothing to show can't be built. |

## The tree

Everything in the flat is a node, and the nodes form one tree under the flat:

```
flat
├─ wall
│  └─ opening  a door, a window or a gap
├─ room        a floor and a name
└─ object      furniture, or a feature such as a radiator
   ├─ object   a thing that belongs to another: a lamp on a table
   └─ recess   a box-shaped hole in it
```

| Key | Value | |
|---|---|---|
| `id` | id | Lower-case letters, digits and hyphens, not starting with a hyphen; unique among all nodes. Required. |
| `type` | `wall`, `opening`, `room`, `object` or `recess` | Required. |
| `parent` | another node's id | An opening's is its wall: required. A recess's is the object it is cut out of: required. An object's is the object it is attached to: optional, and without one it stands on the floor. A wall and a room have none. |

Two rules hold for a node with a parent:

- **It is placed in its parent's frame,** so it moves with its parent: an opening along
  its wall, an attached object with the object that holds it.
- **It is removed with its parent:** a wall takes its openings, an object what is attached
  to it and its recesses.

The nodes are a plain list, and their order means little: the first room is where the
page's walk starts.

A room does not hold the objects in it, and has no walls of its own. Which room an object
is in is worked out from where it stands, so an object carried through a doorway changes
room without more; a wall between two rooms belongs to neither.

The flat has one level: there are no storeys.

## Conventions

- Lengths are millimetres. x runs east (right on the plan), y north (up on the plan), z
  up. The origin is any corner of the plan you choose.
- A colour is `#rrggbb`.
- A label, a name and the notes are any text. They are shown as text, never as markup.
- A value given as `null` is refused: what is not known is left out.

## A wall

```json
{"id": "south", "type": "wall", "from": [0, 0], "to": [8000, 0], "thickness": 250}
```

| Key | Value | |
|---|---|---|
| `from`, `to` | [x, y] | The ends of its middle line. Required; they must differ. |
| `thickness` | number | Required, above zero. |
| `colour` | colour | Optional: a colour of its own, e.g. bare brick. |

## An opening

```json
{"id": "front-door", "type": "opening", "parent": "north", "kind": "door", "offset": 4000, "width": 900, "height": 2100}
```

| Key | Value | |
|---|---|---|
| `kind` | `door`, `window` or `gap` | A window gets a glass pane; a gap is an open passage. Required. |
| `offset` | number | From the wall's `from` end to the opening's near edge. Required. |
| `width`, `height` | number | Required, above zero. |
| `sill` | number | Its underside above the floor. 0 if left out. |
| `hinge` | `from` or `to` | A door's only: the end of the opening its leaf hangs at, the one nearer the wall's `from` or `to` end. `from` if left out. |
| `opens` | `left` or `right` | A door's only: the side of the wall its leaf opens to, seen walking from the wall's `from` end to its `to` end. `left` if left out. |

An opening must fit in its wall: `offset` at least 0, `offset + width` at most the wall's
length, `sill` at least 0 and `sill + height` at most `ceilingHeight`.

A door is drawn as a lining with its leaf standing open, square to the wall; a door wider
than 1300 mm has two leaves, one at each end. A window is drawn as a frame with a pane and
a sill board, and with a post in the middle if it is wider than 1000 mm. A gap is an empty
hole. These sizes and the profiles' are the same for every flat (`src/scene.ts`
has them): the format says where a door or window is, not what it is made of.

## A room

```json
{"id": "living", "type": "room", "name": "Living room and kitchen", "outline": [[0, 0], [4800, 0], [4800, 4300], [0, 4300]], "floorColour": "#c9a878"}
```

| Key | Value | |
|---|---|---|
| `name` | text | The id if left out. |
| `outline` | list of [x, y] | Its corners in order, at least three, enclosing an area. Required. |
| `floorColour` | colour | Required. |

## An object

```json
{"id": "tv-cabinet", "type": "object", "kind": "cabinet", "label": "TV cabinet", "position": [1400, 350], "size": [1600, 400, 500], "rotation": 180, "colour": "#e6e1d8"}
{"id": "tv", "type": "object", "parent": "tv-cabinet", "kind": "tv", "label": "TV", "position": [0, 0], "elevation": 500, "size": [1250, 60, 720], "colour": "#1c1c1e"}
```

| Key | Value | |
|---|---|---|
| `kind` | one of the kinds | Chooses the shape. Required. |
| `position` | [x, y] | The middle of its footprint. Required. |
| `size` | [width, depth, height] | Before turning. Required, each above zero. |
| `colour` | colour | Required. |
| `label` | text | The kind if left out. |
| `rotation` | number | Degrees counterclockwise seen from above. At 0 the front (a sofa's seat side) faces south. 0 if left out. |
| `elevation` | number | Its underside above the floor. 0 if left out. |
| `builtIn` | true or false | A feature of the flat, such as a radiator, not furniture. False if left out. It blocks nothing: it tells the AI model what not to move while rearranging. |
| `parts` | list of parts | Optional: a shape of its own instead of its kind's. |

For an object without a parent, `position`, `rotation` and `elevation` are on the plan
and above the floor. For an object with one, they are measured from the parent: `position` from the middle of its footprint, in directions
turned with it (at the parent's rotation 0, x east and y north); `rotation` added to the
parent's; `elevation` above the parent's underside. The TV above stands in the middle of
its cabinet, turned as the cabinet is, on the cabinet's 500 mm top. Its size is its own:
resizing the parent neither moves nor resizes it.

No kind has a size or a colour of its own, and neither has a wall or a floor: each is
given with the thing, so that no flat gets guessed values.

### Kinds and shapes

`src/catalogue.json` lists the kinds, each with its shape; a kind without one
is a plain box. The template's note gives the list to the AI model.

A shape is a list of parts, each placed by shares of the object's own size, so the shape
follows when the object is resized. x runs from 0 (its left, seen from the front) to 1, y
from 0 (front) to 1 (back), z from 0 (underside) to 1 (top).

```json
{"shape": "box", "from": [0, 0.75, 0], "to": [1, 1, 1]}
{"shape": "cylinder", "centre": [0.5, 0.5], "bottom": 0, "top": 0.28, "radius": 0.275}
{"shape": "ball", "centre": [0.5, 0.5, 0.8356], "radius": 0.475}
```

A cylinder stands upright. A radius is a share of the smaller of width and depth, so 0.5
fills it. Values beyond 0 to 1 stick out of the object's size; the warnings
go by the size alone. A thing that is none of the kinds is a `box` with parts of its own.

Parts are a value of their object, not nodes: they have no id, and are placed by shares
rather than millimetres. To make a thing of pieces that can each be named, moved and
coloured, attach objects to an object instead.

## A recess

```json
{"id": "worktop-hole", "type": "recess", "parent": "worktop", "position": [0, 10], "size": [540, 505, 28]}
```

A box-shaped hole in an object: what a sink's bowl hangs in, or an inset hob lies in.

| Key | Value | |
|---|---|---|
| `parent` | an object's id | The object it is cut out of. Required. |
| `position` | [x, y] | The middle of the hole. Required. |
| `size` | [width, depth, height] | Required. |
| `elevation` | number | Its underside above the object's underside. 0 if left out. |

`position` and `elevation` are measured from the object as an attached object's are, and
the hole is square to the object: it has no rotation of its own. It is taken out of the
boxes among the object's parts; cylinders and balls stay whole. It cuts no other object, so
a hole through a worktop into the unit below is two recesses, one in each. The part of a
recess that lies outside its object cuts nothing, so a hole that is to be open at the top
may reach above it. An object that its recesses leave nothing of is not shown.

## What is refused

Only what can't be built, with the reason:

- a value of the wrong type: text where a number belongs, a colour that is not `#rrggbb`,
  a kind that is not on the list, a type that is not one of the five;
- a required value that is missing;
- an id that two nodes share, or one that is not lower-case letters, digits and hyphens, or
  starts with a hyphen;
- a parent that does not exist or is of the wrong type, and an object attached to itself,
  directly or through other objects; a wall or a room that is given a parent;
- a size, thickness or radius that is not a finite number above zero;
- a wall whose ends are the same point;
- an opening that does not fit in its wall;
- a room with fewer than three corners or without an area;
- a part of an unknown shape, a box without a size along an axis, a cylinder without a
  height;
- a flat with nothing to show, or with a size or position too large to show (beyond a
  thousand kilometres).

The page shows the reason in place of the room, for the person to pass on to their AI model.

## What is warned about

Everything else is built. The page lists what looks wrong, under its i button:

- `sofa and tv overlap`: two objects overlap in footprint and height (a rug
  overlaps nothing, and neither does an object with one it is attached to);
- `sofa goes through wall south`: an object crosses a wall where the wall is solid (a wall is
  built half its thickness longer at each end, to fill corners);
- `sofa stands in the way of door front-door`: an object stands within a door's width in
  front of or behind it (a rug doesn't);
- `sofa is not inside any room`: its middle is in no room's outline;
- `shelf reaches from 0 to 2700 mm above the floor; the ceiling is at 2600 mm`.
