/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        // Palette sombre de l'interface Patapps LaserCut.
        forge: {
          bg: "#0c0e12",
          panel: "#151921",
          panel2: "#1d2330",
          border: "#2a3344",
          accent: "#f97316", // orange laser
          danger: "#ef4444", // arrêt d'urgence
        },
      },
    },
  },
  plugins: [],
};
