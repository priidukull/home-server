// What src/scene.ts must do, one capability per test, each on an input small enough to work
// out by hand. Lengths are millimetres, except in build's result, which is in metres.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { build, objectMesh, slabMesh, trimMeshes, wallMeshes } from "../src/scene.ts";
import { partsOf } from "../src/layout.ts";
import type { Flat, FlatObject, Kind, Mesh, Part, Recess, Vertex, Wall } from "../src/types.ts";

type Corners = { vertices: number[][] }; // a mesh, or only its corners

const MM = 0.01; // how far a position may be off, in mm
const METRES = MM / 1000; // the same, in build's result
const CUBIC_MM = 1; // how far a volume may be off, in mm^3
const SQUARE_MM = 1; // how far an area may be off, in mm^2
const ROUNDING = 1e-9; // how far a colour may be off, and the share of itself a volume may be where trigonometry is involved

// ------------------------------------------------------------------ measures
function assertNear(actual: number[], expected: number[], tolerance: number, what: string) {
  assert.equal(actual.length, expected.length, `${what}: ${JSON.stringify(actual)}`);
  expected.forEach((e, i) => assert.ok(Math.abs(actual[i] - e) <= tolerance,
    `${what}: got ${JSON.stringify(actual)}, expected ${JSON.stringify(expected)}`));
}

/** The mesh's bounding box: [its least corner, its greatest corner]. */
function span(mesh: Corners): number[][] {
  assert.ok(mesh.vertices.length > 0, "a mesh has corners");
  return [Math.min, Math.max].map((pick) => [0, 1, 2].map((axis) => pick(...mesh.vertices.map((v) => v[axis]))));
}

function assertSpans(mesh: Corners, least: number[], greatest: number[]) {
  assertNear(span(mesh).flat(), [...least, ...greatest], MM, "bounding box");
}

/** Exactly one of the pieces has this bounding box. */
function assertOneSpans(pieces: Mesh[], least: number[], greatest: number[]) {
  const spans = pieces.map(span), wanted = [...least, ...greatest];
  assert.equal(spans.filter((s) => s.flat().every((c, i) => Math.abs(c - wanted[i]) <= MM)).length, 1,
    `one piece from ${JSON.stringify(least)} to ${JSON.stringify(greatest)}; the pieces span ${JSON.stringify(spans)}`);
}

/** A mesh of build's result, back in millimetres. */
function inMm(mesh: Mesh): Mesh {
  return { vertices: mesh.vertices.map((v) => v.map((c) => c * 1000) as Vertex), faces: mesh.faces };
}

/** The volume the triangles enclose, by the divergence theorem: above zero if they are right
 * side out (counterclockwise seen from outside), below zero if inside out. */
function volume(mesh: Mesh): number {
  let six = 0;
  for (const face of mesh.faces) {
    const [a, b, c] = face.map((n) => mesh.vertices[n]);
    six += a[0] * (b[1] * c[2] - b[2] * c[1]) + a[1] * (b[2] * c[0] - b[0] * c[2]) + a[2] * (b[0] * c[1] - b[1] * c[0]);
  }
  return six / 6;
}

/** Within 1 mm^3, or within the given share of the expected volume where trigonometry is involved. */
function assertVolume(mesh: Mesh, expected: number, share = 0) {
  assertNear([volume(mesh)], [expected], Math.max(CUBIC_MM, share * Math.abs(expected)), "volume");
}

/** How many triangles run along each edge in each direction. An edge is known by where its
 * ends are, not by their numbers, so a mesh that repeats a corner is measured the same. */
function edgeRuns(mesh: Mesh) {
  assert.ok(mesh.faces.length > 0, "a mesh has triangles");
  const places = mesh.vertices.map((v) => v.map((c) => Math.round(c * 1000)).join(","));
  const runs = new Map<string, number>();
  for (const face of mesh.faces) {
    assert.equal(face.length, 3, "a face is a triangle");
    for (const n of face) assert.ok(Number.isInteger(n) && n >= 0 && n < places.length, `a triangle names corner ${n}, which the mesh has not`);
    const [a, b, c] = face.map((n) => places[n]);
    for (const [from, to] of [[a, b], [b, c], [c, a]]) {
      assert.notEqual(from, to, "a triangle's corners are three different points");
      const edge = `${from} > ${to}`;
      runs.set(edge, (runs.get(edge) ?? 0) + 1);
    }
  }
  return runs;
}

/** Several solids in one mesh, which may touch along an edge: every edge is run as often one
 * way as the other, and the whole is right side out. */
function assertSolids(mesh: Mesh) {
  const runs = edgeRuns(mesh);
  for (const [edge, count] of runs) {
    assert.equal(runs.get(edge.split(" > ").reverse().join(" > ")) ?? 0, count, `the edge ${edge} is not run as often backwards`);
  }
  assert.ok(volume(mesh) > 0, "right side out");
  return runs;
}

/** One solid: closed (every edge is shared by exactly two triangles, which run along it in
 * opposite directions) and right side out. */
function assertSolid(mesh: Mesh) {
  for (const [edge, count] of assertSolids(mesh)) assert.equal(count, 1, `the edge ${edge} is run ${count} times in one direction`);
}

/** The triangles that lie level at this height. */
function levelAt(mesh: Mesh, height: number): Vertex[][] {
  return mesh.faces.map((face) => face.map((n) => mesh.vertices[n])).filter((corners) => corners.every((p) => Math.abs(p[2] - height) <= MM));
}

/** The triangles that lie level at this height reach from one corner on the plan to the other, and have this area together. */
function assertLevelAt(mesh: Mesh, height: number, [x0, y0]: number[], [x1, y1]: number[], expected: number, what: string) {
  const level = levelAt(mesh, height);
  assert.ok(level.length > 0, `${what}: no triangle lies level at ${height}`);
  assertNear(span({ vertices: level.flat() }).flat(), [x0, y0, height, x1, y1, height], MM, what);
  const area = level.reduce((sum, [a, b, c]) => sum + Math.abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2, 0);
  assertNear([area], [expected], SQUARE_MM, `${what}: area`);
}

