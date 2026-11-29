/*
 * The control panel's languages: English, Russian and Ukrainian. Every word the page shows is here,
 * by key, so app.js and format.js never hold a sentence of their own (test/i18n.test.js checks that
 * each language has every key with the same placeholders, and every plural form it counts with).
 * The page starts in the language Telegram says the person uses and switches to the one their
 * users.json entry names once the snapshot has it ("language", set from Profile). What the router
 * itself writes (its answers to taps, the machine's alerts, job titles) stays as it wrote it.
 *
 * t(key, vars) fills {name} from vars; a value that's an object holds plural forms, picked by vars.n
 * with Intl.PluralRules. Other scripts of the page can follow the language with lang() and onLang().
 */
export const LANGUAGES = ["en", "ru", "uk"];
const LOCALES = { en: "en-GB", ru: "ru-RU", uk: "uk-UA" };

let current = "en";
const listeners = new Set();
const rules = new Map();

export function lang() {
  return current;
}

/* The locale Intl formats dates and numbers in, for a language (the page's own by default). */
export function locale(code = current) {
  return LOCALES[code] || LOCALES.en;
}

/* Switch the page's language; one it doesn't have changes nothing. Each listener hears a real change once. */
export function setLang(code) {
  if (!LANGUAGES.includes(code) || code === current) return;
  current = code;
  if (typeof document !== "undefined") document.documentElement.lang = code;
  for (const listener of listeners) listener(code);
}

