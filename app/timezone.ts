export const TIME_ZONE_STORAGE_KEY = "market-radar-timezone";

export const TIME_ZONE_OPTIONS = [
  { value: "local", label: "Device local" },
  { value: "Africa/Lagos", label: "Lagos (WAT)" },
  { value: "America/New_York", label: "New York (ET)" },
  { value: "Europe/London", label: "London (UK)" },
  { value: "UTC", label: "UTC" },
] as const;

export type TimeZoneChoice = typeof TIME_ZONE_OPTIONS[number]["value"];

export function resolveTimeZone(choice: string): string {
  if (choice !== "local") return choice;
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

export function formatInTimeZone(
  value: string | number | Date,
  timeZone: string,
  options: Intl.DateTimeFormatOptions = {},
): string {
  const date = value instanceof Date ? value : new Date(value);
  if (!Number.isFinite(date.getTime())) return "Time unavailable";
  return new Intl.DateTimeFormat(undefined, { ...options, timeZone }).format(date);
}

export function dateKeyInTimeZone(value: string | number | Date, timeZone: string): string {
  const date = value instanceof Date ? value : new Date(value);
  if (!Number.isFinite(date.getTime())) return "";
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(date);
  const part = (type: string) => parts.find(item => item.type === type)?.value || "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}
