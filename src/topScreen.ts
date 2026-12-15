import { Navigation } from "@decky/ui";
import { bottomOnlyActive } from "./backend";

type LifetimeEvent = { bRunning?: boolean };
type Subscription = { unregister(): void };
type LifetimeClient = {
  GameSessions?: { RegisterForAppLifetimeNotifications?(callback: (event: LifetimeEvent) => void): Subscription };
};

const CHECK_ATTEMPTS = 120;
const CHECK_INTERVAL_MS = 500;
const HOME_PATH = "/library/home";

// Bottom-only launches show nothing on the top screen, so send it back to the Steam home page.
export function watchBottomOnlyLaunch(client: LifetimeClient = window.SteamClient) {
  let disposed = false;
  const returnHome = async () => {
    for (let attempt = 0; attempt < CHECK_ATTEMPTS && !disposed; attempt++) {
      try {
        if (await bottomOnlyActive()) {
          Navigation.Navigate(HOME_PATH);
          return;
        }
      } catch (error) {
        console.warn("Waydroid bottom screen check failed", error);
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, CHECK_INTERVAL_MS));
    }
  };
  const subscription = client.GameSessions?.RegisterForAppLifetimeNotifications?.((event) => {
    if (event.bRunning) void returnHome();
  });
  if (!subscription) console.warn("Steam app lifetime notifications are unavailable");
  return () => { disposed = true; subscription?.unregister(); };
}
