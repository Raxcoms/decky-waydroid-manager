import { MenuGroup } from "@decky/ui";
import { useState } from "react";
import { type AndroidApp } from "./backend";
import { t } from "./i18n";
import { SubmenuOption } from "./SubmenuOption";

type Props = {
  app: AndroidApp;
  apps: AndroidApp[];
  // Resolves to false when the change failed, so the menu can go back to the old companion.
  onSelect: (packageName: string | null) => Promise<boolean>;
};

// No companion means the default: Android decides what the second screen shows.
export function CompanionMenu({ app, apps, onSelect }: Props) {
  const [current, setCurrent] = useState<string | null>(app.companionPackage ?? null);
  const select = async (packageName: string | null) => {
    if (packageName === current) return;
    const previous = current;
    setCurrent(packageName);
    if (!await onSelect(packageName)) setCurrent(previous);
  };
  const name = apps.find((candidate) => candidate.package === current)?.name ?? t("defaultCompanion");
  return <MenuGroup label={`${t("companionApp")}: ${name}`}>
    <SubmenuOption selected={current === null} onSelect={() => void select(null)}>{t("defaultCompanion")}</SubmenuOption>
    {apps.filter((candidate) => candidate.package !== app.package).map((candidate) => (
      <SubmenuOption key={candidate.package} icon={candidate.icon} selected={candidate.package === current} onSelect={() => void select(candidate.package)}>
        {candidate.name}
      </SubmenuOption>
    ))}
  </MenuGroup>;
}
