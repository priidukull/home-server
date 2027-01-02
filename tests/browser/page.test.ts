// The built home template in a browser set up as a phone: one capability a test, each on a page of
// its own. The page is the one template/build.ts writes, with a small room put into its two blocks.
//
//   npm run test:browser        (once before: npm install, and npx playwright install chromium)
//
// The page takes three.js from a CDN; here it gets the same version from node_modules, so nothing
// needs the internet.
import test, { after, before } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium, devices } from "playwright";
import type { Browser, BrowserContext, CDPSession, Page } from "playwright";
import { built, sources } from "../../template/build.ts";

const PAGE = built(sources());
const URL_ = "http://home.test/room.html";
const CDN = "https://cdn.jsdelivr.net/npm/";
const THREE = `three@${JSON.parse(readFileSync(new URL("../../node_modules/three/package.json", import.meta.url), "utf8")).version}/`;
const STEP = 0.4; // metres: the page's STEP, a floor this much higher or lower can be stepped on
const EYE = 1.6; // metres: the page's EYE

// A room of 10 by 3 m, 2.5 m high, with a table and a lamp under the ceiling. The walk starts at its
// west end, looking east along it.
const WALLS = [["south", [0, -50], [10000, -50]], ["east", [10050, 0], [10050, 3000]], ["north", [10000, 3050], [0, 3050]], ["west", [-50, 3000], [-50, 0]]];
const FLAT = { name: "Test <b>room</b>", ceiling_height: 2500, wall_colour: "#e6e6d9", nodes: [
  ...WALLS.map(([id, from, to]) => ({ id, type: "wall", from, to, thickness: 100 })),
  { id: "room", type: "room", name: "Room", outline: [[0, 0], [10000, 0], [10000, 3000], [0, 3000]], floor_colour: "#99734d" },
  { id: "table", type: "object", kind: "table", label: "Table", position: [3100, 700], size: [1000, 800, 750], colour: "#4d331a" },
  { id: "lamp", type: "object", kind: "box", label: "Lamp", position: [5000, 1500], size: [200, 200, 100], elevation: 2400, colour: "#ffffff" },
] };
const LOOK = { start: [1000, 1500], look_at: [2000, 1500], objects: { lamp: { luminous_flux: 800 } } };

/** The page with a flat and a look in its two blocks, the way an AI model changes it. */
function pageWith(flat: unknown, look: unknown): string {
  const put = (page: string, id: string, data: unknown) => {
    const start = `<script type="application/json" id="${id}">`, from = page.indexOf(start) + start.length;
    return `${page.slice(0, from)}\n${JSON.stringify(data)}\n${page.slice(page.indexOf("</script>", from))}`;
  };
  return put(put(PAGE, "flat", flat), "look", look);
}
const ROOM = pageWith(FLAT, LOOK);

type State = { mode: string; eye: number[]; looking: number[]; moving: boolean };
const STATE = "({ mode: sceneView.mode, eye: sceneView.eye, looking: sceneView.looking, moving: sceneView.moving })";
const moved = (a: State, b: State) => Math.hypot(a.eye[0] - b.eye[0], a.eye[1] - b.eye[1]);

let browser: Browser;
before(async () => { browser = await chromium.launch({ args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] }); });
after(() => browser?.close());

/** A phone with the page open in it, and what went wrong on the way. `html` is what the phone gets
at the page's address: give it anew to show a changed file there. */
class Phone {
  context!: BrowserContext; page!: Page; touch!: CDPSession;
  errors: string[] = [];
  width = 0; height = 0;
  html: string;
  constructor(html: string) { this.html = html; }

