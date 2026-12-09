import type { DocumentExtraction, FieldRow } from "../api/types";

export interface ReviewFieldRow {
  key: string;
  field: FieldRow;
  label: string;
  value: string;
  unit: string | null;
  page: number | null;
  cellRef: string | null;
  scope: string | null;
  heading?: string;
  partyRow?: "name" | "detail";
}

const totals: Record<string, [label: string, unitField?: string]> = {
  "transport.container_count": ["Tổng số container"],
  "transport.packages": ["Tổng số kiện", "transport.package_unit"],
  "transport.gross_weight_kg": ["Tổng khối lượng cả bì (Gross)", "transport.gross_weight_unit"],
  "transport.net_weight_kg": ["Tổng khối lượng tịnh (Net)", "transport.net_weight_unit"],
  "transport.volume_cbm": ["Tổng thể tích hàng", "transport.volume_unit"],
  "transport.goods_quantity": ["Tổng số lượng hàng", "transport.goods_unit"],
};

const totalUnits = new Map(Object.values(totals).flatMap(([label, key]) =>
  key ? [[key, `Đơn vị · ${label.toLocaleLowerCase("vi")}`] as const] : [],
));
const partyOrder = ["shipper", "consignee", "notify", "seller", "buyer", "exporter", "importer",
  "entrusted_importer", "entrusted_exporter", "producer", "payer", "beneficiary", "insured"];
const partyRoleLabels: Record<string, string> = {
  shipper: "Người gửi hàng", consignee: "Người nhận hàng", notify: "Bên thông báo", seller: "Bên bán",
  buyer: "Bên mua", exporter: "Người xuất khẩu", importer: "Người nhập khẩu", producer: "Nhà sản xuất",
  payer: "Người thanh toán", beneficiary: "Người thụ hưởng", insured: "Người được bảo hiểm",
};
const partyAttributes = ["address", "phone", "tax_code", "postcode", "country_code"];
const shippingRoles = new Set(["shipper", "consignee", "notify"]);
const tableLabels: Record<string, string> = {
  SALES_CONTRACT_PO: "Bảng mô tả, số lượng và đơn giá",
  COMMERCIAL_INVOICE: "Bảng hàng hóa trên hóa đơn",
  PACKING_LIST: "Bảng chi tiết đóng gói",
  ARRIVAL_NOTICE: "Bảng chi tiết hàng đến",
  TRANSPORT_DOCUMENT: "Bảng chi tiết hàng trên vận đơn",
};
const headerUnits = new Set([
  ...totalUnits.keys(), "totals.currency", "line.unit", "line.volume_unit", "line.currency", "line.price_unit",
]);
const bundleRouteLabels: Record<string, string> = {
  "transport.container_no": "Số container",
  "transport.loading_port": "Cảng xếp hàng (POL)",
  "transport.discharge_port": "Cảng dỡ hàng (POD)",
  "transport.destination_port": "Cảng đích (Port of Destination)",
  "transport.delivery_place": "Nơi giao hàng (Port of Delivery)",
};

function pageKey(field: FieldRow) {
  return `${field.section_id ?? field.section_type ?? ""}:${field.page ?? ""}`;
}

function partyField(field: FieldRow) {
  const [prefix, key, attribute] = field.field_key.split(".");
  if (prefix === "party") return { namespace: prefix, role: key, attribute };
  const declaration = /^declaration\.(entrusted_importer|entrusted_exporter|importer|exporter)_(name|address|phone|tax_code|postcode|country_code)$/.exec(field.field_key);
  if (!declaration) return undefined;
  return { namespace: prefix, role: declaration[1], attribute: declaration[2] === "name" ? undefined : declaration[2] };
}

function partyNameAnchors(fields: FieldRow[]) {
  const names = new Map<string, FieldRow[]>();
  const keyOf = (field: FieldRow, party: NonNullable<ReturnType<typeof partyField>>) =>
    `${field.section_id == null ? pageKey(field) : `section-${field.section_id}`}:${party.namespace}:${party.role}`;
  for (const field of fields) {
    const party = partyField(field);
    if (!party || party.attribute || !(field.raw_value ?? field.normalized_value)?.trim()) continue;
    const key = keyOf(field, party);
    const group = names.get(key) ?? [];
    group.push(field);
    names.set(key, group);
  }
  const anchors = new Map<number, FieldRow>();
  for (const field of fields) {
    const party = partyField(field);
    if (!party?.attribute) continue;
    const candidates = names.get(keyOf(field, party)) ?? [];
    const samePage = candidates.filter((name) => name.page === field.page);
    const possible = samePage.length ? samePage : candidates;
    if (possible.length === 1) {
      anchors.set(field.id, possible[0]);
    } else if (field.bbox && samePage.length > 1) {
      const [x, y, right] = field.bbox;
      const above = samePage.flatMap((name) => {
        if (!name.bbox) return [];
        const [left, top, end] = name.bbox;
        return left < right && x < end && top <= y && y - top < .12 ? [{ name, top }] : [];
      }).sort((a, b) => b.top - a.top);
      if (above[0] && (!above[1] || above[0].top - above[1].top >= .006)) anchors.set(field.id, above[0].name);
    }
  }
  return anchors;
}

