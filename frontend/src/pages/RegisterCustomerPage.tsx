import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowLeft, Eye, EyeOff, UserPlus } from "lucide-react";
import { toast } from "sonner";

import { GoogleSignInButton } from "@/components/shared/GoogleSignInButton";
import { useAuth } from "@/context/AuthContext";
import { extractApiError, extractFieldErrors } from "@/lib/api";

export function RegisterCustomerPage() {
  const { registerCustomer } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const nextParam = searchParams.get("next");
  const safeNext =
    nextParam && nextParam.startsWith("/") && !nextParam.startsWith("//")
      ? nextParam
      : "/shop";

  const [form, setForm] = useState({
    full_name: "",
    email: "",
    phone: "",
    password: "",
    confirm_password: "",
  });
  const [showPw, setShowPw] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const validateClient = (): Record<string, string> => {
    const next: Record<string, string> = {};
    if (form.full_name.trim().length < 2) {
      next.full_name = "Enter your full name (at least 2 characters).";
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim())) {
      next.email = "Enter a valid email address.";
    }
    const digits = form.phone.replace(/\D/g, "");
    if (digits.length < 10 || digits.length > 15) {
      next.phone = "Enter a valid phone number (10 to 15 digits).";
    }
    if (
      form.password.length < 8 ||
      !/[A-Za-z]/.test(form.password) ||
      !/\d/.test(form.password)
    ) {
      next.password = "At least 8 characters with a letter and a number.";
    }
    if (form.password !== form.confirm_password) {
      next.confirm_password = "Passwords do not match.";
    }
    return next;
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    const clientErrors = validateClient();
    if (Object.keys(clientErrors).length > 0) {
      setErrors(clientErrors);
      return;
    }

    setErrors({});
    setSubmitting(true);
    try {
      await registerCustomer({
        full_name: form.full_name.trim(),
        email: form.email.trim(),
        phone: form.phone.trim(),
        password: form.password,
        confirm_password: form.confirm_password,
      });
      toast.success("Account created! Welcome to Sai SmartRetail.");
      navigate(safeNext, { replace: true });
    } catch (err) {
      const fields = extractFieldErrors(err);
      if (Object.keys(fields).length > 0) setErrors(fields);
      const msg = extractApiError(err, "Could not create account.");
      setFormError(msg);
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

        <div className="kv-hairline-card p-6 sm:p-8 space-y-5 kv-fade-up">
          <div className="space-y-1.5">
            <p className="kv-mono text-[10px] text-[var(--kv-cobalt)]">
              Customer Registration
            </p>
            <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">
              Create Your Account
            </h1>
            <p className="text-sm text-[var(--kv-muted-1)]">
              Create your account to shop fresh groceries and daily essentials from Sai SmartRetail.
            </p>
          </div>

          <div className="space-y-3">
            <GoogleSignInButton nextPath={safeNext} />
            <div className="relative flex items-center py-1">
              <div className="flex-grow border-t border-[var(--kv-hairline)]" />
              <span className="mx-3 kv-mono text-[10px] text-[var(--kv-muted-2)]">
                OR WITH EMAIL
              </span>
              <div className="flex-grow border-t border-[var(--kv-hairline)]" />
            </div>
          </div>

          <form onSubmit={(e) => void handleSubmit(e)} noValidate className="space-y-4">
            {formError && (
              <div
                role="alert"
                className="border border-red-300 bg-red-50 px-3.5 py-2.5 text-sm text-red-700"
              >
                {formError}
              </div>
            )}

            <div className="space-y-1">
              <label className="kv-mono block text-[10px] text-[var(--kv-muted-2)]">
                Full Name
              </label>
              <input
                type="text"
                value={form.full_name}
                onChange={(e) => setForm({ ...form, full_name: e.target.value })}
                placeholder="Aarav Sharma"
                className="w-full border border-[var(--kv-hairline)] px-3.5 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
              />
              {errors.full_name && <p className="text-xs text-red-600">{errors.full_name}</p>}
            </div>

            <div className="space-y-1">
              <label className="kv-mono block text-[10px] text-[var(--kv-muted-2)]">
                Email
              </label>
              <input
                type="email"
                value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
                placeholder="you@example.com"
                className="w-full border border-[var(--kv-hairline)] px-3.5 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
              />
              {errors.email && <p className="text-xs text-red-600">{errors.email}</p>}
            </div>

            <div className="space-y-1">
              <label className="kv-mono block text-[10px] text-[var(--kv-muted-2)]">
                Phone
              </label>
              <input
                type="tel"
                value={form.phone}
                onChange={(e) => setForm({ ...form, phone: e.target.value })}
                placeholder="9876543210"
                className="w-full border border-[var(--kv-hairline)] px-3.5 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
              />
              {errors.phone && <p className="text-xs text-red-600">{errors.phone}</p>}
            </div>

            <div className="space-y-1">
              <label className="kv-mono block text-[10px] text-[var(--kv-muted-2)]">
                Password
              </label>
              <div className="relative">
                <input
                  type={showPw ? "text" : "password"}
                  value={form.password}
                  onChange={(e) => setForm({ ...form, password: e.target.value })}
                  placeholder="Min 8 chars, letter + number"
                  className="w-full border border-[var(--kv-hairline)] px-3.5 pr-10 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => setShowPw((s) => !s)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-[var(--kv-muted-2)] cursor-pointer"
                >
                  {showPw ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
              {errors.password && <p className="text-xs text-red-600">{errors.password}</p>}
            </div>

            <div className="space-y-1">
              <label className="kv-mono block text-[10px] text-[var(--kv-muted-2)]">
                Confirm Password
              </label>
              <input
                type={showPw ? "text" : "password"}
                value={form.confirm_password}
                onChange={(e) => setForm({ ...form, confirm_password: e.target.value })}
                placeholder="Re-enter password"
                className="w-full border border-[var(--kv-hairline)] px-3.5 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
              />
              {errors.confirm_password && (
                <p className="text-xs text-red-600">{errors.confirm_password}</p>
              )}
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="kv-btn-primary w-full !py-3 mt-2"
            >
              <UserPlus className="h-4 w-4" />
              {submitting ? "Creating Account..." : "Create Account"}
            </button>
          </form>

          <div className="border-t border-[var(--kv-hairline)] pt-4 text-center text-sm text-[var(--kv-muted-1)]">
            <p>
              Already have an account?{" "}
              <Link
                to="/login"
                className="font-semibold text-[var(--kv-cobalt)] hover:underline"
              >
                Login
              </Link>
            </p>
          </div>
        </div>
      </div>
    </main>
  );
}
