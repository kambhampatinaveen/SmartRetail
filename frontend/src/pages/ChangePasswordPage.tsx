import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { KeyRound } from "lucide-react";
import { toast } from "sonner";

import { useAuth } from "@/context/AuthContext";
import { extractApiError, extractFieldErrors } from "@/lib/api";
import { getPortalHomePath } from "@/types/auth";

export function ChangePasswordPage() {
  const { user, changePassword, logout } = useAuth();
  const navigate = useNavigate();

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    const nextErrors: Record<string, string> = {};
    if (
      newPassword.length < 8 ||
      !/[A-Za-z]/.test(newPassword) ||
      !/\d/.test(newPassword)
    ) {
      nextErrors.new_password = "At least 8 characters with a letter and a number.";
    }
    if (newPassword !== confirmPassword) {
      nextErrors.confirm_password = "Passwords do not match.";
    }
    if (Object.keys(nextErrors).length > 0) {
      setErrors(nextErrors);
      return;
    }

    setErrors({});
    setSubmitting(true);
    try {
      const updated = await changePassword({
        current_password: currentPassword,
        new_password: newPassword,
        confirm_password: confirmPassword,
      });
      toast.success("Password updated! Redirecting to your portal.");
      navigate(getPortalHomePath(updated.role), { replace: true });
    } catch (err) {
      setErrors(extractFieldErrors(err));
      const msg = extractApiError(err, "Could not change password.");
      setFormError(msg);
      toast.error(msg);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="kv-surface min-h-screen flex items-center justify-center px-5 py-10">
      <div className="kv-hairline-card w-full max-w-md p-6 sm:p-8 space-y-5 kv-fade-up">
        <div className="space-y-1.5">
          <p className="kv-mono text-[10px] text-[var(--kv-cobalt)]">
            {user?.must_change_password ? "Required Security Step" : "Account Security"}
          </p>
          <h1 className="kv-display kv-glitch text-4xl text-[var(--kv-ink)]">
            Change Password
          </h1>
          <p className="text-sm text-[var(--kv-muted-1)]">
            {user?.must_change_password
              ? "Please replace your temporary password before opening your portal."
              : "Choose a strong new password with at least one letter and one number."}
          </p>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
          {formError && (
            <div className="border border-red-300 bg-red-50 px-3.5 py-2.5 text-sm text-red-700">
              {formError}
            </div>
          )}

          <div className="space-y-1">
            <label className="kv-mono block text-[10px] text-[var(--kv-muted-2)]">
              Current / Temporary Password
            </label>
            <input
              type="password"
              required
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              className="w-full border border-[var(--kv-hairline)] px-3.5 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
          </div>

          <div className="space-y-1">
            <label className="kv-mono block text-[10px] text-[var(--kv-muted-2)]">
              New Password
            </label>
            <input
              type="password"
              required
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              className="w-full border border-[var(--kv-hairline)] px-3.5 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
            {errors.new_password && (
              <p className="text-xs text-red-600">{errors.new_password}</p>
            )}
          </div>

          <div className="space-y-1">
            <label className="kv-mono block text-[10px] text-[var(--kv-muted-2)]">
              Confirm New Password
            </label>
            <input
              type="password"
              required
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              className="w-full border border-[var(--kv-hairline)] px-3.5 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
            />
            {errors.confirm_password && (
              <p className="text-xs text-red-600">{errors.confirm_password}</p>
            )}
          </div>

          <button type="submit" disabled={submitting} className="kv-btn-primary w-full !py-3">
            <KeyRound className="h-4 w-4" />
            {submitting ? "Updating..." : "Update Password"}
          </button>
        </form>

        <div className="flex items-center justify-center gap-4">
          {user && !user.must_change_password && (
            <button
              type="button"
              onClick={() => navigate(getPortalHomePath(user.role))}
              className="kv-mono text-[10px] text-[var(--kv-cobalt)] hover:underline cursor-pointer"
            >
              Back to portal
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              logout();
              navigate("/login", { replace: true });
            }}
            className="kv-mono text-[10px] text-[var(--kv-muted-2)] hover:text-[var(--kv-cobalt)] cursor-pointer"
          >
            Sign out instead
          </button>
        </div>
      </div>
    </main>
  );
}
