// The chat page's state (public/app/chatfeed.js), its highlighter and its Markdown's raw HTML, and the
// page's weight.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { gzipSync } from "node:zlib";

import { STRINGS, addOlder, apply, assistCheck, assistShown, composerCheck, enterSends, fillTemplate, hasGap, localMessage, modelGroups, newConversation,
  setState, statusText, targetBusy, targetStatusText,
  switchOutcome } from "../public/app/chatfeed.js";
import { highlight } from "../public/app/highlight.js";

const APP = new URL("../public/app/", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");

function message(seq, key = `a:${seq}`, extra = {}) {
  return { seq, kind: "assistant_message", key, ts: `2026-11-14T10:00:${String(seq % 60).padStart(2, "0")}.000Z`,
    markdown: `m${seq}`, ...extra };
}

test("a first read takes whatever seq comes, even after a clear far along", () => {
  const conversation = newConversation();
  const gap = apply(conversation, [message(1043), message(1044)], true);
  assert.equal(gap, false);
  assert.equal(conversation.lastSeq, 1044);
});

test("a jump in seq is a gap, and the re-read shows nothing twice", () => {
  const conversation = newConversation();
  apply(conversation, [message(99), message(100)], true);
  assert.equal(apply(conversation, [message(105)]), true);
  apply(conversation, [message(100), message(101), message(102), message(103), message(104), message(105)], true);
  assert.deepEqual(conversation.items.map((i) => i.key), ["a:99", "a:100", "a:101", "a:102", "a:103", "a:104", "a:105"]);
  assert.equal(hasGap(0, [message(7)]), false);
  assert.equal(hasGap(7, [message(8), message(10)]), true);
});

test("the page's own message turns into the router's as it goes, never back", () => {
  const conversation = newConversation();
  const mine = localMessage("cid-1", "hello", Date.parse("2026-11-14T10:00:30Z"));
  conversation.items.push(mine);
  setState(conversation, "cid-1", "queued");
  apply(conversation, [{ seq: 5, kind: "user_message", key: "u:812", client_id: "cid-1", text: "hello", state: "delivered",
    ts: "2026-11-14T10:00:30.100Z", source: "miniapp" }], true);
  apply(conversation, [{ seq: 6, kind: "user_message", key: "u:812", client_id: "cid-1", text: "hello", state: "queued",
    ts: "2026-11-14T10:00:30.100Z", source: "miniapp" }]);
  assert.deepEqual(conversation.items.map((i) => [i.key, i.state, i.local]), [["u:812", "delivered", false]]);
});

test("an edit changes its message in place, and a cleared event empties the conversation", () => {
  const conversation = newConversation();
  apply(conversation, [message(1), message(2)], true);
  apply(conversation, [{ seq: 3, kind: "message_edited", key: "a:1", markdown: "changed" }]);
  assert.equal(conversation.items[0].markdown, "changed");
  apply(conversation, [{ seq: 4, kind: "cleared" }]);
  assert.deepEqual(conversation.items, []);
});

test("older history goes before what's shown, once", () => {
  const conversation = newConversation();
  apply(conversation, [message(10), { seq: 11, kind: "history", cursor: { end: 5 } }], true);
  addOlder(conversation, [message(8), message(9), message(10)], null);
  assert.deepEqual(conversation.items.map((i) => i.key), ["a:8", "a:9", "a:10"]);
  assert.equal(conversation.cursor, null);
});

test("the composer counts from 14,000 and refuses more than 16,000 or nothing", () => {
  assert.deepEqual(composerCheck("x".repeat(13999)), { ok: true, counter: "", reason: "" });
  assert.equal(composerCheck("x".repeat(14000)).counter, "14,000 / 16,000");
  const over = composerCheck("x".repeat(16001));
  assert.equal(over.ok, false);
  assert.equal(over.counter, "16,001 / 16,000");
  assert.equal(composerCheck("  \n ").ok, false);
});

test("the status line says what runs and for how long", () => {
  const since = "2026-11-14T10:00:00.000Z";
  const at = Date.parse(since) + 12_000;
  assert.equal(statusText({ state: "thinking", since }, at), "Thinking… 12s");
  assert.equal(statusText({ state: "tool", tool: "Bash", since }, at), "Running: Bash 12s");
  assert.equal(statusText({ state: "waking", since }, at + 60_000), "Waking up… 1m 12s");
  assert.equal(statusText({ state: "idle", since }, at), "");
});

test("Enter sends on a desktop Telegram and adds a line on a phone", () => {
  assert.equal(enterSends("tdesktop"), true);
  assert.equal(enterSends("ios"), false);
  assert.equal(enterSends("android"), false);
});

test("a router notice tells a switch that failed", () => {
  assert.deepEqual(switchOutcome("⚠️ Couldn't switch effort: max isn't available"),
    { setting: "effort", failed: true, text: "Couldn't switch effort: max isn't available" });
  assert.equal(switchOutcome("✅ Model: Sonnet (this session only)").failed, false);
  assert.equal(switchOutcome("Hello"), null);
});

test("code is highlighted, and never let out as HTML", () => {
  assert.equal(highlight("<b>", "nosuchlanguage"), "&lt;b&gt;");
  const python = highlight("def f():\n    return '<x>'  # done", "python");
  assert.match(python, /<span class="hl-k">def<\/span>/);
  assert.match(python, /<span class="hl-s">'&lt;x&gt;'<\/span>/);
  assert.match(python, /<span class="hl-c"># done<\/span>/);
  assert.doesNotMatch(python, /<x>/);
});

test("raw HTML in an answer is shown as text, but for a collapsible section", async () => {
  // The page's DOMPurify then removes anything that could still run.
  const { rawHtml } = await import("../public/app/markdown.js");
  assert.equal(rawHtml("<details><summary>More</summary>"), "<details><summary>More</summary>");
  assert.equal(rawHtml("<img src=x onerror=alert(1)>"), "&lt;img src=x onerror=alert(1)&gt;");
  assert.equal(rawHtml("<script>alert(1)</script>"), "&lt;script&gt;alert(1)&lt;/script&gt;");
});

test("every string the chat shows is in one table", () => {
  assert.equal(typeof STRINGS.stranger, "string");
  assert.equal(STRINGS.reopen, "For safety, reopen the chat to keep sending.");
});

test("the page weighs under 300 KB gzipped, Telegram's script aside", () => {
  const files = [];
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) walk(path);
      else if (name !== "telegram-web-app.js" && /\.(js|mjs|css|html)$/.test(name)) files.push(path);
    }
  };
  walk(APP);
  const weight = files.reduce((sum, path) => sum + gzipSync(readFileSync(path)).length, 0);
  assert.ok(weight < 300 * 1024, `${weight} bytes`);
});

