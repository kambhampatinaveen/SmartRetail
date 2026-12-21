import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Eye, EyeOff, Loader2, ShieldAlert } from "lucide-react";
import { toast } from "sonner";

import { useAuth } from "@/context/AuthContext";
import { api, extractApiError, extractFieldErrors } from "@/lib/api";
import type { GoogleLinkInfoResponse, GoogleSessionResponse, User } from "@/types/auth";

type Mode = "loading" | "complete_profile" | "link_password" | "error";

export function GoogleAuthCompletePage() {
  const { applyTokenSession, refreshUser } = useAuth();
  const navigate = useNavigate();
  const handledRef = useRef(false);

  const [mode, setMode] = useState<Mode>("loading");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [nextPath, setNextPath] = useState("/shop");

  // Complete profile state (when Google didn't provide phone)
  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");
  const [profileErrors, setProfileErrors] = useState<Record<string, string>>({});
  const [savingProfile, setSavingProfile] = useState(false);

  // Link existing password account state
  const [linkTicket, setLinkTicket] = useState<string | null>(null);
  const [linkInfo, setLinkInfo] = useState<GoogleLinkInfoResponse | null>(null);
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [linking, setLinking] = useState(false);
  const [linkError, setLinkError] = useState<string | null>(null);

  useEffect(() => {
    if (handledRef.current) return;
    handledRef.current = true;

    const rawHash = window.location.hash.replace(/^#/, "");
    const params = new URLSearchParams(rawHash);
    const ticket = params.get("ticket");
    const lTicket = params.get("link_ticket");

    // Immediately clear opaque ticket from URL / history
    if (window.location.hash) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }

    if (ticket) {
      api
        .post<GoogleSessionResponse>("/api/auth/google/exchange", { ticket })
        .then(({ data }) => {
          const loggedIn = applyTokenSession(data);
          const target =
            data.next_path && data.next_path.startsWith("/") && !data.next_path.startsWith("//")
              ? data.next_path
              : "/shop";
          setNextPath(target);
          if (data.needs_profile_completion) {
            setFullName(loggedIn.name);
            setMode("complete_profile");
          } else {
            toast.success(`Welcome back, ${loggedIn.name}!`);
            navigate(target, { replace: true });
          }
        })
        .catch((err) => {
          setErrorMsg(extractApiError(err, "Google sign-in expired or failed. Please try again."));
          setMode("error");
        });
      return;
    }

    if (lTicket) {
      setLinkTicket(lTicket);
      api
        .get<GoogleLinkInfoResponse>("/api/auth/google/link-info", { params: { ticket: lTicket } })
        .then(({ data }) => {
          setLinkInfo(data);
          setMode("link_password");
        })
        .catch((err) => {
          setErrorMsg(extractApiError(err, "This link request expired. Please continue with Google again."));
          setMode("error");
        });
      return;
    }

    setErrorMsg("No sign-in session found. Please try again.");
    setMode("error");
  }, [applyTokenSession, navigate]);

  const handleLinkSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!linkTicket) return;
    setLinkError(null);
    setLinking(true);
    try {
      const { data } = await api.post<GoogleSessionResponse>("/api/auth/google/link", {
        ticket: linkTicket,
        password,
      });
      const loggedIn = applyTokenSession(data);
      const target =
        data.next_path && data.next_path.startsWith("/") && !data.next_path.startsWith("//")
          ? data.next_path
          : "/shop";
      setNextPath(target);
      toast.success("Google account linked!");
      if (data.needs_profile_completion) {
        setFullName(loggedIn.name);
        setMode("complete_profile");
      } else {
        navigate(target, { replace: true });
      }
    } catch (err) {
      setLinkError(extractApiError(err, "Incorrect password. Please try again."));
    } finally {
      setLinking(false);
    }
  };

  const handleProfileSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setProfileErrors({});
    const digits = phone.replace(/\D/g, "");
    if (digits.length < 10 || digits.length > 15) {
      setProfileErrors({ phone: "Enter a valid phone number (10 to 15 digits)." });
      return;
    }
    setSavingProfile(true);
    try {
      const { data } = await api.post<User>("/api/auth/google/complete-profile", {
        full_name: fullName.trim() || undefined,
        phone: phone.trim(),
      });
      await refreshUser();
      toast.success(`Welcome to Sai SmartRetail, ${data.name}!`);
      navigate(nextPath, { replace: true });
    } catch (err) {
      const fields = extractFieldErrors(err);
      if (Object.keys(fields).length > 0) setProfileErrors(fields);
      toast.error(extractApiError(err, "Could not save profile details."));
    } finally {
      setSavingProfile(false);
    }
  };

  return (
    <main className="kv-surface min-h-screen flex flex-col justify-center px-5 py-10">
      <div className="mx-auto w-full max-w-md space-y-6">
        <div className="text-center">
          <span className="kv-display text-2xl tracking-wide">
            SAI <span className="text-[var(--kv-cobalt)]">SMARTRETAIL</span>
          </span>
        </div>

        <div className="kv-hairline-card p-6 sm:p-8 space-y-5 kv-fade-up">
          {mode === "loading" && (
            <div className="py-8 text-center space-y-3">
              <Loader2 className="mx-auto h-7 w-7 animate-spin text-[var(--kv-cobalt)]" />
              <p className="text-sm text-[var(--kv-muted-1)]">Signing you in with Google...</p>
            </div>
          )}

          {mode === "error" && (
            <div className="space-y-4 text-center">
              <ShieldAlert className="mx-auto h-8 w-8 text-red-600" />
              <h1 className="kv-display text-3xl text-[var(--kv-ink)]">Sign-In Failed</h1>
              <p className="text-sm text-[var(--kv-muted-1)]">{errorMsg}</p>
              <Link to="/login" className="kv-btn-primary inline-flex !px-6 !py-2.5">
                Back to Login
              </Link>
            </div>
          )}

          {mode === "link_password" && (
            <div className="space-y-5">
              <div className="space-y-1.5">
                <p className="kv-mono text-[10px] text-[var(--kv-cobalt)]">
                  Link Existing Account
                </p>
                <h1 className="kv-display text-3xl text-[var(--kv-ink)]">
                  Confirm Your Password
                </h1>
                <p className="text-sm text-[var(--kv-muted-1)]">
                  An account already exists for{" "}
                  <strong className="text-[var(--kv-ink)]">{linkInfo?.email}</strong>. Enter your
                  existing password once to link Google sign-in.
                </p>
              </div>

              <form onSubmit={(e) => void handleLinkSubmit(e)} className="space-y-4">
                {linkError && (
                  <div
                    role="alert"
                    className="border border-red-300 bg-red-50 px-3.5 py-2.5 text-sm text-red-700"
                  >
                    {linkError}
                  </div>
                )}

                <div className="space-y-1">
                  <label
                    htmlFor="link-password"
                    className="kv-mono block text-[10px] text-[var(--kv-muted-2)]"
                  >
                    Existing Password
                  </label>
                  <div className="relative">
                    <input
                      id="link-password"
                      type={showPassword ? "text" : "password"}
                      autoComplete="current-password"
                      required
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Enter your password"
                      className="w-full border border-[var(--kv-hairline)] bg-white px-3.5 pr-10 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((s) => !s)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-[var(--kv-muted-2)] cursor-pointer"
                      aria-label={showPassword ? "Hide password" : "Show password"}
                    >
                      {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                    </button>
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={linking}
                  className="kv-btn-primary w-full !py-3"
                >
                  {linking ? "Linking..." : "Confirm & Link Google"}
                </button>
              </form>

              <p className="text-center text-xs text-[var(--kv-muted-2)]">
                <Link to="/login" className="hover:underline">
                  Cancel and return to Login
                </Link>
              </p>
            </div>
          )}

          {mode === "complete_profile" && (
            <div className="space-y-5">
              <div className="space-y-1.5">
                <p className="kv-mono text-[10px] text-[var(--kv-cobalt)]">
                  One Quick Step
                </p>
                <h1 className="kv-display text-3xl text-[var(--kv-ink)]">
                  Complete Your Profile
                </h1>
                <p className="text-sm text-[var(--kv-muted-1)]">
                  Google doesn&apos;t share your phone number. Add it so we can coordinate orders
                  and delivery updates.
                </p>
              </div>

              <form onSubmit={(e) => void handleProfileSubmit(e)} noValidate className="space-y-4">
                <div className="space-y-1">
                  <label className="kv-mono block text-[10px] text-[var(--kv-muted-2)]">
                    Full Name
                  </label>
                  <input
                    type="text"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Your full name"
                    className="w-full border border-[var(--kv-hairline)] bg-white px-3.5 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                  />
                  {profileErrors.full_name && (
                    <p className="text-xs text-red-600">{profileErrors.full_name}</p>
                  )}
                </div>

                <div className="space-y-1">
                  <label className="kv-mono block text-[10px] text-[var(--kv-muted-2)]">
                    Phone Number
                  </label>
                  <input
                    type="tel"
                    required
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    placeholder="9876543210"
                    className="w-full border border-[var(--kv-hairline)] bg-white px-3.5 py-2.5 text-sm focus:border-[var(--kv-cobalt)] focus:outline-none"
                  />
                  {profileErrors.phone && (
                    <p className="text-xs text-red-600">{profileErrors.phone}</p>
                  )}
                </div>

                <button
                  type="submit"
                  disabled={savingProfile}
                  className="kv-btn-primary w-full !py-3"
                >
                  {savingProfile ? "Saving..." : "Save & Start Shopping"}
                </button>
              </form>
              <p className="text-center text-xs text-[var(--kv-muted-2)]">
                You can add delivery addresses later in Account or Checkout.
              </p>
            </div>
          )}
        </div>
      </div>
    </main>
  );
}
