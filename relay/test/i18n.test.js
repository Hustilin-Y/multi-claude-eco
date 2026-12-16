/* The control panel's languages (public/app/i18n.js): every string in each of them, with the same
 * placeholders, plural forms as each language counts, and the language a page starts in. */
import assert from "node:assert/strict";
import { test } from "node:test";

import { LANGUAGES, STRINGS, fromTelegram, lang, locale, onLang, setLang, t } from "../public/app/i18n.js";

const placeholders = (text) => [...String(text).matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
const forms = (value) => (typeof value === "object" ? Object.values(value) : [value]);

test("every string is in every language, with the same placeholders", () => {
  for (const code of LANGUAGES) {
    assert.deepEqual(Object.keys(STRINGS[code]).sort(), Object.keys(STRINGS.en).sort(), code);
    for (const [key, english] of Object.entries(STRINGS.en)) {
      const wanted = placeholders(forms(english)[0]);
      for (const form of forms(STRINGS[code][key])) assert.deepEqual(placeholders(form), wanted, `${code} ${key}`);
    }
  }
});

test("a plural string has every form its language counts with", () => {
  for (const code of LANGUAGES) {
    const needed = new Intl.PluralRules(locale(code)).resolvedOptions().pluralCategories;
    for (const [key, value] of Object.entries(STRINGS[code])) {
      if (typeof value !== "object") continue;
      for (const category of needed) assert.ok(category in value, `${code} ${key} lacks ${category}`);
    }
  }
});

test("a count picks its form in each language", () => {
  setLang("en");
  assert.equal(t("runs", { n: 1 }), "1 run");
  assert.equal(t("runs", { n: 5 }), "5 runs");
  setLang("ru");
  assert.deepEqual([1, 3, 5, 21].map((n) => t("runs", { n })), ["1 запуск", "3 запуска", "5 запусков", "21 запуск"]);
  setLang("uk");
  assert.deepEqual([1, 3, 5].map((n) => t("runs", { n })), ["1 запуск", "3 запуски", "5 запусків"]);
  setLang("en");
});

test("a page starts in the language Telegram says, Russian and Ukrainian or else English", () => {
  assert.equal(fromTelegram("ru"), "ru");
  assert.equal(fromTelegram("uk"), "uk");
  assert.equal(fromTelegram("ru-RU"), "ru");
  assert.equal(fromTelegram("de"), "en");
  assert.equal(fromTelegram(undefined), "en");
});

test("a language it doesn't have changes nothing, and a change is heard once", () => {
  setLang("en");
  const heard = [];
  const stop = onLang((code) => heard.push(code));
  setLang("de");
  setLang("uk");
  setLang("uk");
  stop();
  setLang("en");
  assert.deepEqual(heard, ["uk"]);
  assert.equal(lang(), "en");
});

test("a string missing in the table reads as its key, never as nothing", () => {
  assert.equal(t("no.such.key"), "no.such.key");
});

const NAMES = /^(Telegram|Mini|SVG|Claude|Opus|Sonnet|Haiku|Fable|Saved\.)$/;  // names, and the router's own "Saved."
const SMALL_WORDS = /\b(a|an|the|of|in|on|to|is|it|it's|its|and|or|by|for|from|with|only|when|they|this|that|no|not|yet|ago|as)\b/i;

/* The string literals of a script, comments left out, with what a template fills in blanked. */
function literals(code) {
  const bare = code.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "").replace(/\s\/\/ .*$/gm, "")
    .replace(/new Error\((["'`])[^\n]*?\1\)/g, "");  // an error's text is for developers, never shown
  return [...bare.matchAll(/"((?:[^"\\\n]|\\.)*)"|'((?:[^'\\\n]|\\.)*)'|`((?:[^`\\]|\\.)*)`/g)]
    .map((m) => (m[1] ?? m[2] ?? m[3]).replace(/\$\{[^}]*\}/g, " ").trim());
}

/* Reads as English: a capitalised word ("Settings"), or words with a small one among them or ending a sentence. */
export function english(text) {
  if (NAMES.test(text)) return false;
  const phrase = /[a-z]{2,}[ ,]+[a-z]/i.test(text);
  return /^[A-Z][a-z]+\b/.test(text) || phrase && (SMALL_WORDS.test(text) || /[.…!?]$/.test(text));
}

test("the English detector catches words, phrases and sentences, and lets code be", () => {
  for (const text of ["Settings", "Delete old messages", "not known yet", "When it's on, they go…", "⚠️ The last sample is old", "'s next reply."]) {
    assert.ok(english(text), text);
  }
  for (const text of ["row stack", "label muted", "input.field, textarea, select", "en-CA", "Opus", "2-digit", "ask:0"]) {
    assert.ok(!english(text), text);
  }
});

test("the panel's scripts hold no words of their own: they're all in the table", async () => {
  const { readFile } = await import("node:fs/promises");
  for (const name of ["app.js", "format.js", "tabs.js"]) {
    const code = await readFile(new URL(`../public/app/${name}`, import.meta.url), "utf8");
    assert.deepEqual(literals(code).filter(english), [], name);
  }
  const html = (await readFile(new URL("../public/app/index.html", import.meta.url), "utf8")).replace(/<!--[\s\S]*?-->/g, "");
  // The panel and the tab bar; the chat add-in's own screen keeps its words in chatfeed.js.
  const panel = [html.match(/<nav id="tabs"[\s\S]*?<\/nav>/)?.[0], html.match(/<main[\s\S]*?<\/main>/)[0]].join("\n");
  assert.ok(!/>[A-Z][a-z]+ [a-z]/.test(panel), "the panel in index.html has a sentence of its own");
});
