// Prints the layers and the import rule that ESLint applies to each file: node rules.mjs <eslint.js> <file with a JSON list>.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const [program, list] = process.argv.slice(2);
const { ESLint } = createRequire(program)("eslint");
const eslint = new ESLint();
const found = {};
for (const file of JSON.parse(readFileSync(list, "utf8"))) {
  const config = await eslint.calculateConfigForFile(file);
  if (config) {
    found[file] = { layers: config.settings?.["ah/layer-boundaries"] ?? {}, rule: config.rules?.["no-restricted-imports"] ?? null };
  }
}
console.log(JSON.stringify(found));
