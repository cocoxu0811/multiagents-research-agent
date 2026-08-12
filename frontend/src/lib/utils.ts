import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
export const WS_BASE = API_BASE.replace(/^http/, "ws");

const ISO_DATE_TIME =
  /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?$/;

export function formatDataValue(
  value: unknown,
  declaredType?: string
): string {
  if (value == null) return "—";

  const type = declaredType?.toUpperCase() ?? "";
  const isDate = type === "DATE";
  const isDateTime =
    type.includes("TIMESTAMP") || type.includes("DATETIME");

  if (typeof value === "number" && (isDate || isDateTime)) {
    const date = new Date(value);
    if (!Number.isNaN(date.getTime())) {
      const iso = date.toISOString();
      return isDate ? iso.slice(0, 10) : iso.slice(0, 19).replace("T", " ");
    }
  }

  if (typeof value === "string") {
    const match = value.match(ISO_DATE_TIME);
    if (match) {
      if (isDate || match[2] === "00:00:00") return match[1];
      return `${match[1]} ${match[2]}`;
    }
  }

  return String(value);
}
