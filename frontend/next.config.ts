import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The container image runs `node server.js` from the standalone bundle.
  output: "standalone",
};

export default nextConfig;
