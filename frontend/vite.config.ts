import { defineConfig } from "vitest/config";

// The dev server forwards /api to the FastAPI backend (API_URL overrides the default), so the browser sees one origin (no CORS needed).
export default defineConfig({
  oxc: { jsx: { runtime: "automatic" } }, // JSX is compiled by Vite's built-in compiler (no React plugin)
  server: { port: 5173, proxy: { "/api": process.env.API_URL ?? "http://127.0.0.1:8000" } },
  test: { environment: "node", include: ["tests/**/*.test.{ts,tsx}"] },
});