/** Whether the point on the plan lies in the triangle or on its edge. */
function covers([a, b, c]: Vertex[], [x, y]: number[]) {
  const side = (p: Vertex, q: Vertex) => (q[0] - p[0]) * (y - p[1]) - (q[1] - p[1]) * (x - p[0]);
  const sides = [side(a, b), side(b, c), side(c, a)];
  return sides.every((v) => v >= 0) || sides.every((v) => v <= 0);
}

/** How far each corner is from the upright line through (x, y). */
function fromAxis(mesh: Mesh, [x, y]: number[]) {
  return mesh.vertices.map((v) => Math.hypot(v[0] - x, v[1] - y));
}

function assertColour(actual: number[], [red, green, blue]: number[], what: string) {
  assertNear(actual, [red / 255, green / 255, blue / 255], ROUNDING, what);
}

function assertRefused(act: () => unknown, message: string) {
  assert.throws(act, (error) => {
    assert.ok(error instanceof Error, "an Error is thrown");
    assert.equal(error.message, message);
    return true;
  });
}

// ------------------------------------------------------------------ objectMesh
test("O1 a plain box stands where it is put", () => {
  const mesh = objectMesh({ id: "crate", type: "object", kind: "box", label: "Crate", position: [2000, 3000], size: [1000, 500, 800],
    rotation: 0, elevation: 0, colour: "#808080", builtIn: false });
  assertSpans(mesh, [2000 - 1000 / 2, 3000 - 500 / 2, 0], [2000 + 1000 / 2, 3000 + 500 / 2, 800]);
  assertVolume(mesh, 1000 * 500 * 800);
  assertSolid(mesh);
});

test("O2 rotation turns it", () => {
  const mesh = objectMesh({ id: "crate", type: "object", kind: "box", label: "Crate", position: [2000, 3000], size: [1000, 500, 800],
    rotation: 90, elevation: 0, colour: "#808080", builtIn: false });
  assertSpans(mesh, [2000 - 500 / 2, 3000 - 1000 / 2, 0], [2000 + 500 / 2, 3000 + 1000 / 2, 800]);
  assertVolume(mesh, 1000 * 500 * 800);

  // Counterclockwise seen from above: the object's right half, east of its middle, comes to lie north of it.
  const rightHalf = objectMesh({ id: "crate", type: "object", kind: "box", label: "Crate", position: [2000, 3000], size: [1000, 500, 800],
    rotation: 90, elevation: 0, colour: "#808080", builtIn: false, parts: [{ shape: "box", from: [0.5, 0, 0], to: [1, 1, 1] }] });
  assertSpans(rightHalf, [2000 - 500 / 2, 3000, 0], [2000 + 500 / 2, 3000 + 1000 / 2, 800]);
});

test("O3 elevation lifts it", () => {
  const mesh = objectMesh({ id: "crate", type: "object", kind: "box", label: "Crate", position: [2000, 3000], size: [1000, 500, 800],
    rotation: 0, elevation: 900, colour: "#808080", builtIn: false });
  assertSpans(mesh, [1500, 2750, 900], [2500, 3250, 900 + 800]);
});

test("O4 parts are shares of the size", () => {
  // The left half is as high as the object, the right half is half as high: what stands above 400 is the left half.
  const above = (mesh: Mesh, height: number) => ({ vertices: mesh.vertices.filter((v) => v[2] > height + MM) });
  const parts: Part[] = [{ shape: "box", from: [0, 0, 0], to: [0.5, 1, 1] }, { shape: "box", from: [0.5, 0, 0], to: [1, 1, 0.5] }];
  const narrow = objectMesh({ id: "step", type: "object", kind: "box", label: "Step", position: [0, 0], size: [1000, 500, 800],
    rotation: 0, elevation: 0, colour: "#808080", builtIn: false, parts });
  assertSpans(narrow, [-1000 / 2, -500 / 2, 0], [1000 / 2, 500 / 2, 800]);
  assertVolume(narrow, 500 * 500 * 800 + 500 * 500 * 400);
  assertSolids(narrow);
  assertNear(span(above(narrow, 400)).flat(), [-1000 / 2, -500 / 2, 800, 0, 500 / 2, 800], MM, "the left half's top");

  const wide = objectMesh({ id: "step", type: "object", kind: "box", label: "Step", position: [0, 0], size: [2000, 500, 800],
    rotation: 0, elevation: 0, colour: "#808080", builtIn: false, parts });
  assertSpans(wide, [-2000 / 2, -500 / 2, 0], [2000 / 2, 500 / 2, 800]);
  assertVolume(wide, 1000 * 500 * 800 + 1000 * 500 * 400);
  assertNear(span(above(wide, 400)).flat(), [-2000 / 2, -500 / 2, 800, 0, 500 / 2, 800], MM, "the left half's top");
});

test("O5 a cylinder part is upright and round", () => {
  const parts: Part[] = [{ shape: "cylinder", centre: [0.5, 0.4], bottom: 0.25, top: 0.75, radius: 0.5 }];
  const radius = 0.5 * 600; // of the smaller of width and depth
  const prism = (32 / 2) * radius * radius * Math.sin((2 * Math.PI) / 32) * (0.75 - 0.25) * 800; // 32 sides
  for (const [width, depth] of [[1000, 600], [600, 1000]]) {
    const mesh = objectMesh({ id: "drum", type: "object", kind: "box", label: "Drum", position: [0, 0], size: [width, depth, 800],
      rotation: 0, elevation: 0, colour: "#808080", builtIn: false, parts });
    const y = (0.4 - 0.5) * depth;
    assertSpans(mesh, [-radius, y - radius, 0.25 * 800], [radius, y + radius, 0.75 * 800]);
    assertVolume(mesh, prism, ROUNDING);
    assertSolid(mesh);
    for (const far of fromAxis(mesh, [0, y])) assert.ok(far <= MM || Math.abs(far - radius) <= MM, `a corner is ${far} from the axis`);
  }
});

