/** @type {import('next').NextConfig} */
const nextConfig = {
  // Standalone output keeps the docker image lean (~150 MB instead of ~600 MB).
  output: "standalone",
  reactStrictMode: true,
  // Allow the in-container build to skip type-check failures only if the env
  // override is set; default keeps it strict.
  typescript: {
    ignoreBuildErrors: process.env.SHARKHOUSE_SKIP_TYPECHECK === "1",
  },
  eslint: {
    ignoreDuringBuilds: true,
  },
};

export default nextConfig;
