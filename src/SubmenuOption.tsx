import { MenuItem } from "@decky/ui";
import { useContext, type Context, type ReactNode } from "react";

type MenuContext = { instance?: { HideSelf?: () => void } } | null;
// Steam's menu items read their menu instance from this context.
const menuContext = (MenuItem as unknown as { contextType: Context<MenuContext> }).contextType;

// An interactable item keeps the menus open, so only its own submenu is dismissed.
export function SubmenuOption({ selected, onSelect, icon, children }: { selected: boolean; onSelect: () => void; icon?: ReactNode; children: ReactNode }) {
  const menu = useContext(menuContext);
  return <MenuItem selected={selected} bInteractableItem onClick={() => { onSelect(); menu?.instance?.HideSelf?.(); }}>
    {icon ? <IconLabel icon={icon}>{children}</IconLabel> : children}
  </MenuItem>;
}

export function AppIcon({ src }: { src: string }) {
  return <img src={src} alt="" width={24} height={24} style={{ objectFit: "contain" }} />;
}

export function IconLabel({ icon, trailing, children }: { icon: ReactNode; trailing?: boolean; children: ReactNode }) {
  return <span style={{ display: "flex", alignItems: "center", gap: 12 }}>
    {!trailing && icon}
    <span>{children}</span>
    {trailing && icon}
  </span>;
}
