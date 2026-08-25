import type { Metadata, Viewport } from "next";
import { Inter, JetBrains_Mono, Space_Grotesk } from "next/font/google";
import "./globals.css";

// Tres tipografías con tareas separadas:
//   Inter          -> texto de interfaz (etiquetas, botones, mensajes)
//   Space Grotesk  -> identidad: marca, cabeceras de panel y pestañas.
//                     Su carácter técnico sin ser decorativo va con un SDR.
//   JetBrains Mono -> TODA cifra (frecuencias, dB, contadores): monoespaciada
//                     con tabular-nums para que nada salte al refrescar.
// next/font las auto-hospeda y genera un fallback local, así que la app sigue
// funcionando sin red al servir la producción.
const inter = Inter({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});

const grotesk = Space_Grotesk({
  subsets: ["latin"],
  variable: "--font-display",
  display: "swap",
});

const jetbrains = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "receptorFM — BladeRF Control Center",
  description:
    "Receptor y analizador de espectro sobre BladeRF 2.0 micro xA9",
  applicationName: "receptorFM",
};

export const viewport: Viewport = {
  themeColor: "#05070b",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="es">
      <body className={`${inter.variable} ${grotesk.variable} ${jetbrains.variable}`}>
        {children}
      </body>
    </html>
  );
}