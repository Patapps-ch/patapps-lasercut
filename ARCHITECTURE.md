# Patapps LaserCut : architecture et contrat des modules

> Logiciel web auto-hébergé pour piloter le graveur laser **AlgoLaser Pixi 10W BD**.
> Cible : application de bureau Windows (installateur hors ligne) ou conteneur Docker sur un serveur, UI sur port **8200**.
> Liaison machine : **GRBL brut sur TCP** (WiFi du Pixi, port **23** par défaut ; aussi 8847 LightBurn ; série USB en option).
>
> **Ce fichier est la source de vérité.** Tout agent qui implémente un module DOIT respecter exactement les
> signatures, noms de fichiers, schémas JSON et contrats d'API ci-dessous. Ne pas inventer d'interfaces divergentes.

---

## 0. Principes & contraintes matériel

- **Pixi 10W** : zone utile **100×100 mm**. GRBL 1.1. Laser mode `$32=1`. `M3` (puissance constante) /
  `M4` (puissance dynamique, défaut recommandé pour la gravure). Puissance S scalée sur `$30` (= 1000 par défaut →
  `S1000` = 100 %). Pas d'axe Z : la **profondeur** se contrôle par **puissance × vitesse × nombre de passes**.
- **Homing** : `$H` (obligatoire avant chaque job, exigence utilisateur).
- **Sécurité** : bouton ARRÊT D'URGENCE toujours visible (soft-reset `0x18` + laser off). Confirmation avant Run.
  Cadrage (framing) à basse puissance pour aligner la pièce.
- **Unités** : tout en **mm** et **mm/min**. G21 (mm), G90 (absolu) pour la trame, G91 pour le jog.

---

## 1. Arborescence du projet

```
patapps-lasercut/
  ARCHITECTURE.md            # ce fichier (contrat)
  README.md
  docker-compose.yml
  Dockerfile                 # multi-stage : build frontend -> runtime python
  .dockerignore
  .gitignore
  backend/
    pyproject.toml           # deps + config ruff/pytest
    app/
      __init__.py
      main.py                # création app FastAPI, montage routes + static, lifespan
      config.py              # Settings (pydantic-settings) : host/port défaut, chemins
      models.py              # tous les modèles pydantic partagés (DTO API + WS)
      grbl/
        __init__.py
        transport.py         # Transport ABC, TcpTransport, SerialTransport
        controller.py        # GrblController : streaming, états, homing, jog, jobs
        protocol.py          # parsing status report, codes alarm/error, constantes
        simulator.py         # GrblSimulator : serveur TCP qui imite GRBL 1.1
      engine/
        __init__.py
        image_pipeline.py    # chargement + ajustements + dithering -> ndarray
        raster.py            # ndarray -> gcode raster (line-to-line PWM / 1-bit)
        vector.py            # framing rectangle + chemins simples -> gcode
        gcode_builder.py     # header/footer, helpers de formatage gcode
        job.py               # JobSpec -> programme gcode complet + métadonnées + estimation
      presets/
        __init__.py
        materials.json       # dataset presets matériaux (FOURNI, ne pas écraser)
        service.py           # chargement, list/get, presets custom (volume)
      api/
        __init__.py
        rest.py              # routes REST (/api/...)
        ws.py                # endpoint WebSocket /ws + pub/sub vers le controller
    tests/
      __init__.py
      conftest.py
      test_raster.py
      test_image_pipeline.py
      test_presets.py
      test_gcode_builder.py
      test_controller_sim.py # streaming réel contre le simulateur
      test_api.py
  frontend/
    package.json
    vite.config.ts
    tsconfig.json
    tailwind.config.js
    postcss.config.js
    index.html
    src/
      main.tsx
      App.tsx
      index.css
      types.ts               # types TS miroir des modèles backend
      api/client.ts          # appels REST
      hooks/useMachine.ts    # client WebSocket + état machine/job/console
      lib/depth.ts           # mapping profondeur<->(puissance,vitesse,passes)
      lib/units.ts           # conversions mm<->px, estimation, formatage
      components/
        ConnectionPanel.tsx
        JogPad.tsx
        PreviewCanvas.tsx
        ImageControls.tsx
        MaterialPresets.tsx
        DepthControl.tsx
        JobControls.tsx       # prepare/run/pause/resume/stop + ESTOP + progress
        GrblConsole.tsx
        StatusBar.tsx
        ConfirmRunModal.tsx
      __tests__/
        depth.test.ts
        units.test.ts
  tools/
    grbl_sim.py              # lance le simulateur en standalone (dev/manuel)
    run_all_tests.sh         # backend + frontend + lint (boucle de tests)
```

