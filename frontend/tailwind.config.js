/** Ivory and deep-green palette; Inter for the interface, Newsreader for headings. */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ivory: { 50: "#fdfbf6", 100: "#f8f4ea", 200: "#efe8d6", 300: "#e2d8bf" },
        forest: {
          50: "#eef5f0", 100: "#d7e7dc", 200: "#b0cfbb", 300: "#80b094", 400: "#4f8d6a",
          500: "#2f704f", 600: "#1f5a3f", 700: "#174631", 800: "#103625", 900: "#0b281b",
        },
        ink: { 500: "#5b6760", 700: "#2c3a33", 900: "#14201a" },
        loss: "#9b3d2e",
        gain: "#1f6b46",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
        serif: ["Newsreader", "Georgia", "serif"],
      },
      borderRadius: { card: "1.25rem" },
      boxShadow: { card: "0 1px 2px rgba(11,40,27,0.06), 0 8px 24px rgba(11,40,27,0.05)" },
    },
  },
  plugins: [],
};