test("O6 a ball part spans its centre plus and minus its radius", () => {
  const mesh = objectMesh({ id: "globe", type: "object", kind: "box", label: "Globe", position: [0, 0], size: [1000, 800, 2000],
    rotation: 0, elevation: 0, colour: "#808080", builtIn: false,
    parts: [{ shape: "ball", centre: [0.25, 0.5, 0.75], radius: 0.25 }] });
  const radius = 0.25 * 800, centre = [(0.25 - 0.5) * 1000, (0.5 - 0.5) * 800, 0.75 * 2000];
  assertSpans(mesh, centre.map((c) => c - radius), centre.map((c) => c + radius));
  assertSolid(mesh);
  for (const [x, y, z] of mesh.vertices) {
    assertNear([Math.hypot(x - centre[0], y - centre[1], z - centre[2])], [radius], MM, "a corner's distance from the centre");
  }
});

test("O7 every kind in the catalogue gives a closed mesh, inside its object's size unless its shape says otherwise", () => {
  const catalogue: Record<string, Kind> = JSON.parse(readFileSync(new URL("../src/catalogue.json", import.meta.url), "utf8"));
  const [width, depth, height] = [400, 300, 1000];
  // What a part spans in the object's own frame: x and y from its middle, z from its underside.
  const reach = (part: Part) => {
    if (part.shape === "box") {
      return [part.from, part.to].map(([x, y, z]) => [(x - 0.5) * width, (y - 0.5) * depth, z * height]);
    }
    const radius = part.radius * Math.min(width, depth);
    const [x, y] = [(part.centre[0] - 0.5) * width, (part.centre[1] - 0.5) * depth];
    return part.shape === "cylinder"
      ? [[x - radius, y - radius, part.bottom * height], [x + radius, y + radius, part.top * height]]
      : [[x - radius, y - radius, part.centre[2] * height - radius], [x + radius, y + radius, part.centre[2] * height + radius]];
  };
  const sticksOut: string[] = [];
  for (const kind of Object.keys(catalogue)) {
    const parts = partsOf({ kind });
    const mesh = objectMesh({ id: "thing", type: "object", kind, label: kind, position: [0, 0], size: [width, depth, height],
      rotation: 0, elevation: 0, colour: "#808080", builtIn: false });
    assertSolids(mesh);
    const [least, greatest] = span({ vertices: parts.flatMap(reach) });
    assertSpans(mesh, least, greatest);
    const inside = least.every((c, i) => c >= [-width / 2, -depth / 2, 0][i] - MM)
      && greatest.every((c, i) => c <= [width / 2, depth / 2, height][i] + MM);
    if (!inside) sticksOut.push(kind);
  }
  // A bed's headboard and a toilet's cistern are higher than the size (1.9 of the height), a tv's
  // foot is deeper (from -0.5 to 1.5 of the depth), a fireplace's mantel is wider and stands out
  // at the front. A plant's ball is inside this size, but its radius follows the footprint and
  // its centre the height, so it rises past the top of a low, wide plant.
  assert.deepEqual(sticksOut.sort(), ["bed", "fireplace", "toilet", "tv"]);
});

test("O8 a recess takes its box out of the object: a hole through a worktop leaves the rest, still one closed solid", () => {
  const worktop: FlatObject = { id: "top", type: "object", kind: "box", label: "Worktop", position: [0, 0], size: [1000, 600, 30],
    rotation: 0, elevation: 900, colour: "#808080", builtIn: false };
  const mesh = objectMesh(worktop, [{ id: "hole", type: "recess", parent: "top", position: [100, 50], size: [400, 300, 30], elevation: 0 }]);
  assertSolid(mesh);
  assertSpans(mesh, [-500, -300, 900], [500, 300, 930]);
  assertVolume(mesh, (1000 * 600 - 400 * 300) * 30);
  // The hole's four sides stand where it was put: from -100 to 300 across, from -100 to 200 deep.
  const sides = mesh.faces.map((f) => f.map((n) => mesh.vertices[n])).filter((c) => c.every(([x, y]) => Math.abs(x) < 499 && Math.abs(y) < 299));
  assertSpans({ vertices: sides.flat() }, [-100, -100, 900], [300, 200, 930]);
});

test("O9 a recess that stops inside the object leaves a pit with a bottom, and turns with the object", () => {
  const unit: FlatObject = { id: "unit", type: "object", kind: "box", label: "Unit", position: [2000, 1000], size: [800, 600, 800],
    rotation: 90, elevation: 0, colour: "#808080", builtIn: false };
  const mesh = objectMesh(unit, [{ id: "pit", type: "recess", parent: "unit", position: [200, 0], size: [200, 400, 500], elevation: 600 }]);
  assertSolid(mesh);
  assertVolume(mesh, 800 * 600 * 800 - 200 * 400 * 200, ROUNDING); // it reaches 300 above the top: only 200 of it are in the unit
  // The pit's bottom, at 600: the unit's right is north after a quarter turn, so it lies 100 to 300 north of the middle.
  assertLevelAt(mesh, 600, [1800, 1100], [2200, 1300], 200 * 400, "the pit's bottom");
});

test("O10 a recess beside the object's boxes, and one in a cylinder, change nothing", () => {
  const thing = (parts: Part[]): FlatObject => ({ id: "a", type: "object", kind: "box", label: "A", position: [0, 0], size: [400, 400, 400],
    rotation: 0, elevation: 0, colour: "#808080", builtIn: false, parts });
  const recess = (x: number): Recess[] => [{ id: "hole", type: "recess", parent: "a", position: [x, 0], size: [100, 100, 100], elevation: 300 }];
  const half = thing([{ shape: "box", from: [0, 0, 0], to: [0.5, 1, 1] }]), post = thing([{ shape: "cylinder", centre: [0.5, 0.5], bottom: 0, top: 1, radius: 0.5 }]);
  assert.deepEqual(objectMesh(half, recess(100)), objectMesh(half));
  assert.deepEqual(objectMesh(post, recess(0)), objectMesh(post));
});

