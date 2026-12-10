// The only Node API the tests use, declared here so no @types/node package is needed.
declare module "node:fs" {
  export function readFileSync(path: URL | string, encoding: "utf-8"): string;
}