test("opening the panel loads no chat: chat.js comes once the add-in is on, markdown.js once the chat screen or a tab needs it", () => {
  const panel = readFileSync(join(APP, "app.js"), "utf8");
  const chat = readFileSync(join(APP, "chat.js"), "utf8");
  assert.doesNotMatch(panel, /^import [^;]*chat\.js/m);
  assert.match(panel, /import\("\.\/chat\.js"\)/);
  assert.doesNotMatch(chat, /^import [^;]*markdown\.js/m);
  assert.match(chat, /import\("\.\/markdown\.js"\)/);
});

test("an action's form fills its template, a switch with its words, and nothing else", () => {
  const action = { template: "/go {pipeline} in {repo}: {task}. {private}",
    form: [{ name: "pipeline" }, { name: "repo" }, { name: "task", type: "textarea" },
      { name: "private", type: "switch", on: "Private.", off: "Not private." }] };
  assert.equal(fillTemplate(action, { pipeline: "review", repo: "~/x", task: "look", private: false }),
    "/go review in ~/x: look. Not private.");
  assert.equal(fillTemplate(action, { pipeline: "review", repo: "~/x", task: "look", private: true }),
    "/go review in ~/x: look. Private.");
});

test("the model sheet lists Claude's models first, then each add-in's group", () => {
  const groups = modelGroups(["opus", "sonnet"], [{ target: "ext:a", label: "A", group: "Elsewhere" },
    { target: "ext:b", label: "B", group: "Elsewhere" }, { target: "other:c", label: "C", group: "Other" }]);
  assert.deepEqual(groups.map((g) => [g.title, g.models.length]), [["Claude", 2], ["Elsewhere", 2], ["Other", 1]]);
});

