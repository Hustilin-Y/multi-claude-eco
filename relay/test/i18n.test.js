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

test("the panel's page holds no sentence of its own: its words are all in the table", async () => {
  const { readFile } = await import("node:fs/promises");
  const page = await readFile(new URL("../public/app/app.js", import.meta.url), "utf8");
  const code = page.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
  // A literal that starts like an English sentence or phrase: "Delete this job…", `Now ${…}`.
  const english = [...code.matchAll(/(["'`])([A-Z][a-z]+[ ,][^"'`\n]*)\1/g)].map((m) => m[2])
    .filter((text) => !/^(Telegram|Mini|SVG)\b/.test(text));
  assert.deepEqual(english, []);
  const html = (await readFile(new URL("../public/app/index.html", import.meta.url), "utf8")).replace(/<!--[\s\S]*?-->/g, "");
  // The panel and the tab bar; the chat add-in's own screen keeps its words in chatfeed.js.
  const panel = [html.match(/<nav id="tabs"[\s\S]*?<\/nav>/)?.[0], html.match(/<main[\s\S]*?<\/main>/)[0]].join("\n");
  assert.ok(!/>[A-Z][a-z]+ [a-z]/.test(panel), "the panel in index.html has a sentence of its own");
});
