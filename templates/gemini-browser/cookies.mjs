// Gemini Web cookies from a saved browser profile (thoth provider browser-login
// and cookie-refresh). Runs as the dev user on the Hub's virtual screen (:99).
//
//   node cookies.mjs login   <profile dir> <output file>   you sign in, then press Enter
//   node cookies.mjs refresh <profile dir> <output file>   opens Gemini once, no input
//
// Google refuses sign-in from automated browsers ("This browser or app may not
// be secure"), so Google's pages only ever see a plain Chromium: started as an
// ordinary program, with no automation or debugging flags. Playwright opens the
// profile only after that browser has closed, to read its cookies, and never
// loads a page.
//
// Writes the google.com cookies of gemini.google.com as JSON [{name, value, domain}].
// Exit codes: 0 written, 3 the profile is signed out, 4 timed out, 1 other errors.

import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { writeFileSync } from "node:fs";
import { createInterface } from "node:readline";

const [mode, profile, output] = process.argv.slice(2);
if (!["login", "refresh"].includes(mode) || !profile || !output) {
  console.error("usage: cookies.mjs login|refresh <profile dir> <output file>");
  process.exit(1);
}
const require = createRequire(`${process.env.THOTH_PLAYWRIGHT_DIR}/`);
const { chromium } = require("playwright");
const loginSeconds = Number(process.env.THOTH_LOGIN_TIMEOUT || 900);
const refreshSeconds = Number(process.env.THOTH_REFRESH_SECONDS || 25);
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));

// Same password store as Playwright uses, so it can decrypt the cookies after.
function openPlainBrowser() {
  return spawn(chromium.executablePath(), [
    `--user-data-dir=${profile}`, "--password-store=basic", "--no-first-run", "--no-default-browser-check",
    "--no-sandbox", "--start-maximized", "https://gemini.google.com/app",
  ], { stdio: "ignore", env: process.env });
}

// SIGTERM lets Chromium write its cookies to disk before it exits.
async function closeBrowser(browser) {
  if (browser.exitCode !== null) return;
  const exited = new Promise(resolve => browser.once("exit", resolve));
  browser.kill("SIGTERM");
  await Promise.race([exited, sleep(15000)]);
  if (browser.exitCode === null) browser.kill("SIGKILL");
}

function waitForEnter(seconds) {
  return new Promise(resolve => {
    const lines = createInterface({ input: process.stdin });
    const timer = setTimeout(() => { lines.close(); resolve(false); }, seconds * 1000);
    lines.once("line", () => { clearTimeout(timer); lines.close(); resolve(true); });
  });
}

async function readCookies() {
  const context = await chromium.launchPersistentContext(profile, { headless: true });
  try {
    return await context.cookies("https://gemini.google.com");
  } finally {
    await context.close().catch(() => {});
  }
}

let code = 1;
try {
  const browser = openPlainBrowser();
  let finished = true;
  if (mode === "login") {
    console.log("A browser opened on the Hub's virtual screen. Sign in to your Google account there and");
    console.log("open Gemini. When Gemini shows your account, press Enter here (Hub: I'm signed in).");
    finished = await waitForEnter(loginSeconds);
  } else {
    await sleep(refreshSeconds * 1000);  // Gemini loads and Google renews the short-lived cookie
  }
  await closeBrowser(browser);
  if (!finished) {
    console.log("Timed out waiting for the sign-in.");
    code = 4;
  } else {
    const cookies = await readCookies();
    const names = new Set(cookies.map(c => c.name));
    if (names.has("__Secure-1PSID") && names.has("__Secure-1PSIDTS")) {
      writeFileSync(output, JSON.stringify(cookies.map(c => ({ name: c.name, value: c.value, domain: c.domain }))),
                    { mode: 0o600 });
      console.log(`Signed in: took ${cookies.length} cookies.`);
      code = 0;
    } else {
      console.log("The browser profile is not signed in to Google.");
      code = 3;
    }
  }
} catch (error) {
  console.error(`Browser error: ${error.message}`);
  code = 1;
}
process.exit(code);