---

## 2. Modèles partagés (`backend/app/models.py`)

Tous en **pydantic v2** (`BaseModel`). Les types TS (`frontend/src/types.ts`) doivent être le miroir exact.

```python
# Enums (str)
class TransportType(str, Enum): tcp="tcp"; serial="serial"
class LaserMode(str, Enum): dynamic="M4"; constant="M3"
class DitherMode(str, Enum):
    none="none"               # niveaux de gris -> PWM (line-to-line)
    floyd="floyd_steinberg"
    atkinson="atkinson"
    jarvis="jarvis"
    stucki="stucki"
    sierra="sierra"
    threshold="threshold"     # seuil simple
class OpKind(str, Enum): engrave="engrave"; cut="cut"
class MachineState(str, Enum):
    disconnected="Disconnected"; idle="Idle"; run="Run"; hold="Hold"
    jog="Jog"; alarm="Alarm"; home="Home"; door="Door"; check="Check"; sleep="Sleep"

class ConnectionConfig(BaseModel):
    transport: TransportType = TransportType.tcp
    host: str = "192.168.4.1"       # IP du laser (à régler par l'utilisateur)
    port: int = 23                   # 23 = GRBL brut (LaserGRBL/telnet)
    serial_device: str | None = None # ex: /dev/ttyUSB0 si transport=serial
    baud: int = 115200

class ImageAdjust(BaseModel):
    brightness: float = 0.0   # -100..100
    contrast: float = 0.0     # -100..100
    gamma: float = 1.0        # 0.1..3.0
    invert: bool = False
    dither: DitherMode = DitherMode.floyd
    threshold: int = 128      # 0..255 (mode threshold)

class Placement(BaseModel):
    x_mm: float = 0.0         # coin bas-gauche de l'image dans la zone
    y_mm: float = 0.0
    width_mm: float = 50.0
    height_mm: float = 50.0
    rotation_deg: float = 0.0 # 0/90/180/270 supportés au minimum

class EngraveParams(BaseModel):
    power: int = 100          # % 0..100 (max réel = power% * $30)
    speed: int = 3000         # mm/min (gravure)
    passes: int = 1
    line_interval_mm: float = 0.10  # pas vertical entre lignes (=> DPI)
    laser_mode: LaserMode = LaserMode.dynamic
    bidirectional: bool = True
    overscan_mm: float = 2.0
    min_power: int = 0        # % plancher pour le PWM niveaux de gris

class JobSpec(BaseModel):
    image_b64: str | None = None   # PNG/JPG en base64 (data URL accepté)
    adjust: ImageAdjust = ImageAdjust()
    placement: Placement = Placement()
    op: OpKind = OpKind.engrave
    params: EngraveParams = EngraveParams()
    s_max: int = 1000          # valeur de $30
    return_home: bool = True   # G0 X0 Y0 en fin de job

class PreparedJob(BaseModel):
    gcode_id: str
    line_count: int
    est_time_s: float
    bbox_mm: tuple[float, float, float, float]  # x0,y0,x1,y1
    warnings: list[str] = []

class MaterialOp(BaseModel):
    kind: OpKind
    power: int                 # %
    speed: int                 # mm/min
    passes: int = 1
    line_interval_mm: float = 0.10
    laser_mode: LaserMode = LaserMode.dynamic
    air_assist: bool = False
    notes: str = ""

class MaterialPreset(BaseModel):
    id: str
    name: str                  # FR
    category: str              # Bois, Cuir, Acrylique, Métal, Pierre, Papier, Textile, Autre
    thickness_mm: float | None = None
    ops: list[MaterialOp]
    safety: str = ""           # avertissements (fumées, non coupable, etc.)
    builtin: bool = True

class MachineStatus(BaseModel):
    state: MachineState = MachineState.disconnected
    mpos: tuple[float, float, float] = (0,0,0)
    wpos: tuple[float, float, float] = (0,0,0)
    feed: float = 0
    spindle: float = 0         # S courant
    homed: bool = False        # vrai après un $H réussi cette session

class JobProgress(BaseModel):
    running: bool = False
    line: int = 0
    total: int = 0
    percent: float = 0.0
    elapsed_s: float = 0.0
    eta_s: float = 0.0
    state: MachineState = MachineState.idle
```

