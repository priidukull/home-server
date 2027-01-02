// src/layout.ts, one capability a test: a small flat written out here, and what must come of it.
import test from "node:test";
import assert from "node:assert/strict";
import { filled, mustBeThere } from "../src/layout.ts";
import type { FlatObject, Opening, Recess, Room } from "../src/types.ts";

// The nodes are of any type: half the tests hand over what a flat may not hold.
const flat = (...nodes: any[]) => ({ name: "Test", ceiling_height: 2500, wall_colour: "#ffffff", nodes });
const wall = { id: "w", type: "wall", from: [0, 0], to: [3000, 0], thickness: 100 };

test("L1 an object's left-out label, rotation, elevation and built_in are filled in", () => {
  const [o] = filled(flat({ id: "a", type: "object", kind: "table", position: [0, 0], size: [1000, 500, 700], colour: "#000000" })).nodes as FlatObject[];
  assert.deepEqual([o.label, o.rotation, o.elevation, o.built_in], ["table", 0, 0, false]);
});

test("L2 a door's left-out sill, hinge and side are filled in; a window gets a sill only", () => {
  const opening = (id: string, kind: string) => ({ id, type: "opening", parent: "w", kind, offset: 500, width: 800, height: 2000 });
  const [, door, window] = filled(flat(wall, opening("d", "door"), opening("v", "window"))).nodes as Opening[];
  assert.deepEqual([door.sill, door.hinge, door.opens], [0, "from", "left"]);
  assert.deepEqual([window.sill, "hinge" in window, "opens" in window], [0, false, false]);
});

test("L3 a value that is given is kept, and a rotation is brought into 0 to 360", () => {
  const [o] = filled(flat({ id: "a", type: "object", kind: "table", label: "Desk", position: [0, 0], size: [1000, 500, 700],
                            colour: "#000000", rotation: -90, elevation: 300, built_in: true })).nodes as FlatObject[];
  assert.deepEqual([o.label, o.rotation, o.elevation, o.built_in], ["Desk", 270, 300, true]);
});

test("L4 a room's left-out name is its id, and the flat's left-out notes are empty", () => {
  const f = filled(flat({ id: "hall", type: "room", outline: [[0, 0], [1000, 0], [1000, 1000]], floor_colour: "#888888" }));
  assert.deepEqual([(f.nodes[0] as Room).name, f.notes], ["hall", ""]);
});

test("L5 a flat written by hand is refused with the node and what is wrong with it: a type or a kind there is none of, an id twice, a value left out, a parent that is not there", () => {
  const table = { id: "t", type: "object", kind: "table", position: [0, 0], size: [1000, 500, 700], colour: "#000000" };
  assert.throws(() => mustBeThere(flat(wall, { ...table, kind: "piano" })), /^LayoutError: object t is of the kind piano; the kinds are sofa, /);
  assert.throws(() => mustBeThere(flat(wall, table, table)), /^LayoutError: two nodes have the id t$/);
  assert.throws(() => mustBeThere(flat(wall, { ...table, size: undefined })), /^LayoutError: object t has no size$/);
  assert.throws(() => mustBeThere(flat(wall, { ...table, parent: "desk" })), /^LayoutError: object t has the parent desk, and there is no such node$/);
  assert.throws(() => mustBeThere({ ...flat(wall), ceiling_height: undefined }), /^LayoutError: the flat has no ceiling_height$/);
  assert.throws(() => mustBeThere(flat(wall, { id: "s", type: "stair" })), /^LayoutError: node s has the type stair; there is wall, opening, room, object and recess$/);
});

test("L6 a node without an id is refused, whatever else is right with it", () => {
  assert.throws(() => mustBeThere(flat({ ...wall, id: undefined })), /^LayoutError: a wall has no id$/);
  assert.throws(() => mustBeThere(flat({ type: "object", kind: "table", position: [0, 0], size: [1, 1, 1], colour: "#000000" })), /^LayoutError: an object has no id$/);
});

test("L7 an opening must be in a wall and an object on an object: another parent is refused", () => {
  const room = { id: "hall", type: "room", outline: [[0, 0], [1000, 0], [1000, 1000]], floor_colour: "#888888" };
  const window = { id: "v", type: "opening", parent: "hall", kind: "window", offset: 500, width: 800, height: 1000 };
  const lamp = { id: "lamp", type: "object", parent: "w", kind: "lamp", position: [0, 0], size: [300, 300, 1500], colour: "#000000" };
  assert.throws(() => mustBeThere(flat(wall, room, window)), /opening v has the parent hall, which is a room; it must be a wall/);
  assert.throws(() => mustBeThere(flat(wall, lamp)), /object lamp has the parent w, which is a wall; it must be an object/);
  assert.throws(() => mustBeThere(flat(wall, { ...room, parent: "w" })), /room hall has a parent, and a room has none/);
  mustBeThere(flat(wall, { ...window, parent: "w" }, { ...lamp, parent: undefined }));
});

test("L8 a recess must be in an object, and its left-out elevation is filled in: it starts at the object's underside", () => {
  const top = { id: "top", type: "object", kind: "box", position: [0, 0], size: [1000, 600, 30], colour: "#000000" };
  const hole = { id: "hole", type: "recess", parent: "top", position: [0, 0], size: [400, 300, 30] };
  assert.throws(() => mustBeThere(flat(wall, top, { ...hole, parent: "w" })), /recess hole has the parent w, which is a wall; it must be an object/);
  assert.throws(() => mustBeThere(flat(top, { ...hole, size: undefined })), /^LayoutError: recess hole has no size$/);
  mustBeThere(flat(top, hole));
  assert.equal((filled(flat(top, hole)).nodes[1] as Recess).elevation, 0);
});
