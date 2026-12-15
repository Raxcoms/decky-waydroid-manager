import { setBottomScreenApp, setBottomScreenContainer, getStatus, listApps, installGapps, startService, stopService, restartService, uninstallApp, getWaydroidShortcut, getAppShortcut, removeShortcutRecord, setAutoAddApps, setSecondScreenContainer, setSecondScreenApp, setCompanionApp, pendingAutoShortcuts, legacyShortcuts, removeWaydroidImage, installPackage, type Status, type AndroidApp } from "./backend";
import { addToSteam, removeFromSteam, launchSteamShortcut, requireSteamAccount, retrySteamShortcutRemovals, updateSteamShortcut } from "./steam";
import { definePlugin, FileSelectionType, openFilePicker, toaster, useQuickAccessVisible } from "@decky/api";
import {
  ButtonItem,
  Field,
  Focusable,
  Menu,
  MenuItem,
  PanelSection,
  PanelSectionRow,
  ToggleField,
  showContextMenu,
  showModal,
  staticClasses,
  type MenuProps,
} from "@decky/ui";
import { useCallback, useEffect, useRef, useState, type ReactElement, type Ref } from "react";
import { t } from "./i18n";
import { watchRuntime } from "./runtime";
import { watchInputFocus } from "./inputFocus";
import { watchBottomOnlyLaunch } from "./topScreen";
import { watchShortcutArtwork } from "./artwork";
import { operationError } from "./errors";
import { currentSteamAccount, liveShortcutIds } from "./library";
import { PackageOperationModal } from "./PackageOperationModal";
import { ImageOperationModal } from "./ImageOperationModal";
import { CompanionAppModal } from "./CompanionAppModal";
import { AppListState } from "./panelState";

function AndroidRobotIcon() {
  return (
    <svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-label={t("androidRobot")}>
      <path d="M6 14a6 6 0 0 1 12 0Z" />
      <path d="m8.5 8-1.4-2M15.5 8l1.4-2" />
      <circle cx="9.5" cy="11" r=".8" fill="currentColor" stroke="none" />
      <circle cx="14.5" cy="11" r=".8" fill="currentColor" stroke="none" />
    </svg>
  );
}

function SectionDivider() {
  return <hr aria-hidden="true" style={{ border: 0, borderBlockStart: "1px solid #ffffff1a", margin: "-8px 0 12px" }} />;
}

const autoAddFailures = new Set<string>();
const libraryListeners = new Set<() => void>();
let cachedStatus: Status | null = null;
let cachedApps: AndroidApp[] = [];
const appListState = new AppListState();

function toast(title: string, body: string) {
  toaster.toast({ title, body });
}

function reportError(error: unknown, setMessage?: (message: string | null) => void) {
  let message = operationError(error) || t("operationFailed");
  const messages: Record<string, Parameters<typeof t>[0]> = {
    WAYDROID_NOT_RUNNING: "androidMustBeRunning", INVALID_PACKAGE_FILE: "invalidPackageFile",
    ANDROID_VERIFICATION_UNAVAILABLE: "androidVerificationUnavailable", ANDROID_VERIFICATION_AMBIGUOUS: "androidVerificationUnavailable",
    PACKAGE_INSTALL_TIMEOUT: "packageInstallTimeout",
    PACKAGE_FILE_UNREADABLE: "packageFileUnreadable",
    INVALID_PACKAGE_ARCHIVE: "invalidPackageArchive", INVALID_APK_MANIFEST: "invalidApkManifest",
    XAPK_NO_APKS: "xapkNoApks", XAPK_INVALID_NAMES: "xapkInvalidNames",
    WAYDROID_NOT_INSTALLED: "installWaydroidFirst", PACKAGE_OPERATION_FAILED: "packageOperationFailed",
    APP_NOT_REMOVABLE: "appNotRemovable",
    WAYDROID_START_FAILED: "androidStartFailed",
    WAYDROID_LAUNCH_STARTING: "androidLaunchStarting",
    WAYDROID_LAUNCH_ACTIVE: "androidLaunchActive",
    WAYDROID_CLEANUP_FAILED: "packageCleanupFailed",
    XAPK_TOO_MANY_APKS: "xapkTooManyApks", PACKAGE_NO_SPACE: "packageNoSpace",
    IMAGE_APP_EXPORT_TIMEOUT: "imageAppExportTimeout",
    STEAM_SHORTCUT_CLEANUP_PENDING: "steamCleanupPending",
  };
  if (messages[message]) message = t(messages[message]);
  setMessage?.(message);
  toast(t("operationFailed"), message);
  return message;
}

