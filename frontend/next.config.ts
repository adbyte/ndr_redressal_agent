import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  allowedDevOrigins: ["127.0.0.1"],
  async rewrites() {
    const origin = process.env.API_ORIGIN?.replace(/\/$/, "") ||
      (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "");
    if (!origin) return [];
    const httpsOrigin = /^https:\/\/[a-z0-9.-]+$/i.test(origin);
    const localOrigin = /^http:\/\/(127\.0\.0\.1|localhost):[0-9]{1,5}$/i.test(origin);
    if (!httpsOrigin && !localOrigin) throw new Error("Invalid API_ORIGIN");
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
