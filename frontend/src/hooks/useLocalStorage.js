import { useEffect, useState } from "react";

export default function useLocalStorage(key, initialValue) {

  const [value, setValue] = useState(() => {

    try {

      const saved = localStorage.getItem(key);

      if (saved === null) return initialValue;

      try {
        return JSON.parse(saved);
      } catch {
        return saved;
      }

    } catch {
      return initialValue;
    }

  });

  useEffect(() => {

    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      // Continue with in-memory preferences.
    }

  }, [key, value]);

  return [value, setValue];
}