test("a target's status and an add-in's state are kept apart from the assistant's", () => {
  const conversation = newConversation();
  const since = "2026-11-14T10:00:00.000Z";
  apply(conversation, [{ seq: 1, kind: "status", state: "idle", since },
    { seq: 2, kind: "status", target: "ext:m1", state: "running", text: "Loading the model…", since },
    { seq: 3, kind: "addon_state", addon: "ext", state: { runs: [1] } },
    { seq: 4, kind: "model_message", key: "ext:1", target: "ext:m1", markdown: "Hel", done: false, ts: since }], true);
  apply(conversation, [{ seq: 5, kind: "model_message", key: "ext:1", target: "ext:m1", markdown: "Hello", done: true, ts: since }]);
  assert.equal(conversation.status.state, "idle");
  assert.equal(targetBusy(conversation, "ext:m1"), true);
  assert.equal(targetStatusText(conversation.targets["ext:m1"], Date.parse(since) + 5000), "Loading the model… 5s");
  assert.deepEqual(conversation.addonStates.ext, { runs: [1] });
  assert.deepEqual(conversation.items.map((i) => [i.key, i.markdown, i.done]), [["ext:1", "Hello", true]]);
});

test("Improve shows only where the form's add-in can help, and only for text it may send", () => {
  const action = { addon: "ext" };
  const field = { name: "task", type: "textarea", assist: { label: "✨ Improve" } };
  assert.equal(assistShown(action, field, { assist: ["ext"] }), true);
  assert.equal(assistShown(action, field, { assist: [] }), false);
  assert.equal(assistShown(action, { ...field, assist: undefined }, { assist: ["ext"] }), false);
  assert.equal(assistCheck("  ").ok, false);
  assert.equal(assistCheck("x".repeat(8001)).ok, false);
  assert.equal(assistCheck("look at it").ok, true);
  const conversation = newConversation();
  for (const id of ["c1", "c2"]) conversation.awaited.add(id);
  apply(conversation, [{ seq: 1, kind: "assist_result", client_id: "c1", error: "timed out" }], true);
  assert.deepEqual(conversation.assists.c1, { text: undefined, error: "timed out" });
  apply(conversation, [{ seq: 2, kind: "assist_result", client_id: "c2", text: "ok", data: { rows: [1] } }], true);
  assert.deepEqual(conversation.assists.c2.data, { rows: [1] });
  assert.equal(conversation.assists.c2.text, "ok");
  apply(conversation, [{ seq: 3, kind: "assist_result", client_id: "c2", text: "ok" }], true);  // a stripped re-read
  assert.deepEqual(conversation.assists.c2.data, { rows: [1] });
  apply(conversation, [{ seq: 4, kind: "assist_result", client_id: "c2", text: "ok", data: { rows: [2] } }], false);
  assert.deepEqual(conversation.assists.c2.data, { rows: [2] });
  apply(conversation, [{ seq: 5, kind: "assist_result", client_id: "other", text: "ok", data: { rows: [3] } }], false);
  assert.equal(conversation.assists.other, undefined);  // not awaited: another device's, or too late
  assert.deepEqual(Object.keys(conversation.assists).sort(), ["c1", "c2"]);
});

test("a tab's files: fetched once with the page's signature, kept as blob URLs, the oldest let go past the limit", async () => {
  const { fileGetter } = await import("../public/app/chatfeed.js");
  const calls = [];
  const revoked = [];
  const answers = { k1: 200, k2: 404, k3: 403, k4: 200 };
  const fetchFn = async (url, options) => {
    calls.push([url, options.headers.authorization]);
    const key = url.split("/").pop();
    return new Response(new Uint8Array([1, 2]), { status: answers[key] ?? 200, headers: { "content-type": "image/png" } });
  };
  let n = 0;
  const get = fileGetter({ addon: "printer", initData: () => "signed", fetchFn, toUrl: () => `blob:${++n}`,
    revoke: (url) => revoked.push(url), keep: 2 });
  assert.equal(await get("k1"), "blob:1");
  assert.equal(await get("k1"), "blob:1");
  assert.deepEqual(calls, [["/app/chat/files/printer/k1", "tma signed"]]);
  await assert.rejects(get("k2"), /expired/);
  await assert.rejects(get("k3"), /forbidden/);
  await get("k4");
  await get("k5");
  assert.deepEqual(revoked, ["blob:1"]);
});

test("a tab's file stays while the tab shows it: a hit counts as use, and release lets one go", async () => {
  const { fileGetter } = await import("../public/app/chatfeed.js");
  const revoked = [];
  let n = 0;
  const get = fileGetter({ addon: "printer", initData: () => "s", toUrl: () => `blob:${++n}`, revoke: (url) => revoked.push(url), keep: 2,
    fetchFn: async () => new Response(new Uint8Array([1]), { status: 200 }) });
  await get("a");
  await get("b");
  await get("a");   // used again: b is now the oldest
  await get("c");
  assert.deepEqual(revoked, ["blob:2"]);
  get.release("a");
  assert.deepEqual(revoked, ["blob:2", "blob:1"]);
  assert.equal(await get("a"), "blob:4");
});


