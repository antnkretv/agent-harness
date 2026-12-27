// Правки lsp-mcp-server 1.1.26 при загрузке, программа в кеше не меняется.
import { register } from "node:module";
import { isMainThread } from "node:worker_threads";

const EDITS = {
  // Диагностику языковой сервер шлет с URI в своей записи: file:///c%3A/ или %28 вместо скобки.
  "services/lsp-client.js": [
    ["import { pathToUri } from", "import { pathToUri, uriToPath, normalizePath } from"],
    ["const p = params;", "const p = { ...params, uri: pathToUri(normalizePath(uriToPath(params.uri))) };"],
  ],
  "utils/uri.js": [
    ["path.resolve(filePath);\n    // On Windows", "path.resolve(filePath).replace(/^[a-z]:/, (drive) => drive.toUpperCase());\n    // On Windows"],
  ],
  // Встроенный список серверов сильнее объявленных.
  "config.js": [["mergeServers(DEFAULT_SERVERS, validServers)", "validServers"]],
  // Свой сервер TypeScript 7 программа включает только встроенной записи.
  "services/typescript-server.js": [
    ["config.id !== 'typescript' || !DEFAULT_SERVERS.includes(config)", "!config.args.some((arg) => arg.includes('typescript-language-server'))"],
  ],
};

if (isMainThread) register(import.meta.url);

export async function load(url, context, next) {
  const loaded = await next(url, context);
  const edits = EDITS[url.split("/lsp-mcp-server/dist/")[1]] ?? [];
  if (!edits.length) return loaded;
  let source = String(loaded.source);
  for (const [from, to] of edits) {
    if (!source.includes(from)) throw new Error(`${url}: ${from}`);
    source = source.replace(from, to);
  }
  return { ...loaded, source };
}