// ------------------------------------------------------------------ wallMeshes
test("W1 a wall without openings is a slab that runs half a thickness past each end", () => {
  const [mesh] = wallMeshes({ id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 }, [], 2600);
  assertSpans(mesh, [-200 / 2, -200 / 2, 0], [4000 + 200 / 2, 200 / 2, 2600]);
  assertVolume(mesh, 4200 * 200 * 2600);
  assertSolid(mesh);
});

test("W2 a door leaves a hole from the floor", () => {
  const [mesh] = wallMeshes({ id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 },
    [{ id: "door", type: "opening", parent: "south", kind: "door", offset: 1000, width: 900, height: 2100, sill: 0, hinge: "from", opens: "left" }],
    2600);
  assertVolume(mesh, 4200 * 200 * 2600 - 900 * 200 * 2100);
  assertSolid(mesh);
  assertLevelAt(mesh, 0, [-100, -100], [4100, 100], (4200 - 900) * 200, "the wall's underside, which the door interrupts");
  assertLevelAt(mesh, 2100, [1000, -100], [1000 + 900, 100], 900 * 200, "the hole's top");
  assertSpans(mesh, [-100, -100, 0], [4100, 100, 2600]);
});

test("W3 a window leaves a hole above its sill", () => {
  const [mesh] = wallMeshes({ id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 },
    [{ id: "window", type: "opening", parent: "south", kind: "window", offset: 1000, width: 1000, height: 1200, sill: 900 }],
    2600);
  assertVolume(mesh, 4200 * 200 * 2600 - 1000 * 200 * 1200);
  assertSolid(mesh);
  assertLevelAt(mesh, 0, [-100, -100], [4100, 100], 4200 * 200, "the wall's underside, whole: it is solid under the sill");
  assertLevelAt(mesh, 900, [1000, -100], [1000 + 1000, 100], 1000 * 200, "the hole's bottom, at the sill");
  assertLevelAt(mesh, 900 + 1200, [1000, -100], [1000 + 1000, 100], 1000 * 200, "the hole's top");
});

test("W4 an opening as high as the ceiling leaves no wall above it", () => {
  const [mesh] = wallMeshes({ id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 },
    [{ id: "passage", type: "opening", parent: "south", kind: "gap", offset: 1000, width: 900, height: 2600, sill: 0 }],
    2600);
  assertVolume(mesh, (4200 - 900) * 200 * 2600);
  assertSolid(mesh);
  assertLevelAt(mesh, 2600, [-100, -100], [4100, 100], (4200 - 900) * 200, "the wall's top, which the opening interrupts");
  assert.deepEqual(levelAt(mesh, 2600).filter((triangle) => covers(triangle, [1000 + 900 / 2, 0])), [], "nothing over the opening's middle");
});

test("W5 two openings in one wall are both left out", () => {
  const [mesh] = wallMeshes({ id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 }, [
    { id: "door", type: "opening", parent: "south", kind: "door", offset: 500, width: 900, height: 2100, sill: 0, hinge: "from", opens: "left" },
    { id: "window", type: "opening", parent: "south", kind: "window", offset: 2500, width: 1000, height: 1000, sill: 900 },
  ], 2600);
  assertVolume(mesh, 4200 * 200 * 2600 - 900 * 200 * 2100 - 1000 * 200 * 1000);
  assertSolid(mesh);
  assertLevelAt(mesh, 2100, [500, -100], [500 + 900, 100], 900 * 200, "the door's top");
  assertLevelAt(mesh, 900 + 1000, [2500, -100], [2500 + 1000, 100], 1000 * 200, "the window's top");
  assertLevelAt(mesh, 900, [2500, -100], [2500 + 1000, 100], 1000 * 200, "the window's bottom");
});

test("W6 a wall that runs askew has the same volume as a straight one of its length", () => {
  // From (1000, 1000) to (4000, 5000): 3000 east and 4000 north, so 5000 long, along (0.6, 0.8).
  const [mesh] = wallMeshes({ id: "askew", type: "wall", from: [1000, 1000], to: [4000, 5000], thickness: 200 }, [], 2600);
  assertVolume(mesh, (5000 + 200) * 200 * 2600, ROUNDING);
  assertSolid(mesh);
  // Its ends lie 100 past each end along (0.6, 0.8), its faces 100 to each side along (-0.8, 0.6).
  assertSpans(mesh, [1000 - 0.6 * 100 - 0.8 * 100, 1000 - 0.8 * 100 - 0.6 * 100, 0],
    [4000 + 0.6 * 100 + 0.8 * 100, 5000 + 0.8 * 100 + 0.6 * 100, 2600]);
});

test("W7 a window gets one pane, 20 thick, in the middle of the wall; a door and a gap get none", () => {
  const wall: Wall = { id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 };
  const [, panes] = wallMeshes(wall,
    [{ id: "window", type: "opening", parent: "south", kind: "window", offset: 1000, width: 1000, height: 1200, sill: 900 }], 2600);
  assert.equal(panes.length, 1);
  assertSpans(panes[0], [1000, -20 / 2, 900], [1000 + 1000, 20 / 2, 900 + 1200]);
  assertVolume(panes[0], 1000 * 20 * 1200);
  assertSolid(panes[0]);

  const [, none] = wallMeshes(wall, [
    { id: "door", type: "opening", parent: "south", kind: "door", offset: 500, width: 900, height: 2100, sill: 0, hinge: "from", opens: "left" },
    { id: "passage", type: "opening", parent: "south", kind: "gap", offset: 2500, width: 900, height: 2100, sill: 0 },
  ], 2600);
  assert.deepEqual(none, []);
});

// ------------------------------------------------------------------ trimMeshes
test("T1 a door has two linings, a head and one leaf", () => {
  const pieces = trimMeshes({ id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 },
    [{ id: "door", type: "opening", parent: "south", kind: "door", offset: 1000, width: 900, height: 2100, sill: 0, hinge: "from", opens: "left" }]);
  assert.equal(pieces.length, 4);
  for (const piece of pieces) assertSolid(piece);
});

