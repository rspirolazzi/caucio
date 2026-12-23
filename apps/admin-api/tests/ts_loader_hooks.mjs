export async function resolve(specifier, context, nextResolve) {
  if (
    (specifier.startsWith("./") || specifier.startsWith("../")) &&
    !/\.[A-Za-z0-9]+$/.test(specifier)
  ) {
    try {
      return await nextResolve(`${specifier}.ts`, context)
    } catch {
      // Fall through to the default resolution.
    }
  }
  return nextResolve(specifier, context)
}

export async function load(url, context, nextLoad) {
  const result = await nextLoad(url, context)
  if (url.endsWith("/order-state-catalog.ts") && result.source) {
    const source = Buffer.isBuffer(result.source)
      ? result.source.toString("utf8")
      : String(result.source)
    return {
      ...result,
      source: source.replace(
        'from "../i18n/es-AR.json"',
        'from "../i18n/es-AR.json" with { type: "json" }'
      ),
    }
  }
  return result
}
