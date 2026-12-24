import {
  ArrowsClockwise, ChartBar, ChartLine, ClipboardText, Flask, Gear, GlobeHemisphereEast, Heartbeat, House,
  Lightbulb, ListChecks, Newspaper, Receipt, Rocket, Scroll, Tag, Terminal, Wallet, type Icon,
} from "@phosphor-icons/react";

export interface NavItem { path: string; label: string; icon: Icon; ready?: boolean }

export const GROUPS: { title: string; items: NavItem[] }[] = [
  { title: "Overview", items: [{ path: "/", label: "Today", icon: House, ready: true }] },
  { title: "Research", items: [
    { path: "/reports", label: "Reports", icon: Newspaper, ready: true },
    { path: "/ideas", label: "Ideas", icon: Lightbulb, ready: true },
    { path: "/value", label: "Value book", icon: Tag },
    { path: "/ipos", label: "IPOs", icon: Rocket },
  ] },
  { title: "Money", items: [
    { path: "/portfolio", label: "Portfolio", icon: Wallet, ready: true },
    { path: "/ledger", label: "Ledger", icon: Scroll, ready: true },
    { path: "/tax", label: "Tax", icon: Receipt },
    { path: "/international", label: "International", icon: GlobeHemisphereEast },
  ] },
  { title: "Track record", items: [
    { path: "/calls", label: "Calls", icon: ListChecks, ready: true },
    { path: "/scorecard", label: "Scorecard", icon: ChartBar },
    { path: "/shadow", label: "Shadow checks", icon: Flask },
  ] },
  { title: "Markets", items: [
    { path: "/markets", label: "Markets", icon: ChartLine },
    { path: "/terminal", label: "Terminal", icon: Terminal },
  ] },
  { title: "System", items: [
    { path: "/pipeline", label: "Pipeline", icon: ArrowsClockwise },
    { path: "/runs", label: "Runs & logs", icon: ClipboardText },
    { path: "/health", label: "Health", icon: Heartbeat },
    { path: "/settings", label: "Settings", icon: Gear },
  ] },
];
export const ALL = GROUPS.flatMap((g) => g.items);
export const titleOf = (path: string) => ALL.find((i) => i.path === path)?.label ?? "Sentinel Desk";
