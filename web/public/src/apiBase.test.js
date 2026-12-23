import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { apiUrl, configuredApiBase } from "./apiBase.js";
import { mediaResourceUrl } from "./pages/reviewMoments.js";

test("empty API base keeps same-origin paths", () => {
  assert.equal(configuredApiBase({}), "");
  assert.equal(configuredApiBase({ VITE_API_BASE: "" }), "");
  assert.equal(apiUrl("/api/config", ""), "/api/config");
});

test("GET POST and PUT paths join a configured base", () => {
  const base = "https://api.example.test";
  assert.equal(apiUrl("/api/config", base), "https://api.example.test/api/config");
  assert.equal(apiUrl("/api/submissions", `${base}/`), "https://api.example.test/api/submissions");
  assert.equal(
    apiUrl("/api/admin/price", base),
    "https://api.example.test/api/admin/price",
  );
});

test("query parameters stay on the resolved path", () => {
  assert.equal(
    apiUrl("/api/submissions/tok?locale=ja", "https://api.example.test"),
    "https://api.example.test/api/submissions/tok?locale=ja",
  );
});

test("absolute upload URLs are never rewritten", () => {
  const grant = "https://r2.example.test/bucket/object?X-Amz-Signature=abc";
  assert.equal(apiUrl(grant, "https://api.example.test"), grant);
  assert.equal(apiUrl("/api/dev-upload/grant-1", ""), "/api/dev-upload/grant-1");
  const source = readFileSync(new URL("./api.js", import.meta.url), "utf8");
  assert.match(source, /fetch\(upload\.url,/);
  assert.equal(source.includes("apiUrl(upload.url)"), false);
});

test("same-origin API paths stay relative so session cookies remain same-origin", () => {
  assert.equal(apiUrl("/api/me", ""), "/api/me");
  assert.equal(apiUrl("/api/auth/login", ""), "/api/auth/login");
});

test("media URLs use the API base and keep the one-shot refresh query", () => {
  assert.equal(
    mediaResourceUrl("/api/submissions/tok", 0, "clip", 0),
    "/api/submissions/tok/moments/0/clip",
  );
  assert.equal(
    mediaResourceUrl("/api/submissions/tok", 0, "frame", 1),
    "/api/submissions/tok/moments/0/frame?refresh=1",
  );
  assert.equal(
    apiUrl(mediaResourceUrl("/api/me/submissions/abc", 2, "clip", 1), "https://api.example.test"),
    "https://api.example.test/api/me/submissions/abc/moments/2/clip?refresh=1",
  );
});
