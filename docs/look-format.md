# The look's data

A flat ([flat-format.md](flat-format.md)) says what is where, and in which colour. A look says how
it appears beyond that: surfaces, lamps, the sun, what is outside, and where a walk starts. It is
one JSON object beside the flat, in the flat's units (millimetres):

```json
{"start": [3450, 500], "look_at": [900, 4600], "sun_from": [-0.35, 1], "ground": 350,
 "surfaces": {"floor": "boards", "wall": "plaster", "trim": "satin"},
 "objects": {"sofa": {"finish": "weave"},
            "floor-lamp-shade": {"finish": "glow", "luminous_flux": 500}}}
```

Every key may be left out. `src/look.js` puts a look on the scene that `src/scene.js` builds of
the flat, and `scene_view.html` shows it. The server (`apartment_server/`) has no look yet: its
flats are shown in plain colours, as before.

| Key | Value | |
|---|---|---|
| `start` | `[x, y]` | Where the walk starts. With `look_at` only: one without the other is refused. Without them the walk starts where the flat's first room puts it. |
| `look_at` | `[x, y]` | The point the walk first looks towards. |
| `sun_from` | `[x, y]` | The way to the sun on the plan: `[0, 1]` is north, `[1, -1]` south-east. Only the direction counts, and `[0, 0]` is none: it is refused. The sun stands 35 degrees up. Left out: south-east, steeply. |
| `ground` | number | How far the ground outside lies below the floor: about 350 for a ground floor, 3000 more for each storey above it. With it, the page draws a lawn, a hedge, trees and the sky round the model, for a walker to see through the windows. Left out: nothing is outside. |
| `surfaces` | part → finish | The finish of what the flat has no object for, by what part of the flat it is: `floor`, `ceiling`, `wall`, `glass` (window panes), `trim` (doors, their linings, window frames and sills). |
| `objects` | object id → what is said of it | See below. An object without an entry is plain matt paint in its colour. |

What `objects` may say of an object:

| Key | Value | |
|---|---|---|
| `finish` | a finish's name | Its surface. All parts of an object have the one finish: what differs (a worktop, a handle) is an attached object. |
| `luminous_flux` | lumens | It is a lamp and lights what is near it: about 500 for a floor lamp, 900 for a ceiling lamp. |

A window pane is a bright, opaque surface in a flat without a look. With `ground` given there is
something to see outside, and the panes are looked through.

## The shadow under furniture

The page does not follow light from surface to surface, so the floor under a sofa would be as
bright as the open floor, and the sofa would seem to float. It puts a soft dark patch there
itself, under every object that stands on the floor: one attached to nothing, with an elevation of
0, and higher than 100 mm (a rug lies on the floor and gets none). Nothing in a look asks for it.
`src/scene.js` says which objects these are (`on_floor`); the server's scenes do not, and are
shown without the patch, as before.

## Finishes

The page draws every pattern itself. A pattern is tinted by the object's colour, except where it
has colours of its own. A finish the page does not know is shown as plain paint.

| Finish | |
|---|---|
| `boards`, `oak` | Floorboards; a parquet of short boards. |
| `table`, `veneer` | A wooden top, its grain along it; a wooden front or side, its grain upright. |
| `deck`, `palings` | Outdoor boards with open joints; an upright board fence. |
| `weave`, `pile` | Cloth; a rug. |
| `plaster`, `paint` | A wall; plain matt paint. |
| `satin`, `gloss`, `screen` | A lacquered or foiled front; black glass (a hob, an oven door); a TV's screen. |
| `tiles`, `marble` | Small tiles in a brick bond; a marble-effect top. |
| `steel`, `chrome`, `iron` | Brushed steel; polished metal; corrugated roofing iron. |
| `glass` | A pane one sees through. |
| `glow` | A lampshade: it shines, whatever the light on it. |
| `pegboard` | A white board with a hole every inch. |
| `brick`, `lawn`, `art` | Brickwork, grass, an abstract print: each in its own colours. |

After a colon, `y` turns a pattern on a level face by a quarter: `"boards:y"` runs the boards
north, not east.

## In a scene

`scene.json` and a scene built in the page are in metres. There a look is part of the scene: an
object may have `finish` and `luminous_flux`, and the scene `sun_from` and `ground`
(metres) beside its `camera`. `src/look.js` finds a flat's object in the scene by its `id`, and a
floor, wall or pane by its `part`: `src/scene.js` gives every object of the scene one of the two.
