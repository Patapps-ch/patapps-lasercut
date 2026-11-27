# Patapps LaserCut

**Logiciel gratuit et hors ligne pour piloter un graveur laser GRBL** (pensé et testé pour l'AlgoLaser Pixi 10 W) :
gravure d'images, de SVG, de PDF et de DXF, découpe, pochoirs, plaques LED en acrylique, lithophanes.
Interface en français, pensée pour les débutants, avec de vrais garde-fous de sécurité.

> *English: free, offline Windows app to drive GRBL / grblHAL laser engravers (designed for the AlgoLaser Pixi 10 W).
> Engrave images, SVG, PDF and DXF, cut, make stencils, edge-lit LED acrylic signs and lithophanes. UI in French.*

## Installation (Windows 10 / 11)

1. Télécharge **`PatappsLaserCut-Setup-x.y.z.exe`** dans les [Releases](https://github.com/Patapps-ch/patapps-lasercut/releases).
2. Lance-le : l'installation se fait **sans droits administrateur** et **sans Internet**.
3. Ouvre **Patapps LaserCut** depuis le menu Démarrer.

Tes réglages, presets, projets et l'historique sont gardés dans `%LOCALAPPDATA%\Patapps LaserCut`
(ils sont conservés lors d'une mise à jour ou d'une désinstallation).

## Premiers pas

1. **Connexion** (étape 3) : saisis l'adresse IP de ton laser (WiFi, port 23) puis « Connecter ».
   L'adresse est mémorisée pour la prochaine fois.
2. **Composer** : importe une image, un SVG, un PDF ou un DXF ; choisis *Graver*, *Découper* ou *Les deux*.
3. **Régler** : choisis le matériau (ou un **✨ mode facile**), vérifie la profondeur.
4. **Lancer** : « Lancer » prépare le job, montre le récapitulatif ; confirme.
   « 👁 Voir le tracé » montre le vrai trajet du laser avant de graver.

Le bouton **? Aide** dans le logiciel résume tout le reste.

### ✨ Modes faciles

En un clic, le bon matériau, le miroir et le mode de gravure, avec une check-list de préparation :

- **💡 Plaque LED** : motif qui s'illumine dans une plaque transparente sur un socle LED (face arrière masquée, gravée en miroir) ;
- **✏️ Dessin au trait lumineux** : idem pour un SVG/DXF au trait, le laser suit les traits (rapide et fin) ;
- **🌗 Lithophane LED** : photo qui apparaît en rétroéclairage (acrylique blanc opalin) ;
- **🎨 Verre ou acrylique peint au dos** : le laser retire la peinture, la lumière passe à travers le motif.

## Matériel compatible

- Graveurs **GRBL 1.1 / grblHAL** en **mode laser** (`$32=1`), joignables en **TCP** (WiFi, port brut 23) ou en **USB série**.
- Zone de travail actuelle : **100 × 100 mm** (AlgoLaser Pixi).
- Testé sur l'**AlgoLaser Pixi 10 W** (grblHAL, ESP32-S3).

## Connexion WiFi du Pixi

Le Pixi expose le GRBL en **brut sur le port 23** (compatible LaserGRBL / telnet ;
le port 8847 LightBurn fonctionne aussi). Deux façons de le mettre sur le réseau :

### 1. Mode hotspot (point d'accès du Pixi)

Le Pixi crée un réseau WiFi nommé **`ALA1-AP-XXXX`** (mot de passe **`12345678`**).
Connectez le serveur (ou votre machine) à ce hotspot ; l'IP du Pixi est typiquement
`192.168.4.1`. Saisissez-la dans l'UI.

### 2. Mode station (le Pixi rejoint VOTRE WiFi) : recommandé

Connectez-vous d'abord au GRBL (port 23) puis envoyez, dans la console de l'UI :

```
$73=3            ; mode WiFi station
$74=VOTRE_SSID   ; nom de votre réseau WiFi
$75=VOTRE_MDP    ; mot de passe WiFi
$WRS             ; redémarre le WiFi et affiche l'IP obtenue
```

`$WRS` renvoie l'**IP** attribuée au Pixi sur votre réseau. Notez-la.

### 3. Saisie dans l'interface

Dans le panneau **Connexion** de Patapps LaserCut, choisissez le transport **TCP**, entrez
l'**IP** du Pixi et le **port 23**, puis cliquez sur **Connecter**.

> Astuce : faites toujours un **Homing** (`$H`) avant un job ; il est activé par
> défaut avant chaque lancement. Utilisez le **cadrage** pour vérifier le
> positionnement de la pièce avant de graver.

## Fonctionnalités

**Composer** : images (PNG/JPG), SVG, PDF, DXF ; plusieurs éléments sur la plaque 100 × 100 mm, chacun gravé, découpé ou
les deux. Taille en mm (proportions verrouillables), rotation par quarts de tour, miroir (face arrière d'une plaque
transparente), répétition en grille, raccourcis clavier (flèches, Suppr, Ctrl+D), brouillon sauvegardé automatiquement.

**Graver** (menu « Mode » d'un élément) :
- normale : balayage ligne par ligne, tramages Floyd / Atkinson / Jarvis / Stucki / Sierra, seuil, niveaux de gris ;
- tracé des contours : le laser suit les traits (dessins au trait SVG/DXF), bien plus rapide ;
- relief 3D (bois) et lithophane : plusieurs couches de profondeur.

**Découper** : silhouette, rectangle ou rond, marge ; trous intérieurs découpés (intérieur des lettres, anneaux) ;
œillets d'accroche automatiques ; ponts de maintien sur les pièces, ou sur les îlots pour un pochoir.
Toute la gravure se fait avant les découpes, et les trous avant les contours.

**Vérifier et lancer** : aperçus fidèles, simulation du vrai G-code (« Voir le tracé »), durée estimée tenant compte de
l'accélération réelle de la machine (`$120`), confirmation avant tout tir, historique des jobs (durée réelle vs estimée).

**Matériaux** : presets intégrés + presets personnels (création, édition, export / import en `.json`), grille de test.

## Garde-fous de sécurité

Patapps LaserCut pilote un vrai laser : il préfère s'arrêter que deviner.

**Avant de graver**
- « Préparer » vérifie le job : un tracé qui sort du plateau 100 × 100 mm est **refusé** (marge de découpe et œillets compris), avec ses coordonnées.
- Tout tir passe par une **fenêtre de confirmation** : Lancer, Refaire le dernier, Découper la zone, repères, grille de test.
- Modifier quoi que ce soit après « Préparer » oblige à préparer de nouveau, même si la préparation était encore en cours.
- Ordre d'exécution : toute la gravure, puis les trous (œillets, intérieurs de lettres), puis les contours. Une pièce n'est jamais libérée avant d'être gravée et percée.

**Pendant un job : arrêt immédiat (feed hold + soft-reset, laser coupé) si**
- la machine refuse une commande (`error:N`) ;
- la machine passe en ALARME (soft-limit, fin de course, porte) ;
- la machine redémarre (coupure, watchdog de l'ESP32) ;
- plus aucun rapport d'état n'arrive depuis 5 s (liaison WiFi perdue).

Après un arrêt, le homing ($H) est à refaire. Un homing refusé par la machine n'est jamais considéré comme réussi.

**Pilotage**
- Pendant un job, un homing ou un cadrage, le serveur refuse jog, commandes manuelles, définition d'origine et déverrouillage. Stop et arrêt d'urgence restent toujours disponibles, avec un bouton d'arrêt flottant.
- Seules la page Patapps LaserCut elle-même et le front de dev local (`localhost`) peuvent ouvrir le WebSocket de pilotage : un autre site web ouvert dans le navigateur ne peut pas commander le laser. Pour autoriser une autre origine : `PIXI_ALLOWED_ORIGINS=https://exemple`.
- Les erreurs, alarmes et avis de la machine s'affichent en haut à droite. Une machine muette est signalée même hors job.

## Compiler depuis les sources

Prérequis : Python 3.12, Node 20 ; Inno Setup 6 pour l'installateur.

```powershell
powershell -ExecutionPolicy Bypass -File desktop\build.ps1 -Version 1.0.0
```

Résultat : `out\PatappsLaserCut\PatappsLaserCut.exe` (version portable) et, avec Inno Setup,
`out\installer\PatappsLaserCut-Setup-1.0.0.exe`. Une étiquette `vX.Y.Z` poussée sur GitHub construit et publie
l'installateur automatiquement (GitHub Actions).

Développement : backend FastAPI dans `backend/` (`pytest`), interface React + Vite dans `frontend/`
(`npm run dev`, `npx vitest run`). Un simulateur GRBL (`backend/app/grbl/simulator.py`) permet de tout tester sans machine.

### Serveur (Docker, optionnel)

```bash
docker compose up -d
```

L'interface est alors sur `http://IP_DU_SERVEUR:8200`. Variables : `PIXI_HOST` (IP du laser, défaut `192.168.4.1`),
`PIXI_PORT` (défaut `23`).

## Licence

[GPL-3.0](LICENSE) © Patapps. Tu peux utiliser, modifier et redistribuer ce logiciel ; toute version modifiée
redistribuée doit rester sous GPL-3.0 avec ses sources.

> ⚠️ Un laser peut provoquer un incendie et abîmer les yeux. Ne laisse jamais la machine sans surveillance, ventile,
> porte des lunettes adaptées. Ce logiciel est fourni sans garantie (voir la licence).
