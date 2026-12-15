import { MenuGroup } from "@decky/ui";
import { useState, type ReactNode } from "react";
import { type LaunchMode } from "./backend";
import { t } from "./i18n";
import { SubmenuOption } from "./SubmenuOption";

const MODES: LaunchMode[] = ["top", "bottom", "dual"];
const labels = { top: "launchModeTop", bottom: "launchModeBottom", dual: "launchModeDual" } as const;

type Props = {
  mode: LaunchMode;
  available: boolean;
  // Resolves to false when the change failed, so the menu can go back to the old mode.
  onSelect: (mode: LaunchMode) => Promise<boolean>;
  // Extra rows shown after the group, such as options that depend on the mode.
  children?: (mode: LaunchMode) => ReactNode;
};

// Without a second screen, only the top screen can be chosen.
export function LaunchModeMenu({ mode, available, onSelect, children }: Props) {
  const [current, setCurrent] = useState(mode);
  if (!available && current === "top") return null;
  const select = async (option: LaunchMode) => {
    if (option === current) return;
    const previous = current;
    setCurrent(option);
    if (!await onSelect(option)) setCurrent(previous);
  };
  return <>
    <MenuGroup label={`${t("launchMode")}: ${t(labels[current])}`}>
      {MODES.map((option) => (
        <SubmenuOption key={option} selected={option === current} onSelect={() => void select(option)}>{t(labels[option])}</SubmenuOption>
      ))}
    </MenuGroup>
    {children?.(current)}
  </>;
}
