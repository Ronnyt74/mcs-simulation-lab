import type { ReactNode } from "react";

/**
 * Hero artwork, left panel: a glossy drawn heart inside a glass sphere, with the devices the lab
 * simulates arranged around it on connector lines. Pure SVG (no photos, no logos), so it stays
 * sharp at any size. The heart beats gently unless the user prefers reduced motion.
 */

const NAVY = "#123f7a";
const SPHERE = { cx: 360, cy: 225, r: 150 };

type Device = { name: string; sub: string; x: number; y: number; label: "left" | "below"; icon: ReactNode };

const DEVICES: Device[] = [
  { name: "ECMO", sub: "VA & VV", x: 175, y: 80, label: "left", icon: <EcmoIcon /> },
  { name: "Impella", sub: "CP · 5.5 · RP", x: 135, y: 215, label: "left", icon: <ImpellaIcon /> },
  { name: "IABP", sub: "Balloon pump", x: 165, y: 350, label: "left", icon: <IabpIcon /> },
  { name: "Durable LVAD", sub: "Speed · flow · PI", x: 255, y: 455, label: "below", icon: <LvadIcon /> },
  { name: "Temporary VAD", sub: "RVAD · LVAD · BiVAD", x: 385, y: 478, label: "below", icon: <TempVadIcon /> },
  { name: "Pacemaker", sub: "Epicardial · TV", x: 508, y: 440, label: "below", icon: <PacerIcon /> },
];

const BADGE_R = 34;

