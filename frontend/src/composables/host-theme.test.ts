import assert from "node:assert/strict";
import { setImmediate } from "node:timers/promises";
import test from "node:test";
import { followFnTheme } from "./host-theme.ts";

test("reads the fnOS appearance and follows its theme events", async () => {
  const results: string[] = [];
  let listener: ((mode: unknown) => void) | undefined;
  const sdk = {
    isWeb: true,
    isStandaloneWeb: false,
    ready: async () => {},
    getPlatformConfig: async () => ({ theme: "light" as const }),
    $on: async (event: string, handler: (mode: unknown) => void) => {
      assert.equal(event, "os/theme");
      listener = handler;
    },
    $off: async (event: string, handler: (mode: unknown) => void) => {
      assert.equal(event, "os/theme");
      assert.equal(handler, listener);
    }
  };
  const stop = followFnTheme(sdk, (mode) => results.push(mode));
  await setImmediate();
  assert.ok(listener);
  listener("dark");
  listener("unknown");
  stop();
  listener("light");
  assert.deepEqual(results, ["light", "dark"]);
});

test("standalone pages can use the browser appearance without a host call", async () => {
  const sdk = {
    isWeb: true,
    isStandaloneWeb: true,
    ready: async () => {},
    getPlatformConfig: async () => { throw new Error("Unexpected host call"); },
    $on: async () => {},
    $off: async () => {}
  };
  const received: string[] = [];
  const stop = followFnTheme(sdk, (mode) => received.push(mode));
  await setImmediate();
  stop();
  assert.deepEqual(received, []);
});
