// HelpModal : modale d'aide integree pour debutants (etapes, modes, raccourcis, securite).

import { useEffect } from "react";

export interface HelpModalProps {
  /** Affiche la modale si vrai. */
  open: boolean;
  /** Ferme la modale. */
  onClose: () => void;
}

export function HelpModal({ open, onClose }: HelpModalProps) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    // Voile plein ecran (clic sur le fond = fermer).
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="help-modal-title"
      onClick={onClose}
    >
      <div
        className="flex max-h-[80vh] w-full max-w-[40rem] flex-col rounded-xl border border-slate-700 bg-slate-800 p-5 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-3 shrink-0">
          <h2 id="help-modal-title" className="text-lg font-bold text-slate-100">
            Aide Patapps LaserCut
          </h2>
          <p className="text-sm text-slate-400">
            Guide rapide pour préparer et lancer une gravure ou une découpe.
          </p>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto pr-1 text-sm text-slate-200">
          <section className="space-y-1.5">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-cyan-400">
              1. Les 3 étapes
            </h3>
            <ul className="list-disc space-y-1 pl-5 text-slate-300">
              <li>
                <strong className="text-slate-100">1 · Composer :</strong> importe des images,
                SVG, PDF ou DXF. Clique sur un élément pour choisir Graver, Découper ou Les deux,
                sa taille et sa position (glisser sur l&apos;aperçu ou flèches du clavier).
              </li>
              <li>
                <strong className="text-slate-100">2 · Régler :</strong> choisis le matériau
                (preset), puis ajuste la profondeur de gravure et les réglages de découpe.
              </li>
              <li>
                <strong className="text-slate-100">3 · Lancer :</strong> connecte la machine,
                clique « Lancer » (le job est préparé automatiquement), vérifie le récapitulatif,
                puis confirme.
              </li>
            </ul>
          </section>

          <section className="space-y-1.5">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-cyan-400">
              2. Avant de graver
            </h3>
            <ul className="list-disc space-y-1 pl-5 text-slate-300">
              <li>
                « 👁 Voir le tracé » montre le vrai trajet du laser, dans l&apos;ordre.
              </li>
              <li>
                Le job est refusé s&apos;il sort de la plaque 100 × 100 mm : « Ramener dans la
                plaque » corrige l&apos;élément.
              </li>
              <li>
                Une grille de test (dans Outils) permet de trouver la bonne puissance et la bonne
                vitesse sur une chute du matériau.
              </li>
            </ul>
          </section>

          <section className="space-y-1.5">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-cyan-400">
              3. Modes de gravure (menu « Mode » d&apos;un élément)
            </h3>
            <ul className="list-disc space-y-1 pl-5 text-slate-300">
              <li>
                <strong className="text-slate-100">Gravure normale :</strong> balayage ligne par
                ligne (photos, aplats).
              </li>
              <li>
                <strong className="text-slate-100">Tracé des contours :</strong> le laser suit les
                traits (dessins au trait SVG/DXF), beaucoup plus rapide.
              </li>
              <li>
                <strong className="text-slate-100">Relief 3D (bois) et Lithophane :</strong> pour
                le bois en relief ou l&apos;acrylique blanc opalin rétroéclairé ; plusieurs passes,
                donc plus long.
              </li>
            </ul>
          </section>

          <section className="space-y-1.5">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-cyan-400">
              4. Découpe
            </h3>
            <ul className="list-disc space-y-1 pl-5 text-slate-300">
              <li>
                Toute la gravure est faite avant les découpes. Les trous (œillets, intérieur des
                lettres) sont découpés avant les contours.
              </li>
              <li>
                <strong className="text-slate-100">Ponts de maintien :</strong> petites attaches
                pour que la pièce ne tombe pas pendant la coupe ; à détacher au cutter. Pour un
                pochoir, choisis « Ponts sur : les îlots » : l&apos;intérieur des lettres reste attaché à la plaque.
              </li>
              <li>
                <strong className="text-slate-100">Miroir :</strong> pour graver la face arrière
                d&apos;une plaque transparente. Pour une déco éclairée par la tranche : masque au
                scotch de peinture noirci au marqueur, face masquée vers le laser.
              </li>
            </ul>
          </section>

          <section className="space-y-1.5">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-cyan-400">
              5. Raccourcis clavier (élément sélectionné)
            </h3>
            <ul className="list-disc space-y-1 pl-5 text-slate-300">
              <li>
                <kbd className="rounded border border-slate-600 bg-slate-900 px-1.5 py-0.5 font-mono text-xs text-slate-100">
                  Flèches
                </kbd>{" "}
                : déplacer de 1 mm
              </li>
              <li>
                <kbd className="rounded border border-slate-600 bg-slate-900 px-1.5 py-0.5 font-mono text-xs text-slate-100">
                  Maj + flèches
                </kbd>{" "}
                : déplacer de 10 mm
              </li>
              <li>
                <kbd className="rounded border border-slate-600 bg-slate-900 px-1.5 py-0.5 font-mono text-xs text-slate-100">
                  Alt + flèches
                </kbd>{" "}
                : déplacer de 0,1 mm
              </li>
              <li>
                <kbd className="rounded border border-slate-600 bg-slate-900 px-1.5 py-0.5 font-mono text-xs text-slate-100">
                  Suppr
                </kbd>{" "}
                : retirer l&apos;élément (annulable quelques secondes)
              </li>
              <li>
                <kbd className="rounded border border-slate-600 bg-slate-900 px-1.5 py-0.5 font-mono text-xs text-slate-100">
                  Ctrl+D
                </kbd>{" "}
                : dupliquer l&apos;élément
              </li>
            </ul>
          </section>

          <section className="space-y-1.5 rounded-md border border-red-500/50 bg-red-950/30 p-3">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-red-300">
              6. Sécurité
            </h3>
            <ul className="list-disc space-y-1 pl-5 text-red-100/90">
              <li>
                Ne jamais laisser la machine travailler sans surveillance. Aérer la pièce et porter
                les lunettes de protection.
              </li>
              <li>
                Le bouton rouge « ARRÊT D&apos;URGENCE » (et le Stop flottant) arrêtent tout
                immédiatement. Refaire ensuite le homing.
              </li>
              <li>
                La machine s&apos;arrête toute seule si elle refuse une commande, passe en alarme
                ou si la liaison WiFi est perdue : lis le message affiché en haut à droite.
              </li>
              <li>
                Ne jamais graver de PVC ou de vinyle (dont le scotch d&apos;électricien) : fumées
                de chlore toxiques et corrosives.
              </li>
            </ul>
          </section>
        </div>

        <div className="mt-4 flex shrink-0 justify-end border-t border-slate-700 pt-3">
          <button
            type="button"
            onClick={onClose}
            className="rounded-md border border-slate-600 bg-slate-700/60 px-4 py-2 text-sm font-semibold text-slate-100 transition hover:bg-slate-700"
          >
            Fermer
          </button>
        </div>
      </div>
    </div>
  );
}

export default HelpModal;
