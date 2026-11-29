/** @type {import('next').NextConfig} */
const nextConfig = {
  async rewrites() {
    return [
      {
        source: "/search",
        destination: "/api/search",
      },
      {
        source: "/analyze",
        destination: "/api/analyze",
      },
      {
        source: "/trend",
        destination: "/api/trend",
      },
      {
        source: "/patent/:path*",
        destination: "/api/patent/:path*",
      },
      {
        source: "/similarity",
        destination: "/api/similarity",
      },
    ];
  },
};

module.exports = nextConfig;
