// ConfirmRunModal : récapitulatif de sécurité avant le lancement d'un job
// (ARCHITECTURE.md §10). Affiche matériau, type d'opération, puissance %,
// vitesse, passes, durée estimée et les avertissements de débordement de zone,
// ainsi que l'état du homing avant job. Les options (homing/cadrage) sont réglées
// en amont par le parent (JobControls) ; cette modale ne fait que récapituler et
// demander la confirmation finale.

import { formatDuration } from "../lib/units";
import type { CutParams, EngraveParams, MaterialPreset, OpKind, PreparedJob } from "../types";

export interface ConfirmRunElement {
  name: string;
  op: string;
  w: number;
  h: number;
}

export interface ConfirmRunModalProps {
  /** Affiche la modale si vrai. */
  open: boolean;
  /** Titre de la modale (défaut : « Confirmer le lancement »). */
  title?: string;
  /** Preset matériau sélectionné (ou null si aucun). */
  preset: MaterialPreset | null;
  /** Type d'opération (gravure / découpe). */
  op: OpKind;
  /** Paramètres de gravure résultants (puissance/vitesse/passes). */
  params: EngraveParams;
  /** Paramètres de découpe du contour. */
  cut: CutParams;
  /** Job préparé (durée estimée + avertissements), null si non préparé. */
  prepared: PreparedJob | null;
  /** Homing avant job (réglé en amont ; récapitulé ici). */
  homeBefore: boolean;
  /** Miroir gauche/droite activé. */
  mirror?: boolean;
  /** Liste compacte des éléments du job. */
  elements?: ConfirmRunElement[];
  /** Confirme et lance le job. */
  onConfirm: () => void;
  /** Annule et ferme la modale. */
  onCancel: () => void;
}

function elementOpLabel(op: string): string {
  if (op === "engrave") return "Graver";
  if (op === "cut") return "Découper";
  if (op === "engrave_cut") return "Graver + découper";
  return op;
}

function formatMm(v: number): number {
  return Math.round(v * 10) / 10;
}

export function ConfirmRunModal({
  open,
  title,
  preset,
  op,
  params,
  cut,
  prepared,
  homeBefore,
  mirror,
  elements,
  onConfirm,
  onCancel,
}: ConfirmRunModalProps) {
  if (!open) return null;

  const warnings = prepared?.warnings ?? [];
  const hasWarnings = warnings.length > 0;
  const materialName = preset?.name ?? "Aucun (valeurs par défaut)";
  const doesEngrave = op !== "cut";
  const doesCut = op !== "engrave";
  const opLabel =
    op === "cut" ? "Découpe du contour" : op === "engrave_cut" ? "Gravure + découpe" : "Gravure";

  return (
    // Calque modal plein écran (clic sur le fond = annuler).
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
      role="dialog"
      aria-modal="true"
      aria-label="Confirmation avant lancement"
      onClick={onCancel}
    >
      <div
        className="w-full max-w-md rounded-xl border border-slate-700 bg-slate-800 p-5 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 className="mb-1 text-lg font-bold text-slate-100">
          {title ?? "Confirmer le lancement"}
        </h2>
        <p className="mb-4 text-sm text-slate-400">
          Vérifiez les paramètres avant de lancer le laser.
        </p>

        {/* Avertissements (débordement zone, etc.) en ROUGE et en haut. */}
        {hasWarnings && (
          <div className="mb-4 rounded-md border border-red-500/70 bg-red-950/50 p-3">
            <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-red-300">
              ⚠ Avertissements
            </p>
            <ul className="list-inside list-disc space-y-0.5 text-xs text-red-200">
              {warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          </div>
        )}

        {/* Alerte miroir activé. */}
        {mirror && (
          <div className="mb-4 rounded-md border border-amber-500/70 bg-amber-500/20 px-3 py-2 text-xs font-semibold text-amber-200">
            🪞 Miroir ACTIVÉ : gravure inversée gauche/droite
          </div>
        )}

        {/* Liste compacte des éléments. */}
        {elements && elements.length > 0 && (
          <div className="mb-4 rounded-md border border-slate-700 bg-slate-900/50 p-2.5">
            <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-400">
              Éléments ({elements.length})
            </p>
            <ul className="max-h-32 space-y-0.5 overflow-y-auto text-xs text-slate-200">
              {elements.map((el, i) => (
                <li key={i} className="truncate">
                  <span className="font-medium text-slate-100">{el.name || "Élément"}</span>
                  {" : "}
                  {elementOpLabel(el.op)}, {formatMm(el.w)}×{formatMm(el.h)} mm
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Récapitulatif des paramètres du job. */}
        <dl className="mb-4 grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
          <dt className="text-slate-400">Matériau</dt>
          <dd className="text-right font-medium text-slate-100">
            {materialName}
          </dd>

          <dt className="text-slate-400">Opération</dt>
          <dd className="text-right font-medium text-slate-100">{opLabel}</dd>

          {doesEngrave && (
            <>
              <dt className="text-slate-400">Gravure</dt>
              <dd className="text-right font-mono text-slate-100">
                {params.power} % · {params.speed} mm/min · {params.passes}×
              </dd>
            </>
          )}

          {doesCut && (
            <>
              <dt className="text-slate-400">Découpe contour</dt>
              <dd className="text-right font-mono text-slate-100">
                {cut.power} % · {cut.speed} mm/min · {cut.passes}×
                {cut.margin_mm ? ` · marge ${cut.margin_mm} mm` : ""}
              </dd>
            </>
          )}

          <dt className="text-slate-400">Durée estimée</dt>
          <dd className="text-right font-mono text-slate-100">
            {prepared ? formatDuration(prepared.est_time_s) : "Non estimée"}
          </dd>

          <dt className="text-slate-400">Référencement ($H)</dt>
          <dd className="text-right font-medium text-slate-100">
            {homeBefore ? "Oui (avant le job)" : "Non"}
          </dd>
        </dl>

        {/* Avertissement de sécurité du matériau. */}
        {preset?.safety && (
          <p className="mb-3 rounded-md bg-amber-500/10 px-2 py-1.5 text-xs text-amber-300">
            ⚠ {preset.safety}
          </p>
        )}

        {/* Rappel de sécurité (laser diode sans assistance d'air : risque de flamme). */}
        <ul className="mb-3 list-none space-y-0.5 rounded-md border border-slate-700 bg-slate-900/60 px-2 py-1.5 text-[11px] text-slate-400">
          <li>✓ Mise au point faite, pièce bien à plat et immobile</li>
          <li>✓ Pièce aérée (fumées), lunettes de protection</li>
          <li>✓ Tu restes près de la machine pendant tout le job</li>
        </ul>

        {/* Actions Annuler / Confirmer. */}
        <div className="flex gap-2">
          <button
            type="button"
            onClick={onCancel}
            className="flex-1 rounded-md border border-slate-600 bg-slate-700/50 px-3 py-2 text-sm font-semibold text-slate-200 transition hover:bg-slate-700"
          >
            Annuler
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className="flex-1 rounded-md bg-green-600 px-3 py-2 text-sm font-semibold text-white transition hover:bg-green-500"
          >
            Confirmer et lancer
          </button>
        </div>
      </div>
    </div>
  );
}

export default ConfirmRunModal;
