// Steam's own app id, reported as the focused app while a Steam panel is open.
const STEAM_APP_ID = 769;

type Subscription = { unregister(): void };
type FocusEvent = { focusedApp?: { appid?: number } };
type FocusClient = {
  System?: { UI?: { RegisterForFocusChangeEvents?(callback: (event: FocusEvent) => void): Subscription } };
};

export function observeSteamFocus(changed: (steamFocused: boolean) => void, client: FocusClient = window.SteamClient) {
  let previous: boolean | undefined;
  const subscription = client.System?.UI?.RegisterForFocusChangeEvents?.((event) => {
    const focused = event.focusedApp?.appid === STEAM_APP_ID;
    if (focused === previous) return;
    previous = focused;
    changed(focused);
  });
  if (!subscription) console.warn("Steam focus change notifications are unavailable");
  return () => subscription?.unregister();
}
