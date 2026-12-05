import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";
import path from "node:path";

const nextConfig = (phase: string): NextConfig => ({
  // Trace this monorepo, not an unrelated lockfile in the developer's home folder.
  outputFileTracingRoot: path.resolve(__dirname, "../.."),
  // A running dev server must not rewrite a production build's manifests.
  distDir: process.env.CALIBER_TEST_BUILD === "1" ? ".next-test" : phase === PHASE_DEVELOPMENT_SERVER ? ".next-dev" : ".next",
  // Standalone only when explicitly requested (Docker/Render). Netlify needs default output.
  ...(process.env.OUTPUT_STANDALONE === "1" ? { output: "standalone" as const } : {}),
  devIndicators: false,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "no-referrer" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
        ],
      },
    ];
  },
});

export default nextConfig;
