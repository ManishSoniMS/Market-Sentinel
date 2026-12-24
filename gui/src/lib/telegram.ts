/* Renders the Telegram HTML subset the pipeline writes. Everything else
   becomes text; script and style are dropped. Emoji are keyed by code point
   so no emoji appears in this source, and tests/run_tests.py fails when a
   script uses one that is missing here. */
import {
  ArrowsClockwise, Bank, Bell, Binoculars, BookBookmark, Books, Briefcase, Broadcast, CalendarBlank,
  ChartBar, Check, CheckCircle, CheckSquareOffset, Circle, Clipboard, Clock, Cloud, Coin, Compass,
  CurrencyDollar, CurrencyInr, Diamond, DiceFive, Door, Dot, Envelope, Eye, Feather, FileText, Flag,
  Flask, FloppyDisk, FolderOpen, Gear, GlobeHemisphereEast, Hand, Hourglass, Info, Lightning, Link,
  MagnifyingGlass, Medal, Microscope, Minus, Money, Newspaper, NotePencil, PaperPlaneTilt, PencilSimple,
  PersonSimpleTaiChi, Plus, Prohibit, PushPin, Question, Receipt, Recycle, Ruler, Scales, Scissors,
  Siren, Stethoscope, Tag, Target, Thermometer, Ticket, Trash, TreeStructure, TrendDown, TrendUp,
  Triangle, Wallet, Warning, Wrench, XCircle, type Icon,
} from "@phosphor-icons/react";
import { createElement, type ReactNode } from "react";

type Mapped = [Icon, string, string?] | null; // icon, spoken name, colour class

export const EMOJI: Record<string, Mapped> = {
  "2139": [Info, "information"], "23F0": [Clock, "alarm"], "23F1": [Clock, "time"], "23F3": [Hourglass, "waiting"],
  "267B": [Recycle, "recycle"], "2696": [Scales, "balance"], "2699": [Gear, "system"],
  "26A0": [Warning, "warning", "text-warn-text"], "26A1": [Lightning, "catalyst"], "26AA": [Circle, "no price"],
  "26D4": [Prohibit, "blocked", "text-loss-text"], "2702": [Scissors, "trim"],
  "2705": [CheckCircle, "yes", "text-gain-text"], "270B": [Hand, "rejected"], "270F": [PencilSimple, "edit"],
  "274C": [XCircle, "no", "text-loss-text"], "2753": [Question, "unknown"], "2757": [Warning, "important"],
  "2795": [Plus, "add"], "2796": [Minus, "remove"], "2713": [Check, "done"],
  "1F1EE": [GlobeHemisphereEast, "India"], "1F1F3": null,
  "1F30D": [GlobeHemisphereEast, "world"], "1F30E": [GlobeHemisphereEast, "US"], "1F310": [GlobeHemisphereEast, "global"],
  "1F321": [Thermometer, "scenario"], "1F327": [Cloud, "market driven"], "1F32B": [Cloud, "grey market"],
  "1F39F": [Ticket, "allotment"], "1F3AF": [Target, "target"], "1F3B2": [DiceFive, "odds"],
  "1F3DB": [Bank, "IPO"], "1F3E6": [Bank, "bank"], "1F3F7": [Tag, "premium"], "1F440": [Eye, "watch"],
  "1F45B": [Wallet, "wallet"], "1F48E": [Diamond, "value"], "1F4B0": [CurrencyInr, "money"],
  "1F4B1": [CurrencyDollar, "exchange rate"], "1F4B8": [Money, "cash"], "1F4BC": [Briefcase, "portfolio"],
  "1F4C2": [FolderOpen, "open positions"], "1F4C4": [FileText, "document"], "1F4C5": [CalendarBlank, "date"],
  "1F4C8": [TrendUp, "rising"], "1F4C9": [TrendDown, "falling"], "1F4CA": [ChartBar, "results"],
  "1F4CB": [Clipboard, "list"], "1F4CC": [PushPin, "thesis"], "1F4D0": [Ruler, "note"],
  "1F4D1": [BookBookmark, "compliance"], "1F4DA": [Books, "book"], "1F4DD": [NotePencil, "note"],
  "1F4E1": [Broadcast, "signal"], "1F4E4": [PaperPlaneTilt, "export"], "1F4ED": [Envelope, "nothing"],
  "1F4BE": [FloppyDisk, "saved"], "1F501": [ArrowsClockwise, "swap"], "1F504": [ArrowsClockwise, "update"],
  "1F50D": [MagnifyingGlass, "why"], "1F50E": [MagnifyingGlass, "diagnose"], "1F514": [Bell, "alert"],
  "1F517": [Link, "correlated"], "1F512": [Prohibit, "locked"], "1F4A1": [Info, "idea"],
  "1F527": [Wrench, "health"], "1F52C": [Microscope, "attribution"], "1F52D": [Binoculars, "ahead"],
  "1F534": [Circle, "red", "text-loss-text"], "1F53B": [Triangle, "short", "text-loss-text"],
  "1F570": [Clock, "history"], "1F5C4": [TreeStructure, "files"], "1F5D1": [Trash, "removed"],
  "1F5D3": [CalendarBlank, "calendar"], "1F5DE": [Newspaper, "news"], "1F5F3": [CheckSquareOffset, "your call"],
  "1F5FD": [GlobeHemisphereEast, "US"], "1F6A8": [Siren, "exit alert", "text-loss-text"],
  "1F6A9": [Flag, "red flag", "text-loss-text"], "1F6AA": [Door, "exit"], "1F6AB": [Prohibit, "not allowed", "text-loss-text"],
  "1F6D1": [Prohibit, "stop", "text-loss-text"], "1F7E1": [Circle, "amber", "text-warn-text"],
  "1F7E2": [Circle, "green", "text-gain-text"], "1F947": [Medal, "commodities"], "1F9D8": [PersonSimpleTaiChi, "stay out"],
  "1F9EA": [Flask, "shadow check"], "1F9EC": [Dot, "risk"], "1F9ED": [Compass, "direction"], "1F9FE": [Receipt, "tax"],
  "1FA7A": [Stethoscope, "health"], "1FA99": [Coin, "crypto"], "1FAB6": [Feather, "lite run"],
};