test("T2 the lining stands 12 proud of the wall on each side", () => {
  const pieces = trimMeshes({ id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 },
    [{ id: "door", type: "opening", parent: "south", kind: "door", offset: 1000, width: 900, height: 2100, sill: 0, hinge: "from", opens: "left" }]);
  const proud = 200 / 2 + 12;
  // The linings and the head are 45 wide, seen from the front.
  assertOneSpans(pieces, [1000, -proud, 0], [1000 + 45, proud, 2100]);
  assertOneSpans(pieces, [1900 - 45, -proud, 0], [1900, proud, 2100]);
  assertOneSpans(pieces, [1000 + 45, -proud, 2100 - 45], [1900 - 45, proud, 2100]);
});

test("T3 the leaf stands at its hinge end", () => {
  const wall: Wall = { id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 };
  // The leaf is 40 thick, inside the 45 lining at its end; it is as high as the opening under the head.
  const atFrom = trimMeshes(wall,
    [{ id: "door", type: "opening", parent: "south", kind: "door", offset: 1000, width: 900, height: 2100, sill: 0, hinge: "from", opens: "left" }]);
  assertOneSpans(atFrom, [1000 + 45, 100, 0], [1000 + 45 + 40, 100 + 810, 2100 - 45]);

  const atTo = trimMeshes(wall,
    [{ id: "door", type: "opening", parent: "south", kind: "door", offset: 1000, width: 900, height: 2100, sill: 0, hinge: "to", opens: "left" }]);
  assertOneSpans(atTo, [1900 - 45 - 40, 100, 0], [1900 - 45, 100 + 810, 2100 - 45]);
});

test("T4 the leaf stands on the side the door opens to", () => {
  // Walking east along this wall, left is north: the leaf starts at the wall's face, 200 / 2 from its middle.
  const wall: Wall = { id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 };
  const left = trimMeshes(wall,
    [{ id: "door", type: "opening", parent: "south", kind: "door", offset: 1000, width: 900, height: 2100, sill: 0, hinge: "from", opens: "left" }]);
  assertOneSpans(left, [1000 + 45, 200 / 2, 0], [1000 + 45 + 40, 200 / 2 + 810, 2100 - 45]);

  const right = trimMeshes(wall,
    [{ id: "door", type: "opening", parent: "south", kind: "door", offset: 1000, width: 900, height: 2100, sill: 0, hinge: "from", opens: "right" }]);
  assertOneSpans(right, [1000 + 45, -200 / 2 - 810, 0], [1000 + 45 + 40, -200 / 2, 2100 - 45]);
});

test("T5 the leaf is as long as the door is wide inside its linings", () => {
  const pieces = trimMeshes({ id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 },
    [{ id: "door", type: "opening", parent: "south", kind: "door", offset: 1000, width: 900, height: 2100, sill: 0, hinge: "from", opens: "left" }]);
  const lengths = pieces.map(span).filter(([lo, hi]) => Math.abs(hi[0] - lo[0] - 40) <= MM).map(([lo, hi]) => hi[1] - lo[1]);
  assertNear(lengths, [900 - 2 * 45], MM, "the length of the one piece that is 40 thick");

  const wider = trimMeshes({ id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 },
    [{ id: "door", type: "opening", parent: "south", kind: "door", offset: 1000, width: 1100, height: 2100, sill: 0, hinge: "from", opens: "left" }]);
  assertOneSpans(wider, [1000 + 45, 100, 0], [1000 + 45 + 40, 100 + 1100 - 2 * 45, 2100 - 45]);
});

test("T6 a door wider than 1300 has two leaves, one at each end", () => {
  const wall: Wall = { id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 };
  // The hinge says nothing here: the two leaves share the width inside the linings.
  const wide = trimMeshes(wall,
    [{ id: "door", type: "opening", parent: "south", kind: "door", offset: 1000, width: 1301, height: 2100, sill: 0, hinge: "from", opens: "left" }]);
  assert.equal(wide.length, 5);
  const reach = (1301 - 2 * 45) / 2;
  assertOneSpans(wide, [1000 + 45, 100, 0], [1000 + 45 + 40, 100 + reach, 2100 - 45]);
  assertOneSpans(wide, [2301 - 45 - 40, 100, 0], [2301 - 45, 100 + reach, 2100 - 45]);

  const atTheLimit = trimMeshes(wall,
    [{ id: "door", type: "opening", parent: "south", kind: "door", offset: 1000, width: 1300, height: 2100, sill: 0, hinge: "from", opens: "left" }]);
  assert.equal(atTheLimit.length, 4);
});

test("T7 a window has a frame of four and a sill board", () => {
  const pieces = trimMeshes({ id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 },
    [{ id: "window", type: "opening", parent: "south", kind: "window", offset: 1000, width: 800, height: 1200, sill: 900 }]);
  assert.equal(pieces.length, 5);
  // The frame is 45 wide seen from the front and 70 deep, in the middle of the wall.
  assertOneSpans(pieces, [1000, -70 / 2, 900], [1000 + 45, 70 / 2, 2100]);
  assertOneSpans(pieces, [1800 - 45, -70 / 2, 900], [1800, 70 / 2, 2100]);
  assertOneSpans(pieces, [1000 + 45, -70 / 2, 2100 - 45], [1800 - 45, 70 / 2, 2100]);
  assertOneSpans(pieces, [1000 + 45, -70 / 2, 900], [1800 - 45, 70 / 2, 900 + 45]);
  // The sill board is 30 thick under the opening, and reaches 40 past the opening and past the wall.
  assertOneSpans(pieces, [1000 - 40, -200 / 2 - 40, 900 - 30], [1800 + 40, 200 / 2 + 40, 900]);
  for (const piece of pieces) assertSolid(piece);
});

