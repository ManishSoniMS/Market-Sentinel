import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// screens load lazily; on a busy machine the first one can pass the 1s default
configure({ asyncUtilTimeout: 4000 });

export const media = { reduced: false };
window.matchMedia = ((query: string) => ({
  matches: media.reduced && query.includes("reduced-motion"),
  media: query,
  addEventListener: () => {},
  removeEventListener: () => {},
  addListener: () => {},
  removeListener: () => {},
})) as unknown as typeof window.matchMedia;
Element.prototype.scrollIntoView = () => {};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
