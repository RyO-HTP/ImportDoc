import { expect, it } from "vitest";
import { formatApiTimestamp } from "./timestamps";

it("shows legacy UTC timestamps and timestamps with an explicit offset in Vietnam time", () => {
  const legacy = formatApiTimestamp("2026-12-04T15:08:31.727105");
  expect(legacy).toContain("22:08");
  expect(formatApiTimestamp("2026-12-04T15:08:31Z")).toBe(legacy);
  expect(formatApiTimestamp("2026-12-04T22:08:31+07:00")).toBe(legacy);
  expect(formatApiTimestamp("2026-12-04T19:30:00")).toMatch(/02:30.*5\/12\/26/);
});
