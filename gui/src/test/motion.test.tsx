import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { Pulse } from "../ui/Live";
import { renderApp } from "./app";
import { media } from "./setup";

// set before anything renders: framer-motion reads the preference once
media.reduced = true;

test("with reduced motion nothing springs and the pulse is static", async () => {
  const pulse = render(<Pulse />);
  expect(pulse.container.firstElementChild).toHaveAttribute("data-motion", "static");
  pulse.unmount();
  renderApp("/ledger?sel=entry:T2");
  await screen.findAllByText("INFY.NS");
  expect(document.querySelectorAll('[data-motion="static"]').length).toBeGreaterThan(3);
  expect(document.querySelectorAll('[data-motion="spring"]')).toHaveLength(0);
});
