// The control panel's part of the relay (src/panel.js and its routes in src/index.js). Init data
// is signed here as Telegram signs it.
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { test } from "node:test";

import relay from "../src/index.js";
import { STRANGER_TAPS, postedText, tapEnvelope, webAppUser } from "../src/panel.js";
import { fakeSocket, namespaceOf, newRelay } from "./fakes.js";

const BOT_TOKEN = "123:bot-token";
const WEBAPP_KEY = createHmac("sha256", "WebAppData").update(BOT_TOKEN).digest("hex");
const NOW = 1_791_530_000_000;
const ALICE = 100;
const BOB = 101;
const HOME = "https://home.example/?from=panel&lang=en";
const BOBS = "https://bob.example/";

function signed({ id = ALICE, token = BOT_TOKEN, authDate = NOW / 1000, name = "Alice", extra = {} } = {}) {
  const fields = { auth_date: String(authDate), query_id: "AAH", signature: "sig",
    user: JSON.stringify({ id, first_name: name }), ...extra };
  const checked = Object.keys(fields).sort().map((key) => `${key}=${fields[key]}`).join("\n");
  const secret = createHmac("sha256", "WebAppData").update(token).digest();
  return new URLSearchParams({ ...fields, hash: createHmac("sha256", secret).update(checked).digest("hex") }).toString();
}

function fromPage(path, initData, body = {}) {
  return new Request(`https://relay.test${path}`, { method: "POST", body: JSON.stringify(body),
    headers: { authorization: `tma ${initData}`, "content-type": "application/json" } });
}

function panelEnv(queue = newRelay()) {
  return { TELEGRAM_WEBAPP_KEY: WEBAPP_KEY, RELAY_TOKEN: "vm-token", RELAY: namespaceOf(queue) };
}

test("init data Telegram signed for this bot names who opened the panel", async () => {
  assert.equal((await webAppUser(signed(), WEBAPP_KEY, NOW)).id, ALICE);
});

test("init data signed for another bot, a day old, changed, or missing names no one", async () => {
  assert.equal(await webAppUser(signed({ token: "999:another-bot" }), WEBAPP_KEY, NOW), null);
  assert.equal(await webAppUser(signed({ authDate: NOW / 1000 - 25 * 3600 }), WEBAPP_KEY, NOW), null);
  assert.equal(await webAppUser(signed().replace("Alice", "Eve"), WEBAPP_KEY, NOW), null);
  assert.equal(await webAppUser("", WEBAPP_KEY, NOW), null);
  assert.equal(await webAppUser(signed(), undefined, NOW), null);
});

test("a tap becomes a panel envelope that carries the init data for the VM to check again", () => {
  const envelope = tapEnvelope("init", JSON.stringify({ id: "t1", action: "job", args: { command: "pause", id: "abc" } }));
  assert.deepEqual(envelope, { envelope_id: "panel:t1", type: "panel",
    payload: { init_data: "init", id: "t1", action: "job", args: { command: "pause", id: "abc" } } });
  assert.equal(tapEnvelope("init", "not json"), null);
  assert.equal(tapEnvelope("init", JSON.stringify({ id: "t 1", action: "job" })), null);
  assert.equal(tapEnvelope("init", JSON.stringify({ id: "t1", action: "x".repeat(5000) })), null);
});

test("before the VM has put a snapshot, the page gets null", async (t) => {
  t.mock.method(Date, "now", () => NOW);
  const reply = await relay.fetch(fromPage("/app/state", signed()), panelEnv());
  assert.deepEqual(await reply.json(), { snapshot: null, version: 0 });
});

test("the page gets the snapshot the VM put last for whoever opened it, and no one else's", async (t) => {
  t.mock.method(Date, "now", () => NOW);
  const env = panelEnv();
  for (const [user, display] of [[ALICE, "Alice"], [101, "Bob"], [ALICE, "Alice again"]]) {
    const put = await relay.fetch(new Request(`https://relay.test/panel/${user}`, { method: "PUT",
      body: JSON.stringify({ person: { display } }), headers: { authorization: "Bearer vm-token" } }), env);
    assert.equal(put.status, 204);
  }
  const reply = await relay.fetch(fromPage("/app/state", signed()), env);
  assert.deepEqual(await reply.json(), { snapshot: { person: { display: "Alice again" } }, version: NOW });
});

