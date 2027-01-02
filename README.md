# home-server

A rough 3D model of a flat that its owner looks at on a phone and changes by talking to
an AI model. A trial, to find out whether people care about this: one server process
serves one flat, and nothing here is built for scale.

The person gets two links. The **view link** opens a page that shows the model from above
and lets them walk through it; it can change nothing. The **edit link** is an MCP
connector: their AI model (e.g. Claude) calls tools on this server to move furniture, or
to correct walls, doors and rooms. An open page shows each change within a few seconds.

## Running it

It needs [pixi](https://pixi.sh), which installs Python and the few packages it uses
(macOS on Apple silicon is the only platform set up so far).

```sh
pixi run python -m apartment_server
```

This serves the made-up sample flat (`apartment_server/sample_apartment.json`) from
`out/apartment` on port 8770 and prints the two links and a text for the person to paste
into their AI agent. Open the view link in a browser. To connect Claude Code:

```sh
claude mcp add --transport http my-flat http://127.0.0.1:8770/e/<edit secret>/mcp
```

Then ask it, for example, to read the flat's layout and move the sofa under the window.

Options: `--apartment <flat.json>` (read only when the data folder is new), `--data
<folder>`, `--port <number>`, `--public-url <https address>`, `--lan`.

## What to know

- **The flat is plain data, one tree of nodes,** in millimetres: walls, rooms and objects;
  a wall holds its openings (doors, windows, gaps), and an object can hold other objects
  (the sample's TV on its cabinet). A node with a parent is placed relative to it, so it
  moves with it, and is removed with it. The sample shows the format and
  [docs/flat-format.md](docs/flat-format.md) explains it. Its first version is authored by
  whoever runs the server, e.g. from a sketch.
- **A real flat is someone's home.** Keep its JSON and its data folder out of any public
  repository. The page's title is the flat's `name`: give it one that says nothing about
  its owner.
- **The links are the only protection.** Each holds its own unguessable secret. Whoever
  has the edit link can change everything; for new links, use a new data folder.
- **The server listens on this machine only.** A phone reaches it through a tunnel or
  proxy of your choice; `--public-url` makes the printed links use that address. For a
  phone on the same Wi-Fi, `--lan` listens on this machine's address in the local network
  instead (with a VPN on: `--lan <this machine's Wi-Fi address>`). Anyone on that network
  who has a link can then use it, and the links travel unencrypted.
- **Only what can't be built is refused** (a size that is not above zero, a wall without
  length, an opening that doesn't fit its wall, a room without an area), with the reason.
  Everything else is done and, where it looks wrong, answered with warnings: overlaps,
  objects through a wall, in a door's way or outside every room.
- **Nothing has a guessed size or colour.** Every object comes with its size and colour,
  every wall with its thickness, every floor and the walls with a colour: in the flat's
  JSON, and when the AI model adds one. Without them the flat or the edit is refused.
- **A kind of object has only a usual shape,** in `apartment_server/catalogue.json`: a
  list of boxes, cylinders and balls placed by shares of the object's size. A thing that is none of the kinds (a piano) is added as a
  `box` with its own such list, which the AI model writes itself.
- **There is no undo.** Reset returns the flat exactly as it was authored.
- **Labels are any text.** The pages show them as text only, never as markup.
- The data folder holds `state.json` (the flat as it is, as it was authored, and the
  secrets) and `scene/` (what the page shows), which is rebuilt at every change.
- The page loads three.js from a CDN, so it needs the internet.

## An edit, start to finish

The person says "put the sofa by the south wall". Their AI model calls the tool
`move_object` with `{"object_id": "sofa", "x": 2600, "y": 700}`, and on the sample flat
the server answers:

```json
{
  "done": "moved sofa",
  "view": "http://127.0.0.1:8770/v/<view secret>/",
  "warnings": ["sofa and tv-cabinet overlap", "sofa and tv overlap",
               "sofa and dining-table overlap", "sofa and chair-south overlap"],
  "object": {"id": "sofa", "type": "object", "kind": "sofa", "label": "Sofa",
             "position": [2600.0, 700.0], "size": [2000.0, 900.0, 800.0], "rotation": 0.0,
             "elevation": 0.0, "colour": "#8a8f98", "built_in": false}
}
```

The move is made and shows on the open page; the warnings are for the AI model to tell
the person about, or to fix. An edit that can't be built is refused instead, and nothing
changes: moving the front door to an offset of 9000 mm answers with the error "opening
front-door does not fit in wall north: it runs from 9000 to 9900 mm along the wall, which
is 8000 mm long. Move, shrink or remove opening front-door first, or change it in the same
way."

## Reference

- [docs/tools.md](docs/tools.md): every tool of the connector, its inputs, and what the AI
  model is told. Written from the server's own tool list by
  `pixi run python -m apartment_server.reference`; run it after changing a tool.
- [docs/flat-format.md](docs/flat-format.md): the flat's JSON, what is refused and what is
  warned about.

## The parts

- `apartment_server/`, from the inside out:
  - `layout.py`: the flat's rules and every edit, as plain data in and out. It knows
    nothing of meshes, files or the web.
  - `scene.py` (the scene folder: one mesh per floor, wall, window pane and object) and
    `plan.py` (a floor plan image for the AI model) turn a flat into something to look at.
    No CAD program is involved: the shapes are simple enough to mesh in Python.
  - `store.py`: the flat on disk, and the one way to change it: build, then save.
  - `tools.py`: the MCP tools. Each is its inputs, its description and one call of
    `layout.py`.
  - `server.py`: the two links, the web application and the command line.
  - `reference.py` writes `docs/tools.md`.
- `src/` is the start of a move to one page without a server, in TypeScript: `scene.ts` builds
  the same shapes as `scene.py`, for a page to hand straight to three.js, and `layout.ts` holds
  the few things it needs from `layout.py`, and fills in the values a flat may leave out.
  `look.ts` puts a look on such a scene: finishes, lamps, the sun's side, a ground outside and
  where the walk starts ([docs/look-format.md](docs/look-format.md)). They also know a node the server does not yet:
  a `recess`, a box-shaped hole in an object, such as the one a sink's bowl hangs in. The home
  template uses them; the server does not yet. They read `apartment_server/catalogue.json`. `types.ts` holds the types of the data they
  hand to each other: a flat, a scene and a look. Node runs the files as they are, with no build step,
  so they keep to the TypeScript that can be left out (no `enum`, no `namespace`), and import each
  other by their `.ts` names.
- `template/` makes the **home template**: one HTML file without a server, for anyone to give to
  their AI chat agent. The file holds a flat and a look as two blocks of JSON and builds the
  scene itself when it opens. It ships empty, and says so when opened. The agent puts
  the person's room into the two blocks and hands the file back.
  - `note.txt` is the note the file starts with. It tells the agent what to ask, what a good
    room has and how the data is written. It is the one place to read and change what is
    expected of a room. Its examples are written in it, and a test builds them. The build
    fills its `{{KINDS}}` and `{{FINISHES}}`, and stops at a place it has nothing for.
  - `home.ts` makes the scene of the file's two blocks and names what is wrong with them.
    `load.ts` is the page's loading: from the file itself, into the walk, at the spot where the
    viewer last stood.
  - `build.ts` writes the file from `scene_view.html`, `src/`, the catalogue and the above.
    The modules go into the page as JavaScript: their types are taken out.
    What the template's page differs in from `scene_view.html` is one list of changes there.
    Each must find its place in the page exactly once, or the build stops and says which.
- `scene_view.html` is the page that shows a scene folder. It comes from a rendering
  project, which is why it knows about lights and textures that a flat here doesn't use.
  It also draws what a look asks for: a finish's pattern on a thing, a soft shadow under what
  the scene says stands on the floor, and
  a garden and sky outside for a walker. A scene without a look, such as the server's, is shown
  as before. `scene_view.py` serves the page for any scene folder.

## The home template

```sh
npm run template                      # writes out/build-my-home-in-3d--read-the-note-inside.html; needs Node 22.18 or later
node template/build.ts <file.html>    # or writes it there
```

The file's name is the request, because a chat that is given the file alone may read only
the name. How the file gets to people is not decided. It loads three.js from a CDN, as the page does.

## Tests

```sh
pixi run python tests/test_apartment_server.py     # about a minute
pixi run python tests/test_scene.py                 # scene.py, one capability a check
npm test                                            # the same checks of src/scene.ts, and src/layout.ts, src/look.ts and the home template; needs Node 22.18 or later
npm run typecheck                                   # the types of src/, template/ and the tests; needs `npm install` once
pixi run python tests/test_scene_view.py
uv run --no-project --with playwright python tests/test_scene_view.py   # also in a phone browser
```

The last needs `uv run --no-project --with playwright playwright install chromium` once.

`tests/template.test.ts` builds the template from the repository and runs the code that is in
the built file: an empty file says it holds nothing yet, a small room put into its two blocks is built
with its look, broken data is named, and the note's kinds, finishes and examples are checked.
No test opens the template in a browser.

## Licence

MIT, see `LICENSE`.
