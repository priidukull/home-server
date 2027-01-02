// src/layout.ts, one capability a test: a small flat written out here, and what must come of it.
import test from "node:test";
import assert from "node:assert/strict";
import { check, nodes, warnings } from "../src/layout.ts";

// The nodes are of any type: half the tests hand over what a flat may not hold.
const flat = (...nodes: any[]) => ({ name: "Test", ceilingHeight: 2500, wallColour: "#ffffff", nodes });
const wall = { id: "w", type: "wall", from: [0, 0], to: [3000, 0], thickness: 100 };
const table = { id: "t", type: "object", kind: "table", position: [0, 0], size: [1000, 500, 700], colour: "#000000" };
const room = { id: "hall", type: "room", outline: [[0, 0], [1000, 0], [1000, 1000]], floorColour: "#888888" };
const opening = (id: string, kind: string, more = {}) => ({ id, type: "opening", parent: "w", kind, offset: 500, width: 800, height: 2000, ...more });
const refused = (data: unknown, reason: RegExp) => assert.throws(() => check(data), (e: Error) => e.name === "LayoutError" && reason.test(e.message));

test("L1 an object's left-out label, rotation, elevation and builtIn are filled in", () => {
  const [o] = nodes(check(flat(table)), "object");
  assert.deepEqual([o.label, o.rotation, o.elevation, o.builtIn], ["table", 0, 0, false]);
});

test("L2 a door's left-out sill, hinge and side are filled in; a window gets a sill only", () => {
  const [door, window] = nodes(check(flat(wall, opening("d", "door"), opening("v", "window"))), "opening");
  assert.deepEqual([door.sill, door.hinge, door.opens], [0, "from", "left"]);
  assert.deepEqual([window.sill, "hinge" in window, "opens" in window], [0, false, false]);
});

test("L3 a value that is given is kept, a rotation is brought into 0 to 360, and a colour is written small", () => {
  const [o] = nodes(check(flat({ ...table, label: "Desk", colour: "#AABBCC", rotation: -90, elevation: 300, builtIn: true })), "object");
  assert.deepEqual([o.label, o.rotation, o.elevation, o.builtIn, o.colour], ["Desk", 270, 300, true, "#aabbcc"]);
});

test("L4 a room's left-out name is its id, and the flat's left-out notes are empty", () => {
  const f = check(flat(room));
  assert.deepEqual([nodes(f, "room")[0].name, f.notes], ["hall", ""]);
});

test("L5 the checked flat is a copy: it shares nothing with what was given, and leaves out what a flat has no use for", () => {
  const given = flat({ ...table, weight: 12 }), before = JSON.stringify(given);
  const f = check(given);
  nodes(f, "object")[0].position[0] = 99;
  assert.equal(JSON.stringify(given), before);
  assert.equal("weight" in f.nodes[0], false);
});

