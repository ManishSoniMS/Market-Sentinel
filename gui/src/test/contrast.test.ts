import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

const css = readFileSync("src/styles/tokens.css", "utf8");

function block(selector: string): Record<string, string> {
  const from = css.indexOf(selector);
  const body = css.slice(css.indexOf("{", from) + 1, css.indexOf("}", from));
  return Object.fromEntries([...body.matchAll(/--([\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
}
const rgb = (v: string) =>
  v.startsWith("#") ? [1, 3, 5].map((i) => parseInt(v.slice(i, i + 2), 16)) : v.match(/[\d.]+/g)!.slice(0, 3).map(Number);
function luminance(c: number[]) {
  const [r, g, b] = c.map((v) => (v / 255 <= 0.04045 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function ratio(a: number[], b: number[]) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const themes = { light: block(":root {"), dark: block(':root[data-theme="dark"]') };

test("the two dark blocks are identical", () => {
  expect(block(':root:not([data-theme="light"])')).toEqual(themes.dark);
});

for (const [name, t] of Object.entries(themes)) {
  test(`${name}: every text token on every surface is at least 4.5:1`, () => {
    const surfaces = ["bg-window", "bg-content", "bg-grouped", "bg-elevated"].map((k) => [k, rgb(t[k])] as const);
    // a control fill is translucent: composite it on the content surface
    const alpha = Number(t.fill.match(/[\d.]+/g)![3]);
    const fill = rgb(t.fill).map((v, i) => Math.round(v * alpha + rgb(t["bg-content"])[i] * (1 - alpha)));
    const failures: string[] = [];
    for (const token of ["label", "label-2", "label-3", "accent-text", "gain-text", "loss-text", "warn-text"]) {
      for (const [surface, colour] of [...surfaces, ["fill", fill] as const]) {
        const r = ratio(rgb(t[token]), colour);
        if (r < 4.5) failures.push(`${token} on ${surface}: ${r.toFixed(2)}`);
      }
    }
    for (const [text, back] of [["on-accent", "accent-fill"], ["on-loss", "loss-fill"]]) {
      const r = ratio(rgb(t[text]), rgb(t[back]));
      if (r < 4.5) failures.push(`${text} on ${back}: ${r.toFixed(2)}`);
    }
    expect(failures).toEqual([]);
  });
}
