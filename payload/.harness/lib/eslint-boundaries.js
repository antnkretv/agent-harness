import { posix } from "node:path";

export const LAYER_CONFIG_PREFIX = "harness/layer-boundaries/";
const layerName = (entry) => entry.name.slice(LAYER_CONFIG_PREFIX.length).split("#");
export const layerSource = (entry) => posix.join(layerName(entry)[0], ".");
export const layerFolder = (entry) => posix.join(...layerName(entry));
export const within = (file, folder) => folder === "." || file.startsWith(`${folder}/`);

const TS_EXTENSIONS = ["ts", "tsx", "mts", "cts"];
const SOURCE_EXTENSIONS = [...TS_EXTENSIONS, "js", "jsx", "mjs", "cjs"];

export const layerProbes = (entry) => TS_EXTENSIONS.map((ext) => posix.join(layerFolder(entry), `harness-probe.${ext}`));

const depth = (source, { name }) => posix.join(source, name).split("/").filter((part) => part !== ".").length;

export const layerBoundaries = ({ source = "src", layers }) =>
  [...layers].sort((a, b) => depth(source, a) - depth(source, b)).map(({ name, patterns = [] }) => ({
    name: `${LAYER_CONFIG_PREFIX}${source}#${name}`,
    files: [posix.join(source, name, `**/*.{${SOURCE_EXTENSIONS.join(",")}}`)],
    rules: { "no-restricted-imports": ["error", { patterns }] },
  }));
