import { Link, useLocation, useNavigate } from "react-router-dom";
import { LogOut, ShieldAlert } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useAuth } from "@/context/AuthContext";
import { formatRoleLabel, getPortalHomePath } from "@/types/auth";

export function UnauthorizedPage() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const attemptedPath = (location.state as { attemptedPath?: string } | null)
    ?.attemptedPath;

  const handleLogout = () => {
    logout();
    navigate("/login", { replace: true });
  };

  return (
    <main className="min-h-screen flex items-center justify-center bg-background p-6">
      <Card className="w-full max-w-md text-center">
        <CardHeader className="items-center space-y-2">
          <div className="flex h-12 w-12 items-center justify-center rounded-full bg-destructive/10 text-destructive">
            <ShieldAlert className="h-6 w-6" />
          </div>
          <CardTitle className="text-2xl">Unauthorized</CardTitle>
          <CardDescription>
            You do not have permission to view this portal.
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-3 text-sm text-muted-foreground">
          {attemptedPath && (
            <p>
              Blocked route:{" "}
              <span className="font-mono text-foreground">{attemptedPath}</span>
            </p>
          )}
          {user && (
            <div className="flex items-center justify-center gap-2">
              <span>Signed in as</span>
              <span className="font-medium text-foreground">{user.name}</span>
              <Badge variant="secondary">{formatRoleLabel(user.role)}</Badge>
            </div>
          )}
        </CardContent>

        <CardFooter className="flex flex-col gap-2 sm:flex-row sm:justify-center">
          {user ? (
            <Button asChild className="w-full sm:w-auto">
              <Link to={getPortalHomePath(user.role)}>Go to my portal</Link>
            </Button>
          ) : (
            <Button asChild className="w-full sm:w-auto">
              <Link to="/login">Sign in</Link>
            </Button>
          )}
          {user && (
            <Button
              variant="outline"
              onClick={handleLogout}
              className="w-full sm:w-auto"
            >
              <LogOut className="h-4 w-4" />
              Log out
            </Button>
          )}
        </CardFooter>
      </Card>
    </main>
  );
}