  static async open(html = ROOM, device = "iPhone 13", ready = true): Promise<Phone> {
    const phone = new Phone(html);
    phone.context = await browser.newContext(devices[device]);
    await phone.context.route(URL_, (route) => route.fulfill({ contentType: "text/html; charset=utf-8", body: phone.html }));
    await phone.context.route(`${CDN}**`, (route) => {
      const path = route.request().url().slice(CDN.length);
      if (!path.startsWith(THREE)) return route.abort(); // the page asks for another three.js than node_modules has: update one of them
      return route.fulfill({ contentType: "text/javascript", body: readFileSync(new URL(`../../node_modules/three/${path.slice(THREE.length)}`, import.meta.url)) });
    });
    const page = phone.page = await phone.context.newPage();
    page.on("pageerror", (e) => phone.errors.push(String(e)));
    page.on("console", (m) => { if (m.type() === "error") phone.errors.push(m.text()); });
    await page.goto(URL_);
    if (ready) await page.waitForFunction("window.sceneView && sceneView.ready", null, { timeout: 60000 });
    ({ width: phone.width, height: phone.height } = page.viewportSize()!);
    phone.touch = await phone.context.newCDPSession(page);
    return phone;
  }

  close() { return this.context.close(); }
  see<T>(what: string): Promise<T> { return this.page.evaluate(what) as Promise<T>; }

  /** The page's state once the walker stands still. */
  async settled(): Promise<State> {
    await this.page.waitForFunction("!sceneView.moving", null, { timeout: 5000 });
    await this.page.waitForTimeout(100);
    return this.see<State>(STATE);
  }

  async mode(button: "walk" | "overview"): Promise<State> {
    await this.page.tap(`#${button}`);
    return this.settled();
  }

  /** One finger down at the first point, along the others, and up. */
  async drag(points: number[][], holdMs = 30) {
    const at = ([x, y]: number[]) => [{ x, y, id: 1 }];
    await this.touch.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: at(points[0]) });
    for (const point of points.slice(1)) {
      await this.page.waitForTimeout(holdMs);
      await this.touch.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: at(point) });
    }
    await this.page.waitForTimeout(holdMs);
    await this.touch.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  }

  /** A place on the screen that shows the floor at least half a metre from the walker and is clear
  of the buttons: near the middle if it can be. If the walker sees no floor, it turns until it does. */
  async floorSpot(): Promise<[number, number]> {
    const find = `(() => {
      const eye = sceneView.eye, w = innerWidth, h = innerHeight;
      for (let fy = 0.78; fy >= 0.45; fy -= 0.03)
        for (const dx of [0, -0.1, 0.1, -0.2, 0.2, -0.3, 0.3, -0.4, 0.4]) {
          const at = sceneView.floorAt(w * (0.5 + dx), h * fy);
          if (at && Math.hypot(at[0] - eye[0], at[1] - eye[1]) > 0.5) return [w * (0.5 + dx), h * fy];
        }
      return null;
    })()`;
    for (let turn = 0; turn < 12; turn++) {
      const spot = await this.see<[number, number] | null>(find);
      if (spot) return spot;
      await this.drag([[this.width * 0.3, this.height * 0.4], [this.width * 0.5, this.height * 0.4], [this.width * 0.7, this.height * 0.4]]);
      await this.page.waitForTimeout(100);
    }
    throw new Error("the walker sees no floor to tap");
  }
}

/** Run a test on a phone, and close it whatever comes of the test. */
const onPhone = (run: (phone: Phone) => Promise<void>, html?: string, device?: string) => async () => {
  const phone = await Phone.open(html, device);
  try { await run(phone); } finally { await phone.close(); }
};

// ------------------------------------------------------------------ opening
test("P1 the page opens a room on a phone without an error, in the walk at eye height, with the panel shut and the flat's name as its title", onPhone(async (phone) => {
  assert.deepEqual(phone.errors, []);
  const state = await phone.settled();
  assert.equal(state.mode, "walk");
  assert.ok(Math.abs(state.eye[0] - 1) < 0.01 && Math.abs(state.eye[1] - 1.5) < 0.01 && Math.abs(state.eye[2] - EYE) < 0.01, JSON.stringify(state));
  assert.ok(Math.abs(Math.cos(state.looking[0]) - 1) < 1e-6, "looking east, as the look says");
  assert.equal(await phone.page.isVisible("#panel"), false);
  assert.equal(await phone.page.isVisible("#cutrow"), false);
  assert.equal(await phone.page.title(), FLAT.name);
  assert.equal(await phone.page.locator("#title b").count(), 0, "a name is text, never markup");
}));

