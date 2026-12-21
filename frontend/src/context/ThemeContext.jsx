import {
  createContext,
  useContext,
  useEffect,
  useLayoutEffect
} from "react";

import useLocalStorage from "../hooks/useLocalStorage";

export const THEMES = [

  {
    id: "black",
    name: "Midnight Black",
    bg: "#0b0d10",
    panel: "#171b21",
    accent: "#777f91",
    dark: true
  },

  {
    id: "blue",
    name: "Ocean Blue",
    bg: "#101b31",
    panel: "#172942",
    accent: "#60a5fa",
    dark: true
  },

  {
    id: "sage",
    name: "Sage Green",
    bg: "#f5f8f2",
    panel: "#ffffff",
    accent: "#286555",
    dark: false
  },

  {
    id: "purple",
    name: "Royal Purple",
    bg: "#1b1429",
    panel: "#2a2040",
    accent: "#ad91ec",
    dark: true
  },

  {
    id: "sand",
    name: "Warm Light",
    bg: "#f8f4eb",
    panel: "#fffdf8",
    accent: "#9b632a",
    dark: false
  }

];

const ThemeContext = createContext(null);

function normalize(value) {

  if (value === "dark") return "black";

  if (value === "light") return "sage";

  return THEMES.some(t => t.id === value)
    ? value
    : "sage";
}

export function ThemeProvider({ children }) {

  const [stored, setStored] = useLocalStorage(
    "jc-theme",
    "sage"
  );

  const theme = normalize(stored);

  const dark = THEMES.find(t => t.id === theme).dark;

  useEffect(() => {

    if (stored !== theme) {
      setStored(theme);
    }

  }, [stored, theme, setStored]);

  useLayoutEffect(() => {

    document.documentElement.dataset.theme = theme;

    document.documentElement.style.colorScheme =
      dark ? "dark" : "light";

  }, [theme, dark]);

  const setTheme = value => setStored(normalize(value));

  const toggleTheme = () =>
    setStored(dark ? "sage" : "black");

  return (
    <ThemeContext.Provider
      value={{
        theme,
        dark,
        setTheme,
        toggleTheme
      }}
    >
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme() {

  const context = useContext(ThemeContext);

  if (!context) {
    throw new Error(
      "useTheme requires ThemeProvider."
    );
  }

  return context;
}

export default ThemeContext;
