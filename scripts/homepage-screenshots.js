// Retake the homepage screenshots (site/img) from the made-up demo data.
//
//   DATABASE_URL=sqlite:////tmp/demo.sqlite3 python manage.py migrate
//   DATABASE_URL=sqlite:////tmp/demo.sqlite3 python manage.py seed_demo
//   AGENT_ENABLED=1 SITE_NAME=Vagemo DATABASE_URL=sqlite:////tmp/demo.sqlite3 python manage.py runserver 8013
//   node scripts/homepage-screenshots.js http://localhost:8013 /tmp/shots
//   python3 scripts/to-webp.py /tmp/shots site/img
//   cp /tmp/shots/preview.jpg site/img/
//   then raise SHOTS in frontend/src/site/Home.tsx (and ?v= on preview.jpg in index.html), so caches let go
//
// Needs Playwright with Chromium.
const { chromium } = require("playwright");

const [base = "http://localhost:8013", out = "."] = process.argv.slice(2);

(async () => {
  const browser = await chromium.launch();

  // The link preview (site/img/preview.jpg): its own card, scripts/share-card.html.
  const card = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 });
  await card.goto("file://" + require("path").resolve(__dirname, "share-card.html"));
  await card.evaluate(() => document.fonts.ready);
  await card.screenshot({ path: `${out}/preview.jpg`, type: "jpeg", quality: 86 });
  await card.close();

  const page = await browser.newPage({ viewport: { width: 1200, height: 900 }, deviceScaleFactor: 2 });
  // The pictures show the part of the app they are about, not the menus around it:
  // no sidebar, tabs, filters, phone bars or footer.
  await page.addInitScript(() => addEventListener("DOMContentLoaded", () => {
    const style = document.createElement("style");
    style.textContent = ".sidebar, .tabs, .subtabs, .tabbar, .phonebar, .filterbar, .site-footer, .dock-button, code.ref { display: none !important; }"
      + " .app .page { margin-inline-start: 0 !important; padding-bottom: 0 !important; }";
    document.head.append(style);
  }));
  const open = async (path) => {
    await page.goto(base + path);
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(800);
  };
  await open("/accounts/login/");
  await page.fill("input[name=login]", "maya");
  await page.fill("input[name=password]", "demo-pass-123");
  await page.click("main button[type=submit]");
  await page.waitForLoadState();

  // Whole-page views, clipped to the top.
  await open("/");
  await page.locator(".jr-frame").screenshot({ path: `${out}/timeline.png` });
  await open("/map/");
  await page.locator(".list-toggle").click(); // the map alone: the list of stays takes a third of the picture
  await page.waitForTimeout(900);
  await page.locator(".mapview").screenshot({ path: `${out}/map.png` });

  await open("/lines/");
  await page.locator(".ln-frame").screenshot({ path: `${out}/lines.png` });
  const group = await groupTrip();
  await open("/been/");
  await page.screenshot({ path: `${out}/been.png`, clip: { x: 0, y: 0, width: 1200, height: 620 } });
  // These two sit beside text, so they are taken narrower to stay readable at half the width.
  await page.setViewportSize({ width: 820, height: 900 });
  // The homepage's picture of the leaderboard is from before that page went: it is kept, and can't be taken again.
  for (const [name, path] of [["group", group], ["costs", group + "costs/"], ["ideas", "/ideas/"], ["compare", "/been/with/tomas/"]]) {
    await open(path);
    // Where next: start at the open stretches, so the suggestions are in the picture.
    if (name === "ideas") await page.evaluate(() => { document.querySelector(".idea-go").style.display = "none"; document.querySelector(".idea-gaps").scrollIntoView(); window.scrollBy(0, -16); });
    await page.screenshot({ path: `${out}/${name}.png`, clip: { x: 0, y: 0, width: 820, height: 760 } });
  }

  // Travelling with friends: together, friends' tips (a country picked), right now.
  for (const width of [820, 390]) {
    const [h, suffix] = width === 390 ? [700, "-phone"] : [760, ""];
    for (const name of ["together", "friends", "now"]) {
      // Friends: a little wider, so the country's panel sits beside the map.
      const [w, tall] = name === "friends" && width === 820 ? [900, 834] : [width, h];
      await page.setViewportSize({ width: w, height: 900 });
      await open(`/been/${name}/`);
      if (name === "friends") {
        await page.evaluate((phone) => {
          document.querySelector('.been-map path[data-code="VN"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
          if (phone) requestAnimationFrame(() => document.querySelector(".social-side").scrollIntoView({ block: "end" }));
        }, width === 390);
        await page.waitForTimeout(300);
      }
      await page.screenshot({ path: `${out}/${name}${suffix}.png`, clip: { x: 0, y: 0, width: w, height: tall } });
    }
    // Travel-day notes: the Right now page from that part down. A tall
    // window, so nothing fixed to its edges lies over the picture.
    await page.setViewportSize({ width, height: 3200 });
    await open("/been/now/");
    const top = (await page.locator("#travel-days").boundingBox()).y - 20;
    await page.screenshot({ path: `${out}/notes${suffix}.png`, clip: { x: 0, y: top, width, height: h } });
  }

  // Stay limits: the last legal day on a long stay's own page, with the form open.
  for (const [width, suffix] of [[760, ""], [390, "-phone"]]) {
    await page.setViewportSize({ width, height: 1400 });
    await open("/stays/");
    await page.locator("a", { hasText: "Tbilisi base" }).first().click();
    await page.waitForLoadState("networkidle");
    await page.addStyleTag({ content: ".dock-button, .dock { display: none !important; }" });
    await page.locator(".stay-limits summary").first().click();
    await page.waitForTimeout(300);
    await page.locator(".stay-limits").screenshot({ path: `${out}/stay-limit${suffix}.png` });
  }

  // Starred places: a list as someone opening its shared link sees it, signed out.
  await page.setViewportSize({ width: 1200, height: 900 });
  await open("/starred/");
  await page.selectOption(".st-filters select", { index: 1 });
  const shared = await page.locator(".st-list input").first().inputValue();
  for (const width of [820, 390]) {
    const [h, suffix] = width === 390 ? [700, "-phone"] : [760, ""];
    const guest = await browser.newPage({ viewport: { width, height: 900 }, deviceScaleFactor: 2 });
    await guest.goto(shared);
    await guest.waitForLoadState("networkidle");
    // The list alone, like the other pictures: no top bar or footer.
    await guest.addStyleTag({ content: ".topbar, .site-footer { display: none !important; }" });
    await guest.waitForTimeout(900);
    const top = (await guest.locator(".st-shared").boundingBox()).y - 16;
    await guest.screenshot({ path: `${out}/starred${suffix}.png`, clip: { x: 0, y: Math.max(0, top), width, height: h } });
    await guest.close();
  }

  // Adventures: the list under its tags, one of them from who's in, and the same
  // one from where it could fit down to making it a trip.
  for (const width of [820, 390]) {
    const [h, suffix] = width === 390 ? [700, "-phone"] : [760, ""];
    await page.setViewportSize({ width, height: 3200 });
    await open("/someday/");
    // From the tags down: the filter is part of the picture.
    const yours = (await page.locator(".bl-groups").first().boundingBox()).y - 16;
    await page.screenshot({ path: `${out}/bucket${suffix}.png`, clip: { x: 0, y: yours, width, height: h } });
    await page.locator(".bl-card h3 a", { hasText: "Sahara" }).click();
    await page.waitForLoadState("networkidle");
    await page.waitForTimeout(600);
    const who = (await page.locator("h2", { hasText: "Who's in" }).boundingBox()).y - 24;
    await page.screenshot({ path: `${out}/bucket-who${suffix}.png`, clip: { x: 0, y: who, width, height: h } });
    const fit = (await page.locator("h2", { hasText: "Where it could fit" }).boundingBox()).y - 24;
    await page.screenshot({ path: `${out}/bucket-plan${suffix}.png`, clip: { x: 0, y: fit, width, height: h } });
    // What's on where the next stay is: events and a meetup, from the filter chips down.
    await open("/whats-on/");
    const on = (await page.locator(".on-chips").boundingBox()).y - 20;
    await page.screenshot({ path: `${out}/whats-on${suffix}.png`, clip: { x: 0, y: on, width, height: h } });
    // The same adventures on the map, and asking the assistant for ideas.
    await open("/someday/map/");
    await page.screenshot({ path: `${out}/bucket-map${suffix}.png`, clip: { x: 0, y: 0, width, height: h } });
    await open("/someday/ask/");
    await page.evaluate(() => scrollTo(0, 0));
    const said = (await page.locator(".bl-said").first().boundingBox()).y - 24;
    await page.screenshot({ path: `${out}/bucket-ask${suffix}.png`, clip: { x: 0, y: said, width, height: h } });
  }

  // Single elements, at a narrower width; then everything again as a phone shows it (*-phone).
  const hideBars = async () => {}; // the bars are hidden everywhere now (see the top)
  await parts(720, "");
  await parts(390, "-phone");
  await page.setViewportSize({ width: 390, height: 700 });
  await open("/");
  // The timeline runs down the page on a phone: start at the first stay, not at the empty weeks before it.
  await page.evaluate(() => {
    const first = document.querySelector(".jr-cols .jr-stay");
    first.scrollIntoView();
    window.scrollBy(0, -110);
  });
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${out}/timeline-phone.png`, clip: { x: 0, y: 0, width: 390, height: 700 } });
  await open("/map/");
  await page.locator(".mapview").screenshot({ path: `${out}/map-phone.png` });
  await open("/lines/");
  const lines = await page.locator(".ln-frame").boundingBox();
  await page.screenshot({ path: `${out}/lines-phone.png`, clip: { x: 0, y: lines.y - 8, width: 390, height: 700 }, fullPage: true });
  for (const [name, path] of [["group", group], ["costs", group + "costs/"], ["ideas", "/ideas/"], ["been", "/been/"], ["compare", "/been/with/tomas/"]]) {
    await open(path);
    // Where next: start at the open stretches, so the suggestions are in the picture.
    if (name === "ideas") await page.evaluate(() => { document.querySelector(".idea-go").style.display = "none"; document.querySelector(".idea-gaps").scrollIntoView(); window.scrollBy(0, -16); });
    await page.screenshot({ path: `${out}/${name}-phone.png`, clip: { x: 0, y: 0, width: 390, height: 700 } });
  }
  await browser.close();

  // The demo's group trip, from the trips page.
  async function groupTrip() {
    await open("/trips/");
    return await page.locator('a[href*="/group/"]').first().getAttribute("href");
  }

  async function parts(width, suffix) {
  await page.setViewportSize({ width, height: 900 });
  await open("/overlaps/");
  await hideBars();
  await page.locator("section.card:has(ul.overlaps)").first().screenshot({ path: `${out}/overlaps${suffix}.png` });
  await open("/todo/");
  await hideBars();
  await page.locator("li.finding summary").first().click(); // the reasoning, opened
  await page.locator("li.finding").first().screenshot({ path: `${out}/todo${suffix}.png` });
  await open("/trips/");
  await page.locator("a.trip-card", { hasText: "Portugal in spring" }).first().click();
  await page.waitForLoadState("networkidle");
  await hideBars();
  const top = await page.locator("h2", { hasText: "Bookings" }).boundingBox();
  const end = await page.locator(".money-cards").first().boundingBox();
  await page.screenshot({
    path: `${out}/trip${suffix}.png`,
    clip: { x: 0, y: top.y - 24, width, height: end.y + end.height - top.y + 48 },
    fullPage: true,
  });
  }
})();
