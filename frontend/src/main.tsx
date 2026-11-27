// main.tsx : point d'entrée React 18 de Patapps LaserCut.
// Monte l'application dans #root via createRoot et importe les styles globaux.

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import App from "./App";
import "./index.css";

const container = document.getElementById("root");
if (!container) {
  // Garde-fou : l'élément racine doit exister dans index.html.
  throw new Error("Élément racine #root introuvable dans le document.");
}

createRoot(container).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
