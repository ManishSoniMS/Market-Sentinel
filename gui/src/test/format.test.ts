import { render, screen } from "@testing-library/react";
import { createElement } from "react";
import { expect, test } from "vitest";
import { dateTime, day, inr, pct, usd } from "../lib/format";
import { Dash, or } from "../ui/Dash";

test("rupees use lakh grouping and a true minus sign", () => {
  expect(inr(125430)).toBe("\u20b91,25,430");
  expect(inr(12345678)).toBe("\u20b91,23,45,678");
  expect(inr(-4264.76, 2)).toBe("\u2212\u20b94,264.76");
  expect(usd(1234.5)).toBe("$1,234.50");
});

test("percentages keep one decimal and a sign for deltas", () => {
  expect(pct(2.44)).toBe("+2.4%");
  expect(pct(-0.8)).toBe("\u22120.8%");
  expect(pct(44.6, false)).toBe("44.6%");
});

test("a missing value is null, then an en dash with the reason", () => {
  for (const v of [null, undefined, "", Number.NaN]) {
    expect(inr(v)).toBeNull();
    expect(pct(v)).toBeNull();
  }
  render(createElement("div", null, or(inr(null), "no price feed")));
  expect(screen.getByTitle("no price feed")).toHaveTextContent("\u2013");
  render(createElement(Dash, {}));
});

test("dates are shown in India time", () => {
  expect(day("2026-12-23")).toBe("Wed 23 Dec 2026");
  expect(dateTime("2026-12-23T01:51:00Z")).toBe("Wed 23 Dec 2026, 07:21 IST");
});