test("T8 a window wider than 1000 has a post in the middle", () => {
  const wall: Wall = { id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 };
  const wide = trimMeshes(wall,
    [{ id: "window", type: "opening", parent: "south", kind: "window", offset: 1000, width: 1001, height: 1200, sill: 900 }]);
  assert.equal(wide.length, 6);
  // The post is 45 wide about the opening's middle, between the frame's bottom and its head.
  assertOneSpans(wide, [1000 + 1001 / 2 - 45 / 2, -70 / 2, 900 + 45], [1000 + 1001 / 2 + 45 / 2, 70 / 2, 2100 - 45]);

  const atTheLimit = trimMeshes(wall,
    [{ id: "window", type: "opening", parent: "south", kind: "window", offset: 1000, width: 1000, height: 1200, sill: 900 }]);
  assert.equal(atTheLimit.length, 5);
});

test("T9 a window from the floor has no sill board", () => {
  const wall: Wall = { id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 };
  const fromTheFloor = trimMeshes(wall,
    [{ id: "window", type: "opening", parent: "south", kind: "window", offset: 1000, width: 800, height: 2100, sill: 0 }]);
  assert.equal(fromTheFloor.length, 4);
  // The board is 30 thick and hangs under the sill, so a sill lower than 30 has no room for it.
  const tooLow = trimMeshes(wall,
    [{ id: "window", type: "opening", parent: "south", kind: "window", offset: 1000, width: 800, height: 2100, sill: 29 }]);
  assert.equal(tooLow.length, 4);
  const justRoom = trimMeshes(wall,
    [{ id: "window", type: "opening", parent: "south", kind: "window", offset: 1000, width: 800, height: 2100, sill: 30 }]);
  assert.equal(justRoom.length, 5);
  assertOneSpans(justRoom, [1000 - 40, -200 / 2 - 40, 30 - 30], [1800 + 40, 200 / 2 + 40, 30]);
});

test("T10 a gap has nothing", () => {
  const pieces = trimMeshes({ id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 },
    [{ id: "passage", type: "opening", parent: "south", kind: "gap", offset: 1000, width: 900, height: 2100, sill: 0 }]);
  assert.deepEqual(pieces, []);
});

test("T11 the pieces follow the wall's direction", () => {
  // The wall runs north, so what lies along the wall lies along y, and its left side is west (x below zero).
  const pieces = trimMeshes({ id: "west", type: "wall", from: [0, 0], to: [0, 4000], thickness: 200 },
    [{ id: "door", type: "opening", parent: "west", kind: "door", offset: 1000, width: 900, height: 2100, sill: 0, hinge: "from", opens: "left" }]);
  const proud = 200 / 2 + 12;
  assertOneSpans(pieces, [-proud, 1000, 0], [proud, 1000 + 45, 2100]);
  assertOneSpans(pieces, [-proud, 1900 - 45, 0], [proud, 1900, 2100]);
  assertOneSpans(pieces, [-proud, 1000 + 45, 2100 - 45], [proud, 1900 - 45, 2100]);
  assertOneSpans(pieces, [-100 - 810, 1000 + 45, 0], [-100, 1000 + 45 + 40, 2100 - 45]);
});

// ------------------------------------------------------------------ slabMesh
test("S1 a rectangle's slab has the outline's area times its thickness, between the two heights given", () => {
  const mesh = slabMesh([[0, 0], [4000, 0], [4000, 3000], [0, 3000]], -100, 0);
  assertSpans(mesh, [0, 0, -100], [4000, 3000, 0]);
  assertVolume(mesh, 4000 * 3000 * 100);
  assertSolid(mesh);
});

test("S2 an outline given clockwise comes out the same, right side out", () => {
  const mesh = slabMesh([[0, 3000], [4000, 3000], [4000, 0], [0, 0]], 2600, 2700);
  assertSpans(mesh, [0, 0, 2600], [4000, 3000, 2700]);
  assertVolume(mesh, 4000 * 3000 * 100);
  assertSolid(mesh);
});

test("S3 an L-shaped outline has the L's area times the thickness, and no triangle covers the corner that is cut out", () => {
  // A square of 4000 without its north-east quarter. The outline starts at a corner from which
  // the cut-out corner is in the way of the far ones.
  const mesh = slabMesh([[4000, 0], [4000, 2000], [2000, 2000], [2000, 4000], [0, 4000], [0, 0]], -100, 0);
  const area = 4000 * 4000 - 2000 * 2000;
  assertVolume(mesh, area * 100);
  assertSolid(mesh);
  // The volume counts a triangle laid the wrong way round as less than nothing, so triangles could
  // cancel out in it. Their plain areas can't: they add up to the L's only if none lies over another.
  assertLevelAt(mesh, 0, [0, 0], [4000, 4000], area, "the top");
  assertLevelAt(mesh, -100, [0, 0], [4000, 4000], area, "the underside");
  // Sixteen points spread over the corner that is cut out, 500 apart: no triangle lies over any.
  for (const x of [2250, 2750, 3250, 3750]) {
    for (const y of [2250, 2750, 3250, 3750]) {
      assert.deepEqual(levelAt(mesh, 0).filter((triangle) => covers(triangle, [x, y])), [], `nothing over (${x}, ${y})`);
    }
  }
});

// ------------------------------------------------------------------ build
test("B1 a room gives a floor in its floor colour and a ceiling in the wall colour", () => {
  const { document, objects } = build({ name: "One room", notes: "", ceilingHeight: 2600, wallColour: "#336699", nodes: [
    { id: "living", type: "room", name: "Living room", outline: [[0, 0], [4000, 0], [4000, 3000], [0, 3000]], floorColour: "#804020" },
  ] });
  assert.equal(document, "One room");
  assert.deepEqual(objects.map((o) => o.label), ["Floor Living room", "Ceiling Living room"]);
  assert.deepEqual(objects.map((o) => o.part), ["floor", "ceiling"]);
  const [floor, ceiling] = objects;
  assertColour(floor.color, [0x80, 0x40, 0x20], "the floor's colour");
  assertColour(ceiling.color, [0x33, 0x66, 0x99], "the ceiling's colour");
  assert.equal(floor.ceiling, undefined);
  assert.equal(ceiling.ceiling, true);
  // The floor is 100 thick under the room, the ceiling 100 thick above it.
  assertSpans(inMm(floor.mesh), [0, 0, -100], [4000, 3000, 0]);
  assertSpans(inMm(ceiling.mesh), [0, 0, 2600], [4000, 3000, 2600 + 100]);
});

