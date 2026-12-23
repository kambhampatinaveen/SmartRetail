/**
 * Centralized store identity, contact details, and timings.
 * Replace placeholder values below with your real store details.
 */
export const STORE_CONFIG = {
  name: "Sai SmartRetail",
  tagline:
    "Fresh groceries and daily essentials with in-store billing, online ordering, and live stock in one system.",
  contact: {
    address: "[YOUR STORE ADDRESS, CITY, STATE - PINCODE]",
    phone: "[YOUR PHONE NUMBER]",
    email: "[YOUR EMAIL ADDRESS]",
  },
  timings: {
    weekdays: "[MON–SAT: OPEN TIME – CLOSE TIME]",
    weekends: "[SUNDAY: OPEN TIME – CLOSE TIME]",
  },
  copyrightYear: new Date().getFullYear(),
} as const;
