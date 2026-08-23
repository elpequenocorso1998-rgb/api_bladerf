/**
 * Iconos SVG en línea, trazo simple (24x24, stroke=currentColor).
 *
 * Sin librería de iconos: son unos pocos glifos y una dependencia más solo
 * para esto no compensa. `currentColor` los hace heredar el color del texto
 * automáticamente, así que funcionan igual en tema claro/oscuro y en
 * cualquier estado (activo, deshabilitado...) sin tocar nada aquí.
 */
import type { SVGProps } from "react";

const base: SVGProps<SVGSVGElement> = {
  width: 16,
  height: 16,
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.8,
  strokeLinecap: "round",
  strokeLinejoin: "round",
};

export const IconWave = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base} {...p}>
    <path d="M2 12c1.5-4 3-4 4.5 0s3 4 4.5 0 3-4 4.5 0 3 4 4.5 0" />
  </svg>
);

export const IconSearch = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base} {...p}>
    <circle cx="11" cy="11" r="7" />
    <path d="M21 21l-4.35-4.35" />
  </svg>
);

export const IconRadio = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base} {...p}>
    <circle cx="12" cy="14" r="2.2" />
    <path d="M4.9 9a10 10 0 0 1 14.2 0M7.8 11.8a6 6 0 0 1 8.4 0" />
    <path d="M12 8V3M9 3h6" />
  </svg>
);

export const IconBroadcast = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base} {...p}>
    <path d="M12 2v20M4.2 6.2a11 11 0 0 0 0 15.6M19.8 6.2a11 11 0 0 1 0 15.6M8 10a5.6 5.6 0 0 0 0 8M16 10a5.6 5.6 0 0 1 0 8" />
    <circle cx="12" cy="6" r="1.6" fill="currentColor" stroke="none" />
  </svg>
);

export const IconMic = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base} {...p}>
    <rect x="9" y="2" width="6" height="12" rx="3" />
    <path d="M5 11a7 7 0 0 0 14 0M12 18v4M9 22h6" />
  </svg>
);

export const IconTower = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base} {...p}>
    <path d="M12 2l7 7-2 2-5-5-5 5-2-2 7-7Z" />
    <path d="M12 8v14M6 22l3-9M18 22l-3-9" />
  </svg>
);

export const IconChip = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base} {...p}>
    <rect x="6" y="6" width="12" height="12" rx="1.5" />
    <path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3" />
  </svg>
);

export const IconDot = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base} {...p} fill="currentColor" stroke="none">
    <circle cx="12" cy="12" r="9" />
  </svg>
);

export const IconKeyboard = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base} {...p}>
    <rect x="2" y="6" width="20" height="12" rx="2" />
    <path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M6 14h12" />
  </svg>
);

export const IconClose = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base} {...p}>
    <path d="M18 6 6 18M6 6l12 12" />
  </svg>
);

export const IconTarget = (p: SVGProps<SVGSVGElement>) => (
  <svg {...base} {...p}>
    <circle cx="12" cy="12" r="8" />
    <circle cx="12" cy="12" r="3" />
    <path d="M12 2v3M12 19v3M2 12h3M19 12h3" />
  </svg>
);
