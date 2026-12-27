// Regenerate the README screenshots in docs/screenshots/ from the live app.
//
// Prereqs: the frontend dev server on http://localhost:5173 (bun run dev) with
// a backend behind it that has followed teams + refreshed data. Then:
//
//   cd frontend && bun scripts/capture-screenshots.mjs
//
// Each shot navigates the real UI (clicking tabs / sub-tabs / the pickers)
// and writes a PNG. Shots are independent: one failing (e.g. an empty view)
// is logged and skipped, not fatal, so a sparse view never clobbers a good
// existing PNG.
//
// What a shot shows depends on what is followed and on the date, so the
// choices are environment variables rather than edits to this file. Pick
// leagues that have data today: a mid-season table looks far better than a
// preseason all-zeros one, and a bracket only exists during a postseason.
//
//   SD_BASE_URL          where the app is               (http://localhost:5173)
//   SD_STANDINGS_LEAGUE  League picker option           (NFL)
//   SD_STANDINGS_GROUP   conference button, if any      (unset = the default)
//   SD_LEADERS_LEAGUE    League picker option           (NHL)
//   SD_BRACKET_LEAGUE    League picker option           (MLB)
//   SD_RESULTS_TEAM      Results team picker option     (unset = the default)
//   SD_MAP_TEAM          team whose stadium the Map flies to
//                                                       (unset = the first one)
//   SD_TEAM_COLOURS      followed team id for the Team colours tile
//                                                       (unset = the app's pick)
//   SD_BOX_SCORE         part of a Calendar card's label, for a finished soccer
//                        match with goals       (unset = no box score shot)
//   SD_BOX_SCORE_TIME    ISO time in that match's week  (unset = SD_FIXED_TIME)
//   SD_TEAM_PAGE         a team in SD_TEAM_LEAGUE's table, by the name it has
//                        there                  (unset = no team page shot)
//   SD_TEAM_LEAGUE       League picker option       (unset = SD_STANDINGS_LEAGUE)
//   SD_ONLY              the one shot to take, e.g. box-score or themes; the
//                        League ones need the one before (unset = all of them)
//   SD_TIMEZONE          browser time zone              (the machine's)
//   SD_FIXED_TIME        ISO time to pin the browser clock to, for a backend
//                        that serves a recorded moment  (unset = now)
import { chromium } from "playwright";
import { fileURLToPath } from "node:url";
import { mkdir } from "node:fs/promises";

const env = process.env;
const BASE = env.SD_BASE_URL ?? "http://localhost:5173";
const OUT = fileURLToPath(new URL("../../docs/screenshots/", import.meta.url));
const LEAGUES = {
  standings: env.SD_STANDINGS_LEAGUE ?? "NFL",
  leaders: env.SD_LEADERS_LEAGUE ?? "NHL",
  bracket: env.SD_BRACKET_LEAGUE ?? "MLB",
};

// The design width, so every view is laid out as it was drawn; 1.5x keeps
// text sharp on a retina display without doubling the size of every PNG.
const WIDTH = 1440;
const SCALE = 1.5;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const browser = await chromium.launch();
await mkdir(OUT, { recursive: true });

