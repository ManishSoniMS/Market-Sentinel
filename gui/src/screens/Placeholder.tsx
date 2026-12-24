import { Hourglass } from "@phosphor-icons/react";
import { Link, useLocation } from "react-router";
import { ALL, titleOf } from "../shell/nav";
import { Page } from "../shell/Screen";
import { ThemeSelect } from "../shell/Sidebar";
import { Toolbar } from "../shell/Toolbar";
import { EmptyState } from "../ui/EmptyState";

export function Placeholder() {
  const title = titleOf(useLocation().pathname);
  return (
    <>
      <Toolbar title={title} />
      <Page><EmptyState icon={Hourglass} title="Arrives in the next update." /></Page>
    </>
  );
}

/** The rest of the screens, for the compact layout. */
export function More() {
  return (
    <>
      <Toolbar title="More" />
      <Page>
        <ul className="bg-content rounded-panel divide-separator m-0 list-none divide-y p-0">
          {ALL.filter((i) => !["/", "/reports", "/portfolio", "/ipos"].includes(i.path)).map((i) => (
            <li key={i.path}>
              <Link to={i.path} className="text-label flex min-h-11 items-center gap-3 px-4 no-underline">
                <i.icon size={18} aria-hidden />
                {i.label}
              </Link>
            </li>
          ))}
        </ul>
        <ThemeSelect />
      </Page>
    </>
  );
}
