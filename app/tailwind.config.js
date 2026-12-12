/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        background: "#101114",
        sidebar: "#141519",
        card: "#191B21",
        elevated: "#252831",
        primary: "#E63946",
        "primary-solid": "#DA3946",
        secondary: "#865DFF",
        text: "#FFFFFF",
        "text-secondary": "#A1A1AA",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
        mono: ["Geist Mono", "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};
