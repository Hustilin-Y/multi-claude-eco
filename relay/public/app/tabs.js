/* The Mini App's one tab bar: Chat while the chat add-in's screen is on, Settings (the control panel),
 * the tabs other add-ins bring, then the pages a person's users.json entry adds (panel_tabs), each in a
 * frame. A page learns who opened it from data the relay signs for that page alone, never the panel's. */
export const SETTINGS = "settings";
export const CHAT = "chat";
const GROUPS = ["chat", "settings", "addons", "pages"];
const UNREACHABLE = "unreachable";
const REFUSED = "refused";

/* Whether the Chat button opened the Mini App: it adds ?tab=chat to the address. */
export function openedOnChat(search) {
  return new URLSearchParams(search).get("tab") === CHAT;
}

/* The tab to show: the one asked for while the bar has it, else Settings. */
export function shownTab(tabs, wanted) {
  return tabs.some((tab) => tab.id === wanted) ? wanted : SETTINGS;
}

/* What this device keeps of a choice: a page, else Settings, since the chat and add-ins' tabs come only later. */
export function keptTab(id, pages) {
  return pages.some((page) => page.url === id) ? id : SETTINGS;
}

/* The bar's state: each group's tabs ({id, title}) in the bar's order, and the tab asked for.
 * draw(tabs, shown) runs when either changes; each listener hears every new tab shown. */
export function tabBar(draw, wanted = SETTINGS) {
  const groups = Object.fromEntries(GROUPS.map((group) => [group, []]));
  const listeners = [];
  let shown = null;
  let drawn = "";
  function update() {
    const tabs = GROUPS.flatMap((group) => groups[group]);
    const next = shownTab(tabs, wanted);
    const look = JSON.stringify([tabs, next]);
    if (look !== drawn) {
      drawn = look;
      draw(tabs, next);
    }
    if (next === shown) return;
    shown = next;
    for (const listener of listeners) listener(next);
  }
  return {
    set(parts) {
      Object.assign(groups, parts);
      update();
    },
    choose(id) {
      wanted = id;
      update();
    },
    shown: () => shown,
    onShow(listener) {
      listeners.push(listener);
    },
  };
}

/* The relay's sign-in for one page (POST /app/page-token): {data}, else {error: "refused"} or {error: "unreachable"}. */
export async function pageToken(url, initData, fetchFn = fetch) {
  let response;
  try {
    response = await fetchFn("/app/page-token", {
      method: "POST",
      headers: { authorization: `tma ${initData}`, "content-type": "application/json" },
      body: JSON.stringify({ url }),
    });
  } catch {
    return { error: UNREACHABLE };
  }
  const answer = response.ok ? await response.json().catch(() => ({})) : {};
  return typeof answer.data === "string" && answer.data ? { data: answer.data } : { error: REFUSED };
}

/* The page's address with that sign-in added as tgWebAppData, the name Telegram gives it in a Mini App's own. */
export function pageAddress(url, data) {
  const address = new URL(url);
  address.searchParams.set("tgWebAppData", data);
  return address.href;
}
