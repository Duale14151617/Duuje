import type { ReactNode } from "react";

/**
 * Shoulder-board insignia drawn as SVG, so there are no image files to ship and it stays sharp at any size.
 * The designs follow the Somali Army rank chart (chevrons, warrant bars, stars, crest, crossed swords).
 *
 * A rank is matched by its NAME first (names are stable even when an administrator renumbers codes) and then by the
 * catalogue position in its code (PA-01 ... PA-18). A rank that matches neither draws nothing, so a rank an administrator
 * adds later never shows a wrong badge.
 */

type Part = "star" | "crest" | "swords";
export interface Insignia { chevrons?: number; bars?: number; parts?: Part[] }

/** Official Puntland Army order (backend/apps/ranks/catalogue.py), position 1 = most junior. */
const BY_POSITION: Record<number, Insignia> = {
  1: {},                                              // Dable: plain board
  2: { chevrons: 1 },                                 // Alifle
  3: { chevrons: 2 },                                 // 2 Alifle
  4: { chevrons: 3 },                                 // Saddex Alifle
  5: { bars: 1 },                                     // Isbatoore
  6: { bars: 2 },                                     // Laba Xarigle
  7: { bars: 3 },                                     // Saddex Xarigle
  8: { parts: ["star"] },                             // Xidigle
  9: { parts: ["star", "star"] },                     // Laba Xidigle
  10: { parts: ["star", "star", "star"] },            // Captain
  11: { parts: ["crest"] },                           // Gaashanle
  12: { parts: ["star", "crest"] },                   // Gaashanle dhexe
  13: { parts: ["star", "star", "crest"] },           // Gaashanle sare
  14: { parts: ["star", "star", "star", "crest"] },   // Sarreye Guuto
  15: { parts: ["crest", "swords"] },                 // Sarreye Gaas
  16: { parts: ["crest", "star", "swords"] },         // Sarreye Guud
  // 17 Commander of the Puntland Defense Forces is an appointment held by a Brigadier General, so it wears that board.
  17: { parts: ["star", "star", "star", "crest"] },
  // 18 President / Commander-in-Chief: supreme commander, so the highest board (provisional design until the institution supplies one).
  18: { parts: ["crest", "star", "star", "star", "swords"] },
};

const key = (s: string) => s.replace(/\(.*?\)/g, "").toLowerCase().replace(/[^a-z0-9]/g, "");
const NAMES: [string[], number][] = [
  [["dable"], 1], [["alifle"], 2], [["2alifle", "laba alifle"], 3], [["saddexalifle", "3alifle"], 4], [["isbatoore"], 5],
  [["labaxarigle", "labaxadhigle", "ladaxadhigle"], 6], [["saddexxarigle", "saddexxadhigle"], 7], [["xidigle", "xidige"], 8],
  [["labaxidigle", "labaxidige"], 9], [["captain", "saddexxidigle"], 10], [["gaashanle", "gaashaanle"], 11],
  [["gaashanledhexe", "gaashaanledhexe"], 12], [["gaashanlesare", "gaashaanlesare"], 13],
  [["sarreyeguuto", "sarreeyeguuto"], 14], [["sarreyegaas", "sarreeyegaas"], 15], [["sarreyeguud", "sarreeyeguud"], 16],
  [["commanderofthepuntlanddefenseforces", "commanderofthepuntlanddefenceforces"], 17], [["presidentcommanderinchief", "commanderinchief"], 18],
];
const BY_NAME = new Map<string, number>(NAMES.flatMap(([names, pos]) => names.map((n) => [key(n), pos] as [string, number])));

export function insigniaFor(rank: { code?: string | null; name_en?: string | null; name_so?: string | null }): Insignia | null {
  for (const n of [rank.name_en, rank.name_so]) {
    const pos = n ? BY_NAME.get(key(n)) : undefined;
    if (pos) return BY_POSITION[pos];
  }
  const m = /^PA-(\d{1,2})$/.exec(rank.code ?? "");
  return m && BY_POSITION[Number(m[1])] ? BY_POSITION[Number(m[1])] : null;
}

