import { Icon } from "./Icon";

interface Props {
  page: number;
  size: number;
  total: number;
  label: string;
  onPage: (page: number) => void;
  sizes?: number[];
  onSize?: (size: number) => void;
}

export const pageCount = (total: number, size: number) => Math.max(1, Math.ceil(total / size));

/** Show the first, last and nearby pages. A gap is marked with null. */
function visiblePages(page: number, last: number): (number | null)[] {
  if (last <= 7) return Array.from({ length: last }, (_, index) => index + 1);
  const near = Math.min(Math.max(page, 3), last - 2);
  const shown = [1, near - 1, near, near + 1, last];
  return shown.flatMap((item, index) => (index && item - shown[index - 1]! > 1 ? [null, item] : [item]));
}

export function Pagination({ page, size, total, label, onPage, sizes, onSize }: Props) {
  if (total === 0) return null;
  const last = pageCount(total, size);
  const first = (page - 1) * size + 1;

  return (
    <div className="pagination">
      <span className="muted">
        {first} to {Math.min(page * size, total)} of {total} {label}
      </span>
      {sizes && onSize && (
        <label className="page-size">
          Per page
          <select value={size} onChange={(e) => onSize(Number(e.target.value))}>
            {sizes.map((value) => (
              <option key={value}>{value}</option>
            ))}
          </select>
        </label>
      )}
      {last > 1 && (
        <nav aria-label={`Pages of ${label}`}>
          <button onClick={() => onPage(page - 1)} disabled={page <= 1} aria-label="Previous page">
            <Icon name="back" />
          </button>
          {visiblePages(page, last).map((item, index) =>
            item === null ? (
              <span key={`gap-${index}`} className="gap">
                …
              </span>
            ) : (
              <button
                key={item}
                aria-current={item === page ? "page" : undefined}
                aria-label={`Page ${item}`}
                onClick={() => onPage(item)}
              >
                {item}
              </button>
            ),
          )}
          <button onClick={() => onPage(page + 1)} disabled={page >= last} aria-label="Next page">
            <Icon name="forward" />
          </button>
        </nav>
      )}
    </div>
  );
}