---

## 3. Couche transport (`backend/app/grbl/transport.py`)

```python
class Transport(ABC):
    @property
    def is_connected(self) -> bool: ...
    async def connect(self) -> None: ...        # lève ConnectionError si échec
    async def disconnect(self) -> None: ...
    async def write(self, data: bytes) -> None: ...
    async def read_lines(self) -> AsyncIterator[str]: ...
        # yield chaque ligne reçue (séparateur \r\n ou \n), SANS le séparateur.
        # Les réponses realtime de GRBL (status <...>) arrivent aussi comme "lignes".

class TcpTransport(Transport):
    def __init__(self, host: str, port: int, timeout: float = 5.0): ...
    # asyncio.open_connection. Le flux est du GRBL brut (pas de négociation telnet).

class SerialTransport(Transport):
    def __init__(self, device: str, baud: int = 115200): ...
    # via pyserial-asyncio. Importé paresseusement pour que l'absence du module
    # ne casse pas le mode TCP.
```

Règles : `write` envoie des octets bruts (le controller ajoute déjà les `\n`). `read_lines` doit gérer le buffering
partiel (concaténer jusqu'au séparateur). Sur déconnexion réseau, lever proprement et terminer l'itérateur.

---

## 4. Protocole (`backend/app/grbl/protocol.py`)

- `WELCOME_RE` : reconnait `Grbl 1.1x ['$' for help]`.
- `parse_status(line: str) -> dict | None` : parse `<Idle|MPos:0.000,0.000,0.000|FS:0,0|WCO:...>`.
  Retourne `{state, mpos:(x,y,z), wpos?, feed, spindle, ...}`. Gère MPos **ou** WPos + WCO.
- `parse_message(line)` : `[MSG:...]`, `[GC:...]`, `ok`, `error:N`, `ALARM:N`.
- `ALARM_CODES: dict[int,str]`, `ERROR_CODES: dict[int,str]` (libellés FR courts).
- Constantes : `RX_BUFFER_SIZE = 128`, octets realtime :
  `RT_STATUS=b"?"`, `RT_RESUME=b"~"`, `RT_HOLD=b"!"`, `RT_RESET=b"\x18"`, `RT_JOG_CANCEL=b"\x85"`.

---

## 5. Controller (`backend/app/grbl/controller.py`)

Cœur du système. **Une seule** instance partagée (singleton créé dans `main.py` lifespan).

```python
class GrblController:
    def __init__(self) -> None: ...
    status: MachineStatus
    progress: JobProgress

    # --- pub/sub d'événements vers la couche WS ---
    def subscribe(self) -> asyncio.Queue[dict]: ...   # file d'events JSON-ready
    def unsubscribe(self, q) -> None: ...
    # events émis (dict): {type:"state",data:MachineStatus} {type:"console",dir,line}
    #   {type:"job",data:JobProgress} {type:"alarm",code,message}
    #   {type:"connection",connected,transport} {type:"notice",message} {type:"error",message}

    # --- connexion ---
    async def connect(self, cfg: ConnectionConfig) -> None:
        # ouvre le transport, lance les boucles read/poll, soft-reset doux,
        # lit $$ (settings), s'assure $32=1 (laser mode) sinon notice. NE force PAS
        # de réglages destructeurs sans demande.
    async def disconnect(self) -> None: ...

    # --- commandes bas niveau ---
    async def send_line(self, line: str) -> None:    # via la file character-counting
    async def send_realtime(self, b: bytes) -> None: # octet immédiat (bypass buffer)

    # --- actions haut niveau ---
    async def home(self) -> None:                    # $H, attend la fin, status.homed=True
    async def unlock(self) -> None:                  # $X
    async def jog(self, dx: float, dy: float, feed: float) -> None:  # $J=G91...
    async def jog_cancel(self) -> None:              # 0x85
    async def set_work_origin(self) -> None:         # G10 L20 P1 X0 Y0
    async def run_job(self, gcode: list[str], *, home_before: bool) -> None:
        # si home_before: home() d'abord. Stream toutes les lignes en character-counting,
        # met à jour progress (line/total/percent/elapsed/eta), émet events "job".
    async def pause(self) -> None:                   # feed hold '!'
    async def resume(self) -> None:                  # '~'
    async def stop(self) -> None:                    # hold puis soft-reset, vide la file, unlock
    async def estop(self) -> None:                   # soft-reset 0x18 IMMEDIAT + M5, état Alarm
    async def frame(self, bbox, power: int, feed: int) -> None:  # trace le rectangle bbox
```

**Streaming character-counting** (impératif) : maintenir `deque` des longueurs de lignes envoyées et
`bytes_in_flight`. N'envoyer une ligne que si `bytes_in_flight + len(line)+1 <= RX_BUFFER_SIZE-1`. À chaque `ok`/`error`
reçu, `popleft()` et soustraire. Poller `?` toutes les **200 ms**. Parser chaque ligne via `protocol`.
Émettre `console` pour TX et RX. `run_job` calcule `eta_s` à partir du débit de lignes acquittées.

`pause/resume/stop/estop` agissent par octets realtime. `stop` doit aussi **vider la file d'envoi** et remettre
`progress.running=False`. `estop` coupe le laser (`M5` impossible si reset ; le soft-reset coupe déjà la sortie) et
passe en Alarm (nécessitera `$X`/`$H`).

---

## 6. Moteur image→gcode (`backend/app/engine/`)

### 6.1 `image_pipeline.py`
```python
def load_image(data: bytes) -> "PIL.Image": ...           # accepte PNG/JPG, gère alpha->blanc
def to_raster(img, *, width_mm, height_mm, line_interval_mm,
              adjust: ImageAdjust) -> "np.ndarray":
    # 1) resize aux dimensions cibles : largeur_px = round(width_mm / line_interval_mm),
    #    hauteur_px = round(height_mm / line_interval_mm). (pixels carrés = line_interval)
    # 2) grayscale, applique brightness/contrast/gamma/invert
    # 3) applique le dithering choisi -> renvoie ndarray uint8 :
    #    - mode none      : niveaux de gris 0..255 (0=noir=pleine puissance)
    #    - threshold      : 0 ou 255
    #    - floyd/atkinson/jarvis/stucki/sierra : 0 ou 255 (1-bit)
    # Convention : 0 = brûler le plus, 255 = ne pas brûler (papier blanc).
```
Implémenter les noyaux de diffusion d'erreur en numpy (corrects et déterministes). Pas de dépendance externe
de dithering.

### 6.2 `raster.py`
```python
def raster_gcode(raster: "np.ndarray", *, origin_x, origin_y, line_interval_mm,
                 params: EngraveParams, s_max: int) -> list[str]:
    # Balayage ligne par ligne en Y (du bas vers le haut), bidirectionnel si demandé.
    # Pour chaque ligne : regrouper les pixels consécutifs de même puissance en un seul G1.
    # PWM (mode none) : S = map(gris -> [min_power..power] * s_max/100), 255->laser off (S0/G0).
    # 1-bit : pixel "brûle" -> S=power, sinon laser off.
    # Overscan : étendre le déplacement de overscan_mm de chaque côté hors zone de brûlure
    #            pour laisser l'accélération se faire laser éteint.
    # Respecte passes (répète le bloc). Utilise M4/M3 selon laser_mode.
    # Déplacements rapides laser éteint = G0 ; lignes de brûlure = G1 F<speed> S<...>.
```

### 6.3 `vector.py`
```python
def frame_gcode(bbox, *, power_pct, feed, s_max, laser_mode) -> list[str]:
    # rectangle x0,y0 -> x1,y0 -> x1,y1 -> x0,y1 -> x0,y0 à basse puissance (cadrage).
def cut_paths_gcode(paths, *, params, s_max) -> list[str]:
    # paths = liste de polylignes [(x,y),...] en mm -> gcode de coupe (multi-passes).
```

### 6.4 `gcode_builder.py`
```python
def header(*, laser_mode: LaserMode) -> list[str]:  # G21 G90 G94 ; M5 ; S0
def footer(*, return_home: bool) -> list[str]:      # M5 ; (G0 X0 Y0) ; 
def fmt_move(g, x=None, y=None, f=None, s=None) -> str   # formate "G1 X10.000 Y5.000 F3000 S1000"
```

### 6.5 `job.py`
```python
def build_job(spec: JobSpec) -> tuple[list[str], PreparedJob]:
    # Orchestration : pipeline image -> raster -> header + raster_gcode (engrave)
    #   ou framing/cut (cut). Calcule bbox réelle, line_count, est_time_s
    #   (longueur des G1 / vitesse + déplacements rapides). Renvoie (gcode_lines, PreparedJob).
    # Valide la zone 100x100 : warning si la placement déborde.
def estimate_time(gcode: list[str], *, rapid_mm_min=6000) -> float: ...
```

---

## 7. Presets (`backend/app/presets/`)

`materials.json` : **fourni** (ne pas régénérer). Schéma = liste de `MaterialPreset` (cf. §2).
```python
class PresetService:
    def __init__(self, builtin_path: Path, custom_path: Path): ...
    def list(self) -> list[MaterialPreset]: ...      # builtin + custom
    def get(self, id: str) -> MaterialPreset | None: ...
    def create(self, p: MaterialPreset) -> MaterialPreset: ...  # custom -> écrit custom_path
    def delete(self, id: str) -> bool: ...           # custom uniquement
```
`custom_path` = fichier dans un volume persistant (`/data/custom_presets.json`).

---

## 8. API (`backend/app/api/`)

### 8.1 REST (`rest.py`, préfixe `/api`)
| Méthode | Route | Corps / Réponse |
|---|---|---|
| GET | `/health` | `{status:"ok", version}` |
| GET | `/presets` | `list[MaterialPreset]` |
| POST | `/presets` | body `MaterialPreset` → créé |
| DELETE | `/presets/{id}` | `{deleted: bool}` |
| POST | `/image/process` | body `{image_b64, adjust, width_mm, height_mm, line_interval_mm}` → `{preview_png_b64, px_w, px_h}` (image traitée EXACTE = ce qui sera gravé) |
| POST | `/job/prepare` | body `JobSpec` → `PreparedJob` (stocke le gcode en mémoire sous gcode_id) |
| GET | `/job/{id}/gcode` | texte `.nc` (téléchargement) |
| GET | `/connection` | `{config: ConnectionConfig, status: MachineStatus}` |
| POST | `/connection` | body `ConnectionConfig` (mémorise la config, ne connecte pas) |

### 8.2 WebSocket (`ws.py`, route `/ws`)
Le serveur s'abonne au controller (`subscribe()`) et relaie tous les events au client en JSON.
**Client → serveur** (JSON `{type, ...}`) :
- `{type:"connect", config?:ConnectionConfig}` / `{type:"disconnect"}`
- `{type:"command", line:"$H"}` (ligne console brute)
- `{type:"realtime", cmd:"status|hold|resume|reset|unlock|jogcancel"}`
- `{type:"jog", dx, dy, feed}` / `{type:"home"}` / `{type:"set_origin"}`
- `{type:"run", gcode_id, home_before:true, frame_before:false, frame_power:5}`
- `{type:"pause"}` / `{type:"resume"}` / `{type:"stop"}` / `{type:"estop"}`
- `{type:"frame", gcode_id, power:5}`

**Serveur → client** : exactement les events du controller (§5). Le client met à jour son état.

---

## 9. Simulateur GRBL (`backend/app/grbl/simulator.py` + `tools/grbl_sim.py`)

```python
class GrblSimulator:
    def __init__(self, host="127.0.0.1", port=0): ...   # port=0 -> port libre
    async def start(self) -> int: ...   # démarre le serveur TCP, retourne le port effectif
    async def stop(self) -> None: ...
```
Comportement : à la connexion, envoyer `Grbl 1.1f ['$' for help]`. Puis :
- ligne `$H` → délai court, état `Home` puis `Idle`, MPos=(0,0,0), répondre `ok`.
- `$X` → `[MSG:Caution: Unlocked]` + `ok`. `$$` → quelques réglages dont `$32=1`, `$30=1000` + `ok`.
- `$J=...` → bouge la position modale, `ok`. `G0/G1 X.. Y..` → met à jour position modale, `ok`.
- octet `?` → renvoyer `<State|MPos:x,y,z|FS:f,s>` reflétant l'état simulé.
- `!` → état `Hold`. `~` → reprise (`Run`/`Idle`). `0x18` → re-welcome (reset). `0x85` → annule le jog.
- Toute autre ligne `Gxx/Mxx/Sxx` → `ok`. Simuler une petite latence de mouvement pour réalisme.

Le simulateur DOIT permettre à `test_controller_sim.py` de : connecter, homing, lancer un petit job
(toutes lignes acquittées, job 100 %), tester pause/resume/stop/jog.

---

## 10. Frontend (`frontend/`)

- **Stack** : React 18 + Vite + TypeScript + TailwindCSS. Build statique servi par FastAPI (`/`),
  API sous `/api`, WS sous `/ws` (même origine → pas de CORS en prod). En dev, proxy Vite vers `:8200`.
- `types.ts` : miroir exact des modèles §2.
- `hooks/useMachine.ts` : ouvre `/ws`, expose `{status, progress, console[], connected, send(msg)}` +
  reconnexion auto. Actions : `connect/disconnect/home/jog/setOrigin/run/pause/resume/stop/estop/frame/command`.
- `lib/depth.ts` : `depthToParams(level, material_op) -> EngraveParams` et l'inverse. Le « niveau de profondeur »
  est un curseur continu *gravure légère → gravure profonde → découpe* qui module puissance/vitesse/passes
  en partant du preset matériau. Toujours afficher les valeurs résultantes (puissance %/vitesse/passes).
- `lib/units.ts` : mm↔px pour le canvas (zone 100×100), formatage durée, estimation.
- **Layout** (responsive, sombre par défaut, utilisable tablette) :
  - Colonne gauche : `ImageControls` (upload, luminosité/contraste/gamma/invert, mode dithering),
    `MaterialPresets` (liste catégorisée, sélection), `DepthControl` (gravure↔coupe + passes + valeurs).
  - Centre : `PreviewCanvas` (zone 100×100 avec grille 10 mm, image traitée placée à l'échelle réelle,
    rectangle de cadrage, marqueur position machine ; placement déplaçable/redimensionnable).
  - Colonne droite : `ConnectionPanel` (transport tcp/serial, host/port, Connecter), `StatusBar`
    (état GRBL, position, homed), `JogPad` (X/Y + pas réglable + Home + Set origin),
    `JobControls` (Préparer, Lancer [force homing], Pause, Reprendre, Stop, **ARRÊT D'URGENCE**),
    barre de progression + ETA, `GrblConsole` (TX/RX + saisie de commande).
  - `ConfirmRunModal` : récap avant Run (matériau, puissance %, vitesse, passes, durée estimée, débordement zone).
- **Sécurité UX** : « Lancer » désactivé si non connecté. Homing avant job = activé par défaut (case à cocher).
  Bouton ARRÊT D'URGENCE rouge, toujours visible.

---

## 11. Docker & déploiement

- `Dockerfile` multi-stage :
  1. `node:20-alpine` → `npm ci && npm run build` dans `frontend/` → `/frontend/dist`.
  2. `python:3.12-slim` → installe `backend` (pyproject), copie `app/` + le `dist` du frontend,
     `uvicorn app.main:app --host 0.0.0.0 --port 8200`. Healthcheck sur `/api/health`.
- `docker-compose.yml` : service `pixiforge`, `ports: ["8200:8200"]`, `restart: unless-stopped`,
  `volumes: ["pixiforge_data:/data"]` (presets custom + jobs), réseau bridge par défaut
  (accès LAN sortant vers le Pixi). Variables : `PIXI_HOST`, `PIXI_PORT=23`.
- Le backend sert le frontend buildé et expose `/api` + `/ws` sur le même port 8200.

---

## 12. Tests (`backend/tests`, `frontend/src/__tests__`, `tools/run_all_tests.sh`)

- **Backend (pytest)** : `raster` (formes, bbox, mapping puissance, overscan, passes), `image_pipeline`
  (déterminisme dithering, dimensions), `presets` (chargement + schéma valide), `gcode_builder`
  (formatage), `controller_sim` (streaming complet contre le simulateur : connect/home/run 100 %/pause/
  resume/stop/jog), `api` (FastAPI TestClient sur les routes).
- **Frontend (vitest)** : `depth.test.ts` (mapping profondeur↔params), `units.test.ts` (mm↔px, estimation).
  + `tsc --noEmit` (pas d'erreur de type) + `vite build` (build OK).
- **Lint** : `ruff check backend` ; `eslint` frontend.
- `tools/run_all_tests.sh` exécute tout et sort non-zéro au moindre échec (utilisé par la boucle de tests).

---

## 13. Conventions

- Python : type hints partout, `ruff` clean, pas d'I/O bloquante dans le code async (le série/TCP via asyncio).
- Tout texte visible utilisateur en **français**.
- Aucune valeur secrète en dur. Pas d'appel réseau au matériel pendant les tests (simulateur uniquement).
- Le gcode généré doit être **déterministe** (mêmes entrées → même sortie) pour des tests fiables.
