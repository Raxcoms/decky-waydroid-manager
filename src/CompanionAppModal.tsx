import { ConfirmModal, DialogBodyText, DropdownItem } from "@decky/ui";
import { useRef, useState } from "react";
import { type AndroidApp } from "./backend";
import { t } from "./i18n";

// Stands for no companion app: Android shows its blank home launcher on the second screen.
const HOME_LAUNCHER = "";

type Props = {
  app: AndroidApp;
  apps: AndroidApp[];
  companion?: string;
  onSelect: (packageName: string | null) => Promise<void>;
  onError: (error: unknown) => string;
  closeModal?: () => void;
};

export function CompanionAppModal({ app, apps, companion, onSelect, onError, closeModal }: Props) {
  const [selected, setSelected] = useState<string>(companion ?? HOME_LAUNCHER);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const running = useRef(false);
  const options = [{ data: HOME_LAUNCHER, label: <span>{t("homeLauncher")}</span> }, ...apps.filter((candidate) => candidate.package !== app.package).map((candidate) => ({
    data: candidate.package,
    label: <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
      {candidate.icon && <img src={candidate.icon} alt="" width={24} height={24} style={{ objectFit: "contain" }} />}
      <span>{candidate.name}</span>
    </span>,
  }))];
  const save = async () => {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError(null);
    try {
      await onSelect(selected === HOME_LAUNCHER ? null : selected);
      closeModal?.();
    } catch (failure) {
      setError(onError(failure));
    } finally {
      running.current = false;
      setBusy(false);
    }
  };
  const close = () => { if (!running.current) closeModal?.(); };
  return <ConfirmModal
    strTitle={t("companionApp")}
    strDescription={t("companionDescription", { name: app.name })}
    strOKButtonText={t("save")}
    strCancelButtonText={t("cancel")}
    bOKDisabled={busy}
    bCancelDisabled={busy}
    bDisableBackgroundDismiss={busy}
    bHideCloseIcon={busy}
    closeModal={close}
    onCancel={close}
    onOK={() => void save()}
  >
    <div style={{ marginBlockStart: 24 }}>
      <DropdownItem label={t("companionApp")} menuLabel={t("companionApp")}
        strDefaultLabel={t("selectCompanion")} rgOptions={options} selectedOption={selected}
        onChange={(option) => setSelected(option.data)} disabled={busy} />
    </div>
    {error && <div role="alert"><DialogBodyText>{error}</DialogBodyText></div>}
  </ConfirmModal>;
}
