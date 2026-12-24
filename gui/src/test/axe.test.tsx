import { screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { expect, test } from "vitest";
import { ENDPOINTS } from "../routes";
import { ALL } from "../shell/nav";
import { renderApp } from "./app";
import { ROUTES } from "./fixtures";

const found: string[] = [];

test("every sidebar screen declares its endpoints", () => {
  expect(Object.keys(ENDPOINTS).sort()).toEqual(ALL.map((i) => i.path).sort());
});

for (const { path, label } of ALL) {
  test(`${label}: asks for its endpoints and has no critical or serious axe violation`, async () => {
    const { asked } = renderApp(path, { routes: ROUTES });
    await screen.findByRole("heading", { level: 1, name: label }, { timeout: 5000 });
    await waitFor(() => {
      for (const endpoint of ENDPOINTS[path]) expect(asked.some((a) => a.split("?")[0] === endpoint), endpoint).toBe(true);
    });
    await waitFor(() => expect(screen.queryByRole("status", { name: "Loading" })).toBeNull());
    // jsdom paints nothing, so contrast is covered by contrast.test.ts instead
    const result = await axe.run(document.body, { rules: { "color-contrast": { enabled: false }, region: { enabled: false } } });
    for (const v of result.violations) found.push(`${path} ${v.impact} ${v.id}: ${v.nodes[0]?.html.slice(0, 120)}`);
    expect(result.violations.filter((v) => v.impact === "critical" || v.impact === "serious").map((v) => `${v.id} ${v.nodes[0]?.html}`)).toEqual([]);
  }, 20_000);
}

test("report of minor and moderate findings", () => {
  if (found.length) console.log(found.join("\n"));
});
