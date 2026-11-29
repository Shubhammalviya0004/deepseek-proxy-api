// @vitest-environment node
import { createHash } from "node:crypto";
import { expect, it } from "vitest";
import { applyCsp } from "../vite.config";

it("allows only exact trusted inline development scripts and applies CSP first", () => {
  const preamble = 'import "/@react-refresh";';
  const input = `<html><head><script type="module">${preamble}</script><meta http-equiv="Content-Security-Policy" content="script-src 'self'; connect-src 'self';"></head></html>`;
  const result = applyCsp(input, "http://localhost:8000", 5174);
  const hash = createHash("sha256").update(preamble).digest("base64");
  expect(result).toContain(`'sha256-${hash}'`);
  expect(result).not.toContain("unsafe-inline");
  expect(result).toContain("ws://localhost:5174");
  expect(result.indexOf("Content-Security-Policy")).toBeLessThan(
    result.indexOf("<script"),
  );
});

it("adds no inline script allowance or HMR origin to production-only HTML", () => {
  const input = `<head><meta http-equiv="Content-Security-Policy" content="script-src 'self'; connect-src 'self';"><script src="/assets/app.js"></script></head>`;
  const result = applyCsp(input, "https://api.example.com");
  expect(result).not.toContain("sha256-");
  expect(result).not.toContain("ws://");
  expect(result).toContain("https://api.example.com");
});
