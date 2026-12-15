import { MenuGroup } from "@decky/ui";
import { useState, type ReactNode } from "react";
import { type LaunchMode } from "./backend";
import { t } from "./i18n";
import { IconLabel, SubmenuOption } from "./SubmenuOption";
import { ScreenIcon } from "./ScreenIcon";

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
  // Steam renders the label as it is, so it can carry the icon although it is typed as a string.
  const label = (<IconLabel trailing icon={<ScreenIcon mode={current} />}>{`${t("launchMode")}: ${t(labels[current])}`}</IconLabel>) as unknown as string;
  return <>
    <MenuGroup label={label}>
      {MODES.map((option) => (
        <SubmenuOption key={option} selected={option === current} icon={<ScreenIcon mode={option} />} onSelect={() => void select(option)}>{t(labels[option])}</SubmenuOption>
      ))}
    </MenuGroup>
    {children?.(current)}
  </>;
}
