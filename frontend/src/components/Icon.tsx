const SHAPES = {
  queue: "M4 6h16M4 12h16M4 18h10",
  add: "M12 5v14M5 12h14",
  metrics: "M5 20V11M12 20V4M19 20v-6",
  accuracy: "M12 3a9 9 0 1 0 9 9M8.5 11.5l3 3L21 5",
  audit: "M12 7v5l3.5 2M21 12a9 9 0 1 1-3-6.7M21 3v4h-4",
  search: "M20 20l-4-4M17.5 11a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0z",
  logout: "M10 4H5v16h5M15 8l4 4-4 4M19 12H9",
  upload: "M12 16V4M7 9l5-5 5 5M4 16v4h16v-4",
  back: "M14 6l-6 6 6 6",
  forward: "M10 6l6 6-6 6",
  close: "M6 6l12 12M18 6L6 18",
  check: "M5 12.5l4.5 4.5L19 7.5",
} as const;

export type IconName = keyof typeof SHAPES;

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" aria-hidden="true">
      <path d={SHAPES[name]} />
    </svg>
  );
}
