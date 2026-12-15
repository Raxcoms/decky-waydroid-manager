import { MenuGroup, MenuItem } from "@decky/ui";
import { useState } from "react";
import { type LaunchMode } from "./backend";
import { t } from "./i18n";

const MODES: LaunchMode[] = ["top", "bottom", "dual"];
const labels = { top: "launchModeTop", bottom: "launchModeBottom", dual: "launchModeDual" } as const;

type Props = {
  mode: LaunchMode;
  available: boolean;
  // Resolves to false when the change failed, so the menu can go back to the old mode.
  onSelect: (mode: LaunchMode) => Promise<boolean>;
};

// Steam's left navigation closes only the submenu, unlike a selection, which closes every menu.
function closeSubmenu(event: Event) {
  const target = event.target as Element | null;
  const focused = target?.ownerDocument.activeElement ?? target;
  focused?.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft", code: "ArrowLeft", keyCode: 37, bubbles: true }));
}

// Without a second screen, only the top screen can be chosen.
export function LaunchModeMenu({ mode, available, onSelect }: Props) {
  const [current, setCurrent] = useState(mode);
  if (!available && current === "top") return null;
  const select = async (event: Event, option: LaunchMode) => {
    closeSubmenu(event);
    if (option === current) return;
    const previous = current;
    setCurrent(option);
    if (!await onSelect(option)) setCurrent(previous);
  };
  return <MenuGroup label={`${t("launchMode")}: ${t(labels[current])}`}>
    {MODES.map((option) => (
      <MenuItem key={option} selected={option === current} bInteractableItem onClick={(event) => void select(event, option)}>
        {t(labels[option])}
      </MenuItem>
    ))}
  </MenuGroup>;
}