export default function DeviceOrbit() {
  return (
    <figure className="relative">
      <svg viewBox="0 0 560 560" className="h-auto w-full" role="img" aria-labelledby="orbit-title">
        <title id="orbit-title">
          A heart surrounded by the devices the lab simulates: ECMO, Impella, IABP, durable LVAD, temporary VAD and pacemaker.
        </title>
        <defs>
          <radialGradient id="sphereFill" cx="42%" cy="36%" r="70%">
            <stop offset="0%" stopColor="#ffffff" />
            <stop offset="55%" stopColor="#e6f0fb" />
            <stop offset="100%" stopColor="#bcd5ef" />
          </radialGradient>
          <radialGradient id="badgeFill" cx="40%" cy="30%" r="80%">
            <stop offset="0%" stopColor="#ffffff" />
            <stop offset="100%" stopColor="#dce9f7" />
          </radialGradient>
          <radialGradient id="heartBody" cx="38%" cy="34%" r="78%">
            <stop offset="0%" stopColor="#ff9a88" />
            <stop offset="30%" stopColor="#e2483d" />
            <stop offset="68%" stopColor="#ae222b" />
            <stop offset="100%" stopColor="#5e0c15" />
          </radialGradient>
          <linearGradient id="heartShade" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#000" stopOpacity="0" />
            <stop offset="60%" stopColor="#000" stopOpacity="0" />
            <stop offset="100%" stopColor="#2a0006" stopOpacity="0.45" />
          </linearGradient>
          <radialGradient id="raFill" cx="40%" cy="35%" r="80%">
            <stop offset="0%" stopColor="#c8505c" />
            <stop offset="100%" stopColor="#6b1625" />
          </radialGradient>
          <filter id="soft" x="-20%" y="-20%" width="140%" height="140%">
            <feGaussianBlur stdDeviation="6" />
          </filter>
          <filter id="edge" x="-10%" y="-10%" width="120%" height="120%">
            <feGaussianBlur stdDeviation="3" />
          </filter>
          <filter id="drop" x="-30%" y="-30%" width="160%" height="160%">
            <feDropShadow dx="0" dy="6" stdDeviation="7" floodColor="#0b2a55" floodOpacity="0.18" />
          </filter>
        </defs>

        {/* Orbit rings */}
        <circle cx={SPHERE.cx} cy={SPHERE.cy} r={SPHERE.r + 34} fill="none" stroke="#7fb0e3" strokeOpacity="0.35" strokeDasharray="2 7" strokeLinecap="round" />
        <circle cx={SPHERE.cx} cy={SPHERE.cy} r={SPHERE.r + 70} fill="none" stroke="#7fb0e3" strokeOpacity="0.18" />

        {/* Connector lines */}
        {DEVICES.map((d) => {
          const dx = SPHERE.cx - d.x;
          const dy = SPHERE.cy - d.y;
          const len = Math.hypot(dx, dy);
          const ux = dx / len;
          const uy = dy / len;
          const x1 = d.x + ux * (BADGE_R + 4);
          const y1 = d.y + uy * (BADGE_R + 4);
          const x2 = SPHERE.cx - ux * (SPHERE.r + 2);
          const y2 = SPHERE.cy - uy * (SPHERE.r + 2);
          return (
            <g key={`l-${d.name}`}>
              <line x1={x1} y1={y1} x2={x2} y2={y2} stroke="#3b82c4" strokeOpacity="0.55" strokeWidth="1.4" />
              <circle cx={x2} cy={y2} r="3.6" fill="#2f7bd0" />
              <circle cx={x2} cy={y2} r="7" fill="#2f7bd0" fillOpacity="0.18" />
            </g>
          );
        })}

        {/* Glass sphere */}
        <circle cx={SPHERE.cx} cy={SPHERE.cy + 10} r={SPHERE.r} fill="#0b2a55" opacity="0.12" filter="url(#soft)" />
        <circle cx={SPHERE.cx} cy={SPHERE.cy} r={SPHERE.r} fill="url(#sphereFill)" stroke="#9cc3ea" strokeWidth="1.5" />
        <ellipse cx={SPHERE.cx - 55} cy={SPHERE.cy - 95} rx="62" ry="22" fill="#fff" opacity="0.7" transform={`rotate(-28 ${SPHERE.cx - 55} ${SPHERE.cy - 95})`} filter="url(#soft)" />

        {/* Heart */}
        <g transform={`translate(${SPHERE.cx} ${SPHERE.cy + 4}) scale(0.68) translate(-205 -232)`}>
          <g className="hero-heartbeat">
            <Heart />
          </g>
        </g>

        {/* Device badges */}
        {DEVICES.map((d) => (
          <g key={d.name}>
            <circle cx={d.x} cy={d.y} r={BADGE_R} fill="url(#badgeFill)" stroke="#a9c9ea" strokeWidth="1.5" filter="url(#drop)" />
            <circle cx={d.x} cy={d.y} r={BADGE_R - 5} fill="none" stroke="#ffffff" strokeWidth="1.5" />
            <g transform={`translate(${d.x} ${d.y})`}>{d.icon}</g>
            {d.label === "left" ? (
              <>
                <text x={d.x - BADGE_R - 12} y={d.y - 2} textAnchor="end" fontSize="16" fontWeight="700" fill={NAVY}>
                  {d.name}
                </text>
                <text x={d.x - BADGE_R - 12} y={d.y + 15} textAnchor="end" fontSize="11.5" fill="#475d7a">
                  {d.sub}
                </text>
              </>
            ) : (
              <>
                <text x={d.x} y={d.y + BADGE_R + 20} textAnchor="middle" fontSize="15" fontWeight="700" fill={NAVY}>
                  {d.name}
                </text>
                <text x={d.x} y={d.y + BADGE_R + 35} textAnchor="middle" fontSize="11.5" fill="#475d7a">
                  {d.sub}
                </text>
              </>
            )}
          </g>
        ))}
      </svg>
    </figure>
  );
}

/** A rounded vessel drawn as a tube: dark base, lighter core offset to the upper left, thin specular line. */
function Tube({ d, w, base, core, dx = -0.18, dy = -0.12 }: { d: string; w: number; base: string; core: string; dx?: number; dy?: number }) {
  return (
    <g fill="none" strokeLinecap="round" strokeLinejoin="round">
      <path d={d} stroke={base} strokeWidth={w} />
      <path d={d} stroke={core} strokeWidth={w * 0.55} transform={`translate(${w * dx} ${w * dy})`} />
      <path d={d} stroke="#ffffff" strokeOpacity="0.35" strokeWidth={w * 0.12} transform={`translate(${w * dx * 1.6} ${w * dy * 1.6})`} />
    </g>
  );
}

