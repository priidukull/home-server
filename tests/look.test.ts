// src/look.ts, one capability a test: a small flat written out here, a look, and what must come of them.
import test from "node:test";
import assert from "node:assert/strict";
import { dressed } from "../src/look.ts";
import { build } from "../src/scene.ts";
import type { Flat, FlatObject, Look, Scene } from "../src/types.ts";

const object = (id: string, more: Partial<FlatObject> = {}): FlatObject => ({ id, type: "object", kind: "box", label: id, position: [1000, 1000], size: [500, 500, 500],
                                     colour: "#808080", rotation: 0, elevation: 0, builtIn: false, ...more });
const FLAT: Flat = { name: "Test", notes: "", ceilingHeight: 2500, wallColour: "#ffffff", nodes: [
  { id: "w", type: "wall", from: [0, 0], to: [3000, 0], thickness: 100 },
  { id: "v", type: "opening", parent: "w", kind: "window", offset: 500, width: 800, height: 1000, sill: 900 },
  { id: "r", type: "room", name: "Room", outline: [[0, 0], [3000, 0], [3000, 3000], [0, 3000]], floorColour: "#886644" },
  object("sofa"), object("lamp", { parent: "sofa", position: [0, 0], elevation: 500 }),
] };
const SCENE = build(FLAT);
const named = (scene: Scene, label: string) => scene.objects.find((o) => o.label === label)!;
const wrong = (look: unknown) => look as Look; // a look that is not one, as a file may hold it

test("K1 a thing gets its finish and its light from the look, by its id", () => {
  const scene = dressed(SCENE, { objects: { sofa: { finish: "weave" }, lamp: { finish: "glow", luminousFlux: 500 } } });
  assert.equal(named(scene, "sofa").finish, "weave");
  assert.deepEqual([named(scene, "lamp").finish, named(scene, "lamp").luminousFlux], ["glow", 500]);
});

test("K2 a thing the look does not name stays as the flat made it, and so does its mesh whatever the look says", () => {
  const scene = dressed(SCENE, wrong({ objects: { lamp: { finish: "glow", mesh: {}, color: [0, 0, 0] } } }));
  assert.deepEqual(named(scene, "sofa"), named(SCENE, "sofa"));
  assert.deepEqual({ ...named(scene, "lamp"), finish: undefined }, { ...named(SCENE, "lamp"), finish: undefined });
});

test("K3 floors, walls and panes get their finish by what part of the flat they are", () => {
  const scene = dressed(SCENE, { surfaces: { floor: "boards", glass: "glass" } });
  assert.deepEqual([named(scene, "Floor Room").finish, named(scene, "Glass w 1").finish], ["boards", "glass"]);
  assert.deepEqual(["Ceiling Room", "Wall w"].map((label) => "finish" in named(scene, label)), [false, false]);
});

test("K4 the walk starts where the look says, in metres, looking a metre ahead at eye height; at where it stands, it looks north", () => {
  const { camera } = dressed(SCENE, { start: [500, 1000], lookAt: [3500, 5000] }); // 3 east and 4 north: 0.6 and 0.8 of a metre
  const eye = SCENE.camera.origin[2];
  assert.deepEqual([camera.origin, camera.target], [[0.5, 1, eye], [1.1, 1.8, eye]]);
  assert.equal(camera.fov, SCENE.camera.fov);
  const onTheSpot = dressed(SCENE, { start: [500, 1000], lookAt: [500, 1000] }).camera;
  assert.deepEqual([onTheSpot.origin, onTheSpot.target], [[0.5, 1, eye], [0.5, 2, eye]]);
});

test("K5 the sun's side is passed on as it is, and the ground's depth in metres", () => {
  const scene = dressed(SCENE, { sunFrom: [0, 1], ground: 350 });
  assert.deepEqual([scene.sunFrom, scene.ground], [[0, 1], 0.35]);
});

test("K6 an empty look leaves the scene as it was, with no sun and no ground of its own", () => {
  assert.deepEqual(dressed(SCENE, {}), SCENE);
});

test("K7 neither the scene nor the look is changed", () => {
  const before = JSON.stringify(SCENE), look = { objects: { sofa: { finish: "weave" } }, surfaces: { floor: "boards" } }, was = JSON.stringify(look);
  dressed(SCENE, look);
  assert.deepEqual([JSON.stringify(SCENE), JSON.stringify(look)], [before, was]);
});

test("K8 a point that is not two numbers is refused with its name, and so is one of start and lookAt alone", () => {
  assert.throws(() => dressed(SCENE, wrong({ start: [100], lookAt: [0, 1] })), /the look's start must be \[x, y\], two numbers, and is \[100\]/);
  assert.throws(() => dressed(SCENE, wrong({ start: [0, 0], lookAt: ["0", "1"] })), /the look's lookAt must be/);
  assert.throws(() => dressed(SCENE, { start: [0, 0] }), /one of start and lookAt/);
});

test("K9 a sun without a direction and a ground that is no number are refused", () => {
  assert.throws(() => dressed(SCENE, { sunFrom: [0, 0] }), /sunFrom is \[0, 0\], which is no direction/);
  assert.throws(() => dressed(SCENE, wrong({ ground: "350" })), /the look's ground must be a number/);
});

test("K10 a lamp's light that is no number of lumens, or below zero, is refused with its object", () => {
  assert.throws(() => dressed(SCENE, wrong({ objects: { lamp: { luminousFlux: "bright" } } })), /the look's luminousFlux of lamp must be a number of lumens, not below zero, and is "bright"/);
  assert.throws(() => dressed(SCENE, { objects: { lamp: { luminousFlux: -1 } } }), /the look's luminousFlux of lamp must be/);
  assert.equal(named(dressed(SCENE, { objects: { lamp: { luminousFlux: 0 } } }), "lamp").luminousFlux, 0);
});

test("K12 a value given as null is refused, wherever in the look it is", () => {
  assert.throws(() => dressed(SCENE, wrong({ start: null })), /^Error: the look's start is null: leave it out, or give it a value$/);
  assert.throws(() => dressed(SCENE, wrong({ surfaces: { floor: null } })), /^Error: the look's surface floor is null/);
  assert.throws(() => dressed(SCENE, wrong({ objects: { lamp: null } })), /^Error: the look's object lamp is null/);
  assert.throws(() => dressed(SCENE, wrong({ objects: { lamp: { luminousFlux: null } } })), /^Error: the look's object lamp's luminousFlux is null/);
});

test("K11 a look that is no JSON object is refused", () => {
  for (const look of [null, [], "boards"]) assert.throws(() => dressed(SCENE, wrong(look)), /^Error: the look must be a JSON object$/);
});
