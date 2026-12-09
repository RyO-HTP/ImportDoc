import type { PDFPageProxy } from "pdfjs-dist";
import { expect, it } from "vitest";
import { findPdfEvidence } from "./pdfEvidence";

it("selects the instance next to SELLER when the company also appears as beneficiary", async () => {
  const run = (str: string, x: number, y: number) => ({
    str, width: str.length * 5, height: 10, transform: [10, 0, 0, 10, x, y], fontName: "sample",
  });
  const page = {
    getTextContent: async () => ({
      items: [
        run("SELLER :", 30, 670),
        run("ACME MATERIALS CO., LTD", 100, 670),
        run("BENEFICIARY: ACME MATERIALS CO., LTD", 80, 430),
      ],
      styles: { sample: { ascent: 0.8 } },
    }),
    getViewport: () => ({
      width: 612, height: 792,
      convertToViewportPoint: (x: number, y: number) => [x, 792 - y],
    }),
  } as unknown as PDFPageProxy;

  const seller = await findPdfEvidence(page, "Acme Materials Co., Ltd", "party.seller");
  expect(seller).toHaveLength(1);
  expect(seller[0][0]).toBeCloseTo(100 / 612);
  expect(seller[0][1]).toBeCloseTo((792 - 678) / 792);
  expect(await findPdfEvidence(page, "Acme Materials Co., Ltd")).toEqual([]);
});