test("a read for a newer snapshot waits until the VM puts one", async () => {
  const queue = newRelay();
  queue.keepPanel("100", '{"n":1}', 1000);
  const reading = queue.panel("100", 1000, 60_000);
  queue.keepPanel("101", '{"n":"theirs"}', 1500);
  queue.keepPanel("100", '{"n":2}', 2000);
  assert.deepEqual(await (await reading).json(), { snapshot: { n: 2 }, version: 2000 });
  assert.equal(queue.waiting.size, 0);
});

test("a read for a newer snapshot answers at once when there is one", async () => {
  const queue = newRelay();
  queue.keepPanel("100", '{"n":2}', 2000);
  assert.deepEqual(await (await queue.panel("100", 1000)).json(), { snapshot: { n: 2 }, version: 2000 });
});

test("a read that waited in vain gets the snapshot there is", async () => {
  const queue = newRelay();
  queue.keepPanel("100", '{"n":1}', 1000);
  assert.deepEqual(await (await queue.panel("100", 1000, 5)).json(), { snapshot: { n: 1 }, version: 1000 });
  assert.equal(queue.waiting.size, 0);
});

test("only the VM, with its token, puts snapshots", async () => {
  const reply = await relay.fetch(new Request("https://relay.test/panel/100", { method: "PUT", body: "{}",
    headers: { authorization: "Bearer guess" } }), panelEnv());
  assert.equal(reply.status, 401);
});

test("a tap is queued for the VM and goes to it at once when it's connected", async (t) => {
  t.mock.method(Date, "now", () => NOW);
  const vm = fakeSocket();
  const initData = signed();
  const reply = await relay.fetch(fromPage("/app/action", initData, { id: "t1", action: "refresh" }), panelEnv(newRelay([vm])));
  assert.equal(reply.status, 202);
  assert.deepEqual(vm.sent, [{ envelope_id: "panel:t1", type: "panel",
    payload: { init_data: initData, id: "t1", action: "refresh", args: {} } }]);
});

test("an unsigned page gets nothing and queues nothing", async (t) => {
  t.mock.method(Date, "now", () => NOW);
  const vm = fakeSocket();
  const env = panelEnv(newRelay([vm]));
  const forged = signed({ token: "999:another-bot" });
  assert.equal((await relay.fetch(fromPage("/app/state", forged), env)).status, 401);
  assert.equal((await relay.fetch(fromPage("/app/action", forged, { id: "t1", action: "refresh" }), env)).status, 401);
  assert.deepEqual(vm.sent, []);
});

test("someone the VM put no panel for may tap a few times a minute, a person on the bot much more", async (t) => {
  t.mock.method(Date, "now", () => NOW);
  const vm = fakeSocket();
  const queue = newRelay([vm]);
  const env = panelEnv(queue);
  queue.keepPanel(String(ALICE), "{}", NOW);
  const taps = async (id, count) => {
    const statuses = [];
    for (let n = 0; n < count; n++) {
      statuses.push((await relay.fetch(fromPage("/app/action", signed({ id }), { id: `t-${id}-${n}`, action: "refresh" }), env)).status);
    }
    return statuses;
  };

  assert.deepEqual(await taps(666, STRANGER_TAPS + 1), [...Array(STRANGER_TAPS).fill(202), 429]);
  assert.ok((await taps(ALICE, STRANGER_TAPS * 3)).every((status) => status === 202));
  assert.equal(vm.sent.length, STRANGER_TAPS * 4);
});

test("a read whose body isn't an object, or is over 4 KB, is a plain read", async (t) => {
  t.mock.method(Date, "now", () => NOW);
  for (const body of [null, "x".repeat(5000)]) {
    const reply = await relay.fetch(fromPage("/app/state", signed(), body), panelEnv());
    assert.deepEqual(await reply.json(), { snapshot: null, version: 0 });
  }
});

test("a tap over 4 KB is turned away and queues nothing", async (t) => {
  t.mock.method(Date, "now", () => NOW);
  const vm = fakeSocket();
  const tap = { id: "t1", action: "refresh", args: { pad: "x".repeat(5000) } };
  assert.equal((await relay.fetch(fromPage("/app/action", signed(), tap), panelEnv(newRelay([vm])))).status, 400);
  assert.deepEqual(vm.sent, []);
});

