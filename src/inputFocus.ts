import { setInputPaused } from "./backend";
import { observeSteamFocus } from "./steamFocus";

export function watchInputFocus() {
  let current = false;
  let busy = false;
  let disposed = false;
  let sent: boolean | undefined;
  const sync = async () => {
    if (busy) return;
    busy = true;
    try {
      while (!disposed && sent !== current) {
        const value = current;
        try {
          await setInputPaused(value);
          sent = value;
        } catch (error) {
          console.warn("Waydroid input focus synchronization failed", error);
          break;
        }
      }
    } finally {
      busy = false;
    }
  };
  const stop = observeSteamFocus((focused) => { current = focused; void sync(); });
  return () => {
    disposed = true;
    stop();
    // Hand the controller back to Android when the plugin goes away.
    void setInputPaused(false).catch(() => undefined);
  };
}