/** A fresh page in one appearance, with the app loaded and settled. */
async function open({
  theme = "light",
  palette = "brand",
  height = 960,
  scale = SCALE,
  time = env.SD_FIXED_TIME,
} = {}) {
  const context = await browser.newContext({
    viewport: { width: WIDTH, height },
    deviceScaleFactor: scale,
    ...(env.SD_TIMEZONE ? { timezoneId: env.SD_TIMEZONE } : {}),
  });
  // Seeded before the app boots, so a theme picked in this browser profile
  // on some other day never leaks into the README.
  await context.addInitScript(
    ([t, p, favorite]) => {
      window.localStorage.setItem("sportsdash.theme", t);
      window.localStorage.setItem("sportsdash.palette", p);
      if (favorite) window.localStorage.setItem("sportsdash.favoriteTeam", favorite);
    },
    [theme, palette, env.SD_TEAM_COLOURS ?? null],
  );
  const page = await context.newPage();
  if (time) await page.clock.setFixedTime(new Date(time));
  await page.goto(BASE, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Today", exact: true }).first().waitFor();
  await settle(page, 1200);
  return page;
}

async function settle(page, ms = 900) {
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.evaluate(() => document.fonts.ready);
  await sleep(ms);
}
async function tab(page, name) {
  await page.getByRole("button", { name, exact: true }).first().click();
  await settle(page, 1200);
}
async function subtab(page, name) {
  await page.getByRole("tab", { name, exact: true }).first().click();
  await settle(page, 600);
}
// Open a custom <Select> by its aria-label and choose an option by label.
async function pick(page, ariaLabel, optionLabel) {
  await page.locator(`button[aria-label="${ariaLabel}"]`).first().click();
  await sleep(250);
  await page.locator('[role="option"]', { hasText: optionLabel }).first().click();
  await settle(page, 1200);
}
async function shoot(page, name, options = {}) {
  await page.screenshot({ path: `${OUT}${name}.png`, ...options });
  console.log(`  ✓ ${name}.png`);
}
async function safely(name, fn) {
  if (env.SD_ONLY && env.SD_ONLY !== name) return;
  try {
    await fn();
  } catch (err) {
    console.log(`  ✗ ${name}: ${err.message.split("\n")[0]}`);
  }
}

console.log(`Capturing from ${BASE} → ${OUT}`);
const page = await open();

// Today — the live hero (or the day's first list), the games under it and
// the standings boxes beside them.
await safely("today", async () => {
  await tab(page, "Today");
  await shoot(page, "today");
});

// Matchup — the game sheet, win probability and the three history sheets.
await safely("matchup", async () => {
  await tab(page, "Matchup");
  await page.setViewportSize({ width: WIDTH, height: 1420 });
  await settle(page, 600);
  await shoot(page, "matchup");
  await page.setViewportSize({ width: WIDTH, height: 960 });
});

// Calendar — the week of day columns (the default view). CalendarView marks
// whichever of its three grids is up with data-calendar-grid="week" |
// "month" | "agenda"; it is there once the range's games have loaded.
await safely("calendar", async () => {
  await tab(page, "Calendar");
  await page.locator('[data-calendar-grid="week"]').first().waitFor({ timeout: 15000 });
  await settle(page, 900);
  await shoot(page, "calendar");
});

// Standings — point at an in-season league for a populated table.
await safely("standings", async () => {
  await tab(page, "League");
  await subtab(page, "Standings");
  await pick(page, "Choose league", LEAGUES.standings);
  if (env.SD_STANDINGS_GROUP) {
    await page.getByRole("button", { name: env.SD_STANDINGS_GROUP, exact: true }).first().click();
    await settle(page, 900);
  }
  await shoot(page, "standings");
});

// Leaders — stat leaders / Golden Boot (needs a league with leaders loaded).
await safely("leaders", async () => {
  await subtab(page, "Leaders");
  await pick(page, "Choose league", LEAGUES.leaders);
  await shoot(page, "leaders");
});

// Bracket — playoff series / knockout rounds. The rounds are a short strip,
// so the shot is cropped to the sub-tabs and the rounds under them.
await safely("bracket", async () => {
  await subtab(page, "Bracket");
  await pick(page, "Choose league", LEAGUES.bracket);
  const tabs = await page.getByRole("tablist", { name: "League views" }).boundingBox();
  const rounds = await page
    .locator("main section[aria-label]:visible")
    .evaluateAll((sections) => Math.max(...sections.map((s) => s.getBoundingClientRect().bottom)));
  if (tabs === null || !Number.isFinite(rounds)) throw new Error("no bracket on screen");
  await shoot(page, "bracket", {
    clip: { x: 0, y: tabs.y - 20, width: WIDTH, height: rounds - tabs.y + 44 },
  });
});

// Results — one team's season: the tiles, then a table per month.
await safely("results", async () => {
  await tab(page, "Results");
  if (env.SD_RESULTS_TEAM) await pick(page, "Choose team", env.SD_RESULTS_TEAM);
  await shoot(page, "results");
});

// News — the top story and the first of the list under it.
await safely("news", async () => {
  await tab(page, "News");
  await settle(page, 1500);
  await shoot(page, "news");
});

// Map — where the followed teams play next, then one stadium up close.
// MapLibre needs a moment to fetch tiles and settle after each move.
await safely("map", async () => {
  await tab(page, "Map");
  await page.locator("button.sd-map-pin").first().waitFor({ timeout: 20000 });
  await settle(page, 5000);
  await shoot(page, "map");
});
await safely("map-stadium", async () => {
  await page.getByRole("button", { name: "Stadiums", exact: true }).first().click();
  await settle(page, 3000);
  // From the list, not the pin: a pin can be inside a count.
  const list = page.locator(".sd-map-side button");
  await (env.SD_MAP_TEAM ? list.filter({ hasText: env.SD_MAP_TEAM }) : list).first().click();
  await settle(page, 9000);
  await shoot(page, "map-stadium");
});

await page.context().close();

/** One of today's or this week's games on the Calendar, opened by its label. */
async function openMatch(page, label) {
  await tab(page, "Calendar");
  const week = page.locator('[data-calendar-grid="week"]').first();
  await week.waitFor({ timeout: 15000 });
  await week.getByRole("button", { name: label }).first().click();
  const sheet = page.getByRole("dialog");
  await sheet.waitFor({ timeout: 15000 });
  return sheet;
}

// Box score — a soccer match's line score and its goals on the match clock,
// down the right side over the week it was opened from.
await safely("box-score", async () => {
  if (!env.SD_BOX_SCORE) throw new Error("SD_BOX_SCORE names no match");
  const match = await open({ time: env.SD_BOX_SCORE_TIME ?? env.SD_FIXED_TIME });
  const sheet = await openMatch(match, env.SD_BOX_SCORE);
  await sheet.getByRole("region", { name: "Goals" }).waitFor({ timeout: 15000 });
  await settle(match);
  await shoot(match, "box-score");
  await match.context().close();
});

// Team page — opened from its league's table.
await safely("team-page", async () => {
  if (!env.SD_TEAM_PAGE) throw new Error("SD_TEAM_PAGE names no team");
  const club = await open();
  await tab(club, "League");
  await pick(club, "Choose league", env.SD_TEAM_LEAGUE ?? LEAGUES.standings);
  await club.getByTitle(`View ${env.SD_TEAM_PAGE}`).first().click();
  const sheet = club.getByRole("dialog");
  await sheet.getByRole("region", { name: "Results" }).waitFor({ timeout: 15000 });
  await settle(club, 1500);
  await shoot(club, "team-page");
  await club.context().close();
});

// Setup — "Manage teams" on what is followed already. Nothing is saved.
await safely("setup", async () => {
  const editor = await open();
  await editor.getByRole("button", { name: "Settings", exact: true }).first().click();
  await editor.getByText("Manage teams", { exact: true }).first().click();
  const wizard = editor.getByRole("dialog");
  await wizard.waitFor({ timeout: 15000 });
  await settle(editor, 1500);
  await shoot(editor, "setup");
  await editor.context().close();
});

// Themes — Today in the three bases and with a team's colours, as one image.
await safely("themes", async () => {
  const tiles = [];
  for (const appearance of [
    { theme: "light", palette: "brand" },
    { theme: "dark", palette: "brand" },
    { theme: "contrast", palette: "brand" },
    { theme: "light", palette: "team" },
  ]) {
    const themed = await open({ ...appearance, height: 810 });
    tiles.push((await themed.screenshot()).toString("base64"));
    await themed.context().close();
  }
  const sheet = await browser.newPage({
    viewport: { width: WIDTH, height: 810 },
    deviceScaleFactor: SCALE,
  });
  await sheet.setContent(
    `<body style="margin:0;display:grid;grid-template-columns:1fr 1fr;gap:6px;background:#101418">` +
      tiles.map((png) => `<img src="data:image/png;base64,${png}" style="width:100%;display:block">`).join("") +
      `</body>`,
  );
  await sheet.waitForLoadState("load");
  await sheet.screenshot({ path: `${OUT}themes.png`, fullPage: true });
  console.log("  ✓ themes.png");
  await sheet.close();
});

await browser.close();
console.log("Done.");
