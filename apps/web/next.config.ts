import { fileURLToPath } from "node:url";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Keep the browser test build separate from the development and normal build output.
  distDir: process.env.SYNAPSEX_E2E === "1" ? ".next-e2e" : ".next",
  output: "standalone",
  outputFileTracingRoot: fileURLToPath(new URL("../../", import.meta.url)),
  poweredByHeader: false,

  // Standalone builds capture this rewrite at build time. Playwright builds
  // its own copy so browser requests reach the test API on its dedicated port.
  // Docker routes the same path directly to the API through Nginx.
  async rewrites() {
    return [
      {
        source: "/api/v1/:path*",
        destination: `http://127.0.0.1:${process.env.SYNAPSEX_API_PORT ?? "8000"}/api/v1/:path*`,
      },
    ];
  },
};

export default nextConfig;
