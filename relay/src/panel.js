/*
 * The control panel's part of the relay (the router's side is lib/multiclaude/router/panel.py).
 *
 * The page sends Telegram's signed init data as "Authorization: tma <init data>". TELEGRAM_WEBAPP_KEY,
 * the key Telegram derives from the bot token, checks that signature but can't drive the bot; the VM
 * checks it again before it acts on a tap. A person's own pages (their tabs) get init data of their
 * own, signed here with the same key and naming the page (pageData), which nothing here or on the VM
 * accepts.
 */
import { fromHex, hmacHex, sameSecret } from "./secrets.js";

const SIGNED_FOR = 24 * 60 * 60;         // seconds Telegram's signature is trusted, as on the VM
export const SNAPSHOT_MAX = 256 * 1024;  // bytes
export const TAP_MAX = 4096;             // bytes of a tap's JSON, or of anything else the panel's page posts
export const TAPS_PER_MINUTE = 120;      // of a person on the bot
export const STRANGER_TAPS = 5;          // of someone the VM never put a panel for: any Telegram user may open the page
const ID_RE = /^[\w-]{1,64}$/;
const NOT_FOR_PAGES = ["hash", "signature", "query_id"];  // Telegram's own signatures, and the query only the bot answers

/* The Telegram user who opened the panel, from its init data, when Telegram signed it less than
 * signedFor seconds ago; null otherwise, and for the init data a page got (pageData). */
export async function webAppUser(initData, keyHex, now = Date.now(), signedFor = SIGNED_FOR) {
  if (!initData || !keyHex) return null;
  const fields = new URLSearchParams(initData);
  const hash = fields.get("hash") || "";
  fields.delete("hash");
  if (fields.has("page")) return null;
  if (!sameSecret(hash, await hashOf(fields, keyHex))) return null;
  if (now / 1000 - Number(fields.get("auth_date")) > signedFor) return null;
  try {
    const user = JSON.parse(fields.get("user"));
    return user && Number.isSafeInteger(user.id) ? user : null;
  } catch {
    return null;
  }
}

/* Init data for one of the person's own pages (url): theirs, without what only the bot may use,
 * signed now with page=url as Telegram signs it, so the page checks it as it would Telegram's. */
export async function pageData(initData, url, keyHex, now = Date.now()) {
  const fields = new URLSearchParams(initData);
  for (const name of NOT_FOR_PAGES) fields.delete(name);
  fields.set("auth_date", String(Math.floor(now / 1000)));
  fields.set("page", url);
  fields.set("hash", await hashOf(fields, keyHex));
  // %20 for a space, not "+", which a checker that splits the query and decodes each part keeps as "+"
  return [...fields].map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`).join("&");
}

/* Telegram's hash of init data: every field but the hash, sorted, one "key=value" a line. */
function hashOf(fields, keyHex) {
  const checked = [...fields].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
    .map(([key, value]) => `${key}=${value}`).join("\n");
  return hmacHex(fromHex(keyHex), checked);
}

export function initDataOf(headers) {
  return (headers.get("authorization") || "").replace(/^tma /, "");
}

/* What a page posted, as text, or null once it passes max bytes: no more of it is read than that. */
export async function postedText(request, max) {
  const reader = request.body?.getReader();
  if (!reader) return "";
  const chunks = [];
  let size = 0;
  for (let chunk = await reader.read(); !chunk.done; chunk = await reader.read()) {
    size += chunk.value.byteLength;
    if (size > max) {
      await reader.cancel();
      return null;
    }
    chunks.push(chunk.value);
  }
  return new TextDecoder().decode(await new Blob(chunks).arrayBuffer());
}

/* The fields of a JSON object a page posted; {} for anything else. */
export function fieldsOf(text) {
  try {
    const posted = JSON.parse(text);
    return posted && typeof posted === "object" && !Array.isArray(posted) ? posted : {};
  } catch {
    return {};
  }
}

/* The envelope that takes a tap ({id, action, args}) to the VM, or null for one that isn't. */
export function tapEnvelope(initData, body) {
  if (body.length > TAP_MAX) return null;
  let tap;
  try {
    tap = JSON.parse(body);
  } catch {
    return null;
  }
  if (!tap || !ID_RE.test(tap.id || "") || !ID_RE.test(tap.action || "")) return null;
  const args = tap.args && typeof tap.args === "object" ? tap.args : {};
  return { envelope_id: `panel:${tap.id}`, type: "panel", payload: { init_data: initData, id: tap.id, action: tap.action, args } };
}