const EMOJI_RE = /([\u{1F000}-\u{1FAFF}\u2600-\u27BF\u2B00-\u2BFF\u2139\u231A\u231B\u23E9-\u23FA])/u;
const JOINERS = /[\uFE0E\uFE0F\u200D\u20E3]/g;

function text(value: string, key: string): ReactNode[] {
  return value
    .replace(JOINERS, "")
    .split(EMOJI_RE)
    .map((piece, i) => {
      if (i % 2 === 0) return piece;
      const hit = EMOJI[piece.codePointAt(0)!.toString(16).toUpperCase()];
      if (!hit) return "";
      const [icon, name, colour] = hit;
      return createElement(icon, {
        key: `${key}-${i}`,
        role: "img",
        "aria-label": name,
        weight: icon === Circle ? "fill" : "regular",
        className: `inline align-[-0.125em] ${colour ?? ""}`,
      });
    });
}

const ALLOWED = new Set(["B", "I", "U", "S", "CODE", "PRE", "A", "BR"]);

function walk(node: Node, key: string): ReactNode {
  if (node.nodeType === Node.TEXT_NODE) return text(node.textContent ?? "", key);
  if (node.nodeType !== Node.ELEMENT_NODE) return null;
  const el = node as Element;
  const tag = el.tagName.toUpperCase();
  if (tag === "SCRIPT" || tag === "STYLE") return null;
  const children = Array.from(el.childNodes, (c, i) => walk(c, `${key}.${i}`));
  if (!ALLOWED.has(tag)) return createElement("span", { key }, ...children);
  if (tag === "BR") return createElement("br", { key });
  if (tag === "A") {
    const href = el.getAttribute("href") ?? "";
    if (!/^https?:\/\//i.test(href.trim())) return createElement("span", { key }, ...children);
    return createElement("a", { key, href, rel: "noreferrer", target: "_blank" }, ...children);
  }
  return createElement(tag.toLowerCase(), { key }, ...children);
}

/** Sanitised React nodes for one Telegram message. */
export function telegramNodes(html: string): ReactNode[] {
  // DOMParser builds an inert document: nothing in it loads or runs
  const doc = new DOMParser().parseFromString(html, "text/html");
  return Array.from(doc.body.childNodes, (c, i) => walk(c, String(i)));
}
