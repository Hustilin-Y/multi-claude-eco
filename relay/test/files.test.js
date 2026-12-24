// The chat add-in's file channel: the VM puts a file for one reader, the page of that reader gets it.
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { test } from "node:test";

import { FILE_KEPT_FOR } from "../src/chat.js";
import relay from "../src/index.js";
import { fakeBucket, namespaceOf, newRelay } from "./fakes.js";

const BOT_TOKEN = "123:bot-token";
const WEBAPP_KEY = createHmac("sha256", "WebAppData").update(BOT_TOKEN).digest("hex");
const NOW = 1_791_530_000_000;
const ALICE = 100;
const BOB = 101;
const KEY = "aB3_dE6-gH9iJ2kL5mN8oP1qR4sT7uV0";
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0x00, 0x42]);

function signed({ id = ALICE, authDate = NOW / 1000, page } = {}) {
  const fields = { auth_date: String(authDate), query_id: "AAH", signature: "sig", user: JSON.stringify({ id, first_name: "A" }),
    ...(page ? { page } : {}) };
  const checked = Object.keys(fields).sort().map((key) => `${key}=${fields[key]}`).join("\n");
  const secret = createHmac("sha256", "WebAppData").update(BOT_TOKEN).digest();
  return new URLSearchParams({ ...fields, hash: createHmac("sha256", secret).update(checked).digest("hex") }).toString();
}

function env(t, { bucket = fakeBucket() } = {}) {
  t.mock.method(Date, "now", () => NOW);
  return { ADDONS: "chat", TELEGRAM_WEBAPP_KEY: WEBAPP_KEY, RELAY_TOKEN: "vm-token",
    RELAY: namespaceOf(newRelay([])), ...(bucket ? { ADDON_FILES: bucket } : {}) };
}

function put(e, { addon = "printer", key = KEY, reader = ALICE, body = JPEG, type = "image/jpeg", token = "vm-token" } = {}) {
  return relay.fetch(new Request(`https://relay.test/chat/files/${addon}/${key}?reader=${reader}`, {
    method: "PUT", body, headers: { authorization: `Bearer ${token}`, "content-type": type } }), e);
}

function get(e, { addon = "printer", key = KEY, initData = signed() } = {}) {
  return relay.fetch(new Request(`https://relay.test/app/chat/files/${addon}/${key}`, {
    headers: initData ? { authorization: `tma ${initData}` } : {} }), e);
}

test("a file put for a reader comes back to that reader's page, with its type", async (t) => {
  const e = env(t);
  assert.equal((await put(e)).status, 201);
  const answer = await get(e);
  assert.equal(answer.status, 200);
  assert.equal(answer.headers.get("content-type"), "image/jpeg");
  assert.match(answer.headers.get("cache-control"), /private/);
  assert.deepEqual(new Uint8Array(await answer.arrayBuffer()), JPEG);
});

test("another member, or a page without a signature, doesn't get it", async (t) => {
  const e = env(t);
  await put(e);
  assert.equal((await get(e, { initData: signed({ id: BOB }) })).status, 403);
  assert.equal((await get(e, { initData: null })).status, 401);
  assert.equal((await get(e, { initData: signed({ authDate: NOW / 1000 - 25 * 3600 }) })).status, 401);
});

test("init data signed for one of the reader's own pages doesn't get the file", async (t) => {
  const e = env(t);
  await put(e);
  assert.equal((await get(e, { initData: signed({ page: "https://home.example/" }) })).status, 401);
});

test("only the VM puts, and only what fits", async (t) => {
  const e = env(t);
  assert.equal((await put(e, { token: "nope" })).status, 401);
  assert.equal((await put(e, { body: new Uint8Array(8 * 1024 * 1024 + 1) })).status, 413);
  assert.equal((await put(e, { type: "text/html" })).status, 400);
  assert.equal((await put(e, { addon: "Bad_Name" })).status, 400);
  assert.equal((await put(e, { key: "short" })).status, 400);
  assert.equal((await put(e, { reader: "abc" })).status, 400);
  assert.equal((await get(e)).status, 404);
});

test("an unknown key or a file over a day old is not found", async (t) => {
  const bucket = fakeBucket();
  const e = env(t, { bucket });
  assert.equal((await get(e)).status, 404);
  await put(e);
  bucket.age(KEY, FILE_KEPT_FOR + 1);
  assert.equal((await get(e)).status, 404);
});

test("with no file store bound (no R2 on the account), both ways say so, but only to the VM and to a signed page", async (t) => {
  const e = env(t, { bucket: null });
  assert.equal((await put(e)).status, 503);
  assert.equal((await put(e, { token: "nope" })).status, 401);
  const answer = await get(e);
  assert.equal(answer.status, 503);
  assert.deepEqual(await answer.json(), { error: "no file store" });
  assert.equal((await get(e, { initData: null })).status, 401);
});