async function finishSteamCleanup(accountId: number) {
  try {
    if (await retrySteamShortcutRemovals(accountId)) return;
  } catch (error) {
    console.warn("Waydroid Steam shortcut cleanup unavailable", error);
  }
  toast(t("waydroid"), t("steamCleanupPending"));
}

function revealPanelTop(event: Event) {
  let parent = (event.target as HTMLElement | null)?.parentElement;
  while (parent) {
    if (parent.scrollHeight > parent.clientHeight && /auto|scroll/.test(getComputedStyle(parent).overflowY)) {
      const panel = parent;
      // Steam reveals the button alone, leaving the status fields above it clipped.
      requestAnimationFrame(() => panel.scrollTo({ top: 0, behavior: "instant" }));
      break;
    }
    parent = parent.parentElement;
  }
}

function watchAutoShortcuts() {
  let busy = false;
  let disposed = false;
  let lastAccount: number | null = null;
  const migrated = new Set<number>();
  const sync = async () => {
    const accountId = currentSteamAccount();
    if (busy || disposed || accountId === null) return;
    if (accountId !== lastAccount) {
      migrated.clear();
      autoAddFailures.clear();
      lastAccount = accountId;
      libraryListeners.forEach((listener) => listener());
    }
    busy = true;
    try {
      try {
        await retrySteamShortcutRemovals(accountId);
      } catch (error) {
        console.warn("Waydroid Steam shortcut cleanup unavailable", error);
      }
      if (disposed || currentSteamAccount() !== accountId) return;
      const live = liveShortcutIds();
      for (const shortcut of await legacyShortcuts(accountId)) {
        if (disposed || currentSteamAccount() !== accountId) return;
        if (!live?.includes(shortcut.appId) || migrated.has(shortcut.appId)) continue;
        await updateSteamShortcut(shortcut.appId, shortcut, accountId);
        migrated.add(shortcut.appId);
      }
      if (disposed || currentSteamAccount() !== accountId) return;
      for (const shortcut of await pendingAutoShortcuts(accountId, liveShortcutIds())) {
        if (disposed || currentSteamAccount() !== accountId) break;
        try {
          await addToSteam(shortcut);
          autoAddFailures.delete(shortcut.key);
          libraryListeners.forEach((listener) => listener());
        } catch (error) {
          if (!autoAddFailures.has(shortcut.key)) reportError(error);
          autoAddFailures.add(shortcut.key);
        }
      }
    } catch (error) {
      console.warn("Waydroid automatic shortcuts failed", error);
    } finally {
      busy = false;
    }
  };
  void sync();
  const timer = window.setInterval(() => void sync(), 5000);
  return () => {
    disposed = true;
    window.clearInterval(timer);
  };
}

function run(action: () => Promise<unknown>, refresh: () => Promise<void>, setMessage: (message: string | null) => void, success?: [string, string]) {
  return async () => {
    try {
      await action();
      await refresh();
      setMessage(null);
      if (success) {
        toast(...success);
      }
    } catch (error) {
      reportError(error, setMessage);
    }
  };
}

function openModal(modal: ReactElement) {
  const release = appListState.retainForOverlay();
  try {
    const result = showModal(modal);
    void result.ClosedPromise.then(release, release);
  } catch (error) {
    release();
    throw error;
  }
}

