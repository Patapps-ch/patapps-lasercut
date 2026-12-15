// CameraPanel : caméra de placement (téléphone « IP Webcam » ou toute adresse
// qui renvoie une photo JPEG).
//  1. Source : adresse de la photo (détection automatique sur le réseau) + lampe.
//  2. Calibration : graver 4 croix sur un carton, prendre la photo brute,
//     cliquer les 4 croix dans l'ordre demandé.
//  3. Utilisation : « Photo du plateau » -> vue de dessus redressée, affichée en
//     fond de l'aperçu à l'échelle exacte (pour placer le dessin sur la matière).
import { useEffect, useRef, useState } from "react";
import {
  autoCalibrateCamera,
  discoverDevices,
  fetchCameraPhoto,
  fetchCameraPhotoEx,
  getCameraConfig,
  getCameraCrosses,
  prepareCameraCrosses,
  saveCameraConfig,
  type CameraConfig,
  type DiscoveredCamera,
} from "../api/client";

export interface CameraPanelProps {
  connected: boolean;
  running: boolean;
  /** Lance le gcode des croix de calibration (confirmation + homing côté App). */
  onRun: (gcodeId: string) => void;
  /** Photo redressée du plateau (data URL, carré = toute la zone). */
  onPhoto: (dataUrl: string) => void;
  /** Vrai si une photo caméra est actuellement en fond d'aperçu. */
  hasPhoto: boolean;
  onClearPhoto: () => void;
}

const CORNER_NAMES = ["bas-gauche", "bas-droite", "haut-droite", "haut-gauche"];
const SIZE_NAMES = ["plus petite", "2e plus petite", "2e plus grande", "plus grande"];