test("B2 a wall takes the flat's wall colour unless it has its own", () => {
  const { objects } = build({ name: "Two walls", notes: "", ceilingHeight: 2600, wallColour: "#336699", nodes: [
    { id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 },
    { id: "brick", type: "wall", from: [0, 3000], to: [4000, 3000], thickness: 200, colour: "#804020" },
  ] });
  assert.deepEqual(objects.map((o) => o.label), ["Wall south", "Wall brick"]);
  assertColour(objects[0].color, [0x33, 0x66, 0x99], "the flat's wall colour");
  assertColour(objects[1].color, [0x80, 0x40, 0x20], "the wall's own colour");
});

test("B3 a window gives a thing of glass that lets daylight in", () => {
  const { objects } = build({ name: "Two windows", notes: "", ceilingHeight: 2600, wallColour: "#336699", nodes: [
    { id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 },
    { id: "first", type: "opening", parent: "south", kind: "window", offset: 500, width: 800, height: 1200, sill: 900 },
    { id: "second", type: "opening", parent: "south", kind: "window", offset: 2500, width: 800, height: 1200, sill: 900 },
  ] });
  assert.deepEqual(objects.map((o) => o.label), ["Wall south", "Glass south 1", "Glass south 2", "Doors and frames south"]);
  assert.deepEqual(objects.map((o) => o.daylight), [undefined, true, true, undefined]);
  assert.deepEqual(objects.map((o) => o.part), ["wall", "glass", "glass", "trim"]); // what part of the flat each is: a look goes by it
  // Every pane has the same colour, whatever the flat's colours: #bcd9e8.
  assertColour(objects[1].color, [0xbc, 0xd9, 0xe8], "the pane's colour");
  assertSpans(inMm(objects[1].mesh), [500, -20 / 2, 900], [500 + 800, 20 / 2, 900 + 1200]);
  assertSpans(inMm(objects[2].mesh), [2500, -20 / 2, 900], [2500 + 800, 20 / 2, 900 + 1200]);
});

test("B4 a wall with a door or window gives one thing for its doors and frames, in the trim colour", () => {
  const withTrimColour = build({ name: "Trim", notes: "", ceilingHeight: 2600, wallColour: "#336699", trimColour: "#804020", nodes: [
    { id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 },
    { id: "door", type: "opening", parent: "south", kind: "door", offset: 500, width: 900, height: 2100, sill: 0, hinge: "from", opens: "left" },
    { id: "window", type: "opening", parent: "south", kind: "window", offset: 2500, width: 800, height: 1200, sill: 900 },
  ] }).objects;
  assert.deepEqual(withTrimColour.map((o) => o.label), ["Wall south", "Glass south 1", "Doors and frames south"]);
  assertColour(withTrimColour[2].color, [0x80, 0x40, 0x20], "the trim colour");
  // One mesh of all the pieces: from the door's lining to the sill board's end along the wall, and
  // from the sill board's edge on one side of the wall to the end of the door's leaf on the other.
  assertSpans(inMm(withTrimColour[2].mesh), [500, -(100 + 40), 0], [2500 + 800 + 40, 100 + 810, 2100]);

  // Without a trim colour it is the flat's wall colour, also in a wall with a colour of its own.
  const withoutTrimColour = build({ name: "Trim", notes: "", ceilingHeight: 2600, wallColour: "#336699", nodes: [
    { id: "brick", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200, colour: "#102030" },
    { id: "door", type: "opening", parent: "brick", kind: "door", offset: 500, width: 900, height: 2100, sill: 0, hinge: "from", opens: "left" },
  ] }).objects;
  assert.deepEqual(withoutTrimColour.map((o) => o.label), ["Wall brick", "Doors and frames brick"]);
  assertColour(withoutTrimColour[1].color, [0x33, 0x66, 0x99], "the flat's wall colour");

  const bare = build({ name: "Trim", notes: "", ceilingHeight: 2600, wallColour: "#336699", trimColour: "#804020", nodes: [
    { id: "south", type: "wall", from: [0, 0], to: [4000, 0], thickness: 200 },
    { id: "passage", type: "opening", parent: "south", kind: "gap", offset: 500, width: 900, height: 2100, sill: 0 },
  ] }).objects;
  assert.deepEqual(bare.map((o) => o.label), ["Wall south"]);
});

test("B5 an object is listed under its label, in its colour", () => {
  const { objects } = build({ name: "One crate", notes: "", ceilingHeight: 2600, wallColour: "#336699", nodes: [
    { id: "crate", type: "object", kind: "box", label: "Orange crate", position: [2000, 3000], size: [1000, 500, 800],
      rotation: 0, elevation: 0, colour: "#ff8000", builtIn: false },
  ] });
  assert.equal(objects.length, 1);
  assert.equal(objects[0].label, "Orange crate");
  assert.deepEqual([objects[0].id, objects[0].part], ["crate", undefined]); // its node's id, and no part: a look finds it by the id
  assertColour(objects[0].color, [0xff, 0x80, 0x00], "the object's colour");
  assertSpans(inMm(objects[0].mesh), [1500, 2750, 0], [2500, 3250, 800]);
});

test("B6 an object that stands on the floor says so; one that is raised, attached to another or as low as a rug does not", () => {
  const box = (id: string, more: Partial<FlatObject> = {}): FlatObject => ({ id, type: "object", kind: "box", label: id, position: [1000, 1000], size: [800, 800, 800],
                                    rotation: 0, elevation: 0, colour: "#808080", builtIn: false, ...more });
  const { objects } = build({ name: "Four boxes", notes: "", ceilingHeight: 2600, wallColour: "#336699", nodes: [
    box("table"), box("shelf", { elevation: 1200 }), box("vase", { parent: "table", position: [0, 0] }), box("rug", { size: [800, 800, 100] }),
  ] });
  assert.deepEqual(objects.map((o) => [o.id, o.onFloor]), [["table", true], ["shelf", undefined], ["vase", undefined], ["rug", undefined]]);
});