/* Call fn(code) whenever the language changes; gives back what stops it. */
export function onLang(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/* The language for Telegram's language_code: "ru" and "uk" as they are, anything else English. */
export function fromTelegram(code) {
  const base = String(code || "").toLowerCase().split(/[-_]/)[0];
  return LANGUAGES.includes(base) ? base : "en";
}

export function has(key) {
  return key in STRINGS.en;
}

export function t(key, vars = {}) {
  const value = STRINGS[current][key] ?? STRINGS.en[key];
  if (value == null) return key;
  let text = value;
  if (typeof value === "object") {
    if (!rules.has(current)) rules.set(current, new Intl.PluralRules(locale()));
    text = value[rules.get(current).select(Number(vars.n ?? 0))] ?? value.other;
  }
  return text.replace(/\{(\w+)\}/g, (whole, name) => (name in vars ? String(vars[name]) : whole));
}

export const STRINGS = {
  en: {
    "title": "Control panel",
    "lang.en": "EN", "lang.ru": "RU", "lang.uk": "UA",
    "status.loading": "Loading…",
    "status.updating": "Updating…",
    "home.add": "Add to home screen",
    "unsigned": "Telegram didn't say who opened this page, so it can't show your settings. Open it with the Panel button or /config in your chat with the bot.",
    "launch.noScript": "Telegram's script didn't load.",
    "launch.signed": "Telegram {platform}, Mini Apps {version}; the address has sign-in data.",
    "launch.unsigned": "Telegram {platform}, Mini Apps {version}; the address has no sign-in data.",
    "bot.nameless": "the bot",
    "relay.unanswered": "The VM hasn't answered yet, maybe it's offline. It's done once the VM is back.",
    "relay.badSignature": "Telegram's signature on this panel didn't check out, or it's over a day old. Close the panel and open it again.",
    "relay.unreachable": "Can't reach the relay. Check your connection.",
    "answer.saved": "Saved.",
    "list.and": " and ",

    "sec.claude": "Claude", "sec.usage": "Usage", "sec.machine": "Machine", "sec.memory": "Using the most memory",
    "sec.hosted": "Hosted", "sec.jobs": "Scheduled jobs", "sec.activity": "Activity", "sec.mcp": "MCP servers",
    "sec.extensions": "Plugins & skills", "sec.profile": "Profile", "sec.quiet": "Quiet hours",

    "claude.model": "Model",
    "claude.effort": "Effort",
    "claude.keep": "Keep after restarts",
    "claude.keepSub": "off: like /model opus · on: like /model opus default",
    "claude.restore": "Back to my model",
    "claude.restoreSub": "after a safety filter switches it",
    "claude.unknown": "not known yet",
    "claude.withEffort": "{model}, {effort} effort",
    "claude.withDefaultEffort": "{model}, default effort",
    "claude.default": "Default ({model})",
    "claude.recommended": "recommended",
    "claude.now": "Now {now}. After a restart: {after}.",
    "claude.asleep": "Asleep while idle: it wakes up with your next message.",
    "claude.switchTo": "{setting} to {target}",
    "claude.switching": "Switching {what} once {bot} finishes what it's doing.",
    "claude.switchFirst": "Set the switch first, then tap a model or effort.",
    "setting.model": "model", "setting.effort": "effort",

    "usage.context": "Context",
    "usage.of": "{used} of {total}",
    "usage.limit": "{label} limit",
    "usage.resetsIn": "resets in {time}",
    "usage.conversation": "This conversation",
    "usage.nothing": "Nothing yet: it shows after {bot}'s next reply.",
    "plan.5-hour": "5-hour", "plan.Weekly": "Weekly", "plan.Weekly Opus": "Weekly Opus", "plan.Weekly Sonnet": "Weekly Sonnet",

    "machine.noSamples": "No samples yet: cron takes one every 5 minutes, once assistant install has added its line.",
    "machine.cpuNext": "CPU: measured from the next sample on.",
    "machine.cpu": "CPU",
    "machine.load": "load {load} · {cores} cores",
    "machine.memory": "Memory",
    "machine.swap": "Swap",
    "machine.disk": "Disk {mount}",
    "machine.freeOf": "{free} free of {total}",
    "machine.router": "Router",
    "machine.assistant": "{name}'s assistant",
    "machine.upFor": "Up for",
    "machine.since": "since {when}",
    "machine.telegram": "Telegram",
    "machine.heard": "heard by the router",
    "machine.notHeard": "not heard by the router",
    "machine.running": "running",
    "machine.asleep": "asleep",
    "machine.notRunning": "not running",
    "machine.stale": "⚠️ The last sample is {age} old: the VM, its sampling or the router has stopped.",
    "machine.sampled": "Sampled {ago}. You hear on Telegram when something runs high or stops, and when it's fine again.",
    "spark.summary": "Last 24 hours",
    "spark.summaryHighest": "Last 24 hours, highest {n}%",
    "spark.highest": "highest {n}%",
    "spark.noSample": "no sample",
    "memory.processes": { one: "{n} process", other: "{n} processes" },
    "memory.note": "Each program's processes together, with the memory they share split among them.",
    "hosted.running": { one: "{n} container running", other: "{n} containers running" },
    "hosted.some": { one: "{up} of {n} container running", other: "{up} of {n} containers running" },
    "hosted.stopped": { one: "{n} container stopped", other: "{n} containers stopped" },
    "hosted.note": "Apps in Podman containers on this machine: each pod, with the memory its containers hold.",

    "jobs.none": "None yet. Ask {bot} for one, such as “every morning at 8, …”.",
    "jobs.paused": "Paused",
    "jobs.next": "Next: {when}",
    "jobs.noNext": "No next run",
    "jobs.delete": "Delete this job…",
    "jobs.note": "Tap a job for more. The switch pauses and resumes it.",
    "jobs.confirmDelete": "Delete “{title}”? {bot} removes it from the crontab and from your jobs list.",

    "activity.none": "Nothing yet: each run of your scheduled jobs shows here.",
    "activity.today": "Today",
    "activity.week": "Last 7 days",
    "activity.older": { one: "Show {n} older run", other: "Show {n} older runs" },
    "activity.note": "What your scheduled jobs did, newest first. Tap a run to read more of it.",
    "runs": { one: "{n} run", other: "{n} runs" },
    "tally.none": "No runs",
    "tally.failed": "{n} failed",
    "outcome.sent": "Sent",
    "outcome.nothing": "Nothing to tell",
    "outcome.failed": "Failed",
    "outcome.skipped": "Skipped, the run before was still going",

    "mcp.checkingServers": "Checking your servers…",
    "mcp.noneChecked": "None checked yet.",
    "mcp.checking": "Checking…",
    "mcp.checked": "Checked {ago}. Tap a server to reconnect, sign in or turn it off.",
    "mcp.turnOn": "Turn on",
    "mcp.signIn": "Sign in",
    "mcp.reconnect": "Reconnect",
    "mcp.turnOff": "Turn off",
    "mcp.fromPlugin": "It comes with a plugin.",

    "ext.plugins": "Plugins",
    "ext.skills": "Skills",
    "ext.tab": "{name} · {n}",
    "ext.noPlugins": "None yet. Add one in the chat with /plugin install.",
    "ext.noSkills": "None of your own yet. Ask {bot} to write one.",
    "tag.tools": "tools", "tag.skills": "skills", "tag.code": "code", "tag.shared": "shared",
    "ext.from": "From {marketplace}",
    "ext.servers": { one: "MCP server {names}", other: "MCP servers {names}" },
    "ext.skillsNamed": { one: "skill {names}", other: "skills {names}" },
    "ext.skillCount": { one: "{n} skill", other: "{n} skills" },
    "ext.code": "code checking ({names})",
    "ext.sharedAll": "shared with everyone",
    "ext.confirming": "{bot} confirms in the chat, then reloads its plugins and skills once it's idle.",
    "ext.pluginsNote": "Tap one for what it does. The switch works like /plugin enable and /plugin disable. Install and update in the chat with /plugin.",
    "ext.skillsNote": "Your own skills and the shared ones; a plugin's skills come with it. The switch works like /skills on and /skills off.",

    "profile.name": "Name",
    "profile.timezone": "Timezone",
    "profile.language": "Language",
    "profile.used": "Used for the times {bot} shows you.",
    "profile.usedQuiet": "Used for the times {bot} shows you and for your quiet hours.",

    "quiet.starts": "Starts",
    "quiet.ends": "Ends",
    "quiet.offNote": "When it's on, messages arrive without a sound in those hours.",
    "quiet.now": "🌙 Quiet now, until {end}. Messages arrive without a sound.",
    "quiet.window": "Messages arrive without a sound from {start} to {end}.",

    "ago.now": "just now",
    "ago.time": "{time} ago",
    "day.today": "today", "day.yesterday": "yesterday", "day.tomorrow": "tomorrow",
    "dur.min": "{m} min",
    "dur.h": "{h} h {m} min",
    "dur.d": "{d} d {h} h",
    "size.mb": "{n} MB",
    "size.gb": "{n} GB",
  },

  ru: {
    "title": "Панель управления",
    "lang.en": "EN", "lang.ru": "RU", "lang.uk": "UA",
    "status.loading": "Загрузка…",
    "status.updating": "Обновляю…",
    "home.add": "Добавить на главный экран",
    "unsigned": "Telegram не сообщил, кто открыл эту страницу, поэтому показать ваши настройки нельзя. Откройте её кнопкой Panel или командой /config в чате с ботом.",
    "launch.noScript": "Скрипт Telegram не загрузился.",
    "launch.signed": "Telegram {platform}, Mini Apps {version}. В адресе есть данные входа.",
    "launch.unsigned": "Telegram {platform}, Mini Apps {version}. В адресе нет данных входа.",
    "bot.nameless": "бот",
    "relay.unanswered": "Сервер ещё не ответил, возможно, он офлайн. Всё выполнится, когда он вернётся.",
    "relay.badSignature": "Подпись Telegram на этой панели не прошла проверку или старше суток. Закройте панель и откройте снова.",
    "relay.unreachable": "Нет связи с relay-сервером. Проверьте подключение.",
    "answer.saved": "Сохранено.",
    "list.and": " и ",

    "sec.claude": "Claude", "sec.usage": "Расход", "sec.machine": "Сервер", "sec.memory": "Больше всего памяти занимают",
    "sec.hosted": "Приложения", "sec.jobs": "Задания по расписанию", "sec.activity": "Активность", "sec.mcp": "MCP-серверы",
    "sec.extensions": "Плагины и навыки", "sec.profile": "Профиль", "sec.quiet": "Тихие часы",

    "claude.model": "Модель",
    "claude.effort": "Усилие",
    "claude.keep": "Сохранять после перезапуска",
    "claude.keepSub": "выкл.: как /model opus · вкл.: как /model opus default",
    "claude.restore": "Возвращать мою модель",
    "claude.restoreSub": "после переключения фильтром безопасности",
    "claude.unknown": "пока неизвестно",
    "claude.withEffort": "{model}, усилие {effort}",
    "claude.withDefaultEffort": "{model}, усилие по умолчанию",
    "claude.default": "по умолчанию ({model})",
    "claude.recommended": "рекомендуемая",
    "claude.now": "Сейчас {now}. После перезапуска: {after}.",
    "claude.asleep": "Спит, пока простаивает: проснётся с вашим следующим сообщением.",
    "claude.switchTo": "{setting} на {target}",
    "claude.switching": "Переключаю {what}, когда {bot} закончит текущую работу.",
    "claude.switchFirst": "Сначала выставьте переключатель, потом выберите модель или усилие.",
    "setting.model": "модель", "setting.effort": "усилие",

    "usage.context": "Контекст",
    "usage.of": "{used} из {total}",
    "usage.limit": "Лимит ({label})",
    "usage.resetsIn": "сброс через {time}",
    "usage.conversation": "Этот разговор",
    "usage.nothing": "Пока пусто: появится после следующего ответа {bot}.",
    "plan.5-hour": "5 часов", "plan.Weekly": "неделя", "plan.Weekly Opus": "неделя, Opus", "plan.Weekly Sonnet": "неделя, Sonnet",

    "machine.noSamples": "Замеров пока нет: cron делает их каждые 5 минут, когда assistant install добавит свою строку.",
    "machine.cpuNext": "CPU: измеряется со следующего замера.",
    "machine.cpu": "CPU",
    "machine.load": "нагрузка {load} · ядер: {cores}",
    "machine.memory": "Память",
    "machine.swap": "Swap",
    "machine.disk": "Диск {mount}",
    "machine.freeOf": "свободно {free} из {total}",
    "machine.router": "Роутер",
    "machine.assistant": "Ассистент: {name}",
    "machine.upFor": "Работает",
    "machine.since": "началось {when}",
    "machine.telegram": "Telegram",
    "machine.heard": "роутер слышит",
    "machine.notHeard": "роутер не слышит",
    "machine.running": "работает",
    "machine.asleep": "спит",
    "machine.notRunning": "не работает",
    "machine.stale": "⚠️ Последнему замеру {age}: остановился сервер, замеры или роутер.",
    "machine.sampled": "Замер {ago}. В Telegram придёт сообщение, когда что-то перегрузится или остановится, и когда всё снова будет в порядке.",
    "spark.summary": "Последние 24 часа",
    "spark.summaryHighest": "Последние 24 часа, максимум {n}%",
    "spark.highest": "максимум {n}%",
    "spark.noSample": "нет замера",
    "memory.processes": { one: "{n} процесс", few: "{n} процесса", many: "{n} процессов", other: "{n} процесса" },
    "memory.note": "Все процессы каждой программы вместе, общая память поделена между ними.",
    "hosted.running": { one: "{n} контейнер работает", few: "{n} контейнера работают", many: "{n} контейнеров работают", other: "{n} контейнера работают" },
    "hosted.some": { one: "в работе {up} из {n} контейнера", few: "в работе {up} из {n} контейнеров", many: "в работе {up} из {n} контейнеров", other: "в работе {up} из {n} контейнера" },
    "hosted.stopped": { one: "{n} контейнер остановлен", few: "{n} контейнера остановлены", many: "{n} контейнеров остановлены", other: "{n} контейнера остановлены" },
    "hosted.note": "Приложения в контейнерах Podman на этом сервере: каждый pod и память его контейнеров.",

    "jobs.none": "Пока нет. Попросите {bot}, например: «каждое утро в 8, …».",
    "jobs.paused": "На паузе",
    "jobs.next": "Следующий запуск: {when}",
    "jobs.noNext": "Следующего запуска нет",
    "jobs.delete": "Удалить задание…",
    "jobs.note": "Нажмите на задание, чтобы узнать больше. Переключатель ставит его на паузу и возобновляет.",
    "jobs.confirmDelete": "Удалить «{title}»? {bot} уберёт его из crontab и из списка ваших заданий.",

    "activity.none": "Пока пусто: здесь появится каждый запуск ваших заданий.",
    "activity.today": "Сегодня",
    "activity.week": "Последние 7 дней",
    "activity.older": { one: "Показать ещё {n} запуск", few: "Показать ещё {n} запуска", many: "Показать ещё {n} запусков", other: "Показать ещё {n} запуска" },
    "activity.note": "Что сделали ваши задания, сначала новые. Нажмите на запуск, чтобы прочитать больше.",
    "runs": { one: "{n} запуск", few: "{n} запуска", many: "{n} запусков", other: "{n} запуска" },
    "tally.none": "Запусков нет",
    "tally.failed": "с ошибкой: {n}",
    "outcome.sent": "Отправлено",
    "outcome.nothing": "Нечего сообщить",
    "outcome.failed": "Ошибка",
    "outcome.skipped": "Пропущено, предыдущий запуск ещё шёл",

    "mcp.checkingServers": "Проверяю ваши серверы…",
    "mcp.noneChecked": "Ещё ни один не проверен.",
    "mcp.checking": "Проверяю…",
    "mcp.checked": "Проверено {ago}. Нажмите на сервер, чтобы переподключить, войти или выключить его.",
    "mcp.turnOn": "Включить",
    "mcp.signIn": "Войти",
    "mcp.reconnect": "Переподключить",
    "mcp.turnOff": "Выключить",
    "mcp.fromPlugin": "Поставляется с плагином.",

    "ext.plugins": "Плагины",
    "ext.skills": "Навыки",
    "ext.tab": "{name} · {n}",
    "ext.noPlugins": "Пока нет. Добавьте в чате командой /plugin install.",
    "ext.noSkills": "Своих пока нет. Попросите {bot} написать.",
    "tag.tools": "инструменты", "tag.skills": "навыки", "tag.code": "код", "tag.shared": "общий",
    "ext.from": "Из {marketplace}",
    "ext.servers": { one: "MCP-сервер {names}", few: "MCP-серверы {names}", many: "MCP-серверы {names}", other: "MCP-серверы {names}" },
    "ext.skillsNamed": { one: "навык {names}", few: "навыки {names}", many: "навыки {names}", other: "навыки {names}" },
    "ext.skillCount": { one: "{n} навык", few: "{n} навыка", many: "{n} навыков", other: "{n} навыка" },
    "ext.code": "проверка кода ({names})",
    "ext.sharedAll": "общий для всех",
    "ext.confirming": "{bot} подтвердит в чате и перезагрузит плагины и навыки, когда освободится.",
    "ext.pluginsNote": "Нажмите на плагин, чтобы узнать, что он делает. Переключатель работает как /plugin enable и /plugin disable. Установка и обновление в чате через /plugin.",
    "ext.skillsNote": "Ваши навыки и общие. Навыки плагина приходят вместе с ним. Переключатель работает как /skills on и /skills off.",

    "profile.name": "Имя",
    "profile.timezone": "Часовой пояс",
    "profile.language": "Язык",
    "profile.used": "По нему {bot} показывает вам время.",
    "profile.usedQuiet": "По нему {bot} показывает вам время и считает тихие часы.",

    "quiet.starts": "Начало",
    "quiet.ends": "Конец",
    "quiet.offNote": "Когда включено, сообщения в эти часы приходят без звука.",
    "quiet.now": "🌙 Сейчас тихие часы, до {end}. Сообщения приходят без звука.",
    "quiet.window": "Сообщения приходят без звука с {start} до {end}.",

    "ago.now": "только что",
    "ago.time": "{time} назад",
    "day.today": "сегодня", "day.yesterday": "вчера", "day.tomorrow": "завтра",
    "dur.min": "{m} мин",
    "dur.h": "{h} ч {m} мин",
    "dur.d": "{d} дн. {h} ч",
    "size.mb": "{n} МБ",
    "size.gb": "{n} ГБ",
  },

  uk: {
    "title": "Панель керування",
    "lang.en": "EN", "lang.ru": "RU", "lang.uk": "UA",
    "status.loading": "Завантаження…",
    "status.updating": "Оновлюю…",
    "home.add": "Додати на головний екран",
    "unsigned": "Telegram не повідомив, хто відкрив цю сторінку, тому показати ваші налаштування не можна. Відкрийте її кнопкою Panel або командою /config у чаті з ботом.",
    "launch.noScript": "Скрипт Telegram не завантажився.",
    "launch.signed": "Telegram {platform}, Mini Apps {version}. В адресі є дані входу.",
    "launch.unsigned": "Telegram {platform}, Mini Apps {version}. В адресі немає даних входу.",
    "bot.nameless": "бот",
    "relay.unanswered": "Сервер ще не відповів, можливо, він офлайн. Усе виконається, коли він повернеться.",
    "relay.badSignature": "Підпис Telegram на цій панелі не пройшов перевірку або старший за добу. Закрийте панель і відкрийте знову.",
    "relay.unreachable": "Немає зв'язку з relay-сервером. Перевірте підключення.",
    "answer.saved": "Збережено.",
    "list.and": " і ",

    "sec.claude": "Claude", "sec.usage": "Витрати", "sec.machine": "Сервер", "sec.memory": "Найбільше пам'яті займають",
    "sec.hosted": "Застосунки", "sec.jobs": "Завдання за розкладом", "sec.activity": "Активність", "sec.mcp": "MCP-сервери",
    "sec.extensions": "Плагіни та навички", "sec.profile": "Профіль", "sec.quiet": "Тихі години",

    "claude.model": "Модель",
    "claude.effort": "Зусилля",
    "claude.keep": "Зберігати після перезапуску",
    "claude.keepSub": "вимк.: як /model opus · увімк.: як /model opus default",
    "claude.restore": "Повертати мою модель",
    "claude.restoreSub": "після перемикання фільтром безпеки",
    "claude.unknown": "поки невідомо",
    "claude.withEffort": "{model}, зусилля {effort}",
    "claude.withDefaultEffort": "{model}, типове зусилля",
    "claude.default": "за замовчуванням ({model})",
    "claude.recommended": "рекомендована",
    "claude.now": "Зараз {now}. Після перезапуску: {after}.",
    "claude.asleep": "Спить, поки простоює: прокинеться з вашим наступним повідомленням.",
    "claude.switchTo": "{setting} на {target}",
    "claude.switching": "Перемикаю {what}, коли {bot} закінчить поточну роботу.",
    "claude.switchFirst": "Спочатку виставте перемикач, потім оберіть модель або зусилля.",
    "setting.model": "модель", "setting.effort": "зусилля",

    "usage.context": "Контекст",
    "usage.of": "{used} з {total}",
    "usage.limit": "Ліміт ({label})",
    "usage.resetsIn": "скидання через {time}",
    "usage.conversation": "Ця розмова",
    "usage.nothing": "Поки порожньо: з'явиться після наступної відповіді {bot}.",
    "plan.5-hour": "5 годин", "plan.Weekly": "тиждень", "plan.Weekly Opus": "тиждень, Opus", "plan.Weekly Sonnet": "тиждень, Sonnet",

    "machine.noSamples": "Замірів поки немає: cron робить їх кожні 5 хвилин, коли assistant install додасть свій рядок.",
    "machine.cpuNext": "CPU: вимірюється з наступного заміру.",
    "machine.cpu": "CPU",
    "machine.load": "навантаження {load} · ядер: {cores}",
    "machine.memory": "Пам'ять",
    "machine.swap": "Swap",
    "machine.disk": "Диск {mount}",
    "machine.freeOf": "вільно {free} з {total}",
    "machine.router": "Роутер",
    "machine.assistant": "Асистент: {name}",
    "machine.upFor": "Працює",
    "machine.since": "почалося {when}",
    "machine.telegram": "Telegram",
    "machine.heard": "роутер чує",
    "machine.notHeard": "роутер не чує",
    "machine.running": "працює",
    "machine.asleep": "спить",
    "machine.notRunning": "не працює",
    "machine.stale": "⚠️ Останньому заміру {age}: зупинився сервер, заміри або роутер.",
    "machine.sampled": "Замір {ago}. У Telegram прийде повідомлення, коли щось перевантажиться або зупиниться, і коли все знову буде гаразд.",
    "spark.summary": "Останні 24 години",
    "spark.summaryHighest": "Останні 24 години, максимум {n}%",
    "spark.highest": "максимум {n}%",
    "spark.noSample": "немає заміру",
    "memory.processes": { one: "{n} процес", few: "{n} процеси", many: "{n} процесів", other: "{n} процесу" },
    "memory.note": "Усі процеси кожної програми разом, спільна пам'ять поділена між ними.",
    "hosted.running": { one: "{n} контейнер працює", few: "{n} контейнери працюють", many: "{n} контейнерів працюють", other: "{n} контейнера працюють" },
    "hosted.some": { one: "у роботі {up} з {n} контейнера", few: "у роботі {up} з {n} контейнерів", many: "у роботі {up} з {n} контейнерів", other: "у роботі {up} з {n} контейнера" },
    "hosted.stopped": { one: "{n} контейнер зупинено", few: "{n} контейнери зупинено", many: "{n} контейнерів зупинено", other: "{n} контейнера зупинено" },
    "hosted.note": "Застосунки в контейнерах Podman на цьому сервері: кожен pod і пам'ять його контейнерів.",

    "jobs.none": "Поки немає. Попросіть {bot}, наприклад: «щоранку о 8, …».",
    "jobs.paused": "На паузі",
    "jobs.next": "Наступний запуск: {when}",
    "jobs.noNext": "Наступного запуску немає",
    "jobs.delete": "Видалити завдання…",
    "jobs.note": "Натисніть на завдання, щоб дізнатися більше. Перемикач ставить його на паузу і відновлює.",
    "jobs.confirmDelete": "Видалити «{title}»? {bot} прибере його з crontab і зі списку ваших завдань.",

    "activity.none": "Поки порожньо: тут з'явиться кожен запуск ваших завдань.",
    "activity.today": "Сьогодні",
    "activity.week": "Останні 7 днів",
    "activity.older": { one: "Показати ще {n} запуск", few: "Показати ще {n} запуски", many: "Показати ще {n} запусків", other: "Показати ще {n} запуску" },
    "activity.note": "Що зробили ваші завдання, спочатку нові. Натисніть на запуск, щоб прочитати більше.",
    "runs": { one: "{n} запуск", few: "{n} запуски", many: "{n} запусків", other: "{n} запуску" },
    "tally.none": "Запусків немає",
    "tally.failed": "з помилкою: {n}",
    "outcome.sent": "Надіслано",
    "outcome.nothing": "Немає чого повідомити",
    "outcome.failed": "Помилка",
    "outcome.skipped": "Пропущено, попередній запуск ще тривав",

    "mcp.checkingServers": "Перевіряю ваші сервери…",
    "mcp.noneChecked": "Ще жодного не перевірено.",
    "mcp.checking": "Перевіряю…",
    "mcp.checked": "Перевірено {ago}. Натисніть на сервер, щоб перепідключити, увійти або вимкнути його.",
    "mcp.turnOn": "Увімкнути",
    "mcp.signIn": "Увійти",
    "mcp.reconnect": "Перепідключити",
    "mcp.turnOff": "Вимкнути",
    "mcp.fromPlugin": "Постачається з плагіном.",

    "ext.plugins": "Плагіни",
    "ext.skills": "Навички",
    "ext.tab": "{name} · {n}",
    "ext.noPlugins": "Поки немає. Додайте в чаті командою /plugin install.",
    "ext.noSkills": "Власних поки немає. Попросіть {bot} написати.",
    "tag.tools": "інструменти", "tag.skills": "навички", "tag.code": "код", "tag.shared": "для всіх",
    "ext.from": "З {marketplace}",
    "ext.servers": { one: "MCP-сервер {names}", few: "MCP-сервери {names}", many: "MCP-сервери {names}", other: "MCP-сервери {names}" },
    "ext.skillsNamed": { one: "навичка {names}", few: "навички {names}", many: "навички {names}", other: "навички {names}" },
    "ext.skillCount": { one: "{n} навичка", few: "{n} навички", many: "{n} навичок", other: "{n} навички" },
    "ext.code": "перевірка коду ({names})",
    "ext.sharedAll": "спільний для всіх",
    "ext.confirming": "{bot} підтвердить у чаті й перезавантажить плагіни та навички, коли звільниться.",
    "ext.pluginsNote": "Натисніть на плагін, щоб дізнатися, що він робить. Перемикач працює як /plugin enable і /plugin disable. Встановлення й оновлення в чаті через /plugin.",
    "ext.skillsNote": "Ваші навички та спільні. Навички плагіна приходять разом із ним. Перемикач працює як /skills on і /skills off.",

    "profile.name": "Ім'я",
    "profile.timezone": "Часовий пояс",
    "profile.language": "Мова",
    "profile.used": "За ним {bot} показує вам час.",
    "profile.usedQuiet": "За ним {bot} показує вам час і рахує тихі години.",

    "quiet.starts": "Початок",
    "quiet.ends": "Кінець",
    "quiet.offNote": "Коли увімкнено, повідомлення в ці години приходять без звуку.",
    "quiet.now": "🌙 Зараз тихі години, до {end}. Повідомлення приходять без звуку.",
    "quiet.window": "Повідомлення приходять без звуку з {start} до {end}.",

    "ago.now": "щойно",
    "ago.time": "{time} тому",
    "day.today": "сьогодні", "day.yesterday": "вчора", "day.tomorrow": "завтра",
    "dur.min": "{m} хв",
    "dur.h": "{h} год {m} хв",
    "dur.d": "{d} дн. {h} год",
    "size.mb": "{n} МБ",
    "size.gb": "{n} ГБ",
  },
};
