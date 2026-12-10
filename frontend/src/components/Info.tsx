import { GLOSSARY, type GlossaryKey } from "../lib/glossary";

/**
 * A small "i" that explains a term in one line on hover, keyboard focus or tap.
 * anchor="icon": the bubble opens under the icon (for places with room, like a list of rows).
 * anchor="card": the bubble spans the width of the surrounding .card, so it can never poke out of a
 * narrow card or off a phone screen, and a sideways-scrolling table inside the card cannot clip it.
 */
export function Info({
  term,
  anchor = "icon",
  align = "left",
}: {
  term: GlossaryKey;
  anchor?: "icon" | "card";
  align?: "left" | "right";
}) {
  const text = GLOSSARY[term];
  const place =
    anchor === "card"
      ? "inset-x-4 top-12"
      : `top-full mt-2 w-60 max-w-[calc(100vw-3rem)] ${align === "right" ? "right-0" : "left-0"}`;
  return (
    <span className={`group ${anchor === "icon" ? "relative" : ""} ml-1 inline-flex align-middle normal-case tracking-normal`}>
      <span
        tabIndex={0}
        role="img"
        aria-label={text}
        className="inline-flex h-4 w-4 cursor-help items-center justify-center rounded-full text-[10px] font-semibold leading-none text-ink-500 ring-1 ring-ink-500/40 focus:outline-none focus:ring-2 focus:ring-forest-500"
      >
        i
      </span>
      <span
        role="tooltip"
        className={`pointer-events-none absolute z-30 hidden rounded-xl bg-forest-900 px-3 py-2 text-xs font-normal leading-snug text-ivory-50 shadow-card group-focus-within:block group-hover:block ${place}`}
      >
        {text}
      </span>
    </span>
  );
}
