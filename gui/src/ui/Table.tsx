import { CaretDown, CaretRight, CaretUp } from "@phosphor-icons/react";
import clsx from "clsx";
import { motion } from "framer-motion";
import { Fragment, useRef, useState, type ReactNode } from "react";
import { spring, useReduced } from "../lib/motion";
import { Menu, type MenuItem } from "./Menu";

export interface Column<T> {
  key: string;
  header: string;
  render: (row: T) => ReactNode;
  /** Present means the column sorts. */
  sort?: (row: T) => string | number | null | undefined;
  numeric?: boolean;
}

interface Props<T> {
  label: string;
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  selected?: string | null;
  onOpen?: (row: T) => void;
  actions?: (row: T) => MenuItem[];
  expand?: (row: T) => ReactNode;
  empty?: ReactNode;
}

const rowHeight = () => (document.documentElement.dataset.density === "compact" ? 28 : 36);
const VIRTUAL_OVER = 200;

export function Table<T>({ label, columns, rows, rowKey, selected, onOpen, actions, expand, empty }: Props<T>) {
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 } | null>(null);
  const [active, setActive] = useState(0);
  const [top, setTop] = useState(0);
  const [menu, setMenu] = useState<{ x: number; y: number; items: MenuItem[] } | null>(null);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const body = useRef<HTMLTableSectionElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const reduced = useReduced();
  const ROW = rowHeight();

  const by = sort && columns.find((c) => c.key === sort.key)?.sort;
  const sorted = by
    ? [...rows].sort((a, b) => {
        const x = by(a), y = by(b);
        if (x == null || y == null) return x == null ? (y == null ? 0 : 1) : -1; // missing last
        return (x < y ? -1 : x > y ? 1 : 0) * sort!.dir;
      })
    : rows;

  if (!rows.length && empty) return <>{empty}</>;

  const virtual = sorted.length > VIRTUAL_OVER && !expand;
  const from = virtual ? Math.max(0, Math.floor(top / ROW) - 10) : 0;
  const to = virtual ? Math.min(sorted.length, from + 60) : sorted.length;
  const current = Math.min(active, sorted.length - 1);

  const focusRow = (i: number) => {
    const next = Math.max(0, Math.min(sorted.length - 1, i));
    setActive(next);
    const find = () => body.current?.querySelector<HTMLElement>(`[data-index="${next}"]`);
    const row = find();
    if (row) row.focus();
    else if (scroller.current) {
      scroller.current.scrollTop = next * ROW;
      setTop(next * ROW);
      requestAnimationFrame(() => find()?.focus());
    }
  };
  const openMenu = (row: T, x: number, y: number) => {
    const items = actions?.(row);
    if (items?.length) setMenu({ x, y, items });
  };
  const span = columns.length + (expand ? 1 : 0);
  const spacer = (h: number) => h > 0 && <tr aria-hidden><td colSpan={span} style={{ height: h }} /></tr>;

  return (
    <div
      ref={scroller}
      onScroll={virtual ? (e) => setTop(e.currentTarget.scrollTop) : undefined}
      className={clsx("bg-content rounded-panel overflow-auto", virtual && "max-h-[70dvh]")}
    >
      <table role="grid" aria-label={label} aria-rowcount={sorted.length + 1} className="w-full border-collapse">
        <thead className="bg-content sticky top-0">
          <tr>
            {expand && <th className="w-8"><span className="sr-only">Expand</span></th>}
            {columns.map((c) => (
              <th
                key={c.key}
                scope="col"
                aria-sort={sort?.key === c.key ? (sort.dir === 1 ? "ascending" : "descending") : c.sort ? "none" : undefined}
                className={clsx("text-caption text-label-2 border-separator border-b px-3 py-2 whitespace-nowrap", c.numeric ? "text-right" : "text-left")}
              >
                {c.sort ? (
                  <button type="button" data-table-sort className="inline-flex items-center gap-1" onClick={() => setSort((s) => ({ key: c.key, dir: s?.key === c.key && s.dir === 1 ? -1 : 1 }))}>
                    {c.header}
                    {sort?.key === c.key && (sort.dir === 1 ? <CaretUp size={10} aria-hidden /> : <CaretDown size={10} aria-hidden />)}
                  </button>
                ) : c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody ref={body}>
          {spacer(from * ROW)}
          {sorted.slice(from, to).map((row, offset) => {
            const i = from + offset;
            const key = rowKey(row);
            const stagger = !reduced && !virtual && i < 12;
            return (
              <Fragment key={key}>
                <motion.tr
                  data-index={i}
                  data-motion={stagger ? "spring" : "static"}
                  initial={stagger ? { opacity: 0, y: 4 } : false}
                  animate={{ opacity: 1, y: 0 }}
                  transition={stagger ? { ...spring, delay: i * 0.03 } : { duration: 0 }}
                  tabIndex={i === current ? 0 : -1}
                  aria-selected={selected === key}
                  onFocus={() => setActive(i)}
                  onClick={() => onOpen?.(row)}
                  onContextMenu={(e) => {
                    if (!actions) return;
                    e.preventDefault();
                    openMenu(row, e.clientX, e.clientY);
                  }}
                  onKeyDown={(e) => {
                    if (e.target !== e.currentTarget) return;
                    if (e.key === "ArrowDown") focusRow(i + 1);
                    else if (e.key === "ArrowUp") focusRow(i - 1);
                    else if (e.key === "Enter") onOpen?.(row);
                    else if ((e.key === "ArrowRight" || e.key === "ArrowLeft") && expand) setOpen((o) => ({ ...o, [key]: e.key === "ArrowRight" }));
                    else if (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10")) {
                      const box = e.currentTarget.getBoundingClientRect();
                      openMenu(row, box.left + 24, box.bottom);
                    } else return;
                    e.preventDefault();
                  }}
                  className={clsx("border-separator border-b last:border-0", (onOpen || actions) && "hover:bg-fill cursor-default", selected === key && "bg-fill")}
                  style={{ height: ROW }}
                >
                  {expand && (
                    <td className="pl-2">
                      <button
                        type="button"
                        aria-label={open[key] ? "Collapse row" : "Expand row"}
                        aria-expanded={!!open[key]}
                        onClick={(e) => {
                          e.stopPropagation();
                          setOpen((o) => ({ ...o, [key]: !o[key] }));
                        }}
                      >
                        {open[key] ? <CaretDown size={12} aria-hidden /> : <CaretRight size={12} aria-hidden />}
                      </button>
                    </td>
                  )}
                  {columns.map((c) => (
                    <td key={c.key} className={clsx("text-callout px-3 py-1.5", c.numeric && "tnum text-right whitespace-nowrap")}>{c.render(row)}</td>
                  ))}
                </motion.tr>
                {expand && open[key] && (
                  <tr className="border-separator border-b">
                    <td colSpan={span} className="bg-grouped px-3 py-2">{expand(row)}</td>
                  </tr>
                )}
              </Fragment>
            );
          })}
          {spacer((sorted.length - to) * ROW)}
        </tbody>
      </table>
      {menu && <Menu {...menu} onClose={() => setMenu(null)} />}
    </div>
  );
}
