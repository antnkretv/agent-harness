import { posix } from "node:path";

const EXTENSIONS = "ts,tsx,mts,cts,js,jsx,mjs,cjs";
const depth = (folder) => folder.split("/").filter((part) => part !== ".").length;

/**
 * Layer boundaries for eslint.config.js: `...layerBoundaries({ source: "src", layers: [{ name: "domain", patterns: [{ regex: "/ui/" }] }] })`.
 * Patterns of a nested layer replace the ones of the outer layer.
 */
export const layerBoundaries = ({ source = "src", layers }) => {
  const folders = Object.fromEntries(layers
    .map(({ name, patterns = [] }) => [posix.join(source, name), patterns])
    .sort(([a], [b]) => depth(a) - depth(b)));
  return [
    { name: "ah/layer-boundaries", settings: { "ah/layer-boundaries": folders } },
    ...Object.entries(folders).map(([folder, patterns]) => ({
      name: `ah/layer-boundaries/${folder}`,
      files: [posix.join(folder, `**/*.{${EXTENSIONS}}`)],
      rules: { "no-restricted-imports": ["error", { patterns }] },
    })),
  ];
};
