import { cpSync } from "node:fs";

const serverDirectory = new URL("../.next/standalone/apps/web/", import.meta.url);

// Next.js traces runtime files for a standalone build, then serves static
// assets from the directory beside server.js.
cpSync(new URL("../.next/static/", import.meta.url), new URL(".next/static/", serverDirectory), {
  recursive: true,
});

process.env.HOSTNAME ??= "127.0.0.1";
await import(new URL("server.js", serverDirectory).href);