test("B10 a recess is taken out of the object it is attached to and is no thing of its own", () => {
  const flat: Flat = { name: "Test", notes: "", ceilingHeight: 2500, wallColour: "#ffffff", nodes: [
    { id: "top", type: "object", kind: "box", label: "Worktop", position: [0, 0], size: [1000, 600, 30], rotation: 0, elevation: 900, colour: "#808080", builtIn: false },
    { id: "shelf", type: "object", kind: "box", label: "Shelf", position: [0, 0], size: [1000, 600, 30], rotation: 0, elevation: 1500, colour: "#808080", builtIn: false },
    { id: "hole", type: "recess", parent: "top", position: [0, 0], size: [400, 300, 30], elevation: 0 },
  ] };
  const scene = build(flat);
  assert.deepEqual(scene.objects.map((o) => o.label), ["Worktop", "Shelf"]);
  assertVolume(inMm(scene.objects[0].mesh), (1000 * 600 - 400 * 300) * 30);
  assertVolume(inMm(scene.objects[1].mesh), 1000 * 600 * 30);
});

test("B7 the walk starts in the first room's middle at eye height, looking towards the flat's middle", () => {
  // The first room's middle is (1000, 1000); the flat spans 8000 by 10000, so its middle is (4000, 5000):
  // 3000 east and 4000 north of the walker, the direction (0.6, 0.8). The target is 1 m that way.
  const towards = build({ name: "Two rooms", notes: "", ceilingHeight: 2600, wallColour: "#336699", nodes: [
    { id: "hall", type: "room", name: "Hall", outline: [[0, 0], [2000, 0], [2000, 2000], [0, 2000]], floorColour: "#804020" },
    { id: "living", type: "room", name: "Living room", outline: [[2000, 0], [8000, 0], [8000, 10000], [2000, 10000]], floorColour: "#804020" },
  ] }).camera;
  assertNear(towards.origin, [1000 / 1000, 1000 / 1000, 1600 / 1000], METRES, "origin");
  assertNear(towards.target, [1000 / 1000 + 0.6, 1000 / 1000 + 0.8, 1600 / 1000], METRES, "target");
  assert.deepEqual(towards.up, [0, 0, 1]);
  assert.equal(towards.fov, 45);

  // One room: its middle (2000, 1500) is the flat's, so the walker looks north.
  const north = build({ name: "One room", notes: "", ceilingHeight: 2600, wallColour: "#336699", nodes: [
    { id: "living", type: "room", name: "Living room", outline: [[0, 0], [4000, 0], [4000, 3000], [0, 3000]], floorColour: "#804020" },
  ] }).camera;
  assertNear(north.origin, [2000 / 1000, 1500 / 1000, 1600 / 1000], METRES, "origin");
  assertNear(north.target, [2000 / 1000, 1500 / 1000 + 1, 1600 / 1000], METRES, "target");

  // A room's middle is the mean of its corners: here (8000 / 4, 6000 / 4), south of the flat's middle (2000, 2000).
  const skew = build({ name: "A skew room", notes: "", ceilingHeight: 2600, wallColour: "#336699", nodes: [
    { id: "living", type: "room", name: "Living room", outline: [[0, 0], [4000, 0], [4000, 2000], [0, 4000]], floorColour: "#804020" },
  ] }).camera;
  assertNear(skew.origin, [2000 / 1000, 1500 / 1000, 1600 / 1000], METRES, "origin");
  assertNear(skew.target, [2000 / 1000, 1500 / 1000 + 1, 1600 / 1000], METRES, "target");
});

test("B8 a flat with nothing in it is refused, with the reason", () => {
  assertRefused(() => build({ name: "Empty", notes: "", ceilingHeight: 2600, wallColour: "#336699", nodes: [] }),
    "the flat has nothing to show");
});

test("B11 an object that its recess leaves nothing of is left out, and a flat of nothing else is refused", () => {
  const box = (id: string): FlatObject => ({ id, type: "object", kind: "box", label: id, position: [0, 0], size: [600, 600, 800],
                                             rotation: 0, elevation: 0, colour: "#808080", builtIn: false });
  const gone: Flat["nodes"] = [box("crate"), { id: "all", type: "recess", parent: "crate", position: [0, 0], size: [600, 600, 800], elevation: 0 }];
  const flat = (nodes: Flat["nodes"]): Flat => ({ name: "Test", notes: "", ceilingHeight: 2500, wallColour: "#ffffff", nodes });
  assert.deepEqual(build(flat([...gone, box("chest")])).objects.map((o) => o.id), ["chest"]);
  assertRefused(() => build(flat(gone)), "the flat has nothing to show");
});

test("B9 a number too large to show is refused, with the reason", () => {
  assertRefused(() => build({ name: "Huge", notes: "", ceilingHeight: 2600, wallColour: "#336699", nodes: [
    { id: "crate", type: "object", kind: "box", label: "Crate", position: [0, 0], size: [1e200, 500, 800],
      rotation: 0, elevation: 0, colour: "#808080", builtIn: false },
  ] }), "a size or a position is too large to show");
  // The limit is a thousand kilometres (1e9 mm) from the origin, for every corner: this box's far side stands at it.
  assertRefused(() => build({ name: "Far", notes: "", ceilingHeight: 2600, wallColour: "#336699", nodes: [
    { id: "crate", type: "object", kind: "box", label: "Crate", position: [1e9 - 1000 / 2, 0], size: [1000, 500, 800],
      rotation: 0, elevation: 0, colour: "#808080", builtIn: false },
  ] }), "a size or a position is too large to show");
  // One millimetre nearer, it is shown.
  assert.equal(build({ name: "Far", notes: "", ceilingHeight: 2600, wallColour: "#336699", nodes: [
    { id: "crate", type: "object", kind: "box", label: "Crate", position: [1e9 - 1000 / 2 - 1, 0], size: [1000, 500, 800],
      rotation: 0, elevation: 0, colour: "#808080", builtIn: false },
  ] }).objects.length, 1);
});