const RED = { base: "#8e1622", core: "#e0473f" };
const BLUE = { base: "#1b3a8f", core: "#4f7fe0" };

/** Anterior view of the heart and great vessels (drawn in a 410 x 450 box). */
function Heart() {
  const body =
    "M120,200 C80,215 68,272 88,318 C110,372 176,412 246,430 C263,434 275,427 283,412 C314,356 340,296 331,240 C325,200 301,178 270,175 C250,172 235,180 222,190 C200,182 160,182 120,200 Z";
  return (
    <g>
      {/* Back vessels */}
      <Tube d="M238,152 C212,144 190,146 170,156" w={21} {...BLUE} />
      <Tube d="M252,144 C282,134 308,138 334,154" w={21} {...BLUE} />
      <Tube d="M134,228 C130,170 130,120 136,74" w={30} {...BLUE} />
      <Tube d="M126,344 C124,360 122,372 120,386" w={26} {...BLUE} />
      <Tube d="M236,98 L228,48" w={14} {...RED} />
      <Tube d="M264,78 L265,34" w={14} {...RED} />
      <Tube d="M292,82 L303,42" w={14} {...RED} />
      <Tube d="M228,238 C222,182 220,128 242,100 C260,74 302,74 316,100 C324,118 323,140 318,164" w={40} {...RED} />

      {/* Left atrial appendage peeking out on the right */}
      <path d="M300,190 C320,180 344,192 341,214 C338,232 318,236 305,224 Z" fill="url(#raFill)" />

      {/* Ventricles */}
      <path d={body} fill="url(#heartBody)" />
      <path d={body} fill="url(#heartShade)" />
      {/* Right atrium */}
      <path d="M120,200 C82,212 70,265 86,312 C100,332 122,336 140,326 C152,290 154,240 142,205 Z" fill="url(#raFill)" opacity="0.75" filter="url(#edge)" />
      <path d={body} fill="none" stroke="#4a0910" strokeOpacity="0.45" strokeWidth="2" />

      {/* Pulmonary trunk rising from the right ventricle, in front of the aortic root */}
      <Tube d="M196,238 C192,196 210,166 246,146" w={34} {...BLUE} />

      {/* Coronaries: LAD in the interventricular groove with diagonals, RCA in the AV groove */}
      <g fill="none" strokeLinecap="round">
        <path d="M226,206 C246,258 240,332 264,414" stroke="#f3c977" strokeOpacity="0.45" strokeWidth="7" />
        <path d="M226,206 C246,258 240,332 264,414" stroke="#8a0c18" strokeWidth="3" />
        <path d="M238,262 C258,270 280,274 304,270" stroke="#9d0f1c" strokeWidth="2.2" />
        <path d="M246,318 C266,322 284,320 300,312" stroke="#9d0f1c" strokeWidth="2" />
        <path d="M150,214 C138,262 142,312 166,356" stroke="#9d0f1c" strokeWidth="2.6" />
      </g>

      {/* Highlights */}
      <ellipse cx="185" cy="250" rx="42" ry="20" fill="#fff" opacity="0.3" transform="rotate(-32 185 250)" filter="url(#soft)" />
      <ellipse cx="290" cy="230" rx="16" ry="8" fill="#fff" opacity="0.28" transform="rotate(-40 290 230)" filter="url(#soft)" />
    </g>
  );
}

/* Device glyphs, drawn around (0, 0) in a ~44 px box. */

