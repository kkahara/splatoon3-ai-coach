import assert from "node:assert/strict";
import test from "node:test";
import { mockModeEnabled } from "./enable.js";

test("mock mode stays off unless development and VITE_USE_MSW=1", () => {
  assert.equal(mockModeEnabled({ DEV: true, VITE_USE_MSW: "1" }), true);
  assert.equal(mockModeEnabled({ DEV: true, VITE_USE_MSW: "0" }), false);
  assert.equal(mockModeEnabled({ DEV: false, VITE_USE_MSW: "1" }), false);
  assert.equal(mockModeEnabled({ DEV: true }), false);
});
