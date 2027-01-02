/* Write the home template: one page without a server, for a person to give to their AI chat agent.

    node template/build.ts [where to write it]        (npm run template; out/build-my-home-in-3d--read-the-note-inside.html if not said)

The file is scene_view.html with the repository's modules in it, their types taken out, so that it builds its shapes
itself from a flat and a look that lie in the file as two blocks of JSON. It ships empty,
and starts with a note that tells an AI model how to build a person's home, or a room of it, in it
(template/note.txt).

Everything comes from tracked sources. What the template's page differs in from scene_view.html is
the list in changes() below; each change must find its place in the page exactly once, or nothing
is written.
*/
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { stripTypeScriptTypes } from "node:module";
import type { Kind } from "../src/types.ts";

/** One of the repository's modules, as the page gets it: under a name, from a path, with its text. */
export interface Module { name: string; path: string; text: string }
export interface Sources { page: string; note: string; load: string; catalogue: Record<string, Kind>; modules: Module[] }
/** The page's modules, run. */
export interface Modules {
  layout: typeof import("../src/layout.ts"); shapes: typeof import("../src/scene.ts");
  looks: typeof import("../src/look.ts"); home: typeof import("./home.ts");
}
// [what it is for, the page's text (or its first words and the words it ends before), the template's text]
type Change = [what: string, old: string | [string, string], now: string];

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "..");

// The modules the page gets, each as one value of this name. A module may import only the
// catalogue and the modules before it, each under its name here.
const MODULES = [["layout", "src/layout.ts"], ["shapes", "src/scene.ts"], ["looks", "src/look.ts"], ["home", "template/home.ts"]];
const CATALOGUE = "apartment_server/catalogue.json";
// The file's name is all that some chats read of it until they are asked something (ChatGPT, given the file
// alone, answered from the name), so the name says what is wanted and where the rest is.
const FILE = "build-my-home-in-3d--read-the-note-inside.html";
const MODULES_START = "// ------------------------------------------------------------------ the repository's modules, as they are there";
const MODULES_END = "// ------------------------------------------------------------------ the end of the repository's modules";

// The two blocks of data as the file ships: every key in its place, and nothing built. The values are
// a start for the model to replace: a common ceiling, off-white walls, a ground floor.
const BLOCKS = `<script type="application/json" id="flat">
{"name": "My home",
"ceiling_height": 2500,
"wall_colour": "#f2efe8",
"trim_colour": "#ffffff",
"notes": "Nothing here yet.",
"nodes": [

]}
</script>
<script type="application/json" id="look">
{"start": null,
"look_at": null,
"sun_from": null,
"ground": 350,
"surfaces": {"floor":"boards","wall":"plaster","glass":"glass","trim":"satin"},
"objects": {

}}
</script>
`;

/** Everything the template is made of, read from the repository. */
export function sources(): Sources {
  const read = (path: string) => readFileSync(join(REPO, path), "utf-8");
  return { page: read("scene_view.html"), note: read("template/note.txt"), load: read("template/load.ts"),
           catalogue: JSON.parse(read(CATALOGUE)),
           modules: MODULES.map(([name, path]) => ({ name, path, text: read(path) })) };
}

// A value as JSON that is safe inside a script element.
const line = (value: unknown) => JSON.stringify(value).replaceAll("<", "\\u003c");

/** How the page's block of that id ("flat" or "look") starts; it ends with </script>. */
export const blockStart = (id: string) => `<script type="application/json" id="${id}">`;

// ------------------------------------------------------------------ the note
// The note with its {{NAME}} places filled in. Each value must have its place in the note, and
// the note no place without a value.
function filledNote(note: string, values: Record<string, string>): string {
  for (const [place] of note.matchAll(/\{\{[^{}]*\}\}/g))
    if (!Object.hasOwn(values, place.slice(2, -2))) throw new Error(`the note has the place ${place}, and the build has nothing to put there; it has ${Object.keys(values).map((name) => `{{${name}}}`).join(", ")}`);
  for (const name of Object.keys(values))
    if (!note.includes(`{{${name}}}`)) throw new Error(`the note has no place {{${name}}}`);
  const text = note.replace(/\{\{([^{}]*)\}\}/g, (_place, name: string) => values[name]);   // in one go: what is put in is not read again
  if (text.includes("-->")) throw new Error("the note holds -->, which would end the comment it is put in");
  return text;
}

