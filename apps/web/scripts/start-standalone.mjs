import { cpSync } from "node:fs";

const distDir = process.env.SYNAPSEX_E2E === "1" ? ".next-e2e" : ".next";
const serverDirectory = new URL(`../${distDir}/standalone/apps/web/`, import.meta.url);

// Next.js traces runtime files for a standalone build, then serves static
// assets from the directory beside server.js.
cpSync(
  new URL(`../${distDir}/static/`, import.meta.url),
  new URL(`${distDir}/static/`, serverDirectory),
  { recursive: true },
);

process.env.HOSTNAME ??= "127.0.0.1";
cpSync(new URL("../public/", import.meta.url), new URL("public/", serverDirectory), { recursive: true });
await import(new URL("server.js", serverDirectory).href);
