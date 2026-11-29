// Fails the build when a tour file is malformed or one of its anchors no longer exists in the source, so a moved or
// renamed button cannot leave a balloon pointing at nothing. Runs in `npm run build`, hence in CI's frontend job.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { anchorName, validateTour } from "../src/tours/tourLogic.js";

const src = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const toursDir = join(src, "tours");

function* sources(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) { if (path !== toursDir) yield* sources(path); } else if (/\.(jsx?|html)$/.test(name)) yield path;
  }
}

const text = [...sources(src)].map((path) => readFileSync(path, "utf8")).join("\n");
const escape = (value) => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
// data-tour="x", data-tour='x', or an expression such as data-tour={cond ? "x" : undefined}
const present = (name) => new RegExp(`data-tour=(?:["']${escape(name)}["']|\\{[^}]*["'\`]${escape(name)}["'\`])`).test(text);

const problems = [];
const ids = new Set();
for (const file of readdirSync(toursDir).filter((name) => name.endsWith(".json"))) {
  let tour;
  try { tour = JSON.parse(readFileSync(join(toursDir, file), "utf8")); } catch (error) { problems.push(`${file}: JSON inválido (${error.message})`); continue; }
  for (const error of validateTour(tour, file)) problems.push(`${file}: ${error}`);
  if (ids.has(tour.id)) problems.push(`${file}: id repetido ${tour.id}`);
  ids.add(tour.id);
  for (const [index, step] of (tour.steps || []).entries()) {
    const name = anchorName(step.anchor);
    if (name && !present(name)) problems.push(`${file}: parada ${index + 1} apunta a data-tour="${name}", que no aparece en app/src`);
  }
}

if (problems.length) {
  console.error("Tours rotos:\n" + problems.map((line) => `  - ${line}`).join("\n"));
  process.exit(1);
}
console.log(`Tours OK: ${ids.size} (${[...ids].join(", ")}), anclas presentes en app/src.`);