// The names of the finishes the page knows, read from its FINISHES.
function finishNames(page: string): string[] {
  const table = page.split("const FINISHES = {")[1]?.split("\n};")[0] ?? "";
  const names = [...table.matchAll(/^    ([a-z]+): *\{/gm)].map((found) => found[1]);
  if (!names.length) throw new Error("the page's finishes are not where they were: const FINISHES = { a name a line }");
  return names;
}

// ------------------------------------------------------------------ the modules
// TypeScript as the JavaScript a browser reads. Node blanks every type out and leaves the rest where it
// was, so what differs from the text is a type: it is taken out with the space before it, and so are the
// empty lines that leaves.
function plain(text: string): string {
  const bare = stripTypeScriptTypes(text);
  if (bare.length !== text.length || text.includes("\0")) throw new Error("the types can't be told from the rest of a module");
  let marked = "";
  for (let i = 0; i < text.length; i++) marked += bare[i] === text[i] ? text[i] : "\0";
  return marked.replace(/(?:(?<=\S)[ \t]+)?\0(?:[\0 \t]*\0)?/g, "").replace(/[ \t]+$/gm, "").replace(/\n{3,}/g, "\n\n");
}

// A module as one value in the page's script: its exports, without its types and its import and export words.
function inlined({ name, path, text: typed }: Module, before: Module[]): string {
  const text = plain(typed);
  const exported = [...text.matchAll(/^export (?:function|class|const) (\w+)/gm)].map((found) => found[1]);
  const body = text.replace(/^import .*$/gm, (statement) => {
    const [, asName, from] = statement.match(/^import (?:\* as )?(\w+) from "([^"]+)"/) ?? [];
    const what = from && resolve(dirname(path), from);
    const known = what === resolve(CATALOGUE) ? "catalogue" : before.find((m) => resolve(m.path) === what)?.name;
    if (!known || known !== asName) throw new Error(`${path}: the page can't take "${statement}"; a module may import the catalogue as catalogue and ${before.map((m) => `${m.path} as ${m.name}`).join(", ") || "nothing else"}`);
    return "";
  }).replace(/^export (?=(?:function|class|const) )/gm, "");
  if (/^(import|export)\b/m.test(body)) throw new Error(`${path}: an import or export is written in a way the build does not know`);
  return `const ${name} = (() => {\n${body}\nreturn { ${exported.join(", ")} };\n})();\n`;
}

function modulesText({ modules, catalogue }: Pick<Sources, "modules" | "catalogue">): string {
  return `${MODULES_START}\nconst catalogue = ${line(catalogue)};\n${modules.map((m, n) => inlined(m, modules.slice(0, n))).join("")}${MODULES_END}\n`;
}

/** The modules of a built page, run: {layout, shapes, looks, home}. For tests: they exercise what ships. */
export function modulesOf(html: string): Modules {
  const text = html.split(MODULES_START)[1]?.split(MODULES_END)[0];
  if (text === undefined) throw new Error("the page has no modules");
  return new Function(`${text}; return { ${MODULES.map(([name]) => name).join(", ")} };`)();
}

// ------------------------------------------------------------------ the page's changes
// What the file says of itself where a reader that drops comments still finds it: an AI chat that is
// given the file alone may see only the page's text. A browser that runs the page shows none of it.
const ABOUT = "A 3D home model for an AI chat assistant to fill in. As it comes, it is empty: there is nothing in it to change yet. "
  + "A person who gives this file to an assistant, with a message or without one, wants their own home built in it, and is most likely not a developer. "
  + "The assistant's first reply is short and in plain words, says nothing of HTML, code, templates or the page's controls, and asks three things: "
  + "which room or rooms it is and what the person is trying to decide; whether they have a floor plan or a sketch (a phone photo of a pencil sketch is enough); "
  + "and whether it should show furniture, for which photos of the rooms are the easiest. "
  + "Before it builds anything, the assistant reads the whole note in the comment at the top of this file's source, which says how.";

const PANEL = `  <p><b>To build or change your home</b>: give this file to an AI chat assistant and tell it about your home, or what
     you want different. It gives you a new file to open. The file tells the assistant how.</p>
  <div class="row"><button id="copy">Copy the flat's data</button><span id="copied"></span></div>
`;

