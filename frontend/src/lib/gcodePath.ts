// lib/gcodePath.ts : parseur rapide de G-code GRBL pour la simulation du tracé.
// Gère l'état modal (G0/G1, X, Y, S, M3/M4/M5, G90/G91), les commentaires ';'
// et '(...)', ainsi que l'ignorance des lignes système '$...'.

export interface PathSegment {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  burn: boolean;
  s: number;
}

export interface ParsedPath {
  segments: PathSegment[];
  burnMm: number; // longueur totale laser allumé
  travelMm: number; // longueur totale laser éteint
  bbox: [number, number, number, number] | null; // emprise des segments BRÛLÉS
  sMax: number; // S maximum rencontré (pour l'échelle de couleur)
}

export function parseGcode(text: string): ParsedPath {
  const segments: PathSegment[] = [];
  let burnMm = 0;
  let travelMm = 0;
  let sMax = 0;

  let minX = Number.POSITIVE_INFINITY;
  let minY = Number.POSITIVE_INFINITY;
  let maxX = Number.NEGATIVE_INFINITY;
  let maxY = Number.NEGATIVE_INFINITY;
  let hasBurn = false;

  // État modal GRBL au départ : (0, 0), G0, S0, laser éteint, G90 (absolu).
  let x = 0;
  let y = 0;
  let motion: 0 | 1 = 0;
  let s = 0;
  let laserOn = false;
  let relative = false;

  const len = text.length;
  let pos = 0;

  while (pos < len) {
    let lineEnd = text.indexOf("\n", pos);
    if (lineEnd === -1) lineEnd = len;

    // Ignore les espaces en début de ligne (y compris \r et \t).
    let i = pos;
    while (i < lineEnd && text.charCodeAt(i) <= 32) i++;

    if (i < lineEnd) {
      const first = text.charCodeAt(i);
      // Ignore les commentaires ';', les commandes GRBL '$...' / '$J=...' et '%'.
      if (first !== 59 && first !== 36 && first !== 37) {
        let hasX = false;
        let hasY = false;
        let wordX = 0;
        let wordY = 0;

        while (i < lineEnd) {
          const c = text.charCodeAt(i);
          if (c <= 32) {
            i++;
            continue;
          }
          if (c === 59) {
            // ';' : fin de ligne en commentaire
            break;
          }
          if (c === 40) {
            // '(' : commentaire entre parenthèses jusqu'à ')'
            i++;
            while (i < lineEnd && text.charCodeAt(i) !== 41) i++;
            if (i < lineEnd) i++;
            continue;
          }

          const upper = c >= 97 && c <= 122 ? c - 32 : c;
          if (upper >= 65 && upper <= 90) {
            i++;
            while (i < lineEnd && (text.charCodeAt(i) === 32 || text.charCodeAt(i) === 9)) i++;

            const numStart = i;
            if (i < lineEnd) {
              const sc = text.charCodeAt(i);
              if (sc === 43 || sc === 45) i++; // '+' ou '-'
            }
            let hasDigits = false;
            while (i < lineEnd) {
              const dc = text.charCodeAt(i);
              if (dc >= 48 && dc <= 57) {
                hasDigits = true;
                i++;
              } else {
                break;
              }
            }
            if (i < lineEnd && text.charCodeAt(i) === 46) {
              // '.'
              i++;
              while (i < lineEnd) {
                const dc = text.charCodeAt(i);
                if (dc >= 48 && dc <= 57) {
                  hasDigits = true;
                  i++;
                } else {
                  break;
                }
              }
            }
            if (hasDigits && i < lineEnd) {
              const ec = text.charCodeAt(i);
              if (ec === 101 || ec === 69) {
                let j = i + 1;
                if (j < lineEnd && (text.charCodeAt(j) === 43 || text.charCodeAt(j) === 45)) j++;
                let expDigits = false;
                while (j < lineEnd && text.charCodeAt(j) >= 48 && text.charCodeAt(j) <= 57) {
                  expDigits = true;
                  j++;
                }
                if (expDigits) i = j;
              }
            }

            if (!hasDigits) continue;
            const val = Number(text.slice(numStart, i));
            if (!Number.isFinite(val)) continue;

            if (upper === 71) {
              // G
              if (val === 0) motion = 0;
              else if (val === 1) motion = 1;
              else if (val === 90) relative = false;
              else if (val === 91) relative = true;
            } else if (upper === 77) {
              // M
              if (val === 3 || val === 4) laserOn = true;
              else if (val === 5) laserOn = false;
            } else if (upper === 83) {
              // S
              s = val;
              if (val > sMax) sMax = val;
            } else if (upper === 88) {
              // X
              wordX = val;
              hasX = true;
            } else if (upper === 89) {
              // Y
              wordY = val;
              hasY = true;
            }
          } else {
            i++;
          }
        }

        if (hasX || hasY) {
          const nx = hasX ? (relative ? x + wordX : wordX) : x;
          const ny = hasY ? (relative ? y + wordY : wordY) : y;
          const dx = nx - x;
          const dy = ny - y;
          if (dx !== 0 || dy !== 0) {
            const burn = motion === 1 && laserOn && s > 0;
            const dist = Math.hypot(dx, dy);
            segments.push({ x0: x, y0: y, x1: nx, y1: ny, burn, s: burn ? s : 0 });
            if (burn) {
              burnMm += dist;
              hasBurn = true;
              if (x < minX) minX = x;
              if (nx < minX) minX = nx;
              if (y < minY) minY = y;
              if (ny < minY) minY = ny;
              if (x > maxX) maxX = x;
              if (nx > maxX) maxX = nx;
              if (y > maxY) maxY = y;
              if (ny > maxY) maxY = ny;
            } else {
              travelMm += dist;
            }
            x = nx;
            y = ny;
          }
        }
      }
    }

    pos = lineEnd + 1;
  }

  return {
    segments,
    burnMm,
    travelMm,
    bbox: hasBurn ? [minX, minY, maxX, maxY] : null,
    sMax,
  };
}
