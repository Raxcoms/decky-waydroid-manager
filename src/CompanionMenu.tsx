import { MenuGroup } from "@decky/ui";
import { useState } from "react";
import { type AndroidApp } from "./backend";
import { t } from "./i18n";
import { AppIcon, IconLabel, SubmenuOption } from "./SubmenuOption";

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
  const selected = apps.find((candidate) => candidate.package === current);
  const name = selected?.name ?? t("defaultCompanion");
  // Steam renders the label as it is, so it can carry the icon although it is typed as a string.
  const label = (selected?.icon ? <IconLabel prefix={t("companionApp")} icon={<AppIcon src={selected.icon} />}>{name}</IconLabel> : `${t("companionApp")}: ${name}`) as unknown as string;
  return <MenuGroup label={label}>
    <SubmenuOption selected={current === null} onSelect={() => void select(null)}>{t("defaultCompanion")}</SubmenuOption>
    {apps.filter((candidate) => candidate.package !== app.package).map((candidate) => (
      <SubmenuOption key={candidate.package} icon={candidate.icon ? <AppIcon src={candidate.icon} /> : undefined} selected={candidate.package === current} onSelect={() => void select(candidate.package)}>
        {candidate.name}
      </SubmenuOption>
    ))}
  </MenuGroup>;
}
