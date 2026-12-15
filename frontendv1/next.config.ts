import type { NextConfig } from "next";

// Where the FastAPI backend lives, as seen from the Next.js server.
// NOTE: rewrites are compiled into the build (output: 'standalone'), so set
// BACKEND_URL at BUILD time (see Dockerfile ARG). Falls back to
// NEXT_PUBLIC_API_URL, then to local dev.
const BACKEND_URL = (
  process.env.BACKEND_URL ||
  process.env.NEXT_PUBLIC_API_URL ||
  "http://localhost:8000"
).replace(/\/+$/, "");

const nextConfig: NextConfig = {
  /* config options here */
  reactCompiler: true,
  output: 'standalone',
  typescript: {
    ignoreBuildErrors: true,
  },

  // When NEXT_PUBLIC_API_URL is empty the browser calls same-origin paths
  // like /auth/login, which used to 404 inside Next. These rewrites forward
  // them to FastAPI. Only /auth and /api are proxied -- other top-level
  // paths (/exams, /login ...) are Next pages and must stay untouched.
  async rewrites() {
    return [
      { source: "/auth/:path*", destination: `${BACKEND_URL}/auth/:path*` },
      { source: "/api/:path*", destination: `${BACKEND_URL}/:path*` },
    ];
  },
};

export default nextConfig;