// What the template's page differs in from scene_view.html: [what it is for, the page's text, the template's text].
const changes = ({ note, blocks, modules, load }: Record<"note" | "blocks" | "modules" | "load", string>): Change[] => [
  // After the line that says the file is UTF-8: a browser looks for that line in the file's first 1024 bytes only.
  ["the note, at the head of the file", '<meta charset="utf-8">\n', `<meta charset="utf-8">\n<!--\n${note}-->\n<meta name="description" content="${ABOUT}">\n`],
  ["the title, until the flat gives its own", "<title>Scene</title>", "<title>My home</title>"],
  ["what the page says of itself", "Served by scene_view.py. Nothing here saves anything.",
   "This one holds its flat and builds the shapes itself: see the note above."],
  ["the look of the button and of the message", "  #problem { color: #f99; }\n",
   "  #problem { color: #f99; }\n  #copy { height: 40px; padding: 0 14px; border-radius: 20px; background: #3a6ea5; }\n"
   + "  #load { padding: 0 24px; -webkit-user-select: text; user-select: text; pointer-events: auto; }\n"],
  ["the flat and the look, as data in the file", "<body>\n", `<body>\n<noscript><p>${ABOUT}</p></noscript>\n${blocks}`],
  ["the panel: how to change the flat, and a button that copies the flat",
   "  <p>This is a rough preview of the model's shapes and colours, not its real light. Nothing here changes the model.</p>\n",
   "  <p>This is a rough preview of the model's shapes and colours, not its real light.</p>\n" + PANEL],
  ["the repository's modules", 'import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";\n',
   `import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";\n\n${modules}`],
  // Four values of the light, tuned by eye on flats with a look: brighter inside, a warmer sun.
  ["the light: a window's daylight", "const DAYLIGHT = 1.2; ", "const DAYLIGHT = 1.8; "],
  ["the light: the exposure", "const EXPOSURE = 1; ", "const EXPOSURE = 0.92; "],
  ["the light: the sky", "new THREE.HemisphereLight(0xffffff, 0x998877, 1.1)", "new THREE.HemisphereLight(0xffffff, 0xcdcac4, 1.08)"],
  ["the light: the sun", "new THREE.DirectionalLight(0xfff3df, 1.8)", "new THREE.DirectionalLight(0xfff1dc, 2.0)"],
  // Loading from the file, opening in the walk, and the viewer's place kept: all in template/load.ts.
  ["the loading, and no look for a changed scene", ["async function sceneText() {", "function resize() {"], `${load}function resize() {`],
  ["the message of an empty file or of one with broken data",
   'load().catch((e) => { $("load").textContent = `Could not load the scene: ${e.message}`; });', "load().catch(failed);"],
];

// The page with the changes made. A change's text may be [its first words, the words it ends before].
// Every place is found in the page as it is in the repository, so no change can land in another's text.
function changed(page: string, list: Change[]): string {
  const count = (text: string) => page.split(text).length - 1;
  const spans = list.map(([what, old, now]) => {
    const ends = Array.isArray(old) ? old : [old];
    for (const text of ends)
      if (count(text) !== 1) throw new Error(`the page has changed under the template: for ${what}, scene_view.html must hold this once, and holds it ${count(text)} times: ${text}`);
    const from = page.indexOf(ends[0]), to = Array.isArray(old) ? page.indexOf(ends[1]) + ends[1].length : from + old.length;
    return { what, from, to, now };
  }).sort((a, b) => a.from - b.from);
  let out = "", at = 0;
  for (const { what, from, to, now } of spans) {
    if (from < at || to < from) throw new Error(`the page has changed under the template: the place for ${what} lies in another change's`);
    out += page.slice(at, from) + now;
    at = to;
  }
  return out + page.slice(at);
}

/** The template's page, as text, from what sources() gave. */
export function built({ page, note, load: typed, catalogue, modules }: Sources): string {
  const filled = filledNote(note, { KINDS: Object.keys(catalogue).join(", "), FINISHES: finishNames(page).join(", ") });
  const script = { modules: modulesText({ modules, catalogue }), load: plain(typed) };
  for (const [name, text] of Object.entries(script))
    if (/<\/script|<!--/i.test(text)) throw new Error(`the ${name} hold </script or <!--, which would end the page's script`);
  for (const [name] of MODULES)
    if (new RegExp(`\\b(?:const|let|var|function|class) ${name}\\b`).test(page)) throw new Error(`scene_view.html has a ${name} of its own, and so has the template`);
  return changed(page, changes({ note: filled, blocks: BLOCKS, ...script }));
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const path = resolve(process.argv[2] ?? join(REPO, "out", FILE));
  const html = built(sources());
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, html);
  console.log(`${path}: ${Math.round(html.length / 1024)} KB, empty`);
}
