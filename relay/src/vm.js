/*
 * The way to the VM, for the relay's core routes and the add-ins' alike: the one Durable Object
 * (index.js, Relay) that keeps what waits for the VM, and the token that shows a request is the VM's.
 */
import { hex, sameSecret } from "./secrets.js";

const RELAY_NAME = "relay";  // the one Durable Object; another name would start an empty one
export const ASKS_PER_MINUTE = 60;  // from one address, for an app whose key only the VM can check
export const REQUEST_ID_RE = /^[0-9a-f]{8}$/;  // a request that waits for the VM's answer, as it names it

/* A new id for a request that waits for the VM's answer (askVm). */
export function newRequestId() {
  return hex(crypto.getRandomValues(new Uint8Array(4)));
}

export function relayObject(env) {
  return env.RELAY.get(env.RELAY.idFromName(RELAY_NAME));
}

/* Queue an envelope ({envelope_id, type, payload}) for the VM. limit ({who, most, user}): refused, 429, once
 * who queued most this minute (index.js, Relay). */
export function keepForVm(env, envelope, limit) {
  return relayObject(env).fetch(`https://relay/keep?${limitQuery(limit)}`, { method: "POST", body: JSON.stringify(envelope) });
}

function limitQuery(limit = {}) {
  return new URLSearchParams(Object.entries(limit).map(([name, value]) => [name, String(value)]));
}

/* The limit on requests whose sender only the VM can check (an app's key): by the address they come from. */
export function byAddress(request, most = ASKS_PER_MINUTE) {
  return { who: `ip:${request.headers.get("cf-connecting-ip") || "unknown"}`, most };
}

/* What an app past its limit hears. */
export function slowDown() {
  return Response.json({ error: "too many requests" }, { status: 429, headers: { "retry-after": "60" } });
}

/* Queue an envelope for the VM and wait up to waitFor ms for the VM to answer it (answerFromVm):
 * {answer} with what it put, or {late: true}. The envelope stays queued either way. Past limit (keepForVm)
 * nothing is queued: {limited: true}. */
export async function askVm(env, envelope, waitFor, limit) {
  const reply = await relayObject(env).fetch(`https://relay/ask?wait=${waitFor}&${limitQuery(limit)}`,
    { method: "POST", body: JSON.stringify(envelope) });
  return reply.json();
}

/* The VM's answer (JSON text) to the envelope askVm is waiting on: 204, or 410 once nothing waits. */
export function answerFromVm(env, envelopeId, body) {
  return relayObject(env).fetch(`https://relay/answer?id=${encodeURIComponent(envelopeId)}`, { method: "PUT", body });
}

export function fromTheVm(headers, env) {
  // Before the first deploy has set the token, nobody is the VM.
  return Boolean(env.RELAY_TOKEN) && sameSecret(headers.get("authorization") || "", `Bearer ${env.RELAY_TOKEN}`);
}
