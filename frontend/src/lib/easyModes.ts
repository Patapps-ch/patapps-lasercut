// lib/easyModes.ts : modes faciles guides pour la gravure LED et retroeclairage.

export type EasyModeId = "led-plaque" | "led-trait" | "led-lithophane" | "peint-au-dos";

export interface EasyMode {
  id: EasyModeId;
  icon: string;
  title: string;
  summary: string;
  material: string;
  presetId: string;
  mirror: boolean;
  engraveMode: "normal" | "lithophane" | "trace";
  reliefLevels?: number;
  steps: string[]; // check-list de préparation, dans l'ordre
}

const EDGELIT_STEPS: string[] = [
  "Prends une plaque transparente à la taille de ton socle (le laser diode ne découpe pas le transparent).",
  "Retire le film protecteur de la face ARRIÈRE, colle du scotch de peinture bien à plat, sans bulles.",
  "Noircis le scotch au marqueur indélébile (une couche bien couvrante).",
  "Pose la plaque face masquée vers le laser et fais la mise au point sur le scotch.",
  "Fais d'abord la grille de test (Outils) sur une chute masquée de la même façon.",
  "Grave, décolle le scotch, nettoie à l'alcool, puis glisse la plaque dans le socle (face gravée à l'arrière).",
];

export const EASY_MODES: EasyMode[] = [
  {
    id: "led-plaque",
    icon: "💡",
    title: "Plaque LED",
    summary: "Un motif qui s'illumine dans une plaque transparente posée sur un socle LED.",
    material: "Acrylique transparent 3 à 5 mm, déjà à la taille du socle",
    presetId: "led-edgelit-clear",
    mirror: true,
    engraveMode: "normal",
    steps: [...EDGELIT_STEPS],
  },
  {
    id: "led-trait",
    icon: "✏️",
    title: "Dessin au trait lumineux",
    summary: "Des traits fins qui brillent, idéal pour un SVG ou un DXF au trait. Plus rapide.",
    material: "Acrylique transparent 3 à 5 mm, déjà à la taille du socle",
    presetId: "led-edgelit-clear",
    mirror: true,
    engraveMode: "trace",
    steps: [...EDGELIT_STEPS],
  },
  {
    id: "led-lithophane",
    icon: "🌗",
    title: "Lithophane LED",
    summary: "Une photo qui apparaît quand on l'éclaire par derrière.",
    material: "Acrylique blanc opalin 3 mm",
    presetId: "led-lithophane-opal",
    mirror: false,
    engraveMode: "lithophane",
    reliefLevels: 8,
    steps: [
      "Choisis une photo bien contrastée (visage, animal, paysage avec ciel).",
      "Garde une taille modeste (60 à 80 mm) : la gravure fait plusieurs passes et prend du temps.",
      "Pose la plaque bien à plat, film protecteur retiré, et fais la mise au point dessus.",
      "Vérifie la durée dans « 👁 Voir le tracé » avant de lancer, et reste près de la machine.",
      "Éclaire la plaque PAR DERRIÈRE (lampe, ruban LED, socle) pour voir la photo.",
    ],
  },
  {
    id: "peint-au-dos",
    icon: "🎨",
    title: "Verre ou acrylique peint au dos",
    summary: "La lumière passe à travers le motif gravé dans la peinture.",
    material: "Verre ou acrylique, une face peinte (bombe opaque)",
    presetId: "led-backpainted",
    mirror: true,
    engraveMode: "normal",
    steps: [
      "Peins une face (2 couches de bombe opaque) et laisse bien sécher.",
      "Pose la pièce face peinte vers le laser et fais la mise au point sur la peinture.",
      "Fais la grille de test sur une chute peinte de la même façon.",
      "Grave : le laser retire la peinture là où il y a le motif.",
      "Nettoie doucement, puis éclaire par derrière (ou pose sur un socle LED).",
    ],
  },
];

export function applyEasyModeToLayer<
  T extends { op: string; engrave_mode: string; relief_levels: number },
>(l: T, m: EasyMode): T {
  return {
    ...l,
    op: "engrave",
    engrave_mode: m.engraveMode,
    relief_levels: m.reliefLevels !== undefined ? m.reliefLevels : l.relief_levels,
  };
}