test("P2 the buttons are thumb-sized and on the screen", onPhone(async (phone) => {
  for (const name of ["#walk", "#overview", "#info"]) {
    const box = (await phone.page.locator(name).boundingBox())!;
    assert.ok(box.width >= 44 && box.height >= 44 && box.x >= 0 && box.y >= 0 && box.x + box.width <= phone.width && box.y + box.height <= phone.height, `${name}: ${JSON.stringify(box)}`);
  }
}));

test("P3 the i button opens the panel and shuts it again; the page has no save button and no field to type in", onPhone(async (phone) => {
  await phone.page.tap("#info");
  assert.equal(await phone.page.isVisible("#panel"), true);
  assert.equal(await phone.page.locator("#count").textContent(), "8 objects");
  assert.equal(await phone.page.isVisible("#warnings"), false); // nothing looks wrong with this room
  await phone.page.tap("#info");
  assert.equal(await phone.page.isVisible("#panel"), false);
  assert.equal(await phone.page.locator("text=Save").count(), 0);
  assert.equal(await phone.page.locator("input:not([type=range])").count(), 0);
}));

test("P4 a file with nothing in it says so, in words for the person", async () => {
  const phone = await Phone.open(PAGE, "iPhone 13", false);
  try {
    await phone.page.waitForFunction(`document.querySelector("#load")?.textContent.startsWith("There is nothing in this file yet.")`, null, { timeout: 60000 });
    assert.equal(await phone.page.isVisible("#bar"), false);
    assert.deepEqual(phone.errors, []);
  } finally { await phone.close(); }
});

test("P5 a file whose data can't be built names what is wrong, for the person to pass on", async () => {
  const twoTables = { ...FLAT, nodes: [...FLAT.nodes, FLAT.nodes[5]] };
  const phone = await Phone.open(pageWith(twoTables, LOOK), "iPhone 13", false);
  try {
    await phone.page.waitForFunction(`document.querySelector("#load")?.textContent.startsWith("This file's data can't be shown: two nodes have the id table")`, null, { timeout: 60000 });
  } finally { await phone.close(); }
});

test("P6 what looks wrong with the flat is listed in the panel", onPhone(async (phone) => {
  await phone.page.tap("#info");
  assert.equal(await phone.page.locator("#warnings").textContent(), "For your AI assistant, what may be wrong in the model: table and chair overlap.");
}, pageWith({ ...FLAT, nodes: [...FLAT.nodes, { ...FLAT.nodes[5], id: "chair", kind: "chair", size: [450, 450, 900] }] }, LOOK)));

// ------------------------------------------------------------------ the overview
test("P7 a tap on a floor in the overview puts the walker there, and a tap on the table means the floor under it", onPhone(async (phone) => {
  assert.equal((await phone.mode("overview")).mode, "overview");
  assert.equal(await phone.page.isVisible("#cutrow"), true);
  await phone.page.touchscreen.tap(phone.width / 2, phone.height / 2); // the middle of the floor
  const dot = await phone.settled();
  assert.ok(dot.mode === "overview" && Math.abs(dot.eye[0] - 5) < 0.4 && Math.abs(dot.eye[1] - 1.5) < 0.4 && Math.abs(dot.eye[2] - EYE) < 0.01, JSON.stringify(dot));
  const onTable = await phone.see<number[] | null>(`(() => {
    for (let y = innerHeight * 0.2; y < innerHeight * 0.7; y += 4)
      for (let x = 4; x < innerWidth; x += 4) {
        const at = sceneView.floorAt(x, y);
        if (at && at[0] > 2.7 && at[0] < 3.5 && at[1] > 0.4 && at[1] < 1.0) return at;
      }
    return null;
  })()`);
  assert.ok(onTable && Math.abs(onTable[2]) < 0.01, JSON.stringify(onTable));
}));

