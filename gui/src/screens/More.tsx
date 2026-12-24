import { Link } from "react-router";
import { ALL } from "../shell/nav";
import { Page } from "../shell/Screen";
import { ThemeSelect } from "../shell/Sidebar";
import { Toolbar } from "../shell/Toolbar";
import { EmptyState } from "../ui/EmptyState";

export function NotFound() {
  return (
    <>
      <Toolbar title="Sentinel Desk" />
      <Page><EmptyState title="There is no screen at this address." /></Page>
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
