import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import { createHash } from "node:crypto";

export function applyCsp(html, api, devPort) {
  const hashes = [...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)]
    .filter(
      ([, attributes, body]) => !/\bsrc\s*=/.test(attributes) && body.trim(),
    )
    .map(
      ([, , body]) =>
        `'sha256-${createHash("sha256").update(body).digest("base64")}'`,
    );
  const sockets = devPort
    ? ` ws://localhost:${devPort} ws://127.0.0.1:${devPort}`
    : "";
  html = html
    .replace("script-src 'self'", `script-src 'self' ${hashes.join(" ")}`)
    .replace("connect-src 'self'", `connect-src 'self' ${api}${sockets}`);
  // Apply policy before Vite's trusted development preamble, which is allowed by hash.
  const meta = html.match(
    /<meta\b(?=[^>]*http-equiv=["']Content-Security-Policy["'])[^>]*>/i,
  )?.[0];
  return meta
    ? html.replace(meta, "").replace(/<head>/i, `<head>\n${meta}`)
    : html;
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  const api = new URL(env.VITE_API_BASE_URL || "http://localhost:8000").origin;
  return {
    plugins: [
      react(),
      {
        name: "configured-api-csp",
        transformIndexHtml: {
          order: "post",
          handler: (html, context) =>
            applyCsp(html, api, context.server?.config.server.port),
        },
      },
    ],
    test: {
      environment: "jsdom",
      setupFiles: "./tests/setup.js",
      css: false,
      include: ["tests/**/*.test.{js,jsx}"],
    },
  };
});
