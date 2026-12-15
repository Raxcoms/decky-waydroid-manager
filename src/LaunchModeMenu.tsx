import { MenuGroup, MenuItem } from "@decky/ui";
import { useContext, useState, type Context, type ReactNode } from "react";
import { type LaunchMode } from "./backend";
import { t } from "./i18n";

const MODES: LaunchMode[] = ["top", "bottom", "dual"];
const labels = { top: "launchModeTop", bottom: "launchModeBottom", dual: "launchModeDual" } as const;

type MenuContext = { instance?: { HideSelf?: () => void } } | null;
// Steam's menu items read their menu instance from this context.
const menuContext = (MenuItem as unknown as { contextType: Context<MenuContext> }).contextType;

type Props = {
  mode: LaunchMode;
  available: boolean;
  // Resolves to false when the change failed, so the menu can go back to the old mode.
  onSelect: (mode: LaunchMode) => Promise<boolean>;
  // Extra rows shown after the group, such as options that depend on the mode.
  children?: (mode: LaunchMode) => ReactNode;
};

function ModeOption({ selected, onSelect, children }: { selected: boolean; onSelect: () => void; children: ReactNode }) {
  const menu = useContext(menuContext);
  // An interactable item keeps the menus open, so only the submenu is dismissed here.
  return <MenuItem selected={selected} bInteractableItem onClick={() => { onSelect(); menu?.instance?.HideSelf?.(); }}>
    {children}
  </MenuItem>;
}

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
        <ModeOption key={option} selected={option === current} onSelect={() => void select(option)}>{t(labels[option])}</ModeOption>
      ))}
    </MenuGroup>
    {children?.(current)}
  </>;
}