function AppMenu({ release, ...props }: MenuProps & { release: () => void }) {
  useEffect(() => release, [release]);
  return <Menu {...props} />;
}

type AppRowProps = {
  app: AndroidApp;
  accountId: number | null;
  isLast: boolean;
  rowRef?: Ref<HTMLDivElement>;
  setShortcutId: (id?: number) => void;
  onUninstalled: () => void;
  setSecondScreen: (enabled: boolean) => void;
  setBottomScreen: (enabled: boolean) => void;
  secondScreenAvailable: boolean;
  apps: AndroidApp[];
  setCompanion: (packageName?: string) => void;
  setMessage: (message: string | null) => void;
};

function AppRow({ app, accountId, isLast, rowRef, setShortcutId, onUninstalled, setSecondScreen, setBottomScreen, secondScreenAvailable, apps, setCompanion, setMessage }: AppRowProps) {
  const add = async () => {
    const account = requireSteamAccount(accountId);
    const shortcut = await getAppShortcut(account, app.package);
    const appId = await addToSteam(shortcut);
    if (currentSteamAccount() === account) setShortcutId(appId);
  };
  const remove = async () => {
    if (!app.shortcutId) {
      throw new Error(t("shortcutStateUnavailable"));
    }
    const account = requireSteamAccount(accountId);
    await removeFromSteam(app.shortcutId, account);
    await removeShortcutRecord(account, app.package);
    if (currentSteamAccount() === account) setShortcutId();
  };
  const launch = async () => {
    if (!app.shortcutId) {
      throw new Error(t("shortcutStateUnavailable"));
    }
    launchSteamShortcut(app.shortcutId, requireSteamAccount(accountId));
  };
  const companion = apps.find((candidate) => candidate.package === app.companionPackage);
  const saveCompanion = async (packageName: string | null) => {
    await setCompanionApp(app.package, packageName);
    setCompanion(packageName ?? undefined);
  };
  const openMenu = () => {
    const release = appListState.retainForOverlay();
    try {
      showContextMenu(
        <AppMenu label={app.name} release={release}>
          {app.shortcutId && <MenuItem onSelected={run(launch, async () => {}, setMessage)}>{t("launch")}</MenuItem>}
          {app.shortcutId ? (
            <MenuItem onSelected={run(remove, async () => {}, setMessage, [app.name, t("removedFromSteam")])}>{t("removeFromSteam")}</MenuItem>
          ) : (
            <MenuItem onSelected={run(add, async () => {}, setMessage)}>{t("addToSteam")}</MenuItem>
          )}
          {(secondScreenAvailable || app.secondScreen) && <MenuItem onSelected={() => {
            openModal(<ImageOperationModal
              operation={app.secondScreen ? "disableDisplay" : "enableDisplay"}
              onError={(error) => reportError(error, setMessage)}
              perform={async () => {
                await setSecondScreenApp(app.package, !app.secondScreen);
                setSecondScreen(!app.secondScreen);
              }}
            />);
          }}>{app.secondScreen ? t("disableSecondScreen") : t("enableSecondScreen")}</MenuItem>}
          {(secondScreenAvailable || app.bottomScreen) && <MenuItem onSelected={() => {
            openModal(<ImageOperationModal
              operation={app.bottomScreen ? "disableBottom" : "enableBottom"}
              onError={(error) => reportError(error, setMessage)}
              perform={async () => {
                await setBottomScreenApp(app.package, !app.bottomScreen);
                setBottomScreen(!app.bottomScreen);
              }}
            />);
          }}>{app.bottomScreen ? t("disableBottomScreen") : t("enableBottomScreen")}</MenuItem>}
          {app.secondScreen && <MenuItem onSelected={app.companionPackage
            ? run(() => saveCompanion(null), async () => {}, setMessage)
            : () => openModal(<CompanionAppModal app={app} apps={apps} onSelect={saveCompanion}
                onError={(error) => reportError(error, setMessage)} />)}>
            <span style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16, width: "100%" }}>
              <span>{t(app.companionPackage ? "unlinkCompanion" : "linkCompanion")}</span>
              {companion?.icon && <img src={companion.icon} alt={companion.name} width={24} height={24} style={{ objectFit: "contain" }} />}
            </span>
          </MenuItem>}
          {app.removable && (
            <MenuItem onSelected={() => openModal(
              <PackageOperationModal name={app.name} operation="uninstall" target={app.package} onError={(error) => reportError(error, setMessage)} perform={async () => {
                const shortcutId = await uninstallApp(app.package, accountId);
                onUninstalled();
                if (shortcutId && accountId) await finishSteamCleanup(accountId);
                setMessage(null);
                toast(app.name, t("appUninstalled"));
              }} />,
            )}>{t("uninstall")}</MenuItem>
          )}
        </AppMenu>,
      );
    } catch (error) {
      release();
      reportError(error, setMessage);
    }
  };

  const icon = app.icon
    ? <img src={app.icon} alt="" width={24} height={24} />
    : <AndroidRobotIcon />;
  return (
    <PanelSectionRow>
      <Field ref={rowRef} label={app.name} description={app.package} icon={icon} padding="standard"
        bottomSeparator={isLast ? "none" : "standard"} focusable highlightOnFocus onActivate={openMenu} />
    </PanelSectionRow>
  );
}

