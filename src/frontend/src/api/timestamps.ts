const dateTimeFormatter = new Intl.DateTimeFormat("vi-VN", {
  dateStyle: "short",
  timeStyle: "short",
  timeZone: "Asia/Ho_Chi_Minh",
});

const isoWithoutOffset = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?$/;

export function formatApiTimestamp(value: string): string {
  // SQLite returns stored UTC timestamps without their original offset.
  const iso = value.replace(/(\.\d{3})\d+(?=Z|[+-]|$)/, "$1");
  const date = new Date(isoWithoutOffset.test(iso) ? `${iso}Z` : iso);
  return Number.isNaN(date.getTime()) ? value : dateTimeFormatter.format(date);
}
