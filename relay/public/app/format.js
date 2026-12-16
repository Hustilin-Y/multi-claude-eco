/*
 * How the control panel puts times, money, sizes and the job runs of its Activity into words, in
 * the page's language (i18n.js). app.js draws the page with them; they're kept apart from it so the
 * relay's tests check them (test/format.test.js).
 */
import { locale, t } from "./i18n.js";

const DAY = 864e5;  // ms
const MB_PER_GB = 1024;

/* The colour of each outcome's dot (app.css); its word is "outcome.<outcome>" in i18n.js. */
const DOTS = { sent: "ok", nothing: "", failed: "failed", skipped: "warn" };

export function outcomeOf(run) {
  return Object.hasOwn(DOTS, run.outcome) ? { label: t(`outcome.${run.outcome}`), dot: DOTS[run.outcome] } : { label: run.outcome, dot: "" };
}

/* "today 08:00 · Sent · $0.12 · 4 min": when a run started, how it went, what it cost and how long it took. */
export function runFacts(run, timeZone, now = Date.now()) {
  const took = run.finished - run.started;
  return [moment(run.started, timeZone, now), outcomeOf(run).label, run.cost != null ? money(run.cost) : null,
    took >= 60 ? duration(took) : null].filter(Boolean).join(" · ");
}

/* "3 runs · 1 failed · $0.42": how many runs ran in a while, how many failed and what they cost. */
export function tallyText({ runs, failed, cost }) {
  if (!runs) return t("tally.none");
  return [t("runs", { n: runs }), failed ? t("tally.failed", { n: failed }) : null, cost > 0 ? money(cost) : null]
    .filter(Boolean).join(" · ");
}

export function money(usd) {
  return usd > 0 && usd < 0.01 ? "<$0.01" : `$${usd.toFixed(2)}`;
}

/* 513 MB, 4.1 GB, 8 GB, 96 GB, as the VM words them in its alerts (lib/multiclaude/health/words.py). */
export function size(mb) {
  if (mb < 1000) return t("size.mb", { n: Math.round(mb) });
  const gb = mb / MB_PER_GB;
  const shown = gb < 100 ? new Intl.NumberFormat(locale(), { maximumFractionDigits: 1, useGrouping: false }).format(gb)
    : String(Math.round(gb));
  return t("size.gb", { n: shown });
}

export function duration(seconds) {
  const minutes = Math.max(0, Math.round(seconds / 60));
  if (minutes < 60) return t("dur.min", { m: minutes });
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return t("dur.h", { h: hours, m: minutes % 60 });
  return t("dur.d", { d: Math.floor(hours / 24), h: hours % 24 });
}

/* What a plan limit's meter says (Unix seconds): when it resets, or how old it is while the limits are stale. */
export function limitDetail(resets, staleAsOf, now) {
  if (staleAsOf) return t("usage.asOf", { time: duration(now - staleAsOf) });
  return resets > now ? t("usage.resetsIn", { time: duration(resets - now) }) : "";
}

/* A moment (Unix seconds) in timeZone: "today 21:00", "yesterday 08:00", "tomorrow 09:00", "Sun 18 Oct, 10:00". */
export function moment(when, timeZone, now = Date.now()) {
  const date = new Date(when * 1000);
  const day = (d) => d.toLocaleDateString("en-CA", { timeZone });
  const time = date.toLocaleTimeString("en-GB", { timeZone, hour: "2-digit", minute: "2-digit" });
  const nearby = { [day(new Date(now))]: "today", [day(new Date(now - DAY))]: "yesterday", [day(new Date(now + DAY))]: "tomorrow" };
  const named = nearby[day(date)];
  if (named) return `${t(`day.${named}`)} ${time}`;
  return `${date.toLocaleDateString(locale(), { timeZone, weekday: "short", day: "numeric", month: "short" })}, ${time}`;
}
