import { MenuGroup, MenuItem } from "@decky/ui";
import { type LaunchMode } from "./backend";
import { t } from "./i18n";

const MODES: LaunchMode[] = ["top", "bottom", "dual"];
const labels = { top: "launchModeTop", bottom: "launchModeBottom", dual: "launchModeDual" } as const;

type Props = {
  mode: LaunchMode;
  available: boolean;
  onSelect: (mode: LaunchMode) => void;
};

// Without a second screen, only the top screen can be chosen.
export function LaunchModeMenu({ mode, available, onSelect }: Props) {
  if (!available && mode === "top") return null;
  return <MenuGroup label={`${t("launchMode")}: ${t(labels[mode])}`}>
    {MODES.map((option) => (
      <MenuItem key={option} selected={option === mode} onSelected={() => { if (option !== mode) onSelect(option); }}>
        {t(labels[option])}
      </MenuItem>
    ))}
  </MenuGroup>;
}
