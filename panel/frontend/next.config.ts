import type { NextConfig } from "next";

// Caddy sends /api and /ws to Django. For `npm run dev` without Caddy, set API_ORIGIN=http://127.0.0.1:8000.
const api = process.env.API_ORIGIN;

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  agentRules: false,
  async rewrites() {
    return api
      ? [
          { source: "/api/:path*", destination: `${api}/api/:path*` },
          { source: "/ws/:path*", destination: `${api}/ws/:path*` },
        ]
      : [];
  },
};

export default config;
