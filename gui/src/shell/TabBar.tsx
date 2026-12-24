import { DotsThree, House, Newspaper, Rocket, Wallet } from "@phosphor-icons/react";
import { NavLink } from "react-router";

const TABS = [
  { path: "/", label: "Today", icon: House },
  { path: "/reports", label: "Reports", icon: Newspaper },
  { path: "/portfolio", label: "Portfolio", icon: Wallet },
  { path: "/ipos", label: "IPOs", icon: Rocket },
  { path: "/more", label: "More", icon: DotsThree },
];

export function TabBar() {
  return (
    <nav aria-label="Tabs" className="tabbar material">
      {TABS.map((t) => (
        <NavLink key={t.path} to={t.path} end={t.path === "/"} className={({ isActive }) => `text-caption flex min-h-14 flex-col items-center justify-center gap-0.5 no-underline ${isActive ? "text-accent-text" : "text-label-2"}`}>
          <t.icon size={22} aria-hidden />
          {t.label}
        </NavLink>
      ))}
    </nav>
  );
}
