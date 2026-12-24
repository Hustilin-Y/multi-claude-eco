/*
 * The control panel, a Telegram Mini App. It shows the snapshot the VM last put on the relay, which
 * the VM keeps current by itself, and sends each tap to the VM through the relay's queue
 * (src/panel.js; the VM's side is lib/multiclaude/router/panel.py). Opening it is one read. After a
 * tap it reads again, and the relay holds that read until the VM puts the snapshot with the answer.
 * Its words are in i18n.js, in the language the person chose in Profile or else Telegram's.
 */
import { duration, limitDetail, moment, outcomeOf, runFacts, size, tallyText } from "./format.js";
import { LANGUAGES, fromTelegram, has, lang, locale, setLang, t } from "./i18n.js";
import { heightOf, peak, sparklinePath, stepAt, stepEnd } from "./sparkline.js";
import { CHAT, keptTab, openedOnChat, pageAddress, pageToken, SETTINGS, tabBar } from "./tabs.js";

const tg = window.Telegram?.WebApp;

const ANSWER_WITHIN = 45000;     // ms before saying the VM hasn't answered a tap
const FOLLOW_FOR = 2 * 60e3;     // ms after a tap the page keeps reading changes: a switch, a server check
const SWITCH_WITHIN = 10 * 60e3; // ms a model or effort switch shows as asked for, while the assistant finishes its turn
const TURN_WITHIN = 2 * 60e3;    // ms a plugin or skill switch shows as asked for, while its command runs
const SERVERS_FRESH = 10 * 60;   // s: older server checks are done again when the panel opens
const TOAST_FOR = 3500;
const DISPLAY_MAX = 40;
const RUNS_FIRST = 10;           // job runs listed before "Show older runs"
const MODEL_NAMES = { opus: "Opus", sonnet: "Sonnet", haiku: "Haiku", fable: "Fable" };
const KEEP_KEY = "keep-switches";  // this phone's Keep after restarts switch, in localStorage
const LANGUAGE_KEY = "language";   // the language last chosen on this phone, in localStorage
const TAB_KEY = "tab";             // the tab chosen last on this phone: Settings or a page's address
const DEFAULT_QUIET_HOURS = "00:00-09:00";
const SAVED = "Saved.";          // the router's answer to a setting, shown in the page's language
const SAMPLE_STALE = 15 * 60;    // s: a machine sample this old means sampling, the router or the VM has stopped
const SPARK_WIDTH = 300;         // the sparklines' own units: the SVG stretches to the row
const SPARK_HEIGHT = 36;
const SVG = "http://www.w3.org/2000/svg";
const HALF_HOURS = Array.from({ length: 48 }, (_, i) => `${String(Math.floor(i / 2)).padStart(2, "0")}:${i % 2 ? "30" : "00"}`);

let snapshot = null;
let version = 0;             // the relay's version of that snapshot
let keep = storedKeep();     // the Keep after restarts switch
const waiting = new Map();   // tap id -> {action, args, since}, oldest first: taps the VM hasn't answered
const switching = {};        // "model" | "effort" -> {target, since}: asked for, not in effect yet
const turning = {};          // "plugin:<id>" | "skill:<name>" -> {on, since}: asked for, not in the snapshot yet
const opened = new Set();    // the plugins, skills and job runs shown opened, kept as the list is drawn again
let extensionsTab = "plugins";
const bar = tabBar(drawBar, openedOnChat(location.search) ? CHAT : storedChoice(TAB_KEY) ?? SETTINGS);
let openPage = null;         // the page tab shown, {url}: a new one each time it opens
let chatLoading = null;
let olderRunsShown = false;
let followUntil = 0;         // keep reading changes until then
let following = false;
let toastTimer = null;

class Unsigned extends Error {}

start();

async function start() {
  setLang(storedLanguage() || telegramLanguage());
  showWords();
  if (!tg?.initData) {
    showNotice(`${t("unsigned")}\n\n${launchDetails()}`);
    showStatus("");
    return;
  }
  tg.ready();
  tg.expand();
  if (tg.isVersionAtLeast("6.1")) {
    tg.setHeaderColor("secondary_bg_color");
    tg.setBackgroundColor("secondary_bg_color");
  }
  document.addEventListener("visibilitychange", () => document.hidden || read().catch(failed));
  offerHomeScreen();
  bar.onShow(showTab);
  showTabs();
  if (openedOnChat(location.search)) loadChat();  // at once, so the chat needn't wait for the snapshot
  try {
    await read();
  } catch (error) {
    failed(error);
  }
  if (!snapshot || serversStale()) tap("refresh");
}

/* The language Telegram says the person uses, until they choose one in Profile. */
function telegramLanguage() {
  return fromTelegram(tg?.initDataUnsafe?.user?.language_code);
}

/* The page's language: the one their entry names (or is about to), else Telegram's. */
function chooseLanguage() {
  const chosen = known(expected(snapshot.person.language, settingPick("language")));
  keepChoice(LANGUAGE_KEY, chosen);  // "" once their entry names none, so the next start is Telegram's
  const before = lang();
  setLang(chosen || telegramLanguage());
  if (lang() !== before) showWords();
}

