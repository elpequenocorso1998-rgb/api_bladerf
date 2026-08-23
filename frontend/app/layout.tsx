import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "receptorFM — BladeRF Control Center",
  description:
    "Receptor y analizador de espectro sobre BladeRF 2.0 micro xA9",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="es">
      <body>{children}</body>
    </html>
  );
}
