// template/build.ts, one capability a test: the home template built from the repository, and what it
// must hold and do. What is run is the code in the built page itself, taken out of it by modulesOf.
import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { block, built, sources, modulesOf, withBlocks } from "../template/build.ts";
import type { Scene } from "../src/types.ts";

const SOURCES = sources(), PAGE = built(SOURCES);

const note = (page: string) => page.split("<!--\n")[1].split("-->")[0];
const read = (page: string) => modulesOf(page).home.read(block(page, "flat"), block(page, "look"));
const sceneIn = (page: string) => read(page).scene;
const named = (scene: Scene, label: string) => scene.objects.find((o) => o.label === label)!;

// A small room as its owner's AI model would write it: nothing filled in that may be left out.
const ROOM = { name: "Test", ceilingHeight: 2500, wallColour: "#ffffff", nodes: [
  { id: "w", type: "wall", from: [0, 0], to: [3000, 0], thickness: 100 },
  { id: "v", type: "opening", parent: "w", kind: "window", offset: 500, width: 800, height: 1000, sill: 900 },
  { id: "r", type: "room", name: "Room", outline: [[0, 0], [3000, 0], [3000, 3000], [0, 3000]], floorColour: "#886644" },
  { id: "sofa", type: "object", kind: "sofa", label: "Sofa", position: [1000, 1000], size: [2000, 900, 800], colour: "#808080" },
] };
const inRoom = (...nodes: object[]) => ({ ...ROOM, nodes: [...ROOM.nodes, ...nodes] });

test("T1 the built page holds nothing yet: no node, no object's look, no place to start, and it says so in words for the person", () => {
  const flat = JSON.parse(block(PAGE, "flat")), look = JSON.parse(block(PAGE, "look"));
  assert.deepEqual([flat.nodes, look.objects, "start" in look, "lookAt" in look], [[], {}, false, false]);
  assert.throws(() => sceneIn(PAGE), (e: Error) => e.name === "NoHome" && e.message.startsWith("There is nothing in this file yet."));
});

test("T2 a room and its look put into the two blocks are built by the page's own code, with what the room leaves out filled in", () => {
  const look = { ground: 350, surfaces: { floor: "boards" }, objects: { sofa: { finish: "weave" } } };
  const scene = sceneIn(withBlocks(PAGE, JSON.stringify(ROOM), JSON.stringify(look)));
  assert.equal(scene.document, "Test");
  assert.deepEqual(scene.objects.map((o) => o.label), ["Floor Room", "Ceiling Room", "Wall w", "Glass w 1", "Doors and frames w", "Sofa"]);
  assert.equal(named(scene, "Sofa").mesh.faces.length > 12, true); // a sofa's shape, not one box
  assert.deepEqual([named(scene, "Sofa").finish, named(scene, "Floor Room").finish, scene.ground], ["weave", "boards", 0.35]);
});

