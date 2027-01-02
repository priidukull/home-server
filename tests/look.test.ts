// src/look.ts, one capability a test: a small flat written out here, a look, and what must come of them.
import test from "node:test";
import assert from "node:assert/strict";
import { dressed } from "../src/look.ts";
import { build } from "../src/scene.ts";
import type { Flat, FlatObject, Look, Scene } from "../src/types.ts";

const object = (id: string, more: Partial<FlatObject> = {}): FlatObject => ({ id, type: "object", kind: "box", label: id, position: [1000, 1000], size: [500, 500, 500],
                                     colour: "#808080", rotation: 0, elevation: 0, built_in: false, ...more });
const FLAT: Flat = { name: "Test", notes: "", ceiling_height: 2500, wall_colour: "#ffffff", nodes: [
  { id: "w", type: "wall", from: [0, 0], to: [3000, 0], thickness: 100 },
  { id: "v", type: "opening", parent: "w", kind: "window", offset: 500, width: 800, height: 1000, sill: 900 },
  { id: "r", type: "room", name: "Room", outline: [[0, 0], [3000, 0], [3000, 3000], [0, 3000]], floor_colour: "#886644" },
  object("sofa"), object("lamp", { parent: "sofa", position: [0, 0], elevation: 500 }),
] };
const SCENE = build(FLAT);
const named = (scene: Scene, label: string) => scene.objects.find((o) => o.label === label)!;
const wrong = (look: unknown) => look as Look; // a look that is not one, as a file may hold it

test("K1 a thing gets its finish and its light from the look, by its id", () => {
  const scene = dressed(SCENE, { objects: { sofa: { finish: "weave" }, lamp: { finish: "glow", luminous_flux: 500 } } });
  assert.equal(named(scene, "sofa").finish, "weave");
  assert.deepEqual([named(scene, "lamp").finish, named(scene, "lamp").luminous_flux], ["glow", 500]);
});

test("K2 a thing the look does not name stays as the flat made it, and so does its mesh whatever the look says", () => {
  const scene = dressed(SCENE, wrong({ objects: { lamp: { finish: "glow", mesh: null, color: [0, 0, 0] } } }));
  assert.deepEqual(named(scene, "sofa"), named(SCENE, "sofa"));
  assert.deepEqual({ ...named(scene, "lamp"), finish: undefined }, { ...named(SCENE, "lamp"), finish: undefined });
});

test("K3 floors, walls and panes get their finish by what part of the flat they are", () => {
  const scene = dressed(SCENE, { surfaces: { floor: "boards", glass: "glass" } });
  assert.deepEqual([named(scene, "Floor Room").finish, named(scene, "Glass w 1").finish], ["boards", "glass"]);
  assert.deepEqual(["Ceiling Room", "Wall w"].map((label) => "finish" in named(scene, label)), [false, false]);
});

test("K4 the walk starts where the look says, in metres, looking a metre ahead at eye height; at where it stands, it looks north", () => {
  const { camera } = dressed(SCENE, { start: [500, 1000], look_at: [3500, 5000] }); // 3 east and 4 north: 0.6 and 0.8 of a metre
  const eye = SCENE.camera.origin[2];
  assert.deepEqual([camera.origin, camera.target], [[0.5, 1, eye], [1.1, 1.8, eye]]);
  assert.equal(camera.fov, SCENE.camera.fov);
  const onTheSpot = dressed(SCENE, { start: [500, 1000], look_at: [500, 1000] }).camera;
  assert.deepEqual([onTheSpot.origin, onTheSpot.target], [[0.5, 1, eye], [0.5, 2, eye]]);
});

test("K5 the sun's side is passed on as it is, and the ground's depth in metres", () => {
  const scene = dressed(SCENE, { sun_from: [0, 1], ground: 350 });
  assert.deepEqual([scene.sun_from, scene.ground], [[0, 1], 0.35]);
});

test("K6 an empty look leaves the scene as it was, with no sun and no ground of its own", () => {
  assert.deepEqual(dressed(SCENE, {}), SCENE);
  assert.deepEqual(dressed(SCENE, { start: null, look_at: null, ground: null }), SCENE);
});

test("K7 neither the scene nor the look is changed", () => {
  const before = JSON.stringify(SCENE), look = { objects: { sofa: { finish: "weave" } }, surfaces: { floor: "boards" } }, was = JSON.stringify(look);
  dressed(SCENE, look);
  assert.deepEqual([JSON.stringify(SCENE), JSON.stringify(look)], [before, was]);
});

test("K8 a point that is not two numbers is refused with its name, and so is one of start and look_at alone", () => {
  assert.throws(() => dressed(SCENE, wrong({ start: [100], look_at: [0, 1] })), /the look's start must be \[x, y\], two numbers, and is \[100\]/);
  assert.throws(() => dressed(SCENE, wrong({ start: [0, 0], look_at: ["0", "1"] })), /the look's look_at must be/);
  assert.throws(() => dressed(SCENE, { start: [0, 0] }), /one of start and look_at/);
});

test("K9 a sun without a direction and a ground that is no number are refused", () => {
  assert.throws(() => dressed(SCENE, { sun_from: [0, 0] }), /sun_from is \[0, 0\], which is no direction/);
  assert.throws(() => dressed(SCENE, wrong({ ground: "350" })), /the look's ground must be a number/);
});
