/* The control panel's tabs: Settings, then the pages a person's users.json entry adds (panel_tabs),
 * each shown in a frame. A page learns who opened it from Telegram's signed init data, which it checks
 * against the bot's Mini App key as the relay does. */
export const SETTINGS = "settings";

/* The page's address with the init data added as tgWebAppData, the name Telegram gives it in a Mini App's own. */
export function pageAddress(url, initData) {
  const address = new URL(url);
  address.searchParams.set("tgWebAppData", initData);
  return address.href;
}

/* The tab to show: the one chosen last on this device while the panel still has it, else Settings. */
export function shownTab(tabs, chosen) {
  return tabs.some((tab) => tab.url === chosen) ? chosen : SETTINGS;
}
