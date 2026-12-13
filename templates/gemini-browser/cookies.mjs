// Gemini Web cookies from a saved browser profile (thoth provider browser-login
// and cookie-refresh). Runs as the dev user on the Hub's virtual screen (:99).
//
//   node cookies.mjs login   <profile dir> <output file>   waits for you to sign in
//   node cookies.mjs refresh <profile dir> <output file>   opens Gemini once, no input
//
// Writes the google.com cookies of gemini.google.com as JSON [{name, value, domain}].
// Exit codes: 0 written, 3 the profile is signed out, 4 timed out, 1 other errors.

import { createRequire } from "node:module";
import { writeFileSync } from "node:fs";

const [mode, profile, output] = process.argv.slice(2);
if (!["login", "refresh"].includes(mode) || !profile || !output) {
  console.error("usage: cookies.mjs login|refresh <profile dir> <output file>");
  process.exit(1);
}
const require = createRequire(`${process.env.THOTH_PLAYWRIGHT_DIR}/`);
const { chromium } = require("playwright");
const loginSeconds = Number(process.env.THOTH_LOGIN_TIMEOUT || 900);
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

// Headed, on the virtual screen: the same browser a person would use, so the
// Hub can show it and Google sees an ordinary browser.
const context = await chromium.launchPersistentContext(profile, {
  headless: false, viewport: null, args: ["--no-sandbox", "--start-maximized"],
});
let code = 1;
try {
  const page = context.pages()[0] || await context.newPage();
  await page.goto("https://gemini.google.com/app", { waitUntil: "domcontentloaded", timeout: 60000 });

  // Signed in: Google set __Secure-1PSID and the page stayed on Gemini
  // (signed-out visits end on accounts.google.com or show a Sign in button).
  const signedIn = async () => {
    const cookies = await context.cookies("https://gemini.google.com");
    const names = new Set(cookies.map(c => c.name));
    const onGemini = new URL(page.url()).host === "gemini.google.com";
    return onGemini && names.has("__Secure-1PSID") && names.has("__Secure-1PSIDTS") ? cookies : null;
  };

  let cookies = null;
  if (mode === "login") {
    console.log("A browser opened on the Hub's virtual screen. Sign in to your Google account there");
    console.log("(Hub: the browser view shows it). thoth takes the cookies as soon as Gemini opens signed in.");
    for (let waited = 0; waited < loginSeconds && !cookies; waited += 2) {
      await sleep(2000);
      try { cookies = await signedIn(); } catch { /* the page is navigating */ }
    }
    if (!cookies) { console.log("Timed out waiting for the sign-in."); code = 4; }
  } else {
    await sleep(8000);  // let Gemini load and Google renew the short-lived cookie
    cookies = await signedIn();
    if (!cookies) { console.log("The browser profile is signed out of Google."); code = 3; }
  }

  if (cookies) {
    // A moment more, then read again: Google renews __Secure-1PSIDTS on load.
    await sleep(3000);
    cookies = (await signedIn()) || cookies;
    writeFileSync(output, JSON.stringify(cookies.map(c => ({ name: c.name, value: c.value, domain: c.domain }))),
                  { mode: 0o600 });
    console.log(`Signed in: took ${cookies.length} cookies.`);
    code = 0;
  }
} catch (error) {
  console.error(`Browser error: ${error.message}`);
  code = 1;
} finally {
  await context.close().catch(() => {});
}
process.exit(code);
