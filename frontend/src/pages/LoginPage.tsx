import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowLeft, Eye, EyeOff, LogIn } from "lucide-react";
import { toast } from "sonner";

import { GoogleSignInButton } from "@/components/shared/GoogleSignInButton";
import { useAuth } from "@/context/AuthContext";
import { extractApiError } from "@/lib/api";
import { getPortalHomePath } from "@/types/auth";

const GOOGLE_ERROR_MESSAGES: Record<string, string> = {
  cancelled: "Google sign-in was cancelled.",
  staff_not_allowed:
    "Google sign-in is for customer accounts only. Managers and employees must sign in with email and password.",
  email_not_verified: "Your Google email address must be verified before signing in.",
  account_disabled: "This account has been deactivated. Please contact the store.",
  google_account_mismatch: "This email is already linked to a different Google account.",
  not_configured: "Google sign-in is not configured yet on the server.",
  invalid_state: "Google sign-in session expired or failed security check. Please try again.",
  oauth_failed: "Google sign-in could not be completed. Please try again.",
};

export function LoginPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const nextParam = searchParams.get("next");
  const googleErrorCode = searchParams.get("google_error");
  const safeNext =
    nextParam && nextParam.startsWith("/") && !nextParam.startsWith("//")
      ? nextParam
      : null;

  const { login, user, isAuthenticated, loading } = useAuth();
  const navigate = useNavigate();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!googleErrorCode) return;
    const msg =
      GOOGLE_ERROR_MESSAGES[googleErrorCode] ||
      "Google sign-in could not be completed. Please try again.";
    setError(msg);
    toast.error(msg);
    const nextSearch = new URLSearchParams(searchParams);
    nextSearch.delete("google_error");
    setSearchParams(nextSearch, { replace: true });
  }, [googleErrorCode, searchParams, setSearchParams]);

  useEffect(() => {
    if (!loading && isAuthenticated && user) {
      if (user.must_change_password) {
        navigate("/change-password", { replace: true });
      } else if (user.role === "customer" && safeNext) {
        navigate(safeNext, { replace: true });
      } else {
        navigate(getPortalHomePath(user.role), { replace: true });
      }
    }
  }, [loading, isAuthenticated, user, navigate, safeNext]);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setSubmitting(true);

    try {
      const loggedIn = await login({ email: email.trim(), password });
      toast.success(`Welcome back, ${loggedIn.name}!`);
      if (loggedIn.must_change_password) {
        navigate("/change-password", { replace: true });
      } else if (loggedIn.role === "customer" && safeNext) {
        navigate(safeNext, { replace: true });
      } else {
        navigate(getPortalHomePath(loggedIn.role), { replace: true });
      }
    } catch (err) {
      const msg = extractApiError(err, "Invalid email or password.");
      setError(msg);
      toast.error(msg);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="kv-surface min-h-screen flex flex-col justify-center px-5 py-10">
      <div className="mx-auto w-full max-w-md space-y-6">
        <div className="flex items-center justify-between">
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 kv-mono text-[11px] text-[var(--kv-muted-1)] hover:text-[var(--kv-cobalt)]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Home
          </Link>
          <span className="kv-display text-xl tracking-wide">
            SAI <span className="text-[var(--kv-cobalt)]">SMARTRETAIL</span>
          </span>
        </div>

        <div className="kv-hairline-card p-6 sm:p-8 space-y-6 kv-fade-up">
          <div className="space-y-1.5">
            <p className="kv-mono text-[10px] text-[var(--kv-cobalt)]">
              Unified Sign In
            </p>
            <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">
              Welcome Back
            </h1>
            <p className="text-sm text-[var(--kv-muted-1)]">
              Sign in as a customer, employee, or manager.
            </p>
          </div>

          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            {error && (
              <div
                role="alert"
                className="border border-red-300 bg-red-50 px-3.5 py-2.5 text-sm text-red-700"
              >
                {error}
              </div>
            )}

            <div className="space-y-1.5">
              <label
                htmlFor="login-email"
                className="kv-mono block text-[10px] text-[var(--kv-muted-2)]"
              >
                Email
              </label>
              <input
                id="login-email"
                type="email"
                autoComplete="email"
                required
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="w-full border border-[var(--kv-hairline)] bg-white px-3.5 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
              />
            </div>

            <div className="space-y-1.5">
              <label
                htmlFor="login-password"
                className="kv-mono block text-[10px] text-[var(--kv-muted-2)]"
              >
                Password
              </label>
              <div className="relative">
                <input
                  id="login-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  required
                  placeholder="Enter your password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full border border-[var(--kv-hairline)] bg-white px-3.5 pr-10 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((s) => !s)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-[var(--kv-muted-2)] hover:text-[var(--kv-ink)] cursor-pointer"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="kv-btn-primary w-full !py-3 mt-2"
            >
              <LogIn className="h-4 w-4" />
              {submitting ? "Signing in..." : "Login"}
            </button>
          </form>

          <div className="space-y-3">
            <div className="relative flex items-center py-1">
              <div className="flex-grow border-t border-[var(--kv-hairline)]" />
              <span className="mx-3 kv-mono text-[10px] text-[var(--kv-muted-2)]">OR</span>
              <div className="flex-grow border-t border-[var(--kv-hairline)]" />
            </div>
            <GoogleSignInButton nextPath={safeNext ?? "/shop"} />
            <p className="text-center kv-mono text-[10px] text-[var(--kv-muted-2)]">
              Customers only · Staff use email &amp; password
            </p>
          </div>

          <div className="border-t border-[var(--kv-hairline)] pt-5 text-center text-sm text-[var(--kv-muted-1)]">
            <p>
              New customer?{" "}
              <Link
                to="/register/customer"
                className="font-semibold text-[var(--kv-cobalt)] hover:underline"
              >
                Create an account
              </Link>
            </p>
          </div>
        </div>
      </div>
    </main>
  );
}
