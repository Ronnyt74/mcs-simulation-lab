import type { NextConfig } from "next";

const backend = process.env.BACKEND_HTTP_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Browser calls to /api/* (AI care-team orders, LiveKit tokens, timeline) are proxied to the
  // backend, so no CORS setup is needed.
  // A debrief is written in one request: the physiology replay plus the AI write-up can take longer than
  // Next.js's default 30 s proxy patience, which surfaced as an HTTP 500 on the debrief page.
  experimental: { proxyTimeout: 120_000 },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default nextConfig;
