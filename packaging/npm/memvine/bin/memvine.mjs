#!/usr/bin/env node
// Memvine on this machine in one step. Everything it needs comes in this package and its runtime
// package for this platform (Postgres with pgvector, uv for the server's Python, the prebuilt
// console); nothing is installed system-wide, and nothing asks for a password.
//
//   npx memvine            set up and start Memvine (asks which model the first time)
//   npx memvine model      choose the model again
//   npx memvine connect    connect your agents (Claude Code, Codex) to your project
//   npx memvine open       open the console, signed in
//   npx memvine status     what is running, and where
//   npx memvine stop       stop Memvine (your memory stays)
//
// Everything it keeps (the database, settings, keys, logs, the Python it uses, the embedding model
// that search uses) is in ~/.memvine/local (MEMVINE_LOCAL_DIR). Run it again after a restart to
// start Memvine again.
import { spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import fs from "node:fs";
import { createRequire } from "node:module";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";

const PKG_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const VERSION = JSON.parse(fs.readFileSync(path.join(PKG_DIR, "package.json"), "utf8")).version;
const HOME_DIR = process.env.MEMVINE_LOCAL_DIR || path.join(os.homedir(), ".memvine", "local");
const ENV_FILE = path.join(HOME_DIR, "server.env");
const LOGS = path.join(HOME_DIR, "logs");
const PG_DATA = path.join(HOME_DIR, "postgres");
const PG_MAJOR = "18";
const PG_PORT = Number(process.env.MEMVINE_PG_PORT || 54329);
const API_PORT = Number(process.env.MEMVINE_API_PORT || 8400);
const CONSOLE_PORT = Number(process.env.MEMVINE_CONSOLE_PORT || 3000);
const API_URL = `http://localhost:${API_PORT}`;
const CONSOLE_URL = `http://localhost:${CONSOLE_PORT}`;
const APP = path.join(HOME_DIR, "app", VERSION);   // this version's runtime, console and server
const PG_BIN = path.join(APP, "pg", "bin");
const UV = path.join(APP, "bin", "uv");
const VENV = path.join(APP, "venv");
const SERVER_BIN = path.join(VENV, "bin", "memvine-server");
// The embedding model that search uses is downloaded on the first start. Left to itself it goes to
// the system's temp folder, which the system empties: Memvine would fetch it again after that, and
// could not start without a network.
const MODELS = path.join(HOME_DIR, "models");
// How a person gives this Memvine a model. The server says it wherever it reports having none.
const MODEL_STEP = "choose one with npx memvine model";
// The agent plugins' own scripts, shipped here so connecting needs no second download.
const AGENTS_DIR = path.join(PKG_DIR, "agents");
// Where the plugins keep the connection (one file, shared by Claude Code and Codex).
const CONNECTION = path.join(os.homedir(), ".memvine", "config.json");

const say = (s = "") => process.stdout.write(s + "\n");
const step = (s) => say(`\n==> ${s}`);
class Stop extends Error {}
const die = (s) => { throw new Stop(s); };
// The end of a log, for the message when something did not start.
function tail(file, n = 12) {
  try { return "\n" + fs.readFileSync(file, "utf8").trimEnd().split("\n").slice(-n).map((l) => "  | " + l).join("\n"); }
  catch { return ""; }
}

// ---------- small helpers ----------
function run(cmd, args, opts = {}) {
  const r = spawnSync(cmd, args, { encoding: "utf8", ...opts });
  if (r.error) die(`${path.basename(cmd)} did not run: ${r.error.message}`);
  return r;
}
function must(cmd, args, what, opts = {}) {
  const r = run(cmd, args, opts);
  if (r.status !== 0) die(`${what} failed:\n${(r.stderr || r.stdout || "").trim().split("\n").slice(-15).join("\n")}`);
  return r.stdout;
}
const pidFile = (name) => path.join(HOME_DIR, `${name}.pid`);
function alive(name) {
  try { const pid = Number(fs.readFileSync(pidFile(name), "utf8")); process.kill(pid, 0); return pid; } catch { return 0; }
}
function portFree(port) {
  return new Promise((resolve) => {
    const s = net.createServer().once("error", () => resolve(false))
      .once("listening", () => s.close(() => resolve(true))).listen(port, "127.0.0.1");
  });
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
function readEnv() {
  const env = {};
  if (!fs.existsSync(ENV_FILE)) return env;
  for (const line of fs.readFileSync(ENV_FILE, "utf8").split("\n")) {
    const m = line.match(/^([A-Z_][A-Z0-9_]*)=(.*)$/);
    if (m) env[m[1]] = m[2];
  }
  return env;
}
// What the server and its commands run with: this shell's environment, then server.env.
const serverEnv = () => ({ ...process.env, ...readEnv(), FASTEMBED_CACHE_PATH: MODELS, MEMVINE_MODEL_STEP: MODEL_STEP });
// The model chosen, as server.env names it; "" before the first choice, "none" for none.
function modelName() {
  try { return (fs.readFileSync(ENV_FILE, "utf8").match(/^# model: (.*)$/m) || [])[1] || ""; } catch { return ""; }
}
function writePrivate(file, text) {
  fs.writeFileSync(file + ".new", text, { mode: 0o600 });
  fs.renameSync(file + ".new", file);
}

// ---------- this version's files, copied out of npm's cache so they outlive it ----------
function runtimeDir() {
  const plat = `${process.platform}-${process.arch}`;
  const name = `memvine-runtime-${plat}`;
  try {
    return path.dirname(createRequire(import.meta.url).resolve(`${name}/package.json`));
  } catch {
    const known = ["darwin-arm64", "darwin-x64", "linux-x64", "linux-arm64"];
    die(known.includes(plat)
      ? `${name} is missing: npm skipped it. Run again with: npx --yes memvine@${VERSION}`
      : `Memvine runs on macOS and Linux (arm64, x64); this is ${plat}. For other machines: https://github.com/memvine/memvine/tree/main/deploy`);
  }
}
function unpack() {
  if (fs.existsSync(path.join(APP, ".complete"))) return;
  const rt = runtimeDir();
  fs.rmSync(APP, { recursive: true, force: true });
  fs.mkdirSync(APP, { recursive: true });
  for (const d of ["pg", "bin"]) fs.cpSync(path.join(rt, d), path.join(APP, d), { recursive: true, verbatimSymlinks: true });
  fs.cpSync(path.join(PKG_DIR, "console"), path.join(APP, "console"), { recursive: true, verbatimSymlinks: true });
  fs.renameSync(path.join(APP, "console", "_modules"), path.join(APP, "console", "node_modules"));
  for (const f of [...fs.readdirSync(PG_BIN).map((b) => path.join(PG_BIN, b)), UV]) fs.chmodSync(f, 0o755);
  fs.writeFileSync(path.join(APP, ".complete"), "");
}
function installServer() {
  if (fs.existsSync(path.join(VENV, ".complete"))) return;
  // uv keeps its Python and its downloads in ~/.memvine/local too, and never uses the system's.
  const env = { ...process.env, UV_PYTHON_INSTALL_DIR: path.join(HOME_DIR, "python"),
    UV_CACHE_DIR: path.join(HOME_DIR, "cache", "uv"), UV_PYTHON_PREFERENCE: "only-managed", UV_NO_CONFIG: "1" };
  fs.rmSync(VENV, { recursive: true, force: true });
  must(UV, ["venv", "-q", "--python", "3.12", VENV], "Getting Python 3.12", { env });
  const wheel = fs.readdirSync(path.join(PKG_DIR, "server")).find((f) => f.endsWith(".whl"));
  must(UV, ["pip", "install", "-q", "--python", path.join(VENV, "bin", "python"),
    "-r", path.join(PKG_DIR, "server", "requirements.txt"), path.join(PKG_DIR, "server", wheel)],
  "Installing the server", { env });
  fs.writeFileSync(path.join(VENV, ".complete"), "");
}
function removeOldVersions() {
  const dir = path.join(HOME_DIR, "app");
  for (const v of fs.readdirSync(dir)) if (v !== VERSION) fs.rmSync(path.join(dir, v), { recursive: true, force: true });
}

// ---------- the `memvine` command: this CLI kept here, and a launcher for it on the PATH ----------
const DEFAULT_HOME = path.join(os.homedir(), ".memvine", "local");
const COMMAND_DIR = path.join(os.homedir(), ".local", "bin");
const COMMAND = path.join(COMMAND_DIR, "memvine");
const COMMAND_MARK = "# Written by npx memvine";
const onPath = (bin) => (process.env.PATH || "").split(path.delimiter).some((d) => d && fs.existsSync(path.join(d, bin)));
/** Keeps a copy of this CLI beside the version it runs (npm's cache is emptied without notice) and
 *  writes ~/.local/bin/memvine to start it, so `memvine status` works without npx. Returns what to
 *  call the command in what is said next. Only the install in the usual folder takes the name: one
 *  in another folder (MEMVINE_LOCAL_DIR) is a second Memvine. A file of that name this did not
 *  write is left alone. */
function installCommand() {
  if (HOME_DIR !== DEFAULT_HOME || process.env.MEMVINE_NO_COMMAND) return "npx memvine";
  try {
    const cli = path.join(APP, "cli");
    if (path.resolve(PKG_DIR) !== cli) {
      fs.rmSync(cli, { recursive: true, force: true });
      for (const part of ["bin", "agents", "server", "package.json"]) {
        fs.cpSync(path.join(PKG_DIR, part), path.join(cli, part), { recursive: true });
      }
    }
    const theirs = fs.existsSync(COMMAND) && !fs.readFileSync(COMMAND, "utf8").includes(COMMAND_MARK);
    if (theirs) { COMMAND_NOTE = `${COMMAND} is another program, so it was left alone: use npx memvine.`; return "npx memvine"; }
    fs.mkdirSync(COMMAND_DIR, { recursive: true });
    fs.writeFileSync(COMMAND, `#!/bin/sh\n${COMMAND_MARK} ${VERSION}: starts the Memvine kept in ${HOME_DIR}.\n` +
      `exec node "${path.join(cli, "bin", "memvine.mjs")}" "$@"\n`, { mode: 0o755 });
    fs.chmodSync(COMMAND, 0o755);
    const reachable = (process.env.PATH || "").split(path.delimiter).includes(COMMAND_DIR);
    if (!reachable) {
      COMMAND_NOTE = `The memvine command is in ${COMMAND_DIR}, which is not on your PATH. To use it, add this to your shell profile:\n  export PATH="$HOME/.local/bin:$PATH"`;
      return "npx memvine";
    }
    return "memvine";
  } catch (e) {
    COMMAND_NOTE = `The memvine command could not be added (${e.message}): use npx memvine.`;
    return "npx memvine";
  }
}
let CMD = "npx memvine";    // what the person types, once installCommand has run
let COMMAND_NOTE = "";

// ---------- the database: its own, on its own port, so a Postgres you already run is untouched ----------
// `stop` uses the Postgres of the version that started it, which may be older than this one.
let PG_BIN_OVERRIDE = "";
const pg = (bin) => path.join(PG_BIN_OVERRIDE || PG_BIN, bin);
const pgRunning = () => fs.existsSync(pg("pg_ctl")) && run(pg("pg_ctl"), ["-D", PG_DATA, "status"]).status === 0;
function startDatabase() {
  if (fs.existsSync(path.join(PG_DATA, "PG_VERSION"))) {
    const v = fs.readFileSync(path.join(PG_DATA, "PG_VERSION"), "utf8").trim();
    if (v !== PG_MAJOR) die(`${PG_DATA} holds a Postgres ${v} database; this Memvine uses Postgres ${PG_MAJOR}. `
      + `Stop whatever runs it, move the folder aside (your old memory stays in it), and run this again.`);
  } else {
    must(pg("initdb"), ["-D", PG_DATA, "-U", "memvine", "--auth=trust", "--encoding=UTF8", "--no-locale"], "Creating the database");
    // Only this machine can connect, which is why it needs no password. TCP only: a socket path
    // under a long home directory can be too long for the system.
    fs.appendFileSync(path.join(PG_DATA, "postgresql.conf"),
      `listen_addresses = 'localhost'\nport = ${PG_PORT}\nunix_socket_directories = ''\n`);
  }
  if (!pgRunning()) {
    const r = run(pg("pg_ctl"), ["-D", PG_DATA, "-l", path.join(LOGS, "postgres.log"), "-w", "start"]);
    if (r.status !== 0) die(`the database did not start; the end of ${path.join(LOGS, "postgres.log")}:${tail(path.join(LOGS, "postgres.log"))}`);
  }
  const conn = ["-h", "localhost", "-p", String(PG_PORT), "-U", "memvine"];
  const has = must(pg("psql"), [...conn, "-d", "postgres", "-tAc", "SELECT 1 FROM pg_database WHERE datname='memvine'"], "Checking the database");
  if (!has.includes("1")) must(pg("createdb"), [...conn, "memvine"], "Creating the memvine database");
}

// ---------- who this is: taken from the machine, never asked ----------
function quiet(cmd, args) {
  try { const r = spawnSync(cmd, args, { encoding: "utf8", timeout: 5000 }); return r.status === 0 ? r.stdout.trim() : ""; }
  catch { return ""; }
}
function person() {
  const user = (() => { try { return os.userInfo().username; } catch { return "you"; } })();
  const name = quiet("git", ["config", "--global", "user.name"]) || (process.platform === "darwin" ? quiet("id", ["-F"]) : "") || user;
  // Memories are attributed to this address; it never leaves this machine.
  const email = quiet("git", ["config", "--global", "user.email"]) || `${user}@localhost`;
  const first = name.trim().split(/\s+/)[0] || user;
  const of = `${first}${/s$/i.test(first) ? "'" : "'s"}`;
  return { name, email, workspace: `${of} workspace`, project: `${of} project` };
}

// ---------- the model ----------
const rl = () => readline.createInterface({ input: process.stdin, output: process.stdout, terminal: true });
function ask(prompt, dflt = "") {
  return new Promise((resolve) => { const r = rl(); r.question(prompt, (a) => { r.close(); resolve(a.trim() || dflt); }); });
}
function askHidden(prompt) {
  return new Promise((resolve) => {
    process.stdout.write(prompt);
    const stdin = process.stdin;
    let value = "";
    stdin.setRawMode(true); stdin.resume(); stdin.setEncoding("utf8");
    const done = (v) => { stdin.setRawMode(false); stdin.pause(); stdin.removeListener("data", onData); process.stdout.write("\n"); resolve(v); };
    const onData = (chunk) => {
      for (const ch of chunk) {
        if (ch === "\r" || ch === "\n") return done(value.trim());
        if (ch === "\u0003") { process.stdout.write("\n"); process.exit(130); }
        if (ch === "\u007f" || ch === "\b") value = value.slice(0, -1);
        else if (ch >= " ") value += ch;
      }
    };
    stdin.on("data", onData);
  });
}
async function check(url, headers) {
  try {
    const r = await fetch(url, { headers, signal: AbortSignal.timeout(15000) });
    return r.status;
  } catch { return 0; }
}
function keyOk(status, who) {
  if (status === 200) { say("  The key works."); return true; }
  if (status === 0) { say(`  Could not reach ${who} to check the key (no network?). Using it anyway.`); return true; }
  say(status === 401 || status === 403 ? `  ${who} did not accept that key.` : `  ${who} answered ${status} to that key.`);
  return false;
}
function hasClaude() { return run("sh", ["-c", "command -v claude"]).status === 0; }

const models = {
  async subscription() {
    if (!hasClaude()) { say("  Claude Code is not installed here: https://claude.com/claude-code, sign in, then choose this again."); return null; }
    if (!/"loggedIn":\s*true/.test(run("claude", ["auth", "status"]).stdout || "")) {
      say("  Claude Code is not signed in. Signing in now:");
      if (spawnSync("claude", ["auth", "login"], { stdio: "inherit" }).status !== 0) return null;
    }
    say("  Using the Claude Code you are signed in to; nothing else to set up.");
    return { name: "your Claude subscription (through Claude Code)", lines: ["MEMVINE_LLM_BACKEND=claude-cli"] };
  },
  async anthropic() {
    for (;;) {
      const key = await askHidden("  Anthropic API key (hidden; Enter alone to go back): ");
      if (!key) return null;
      if (keyOk(await check("https://api.anthropic.com/v1/models", { "x-api-key": key, "anthropic-version": "2023-06-01" }), "Anthropic"))
        return { name: "Anthropic's API", lines: [`ANTHROPIC_API_KEY=${key}`] };
    }
  },
  async openai() {
    say("  (A ChatGPT subscription is not an API key: keys are at platform.openai.com/api-keys.)");
    for (;;) {
      const key = await askHidden("  OpenAI API key (hidden; Enter alone to go back): ");
      if (!key) return null;
      if (!keyOk(await check("https://api.openai.com/v1/models", { Authorization: `Bearer ${key}` }), "OpenAI")) continue;
      const model = await ask("  Model [gpt-5.6]: ", "gpt-5.6");
      say(`  Memvine is built and measured on Claude; on ${model} it works, but its quality is not measured.`);
      return { name: `OpenAI (${model})`, lines: ["MEMVINE_LLM_BACKEND=openai", `MEMVINE_LLM_API_KEY=${key}`, `MEMVINE_LLM_MODEL=${model}`] };
    }
  },
  async openrouter() {
    for (;;) {
      const key = await askHidden("  OpenRouter API key (hidden; Enter alone to go back): ");
      if (!key) return null;
      if (!keyOk(await check("https://openrouter.ai/api/v1/key", { Authorization: `Bearer ${key}` }), "OpenRouter")) continue;
      // Through OpenRouter, the Claude models Memvine is measured on.
      return { name: "OpenRouter (Claude Sonnet and Haiku)", lines: ["MEMVINE_LLM_BACKEND=openai",
        "MEMVINE_LLM_BASE_URL=https://openrouter.ai/api/v1", `MEMVINE_LLM_API_KEY=${key}`,
        "MEMVINE_LLM_MODEL=anthropic/claude-sonnet-5.5", "MEMVINE_LLM_MODEL_FAST=anthropic/claude-haiku-5.5"] };
    }
  },
};
async function chooseModel() {
  for (;;) {
    say("\nMemvine uses a language model to turn your sessions into memory. Which do you have?");
    say("  1) A Claude subscription (uses the Claude Code you are signed in to)");
    say("  2) An Anthropic API key");
    say("  3) An OpenAI API key");
    say("  4) An OpenRouter API key");
    say("  5) None for now: try the sample memory, choose later with npx memvine model");
    const answer = await ask("Choose 1-5 [1]: ", "1");
    const pick = { 1: "subscription", 2: "anthropic", 3: "openai", 4: "openrouter" }[answer];
    if (pick) { const m = await models[pick](); if (m) return m; continue; }
    if (answer === "5") return { name: "none", lines: [] };
    say("  Type a number from 1 to 5.");
  }
}
async function setModel(mode) {
  if (!fs.existsSync(ENV_FILE)) {
    writePrivate(ENV_FILE, [
      "# Written by npx memvine. Holds keys: keep it private.",
      `MEMVINE_DATABASE_URL=postgresql://memvine@localhost:${PG_PORT}/memvine`,
      `MEMVINE_MANAGEMENT_KEY=mv_mk_${randomBytes(24).toString("hex")}`,
      "MEMVINE_SIGNUP=invite", ""].join("\n"));
  }
  const text = fs.readFileSync(ENV_FILE, "utf8");
  if (mode !== "model" && /^# model:/m.test(text)) return false;
  step("Choosing the model");
  let m = { name: "none", lines: [] };
  if (process.stdin.isTTY) m = await chooseModel();
  else if (mode === "model") die("npx memvine model asks questions: run it in a terminal.");
  const kept = text.split("\n").filter((l) => l && !/^(# model:|ANTHROPIC_API_KEY=|MEMVINE_LLM_[A-Z_]*=)/.test(l));
  writePrivate(ENV_FILE, [...kept, `# model: ${m.name}`, ...m.lines, ""].join("\n"));
  say(m.name === "none" ? "No model for now." : `Memvine will use ${m.name}.`);
  return true;
}

// ---------- start and stop ----------
function startDetached(name, cmd, args, opts) {
  const log = fs.openSync(path.join(LOGS, `${name}.log`), "a");
  const child = spawn(cmd, args, { ...opts, detached: true, stdio: ["ignore", log, log] });
  child.unref();
  fs.writeFileSync(pidFile(name), String(child.pid));
}
async function stopProcess(name) {
  const pid = alive(name);
  if (pid) {
    try { process.kill(pid); } catch { /* already gone */ }
    for (let i = 0; i < 50 && alive(name); i++) await sleep(100);
    say(`Stopped the ${name}.`);
  }
  fs.rmSync(pidFile(name), { force: true });
}
async function stopAll() {
  await stopProcess("console");
  await stopProcess("server");
  if (pgRunning()) { run(pg("pg_ctl"), ["-D", PG_DATA, "stop", "-m", "fast"]); say("Stopped the database."); }
}
async function startServer(restart) {
  if (restart) await stopProcess("server");
  if (!alive("server")) {
    if (!(await portFree(API_PORT))) die(`port ${API_PORT} is in use by something else. Run with MEMVINE_API_PORT=<another port>.`);
    startDetached("server", SERVER_BIN, ["serve", "--host", "127.0.0.1", "--port", String(API_PORT)],
      { env: serverEnv(), cwd: HOME_DIR });
  }
  // The first start downloads the embedding model (about 65 MB), so it gets a few minutes.
  for (let i = 0; ; i++) {
    try { if ((await fetch(`http://127.0.0.1:${API_PORT}/health`)).ok) break; } catch { /* not yet */ }
    if (!alive("server")) die(`the server stopped; the end of ${path.join(LOGS, "server.log")}:${tail(path.join(LOGS, "server.log"))}`);
    if (i > 300) die(`the server did not start; see ${path.join(LOGS, "server.log")}`);
    await sleep(1000);
  }
  say(`Server: ${API_URL}`);
}
async function startConsole() {
  if (!alive("console")) {
    if (!(await portFree(CONSOLE_PORT))) die(`port ${CONSOLE_PORT} is in use by something else. Run with MEMVINE_CONSOLE_PORT=<another port>.`);
    startDetached("console", process.execPath, [path.join(APP, "console", "server.js")], {
      cwd: path.join(APP, "console"),
      // The sign-in page is served by proxying to localhost:<port>; Node 18 resolves localhost to
      // ::1 first on many Linux systems, where nothing listens, and every page fails with a 500.
      env: { ...process.env, PORT: String(CONSOLE_PORT), HOSTNAME: "127.0.0.1",
        NODE_OPTIONS: `${process.env.NODE_OPTIONS ?? ""} --dns-result-order=ipv4first`.trim(),
        MEMVINE_API_URL: `http://127.0.0.1:${API_PORT}`, MEMVINE_INSECURE_COOKIES: "1", MEMVINE_LOCAL_SIGNIN: SIGNIN_FILE },
    });
  }
  for (let i = 0; i < 60; i++) {
    let status = 0;
    try { status = (await fetch(`http://127.0.0.1:${CONSOLE_PORT}/`, { redirect: "manual" })).status; } catch { /* not yet */ }
    if (status >= 500) die(`the console answers with an error (${status}); the end of ${path.join(LOGS, "console.log")}:${tail(path.join(LOGS, "console.log"))}`);
    if (status) break;
    if (!alive("console")) die(`the console stopped; the end of ${path.join(LOGS, "console.log")}:${tail(path.join(LOGS, "console.log"))}`);
    await sleep(500);
  }
  say(`Console: ${CONSOLE_URL}`);
}
// ---------- the workspace: made once, its keys kept in a file and never shown ----------
const SETUP_FILE = path.join(HOME_DIR, "setup.json");
// The console reads this to sign the person in from a link (console/app/local-signin).
const SIGNIN_FILE = path.join(HOME_DIR, "signin.json");
/** What setup made here: the keys, the workspace and the sample's answer. A folder set up by 0.4
 *  has them in quickstart.txt, as the text it printed. */
function setup() {
  try { return JSON.parse(fs.readFileSync(SETUP_FILE, "utf8")); } catch { /* not this way */ }
  try {
    const old = fs.readFileSync(path.join(HOME_DIR, "quickstart.txt"), "utf8");
    const key = (prefix) => (old.match(new RegExp(`${prefix}[\\w-]+`)) || [""])[0];
    if (key("mv_mk_")) {
      // Kept where this version says the keys are, so that is true for an older install too.
      const made = { org_key: key("mv_mk_"), project_key: key("mv_sk_"), workspace: "", project: "My project" };
      writePrivate(SETUP_FILE, JSON.stringify(made, null, 2) + "\n");
      return made;
    }
  } catch { /* not set up yet */ }
  return null;
}
function firstRun() {
  if (setup()) return false;
  const who = person();
  const out = must(SERVER_BIN, ["quickstart", "--server", `http://127.0.0.1:${API_PORT}`, "--api-url", API_URL,
    // No setup file: no setup here ever finished, so nobody holds its keys. If an earlier attempt
    // stopped partway, what it left is replaced instead of blocking this one.
    "--console-url", CONSOLE_URL, "--unfinished", "--org", who.workspace, "--project", who.project, "--email", who.email, "--json"],
  "Setting up your workspace", { env: serverEnv() });
  const made = JSON.parse(out.trim().split("\n").pop());
  writePrivate(SETUP_FILE, JSON.stringify({ ...made, workspace: who.workspace, email: who.email }, null, 2) + "\n");
  say("");
  say(`Your workspace is "${who.workspace}", with a project of your own, "${made.project}", in it.`);
  say(`\nThe project "${made.sample}" holds a small sample memory. Asked "${made.question}", recall answers:\n`);
  say((made.briefing.trim() || "(recall served nothing)").split("\n").map((l) => `   | ${l}`.trimEnd()).join("\n"));
  return true;
}
/** A link that opens the console signed in: good once, for ten minutes. */
function signInLink(first) {
  const made = setup();
  if (!made || !made.org_key) return "";
  const code = randomBytes(32).toString("base64url");
  // The first time, the console opens on the person's own project rather than the sample; later
  // it opens where they last were.
  const project = first && made.project_slug ? made.project_slug : undefined;
  writePrivate(SIGNIN_FILE, JSON.stringify({ code, key: made.org_key, project, expires: Date.now() + 10 * 60 * 1000 }));
  return `${CONSOLE_URL}/local-signin?code=${code}`;
}
function openConsole(first = false) {
  const link = signInLink(first);
  if (!link) return say(`Console: ${CONSOLE_URL}`);
  const opener = process.platform === "darwin" ? "open" : "xdg-open";
  const shown = process.stdout.isTTY && !process.env.MEMVINE_NO_OPEN && onPath(opener);
  if (shown) spawn(opener, [link], { stdio: "ignore", detached: true }).on("error", () => {}).unref();
  say(shown ? `Opening the console in your browser, signed in: ${CONSOLE_URL}` : "The console, signed in (this link works once, for ten minutes):");
  if (!shown) say(`  ${link}`);
}
function running() {
  say("");
  say("Memvine is running.");
  // Said from what is true now: a model can be chosen after the first run.
  if (["", "none"].includes(modelName())) {
    say("No model is chosen yet. The sample works without one. A session of your own is stored and");
    say(`waits: it becomes memory once you ${MODEL_STEP}.`);
  }
  say(`  ${CMD} open     the console, signed in`);
  say(`  ${CMD} connect  connect Claude Code or Codex`);
  say(`  ${CMD} status   what is running`);
  say(`  ${CMD} stop     stop it (your memory stays); ${CMD} starts it again`);
  if (COMMAND_NOTE) say(COMMAND_NOTE);
  say(`Keys, for scripts: ${SETUP_FILE}. Logs: ${LOGS}.`);
}

// ---------- your agents: found on this machine, connected to your own project ----------
const AGENTS = [
  { id: "claude", name: "Claude Code", bin: "claude", connect: connectClaude },
  { id: "codex", name: "Codex", bin: "codex", connect: connectCodex },
];
const lastLines = (r, n = 3) => (r.stderr || r.stdout || "").trim().split("\n").slice(-n).map((l) => "    | " + l).join("\n");
function agentRun(cmd, args) {
  try { return spawnSync(cmd, args, { encoding: "utf8", timeout: 180000 }); }
  catch (e) { return { status: 1, stderr: String(e.message || e), stdout: "" }; }
}
function connectClaude() {
  if (!/memvine@memvine/.test(agentRun("claude", ["plugin", "list"]).stdout || "")) {
    const added = agentRun("claude", ["plugin", "marketplace", "add", "memvine/memvine"]);
    // "already" covers a marketplace added before; the install below says if it is unusable.
    if (added.status !== 0 && !/already/i.test(added.stderr + added.stdout)) return { ok: false, why: lastLines(added) };
    const installed = agentRun("claude", ["plugin", "install", "memvine@memvine"]);
    if (installed.status !== 0) return { ok: false, why: lastLines(installed) };
  }
  return { ok: true, note: "Sessions you start from now on are remembered." };
}
function connectCodex() {
  // With no key given it uses the connection just saved, registers the MCP server and adds the hooks.
  const r = agentRun(process.execPath, [path.join(AGENTS_DIR, "bin", "memvine-codex.mjs"), "install"]);
  if (r.status !== 0) return { ok: false, why: lastLines(r) };
  return { ok: true, note: "One step left, which Codex asks of every new hook: start codex, type /hooks, and trust the five memvine hooks." };
}
/** The key of the person's own project, as setup printed it. */
const projectKey = () => (setup() || {}).project_key || "";
async function chooseAgents(found) {
  if (!process.stdin.isTTY) return null;   // nobody to ask: nothing is connected unasked
  say("Memvine remembers your sessions in the agents you connect (kept on this machine).");
  const options = found.map((a) => ({ label: a.name, agents: [a] }));
  if (found.length > 1) options.push({ label: found.length === 2 ? "Both" : "All of them", agents: found });
  options.push({ label: "None for now: connect later with npx memvine connect", agents: [] });
  options.forEach((o, i) => say(`  ${i + 1}) ${o.label}`));
  const dflt = options.length - 1;   // every agent found
  for (;;) {
    const n = Number(await ask(`Choose 1-${options.length} [${dflt}]: `, String(dflt)));
    if (Number.isInteger(n) && n >= 1 && n <= options.length) return options[n - 1].agents;
  }
}
async function connectAgents() {
  step("Connecting your agents");
  const key = projectKey();
  if (!key) return say(`Your project's key is not in ${SETUP_FILE}, so there is nothing to connect with.`);
  const found = AGENTS.filter((a) => onPath(a.bin));
  const byHand = `connect one by hand: https://github.com/memvine/memvine#2-connect-an-agent`;
  if (!found.length) return say(`Neither Claude Code nor Codex is installed here. Once one is, run npx memvine connect (or ${byHand}).`);
  // A connection to another Memvine (a team's, the hosted one) is the person's: it is not replaced.
  let saved = {};
  try { saved = JSON.parse(fs.readFileSync(CONNECTION, "utf8")); } catch { /* none yet */ }
  if (saved.apiKey && saved.apiUrl && saved.apiUrl !== API_URL && !process.argv.includes("--replace")) {
    return say(`This machine is already connected to ${saved.apiUrl}, so it was left as it is.\nTo point your agents at this Memvine instead: npx memvine connect --replace`);
  }
  const chosen = await chooseAgents(found);
  if (chosen === null) return say(`Found ${found.map((a) => a.name).join(" and ")}. To connect: npx memvine connect`);
  if (!chosen.length) return say("Nothing connected. Your sessions are not remembered until you run npx memvine connect.");
  const who = person();
  const saving = agentRun(process.execPath, [path.join(AGENTS_DIR, "lib", "memvine-hook.mjs"), "connect", key, who.email, API_URL]);
  if (saving.status !== 0 || !/^Connected/m.test(saving.stdout || "")) {
    return say(`Could not save the connection:\n${lastLines(saving)}\nTry again with npx memvine connect.`);
  }
  for (const agent of chosen) {
    const r = agent.connect();
    say(r.ok ? `  ${agent.name}: connected. ${r.note}` : `  ${agent.name}: not connected.\n${r.why}\n    Try again with npx memvine connect, or ${byHand}`);
  }
  say(`Their sessions go to your own project, as ${who.email}.`);
}

async function main() {
  const arg = process.argv[2] || "";
  const mode = { "": "start", start: "start", model: "model", "--model": "model", stop: "stop", status: "status", connect: "connect", open: "open" }[arg];
  if (arg === "-h" || arg === "--help" || arg === "help") {
    say("npx memvine          set up and start Memvine (asks which model the first time)");
    say("npx memvine model    choose the model again");
    say("npx memvine connect  connect your agents (Claude Code, Codex) to your project");
    say("npx memvine open     open the console, signed in");
    say("npx memvine status   what is running, and where");
    say("npx memvine stop     stop Memvine (your memory stays)");
    say(`\nEverything is kept in ${HOME_DIR}.`);
    return;
  }
  if (!mode) die(`unknown command ${arg} (npx memvine, npx memvine model, npx memvine connect, npx memvine open, npx memvine status or npx memvine stop)`);
  fs.mkdirSync(LOGS, { recursive: true });
  fs.chmodSync(HOME_DIR, 0o700);

  const ranVersion = (() => { try { return fs.readFileSync(path.join(HOME_DIR, "version"), "utf8").trim(); } catch { return ""; } })();
  if (mode === "stop") {
    // Stop with the version that started it: its Postgres is the one that knows the data.
    const app = path.join(HOME_DIR, "app", ranVersion || VERSION, "pg", "bin");
    if (fs.existsSync(app)) PG_BIN_OVERRIDE = app;
    await stopAll();
    return;
  }
  if (mode === "status") {
    say(`Memvine ${ranVersion || "(not set up yet)"} in ${HOME_DIR}`);
    say(`  database: ${pgRunning() ? `running on port ${PG_PORT}` : "stopped"}`);
    say(`  server:   ${alive("server") ? API_URL : "stopped"}`);
    say(`  console:  ${alive("console") ? CONSOLE_URL : "stopped"}`);
    const env = readEnv();
    say(`  model:    ${modelName() || "not chosen"}${env.MEMVINE_LLM_MODEL ? ` (${env.MEMVINE_LLM_MODEL})` : ""}`);
    return;
  }

  // A newer version takes over from an older one that is still running.
  if (ranVersion && ranVersion !== VERSION && (alive("server") || alive("console"))) {
    step(`Stopping Memvine ${ranVersion} to start ${VERSION}`);
    const app = path.join(HOME_DIR, "app", ranVersion, "pg", "bin");
    if (fs.existsSync(app)) PG_BIN_OVERRIDE = app;
    await stopAll();
    PG_BIN_OVERRIDE = "";
  }

  step(`Setting up Memvine ${VERSION} (the first time takes a few minutes)`);
  unpack();
  installServer();
  CMD = installCommand();
  say("Database, server and console are here.");

  step("Starting the database");
  startDatabase();
  say(`Database ready on port ${PG_PORT}.`);

  const changed = await setModel(mode);

  step("Starting Memvine");
  await startServer(changed);
  await startConsole();
  fs.writeFileSync(path.join(HOME_DIR, "version"), VERSION);
  removeOldVersions();
  const fresh = firstRun();
  // Asked once, when the workspace is made; npx memvine connect asks again whenever wanted.
  if (fresh || mode === "connect") await connectAgents();
  running();
  // The first time, and when asked: the console opens signed in, with no key to paste.
  if (fresh || mode === "open") { say(""); openConsole(fresh); }
}

main().catch((e) => {
  if (e instanceof Stop) { process.stderr.write(`memvine: ${e.message}\n`); process.exit(1); }
  throw e;
});
