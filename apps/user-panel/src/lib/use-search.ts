import { useEffect, useState } from "react";

const SEARCH_DELAY_MS = 400;

/** The API needs two letters. With one, everything is still shown. */
const enough = (text: string) => (text.trim().length >= 2 ? text.trim() : "");

/**
 * What is written in a search, and what is searched after a pause. It is not in the address: the
 * browser would keep the name or the phone of a buyer in its history.
 */
export function useSearch() {
  const [text, setText] = useState("");
  const [search, setSearch] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setSearch(enough(text)), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [text]);
  return { text, setText, search };
}

/** How a search is sent. */
export const searchHeader = (search: string) => (search ? { header: { "X-Search": search } } : {});
