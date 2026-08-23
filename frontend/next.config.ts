import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // `standalone` deja en .next/standalone un servidor autocontenido: es lo
  // que copia la etapa final del Dockerfile para que la imagen no arrastre
  // todo node_modules.
  output: "standalone",
  reactStrictMode: true,
};

export default nextConfig;
