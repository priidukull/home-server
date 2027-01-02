/* Write the home template: one page without a server, for a person to give to their AI chat agent.

    node template/build.ts [where to write it]        (npm run template; out/build-my-home-in-3d--read-the-note-inside.html if not said)

The file is template/page.html with three things put in, each at its {{PLACE}}: the note that tells
an AI model how to build a person's home, or a room of it, in the file (template/note.txt); what
the file says of itself to a reader that sees no comments; and the repository's modules, their
types taken out, so that the page builds its shapes itself from the flat and the look that lie in
it as two blocks of JSON. It ships empty.

Everything comes from tracked sources.
*/
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { stripTypeScriptTypes } from "node:module";
import type { Kind } from "../src/types.ts";

/** One of the repository's modules, as the page gets it: under a name, from a path, with its text. */
export interface Module { name: string; path: string; text: string }
export interface Sources { page: string; note: string; catalogue: Record<string, Kind>; modules: Module[] }
/** The page's modules, run. */
export interface Modules {
  layout: typeof import("../src/layout.ts"); shapes: typeof import("../src/scene.ts");
  looks: typeof import("../src/look.ts"); home: typeof import("./home.ts");
}

const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "..");

// The modules the page gets, each as one value of this name. A module may import only the
// catalogue and the modules before it, each under its name here.
const MODULES = [["layout", "src/layout.ts"], ["shapes", "src/scene.ts"], ["looks", "src/look.ts"], ["home", "template/home.ts"]];
const CATALOGUE = "src/catalogue.json";
// The file's name is all that some chats read of it until they are asked something (ChatGPT, given the file
// alone, answered from the name), so the name says what is wanted and where the rest is.
const FILE = "build-my-home-in-3d--read-the-note-inside.html";
const MODULES_START = "// ------------------------------------------------------------------ the repository's modules, as they are there";
const MODULES_END = "// ------------------------------------------------------------------ the end of the repository's modules";

/** Everything the template is made of, read from the repository. */
export function sources(): Sources {
  const read = (path: string) => readFileSync(join(REPO, path), "utf-8");
  return { page: read("template/page.html"), note: read("template/note.txt"),
           catalogue: JSON.parse(read(CATALOGUE)),
           modules: MODULES.map(([name, path]) => ({ name, path, text: read(path) })) };
}

// A value as JSON that is safe inside a script element.
const line = (value: unknown) => JSON.stringify(value).replaceAll("<", "\\u003c");

// ------------------------------------------------------------------ the places
// A text with its {{NAME}} places filled in. Each value must have its place in the text, and the
// text no place without a value. `what` names the text in a message.
function placed(text: string, values: Record<string, string>, what: string): string {
  for (const [place] of text.matchAll(/\{\{[^{}]*\}\}/g))
    if (!Object.hasOwn(values, place.slice(2, -2))) throw new Error(`${what} has the place ${place}, and the build has nothing to put there; it has ${Object.keys(values).map((name) => `{{${name}}}`).join(", ")}`);
  for (const name of Object.keys(values))
    if (!text.includes(`{{${name}}}`)) throw new Error(`${what} has no place {{${name}}}`);
  return text.replace(/\{\{([^{}]*)\}\}/g, (_place, name: string) => values[name]);   // in one go: what is put in is not read again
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

// ------------------------------------------------------------------ the page
const blockStart = (id: string) => `<script type="application/json" id="${id}">`;

/** The text of one of a built page's two data blocks ("flat" or "look"). For tests. */
export function block(page: string, id: "flat" | "look"): string {
  const [, text] = page.split(blockStart(id));
  if (text === undefined) throw new Error(`the page has no ${id} block`);
  return text.split("</script>")[0];
}

/** A built page with other texts in its two blocks: the way an AI model changes it. For tests. */
export function withBlocks(page: string, flat: string, look: string): string {
  const put = (text: string, id: "flat" | "look", now: string) => text.replace(blockStart(id) + block(text, id), () => `${blockStart(id)}\n${now}\n`);
  return put(put(page, "flat", flat), "look", look);
}

const ABOUT = "A 3D home model for an AI chat assistant to fill in. As it comes, it is empty: there is nothing in it to change yet. "
  + "A person who gives this file to an assistant, with a message or without one, wants their own home built in it, and is most likely not a developer. "
  + "The assistant's first reply is short and in plain words, says nothing of HTML, code, templates or the page's controls, and asks three things: "
  + "which room or rooms it is and what the person is trying to decide; whether they have a floor plan or a sketch (a phone photo of a pencil sketch is enough); "
  + "and whether it should show furniture, for which photos of the rooms are the easiest. "
  + "Before it builds anything, the assistant reads the whole note in the comment at the top of this file's source, which says how.";

/** The template's page, as text, from what sources() gave. */
export function built({ page, note, catalogue, modules }: Sources): string {
  const filled = placed(note, { KINDS: Object.keys(catalogue).join(", "), FINISHES: finishNames(page).join(", ") }, "the note");
  if (filled.includes("-->")) throw new Error("the note holds -->, which would end the comment it is put in");
  const script = modulesText({ modules, catalogue });
  if (/<\/script|<!--/i.test(script)) throw new Error("the modules hold </script or <!--, which would end the page's script");
  for (const [name] of MODULES)
    if (new RegExp(`\\b(?:const|let|var|function|class) ${name}\\b`).test(page)) throw new Error(`the page has a ${name} of its own, and so have the modules`);
  return placed(page, { NOTE: filled, ABOUT, MODULES: script }, "the page");
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const path = resolve(process.argv[2] ?? join(REPO, "out", FILE));
  const html = built(sources());
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, html);
  console.log(`${path}: ${Math.round(html.length / 1024)} KB, empty`);
}
