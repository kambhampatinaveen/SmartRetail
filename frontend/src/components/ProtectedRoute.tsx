import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { useAuth } from "@/context/AuthContext";
import type { UserRole } from "@/types/auth";

interface ProtectedRouteProps {
  allowedRoles: UserRole[];
  children: ReactNode;
  allowPasswordChangePending?: boolean;
  redirectTo?: string;
}

export function ProtectedRoute({
  allowedRoles,
  children,
  allowPasswordChangePending = false,
  redirectTo = "/login",
}: ProtectedRouteProps) {
  const { user, loading, isAuthenticated } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <main className="kv-surface min-h-screen flex items-center justify-center p-6">
        <p className="kv-mono text-xs text-[var(--kv-muted-2)]">
          Checking your session...
        </p>
      </main>
    );
  }

  if (!isAuthenticated || !user) {
    const next = encodeURIComponent(location.pathname + location.search);
    return <Navigate to={`${redirectTo}?next=${next}`} replace />;
  }

  // Force new employees (or password-reset users) to change their temporary password first.
  if (user.must_change_password && !allowPasswordChangePending) {
    return <Navigate to="/change-password" replace />;
  }

  if (!allowedRoles.includes(user.role)) {
    return (
      <Navigate
        to="/unauthorized"
        state={{ attemptedPath: location.pathname }}
        replace
      />
    );
  }

  return <>{children}</>;
}