test("what a page posts is read up to a number of bytes, and no further", async () => {
  const posted = (body) => new Request("https://relay.test/app/state", { method: "POST", body });
  assert.equal(await postedText(posted("ab"), 2), "ab");
  assert.equal(await postedText(posted("éé"), 3), null);
  assert.equal(await postedText(posted("x".repeat(100_000)), 4096), null);
  assert.equal(await postedText(new Request("https://relay.test/app/state"), 10), "");
});

// --- the pages of a person's own tabs (panel_tabs) ---

/* Alice's snapshot lists HOME as a tab, Bob's BOBS. */
async function tabsEnv(t) {
  t.mock.method(Date, "now", () => NOW);
  const vm = fakeSocket();
  const env = panelEnv(newRelay([vm]));
  for (const [user, url] of [[ALICE, HOME], [BOB, BOBS]]) {
    await relay.fetch(new Request(`https://relay.test/panel/${user}`, { method: "PUT",
      body: JSON.stringify({ tabs: [{ title: "Home", url }] }), headers: { authorization: "Bearer vm-token" } }), env);
  }
  return { env, vm };
}

function askPageData(env, url, initData = signed()) {
  return relay.fetch(fromPage("/app/page-token", initData, { url }), env);
}

/* The fields of init data as a page checks it, with none of the relay's code: the query split and each
 * part decoded, the hash compared as Telegram makes it; null when it doesn't hold. */
function checkedAsAPage(data, token = BOT_TOKEN) {
  const { hash, ...fields } = Object.fromEntries(data.split("&").map((pair) => {
    const at = pair.indexOf("=");
    return [decodeURIComponent(pair.slice(0, at)), decodeURIComponent(pair.slice(at + 1))];
  }));
  const checked = Object.keys(fields).sort().map((key) => `${key}=${fields[key]}`).join("\n");
  const secret = createHmac("sha256", "WebAppData").update(token).digest();
  return hash === createHmac("sha256", secret).update(checked).digest("hex") ? fields : null;
}

test("a person's own tab gets their init data signed anew for it, which the page checks as Telegram's", async (t) => {
  const { env } = await tabsEnv(t);
  const reply = await askPageData(env, HOME, signed({ authDate: NOW / 1000 - 3 * 3600, name: "Ada + Lovelace Ω" }));

  assert.equal(reply.status, 200);
  const { data } = await reply.json();
  const fields = checkedAsAPage(data);
  assert.deepEqual(fields, { auth_date: String(NOW / 1000), page: HOME,
    user: JSON.stringify({ id: ALICE, first_name: "Ada + Lovelace Ω" }) });
  const { hash, ...read } = Object.fromEntries(new URLSearchParams(data));
  assert.deepEqual(read, fields);
});

test("an address that isn't one of the asker's own tabs gets nothing", async (t) => {
  const { env } = await tabsEnv(t);
  for (const url of [BOBS, "https://elsewhere.example/", `${HOME}#x`, undefined]) {
    assert.equal((await askPageData(env, url)).status, 403, String(url));
  }
  assert.equal((await askPageData(env, HOME, signed({ id: 102 }))).status, 403);
});

test("a page asking unsigned, or with init data over a day old, gets nothing", async (t) => {
  const { env } = await tabsEnv(t);
  for (const initData of [signed({ token: "999:another-bot" }), signed({ authDate: NOW / 1000 - 25 * 3600 }), ""]) {
    assert.equal((await askPageData(env, HOME, initData)).status, 401);
  }
});

test("init data signed for a page opens nothing here, not even another page's", async (t) => {
  const { env, vm } = await tabsEnv(t);
  const { data } = await (await askPageData(env, HOME)).json();

  assert.equal((await relay.fetch(fromPage("/app/state", data), env)).status, 401);
  assert.equal((await relay.fetch(fromPage("/app/action", data, { id: "t1", action: "refresh" }), env)).status, 401);
  assert.equal((await askPageData(env, HOME, data)).status, 401);
  assert.deepEqual(vm.sent, []);
  assert.equal(await webAppUser(signed({ extra: { page: HOME } }), WEBAPP_KEY, NOW), null);
});