function known(code) {
  return LANGUAGES.includes(code) ? code : "";
}

/* The words of the page itself, outside the sections: its title, the status line, the home screen button. */
function showWords() {
  document.title = t("title");
  for (const node of document.querySelectorAll("[data-i18n]")) node.textContent = t(node.dataset.i18n);
}

/* What the bot is called, as the VM's snapshot says. */
function botName() {
  return snapshot?.bot || t("bot.nameless");
}

function capitalized(text) {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function serversStale() {
  return !snapshot.mcp.checked || now() - snapshot.mcp.checked > SERVERS_FRESH;
}

/* --- talking to the relay --- */

async function relay(path, body = {}) {
  const response = await fetch(`/app/${path}`, {
    method: "POST",
    headers: { authorization: `tma ${tg.initData}`, "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (response.status === 401) throw new Unsigned();
  if (!response.ok) throw new Error(`the relay answered ${response.status}`);
  return response.status === 202 ? null : response.json();
}

/* The latest snapshot; with after, the relay answers once there's one newer than that version. */
async function read(after = 0) {
  const latest = await relay("state", { after });
  if (latest.snapshot) [snapshot, version] = [latest.snapshot, latest.version];
  settle();
  render();
}

async function tap(action, args = {}) {
  const id = crypto.randomUUID();
  waiting.set(id, { action, args, since: Date.now() });
  render();
  try {
    await relay("action", { id, action, args });
  } catch (error) {
    waiting.delete(id);
    render();
    failed(error);
    return;
  }
  followUntil = Date.now() + FOLLOW_FOR;
  follow();
}

/* Read each new snapshot while something is on its way: a tap's answer, a switch the assistant makes
 * once it finishes its turn, a server check. One read at a time, each waiting at the relay. */
async function follow() {
  if (following) return;
  following = true;
  try {
    while (Date.now() < followUntil
      && (waiting.size || Object.keys(switching).length || Object.keys(turning).length || snapshot?.mcp?.checking)) {
      await read(version || 1);  // before any snapshot, 1 waits for the first
    }
  } catch (error) {
    failed(error);
  } finally {
    following = false;
  }
}

/* The VM answers taps in order and keeps only the latest answer, so it settles every tap sent
 * before it too. */
function settle() {
  const answer = snapshot?.answer;
  if (answer && waiting.has(answer.id)) {
    for (const id of waiting.keys()) {
      waiting.delete(id);
      if (id === answer.id) break;
    }
    if (answer.text) toast(answer.text === SAVED ? t("answer.saved") : answer.text, answer.ok);
    tg.HapticFeedback?.notificationOccurred(answer.ok ? "success" : "error");
  }
  for (const [id, sent] of waiting) {
    if (Date.now() - sent.since > ANSWER_WITHIN) {
      waiting.delete(id);
      toast(t("relay.unanswered"), false);
    }
  }
}

function failed(error) {
  if (error instanceof Unsigned) {
    showNotice(t("relay.badSignature"));
  } else {
    showStatus(t("relay.unreachable"));
  }
}

/* What a value will be once the VM has the taps still waiting: what the latest tap that sets it
 * says (pick gives undefined for a tap that doesn't), else what the snapshot says. */
function expected(actual, pick) {
  let value = actual;
  for (const sent of waiting.values()) value = pick(sent) ?? value;
  return value;
}

function settingPick(field) {
  return (sent) => (sent.action === "setting" && sent.args.field === field ? sent.args.value : undefined);
}

function pausePick(job) {
  return (sent) => (sent.action === "job" && sent.args.id === job.id && sent.args.command !== "delete"
    ? sent.args.command === "pause" : undefined);
}

/* --- the page --- */

function render() {
  if (!snapshot) return;
  chooseLanguage();
  showStatus(statusLine());
  showTabs();
  if (addonOn("chat")) loadChat();
  section("claude", t("sec.claude"), claudeRows(), switchingNote());
  section("usage", t("sec.usage"), usageRows(), "");
  machineSections();
  section("jobs", t("sec.jobs"), jobRows(), jobsNote());
  if (snapshot.activity) section("activity", t("sec.activity"), activityRows(), activityNote());
  section("mcp", t("sec.mcp"), serverRows(), serversNote());
  section("extensions", t("sec.extensions"), extensionRows(), extensionsNote());
  section("profile", t("sec.profile"), profileRows(), profileNote());
  if (addonOn("quiet-hours")) section("quiet", t("sec.quiet"), quietRows(), quietNote());
  else document.getElementById("quiet")?.remove();
  if (addonOn("chat-tidy")) section("tidy", t("sec.tidy"), tidyRows(), tidyNote());
  else document.getElementById("tidy")?.remove();
}

/* Settings and the pages their entry adds, in the tab bar; the chat add-in adds its own tabs there. */
function showTabs() {
  bar.set({ settings: [{ id: SETTINGS, title: t("tabs.settings") }],
    pages: pages().map((tab) => ({ id: tab.url, title: tab.title })) });
}

function pages() {
  return snapshot?.tabs ?? [];
}

/* The bar shows while it has more than Settings. */
function drawBar(tabs, shown) {
  const nav = document.getElementById("tabs");
  nav.hidden = tabs.length < 2;
  nav.replaceChildren(...tabs.map((tab) => el("button", { type: "button", role: "tab", "aria-selected": String(tab.id === shown),
    onclick: () => openTab(tab.id) }, tab.title)));
  nav.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
}

function openTab(id) {
  keepChoice(TAB_KEY, keptTab(id, pages()));
  tg.HapticFeedback?.selectionChanged();
  bar.choose(id);
}

/* Settings is the control panel; every other tab fills the screen under the bar. */
function showTab(id) {
  document.getElementById("panel").hidden = id !== SETTINGS;
  document.body.classList.toggle("full-tab", id !== SETTINGS);
  showPage(pages().find((tab) => tab.url === id));
}

/* The page of the tab shown, in a frame kept while it stays shown, so a new snapshot doesn't load it
 * again. Leaving it closes the frame, which stops whatever the page streams, such as cameras. */
function showPage(tab) {
  const holder = document.getElementById("page");
  holder.hidden = !tab;
  if (openPage?.url === tab?.url) return;
  openPage = tab ? { url: tab.url } : null;
  holder.replaceChildren();
  if (tab) framePage(tab, openPage);
}

/* The frame gets the relay's sign-in for this page alone; without one, the page says why it can't open. */
async function framePage(tab, opening) {
  const signed = await pageToken(tab.url, tg.initData);
  if (openPage !== opening) return;  // left, or opened again, meanwhile
  document.getElementById("page").replaceChildren(signed.data
    ? el("iframe", { src: pageAddress(tab.url, signed.data), title: tab.title })
    : el("p", { className: "page-error" }, t(`page.${signed.error}`)));
}

/* The chat add-in's script, loaded once it's on or the Chat button opened the page: it adds its tabs to the bar. */
function loadChat() {
  chatLoading ??= import("./chat.js")
    .then((chat) => chat.start({ bar, snapshot: () => snapshot }))
    .catch((error) => toast(t("tab.failed", { error: error.message }), false));
}

/* Whether the owner has an add-in on: its settings show only then. */
function addonOn(name) {
  return (snapshot.addons || []).includes(name);
}

function statusLine() {
  return waiting.size ? t("status.updating") : "";
}

/* A section with its rows, left alone only while something is typed or picked in it. */
function section(id, title, rows, footnote) {
  let node = document.getElementById(id);
  if (!node) {
    node = el("section", { id }, el("h2", {}), el("div", { className: "card" }), el("p", { className: "footnote" }));
    document.getElementById("sections").append(node);
  }
  const [heading, card, foot] = node.children;
  heading.textContent = title;
  const typing = card.contains(document.activeElement) && document.activeElement.matches("input.field, textarea, select");
  if (!typing) card.replaceChildren(...rows);
  foot.textContent = footnote;
}

function claudeRows() {
  const claude = snapshot.claude;
  const model = shownSwitch("model", claude.current_model);
  const effort = shownSwitch("effort", claude.effort);
  return [
    el("div", { className: "row stack" }, el("span", {}, t("claude.model")),
      segmented(claude.models, model, (m) => askSwitch("model", m, model), modelName)),
    el("div", { className: "row stack" }, el("span", {}, t("claude.effort")),
      segmented(claude.efforts, effort, (e) => askSwitch("effort", e, effort), (e) => e)),
    el("div", { className: "row" },
      el("span", { className: "label" }, t("claude.keep"), el("span", { className: "sub" }, t("claude.keepSub"))),
      toggle(keep, keepAfterRestarts)),
    addonOn("model-fallback") ? restoreModelRow() : null,
    el("div", { className: "row" }, el("span", { className: "note" }, nowLine(claude))),
  ].filter(Boolean);
}

function restoreModelRow() {
  return el("div", { className: "row" },
    el("span", { className: "label" }, t("claude.restore"), el("span", { className: "sub" }, t("claude.restoreSub"))),
    toggle(Boolean(expected(snapshot.person.restore_model, settingPick("restore_model"))), (on) => setting("restore_model", on)));
}

function nowLine(claude) {
  const current = claude.model ? withEffort(claude.model, claude.effort, false) : t("claude.unknown");
  const line = t("claude.now", { now: current, after: afterRestart(claude) });
  return claude.asleep ? `${line} ${t("claude.asleep")}` : line;
}

/* "Opus 5.5, high effort"; without an effort, the model alone, or "default effort" after a restart. */
function withEffort(model, effort, saysDefault) {
  if (effort) return t("claude.withEffort", { model, effort });
  return saysDefault ? t("claude.withDefaultEffort", { model }) : model;
}

/* Their own saved model and effort, else the VM's default, else Claude Code's own. */
function afterRestart(claude) {
  const model = claude.saved_model ? modelName(claude.saved_model)
    : t("claude.default", { model: claude.shared_model ? modelName(claude.shared_model) : t("claude.recommended") });
  return withEffort(model, claude.saved_effort || claude.shared_effort, true);
}

function modelName(model) {
  return MODEL_NAMES[model] || model;
}

/* A tap on what's already chosen saves it as the default, with Keep on; without, there's nothing to do. */
function askSwitch(setting, target, chosen) {
  if (target === chosen && !keep) return;
  switching[setting] = { target, since: Date.now() };
  tg.HapticFeedback?.selectionChanged();
  tap(setting, { target, keep });
}

function storedKeep() {
  return storedChoice(KEEP_KEY) === "true";
}

function keepAfterRestarts(on) {
  keep = on;
  keepChoice(KEEP_KEY, String(on));
}

/* A choice kept on this phone, in localStorage; null when there's none or storage is off. */
function storedChoice(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function keepChoice(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // storage is off: it holds until the panel closes
  }
}

/* A switch shows as asked for until it's in effect: the assistant switches once it finishes its turn. */
function shownSwitch(setting, actual) {
  const asked = switching[setting];
  if (asked && (asked.target === actual || Date.now() - asked.since > SWITCH_WITHIN)) delete switching[setting];
  return switching[setting]?.target ?? actual;
}

function switchingNote() {
  const pending = Object.entries(switching)
    .map(([setting, { target }]) => t("claude.switchTo", { setting: t(`setting.${setting}`), target }));
  if (pending.length) return t("claude.switching", { what: pending.join(t("list.and")), bot: botName() });
  return t("claude.switchFirst");
}

function usageRows() {
  const usage = snapshot.usage;
  const rows = [];
  if (usage.context) {
    rows.push(meter(t("usage.context"), usage.context.percent,
      t("usage.of", { used: tokens(usage.context.used), total: tokens(usage.context.size) })));
  }
  for (const limit of usage.plan) {
    rows.push(meter(t("usage.limit", { label: planLabel(limit.label) }), limit.used,
      limitDetail(limit.resets, usage.plan_as_of, now())));
  }
  if (usage.cost != null) {
    rows.push(el("div", { className: "row" }, el("span", { className: "label" }, t("usage.conversation")),
      el("span", { className: "value" }, `$${usage.cost.toFixed(2)}`)));
  }
  if (!rows.length) rows.push(noteRow(t("usage.nothing", { bot: botName() })));
  return rows;
}

/* A plan limit's name, as the router words it ("5-hour", "Weekly"), in the page's language when it knows it. */
function planLabel(label) {
  return has(`plan.${label}`) ? t(`plan.${label}`) : label;
}

/* --- the machine, for the owner only: the VM's latest sample, its alerts and the last day --- */

function machineSections() {
  const machine = snapshot.machine;
  if (machine) section("machine", t("sec.machine"), machineRows(machine), machineNote(machine.sample));
  else document.getElementById("machine")?.remove();
  if (machine?.sample) section("memory", t("sec.memory"), memoryRows(machine.sample.top), t("memory.note"));
  else document.getElementById("memory")?.remove();
  if (machine?.sample?.hosted?.length) section("hosted", t("sec.hosted"), machine.sample.hosted.map(hostedRow), t("hosted.note"));
  else document.getElementById("hosted")?.remove();
}

function machineRows({ sample, day, limits }) {
  if (!sample) return [noteRow(t("machine.noSamples"))];
  const { cpu, memory, swap, disks } = sample;
  const fullest = disks.reduce((most, disk) => (disk.percent > most.percent ? disk : most), disks[0]);
  const charted = (share) => ({ day, values: day[share], limit: limits[share] });
  return [
    ...sample.alerts.map(alertRow),
    cpu.percent == null ? noteRow(t("machine.cpuNext"))
      : chartedMeter(t("machine.cpu"), cpu.percent, t("machine.load", { load: cpu.load[0].toFixed(2), cores: cpu.cores }),
        charted("cpu")),
    chartedMeter(t("machine.memory"), memory.percent,
      t("usage.of", { used: size(memory.total_mb - memory.available_mb), total: size(memory.total_mb) }), charted("ram")),
    swap.total_mb ? meter(t("machine.swap"), swap.percent, t("usage.of", { used: size(swap.used_mb), total: size(swap.total_mb) }))
      : null,
    ...disks.map((disk) => chartedMeter(t("machine.disk", { mount: disk.mount }), disk.percent,
      t("machine.freeOf", { free: size(disk.free_mb), total: size(disk.total_mb) }), disk === fullest ? charted("disk") : null)),
    runningRow(t("machine.router"), sample.router),
    sample.telegram == null ? null : heardRow(sample.telegram),
    ...sample.sessions.map((session) => runningRow(t("machine.assistant", { name: session.display }), session.running,
      session.asleep)),
    el("div", { className: "row" }, el("span", { className: "label" }, t("machine.upFor")),
      el("span", { className: "value" }, duration(sample.uptime))),
  ].filter(Boolean);
}

function alertRow(alert) {
  return el("div", { className: "row" }, el("span", { className: `dot ${alert.level === "critical" ? "failed" : "warn"}` }),
    el("span", { className: "label" }, alert.text,
      el("span", { className: "sub" }, t("machine.since", { when: moment(alert.since, snapshot.person.timezone) }))));
}

// Only in samples of a router that polls Telegram itself, with no front desk.
function heardRow(heard) {
  return el("div", { className: "row" }, el("span", { className: `dot ${heard ? "ok" : "failed"}` }),
    el("span", { className: "label" }, t("machine.telegram")),
    el("span", { className: "value" }, t(heard ? "machine.heard" : "machine.notHeard")));
}

// asleep: an assistant put to sleep while idle, which wakes with its person's next message.
function runningRow(label, running, asleep) {
  return el("div", { className: "row" }, el("span", { className: `dot ${running ? "ok" : asleep ? "" : "failed"}` }),
    el("span", { className: "label" }, label),
    el("span", { className: "value" }, t(running ? "machine.running" : asleep ? "machine.asleep" : "machine.notRunning")));
}

/* A share's bar, and under it its last day when the VM charts it: {day, values, limit}. */
function chartedMeter(label, percent, detail, chart) {
  const row = meter(label, percent, detail);
  if (chart) row.append(...sparkline(chart));
  return row;
}

/* The day of a share as a line, with a dashed line where it counts as high, and under it its highest;
 * a finger on it reads the share at that time instead. */
function sparkline({ day, values, limit }) {
  const highest = peak(values);
  const summary = highest == null ? t("spark.summary") : t("spark.summaryHighest", { n: highest });
  const caption = el("span", { className: "sub spark-caption" }, summary);
  const limitAt = heightOf(limit, SPARK_HEIGHT);
  const chart = svgEl("svg", { class: "spark", viewBox: `0 0 ${SPARK_WIDTH} ${SPARK_HEIGHT}`, preserveAspectRatio: "none",
    role: "img", "aria-label": summary },
  svgEl("line", { class: "limit", x1: 0, x2: SPARK_WIDTH, y1: limitAt, y2: limitAt }),
  svgEl("path", { d: sparklinePath(values, SPARK_WIDTH, SPARK_HEIGHT) }));
  const readAt = (event) => {
    const box = chart.getBoundingClientRect();
    const index = stepAt((event.clientX - box.left) / box.width, values.length);
    const value = values[index];
    caption.textContent = `${moment(stepEnd(day, index, values.length), snapshot.person.timezone)} · `
      + (value == null ? t("spark.noSample") : t("spark.highest", { n: value }));
  };
  chart.addEventListener("pointerdown", readAt);
  chart.addEventListener("pointermove", readAt);
  chart.addEventListener("pointerleave", () => (caption.textContent = summary));
  return [chart, caption];
}

function machineNote(sample) {
  if (!sample) return "";
  const age = now() - sample.time;
  if (age > SAMPLE_STALE) return t("machine.stale", { age: duration(age) });
  return t("machine.sampled", { ago: ago(sample.time) });
}

function memoryRows(top) {
  return top.map(({ name, mb, count }) => el("div", { className: "row" },
    el("span", { className: "label" }, name, count > 1 ? el("span", { className: "sub" }, t("memory.processes", { n: count })) : null),
    el("span", { className: "value" }, size(mb))));
}

/* An app hosted in Podman: green while all its containers run, amber while some do. */
function hostedRow({ name, containers, up, mb }) {
  const state = up === containers ? t("hosted.running", { n: containers })
    : up ? t("hosted.some", { up, n: containers }) : t("hosted.stopped", { n: containers });
  return el("div", { className: "row" }, el("span", { className: `dot ${up === containers ? "ok" : up ? "warn" : "failed"}` }),
    el("span", { className: "label" }, name, el("span", { className: "sub" }, state)),
    up ? el("span", { className: "value" }, size(mb)) : null);
}

function meter(label, percent, detail) {
  const level = percent >= 90 ? "bad" : percent >= 70 ? "warn" : "";
  return el("div", { className: "row stack meter" },
    el("div", { className: "line" }, el("span", {}, label),
      el("span", { className: "value" }, `${Math.round(percent ?? 0)}%${detail ? ` · ${detail}` : ""}`)),
    el("div", { className: `bar ${level}` }, el("span", { style: `width: ${Math.min(100, Math.max(0, percent ?? 0))}%` })));
}

function jobRows() {
  if (!snapshot.jobs.length) return [noteRow(t("jobs.none", { bot: botName() }))];
  return snapshot.jobs.map((job) => {
    const paused = expected(job.paused, pausePick(job));
    const when = paused ? t("jobs.paused")
      : job.next ? t("jobs.next", { when: moment(job.next, snapshot.person.timezone) }) : t("jobs.noNext");
    const key = `job:${job.id}`;
    return el("div", { className: "row" },
      el("details", { className: "job", open: opened.has(key), ontoggle: (event) => remember(key, event.target.open) },
        el("summary", {}, el("span", {}, job.title), el("span", { className: "sub" }, when)),
        job.detail ? el("p", { className: "detail" }, job.detail) : null,
        el("button", { className: "link destructive", onclick: () => deleteJob(job) }, t("jobs.delete"))),
      toggle(!paused, (on) => tap("job", { command: on ? "resume" : "pause", id: job.id })));
  });
}

function jobsNote() {
  return snapshot.jobs.length ? t("jobs.note") : "";
}

function deleteJob(job) {
  tg.showConfirm(t("jobs.confirmDelete", { title: job.title, bot: capitalized(botName()) }), (ok) => {
    if (ok) tap("job", { command: "delete", id: job.id });
  });
}

/* --- activity: what the jobs did, newest first, each run under its job's name --- */

function activityRows() {
  const { runs, today, week } = snapshot.activity;
  if (!runs.length) return [noteRow(t("activity.none"))];
  const shown = olderRunsShown ? runs : runs.slice(0, RUNS_FIRST);
  const older = runs.length - shown.length;
  return [
    el("div", { className: "row" }, tally(t("activity.today"), today), tally(t("activity.week"), week)),
    ...shown.map(runRow),
    older ? el("button", { className: "row more", onclick: showOlderRuns }, t("activity.older", { n: older })) : null,
  ].filter(Boolean);
}

function tally(label, counts) {
  return el("span", { className: "label" }, label, el("span", { className: "sub" }, tallyText(counts)));
}

/* A run's job, when, how it went and what it cost; the start of its answer, all of it once opened. */
function runRow(run) {
  const key = `run:${run.started}:${run.title}`;
  const title = el("span", {}, run.title);
  const facts = el("span", { className: "sub" }, runFacts(run, snapshot.person.timezone));
  const body = run.preview
    ? el("details", { className: "job", open: opened.has(key), ontoggle: (event) => remember(key, event.target.open) },
      el("summary", {}, title, facts, el("span", { className: "preview" }, run.preview)))
    : el("span", { className: "label" }, title, facts);
  return el("div", { className: "row run" }, el("span", { className: `dot ${outcomeOf(run).dot}` }), body);
}

function showOlderRuns() {
  olderRunsShown = true;
  render();
}

function activityNote() {
  return snapshot.activity.runs.length ? t("activity.note") : "";
}

function serverRows() {
  const { servers, checking } = snapshot.mcp;
  if (!servers.length) return [noteRow(t(checking ? "mcp.checkingServers" : "mcp.noneChecked"))];
  return servers.map((server) => el("button", { className: "row", onclick: () => serverMenu(server) },
    el("span", { className: `dot ${server.health}` }),
    el("span", { className: "label" }, shortName(server.name)),
    el("span", { className: "value" }, server.state),
    el("span", { className: "chevron" }, "›")));
}

function serversNote() {
  const { checked, checking } = snapshot.mcp;
  if (checking) return t("mcp.checking");
  return checked ? t("mcp.checked", { ago: ago(checked) }) : "";
}

function serverMenu(server) {
  const buttons = server.health === "off"
    ? [{ id: "enable", type: "default", text: t("mcp.turnOn") }]
    : [server.health === "auth" ? { id: "login", type: "default", text: t("mcp.signIn") }
      : { id: "reconnect", type: "default", text: t("mcp.reconnect") },
    { id: "disable", type: "destructive", text: t("mcp.turnOff") }];
  const from = server.own ? "" : ` ${t("mcp.fromPlugin")}`;
  tg.showPopup({ title: shortName(server.name), message: `${server.state}.${from}`, buttons: [...buttons, { type: "cancel" }] },
    (id) => {
      if (["enable", "disable", "login", "reconnect"].includes(id)) tap("mcp", { command: id, server: server.name });
    });
}

function shortName(name) {
  return name.replace(/^plugin:[^:]+:/, "");
}

/* --- plugins and skills: one list at a time, each switch the bot's own /plugin or /skills command --- */

function extensionRows() {
  const tabs = el("div", { className: "row tabs" }, segmented(["plugins", "skills"], extensionsTab, chooseTab, tabLabel));
  const items = snapshot[extensionsTab] ?? [];
  if (!items.length) {
    return [tabs, noteRow(extensionsTab === "plugins" ? t("ext.noPlugins") : t("ext.noSkills", { bot: botName() }))];
  }
  return [tabs, ...items.map(extensionsTab === "plugins" ? pluginRow : skillRow)];
}

function chooseTab(tab) {
  extensionsTab = tab;
  tg.HapticFeedback?.selectionChanged();
  render();
}

function tabLabel(tab) {
  return t("ext.tab", { name: t(tab === "plugins" ? "ext.plugins" : "ext.skills"), n: (snapshot[tab] ?? []).length });
}

function pluginRow(plugin) {
  const key = `plugin:${plugin.id}`;
  return extensionRow({
    key, name: plugin.name, chips: pluginTags(plugin), details: [plugin.description, brings(plugin)],
    on: shownTurn(key, plugin.on),
    change: (on) => turn(key, on, "plugin", { command: on ? "enable" : "disable", plugin: plugin.id }),
  });
}

function skillRow(skill) {
  const key = `skill:${skill.name}`;
  return extensionRow({
    key, name: skill.name, chips: skill.shared ? [t("tag.shared")] : [], details: [skill.description],
    on: shownTurn(key, skill.on),
    change: (on) => turn(key, on, "skill", { command: on ? "on" : "off", skill: skill.name }),
  });
}

/* A name with its tags, opened with a tap when there's more to say, and its switch. */
function extensionRow({ key, name, chips, details, on, change }) {
  const title = el("span", {}, name, ...chips.map((chip) => el("span", { className: "chip" }, chip)));
  const lines = details.filter(Boolean);
  const body = lines.length
    ? el("details", { className: "job", open: opened.has(key), ontoggle: (event) => remember(key, event.target.open) },
      el("summary", {}, title), ...lines.map((line) => el("p", { className: "detail" }, line)))
    : el("span", { className: "label" }, title);
  return el("div", { className: "row" }, body, toggle(on, change));
}

function remember(key, open) {
  if (open) opened.add(key);
  else opened.delete(key);
}

function pluginTags(plugin) {
  return [plugin.servers.length && "tools", plugin.skills.length && "skills", plugin.code.length && "code",
    plugin.shared && "shared"].filter(Boolean).map((tag) => t(`tag.${tag}`));
}

/* "From acme-plugins · MCP server weather": where it comes from and what it brings. */
function brings(plugin) {
  const parts = [t("ext.from", { marketplace: plugin.marketplace })];
  if (plugin.servers.length) parts.push(named(plugin.servers, "ext.servers"));
  if (plugin.skills.length) {
    parts.push(plugin.skills.length > 3 ? t("ext.skillCount", { n: plugin.skills.length }) : named(plugin.skills, "ext.skillsNamed"));
  }
  if (plugin.code.length) parts.push(t("ext.code", { names: plugin.code.join(", ") }));
  if (plugin.shared) parts.push(t("ext.sharedAll"));
  return parts.join(" · ");
}

function named(names, key) {
  return t(key, { n: names.length, names: names.join(", ") });
}

function turn(key, on, action, args) {
  turning[key] = { on, since: Date.now() };
  tap(action, args);
}

/* A plugin or skill switch shows as asked for until the snapshot has it: the command takes a few seconds. */
function shownTurn(key, actual) {
  const asked = turning[key];
  if (asked && (asked.on === actual || Date.now() - asked.since > TURN_WITHIN)) delete turning[key];
  return turning[key]?.on ?? actual;
}

function extensionsNote() {
  if (Object.keys(turning).length) return t("ext.confirming", { bot: capitalized(botName()) });
  return t(extensionsTab === "plugins" ? "ext.pluginsNote" : "ext.skillsNote");
}

function profileRows() {
  const person = snapshot.person;
  const zone = expected(person.timezone, settingPick("timezone"));
  return [
    el("label", { className: "row" }, el("span", { className: "label" }, t("profile.name")),
      el("input", { className: "field", value: expected(person.display, settingPick("display")), maxLength: DISPLAY_MAX, enterKeyHint: "done",
        onchange: (event) => setting("display", event.target.value) })),
    el("div", { className: "row stack" }, el("span", {}, t("profile.language")),
      segmented(LANGUAGES, lang(), chooseLanguageTap, (code) => t(`lang.${code}`))),
    pickerRow(t("profile.timezone"), zoneLabel(zone), timezones(zone)),
  ];
}

/* Kept on this device too, so the page opens in it before the snapshot comes. */
function chooseLanguageTap(code) {
  if (code === lang()) return;
  tg.HapticFeedback?.selectionChanged();
  keepChoice(LANGUAGE_KEY, code);
  setting("language", code);
}

function storedLanguage() {
  return known(storedChoice(LANGUAGE_KEY));
}

function profileNote() {
  return t(addonOn("quiet-hours") ? "profile.usedQuiet" : "profile.used", { bot: botName() });
}

function quietHours() {
  return expected(snapshot.person.quiet_hours, settingPick("quiet_hours"));
}

function quietRows() {
  const hours = quietHours();
  const rows = [el("div", { className: "row" }, el("span", { className: "label" }, t("sec.quiet")),
    toggle(Boolean(hours), (on) => setting("quiet_hours", on ? DEFAULT_QUIET_HOURS : "")))];
  if (hours) {
    const [start, end] = hours.split("-");
    rows.push(pickerRow(t("quiet.starts"), start, timeSelect(start, (time) => setting("quiet_hours", `${time}-${end}`))),
      pickerRow(t("quiet.ends"), end, timeSelect(end, (time) => setting("quiet_hours", `${start}-${time}`))));
  }
  return rows;
}

/* Whether they're in their quiet hours right now, as quiet_hours.py decides it: the hours may pass midnight. */
function quietNote() {
  const hours = quietHours();
  if (!hours) return t("quiet.offNote");
  const [start, end] = hours.split("-");
  const time = new Date().toLocaleTimeString("en-GB", { timeZone: snapshot.person.timezone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const quiet = start <= end ? start <= time && time < end : time >= start || time < end;
  return quiet ? t("quiet.now", { end }) : t("quiet.window", { start, end });
}

function tidyRows() {
  return [el("div", { className: "row" }, el("span", { className: "label" }, t("tidy.delete")),
    toggle(Boolean(expected(snapshot.person.chat_tidy, settingPick("chat_tidy"))), (on) => setting("chat_tidy", on)))];
}

function tidyNote() {
  return t("tidy.note", { bot: botName() });
}

function setting(field, value) {
  tap("setting", { field, value });
}

/* A row whose value opens the system's picker: the select covers the row, unseen. */
function pickerRow(label, shown, select) {
  select.classList.add("cover");
  return el("label", { className: "row picker" }, el("span", { className: "label" }, label),
    el("span", { className: "value" }, shown), el("span", { className: "chevron" }, "›"), select);
}

function timezones(current) {
  const names = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
  const all = [...new Set([current, "UTC", ...names])].sort();
  return el("select", { onchange: (event) => picked(event, (zone) => setting("timezone", zone)) },
    ...all.map((zone) => el("option", { value: zone, selected: zone === current }, zone.replaceAll("_", " "))));
}

/* "Berlin · GMT+2" for Europe/Berlin. */
function zoneLabel(zone) {
  const city = zone.split("/").pop().replaceAll("_", " ");
  if (zone === "UTC") return zone;
  try {
    const parts = new Intl.DateTimeFormat(locale(), { timeZone: zone, timeZoneName: "shortOffset" }).formatToParts(new Date());
    const offset = parts.find((part) => part.type === "timeZoneName")?.value;
    return offset ? `${city} · ${offset}` : city;
  } catch {
    return city;
  }
}

function timeSelect(current, change) {
  const times = [...new Set([...HALF_HOURS, current])].sort();
  return el("select", { onchange: (event) => picked(event, change) },
    ...times.map((time) => el("option", { value: time, selected: time === current }, time)));
}

/* A picker's choice: it gives up the focus first, so its section shows what was picked. */
function picked(event, change) {
  event.target.blur();
  change(event.target.value);
}

/* --- small parts --- */

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key in node) node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.filter((child) => child != null && child !== false));
  return node;
}

function svgEl(tag, attributes, ...children) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}

function segmented(options, chosen, choose, name) {
  return el("div", { className: "segmented" }, ...options.map((option) =>
    el("button", { className: option === chosen ? "on" : "", onclick: () => choose(option) }, name(option))));
}

function toggle(on, change) {
  return el("input", { type: "checkbox", className: "switch", checked: on, onchange: (event) => {
    tg.HapticFeedback?.selectionChanged();
    change(event.target.checked);
  } });
}

function noteRow(text) {
  return el("div", { className: "row" }, el("span", { className: "note" }, text));
}

function showStatus(text) {
  const status = document.getElementById("status");
  status.textContent = text;
  status.hidden = !text;
}

/* What Telegram passed the page: shown when it isn't signed, so a screenshot says which client and how. */
function launchDetails() {
  if (!tg) return t("launch.noScript");
  const addressSigned = /tgWebAppData=/.test(location.hash + location.search);
  return t(addressSigned ? "launch.signed" : "launch.unsigned", { platform: tg.platform, version: tg.version });
}

function showNotice(text) {
  const notice = document.getElementById("notice");
  notice.textContent = text;
  notice.hidden = false;
}

function toast(text, ok) {
  const node = document.getElementById("toast");
  node.textContent = text;
  node.className = ok ? "toast" : "toast bad";
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (node.hidden = true), TOAST_FOR);
}

function offerHomeScreen() {
  if (!tg.isVersionAtLeast("8.0")) return;
  const button = document.getElementById("home-screen");
  button.onclick = () => tg.addToHomeScreen();
  tg.onEvent("homeScreenAdded", () => (button.hidden = true));
  tg.checkHomeScreenStatus((status) => (button.hidden = status !== "missed"));
}

function now() {
  return Date.now() / 1000;
}

function tokens(n) {
  if (n >= 1e6) return `${(n / 1e6).toFixed(1).replace(/\.0$/, "")}M`;
  return n >= 1000 ? `${Math.round(n / 1000)}k` : String(n);
}

function ago(when) {
  const seconds = now() - when;
  return seconds < 60 ? t("ago.now") : t("ago.time", { time: duration(seconds) });
}
