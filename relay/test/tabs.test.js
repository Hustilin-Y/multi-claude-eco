// The Mini App's one tab bar and its pages' sign-in (public/app/tabs.js).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { CHAT, keptTab, openedOnChat, pageAddress, pageToken, SETTINGS, shownTab, tabBar } from "../public/app/tabs.js";

const HOME = "https://home.example/";

function harness(wanted) {
  const drawn = [];
  const heard = [];
  const bar = tabBar((tabs, shown) => drawn.push([tabs.map((tab) => tab.id), shown]), wanted);
  bar.onShow((id) => heard.push(id));
  return { bar, drawn, heard };
}

function answer(status, body) {
  return async () => ({ ok: status < 300, status, json: async () => body });
}

test("a page opens with its sign-in in its address, next to what the address already asks", () => {
  assert.equal(pageAddress("https://home.example/?from=panel", "user=%7B%7D&hash=ab"),
    "https://home.example/?from=panel&tgWebAppData=user%3D%257B%257D%26hash%3Dab");
});

test("the bar shows the tab asked for while it has it, else Settings", () => {
  const tabs = [{ id: SETTINGS }, { id: HOME }];
  assert.equal(shownTab(tabs, HOME), HOME);
  assert.equal(shownTab(tabs, "https://gone.example/"), SETTINGS);
  assert.equal(shownTab([], null), SETTINGS);
});

test("one bar: Chat, Settings, the add-ins' tabs, then the person's pages, whoever sets them first", () => {
  const { bar, drawn } = harness();
  bar.set({ pages: [{ id: HOME, title: "Home" }], settings: [{ id: SETTINGS, title: "Settings" }] });
  bar.set({ addons: [{ id: "printer:print", title: "Print" }], chat: [{ id: CHAT, title: "Chat" }] });
  assert.deepEqual(drawn.at(-1), [[CHAT, SETTINGS, "printer:print", HOME], SETTINGS]);
});

test("the bar is drawn again only when its tabs or the tab shown change", () => {
  const { bar, drawn } = harness();
  bar.set({ settings: [{ id: SETTINGS, title: "Settings" }] });
  bar.set({ settings: [{ id: SETTINGS, title: "Settings" }] });
  assert.equal(drawn.length, 1);
  bar.set({ settings: [{ id: SETTINGS, title: "Настройки" }] });
  assert.equal(drawn.length, 2);
});

test("a tab asked for before it's in the bar shows once it comes, and Settings meanwhile", () => {
  const { bar, heard } = harness(CHAT);
  bar.set({ settings: [{ id: SETTINGS, title: "Settings" }] });
  bar.set({ chat: [{ id: CHAT, title: "Chat" }] });
  assert.deepEqual(heard, [SETTINGS, CHAT]);
});

test("a new snapshot leaves the tab shown alone, and a tab that goes falls back to Settings", () => {
  const { bar, heard } = harness();
  bar.set({ settings: [{ id: SETTINGS, title: "Settings" }], pages: [{ id: HOME, title: "Home" }] });
  bar.choose(HOME);
  bar.set({ pages: [{ id: HOME, title: "Home, renamed" }] });
  assert.deepEqual(heard, [SETTINGS, HOME]);
  bar.set({ pages: [] });
  assert.deepEqual([heard.at(-1), bar.shown()], [SETTINGS, SETTINGS]);
});

test("only the Chat button's ?tab=chat opens the Mini App on the chat", () => {
  assert.equal(openedOnChat("?tab=chat"), true);
  assert.equal(openedOnChat("?tab=settings"), false);
  assert.equal(openedOnChat(""), false);
});

test("the device keeps a page or Settings, never the chat or an add-in's tab, which come only later", () => {
  const pages = [{ title: "Home", url: HOME }];
  assert.equal(keptTab(HOME, pages), HOME);
  assert.equal(keptTab(SETTINGS, pages), SETTINGS);
  assert.equal(keptTab(CHAT, pages), SETTINGS);
  assert.equal(keptTab("printer:print", pages), SETTINGS);
});

test("a page's sign-in is asked of the relay for that page, with the panel's own signature", async () => {
  const asked = [];
  const fetchFn = async (path, options) => {
    asked.push([path, options.method, options.headers.authorization, JSON.parse(options.body)]);
    return answer(200, { data: "user=%7B%7D&page=x&hash=cd" })();
  };
  assert.deepEqual(await pageToken(HOME, "query_id=1&hash=ab", fetchFn), { data: "user=%7B%7D&page=x&hash=cd" });
  assert.deepEqual(asked, [["/app/page-token", "POST", "tma query_id=1&hash=ab", { url: HOME }]]);
});

test("a page the relay won't sign, or answers without data, is refused; no relay at all is unreachable", async () => {
  assert.deepEqual(await pageToken(HOME, "x", answer(403, { error: "not your page" })), { error: "refused" });
  assert.deepEqual(await pageToken(HOME, "x", answer(200, {})), { error: "refused" });
  const offline = async () => {
    throw new TypeError("Failed to fetch");
  };
  assert.deepEqual(await pageToken(HOME, "x", offline), { error: "unreachable" });
});

test("the page holds one tab bar, and loads only the panel's script: the chat's comes once its add-in is on", () => {
  const html = readFileSync(new URL("../public/app/index.html", import.meta.url), "utf8");
  assert.equal(html.match(/id="tabs"/g).length, 1);
  assert.deepEqual([...html.matchAll(/<script src="([^"]+)"/g)].map((m) => m[1]), ["telegram-web-app.js", "app.js"]);
  assert.doesNotMatch(html, /chat\.css/);
});
