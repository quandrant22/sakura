import { execSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

// React Refresh в dev вставляет inline-скрипт и ходит на ws dev-сервера.
// Ослабляем CSP только для `vite serve`; сборка остаётся со строгой политикой.
const devCsp = (): Plugin => ({
  name: "sakura-dev-csp",
  apply: "serve",
  transformIndexHtml: (html) =>
    html
      .replace("script-src 'self'", "script-src 'self' 'unsafe-inline'")
      .replace("connect-src 'self'", "connect-src 'self' ws://127.0.0.1:5173"),
});

function resolveAppVersion(): string {
  const repoRoot = path.resolve(import.meta.dirname, "..", "..");
  let base = "2.0.0";
  const verFile = path.join(repoRoot, "VERSION");
  if (existsSync(verFile)) {
    const raw = readFileSync(verFile, "utf-8").trim().replace(/^v/, "");
    if (raw) base = raw;
  }
  try {
    const sha = execSync("git rev-parse --short HEAD", { cwd: repoRoot, stdio: ["ignore", "pipe", "ignore"] }).toString().trim();
    if (sha) {
      try {
        const tag = execSync("git describe --tags --abbrev=0", { cwd: repoRoot, stdio: ["ignore", "pipe", "ignore"] }).toString().trim();
        if (tag) {
          const semver = tag.replace(/^v/, "");
          const ahead = Number(execSync(`git rev-list --count ${tag}..HEAD`, { cwd: repoRoot, stdio: ["ignore", "pipe", "ignore"] }).toString().trim()) || 0;
          return ahead === 0 ? semver : `${semver}+${ahead}.g${sha}`;
        }
      } catch {
        // тегов нет — считаем коммиты от корня
      }
      const total = Number(execSync("git rev-list --count HEAD", { cwd: repoRoot, stdio: ["ignore", "pipe", "ignore"] }).toString().trim()) || 0;
      return total > 0 ? `${base}+${total}.g${sha}` : `${base}+g${sha}`;
    }
  } catch {
    // релиз без git
  }
  return base;
}

const APP_VERSION = resolveAppVersion();

export default defineConfig({
  plugins: [react(), devCsp()],
  define: { __APP_VERSION__: JSON.stringify(APP_VERSION) },
  // Electron грузит dist/index.html через file:// — пути должны быть относительными.
  base: "./",
  // Демо-данные берутся из фикстур мок-сервера (desktop/tools/fixtures) — вне папки ui.
  // Явно IPv4: иначе Vite слушает только ::1, а wait-on в npm run dev ждёт 127.0.0.1 вечно.
  server: { host: "127.0.0.1", port: 5173, strictPort: true, fs: { allow: [".."] } },
  build: { outDir: "dist", emptyOutDir: true },
  test: { environment: "jsdom", pool: "threads", setupFiles: ["./src/test-setup.ts"] },
});