// -- The Telegram Back button for add-in tabs ---------------------------------------------------

import { backRouter } from "../public/app/chatfeed.js";

function backHarness() {
  const shown = [];
  const router = backRouter({ show: () => shown.push("show"), hide: () => shown.push("hide") });
  return { router, shown, last: () => shown.at(-1) };
}

test("a tab's back handler shows the button while that tab is current", () => {
  const { router, last } = backHarness();
  router.tab("print");
  let pressed = 0;
  router.set("print", () => pressed++);
  assert.equal(last(), "show");
  assert.equal(router.press(), true);
  assert.equal(pressed, 1);
  router.set("print", null);
  assert.equal(last(), "hide");
  assert.equal(router.press(), false);
});

test("the shell's own sheet owns the button while it is open", () => {
  const { router, last } = backHarness();
  router.tab("print");
  let pressed = 0;
  router.set("print", () => pressed++);
  router.sheet(true);
  assert.equal(last(), "show");
  assert.equal(router.press(), false);  // the shell closes its sheet
  assert.equal(pressed, 0);
  router.sheet(false);
  assert.equal(last(), "show");  // the tab's handler is back
  assert.equal(router.press(), true);
  assert.equal(pressed, 1);
});

test("another tab hides the button and never runs a hidden tab's handler", () => {
  const { router, last } = backHarness();
  router.tab("print");
  let pressed = 0;
  router.set("print", () => pressed++);
  router.tab("chat");
  assert.equal(last(), "hide");
  assert.equal(router.press(), false);
  router.set("print", () => pressed++);  // set while hidden: kept, not shown
  assert.equal(last(), "hide");
  router.tab("print");
  assert.equal(last(), "show");
  router.press();
  assert.equal(pressed, 1);
});

test("without any handler or sheet the button stays hidden", () => {
  const { router, shown } = backHarness();
  router.tab("chat");
  router.sheet(false);
  assert.ok(!shown.includes("show"));
});


test("a tab's api.back is keyed by the tab's id, which differs from its add-in's name", async () => {
  const { backRouter: router, tabBack } = await import("../public/app/chatfeed.js");
  const shown = [];
  const back = router({ show: () => shown.push("show"), hide: () => shown.push("hide") });
  back.tab("printer:print");  // the shell's tab ids are "<addon>:<tab>"
  tabBack(back, "printer:print")(() => {});
  assert.equal(shown.at(-1), "show");
  const source = readFileSync(join(APP, "chat.js"), "utf8");
  assert.match(source, /back: tabBack\(back, entry\.tab\.id\)/);  // the shell wires it by the tab's id
});

// -- The chat screen off, and add-in tabs in the page's language ------------------------------------

test("the chat screen shows only while the router's settings say so, or, before any, when the page opened on it", async () => {
  const { chatScreen } = await import("../public/app/chatfeed.js");
  assert.equal(chatScreen({ screen: true }, false), true);
  assert.equal(chatScreen({ screen: false }, true), false);
  assert.equal(chatScreen({}, false), true);  // a router from before the setting: the screen was always on
  assert.equal(chatScreen(null, true), true);
  assert.equal(chatScreen(null, false), false);
});

test("a tab's title is its add-in's text, or its text in the page's language, else English, else any", async () => {
  const { tabTitle } = await import("../public/app/chatfeed.js");
  assert.equal(tabTitle({ id: "p:print", title: "Print" }, "ru"), "Print");
  const titles = { id: "p:print", title: { en: "Print", ru: "Печать", uk: "Друк" } };
  assert.deepEqual(["en", "ru", "uk"].map((code) => tabTitle(titles, code)), ["Print", "Печать", "Друк"]);
  assert.equal(tabTitle({ id: "p:print", title: { en: "Print" } }, "uk"), "Print");
  assert.equal(tabTitle({ id: "p:print", title: { ru: "Печать" } }, "uk"), "Печать");
  assert.equal(tabTitle({ id: "p:print", title: {} }, "en"), "p:print");
});

test("a tab's listener that throws is told off, never lets the throw reach the page", async () => {
  const { guarded } = await import("../public/app/chatfeed.js");
  const warned = [];
  const calls = [];
  const listener = guarded((code) => { calls.push(code); throw new Error("broken"); }, "printer", (text) => warned.push(text));
  assert.doesNotThrow(() => listener("ru"));
  assert.deepEqual([calls, warned], [["ru"], ["printer's tab: broken"]]);
});