function EcmoIcon() {
  return (
    <g fill="none" strokeLinecap="round" strokeLinejoin="round">
      <path d="M-16,14 C-22,4 -20,-10 -10,-14" stroke="#2f5fc4" strokeWidth="3" />
      <path d="M12,-12 C20,-16 22,-4 18,6" stroke="#c42b32" strokeWidth="3" />
      <circle cx="-8" cy="8" r="8" fill="#fff" stroke={NAVY} strokeWidth="2.4" />
      <path d="M-8,8 m-4,0 a4,4 0 1,1 4,4" stroke={NAVY} strokeWidth="1.6" />
      <rect x="2" y="-16" width="12" height="24" rx="3" fill="#fde7e7" stroke={NAVY} strokeWidth="2.4" />
      <path d="M5,-10 h6 M5,-5 h6 M5,0 h6" stroke="#c42b32" strokeWidth="1.4" />
      <path d="M0,8 h2" stroke={NAVY} strokeWidth="2.4" />
    </g>
  );
}

function ImpellaIcon() {
  return (
    <g fill="none" strokeLinecap="round" strokeLinejoin="round">
      <path d="M-18,18 L4,-4" stroke="#7b8ba3" strokeWidth="3" />
      <path d="M2,-2 L12,-12" stroke={NAVY} strokeWidth="6" />
      <path d="M5,-5 l4,-4" stroke="#9fc1ea" strokeWidth="2" />
      <path d="M12,-12 C17,-17 20,-12 17,-9 C15,-7 12,-9 14,-11" stroke={NAVY} strokeWidth="2.2" />
    </g>
  );
}

function IabpIcon() {
  return (
    <g fill="none" strokeLinecap="round">
      <path d="M-19,19 L17,-17" stroke="#7b8ba3" strokeWidth="2.4" />
      <ellipse cx="3" cy="-3" rx="16" ry="5" transform="rotate(-45 3 -3)" fill="#d6e8fb" stroke={NAVY} strokeWidth="2.2" />
      <path d="M-6,6 L12,-12" stroke={NAVY} strokeOpacity="0.4" strokeWidth="1.2" />
    </g>
  );
}

function LvadIcon() {
  return (
    <g fill="none" strokeLinecap="round">
      <path d="M8,-6 C16,-14 14,-22 4,-22" stroke="#7b8ba3" strokeWidth="4" />
      <path d="M-4,10 C-10,18 -18,18 -20,14" stroke="#7b8ba3" strokeWidth="2" />
      <circle cx="0" cy="2" r="12" fill="#eef3f9" stroke={NAVY} strokeWidth="2.6" />
      <circle cx="0" cy="2" r="5" fill="#fff" stroke={NAVY} strokeWidth="2" />
      <circle cx="0" cy="2" r="1.6" fill={NAVY} />
    </g>
  );
}

function TempVadIcon() {
  return (
    <g fill="none" strokeLinecap="round">
      <path d="M0,-12 V-22" stroke="#2f5fc4" strokeWidth="3.2" />
      <path d="M11,4 H21" stroke="#c42b32" strokeWidth="3.2" />
      <circle cx="0" cy="2" r="13" fill="#fff" stroke={NAVY} strokeWidth="2.6" />
      <path d="M0,2 C4,-4 9,-2 9,2 M0,2 C-4,8 -9,6 -9,2 M0,2 C6,6 4,11 0,11 M0,2 C-6,-2 -4,-7 0,-7" stroke={NAVY} strokeWidth="1.6" />
    </g>
  );
}

function PacerIcon() {
  return (
    <g fill="none" strokeLinecap="round" strokeLinejoin="round">
      <rect x="-18" y="-10" width="16" height="22" rx="4" fill="#eef3f9" stroke={NAVY} strokeWidth="2.4" />
      <path d="M-2,-4 C8,-6 10,-14 18,-16" stroke="#7b8ba3" strokeWidth="2" />
      <path d="M-2,4 C8,4 12,10 18,12" stroke="#7b8ba3" strokeWidth="2" />
      <path d="M-15,3 h3 l2,-7 l3,10 l2,-3 h2" stroke="#c42b32" strokeWidth="1.6" />
    </g>
  );
}
