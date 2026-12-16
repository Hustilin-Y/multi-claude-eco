// The control panel's tabs: Settings and the pages a person's entry adds (public/app/tabs.js).
import assert from "node:assert/strict";
import { test } from "node:test";

import { pageAddress, SETTINGS, shownTab } from "../public/app/tabs.js";

test("a page opens with Telegram's init data in its address, next to what the address already asks", () => {
  assert.equal(pageAddress("https://home.example/?from=panel", "user=%7B%7D&hash=ab"),
    "https://home.example/?from=panel&tgWebAppData=user%3D%257B%257D%26hash%3Dab");
});

test("the panel opens on the tab chosen last while it's still there, else on Settings", () => {
  const tabs = [{ title: "Home", url: "https://home.example/" }];
  assert.equal(shownTab(tabs, "https://home.example/"), "https://home.example/");
  assert.equal(shownTab(tabs, "https://gone.example/"), SETTINGS);
  assert.equal(shownTab([], null), SETTINGS);
});