function Content() {
  const quickAccessVisible = useQuickAccessVisible();
  const [status, setStatusState] = useState<Status | null>(() =>
    cachedStatus?.accountId === currentSteamAccount() ? cachedStatus : null);
  const [apps, setAppsState] = useState<AndroidApp[]>(() => status ? cachedApps : []);
  const refreshGeneration = useRef(0);
  const [message, setMessage] = useState<string | null>(null);
  const [visibleApps, setVisibleAppsState] = useState(appListState.visible);
  const [appToFocus, setAppToFocus] = useState<string>();
  const nextAppRow = useRef<HTMLDivElement>(null);
  const setVisibleApps = (next: number | ((current: number) => number)) => {
    setVisibleAppsState((current) => {
      const value = typeof next === "function" ? next(current) : next;
      appListState.visible = value;
      return value;
    });
  };

  useEffect(() => () => appListState.leave(), []);
  useEffect(() => {
    if (!quickAccessVisible) {
      appListState.leave();
      setVisibleAppsState(appListState.visible);
    }
  }, [quickAccessVisible]);
  const setStatus = (next: Status | null | ((current: Status | null) => Status | null)) => {
    setStatusState((current) => {
      const value = typeof next === "function" ? next(current) : next;
      cachedStatus = value;
      return value;
    });
  };
  const setApps = (next: AndroidApp[] | ((current: AndroidApp[]) => AndroidApp[])) => {
    setAppsState((current) => {
      const value = typeof next === "function" ? next(current) : next;
      cachedApps = value;
      return value;
    });
  };

  const refresh = useCallback(async () => {
    const accountId = currentSteamAccount();
    const generation = ++refreshGeneration.current;
    if (cachedStatus && cachedStatus.accountId !== accountId) {
      setStatus(null);
      setApps([]);
    }
    const nextStatus = await getStatus(accountId);
    if (generation !== refreshGeneration.current || currentSteamAccount() !== accountId) return;
    const nextApps = nextStatus.initialized ? await listApps(accountId) : [];
    if (generation !== refreshGeneration.current || currentSteamAccount() !== accountId) return;
    setStatus(nextStatus);
    setApps(nextApps);
  }, []);

  useEffect(() => {
    setVisibleApps((current) => Math.min(Math.max(current, 10), apps.length));
  }, [apps.length]);

  useEffect(() => {
    if (!appToFocus) return;
    const frame = requestAnimationFrame(() => {
      nextAppRow.current?.focus();
      setAppToFocus(undefined);
    });
    return () => cancelAnimationFrame(frame);
  }, [appToFocus]);

  useEffect(() => {
    if (!quickAccessVisible) return;
    const sync = () => void refresh().catch((error) => setMessage(String(error)));
    sync();
    libraryListeners.add(sync);
    const timer = window.setInterval(sync, 15000);
    return () => {
      refreshGeneration.current++;
      libraryListeners.delete(sync);
      window.clearInterval(timer);
    };
  }, [refresh, quickAccessVisible]);

  const sortedApps = [...apps].sort((left, right) => left.name.localeCompare(right.name, undefined, { sensitivity: "base" }));
  const shownApps = sortedApps.slice(0, visibleApps);
  const hasMoreApps = visibleApps < sortedApps.length;
  const showMoreApps = () => {
    const nextApp = sortedApps[visibleApps];
    if (!nextApp) return;
    setAppToFocus(nextApp.package);
    setVisibleApps((count) => Math.min(count + 10, sortedApps.length));
  };
  const setupPending = status?.initialized && status.hasAppEntries === false;
  const addWaydroid = async () => {
    const accountId = requireSteamAccount(status?.accountId);
    const shortcut = await getWaydroidShortcut(accountId);
    const appId = await addToSteam(shortcut);
    setStatus((current) => current?.accountId === accountId ? { ...current, waydroidShortcutId: appId } : current);
  };
  const removeWaydroidShortcut = async () => {
    if (!status?.waydroidShortcutId) {
      throw new Error(t("shortcutStateUnavailable"));
    }
    const accountId = requireSteamAccount(status.accountId);
    await removeFromSteam(status.waydroidShortcutId, accountId);
    await removeShortcutRecord(accountId, "waydroid");
    setStatus((current) => current?.accountId === accountId ? { ...current, waydroidShortcutId: undefined } : current);
  };
  const removeWaydroid = async (showLibraryProgress: () => void) => {
    const accountId = currentSteamAccount();
    const shortcuts = await removeWaydroidImage(accountId);
    if (shortcuts.length) showLibraryProgress();
    if (accountId) await finishSteamCleanup(accountId);
    await refresh();
    setMessage(null);
    toast(t("waydroid"), t("imageRemoved"));
  };
  const initializeWaydroid = async () => {
    const { languageSet, mediaVolumeSet } = await installGapps(navigator.language);
    await refresh();
    setMessage(null);
    toast(t("waydroid"), t("gappsInstalled"));
    if (!languageSet) toast(t("waydroid"), t("imageLanguageUnavailable"));
    if (!mediaVolumeSet) toast(t("waydroid"), t("imageAudioUnavailable"));
  };
  const launchFullWaydroid = async () => {
    if (!status?.waydroidShortcutId) {
      throw new Error(t("shortcutStateUnavailable"));
    }
    launchSteamShortcut(status.waydroidShortcutId, requireSteamAccount(status.accountId));
  };
  const openWaydroidMenu = () => {
    if (!status) return;
    const release = appListState.retainForOverlay();
    try {
      showContextMenu(
        <AppMenu label={t("waydroid")} release={release}>
          {status.waydroidShortcutId && <MenuItem onSelected={run(launchFullWaydroid, async () => {}, setMessage)}>{t("launch")}</MenuItem>}
          <MenuItem onSelected={status.waydroidShortcutId
            ? run(removeWaydroidShortcut, async () => {}, setMessage, [t("waydroid"), t("removedFromSteam")])
            : run(addWaydroid, async () => {}, setMessage)}>
            {status.waydroidShortcutId ? t("removeWaydroidShortcut") : t("addWaydroid")}
          </MenuItem>
          {(status.secondScreenAvailable || status.secondScreen) && <MenuItem onSelected={() => {
            openModal(<ImageOperationModal
              operation={status.secondScreen ? "disableDisplay" : "enableDisplay"}
              title={t(status.secondScreen ? "disableFullSecondScreen" : "enableFullSecondScreen")}
              onError={(error) => reportError(error, setMessage)}
              perform={async () => {
                await setSecondScreenContainer(!status.secondScreen);
                setStatus((current) => current ? { ...current, secondScreen: !status.secondScreen,
                  bottomScreen: status.secondScreen ? current.bottomScreen : false } : current);
              }}
            />);
          }}>{status.secondScreen ? t("disableFullSecondScreen") : t("enableFullSecondScreen")}</MenuItem>}
          {!status.secondScreen && (status.secondScreenAvailable || status.bottomScreen) && <MenuItem onSelected={() => {
            openModal(<ImageOperationModal
              operation={status.bottomScreen ? "disableBottom" : "enableBottom"}
              title={t(status.bottomScreen ? "disableFullBottomScreen" : "enableFullBottomScreen")}
              onError={(error) => reportError(error, setMessage)}
              perform={async () => {
                await setBottomScreenContainer(!status.bottomScreen);
                setStatus((current) => current ? { ...current, bottomScreen: !status.bottomScreen } : current);
              }}
            />);
          }}>{status.bottomScreen ? t("disableFullBottomScreen") : t("enableFullBottomScreen")}</MenuItem>}
          <MenuItem onSelected={() => openModal(<ImageOperationModal
            operation="remove"
            perform={removeWaydroid}
            onError={(error) => reportError(error, setMessage)}
          />)}>{t("removeWaydroidButton")}</MenuItem>
        </AppMenu>,
      );
    } catch (error) {
      release();
      reportError(error, setMessage);
    }
  };

  return (
    <div>
      <Focusable flow-children="column" onGamepadFocus={revealPanelTop}>
      <PanelSection title={t("waydroidStatus")}>
        <PanelSectionRow>
          <Field bottomSeparator="none" label={t(status ? (status.initialized ? "installed" : "notInstalled") : "checkingStatus")} />
        </PanelSectionRow>
        {status && !status.sessionAvailable && (
          <PanelSectionRow>
            <Field bottomSeparator="none" label={t("gamescopeUnavailable")} description={t("gamescopeUnavailableDescription")} />
          </PanelSectionRow>
        )}
        {status && (!status.initialized || setupPending) && (
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              bottomSeparator="none"
              onClick={() => openModal(<ImageOperationModal
                operation={setupPending ? "setup" : "install"}
                perform={initializeWaydroid}
                onError={(error) => reportError(error, setMessage)}
              />)}
            >
              {t(setupPending ? "finishImageSetup" : "installWaydroid")}
            </ButtonItem>
          </PanelSectionRow>
        )}
        {status?.initialized && (
          <>
            <PanelSectionRow>
              <ButtonItem
                layout="below"
                bottomSeparator="none"
                onClick={openWaydroidMenu}
              >
                {t("waydroidActions")}
              </ButtonItem>
            </PanelSectionRow>
          </>
        )}
      </PanelSection>
      </Focusable>

      {status?.initialized && !setupPending && (
        <>
        <SectionDivider />
        <PanelSection title={t("androidApps", { count: apps.length })}>
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              bottomSeparator="none"
              onClick={() => {
                const release = appListState.retainForOverlay();
                openFilePicker(FileSelectionType.FILE, status.userHome, true, true)
                  .then(async (result) => {
                    release();
                    const path = result.realpath || result.path;
                    if (!path) return;
                    openModal(<PackageOperationModal
                      name={path.split("/").pop() || path}
                      operation="install" target={path} autoStart
                      onError={(error) => reportError(error, setMessage)}
                      perform={async () => {
                        if (!await installPackage(path)) return;
                        await refresh();
                        setMessage(null);
                        toast(t("waydroid"), t("packageInstalled"));
                      }}
                    />);
                  })
                  .catch((error) => { release(); if (error !== "User canceled") reportError(error, setMessage); });
              }}
            >
              {t("installPackage")}
            </ButtonItem>
            <div style={{ marginBlockStart: -10 }}>
              <Field bottomSeparator="none" description={t("installPackageDescription")} />
            </div>
          </PanelSectionRow>
          <PanelSectionRow>
            <ToggleField
              bottomSeparator="none"
              label={t("autoAddApps")}
              description={t("autoAddAppsDescription")}
              checked={status.autoAddApps}
              onChange={(enabled) => run(() => setAutoAddApps(requireSteamAccount(status.accountId), enabled), refresh, setMessage)()}
            />
          </PanelSectionRow>
          {shownApps.map((app, index) => (
            <AppRow
              key={app.package}
              app={app}
              apps={sortedApps}
              setCompanion={(companionPackage) => setApps((current) => current.map((item) => item.package === app.package ? { ...item, companionPackage } : item))}
              accountId={status.accountId}
              isLast={index === shownApps.length - 1}
              rowRef={app.package === appToFocus ? nextAppRow : undefined}
              setShortcutId={(id) => setApps((current) => current.map((item) => item.package === app.package ? { ...item, shortcutId: id } : item))}
              onUninstalled={() => setApps((current) => current.filter((item) => item.package !== app.package).map((item) => item.companionPackage === app.package ? { ...item, companionPackage: undefined } : item))}
              setSecondScreen={(enabled) => setApps((current) => current.map((item) => item.package === app.package ? { ...item, secondScreen: enabled } : item))}
              setBottomScreen={(enabled) => setApps((current) => current.map((item) => item.package === app.package ? { ...item, bottomScreen: enabled } : item))}
              secondScreenAvailable={status?.secondScreenAvailable === true}
              setMessage={setMessage}
            />
          ))}
          {!apps.length && <PanelSectionRow><Field description={t("noApps")} bottomSeparator="none" /></PanelSectionRow>}
          {hasMoreApps && (
            <PanelSectionRow>
              <ButtonItem layout="below" bottomSeparator="none" onClick={showMoreApps}>
                {t("showMore", { count: Math.min(10, sortedApps.length - visibleApps) })}
              </ButtonItem>
            </PanelSectionRow>
          )}
        </PanelSection>
        </>
      )}

      {status?.initialized && (
        <>
        <SectionDivider />
        <PanelSection title={t("waydroidService")}>
          <PanelSectionRow>
            <Field bottomSeparator="none" label={t("serviceStatus", { state: status.serviceRunning ? t("running") : t("stopped") })} />
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" bottomSeparator="none" onClick={run(startService, refresh, setMessage)}>{t("start")}</ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" bottomSeparator="none" onClick={run(restartService, refresh, setMessage)}>{t("restart")}</ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <ButtonItem layout="below" bottomSeparator="none" onClick={run(stopService, refresh, setMessage)}>{t("stop")}</ButtonItem>
          </PanelSectionRow>
        </PanelSection>
        </>
      )}

      {message && <PanelSection><PanelSectionRow><Field description={message} bottomSeparator="none" /></PanelSectionRow></PanelSection>}
    </div>
  );
}

export default definePlugin(() => {
  const stopRuntime = watchRuntime();
  const stopInputFocus = watchInputFocus();
  const stopTopScreen = watchBottomOnlyLaunch();
  const stopAutoShortcuts = watchAutoShortcuts();
  const stopArtwork = watchShortcutArtwork();
  return {
    name: t("pluginName"),
    titleView: <div className={staticClasses.Title}>{t("pluginName")}</div>,
    content: <Content />,
    icon: <AndroidRobotIcon />,
    onDismount: () => {
      stopRuntime();
      stopInputFocus();
      stopTopScreen();
      stopAutoShortcuts();
      stopArtwork();
    },
  };
});