test("P8 a drag in the overview moves no walker", onPhone(async (phone) => {
  const before = await phone.mode("overview");
  await phone.drag([[phone.width / 2, phone.height / 2], [phone.width / 2 + 40, phone.height / 2], [phone.width / 2 + 120, phone.height / 2]]);
  const turned = await phone.settled();
  assert.ok(moved(before, turned) === 0 && turned.mode === "overview");
}));

// ------------------------------------------------------------------ the walk
test("P9 a tap on the floor walks there; a tap on something else walks nowhere", onPhone(async (phone) => {
  const before = await phone.settled();
  await phone.page.touchscreen.tap(...(await phone.floorSpot()));
  const after = await phone.settled();
  assert.ok(moved(before, after) > 0.3 && Math.abs(after.eye[2] - before.eye[2]) < STEP, `${JSON.stringify(before)} -> ${JSON.stringify(after)}`);
  await phone.page.touchscreen.tap(phone.width / 2, phone.height * 0.15); // not the floor
  assert.equal(moved(after, await phone.settled()), 0);
}));

test("P10 a drag turns the view and walks nowhere, and a tap with a shaky finger is still a tap", onPhone(async (phone) => {
  const before = await phone.settled(), { width, height } = phone;
  await phone.drag([[width / 2, height * 0.5], [width / 2 + 30, height * 0.5], [width / 2 + 90, height * 0.52], [width / 2 + 150, height * 0.55]]);
  const looked = await phone.settled();
  assert.ok(moved(before, looked) === 0 && looked.looking[0] > before.looking[0] + 0.2, `${JSON.stringify(before)} -> ${JSON.stringify(looked)}`);
  const [x, y] = await phone.floorSpot();
  const still = await phone.settled(); // finding the floor may have turned the view
  await phone.drag([[x, y], [x + 3, y + 2]]); // a finger is never quite still
  const shaky = await phone.settled();
  assert.ok(moved(still, shaky) > 0.2, `${JSON.stringify(still)} -> ${JSON.stringify(shaky)}`);
  assert.deepEqual(shaky.looking, still.looking);
}));

test("P11 a drag whose button was let go out of the page's sight ends at the next move", onPhone(async (phone) => {
  const send = (moves: [string, number, number][]) => phone.page.evaluate(([x, y, moves]) => {
    for (const [type, dx, buttons] of moves as [string, number, number][]) document.querySelector("canvas")!.dispatchEvent(
      new PointerEvent(type, { pointerId: 1, pointerType: "mouse", isPrimary: true, button: 0, buttons, clientX: (x as number) + dx, clientY: y as number, bubbles: true }));
  }, [phone.width / 2, phone.height * 0.5, moves]);
  const before = await phone.settled();
  await send([["pointerdown", 0, 1], ["pointermove", 60, 1]]);
  const held = await phone.settled();
  await send([["pointermove", 200, 0], ["pointermove", 300, 0]]); // the button let go out of sight
  assert.ok(held.looking[0] > before.looking[0]);
  assert.deepEqual((await phone.settled()).looking, held.looking);
}));

test("P12 two fingers don't zoom the page, walk or turn", onPhone(async (phone) => {
  const before = await phone.settled();
  const two = (d: number) => [{ x: phone.width / 2 - d, y: phone.height / 2, id: 1 }, { x: phone.width / 2 + d, y: phone.height / 2, id: 2 }];
  await phone.touch.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: two(30) });
  for (const d of [50, 80, 110, 140]) {
    await phone.page.waitForTimeout(30);
    await phone.touch.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: two(d) });
  }
  await phone.touch.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  const pinched = await phone.settled();
  assert.equal(await phone.see("visualViewport.scale"), 1);
  assert.deepEqual(await phone.see("[scrollX, scrollY]"), [0, 0]);
  assert.equal(moved(before, pinched), 0);
  assert.deepEqual(pinched.looking, before.looking);
}));

test("P13 the Overview button switches from the walk and back, the walker staying where it went", onPhone(async (phone) => {
  await phone.page.touchscreen.tap(...(await phone.floorSpot()));
  const walked = await phone.settled();
  const above = await phone.mode("overview");
  assert.ok(above.mode === "overview" && moved(above, walked) === 0);
  const back = await phone.mode("walk");
  assert.ok(back.mode === "walk" && moved(back, walked) === 0 && Math.abs(back.eye[2] - EYE) < 0.01);
}));

