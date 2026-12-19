export type UserRole = "manager" | "employee" | "customer";

export interface ShopBrief {
  id: number;
  name: string;
  slug: string;
}

export interface User {
  id: number;
  name: string;
  email: string;
  role: UserRole;
  must_change_password?: boolean;
  shop_id?: number | null;
  shop_name?: string | null;
  shop_slug?: string | null;
  phone?: string | null;
  is_active?: boolean;
  shop?: ShopBrief | null;
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface CustomerRegisterPayload {
  full_name: string;
  email: string;
  phone: string;
  password: string;
  confirm_password: string;
}

export interface ChangePasswordPayload {
  current_password: string;
  new_password: string;
  confirm_password: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export function getPortalHomePath(role: UserRole): string {
  switch (role) {
    case "manager":
      return "/manager";
    case "employee":
      return "/employee";
    case "customer":
      return "/shop";
  }
}

export function formatRoleLabel(role: UserRole): string {
  return role.charAt(0).toUpperCase() + role.slice(1);
}
