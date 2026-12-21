import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { api, setUnauthorizedHandler, TOKEN_STORAGE_KEY } from "@/lib/api";
import type {
  ChangePasswordPayload,
  CustomerRegisterPayload,
  LoginPayload,
  TokenResponse,
  User,
} from "@/types/auth";

interface AuthContextValue {
  user: User | null;
  token: string | null;
  loading: boolean;
  isAuthenticated: boolean;
  login: (payload: LoginPayload) => Promise<User>;
  registerCustomer: (payload: CustomerRegisterPayload) => Promise<User>;
  applyTokenSession: (data: TokenResponse) => User;
  changePassword: (payload: ChangePasswordPayload) => Promise<User>;
  refreshUser: () => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() =>
    localStorage.getItem(TOKEN_STORAGE_KEY)
  );
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState<boolean>(() =>
    Boolean(localStorage.getItem(TOKEN_STORAGE_KEY))
  );
  const skipNextFetchRef = useRef(false);

  const logout = useCallback(() => {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    skipNextFetchRef.current = false;
    setToken(null);
    setUser(null);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      logout();
      if (window.location.pathname !== "/login") {
        window.location.assign("/login");
      }
    });
    return () => setUnauthorizedHandler(null);
  }, [logout]);

  const fetchMe = useCallback(async () => {
    try {
      const response = await api.get<User>("/api/auth/me");
      setUser(response.data);
    } catch {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
      setToken(null);
      setUser(null);
    }
  }, []);

  useEffect(() => {
    if (!token) {
      setUser(null);
      setLoading(false);
      return;
    }
    if (skipNextFetchRef.current) {
      skipNextFetchRef.current = false;
      setLoading(false);
      return;
    }

    let active = true;
    setLoading(true);
    api
      .get<User>("/api/auth/me")
      .then((response) => {
        if (active) setUser(response.data);
      })
      .catch(() => {
        if (active) {
          localStorage.removeItem(TOKEN_STORAGE_KEY);
          setToken(null);
          setUser(null);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [token]);

  const applyTokenSession = useCallback((data: TokenResponse): User => {
    localStorage.setItem(TOKEN_STORAGE_KEY, data.access_token);
    skipNextFetchRef.current = true;
    setToken(data.access_token);
    setUser(data.user);
    return data.user;
  }, []);

  const login = useCallback(
    async (payload: LoginPayload): Promise<User> => {
      const { data } = await api.post<TokenResponse>("/api/auth/login", payload);
      return applyTokenSession(data);
    },
    [applyTokenSession]
  );

  const registerCustomer = useCallback(
    async (payload: CustomerRegisterPayload): Promise<User> => {
      const { data } = await api.post<TokenResponse>(
        "/api/auth/register/customer",
        payload
      );
      return applyTokenSession(data);
    },
    [applyTokenSession]
  );

  const changePassword = useCallback(
    async (payload: ChangePasswordPayload): Promise<User> => {
      const { data } = await api.post<User>("/api/auth/change-password", payload);
      setUser(data);
      return data;
    },
    []
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      token,
      loading,
      isAuthenticated: Boolean(user && token),
      login,
      registerCustomer,
      applyTokenSession,
      changePassword,
      refreshUser: fetchMe,
      logout,
    }),
    [
      user,
      token,
      loading,
      login,
      registerCustomer,
      applyTokenSession,
      changePassword,
      fetchMe,
      logout,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside an AuthProvider");
  }
  return ctx;
}
