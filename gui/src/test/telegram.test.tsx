import { render } from "@testing-library/react";
import { expect, test } from "vitest";
import { TelegramText } from "../ui/TelegramText";

const FIXTURE = [
  "<b>bold</b> <i>it</i> <u>u</u> <s>s</s> <code>code</code><pre>pre</pre><br>",
  '<a href="https://example.com/x">link</a> <a href="javascript:alert(1)">bad</a>',
  "<script>window.hacked = 1</script>",
  '<img src="x" onerror="window.hacked = 2"><div onclick="x()" style="color:red">div text</div>',
  "\u{1F5F3} \u26A0\uFE0F \u2705 \u274C \u{1F1EE}\u{1F1F3} \u{1F534} \u{1F600}",
].join("\n");

test("only the Telegram subset survives, and no emoji reaches the page", () => {
  const { container } = render(<TelegramText html={FIXTURE} />);
  const tags = new Set(Array.from(container.querySelectorAll(".tg *:not(svg):not(svg *)"), (e) => e.tagName));
  for (const tag of tags) expect(["B", "I", "U", "S", "CODE", "PRE", "BR", "A", "SPAN"]).toContain(tag);
  expect(container.innerHTML).not.toMatch(/onerror|onclick|javascript:|hacked|style=/);
  const links = container.querySelectorAll("a");
  expect(links).toHaveLength(1);
  expect(links[0]).toHaveAttribute("rel", "noreferrer");
  expect(links[0]).toHaveAttribute("target", "_blank");
  expect(container).toHaveTextContent("div text");
  expect(container).toHaveTextContent("bad");
  expect(container.textContent).not.toMatch(/[\u{1F000}-\u{1FAFF}\u2600-\u27BF\uFE0F]/u);
  expect(container.querySelectorAll("svg[role=img]").length).toBe(6);
});