test("P14 a changed file opened at the same address shows the viewer where they stood, in the mode they were in", onPhone(async (phone) => {
  await phone.page.touchscreen.tap(...(await phone.floorSpot()));
  const walked = await phone.settled();
  phone.html = pageWith({ ...FLAT, name: "Changed" }, LOOK);
  await phone.page.reload();
  await phone.page.waitForFunction("window.sceneView && sceneView.ready", null, { timeout: 60000 });
  const again = await phone.settled();
  assert.equal(await phone.page.title(), "Changed");
  assert.ok(again.mode === "walk" && moved(again, walked) < 1e-6, `${JSON.stringify(walked)} -> ${JSON.stringify(again)}`);
  assert.ok(Math.abs(again.looking[0] - walked.looking[0]) < 1e-6);
}));

test("P15 a walk that would start facing a wall starts turned to the open room", onPhone(async (phone) => {
  const yaw = (await phone.settled()).looking[0];
  assert.ok(Math.cos(yaw) > 0.9, String(yaw)); // the 10 m room lies to the east
}, pageWith(FLAT, { ...LOOK, look_at: [0, 1500] })));

// ------------------------------------------------------------------ the look
const SEEN = "({ floor: sceneView.patterned('Floor Room'), table: sceneView.patterned('Table'), outside: sceneView.outside, sun: sceneView.sun })";
type Seen = { floor: boolean; table: boolean; outside: number; sun: number[] };

test("P16 a room without finishes is plain: no pattern, nothing outside, the sun in the south-east", onPhone(async (phone) => {
  const plain = await phone.see<Seen>(SEEN);
  assert.ok(!plain.floor && !plain.table && plain.outside === 0 && plain.sun[0] > 0 && plain.sun[1] < 0, JSON.stringify(plain));
}));

test("P17 a finish gives a thing its pattern, and one the page has not is plain paint; the sun stands on the side the look says, 35 degrees up", onPhone(async (phone) => {
  const seen = await phone.see<Seen>(SEEN), [sx, sy, sz] = seen.sun;
  assert.ok(seen.floor && !seen.table, JSON.stringify(seen));
  assert.ok(Math.abs(sx) < 1e-6 && sy > 0 && Math.abs(sz / sy - 0.7) < 1e-6, JSON.stringify(seen.sun));
}, pageWith(FLAT, { ...LOOK, sun_from: [0, 2], surfaces: { floor: "boards" }, objects: { ...LOOK.objects, table: { finish: "no such finish" } } })));

test("P18 with a ground, a walker sees what is outside and the overview does not", onPhone(async (phone) => {
  assert.ok(await phone.see<number>("sceneView.outside") > 0);
  await phone.mode("overview");
  assert.equal(await phone.see("sceneView.outside"), 0);
}, pageWith(FLAT, { ...LOOK, ground: 350 })));

// ------------------------------------------------------------------ the phone held sideways
test("P19 sideways, the buttons are on the screen and apart, and a tap on the floor walks there", onPhone(async (phone) => {
  await phone.mode("overview");
  const box = async (name: string) => (await phone.page.locator(name).boundingBox())!;
  const modes = await box("#modes"), cut = await box("#cutrow"), info = await box("#info");
  for (const b of [modes, cut, info]) assert.ok(b.x >= 0 && b.y >= 0 && b.x + b.width <= phone.width && b.y + b.height <= phone.height, JSON.stringify(b));
  assert.ok(modes.x + modes.width <= cut.x || cut.x + cut.width <= modes.x || modes.y + modes.height <= cut.y || cut.y + cut.height <= modes.y, JSON.stringify([modes, cut]));
  const before = await phone.mode("walk");
  await phone.page.touchscreen.tap(...(await phone.floorSpot()));
  assert.ok(moved(before, await phone.settled()) > 0.3);
}, ROOM, "iPhone 13 landscape"));