test("T3 a room's data that can't be shown is refused by the page's own code, with the reason", () => {
  const twice = inRoom({ ...ROOM.nodes[3] });
  assert.throws(() => sceneIn(withBlocks(PAGE, JSON.stringify(twice), "{}")), /^LayoutError: two nodes have the id sofa: an object and an object\./);
  assert.throws(() => sceneIn(withBlocks(PAGE, JSON.stringify(ROOM), '{"start": [1]}')), /the look's start must be \[x, y\]/);
  assert.throws(() => sceneIn(withBlocks(PAGE, '{"name": "Test", "nodes": [', "{}")), SyntaxError);   // cut off, as a model's answer can be
  assert.throws(() => sceneIn(withBlocks(PAGE, JSON.stringify(ROOM), '{"objects": {')), SyntaxError);
});

test("T3c a flat that is broken is not taken for an empty file: it is refused with the reason", () => {
  const flatOf = (nodes: unknown) => JSON.stringify({ ...ROOM, nodes });
  assert.throws(() => sceneIn(withBlocks(PAGE, flatOf({}), "{}")), /^LayoutError: the flat's nodes must be a list$/);
  assert.throws(() => sceneIn(withBlocks(PAGE, flatOf(false), "{}")), /^LayoutError: the flat's nodes must be a list$/);
  assert.throws(() => sceneIn(withBlocks(PAGE, "null", "{}")), /^LayoutError: the flat must be a JSON object$/);
  assert.throws(() => sceneIn(withBlocks(PAGE, flatOf([]), "{}")), (e: Error) => e.name === "NoHome"); // sound and empty
});

test("T3b what looks wrong with a room is listed beside its scene, and what can't be built names its node", () => {
  const onTheSofa = inRoom({ ...ROOM.nodes[3], id: "chair", kind: "chair", size: [500, 500, 900] });
  assert.deepEqual(read(withBlocks(PAGE, JSON.stringify(onTheSofa), "{}")).warnings, ["sofa and chair overlap"]);
  assert.deepEqual(read(withBlocks(PAGE, JSON.stringify(ROOM), "{}")).warnings, []);
  const wide = inRoom({ id: "d", type: "opening", parent: "w", kind: "door", offset: 2500, width: 900, height: 2000 });
  assert.throws(() => read(withBlocks(PAGE, JSON.stringify(wide), "{}")), /^LayoutError: opening d does not fit in wall w: it runs from 2500 to 3400 mm along the wall, which is 3000 mm long\./);
});

test("T4 the note names every kind of the catalogue and every finish the page knows", () => {
  const page = built({ ...SOURCES, catalogue: { ...SOURCES.catalogue, piano: {} },
                       page: SOURCES.page.replace("const FINISHES = {\n", "const FINISHES = {\n    velvet: { rough: 1 },\n") });
  assert.match(note(page), /^Kinds: sofa, .*, piano\.$/m);
  assert.match(note(page), /^Finishes: velvet, boards, .*\.$/m);
});

test("T5 no place in the note is left unfilled, and a place the build has nothing for stops it", () => {
  assert.equal(/\{\{|\}\}\}/.test(note(PAGE).replace(/^[{"].*$/gm, "")), false); // but for the lines of JSON
  assert.throws(() => built({ ...SOURCES, note: SOURCES.note + "Colours: {{COLOURS}}.\n" }), /the note has the place \{\{COLOURS\}\}, and the build has nothing to put there/);
  assert.throws(() => built({ ...SOURCES, note: SOURCES.note.replace("{{KINDS}}", "many") }), /the note has no place \{\{KINDS\}\}/);
});

test("T6 the note's examples are a flat and a look the page's own code builds, each object with its finish, and it tells the model to write < as \\u003c", () => {
  const examples: string[] = note(PAGE).split("\nEXAMPLES\n")[1].split("\nTHE LOOK\n")[0].split("\n");
  const nodes = JSON.parse(`[${examples.filter((text) => text.startsWith("{")).join("")}]`);
  const objects = JSON.parse(`{${examples.filter((text) => text.startsWith('"')).join("")}}`);
  const scene = sceneIn(withBlocks(PAGE, JSON.stringify({ ...ROOM, nodes }), JSON.stringify({ objects })));
  assert.deepEqual(scene.objects.map((o) => [o.id, o.finish]),
                   [["sofa", "weave"], ["cushion", "weave"], ["bookcase", "veneer"], ["books-1", undefined], ["floor-lamp", "iron"], ["floor-lamp-shade", "glow"],
                    ["sink-unit", "satin"], ["sink-unit-door", "satin"], ["sink-unit-handle", "steel"], ["worktop", "oak"], ["sink", "steel"], ["tap", "chrome"]]);
  // The sink's two recesses are cut: the worktop has lost the hole's 540 by 505 of its 600 by 635, through its 28 mm.
  const worktop = scene.objects.find((o) => o.id === "worktop")!.mesh;
  const volume = worktop.faces.reduce((sum, f) => { const [a, b, c] = f.map((n) => worktop.vertices[n]);
    return sum + (a[0] * (b[1] * c[2] - b[2] * c[1]) + a[1] * (b[2] * c[0] - b[0] * c[2]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6; }, 0);
  assert.equal(Math.round(volume * 1e9), (600 * 635 - 540 * 505) * 28);
  assert.deepEqual(Object.keys(objects).filter((id) => !nodes.some((n: { id: string }) => n.id === id)), []);
  assert.match(note(PAGE), /write every < in it as \\u003c/);
});

test("T7 the page says it is UTF-8 within its first 1024 bytes, where a browser looks for it, and the note follows at once", () => {
  const at = Buffer.from(PAGE).indexOf('<meta charset="utf-8">');
  assert.equal(at >= 0 && at + 22 <= 1024, true);
  assert.equal(PAGE.slice(at + 22).startsWith("\n<!--\nFOR AN AI MODEL"), true);
});

test("T8 a place in the page that the build has nothing for stops it, and so does a page without one of its places", () => {
  assert.throws(() => built({ ...SOURCES, page: SOURCES.page.replace("<title>", "<title>{{TITLE}}") }), /the page has the place \{\{TITLE\}\}, and the build has nothing to put there/);
  assert.throws(() => built({ ...SOURCES, page: SOURCES.page.replace("{{MODULES}}", "") }), /the page has no place \{\{MODULES\}\}/);
});

test("T9 a module that imports what the page has not stops the build", () => {
  const modules = SOURCES.modules.map((m) => m.name === "home" ? { ...m, text: `import fs from "node:fs";\n${m.text}` } : m);
  assert.throws(() => built({ ...SOURCES, modules }), /template\/home\.ts: the page can't take "import fs from "node:fs";"/);
});

test("T10 the built page's script is one a browser can read: no name is declared twice", () => {
  const script = PAGE.split('<script type="module">')[1].split("</script>")[0];
  const checked = spawnSync(process.execPath, ["--check", "--input-type=module"], { input: script, encoding: "utf-8" });
  assert.equal(checked.status, 0, checked.stderr);
});
