// ------------------------------------------------------------------ the flat in this file
// The flat and the look are in this file's two data blocks; `home` (template/home.ts) makes their
// scene. This part is template/load.ts: it takes the place of scene_view.html's loading from a
// server, and uses that page's own names.
declare const home: typeof import("./home.ts");
declare const view: { ready?: boolean };
declare const walker: { pos: { toArray(): number[]; fromArray(numbers: number[]): unknown }; yaw: number; pitch: number };
declare const marker: { visible: boolean };
declare let mode: string;
declare function $(id: string): HTMLElement;
declare function open(scene: import("../src/types.ts").Scene): Promise<void>;
declare function setMode(next: string): void;
declare function redraw(): void;

// Where the viewer stood, kept by the browser if it keeps anything: a changed file opens at the same spot.
const KEPT = "where:" + location.pathname;
function keep() {
    if (!view.ready) return;
    try { localStorage.setItem(KEPT, JSON.stringify({ mode, pos: walker.pos.toArray(), yaw: walker.yaw, pitch: walker.pitch })); } catch (e) {}
}
function kept() {
    try { return JSON.parse(localStorage.getItem(KEPT) ?? "null"); } catch (e) { return null; }
}
window.addEventListener("pagehide", keep);
document.addEventListener("visibilitychange", keep);

// The page opens in the walk, where the look says it starts or where the viewer last stood.
async function load() {
    await open(home.sceneOf($("flat").textContent, $("look").textContent));
    const was = kept();
    if (was?.pos?.length === 3 && was.pos.every(Number.isFinite)) {
        walker.pos.fromArray(was.pos);
        walker.yaw = Number.isFinite(was.yaw) ? was.yaw : 0;
    }
    setMode(was?.mode === "overview" ? "overview" : "walk");
    if (was?.mode !== "overview" && Number.isFinite(was?.pitch)) walker.pitch = was.pitch;
    view.ready = true;
}

// An empty file says so as it is; broken data is named, for the person to pass on to their AI model.
function failed(e: Error) {
    $("load").textContent = e instanceof home.NoHome ? e.message : `This file's data can't be shown: ${e.message}`;
    marker.visible = false;
    $("bar").style.display = "none";
    redraw();
}

$("copy").addEventListener("click", async () => {
    const text = $("flat").textContent.trim();
    let done = false;
    try { await navigator.clipboard.writeText(text); done = true; } catch (e) {
        const area = Object.assign(document.createElement("textarea"), { value: text });
        document.body.append(area);
        area.select();
        try { done = document.execCommand("copy"); } catch (e2) {}
        area.remove();
    }
    $("copied").textContent = done ? "Copied." : "This browser did not allow copying.";
});

