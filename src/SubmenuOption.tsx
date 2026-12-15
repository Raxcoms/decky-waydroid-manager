import { MenuItem } from "@decky/ui";
import { useContext, type Context, type ReactNode } from "react";

type MenuContext = { instance?: { HideSelf?: () => void } } | null;
// Steam's menu items read their menu instance from this context.
const menuContext = (MenuItem as unknown as { contextType: Context<MenuContext> }).contextType;

// An interactable item keeps the menus open, so only its own submenu is dismissed.
export function SubmenuOption({ selected, onSelect, children }: { selected: boolean; onSelect: () => void; children: ReactNode }) {
  const menu = useContext(menuContext);
  return <MenuItem selected={selected} bInteractableItem onClick={() => { onSelect(); menu?.instance?.HideSelf?.(); }}>
    {children}
  </MenuItem>;
}
