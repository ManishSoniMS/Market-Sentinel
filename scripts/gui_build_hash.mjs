// Writes gui/dist/BUILD_HASH after a build. tests/run_tests.py recomputes it
// the same way, so a source change without a rebuild fails the self-test.
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const gui = fileURLToPath(new URL("../gui/", import.meta.url));

const walk = (dir) =>
  readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.name.startsWith(".") ? [] : e.isDirectory() ? walk(join(dir, e.name)) : [join(dir, e.name)],
  );

const files = [
  ...walk(join(gui, "src")).map((p) => relative(gui, p).split(sep).join("/")),
  "index.html",
  "package-lock.json",
  "vite.config.ts",
].sort();

const hash = createHash("sha256");
for (const f of files) {
  hash.update(f + "\0");
  hash.update(readFileSync(join(gui, f)));
  hash.update("\0");
}
writeFileSync(join(gui, "dist", "BUILD_HASH"), hash.digest("hex") + "\n");
console.log(`BUILD_HASH written (${files.length} files)`);
