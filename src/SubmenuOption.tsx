import { MenuItem } from "@decky/ui";
import { useContext, type Context, type ReactNode } from "react";

type MenuContext = { instance?: { HideSelf?: () => void } } | null;
// Steam's menu items read their menu instance from this context.
const menuContext = (MenuItem as unknown as { contextType: Context<MenuContext> }).contextType;

// An interactable item keeps the menus open, so only its own submenu is dismissed.
export function SubmenuOption({ selected, onSelect, icon, children }: { selected: boolean; onSelect: () => void; icon?: string; children: ReactNode }) {
  const menu = useContext(menuContext);
  return <MenuItem selected={selected} bInteractableItem onClick={() => { onSelect(); menu?.instance?.HideSelf?.(); }}>
    {icon ? <span style={{ display: "flex", alignItems: "center", gap: 12 }}>
      <img src={icon} alt="" width={24} height={24} style={{ objectFit: "contain" }} />
      <span>{children}</span>
    </span> : children}
  </MenuItem>;
}
