import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  async rewrites() {
    const origin = process.env.API_ORIGIN?.replace(/\/$/, "");
    if (!origin) return [];
    if (!/^https:\/\/[a-z0-9.-]+$/i.test(origin)) throw new Error("Invalid API_ORIGIN");
    return ["/api/:path*", "/health", "/health/:path*"].map((source) => ({
      source,
      destination: origin + source,
    }));
  },
  turbopack: {
    root: process.cwd(),
  },
};

export default nextConfig;
