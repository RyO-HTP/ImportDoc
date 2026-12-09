import type { PDFPageProxy } from "pdfjs-dist";

function words(text: string) {
  return Array.from(text.matchAll(/[\p{L}\p{M}\p{N}]+/gu), (match) => {
    const start = match.index ?? 0;
    return { key: match[0].normalize("NFKC").toUpperCase(), start, end: start + match[0].length };
  });
}

const anchorsByField: Record<string, string[]> = {
  "party.seller": ["SELLER", "BÊN BÁN", "NGƯỜI BÁN"],
  "party.buyer": ["BUYER", "BÊN MUA", "NGƯỜI MUA", "BILL TO"],
  "party.shipper": ["SHIPPER", "NGƯỜI GỬI HÀNG"],
  "party.consignee": ["CONSIGNEE", "NGƯỜI NHẬN HÀNG"],
};

export async function findPdfEvidence(page: PDFPageProxy, value: string, fieldKey?: string | null): Promise<number[][]> {
  const query = words(value).map((word) => word.key);
  if (!query.length) return [];
  const { items, styles } = await page.getTextContent();
  const runs = items.flatMap((item) => "str" in item && item.width > 0 ? [item] : []);
  const tokens = runs.flatMap((run, index) => words(run.str).map((word) => ({ ...word, index })));
  const matches: number[] = [];
  for (let start = 0; start <= tokens.length - query.length; start += 1) {
    if (query.every((word, offset) => word === tokens[start + offset].key)) matches.push(start);
  }
  const anchors = (fieldKey ? anchorsByField[fieldKey] : [])?.map((anchor) => words(anchor).map((word) => word.key)) ?? [];
  const labelled = matches.length > 1 ? matches.filter((start) => anchors.some((anchor) =>
    start >= anchor.length && anchor.every((word, offset) => tokens[start - anchor.length + offset].key === word)
  )) : matches;
  if (labelled.length !== 1) return [];

  const ranges = new Map<number, { start: number; end: number }>();
  for (const token of tokens.slice(labelled[0], labelled[0] + query.length)) {
    const range = ranges.get(token.index);
    ranges.set(token.index, { start: range?.start ?? token.start, end: token.end });
  }
  const viewport = page.getViewport({ scale: 1 });
  return Array.from(ranges, ([index, range]) => {
    const run = runs[index];
    const [a, b, , , x, y] = run.transform;
    const direction = Math.hypot(a, b);
    const dx = direction ? a / direction : 1;
    const dy = direction ? b / direction : 0;
    const before = run.width * range.start / run.str.length;
    const after = run.width * range.end / run.str.length;
    const height = run.height || direction;
    const ascent = (styles[run.fontName]?.ascent ?? 0.8) * height;
    const points = [before, after].flatMap((along) => [ascent - height, ascent].map((up) =>
      viewport.convertToViewportPoint(x + dx * along - dy * up, y + dy * along + dx * up)
    ));
    const xs = points.map(([left]) => left / viewport.width);
    const ys = points.map(([, top]) => top / viewport.height);
    return [Math.max(0, Math.min(...xs)), Math.max(0, Math.min(...ys)),
      Math.min(1, Math.max(...xs)), Math.min(1, Math.max(...ys))];
  }).filter(([left, top, right, bottom]) => right > left && bottom > top);
}
