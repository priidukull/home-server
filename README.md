# home-server

A rough 3D model of a home that its owner walks through on a phone or a computer and changes by
talking to an AI model. A trial, to find out whether people care about this.

It is one HTML file without a server, the **home template**. A person gives the file to their AI
chat assistant (Claude, ChatGPT) and tells it about their home; the assistant puts the home into
the file as data and hands the file back; the person opens it in a browser, sees the home from
above and walks through it, and asks for changes the same way.

(The name is from an earlier version, in which a server held the flat and an AI model edited it
through a connector. Nothing of the server is left.)

## Making the file

```sh
npm run template                      # writes out/build-my-home-in-3d--read-the-note-inside.html
node template/build.ts <file.html>    # or writes it there
```

Both need Node 22.18 or later, and nothing else: Node runs the TypeScript as it is. The file's name
is the request, because a chat that is given the file alone may read only the name. How the file
gets to people is not decided.

## What to know

- **The home is plain data in the file,** in two blocks of JSON. The *flat* is one tree of nodes, in
  millimetres: walls with their openings (doors, windows, gaps), rooms, and objects, which can hold
  other objects (a lamp on a table). [docs/flat-format.md](docs/flat-format.md) explains it and
  [docs/sample-flat.json](docs/sample-flat.json) is a complete, made-up example. The *look* says
  what the page needs besides: finishes, lamps, the sun's side, a ground outside and where the walk
  starts ([docs/look-format.md](docs/look-format.md)).
- **The file ships empty** and says so when opened. It starts with a note that tells an AI model
  what to ask the person, what a good model has and how the data is written.
- **A real home is someone's home.** Keep a filled file out of any public repository. The page's
  title is the flat's `name`: the note asks for one that says nothing about its owner.
- **Nothing has a guessed size or colour.** Every object comes with its size and colour, every wall
  with its thickness, every floor and the walls with a colour. Without them the flat is refused.
- **A kind of object has only a usual shape,** in `src/catalogue.json`: a list of boxes, cylinders
  and balls placed by shares of the object's size. A thing that is none of the kinds (a piano) is a
  `box` with its own such list.
- **Only what can't be built is refused** (a size that is not above zero, a wall without length, an
  opening that doesn't fit its wall, a room without an area): the page shows the reason in place of
  the room, for the person to pass on to their AI model. Everything else is built and, where it
  looks wrong, listed under the page's i button: overlaps, objects through a wall, in a door's way
  or outside every room.
- **Labels are any text.** The page shows them as text only, never as markup.
- **The page saves nothing** but where the viewer last stood, in the browser. It loads three.js
  from a CDN, so it needs the internet.

## The parts

- `src/` turns a flat into what the page shows. Its modules go into the page as they are, with
  their types taken out.
  - `layout.ts`: the flat's rules. `check` gives a clean copy of a flat with every left-out value
    filled in, or says what can't be built; `warnings` lists what looks wrong.
  - `scene.ts`: the scene, one mesh per floor, ceiling, wall, window pane and object, for the page
    to hand straight to three.js. The shapes are simple enough to mesh here.
  - `look.ts` puts a look on such a scene.
  - `types.ts` holds the types of the data they hand to each other: a flat, a scene and a look.
  - `catalogue.json`: the kinds of object and their shapes.
- `template/` makes the home template.
  - `page.html` is the page: the overview, the walk, the finishes' patterns, the garden and sky
    outside, and the loading of the flat from the file itself. Its script is plain JavaScript. It
    comes from a rendering project, which is why it is one long script.
  - `note.txt` is the note the file starts with. It is the one place to read and change what is
    expected of a room. Its examples are written in it, and a test builds them.
  - `home.ts` makes the scene of the file's two blocks and names what is wrong with them.
  - `build.ts` writes the file: the page with the note, what the file says of itself and the
    modules put in, each at its `{{PLACE}}`. The note's `{{KINDS}}` and `{{FINISHES}}` are filled
    from the catalogue and the page. A place the build has nothing for stops it.

Node runs the `.ts` files as they are, with no build step, so they keep to the TypeScript that can
be left out (no `enum`, no `namespace`), and import each other by their `.ts` names.

## Tests

```sh
npm test                # src/ and the template, one capability a test; needs Node only
npm run typecheck       # the types of src/, template/ and the tests
npm run test:browser    # the built template in a browser set up as a phone
```

The last two need `npm install` once, and the last also `npx playwright install chromium`.

`tests/template.test.ts` builds the template from the repository and runs the code that is in the
built file: an empty file says it holds nothing yet, a small room put into its two blocks is built
with its look, broken data is named, and the note's kinds, finishes and examples are checked.

`tests/browser/page.test.ts` opens the built file in Chromium as a phone, with a small room in it:
it loads, a tap on the floor walks there and a drag only turns the view, the browser's own zoom
stays out of it, finishes, the sun and the garden show as the look says, a changed file opens
where the viewer stood, and an empty or broken file says so. The browser gets three.js from
`node_modules` in place of the CDN, so the tests need no internet.

## Licence

MIT, see `LICENSE`.
