import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Standalone output gives a small self-contained server for the Cloud Run image.
  output: "standalone",
  poweredByHeader: false,
  async redirects() {
    // JNM stock was renamed TSD (Tanish Solar Design) stock; keep old bookmarks working.
    return [{ source: "/app/jnm-stock", destination: "/app/tsd-stock", permanent: true }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "X-Frame-Options", value: "DENY" },
        ],
      },
    ];
  },
};

export default nextConfig;
