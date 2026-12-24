import clsx from "clsx";
import { motion, useReducedMotion } from "framer-motion";
import { useState } from "react";
import { NavLink } from "react-router";
import { motionFor } from "../lib/motion";
import { applyTheme, read, write, type Theme } from "../lib/prefs";
import { useStatus } from "../lib/queries";
import { Breathing } from "../ui/Live";
import { Select } from "../ui/Select";
import { Tooltip } from "../ui/Tooltip";
import { GROUPS } from "./nav";

export function ThemeSelect() {
  const [theme, setTheme] = useState((read("theme") as Theme) ?? "system");
  return (
    <Select
      bare
      label="Theme"
      value={theme}
      options={[{ value: "system", label: "System theme" }, { value: "light", label: "Light" }, { value: "dark", label: "Dark" }]}
      onChange={(v) => {
        setTheme(v as Theme);
        write("theme", v);
        applyTheme(v as Theme);
      }}
    />
  );
}

export function Sidebar() {
  const reduced = useReducedMotion();
  const status = useStatus().data?.data;
  return (
    <nav aria-label="Screens" className="sidebar material border-separator gap-3 border-r p-3">
      {GROUPS.map((group) => (
        <div key={group.title} className="flex flex-col gap-0.5">
          <span className="side-text text-caption text-label-2 px-2">{group.title}</span>
          {group.items.map((item) => (
            <Tooltip key={item.path} tip={item.label}>
              {() => (
                <NavLink to={item.path} end={item.path === "/"} className="rounded-control text-label relative flex h-7 w-full items-center gap-2 px-2 no-underline">
                  {({ isActive }) => (
                    <>
                      {isActive && (
                        <motion.span layoutId="sidebar-selection" data-motion={reduced ? "static" : "spring"} transition={motionFor(reduced)} className="bg-fill rounded-control absolute inset-0" />
                      )}
                      <item.icon size={16} weight={isActive ? "fill" : "regular"} className={clsx("relative shrink-0", isActive && "text-accent")} aria-hidden />
                      <span className="side-text text-callout relative">{item.label}</span>
                    </>
                  )}
                </NavLink>
              )}
            </Tooltip>
          ))}
        </div>
      ))}
      <div className="side-text text-footnote text-label-2 mt-auto flex flex-col gap-2 px-2">
        <ThemeSelect />
        <span className="flex items-center gap-2">
          <Breathing alive={!!status?.listener.alive} />
          {status ? `${status.role} · ${status.version ?? ""}` : "connecting"}
        </span>
      </div>
    </nav>
  );
}
