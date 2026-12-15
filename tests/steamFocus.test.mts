import assert from "node:assert/strict";
import { test } from "node:test";
import { observeSteamFocus } from "../src/steamFocus.ts";

test("only Steam focus changes are reported and unsubscribe cleanly", () => {
  let callback: (event: { focusedApp?: { appid?: number } }) => void = () => {};
  let registered = true;
  const observed: boolean[] = [];
  const stop = observeSteamFocus((value) => observed.push(value), {
    System: { UI: { RegisterForFocusChangeEvents: (next) => {
      callback = next;
      return { unregister: () => { registered = false; } };
    } } },
  });
  callback({ focusedApp: { appid: 123 } });
  callback({ focusedApp: { appid: 123 } });
  callback({ focusedApp: { appid: 769 } });
  callback({ focusedApp: { appid: 769 } });
  callback({ focusedApp: { appid: 123 } });
  assert.deepEqual(observed, [false, true, false]);
  stop();
  assert.equal(registered, false);
});
