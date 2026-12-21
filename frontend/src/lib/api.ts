import axios, { AxiosError } from "axios";

export const TOKEN_STORAGE_KEY = "smartretail_access_token";

export const API_URL = (
  import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8001"
).replace(/\/+$/, "");

let onUnauthorizedHandler: (() => void) | null = null;

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorizedHandler = handler;
}

export const api = axios.create({
  baseURL: API_URL,
  headers: {
    "Content-Type": "application/json",
    Accept: "application/json",
  },
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem(TOKEN_STORAGE_KEY);
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error: AxiosError) => {
    const status = error.response?.status;
    const requestUrl = error.config?.url ?? "";
    const isAuthAttempt =
      requestUrl.includes("/api/auth/login") ||
      requestUrl.includes("/api/auth/register") ||
      requestUrl.includes("/api/auth/google/");

    if (status === 401 && !isAuthAttempt) {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
      if (onUnauthorizedHandler) {
        onUnauthorizedHandler();
      } else if (window.location.pathname !== "/login") {
        window.location.assign("/login");
      }
    }

    return Promise.reject(error);
  }
);

export function extractApiError(error: unknown, fallback: string): string {
  if (axios.isAxiosError(error)) {
    const data = error.response?.data as
      | { detail?: string | Array<{ msg?: string }> }
      | undefined;
    if (typeof data?.detail === "string") {
      return data.detail;
    }
    if (Array.isArray(data?.detail) && data.detail.length > 0) {
      return data.detail
        .map((item) => item.msg)
        .filter(Boolean)
        .join(", ");
    }
    return error.message || fallback;
  }
  if (error instanceof Error) {
    return error.message;
  }
  return fallback;
}

export function extractFieldErrors(error: unknown): Record<string, string> {
  if (!axios.isAxiosError(error)) return {};
  const data = error.response?.data as
    | { errors?: Record<string, string>; detail?: Array<{ loc?: string[]; msg?: string }> }
    | undefined;
  if (data?.errors && typeof data.errors === "object") {
    return data.errors;
  }
  const map: Record<string, string> = {};
  if (Array.isArray(data?.detail)) {
    for (const item of data.detail) {
      const key = item.loc?.[item.loc.length - 1];
      if (key && item.msg) {
        map[key] = item.msg.replace("Value error, ", "");
      }
    }
  }
  return map;
}
