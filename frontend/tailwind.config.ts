import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
    "./lib/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        // Persona accents — used in card borders / badge backgrounds.
        vera: "#f97316",   // amber — operator warmth
        hiro: "#0ea5e9",   // cyan — cold precision
        mira: "#a855f7",   // purple — fast / casual
        derek: "#64748b",  // slate — dry / acerbic
        priya: "#10b981",  // emerald — warm / mission
        chair: "#fbbf24",  // gold — moderator
      },
      fontFamily: {
        sans: ["var(--font-sans)", "system-ui", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "monospace"],
      },
      animation: {
        "fade-in-up": "fade-in-up 0.4s ease-out forwards",
      },
      keyframes: {
        "fade-in-up": {
          "0%": { opacity: "0", transform: "translateY(8px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
      },
    },
  },
  plugins: [],
};

export default config;