test("L6 a flat is refused with the node and what is wrong with it: a type or a kind there is none of, an id twice, a value left out", () => {
  refused(flat(wall, { ...table, kind: "piano" }), /^object t's kind must be one of: sofa, /);
  refused(flat(wall, table, table), /^two nodes have the id t: an object and an object\./);
  refused(flat(wall, { ...table, size: undefined }), /^object t needs its size/);
  refused(flat(wall, { ...table, colour: "red" }), /^object t's colour must be a colour like #c8a87a$/);
  refused(flat(wall, { ...table, label: 5 }), /^object t's label must be text$/);
  refused(flat(wall, { ...table, position: [NaN, 0] }), /^object t's position must be a finite number$/);
  refused(flat({ ...wall, thickness: undefined }), /^wall w's thickness must be a finite number$/);
  refused(flat({ ...room, floorColour: undefined }), /^room hall's floorColour must be a colour/);
  refused(flat(wall, { id: "s", type: "stair" }), /^every node needs a type, one of: wall, opening, room, object, recess$/);
  refused([], /^the flat must be a JSON object$/);
});

test("L7 a flat without a name, a ceiling height or the walls' colour is refused: none is guessed", () => {
  refused({ ...flat(wall), name: undefined }, /^the flat needs a name/);
  refused({ ...flat(wall), name: " " }, /^the flat needs a name/);
  refused({ ...flat(wall), ceilingHeight: undefined }, /^ceilingHeight must be a finite number$/);
  refused({ ...flat(wall), ceilingHeight: 0 }, /^ceilingHeight must be above zero, it is 0 mm$/);
  refused({ ...flat(wall), wallColour: undefined }, /^wallColour must be a colour/);
});

test("L8 a node needs an id of lower-case letters, digits or hyphens, not starting with a hyphen", () => {
  refused(flat({ ...wall, id: undefined }), /^every wall needs an id of lower-case letters, digits or hyphens, not starting with a hyphen$/);
  refused(flat({ ...table, id: "Big Table" }), /^every object needs an id/);
  refused(flat({ ...table, id: "-table" }), /^every object needs an id/);
});

test("L9 an opening must be in a wall and an object on an object: another parent is refused, and so is one that is not there", () => {
  const lamp = { ...table, id: "lamp", parent: "w" };
  refused(flat(wall, room, opening("v", "window", { parent: "hall" })), /^opening v needs as its parent the id of a wall; "hall" is not one\. There is: w$/);
  refused(flat(wall, opening("v", "window", { parent: undefined })), /^opening v needs as its parent the id of a wall/);
  refused(flat(wall, lamp), /^object lamp needs as its parent the id of an object; "w" is not one\. There is: lamp$/);
  refused(flat(wall, { ...lamp, parent: "desk" }), /"desk" is not one/);
  refused(flat(wall, { ...room, parent: "w" }), /^room hall has a parent, and a room has none$/);
  check(flat(wall, opening("v", "window"), { ...lamp, parent: undefined }));
});

test("L10 an object attached to itself, also through another, is refused", () => {
  refused(flat({ ...table, parent: "t" }), /^object t would be attached to itself \(t on t\)/);
  refused(flat({ ...table, parent: "u" }, { ...table, id: "u", parent: "t" }), /^object t would be attached to itself \(t on u on t\)/);
});

test("L11 a size of zero, below zero or without end is refused, and so is a wall without length or thickness", () => {
  for (const depth of [0, -5, Infinity]) refused(flat({ ...table, size: [1000, depth, 700] }), /^object t's depth must be /);
  refused(flat({ ...wall, to: [0, 0] }), /^wall w has no length/);
  refused(flat({ ...wall, thickness: 0 }), /^wall w's thickness must be above zero, it is 0 mm$/);
  assert.deepEqual(nodes(check(flat({ ...table, size: [1, 20000, 0.5] })), "object")[0].size, [1, 20000, 0.5]); // any size above zero
});

test("L12 an opening that does not fit in its wall is refused, with where it runs and what to do", () => {
  refused(flat(wall, opening("d", "door", { offset: 2500 })), /^opening d does not fit in wall w: it runs from 2500 to 3300 mm along the wall, which is 3000 mm long\. Move or shrink opening d, or remove it\.$/);
  refused(flat(wall, opening("d", "door", { offset: -1 })), /does not fit in wall w/);
  refused(flat(wall, opening("v", "window", { sill: 900 })), /^opening v does not fit in wall w: it reaches from 900 to 2900 mm above the floor, and the wall is 2500 mm high\./);
  refused(flat(wall, opening("h", "hatch")), /^opening h's kind must be one of: door, window, gap$/);
  refused(flat(wall, opening("d", "door", { width: 0 })), /^opening d's width must be above zero/);
  refused(flat(wall, opening("d", "door", { hinge: "top" })), /^door d: hinge must be from or to/);
  check(flat(wall, opening("d", "door", { offset: 2200 }))); // to the wall's very end
});

test("L13 a room of two corners, or without an area, is refused", () => {
  refused(flat({ ...room, outline: [[0, 0], [1000, 1000]] }), /^room hall needs an outline of at least three/);
  refused(flat({ ...room, outline: [[0, 0], [1000, 1000], [2000, 2000]] }), /^room hall has no area/);
});

test("L14 an object's own shape is kept clean: a box's corners in order, and a part that can't be built is refused", () => {
  const parts = [{ shape: "box", from: [1, 0.3, 0.6], to: [0, 0, 0.5] }, { shape: "cylinder", centre: [0.5, 0.5], bottom: 1, top: 0, radius: 0.5 }];
  const [o] = nodes(check(flat({ ...table, kind: "box", parts })), "object");
  assert.deepEqual(o.parts, [{ shape: "box", from: [0, 0, 0.5], to: [1, 0.3, 0.6] }, { shape: "cylinder", centre: [0.5, 0.5], bottom: 0, top: 1, radius: 0.5 }]);
  assert.equal("parts" in check(flat({ ...table, parts: [] })).nodes[0], false); // an empty list is none
  const bad = (part: object, reason: RegExp) => refused(flat({ ...table, parts: [parts[0], part] }), reason);
  bad({ shape: "cone" }, /^object t's part 2's shape must be one of: box, cylinder, ball$/);
  bad({ shape: "box", from: [0, 0, 0], to: [1, 1, 0] }, /^object t's part 2 \(a box\) has no size along z: its from and to are both 0 there$/);
  bad({ shape: "box", from: [0, 0], to: [1, 1, 1] }, /^object t's part 2's from must be 3 numbers$/);
  bad({ shape: "cylinder", centre: [0.5, 0.5], bottom: 0.2, top: 0.2, radius: 0.5 }, /\(a cylinder\) has no height/);
  bad({ shape: "ball", centre: [0.5, 0.5, 0.5], radius: 0 }, /^object t's part 2's radius must be above zero, it is 0$/);
  refused(flat({ ...table, parts: "round" }), /^object t's parts must be a list of parts$/);
});

test("L15 a recess must be in an object, and its left-out elevation is filled in: it starts at the object's underside", () => {
  const top = { ...table, id: "top", kind: "box" };
  const hole = { id: "hole", type: "recess", parent: "top", position: [0, 0], size: [400, 300, 30] };
  refused(flat(wall, top, { ...hole, parent: "w" }), /^recess hole needs as its parent the id of an object; "w" is not one\. There is: top$/);
  refused(flat(top, { ...hole, parent: undefined }), /^recess hole needs as its parent the id of an object/);
  refused(flat(top, { ...hole, size: undefined }), /^recess hole needs its size/);
  assert.equal(nodes(check(flat(top, hole)), "recess")[0].elevation, 0);
});

test("L16 a value given as null is refused, also one that may be left out", () => {
  refused(flat({ ...table, rotation: null }), /^object t's rotation is null: leave it out, or give it a value$/);
  refused(flat({ ...table, parent: null }), /^object t's parent is null/);
  refused(flat({ ...wall, colour: null }), /^wall w's colour is null/);
  refused({ ...flat(wall), trimColour: null }, /^the flat's trimColour is null/);
  refused({ ...flat(), nodes: null }, /^the flat's nodes is null/);
});

// ------------------------------------------------------------------ warnings
// A room of 4 by 3 m with a door in its south wall, from 1000 to 1800 along it.
const ROOM = [
  { id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 100 },
  { id: "door", type: "opening", parent: "south", kind: "door", offset: 1000, width: 800, height: 2000 },
  { id: "room", type: "room", outline: [[0, 0], [4000, 0], [4000, 3000], [0, 3000]], floorColour: "#888888" },
];
const box = (id: string, position: number[], more = {}) => ({ id, type: "object", kind: "box", position, size: [600, 600, 800], colour: "#808080", ...more });
const warned = (...objects: object[]) => warnings(check(flat(...ROOM, ...objects)));

test("N1 furniture that stands clear in a room has nothing to warn about", () => {
  assert.deepEqual(warned(box("a", [3000, 2000]), box("b", [3000, 1000])), []);
});

test("N2 two objects that overlap in footprint and height are named; a rug overlaps nothing, and neither does a shelf above", () => {
  assert.deepEqual(warned(box("a", [3000, 2000]), box("b", [3300, 2000])), ["a and b overlap"]);
  assert.deepEqual(warned(box("a", [3000, 2000]), box("rug", [3000, 2000], { kind: "rug", size: [2000, 1400, 10] })), []);
  assert.deepEqual(warned(box("a", [3000, 2000]), box("shelf", [3000, 2000], { elevation: 1200, size: [600, 300, 300] })), []);
  assert.deepEqual(warned(box("a", [3000, 2000]), box("b", [3600, 2000])), []); // side by side, touching
});

test("N3 an object overlapping the one it is attached to is not warned about", () => {
  assert.deepEqual(warned(box("a", [3000, 2000]), box("drawer", [0, 0], { parent: "a", size: [500, 500, 200], elevation: 300 })), []);
});

test("N4 an object through a wall is named, unless it stands in an opening it fits through", () => {
  assert.deepEqual(warned(box("a", [3000, 100])), ["a goes through wall south"]);
  assert.deepEqual(warned(box("mat", [1400, 0], { size: [700, 300, 10], kind: "rug" })), []); // in the doorway
  assert.deepEqual(warned(box("a", [1400, 0], { size: [700, 300, 2100] })), ["a goes through wall south", "a stands in the way of door door"]); // higher than the door
});

test("N5 an object within a door's width in front of it is in the door's way; a rug is not", () => {
  assert.deepEqual(warned(box("a", [1400, 600])), ["a stands in the way of door door"]);
  assert.deepEqual(warned(box("rug", [1400, 600], { kind: "rug" })), []);
  assert.deepEqual(warned(box("a", [1400, 1200])), []); // a door's width away
});

test("N6 an object outside every room, or that does not fit under the ceiling, is named", () => {
  assert.deepEqual(warned(box("a", [9000, 9000])), ["a is not inside any room"]);
  assert.deepEqual(warned(box("a", [3000, 2000], { size: [600, 600, 2700] })), ["a reaches from 0 to 2700 mm above the floor; the ceiling is at 2500 mm"]);
});

test("N7 a wall is solid half its thickness past each end, as it is built: an object there goes through it, one beyond does not", () => {
  // The south wall, 100 thick, is built from -50 to 4050 along x. Both objects stand outside the room.
  const small = { size: [40, 40, 800] };
  assert.deepEqual(warned(box("a", [-25, 0], small)), ["a is not inside any room", "a goes through wall south"]);
  assert.deepEqual(warned(box("a", [-80, 0], small)), ["a is not inside any room"]);
});