function samePageUnit(fields: FieldRow[], field: FieldRow, unitKey: string): string | null {
  const candidates = fields.filter((unit) => unit.field_key === unitKey && pageKey(unit) === pageKey(field));
  const seen = new Map(candidates.flatMap((unit) => {
    const raw = (unit.raw_value ?? unit.normalized_value)?.trim();
    return raw ? [[raw.toUpperCase(), raw] as const] : [];
  }));
  return seen.size === 1 ? seen.values().next().value ?? null : null;
}

interface FieldBlock {
  role?: string;
  kind: "party" | "line" | "totals" | "route" | "field";
  rows: ReviewFieldRow[];
  top: number;
  left: number;
  sequence: number;
  heading?: string;
  nameLocated?: boolean;
  anchor?: FieldRow;
}

export function rowsForDocument(doc: DocumentExtraction): ReviewFieldRow[] {
  const all = [
    ...doc.fields.map((field) => ({ field, scope: null, sequence: field.id })),
    ...doc.line_items.flatMap((item) => {
      const bundle = item.fields.find((field) => field.field_key === "line.bundle_no")?.raw_value;
      return item.fields.map((field) => ({ field, scope: bundle ? `Bó ${bundle}` : `Dòng hàng ${item.seq}`, sequence: item.seq }));
    }),
  ];
  const items = new Map(doc.line_items.map((item) => [item.id, item.fields]));
  const partyAnchors = partyNameAnchors(doc.fields);
  const bundlePages = new Set(doc.fields.filter((field) => field.field_key === "packing.bundle_order_no").map(pageKey));
  const bundleRoutePages = new Set(doc.fields.filter((field) => bundlePages.has(pageKey(field))
    && field.field_key !== "transport.container_no" && bundleRouteLabels[field.field_key]).map(pageKey));
  const seen = new Set<string>();
  const blocks = new Map<string, FieldBlock>();
  for (const {field, scope, sequence} of all) {
    const value = field.raw_value ?? field.normalized_value ?? "";
    const identity = JSON.stringify([pageKey(field), field.field_key, field.cell_ref, field.bbox, field.line_item_id, value, field.normalized_value]);
    if (!value.trim() || seen.has(identity)) continue;
    seen.add(identity);

    const party = partyField(field);
    const role = party?.role;
    const anchor = party?.attribute ? partyAnchors.get(field.id) : party ? field : undefined;
    const page = pageKey(anchor ?? field);
    const isBundlePage = bundlePages.has(page);
    const total = totals[field.field_key];
    const unitLabel = totalUnits.get(field.field_key);
    const isTotal = field.line_item_id == null && (Boolean(total || unitLabel)
      || field.field_key.startsWith("totals.") || field.field_key.startsWith("packing.total_"));
    const routeLabel = bundleRoutePages.has(page) && field.line_item_id == null ? bundleRouteLabels[field.field_key] : undefined;
    const kind = role ? "party" : field.line_item_id != null ? "line" : isTotal ? "totals" : routeLabel ? "route" : "field";
    const key = `${page}:${kind}:${anchor?.id ?? field.line_item_id ?? (isTotal || routeLabel ? "group" : field.id)}`;
    let block = blocks.get(key);
    if (!block) {
      block = { role, kind, anchor, rows: [], top: Infinity, left: Infinity, sequence: anchor?.id ?? sequence,
        heading: isTotal ? (isBundlePage ? "Tổng theo bảng kê / container" : "Tổng cộng trên chứng từ")
          : routeLabel ? "Tuyến vận chuyển của bảng kê" : undefined };
      blocks.set(key, block);
    }

    const orphanRole = party?.namespace === "party" && party.attribute && !anchor ? partyRoleLabels[party.role] : undefined;
    const label = isBundlePage && field.field_key === "transport.volume_cbm" ? "Thể tích container"
      : isBundlePage && field.field_key === "transport.volume_unit" ? "Đơn vị thể tích container"
      : routeLabel ?? total?.[0] ?? unitLabel ?? (orphanRole ? `${field.label_vi} · ${orphanRole}` : field.label_vi);
    let unit = field.unit ?? (total?.[1] ? samePageUnit(doc.fields, field, total[1]) : null);
    const item = field.line_item_id != null ? items.get(field.line_item_id) : undefined;
    if (item && field.field_key === "line.unit_price") {
      const basis = item.find((other) => other.field_key === "line.price_unit");
      const priceUnit = basis?.normalized_value ?? basis?.raw_value;
      const currency = samePageUnit(item, field, "line.currency");
      if (priceUnit && currency) unit = `${currency}/${priceUnit}`;
    }
    block.rows.push({
      key: `field-${field.id}`, field, label, value,
      unit: unit && !value.trimEnd().toUpperCase().endsWith(unit.toUpperCase()) ? unit : null,
      page: field.page, cellRef: field.cell_ref, scope,
      partyRow: anchor ? (party?.attribute ? "detail" : "name") : undefined,
      heading: field.field_key === "packing.bundle_order_no" ? "Bảng kê chi tiết từng bó gỗ" : undefined,
    });
  }

  const pages = new Map<string, FieldBlock[]>();
  for (const block of blocks.values()) {
    const named = block.anchor?.bbox ? block.anchor : undefined;
    block.nameLocated = Boolean(named);
    const original = block.rows.map((row) => row.field).filter((field) => !block.anchor || field.page === block.anchor.page);
    const primary = original.filter((field) => !headerUnits.has(field.field_key) && field.bbox);
    for (const field of named ? [named] : primary.length ? primary : original) {
      if (!field.bbox || field.bbox[1] >= block.top) continue;
      block.top = field.bbox[1];
      block.left = field.bbox[0];
    }
    const key = pageKey(block.anchor ?? block.rows[0].field);
    const list = pages.get(key) ?? [];
    list.push(block);
    pages.set(key, list);
  }

  const firstField = (block: FieldBlock) => block.anchor ?? block.rows[0].field;
  return [...pages.values()].sort((a, b) => (firstField(a[0]).page ?? 0) - (firstField(b[0]).page ?? 0))
    .flatMap((pageBlocks) => {
      const shippingParties = pageBlocks.filter((block) => block.role && shippingRoles.has(block.role));
      const firstParty = Math.min(...shippingParties.filter((block) => block.nameLocated).map((block) => block.top));
      const arrival = (firstField(pageBlocks[0]).section_type ?? doc.document.doc_type) === "ARRIVAL_NOTICE";
      const totalBlock = pageBlocks.find((block) => block.kind === "totals");
      const page = firstField(pageBlocks[0]).page;
      const printedHeadings = (doc.table_headings ?? []).filter((heading) => heading.page === page)
        .sort((a, b) => a.bbox[1] - b.bbox[1]);
      const labeledTables = new Set<string>();
      const totalTop = totalBlock?.top ?? Infinity;
      const lastLine = Math.max(...pageBlocks.filter((block) => block.kind === "line" && Number.isFinite(block.top)).map((block) => block.top));
      if (totalBlock && totalTop < lastLine) totalBlock.top = lastLine + 0.008;
      for (const block of pageBlocks) {
        if (arrival && block.role && shippingRoles.has(block.role) && !block.nameLocated) {
          block.top = Number.isFinite(firstParty) ? firstParty : 0.15;
          block.left = Infinity;
        }
        if (!Number.isFinite(block.top)) {
          if (block.role) block.top = shippingRoles.has(block.role) && Number.isFinite(firstParty) ? firstParty : 0.45;
          else if (block.kind === "line") block.top = Number.isFinite(totalTop) ? Math.max(totalTop - 0.008, lastLine + 0.004) : 1.1;
          else if (block.rows[0].field.field_key === "document.issuer") block.top = 0;
          else if (block.kind === "totals") block.top = 1.15;
        }
        if (block.kind === "route" && totalBlock && block.top <= totalBlock.top) block.top = totalBlock.top + 0.008;
      }
      return pageBlocks.sort((a, b) => {
        const height = Math.round(a.top * 160) - Math.round(b.top * 160);
        if (height) return height;
        if (a.role && b.role) {
          const distance = a.left - b.left;
          if (Number.isFinite(distance) && distance) return distance;
          return partyOrder.indexOf(a.role) - partyOrder.indexOf(b.role);
        }
        if (a.kind === "line" && b.kind === "line") return a.sequence - b.sequence;
        if (a.kind === "line" && b.kind === "totals") return -1;
        if (a.kind === "totals" && b.kind === "line") return 1;
        return a.left - b.left || a.sequence - b.sequence;
      }).flatMap((block) => {
        block.rows.sort((a, b) => {
          if (block.role) {
            const attrRank = (row: ReviewFieldRow) => {
              const detail = partyField(row.field)?.attribute;
              return detail ? (partyAttributes.includes(detail) ? partyAttributes.indexOf(detail) + 1 : 99) : 0;
            };
            return attrRank(a) - attrRank(b)
              || Number(Boolean(b.field.bbox)) - Number(Boolean(a.field.bbox))
              || a.value.length - b.value.length;
          }
          if (block.kind === "route") {
            const top = (a.field.bbox?.[1] ?? 2) - (b.field.bbox?.[1] ?? 2);
            if (top) return top;
          }
          return (a.field.bbox?.[0] ?? 2) - (b.field.bbox?.[0] ?? 2) || a.field.id - b.field.id;
        });
        if (block.kind === "line" && !bundlePages.has(pageKey(block.rows[0].field))) {
          const firstField = block.rows[0].field;
          const printed = printedHeadings.filter((heading) => heading.bbox[1] <= block.top).at(-1);
          const key = printed ? `printed-${printed.bbox[1]}` : "fallback";
          if (!labeledTables.has(key)) {
            const type = firstField.section_type ?? doc.document.doc_type ?? "";
            block.heading = printed?.title ?? tableLabels[type] ?? "Bảng chi tiết hàng hóa";
            labeledTables.add(key);
          }
        }
        if (block.heading) block.rows[0].heading = block.heading;
        return block.rows;
      });
    });
}