export function CameraPanel({ connected, running, onRun, onPhoto, hasPhoto, onClearPhoto }: CameraPanelProps) {
  const [cfg, setCfg] = useState<CameraConfig | null>(null);
  const [crosses, setCrosses] = useState<[number, number][]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [found, setFound] = useState<DiscoveredCamera[] | null>(null);
  // Calibration en cours : photo brute + points cliqués (px de la photo).
  const [raw, setRaw] = useState<{ url: string; w: number; h: number } | null>(null);
  const [clicks, setClicks] = useState<[number, number][]>([]);
  const imgRef = useRef<HTMLImageElement>(null);
  // Garer la tête au coin haut-droit avant la photo (mémorisé dans le navigateur).
  const [park, setPark] = useState(() => localStorage.getItem("lasercut.cam.park") !== "0");

  useEffect(() => {
    getCameraConfig().then(setCfg).catch(() => setError("Réglages caméra illisibles"));
    getCameraCrosses()
      .then((r) => setCrosses(r.points))
      .catch(() => undefined);
  }, []);

  if (!cfg) return <p className="text-xs text-slate-400">Chargement…</p>;

  const calibrated = !!cfg.image_points && cfg.image_points.length === 4;

  const save = async (next: CameraConfig, msg?: string) => {
    setError(null);
    try {
      const saved = await saveCameraConfig(next);
      setCfg(saved);
      if (msg) setInfo(msg);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Enregistrement impossible");
    }
  };

  const run = async (label: string, fn: () => Promise<void>) => {
    setBusy(label);
    setError(null);
    setInfo(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Erreur caméra");
    } finally {
      setBusy(null);
    }
  };

  const search = () =>
    run("Recherche du téléphone…", async () => {
      const res = await discoverDevices("camera");
      setFound(res.cameras);
      if (res.cameras.length === 1 && res.cameras[0].url !== cfg.url) {
        await save({ ...cfg, url: res.cameras[0].url }, `Caméra trouvée : ${res.cameras[0].host}`);
      } else if (res.cameras.length === 0) {
        setInfo("Aucun téléphone trouvé. Lance « Démarrer le serveur » dans IP Webcam, même Wi-Fi que le PC.");
      }
    });

  const engraveCrosses = () =>
    run("Préparation des croix…", async () => {
      const p = await prepareCameraCrosses(20, 1200);
      onRun(p.gcode_id);
    });

  const takeRaw = () =>
    run("Photo…", async () => {
      const url = await fetchCameraPhoto("raw");
      const dims = await new Promise<{ w: number; h: number }>((resolve, reject) => {
        const img = new Image();
        img.onload = () => resolve({ w: img.naturalWidth, h: img.naturalHeight });
        img.onerror = () => reject(new Error("Photo illisible"));
        img.src = url;
      });
      setRaw({ url, ...dims });
      setClicks([]);
    });

  const onRawClick = (e: React.MouseEvent<HTMLImageElement>) => {
    if (!raw || clicks.length >= 4) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * raw.w;
    const y = ((e.clientY - rect.top) / rect.height) * raw.h;
    const next = [...clicks, [Math.round(x * 10) / 10, Math.round(y * 10) / 10] as [number, number]];
    setClicks(next);
    if (next.length === 4) {
      void save(
        { ...cfg, image_points: next, image_size: [raw.w, raw.h] },
        "Calibration enregistrée. « Photo du plateau » est prêt.",
      ).then(() => setRaw(null));
    }
  };

  const takeBed = () => {
    if (!calibrated) {
      setInfo(null);
      setError(
        "Caméra pas encore calibrée : connecte la graveuse, fais le Home, pose un carton clair, " +
          "clique « Graver les 4 croix » puis « Trouver les croix automatiquement » (étapes ci-dessous).",
      );
      return;
    }
    return run(park && connected ? "Tête garée en haut à droite, photo…" : "Photo du plateau…", async () => {
      const res = await fetchCameraPhotoEx("bed", park && connected);
      onPhoto(res.dataUrl);
      if (res.park === "skipped") {
        setInfo("Tête non déplacée : fais le référencement (Home) d'abord. Photo prise quand même.");
      }
    });
  };

  const autoCalib = () =>
    run("Recherche des croix sur la photo…", async () => {
      try {
        const saved = await autoCalibrateCamera();
        setCfg(saved);
        setRaw(null);
        setInfo("4 croix trouvées : calibration enregistrée. La photo se calera toute seule sur la grille.");
      } catch {
        setInfo(null);
        throw new Error(
          "Croix non trouvées sur la photo. Vérifie la lumière et que le carton couvre le plateau, " +
            "puis réessaie ou utilise « Cliquer les croix à la main ».",
        );
      }
    });

  const btn =
    "w-full rounded-md border px-2 py-1.5 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-40";

  return (
    <div className="flex flex-col gap-2 text-xs text-slate-300">
      {/* Source */}
      <label className="block text-slate-400">Adresse de la photo</label>
      <div className="flex gap-1">
        <input
          type="text"
          value={cfg.url}
          onChange={(e) => setCfg({ ...cfg, url: e.target.value })}
          onBlur={() => void save(cfg)}
          placeholder="http://192.168.1.50:8080/shot.jpg"
          className="min-w-0 flex-1 rounded-md border border-slate-600 bg-slate-900 px-2 py-1 text-xs text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
        />
        <button
          type="button"
          onClick={search}
          disabled={!!busy}
          className="rounded-md border border-sky-600 px-2 text-sky-300 hover:bg-sky-900/40 disabled:opacity-40"
          title="Chercher un téléphone IP Webcam sur le réseau"
        >
          🔍
        </button>
      </div>
      {found && found.length > 1 && (
        <div className="flex flex-col gap-1">
          {found.map((c) => (
            <button
              key={c.url}
              type="button"
              onClick={() => void save({ ...cfg, url: c.url }, `Caméra choisie : ${c.host}`)}
              className={`rounded px-2 py-1 text-left ${cfg.url === c.url ? "bg-green-900/40 text-green-300" : "bg-slate-900 hover:bg-slate-700"}`}
            >
              Téléphone trouvé : {c.host}
            </button>
          ))}
        </div>
      )}
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={cfg.torch} onChange={(e) => void save({ ...cfg, torch: e.target.checked })} />
        Allumer la lampe du téléphone pendant la photo
      </label>

      {/* Utilisation */}
      <button
        type="button"
        onClick={takeBed}
        disabled={!!busy || !cfg.url}
        className={`${btn} border-emerald-600 bg-emerald-700/30 text-emerald-200 hover:bg-emerald-700/50`}
        title={calibrated ? "Photo redressée en fond d'aperçu" : "Calibre la caméra d'abord (voir Calibration)"}
      >
        📷 Photo du plateau
      </button>
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={park}
          onChange={(e) => {
            setPark(e.target.checked);
            localStorage.setItem("lasercut.cam.park", e.target.checked ? "1" : "0");
          }}
        />
        Garer la tête en haut à droite avant la photo
      </label>
      {hasPhoto && (
        <button type="button" onClick={onClearPhoto} className={`${btn} border-slate-600 hover:bg-slate-700`}>
          Retirer la photo de l'aperçu
        </button>
      )}
      {!park && <p className="text-slate-500">Éloigne la tête du laser de la matière avant la photo.</p>}

      {/* Calibration */}
      <details className="rounded border border-slate-700 p-2" open={!calibrated}>
        <summary className="cursor-pointer text-slate-300">
          Calibration {calibrated ? "✓" : "(à faire une fois)"}
        </summary>
        <ol className="mt-2 flex list-decimal flex-col gap-2 pl-4">
          <li>
            Pose un carton ou un papier clair sur tout le plateau, puis grave 4 croix de tailles
            différentes (20 %).
            <button
              type="button"
              onClick={engraveCrosses}
              disabled={!!busy || !connected || running}
              className={`${btn} mt-1 border-amber-600 text-amber-200 hover:bg-amber-900/30`}
              title={connected ? "Grave 4 croix de repère" : "Connecte la machine d'abord"}
            >
              ✚ Graver les 4 croix
            </button>
          </li>
          <li>
            Sans bouger le carton ni le téléphone, laisse le logiciel trouver les croix.
            <button
              type="button"
              onClick={autoCalib}
              disabled={!!busy || !cfg.url}
              className={`${btn} mt-1 border-emerald-600 text-emerald-200 hover:bg-emerald-900/30`}
            >
              🎯 Trouver les croix automatiquement
            </button>
            <button
              type="button"
              onClick={takeRaw}
              disabled={!!busy || !cfg.url}
              className={`${btn} mt-1 border-slate-600 text-slate-300 hover:bg-slate-700`}
            >
              Cliquer les croix à la main (si besoin)
            </button>
          </li>
        </ol>
        {raw && (
          <div className="mt-2">
            <p className="mb-1 font-semibold text-amber-200">
              {clicks.length < 4
                ? `Clique la croix ${clicks.length + 1}/4 (la ${SIZE_NAMES[clicks.length]}) : X=${crosses[clicks.length]?.[0] ?? "?"} Y=${crosses[clicks.length]?.[1] ?? "?"} mm, coin ${CORNER_NAMES[clicks.length]} de la machine`
                : "Calibration terminée"}
            </p>
            <div className="relative">
              <img
                ref={imgRef}
                src={raw.url}
                alt="Photo brute de la caméra"
                onClick={onRawClick}
                className="w-full cursor-crosshair rounded border border-slate-600"
              />
              {clicks.map(([x, y], i) => (
                <span
                  key={i}
                  className="pointer-events-none absolute -translate-x-1/2 -translate-y-1/2 rounded-full bg-amber-400 px-1 text-[10px] font-bold text-black"
                  style={{ left: `${(x / raw.w) * 100}%`, top: `${(y / raw.h) * 100}%` }}
                >
                  {i + 1}
                </span>
              ))}
            </div>
            <div className="mt-1 flex gap-1">
              <button type="button" onClick={() => setClicks((c) => c.slice(0, -1))} disabled={clicks.length === 0} className={`${btn} border-slate-600`}>
                Annuler le dernier clic
              </button>
              <button type="button" onClick={() => setRaw(null)} className={`${btn} border-slate-600`}>
                Fermer
              </button>
            </div>
          </div>
        )}
      </details>

      {busy && <p className="text-sky-300">{busy}</p>}
      {info && <p className="text-green-300">{info}</p>}
      {error && <p className="text-red-400">{error}</p>}
    </div>
  );
}

export default CameraPanel;
