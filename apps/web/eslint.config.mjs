import { defineConfig, globalIgnores } from "eslint/config";
import coreWebVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";

export default defineConfig([
  ...coreWebVitals,
  ...nextTypescript,
  globalIgnores([".next/**", ".next-e2e/**", "next-env.d.ts", "playwright-report/**", "test-results/**"]),
]);
