// Shared barcode normalizer, check-digit validator, and multi-frame confirmation helper.
// Mirrors backend/app/core/barcode.py — barcodes are ALWAYS kept as strings.

const CONTROL_CHARS_RE = /[\x00-\x1f\x7f]+/g; // eslint-disable-line no-control-regex
const WHITESPACE_RE = /\s+/g;
const AIM_PREFIX_RE = /^\][A-Za-z][0-9]/;

export function normalizeBarcode(raw: string | null | undefined): string {
  if (raw == null) return "";
  return String(raw)
    .replace(CONTROL_CHARS_RE, "")
    .replace(WHITESPACE_RE, "")
    .replace(AIM_PREFIX_RE, "")
    .toUpperCase();
}

export function barcodeLookupCandidates(raw: string | null | undefined): string[] {
  const norm = normalizeBarcode(raw);
  if (!norm) return [];
  const list = [norm];
  if (/^\d+$/.test(norm)) {
    if (norm.length === 12) list.push(`0${norm}`);
    else if (norm.length === 13 && norm.startsWith("0")) list.push(norm.slice(1));
  }
  return list;
}

export function isValidEan13(code: string): boolean {
  if (!/^\d{13}$/.test(code)) return false;
  const d = code.split("").map(Number);
  let sum = 0;
  for (let i = 0; i < 12; i++) sum += i % 2 === 0 ? d[i] : d[i] * 3;
  return d[12] === (10 - (sum % 10)) % 10;
}

export function isValidEan8(code: string): boolean {
  if (!/^\d{8}$/.test(code)) return false;
  const d = code.split("").map(Number);
  const sum = 3 * (d[0] + d[2] + d[4] + d[6]) + (d[1] + d[3] + d[5]);
  return d[7] === (10 - (sum % 10)) % 10;
}

export function isValidUpcA(code: string): boolean {
  if (!/^\d{12}$/.test(code)) return false;
  const d = code.split("").map(Number);
  let sum = 0;
  for (let i = 0; i < 11; i++) sum += i % 2 === 0 ? d[i] * 3 : d[i];
  return d[11] === (10 - (sum % 10)) % 10;
}

export function verifyBarcodeCheckDigit(
  raw: string,
  reportedType?: string | null
): boolean {
  const norm = normalizeBarcode(raw);
  if (!norm) return false;
  const t = (reportedType ?? "").toUpperCase().replace(/[-\s]/g, "_");
  if (t.includes("EAN_13") || t.includes("EAN13")) return isValidEan13(norm);
  if (t.includes("EAN_8") || t.includes("EAN8")) return isValidEan8(norm);
  if (t.includes("UPC_A") || t.includes("UPCA")) return isValidUpcA(norm);

  if (/^\d+$/.test(norm)) {
    if (norm.length === 13) return isValidEan13(norm);
    if (norm.length === 12) return isValidUpcA(norm);
    if (norm.length === 8) return isValidEan8(norm);
  }
  return true;
}

export function inferBarcodeType(code: string, reportedType?: string | null): string {
  if (reportedType) {
    const clean = reportedType.toUpperCase().replace(/_/g, "-");
    if (
      ["EAN-13", "EAN-8", "UPC-A", "UPC-E", "CODE-128", "CODE-39"].includes(clean)
    ) {
      return clean;
    }
  }
  const norm = normalizeBarcode(code);
  if (/^\d+$/.test(norm)) {
    if (norm.length === 13) return "EAN-13";
    if (norm.length === 12) return "UPC-A";
    if (norm.length === 8) return "EAN-8";
  }
  return reportedType ? reportedType.toUpperCase() : "BARCODE";
}

/**
 * Requires the same decoded value in `requiredFrames` consecutive reads before
 * confirming, preventing single-frame camera misreads.
 */
export class FrameConfirmTracker {
  private lastCode = "";
  private streak = 0;
  private readonly requiredFrames: number;

  constructor(requiredFrames = 2) {
    this.requiredFrames = Math.max(1, requiredFrames);
  }

  push(code: string): boolean {
    const norm = normalizeBarcode(code);
    if (!norm) {
      this.reset();
      return false;
    }
    if (norm === this.lastCode) {
      this.streak += 1;
    } else {
      this.lastCode = norm;
      this.streak = 1;
    }
    if (this.streak >= this.requiredFrames) {
      this.streak = 0;
      return true;
    }
    return false;
  }

  reset(): void {
    this.lastCode = "";
    this.streak = 0;
  }
}