const GOLD = "#e2b33c";
const star = (cx: number, cy: number, r: number): string => {
  const pts: string[] = [];
  for (let i = 0; i < 10; i++) {
    const a = (Math.PI / 5) * i - Math.PI / 2, rad = i % 2 === 0 ? r : r * 0.42;
    pts.push(`${(cx + rad * Math.cos(a)).toFixed(2)},${(cy + rad * Math.sin(a)).toFixed(2)}`);
  }
  return pts.join(" ");
};

const H = { star: 7, crest: 10, swords: 8 } as const;

function Board({ spec }: { spec: Insignia }): ReactNode {
  const els: ReactNode[] = [];
  const cx = 16;
  if (spec.chevrons) {
    for (let i = 0; i < spec.chevrons; i++) {
      const y = 36 + i * 5 - (spec.chevrons - 1) * 2.5;
      els.push(<polyline key={`c${i}`} points={`${cx - 8},${y} ${cx},${y + 5} ${cx + 8},${y}`} fill="none" stroke={GOLD} strokeWidth="1.7" strokeLinejoin="miter" />);
    }
  }
  if (spec.bars) {
    const w = 3.4, gap = 1.1, total = spec.bars * w + (spec.bars - 1) * gap;
    for (let i = 0; i < spec.bars; i++) els.push(<rect key={`b${i}`} x={cx - total / 2 + i * (w + gap)} y={22} width={w} height={26} fill={GOLD} />);
  }
  if (spec.parts) {
    const gap = 1.8;
    const total = spec.parts.reduce((n, p) => n + H[p], 0) + (spec.parts.length - 1) * gap;
    let y = 58 - total; // content is bottom-aligned, as on the printed chart
    spec.parts.forEach((p, i) => {
      const h = H[p], mid = y + h / 2;
      if (p === "star") els.push(<polygon key={i} points={star(cx, mid, 3.7)} fill={GOLD} stroke="#8a6a12" strokeWidth="0.3" />);
      if (p === "crest") {
        els.push(<circle key={i} cx={cx} cy={mid} r={5} fill={GOLD} stroke="#8a6a12" strokeWidth="0.35" />);
        els.push(<circle key={`${i}i`} cx={cx} cy={mid} r={2.9} fill="#7a1f1f" />);
        els.push(<circle key={`${i}d`} cx={cx} cy={mid} r={1.1} fill={GOLD} />);
      }
      if (p === "swords") {
        els.push(<path key={i} d={`M${cx - 7},${y} L${cx + 7},${y + h} M${cx + 7},${y} L${cx - 7},${y + h}`} stroke={GOLD} strokeWidth="1.5" strokeLinecap="round" />);
      }
      y += h + gap;
    });
  }
  return <>{els}</>;
}

/** The shoulder board for a rank. Draws nothing when the rank is not recognised. */
export function RankInsignia({ rank, height = 28 }: { rank: { code?: string | null; name_en?: string | null; name_so?: string | null }; height?: number }) {
  const spec = insigniaFor(rank);
  if (!spec) return null;
  return (
    <svg className="rank-insignia" viewBox="0 0 32 62" height={height} width={(height * 32) / 62} aria-hidden="true" focusable="false">
      <path d="M2 9 L7 2 H25 L30 9 V60 H2 Z" fill="var(--rank-board, #46644f)" stroke={GOLD} strokeWidth="0.8" />
      <circle cx="16" cy="7.4" r="2.2" fill={GOLD} />
      <Board spec={spec} />
    </svg>
  );
}

/** Insignia beside the rank text. The text always stays, so nothing depends on the picture. */
export function RankBadge({ rank, label, height = 28 }: { rank: { code?: string | null; name_en?: string | null; name_so?: string | null }; label: ReactNode; height?: number }) {
  return (
    <span className="rank-badge">
      <RankInsignia rank={rank} height={height} />
      <span>{label}</span>
    </span>
  );
}
