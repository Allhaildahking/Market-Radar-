import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  reactStrictMode: true,
  // Keep CI and constrained free build containers within their process limits.
  experimental: { cpus: 1, workerThreads: false },
};

export default nextConfig;
