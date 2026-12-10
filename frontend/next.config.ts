import type { NextConfig } from "next";

const backend = process.env.BACKEND_HTTP_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Browser calls to /api/* (AI care-team orders, LiveKit tokens, timeline) are proxied to the
  // backend, so no CORS setup is needed.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default nextConfig;
