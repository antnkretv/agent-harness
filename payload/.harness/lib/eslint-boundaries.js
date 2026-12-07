export const LAYER_CONFIG_PREFIX = "harness/layer-boundaries/";
const layerName = (entry) => entry.name.slice(LAYER_CONFIG_PREFIX.length).split("#");
export const layerSource = (entry) => layerName(entry)[0];
export const layerFolder = (entry) => layerName(entry).join("/");

// Пара SOURCE в scripts/check/check-node-adapter.py.
const TS_EXTENSIONS = ["ts", "tsx", "mts", "cts"];
const SOURCE_EXTENSIONS = [...TS_EXTENSIONS, "js", "jsx", "mjs", "cjs"];

// Проба на каждое расширение TypeScript: гейт заметит слой, чей шаблон files не охватил одно из них.
export const layerProbes = (entry) => TS_EXTENSIONS.map((ext) => `${layerFolder(entry)}/harness-probe.${ext}`);

export const layerBoundaries = ({ source = "src", layers }) =>
  layers.map(({ name, patterns = [] }) => ({
    name: `${LAYER_CONFIG_PREFIX}${source}#${name}`,
    files: [`${source}/${name}/**/*.{${SOURCE_EXTENSIONS.join(",")}}`],
    rules: { "no-restricted-imports": ["error", { patterns }] },
  }));
