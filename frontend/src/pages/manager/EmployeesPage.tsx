import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Copy,
  Eye,
  EyeOff,
  KeyRound,
  Mail,
  Power,
  RefreshCw,
  Search,
  UserPlus,
} from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { extractApiError, extractFieldErrors } from "@/lib/api";
import {
  createEmployee,
  fetchEmployees,
  resendEmployeeInvite,
  resetEmployeePassword,
  setEmployeeStatus,
} from "@/lib/managerApi";
import type { User } from "@/types/auth";

function generateTempPassword(): string {
  const letters = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz";
  const digits = "23456789";
  let out = "Sr";
  for (let i = 0; i < 6; i++) {
    out += letters[Math.floor(Math.random() * letters.length)];
  }
  for (let i = 0; i < 4; i++) {
    out += digits[Math.floor(Math.random() * digits.length)];
  }
  return out;
}

export function EmployeesPage() {
  const [employees, setEmployees] = useState<User[]>([]);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);

  const [addOpen, setAddOpen] = useState(false);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [tempPassword, setTempPassword] = useState("");
  const [showPw, setShowPw] = useState(true);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);

  // One-time credential handover dialog
  const [handover, setHandover] = useState<{
    name: string;
    email: string;
    password: string;
    title: string;
    emailStatus?: string | null;
    emailMessage?: string | null;
  } | null>(null);

  // Reset password dialog
  const [resetTarget, setResetTarget] = useState<User | null>(null);
  const [resetPassword, setResetPassword] = useState("");

  const loadEmployees = useCallback(async () => {
    setLoading(true);
    try {
      setEmployees(await fetchEmployees({ search: search.trim() || undefined }));
    } catch (err) {
      toast.error(extractApiError(err, "Failed to load employees."));
    } finally {
      setLoading(false);
    }
  }, [search]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void loadEmployees();
    }, 200);
    return () => window.clearTimeout(timer);
  }, [loadEmployees]);

  const openCreate = () => {
    setFullName("");
    setEmail("");
    setPhone("");
    setTempPassword(generateTempPassword());
    setShowPw(true);
    setErrors({});
    setAddOpen(true);
  };

  const handleCopy = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast.success(`${label} copied.`);
    } catch {
      toast.error("Could not copy to clipboard.");
    }
  };

  const handleCreate = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setErrors({});
    setSaving(true);
    try {
      const created = await createEmployee({
        full_name: fullName.trim(),
        email: email.trim(),
        phone: phone.trim(),
        password: tempPassword,
      });
      if (created.invite_email_status === "queued") {
        toast.success(`Employee created. Invite email queued for ${created.email}.`);
      } else {
        toast.warning(
          created.invite_email_message ||
            "Employee created, but the invite email could not be sent. Share credentials manually."
        );
      }
      setAddOpen(false);
      setHandover({
        title: "Employee Credentials (Shown Once)",
        name: created.name,
        email: created.email,
        password: tempPassword,
        emailStatus: created.invite_email_status,
        emailMessage: created.invite_email_message,
      });
      await loadEmployees();
    } catch (err) {
      setErrors(extractFieldErrors(err));
      toast.error(extractApiError(err, "Could not create employee."));
    } finally {
      setSaving(false);
    }
  };

  const handleToggleStatus = async (emp: User) => {
    try {
      await setEmployeeStatus(emp.id, !emp.is_active);
      toast.success(`${emp.name} ${!emp.is_active ? "activated" : "deactivated"}.`);
      await loadEmployees();
    } catch (err) {
      toast.error(extractApiError(err, "Failed to update employee status."));
    }
  };

  const handleResetPassword = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!resetTarget) return;
    setSaving(true);
    try {
      await resetEmployeePassword(resetTarget.id, resetPassword);
      toast.success("Temporary password reset.");
      setHandover({
        title: "New Temporary Password (Shown Once)",
        name: resetTarget.name,
        email: resetTarget.email,
        password: resetPassword,
      });
      setResetTarget(null);
      await loadEmployees();
    } catch (err) {
      toast.error(extractApiError(err, "Could not reset password."));
    } finally {
      setSaving(false);
    }
  };

  const handleResendInvite = async (emp: User) => {
    if (
      !window.confirm(
        `Resend invite to ${emp.email}? This creates a NEW temporary password and forces ${emp.name} to change it on next login.`
      )
    ) {
      return;
    }
    setSaving(true);
    try {
      const res = await resendEmployeeInvite(emp.id);
      if (res.invite_email_status === "queued") {
        toast.success(`New invite email queued for ${res.email}.`);
      } else {
        toast.warning(
          res.invite_email_message ||
            "Temporary password regenerated, but invite email could not be sent."
        );
      }
      setHandover({
        title: "Resent Invite Credentials (Shown Once)",
        name: res.name,
        email: res.email,
        password: res.temporary_password,
        emailStatus: res.invite_email_status,
        emailMessage: res.invite_email_message,
      });
      await loadEmployees();
    } catch (err) {
      toast.error(extractApiError(err, "Could not resend invite."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Employees</h1>
          <p className="text-sm text-muted-foreground">
            Manage cashiers and staff assigned to your shop. New employees must change
            their temporary password on first login.
          </p>
        </div>
        <Button onClick={openCreate}>
          <UserPlus className="h-4 w-4" />
          Add Employee
        </Button>
      </div>

      <Card>
        <CardContent className="p-4">
          <div className="relative max-w-md">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <Input
              placeholder="Search employees by name or email..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-9"
            />
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="p-0">
          {loading ? (
            <p className="p-8 text-center text-sm text-muted-foreground">
              Loading employees...
            </p>
          ) : employees.length === 0 ? (
            <p className="p-8 text-center text-sm text-muted-foreground">
              No employees in your shop yet. Click &ldquo;Add Employee&rdquo; to create one.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b bg-muted/40 text-left text-xs font-medium uppercase tracking-wide text-muted-foreground">
                    <th className="px-4 py-3">Name</th>
                    <th className="px-4 py-3">Email</th>
                    <th className="px-4 py-3">Phone</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {employees.map((emp) => (
                    <tr key={emp.id} className={!emp.is_active ? "opacity-60" : ""}>
                      <td className="px-4 py-3 font-medium">
                        {emp.name}
                        {emp.must_change_password && (
                          <span className="ml-2 text-xs text-amber-600">(temp pw)</span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-muted-foreground">{emp.email}</td>
                      <td className="px-4 py-3 text-muted-foreground">
                        {emp.phone ?? "—"}
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant={emp.is_active ? "success" : "secondary"}>
                          {emp.is_active ? "Active" : "Inactive"}
                        </Badge>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={saving || !emp.is_active}
                            onClick={() => void handleResendInvite(emp)}
                          >
                            <Mail className="h-3.5 w-3.5" />
                            Resend invite
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => {
                              setResetTarget(emp);
                              setResetPassword(generateTempPassword());
                            }}
                          >
                            <KeyRound className="h-3.5 w-3.5" />
                            Reset PW
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => void handleToggleStatus(emp)}
                          >
                            <Power
                              className={`h-4 w-4 ${
                                emp.is_active ? "text-amber-600" : "text-emerald-600"
                              }`}
                            />
                            {emp.is_active ? "Deactivate" : "Activate"}
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Add Employee Dialog */}
      <Dialog open={addOpen} onOpenChange={setAddOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Add Employee</DialogTitle>
            <DialogDescription>
              Create an employee account for your shop. They will be forced to change
              this temporary password on first sign-in.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleCreate(e)} className="space-y-4">
            <div className="space-y-1">
              <Label htmlFor="emp-full-name">Full Name</Label>
              <Input
                id="emp-full-name"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                required
              />
              {errors.full_name && <p className="text-xs text-destructive">{errors.full_name}</p>}
            </div>

            <div className="space-y-1">
              <Label htmlFor="emp-email">Email</Label>
              <Input
                id="emp-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
              {errors.email && <p className="text-xs text-destructive">{errors.email}</p>}
            </div>

            <div className="space-y-1">
              <Label htmlFor="emp-phone">Phone</Label>
              <Input
                id="emp-phone"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="9876543210"
                required
              />
              {errors.phone && <p className="text-xs text-destructive">{errors.phone}</p>}
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <Label htmlFor="emp-temp-pw">Temporary Password</Label>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setTempPassword(generateTempPassword())}
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Generate
                </Button>
              </div>
              <div className="flex gap-1.5">
                <Input
                  id="emp-temp-pw"
                  type={showPw ? "text" : "password"}
                  value={tempPassword}
                  onChange={(e) => setTempPassword(e.target.value)}
                  className="font-mono"
                  required
                />
                <Button
                  type="button"
                  variant="outline"
                  size="icon"
                  onClick={() => setShowPw((s) => !s)}
                >
                  {showPw ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="icon"
                  onClick={() => void handleCopy(tempPassword, "Password")}
                >
                  <Copy className="h-4 w-4" />
                </Button>
              </div>
              {errors.password && <p className="text-xs text-destructive">{errors.password}</p>}
            </div>

            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setAddOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={saving}>
                {saving ? "Creating..." : "Create Employee"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Reset Password Dialog */}
      <Dialog open={Boolean(resetTarget)} onOpenChange={(o) => !o && setResetTarget(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Reset Password</DialogTitle>
            <DialogDescription>
              Issue a new temporary password for {resetTarget?.name}.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleResetPassword(e)} className="space-y-4">
            <div className="flex gap-2">
              <Input
                value={resetPassword}
                onChange={(e) => setResetPassword(e.target.value)}
                className="font-mono"
                required
              />
              <Button
                type="button"
                variant="outline"
                onClick={() => setResetPassword(generateTempPassword())}
              >
                Generate
              </Button>
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setResetTarget(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={saving}>
                {saving ? "Resetting..." : "Set Temporary Password"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* One-time credentials handover modal */}
      <Dialog open={Boolean(handover)} onOpenChange={(o) => !o && setHandover(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{handover?.title}</DialogTitle>
            <DialogDescription>
              Share these login details with {handover?.name}. The temporary password will
              not be shown again.
            </DialogDescription>
          </DialogHeader>
          {handover && (
            <div className="space-y-3">
              {handover.emailMessage && (
                <div
                  className={`rounded-lg border px-3 py-2 text-xs ${
                    handover.emailStatus === "queued"
                      ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                      : "border-amber-300 bg-amber-50 text-amber-900"
                  }`}
                >
                  {handover.emailMessage}
                </div>
              )}
              <div className="rounded-lg border bg-muted p-4 space-y-2 text-sm font-mono">
                <p>Email: {handover.email}</p>
                <p>Temp Password: {handover.password}</p>
              </div>
            </div>
          )}
          <DialogFooter>
            {handover && (
              <Button
                variant="outline"
                onClick={() =>
                  void handleCopy(
                    `Email: ${handover.email}\nPassword: ${handover.password}`,
                    "Credentials"
                  )
                }
              >
                <Copy className="h-4 w-4" />
                Copy Credentials
              </Button>
            )}
            <Button onClick={() => setHandover(null)}>Done</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
