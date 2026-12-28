import path from "node:path";
import type { NextConfig } from "next";

// Without a value, only the development server forwards the requests of the API.
const adminApiUrl =
  process.env.ADMIN_API_URL ??
  (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : undefined);

const nextConfig: NextConfig = {
  // `next start`, which the tests in a browser use, does not work with it.
  output: adminApiUrl ? undefined : "standalone",
  outputFileTracingRoot: path.resolve("."),
  poweredByHeader: false,
  // Traefik does this when deployed, so the browser always sees a single origin.
  async rewrites() {
    if (!adminApiUrl) return [];
    return ["admin", "auth"].map((scope) => ({
      source: `/api/${scope}/:path*`,
      destination: `${adminApiUrl}/${scope}/:path*`,
    }));
  },
};

export default nextConfig;
