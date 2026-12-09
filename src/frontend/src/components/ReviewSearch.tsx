function searchText(value: string) {
  return value.toLowerCase().normalize("NFKD").replace(/\p{M}+/gu, "").replaceAll("đ", "d")
    .replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

export function reviewSearch(query: string) {
  const normalized = searchText(query.replace(/\bb\s*\/\s*l\b/gi, "BL"));
  if (!normalized) return null;
  const terms = normalized.split(" ");
  return (...values: (string | null | undefined)[]) => {
    const searchable = values.flatMap((value) => {
      const text = searchText(value ?? "");
      return text ? [text.replaceAll(" ", "")] : [];
    });
    return terms.every((term) => searchable.some((value) => value.includes(term)));
  };
}

const fieldAliases: Record<string, string> = {
  "document.bill": "B/L số vận đơn",
  "declaration.bill_of_lading_no": "B/L số vận đơn",
  "transport.waybill_no": "B/L BL Bill of Lading số vận đơn",
  "transport.loading_port": "POL Port of Loading cảng xếp hàng",
  "transport.discharge_port": "POD Port of Discharge cảng dỡ hàng",
  "party.seller": "seller bên bán người bán",
  "party.buyer": "buyer bên mua người mua",
};

export function reviewFieldTerms(key?: string) {
  if (!key) return "";
  const party = key.startsWith("party.") ? key.split(".").slice(0, 2).join(".") : key;
  return `${key} ${fieldAliases[party] ?? ""}`;
}

interface ReviewSearchProps {
  label: string;
  value: string;
  count: number | null;
  onChange: (value: string) => void;
  onFirstResult?: () => void;
}

export default function ReviewSearch({ label, value, count, onChange, onFirstResult }: ReviewSearchProps) {
  return (
    <div role="search" aria-label={label} className="flex shrink-0 flex-wrap items-center gap-2 border-b border-divider px-3 py-2">
      <div className="flex min-w-0 flex-1 items-center gap-1 rounded-md border border-hairline bg-canvas focus-within:border-action">
        <input type="search" aria-label={label} placeholder={label} value={value}
          className="type-caption min-w-0 flex-1 px-2.5 py-1.5 text-ink outline-none placeholder:text-ink-48 [&::-webkit-search-cancel-button]:hidden"
          onChange={(event) => onChange(event.target.value)} onKeyDown={(event) => {
            if (event.nativeEvent.isComposing) return;
            if (event.key === "Escape" && value) {
              event.preventDefault();
              onChange("");
            }
            if (event.key === "Enter" && onFirstResult) {
              event.preventDefault();
              onFirstResult();
            }
          }} />
        {value ? <button type="button" aria-label={`Xóa ${label.toLowerCase()}`} onClick={() => onChange("")}
          className="type-fine-print rounded px-2 py-1 text-action hover:bg-pearl">Xóa</button> : null}
      </div>
      {count !== null ? <span role="status" className="type-fine-print text-ink-48">{count} kết quả</span> : null}
    </div>
  );
}
