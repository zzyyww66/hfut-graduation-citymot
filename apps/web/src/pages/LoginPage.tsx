import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthProvider";
import { getDefaultShellPath } from "../layout/AppShell";

type LoginLocationState = {
  from?: {
    pathname?: string;
  };
};

export function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { status, session, login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  if (status === "loading") {
    return (
      <main className="auth-page auth-page--loading">
        <section className="auth-card auth-card--compact">
          <p className="auth-card__eyebrow">Restoring session</p>
          <h1 className="auth-card__title">Checking shell access</h1>
          <p className="auth-card__copy">
            Reconnecting to the role-aware workspace without changing the Phase 1
            shell.
          </p>
        </section>
      </main>
    );
  }

  if (status === "authenticated" && session !== null) {
    return <Navigate replace to={getDefaultShellPath(session.sections)} />;
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setErrorMessage(null);
    setIsSubmitting(true);

    try {
      const nextSession = await login({ email, password });
      const state = location.state as LoginLocationState | null;
      const requestedPath = state?.from?.pathname;
      const fallbackPath = getDefaultShellPath(nextSession.sections);
      const targetPath =
        typeof requestedPath === "string" && requestedPath !== "/login"
          ? requestedPath
          : fallbackPath;

      navigate(targetPath, { replace: true });
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : "Unable to sign in.",
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card">
        <div className="auth-card__lead">
          <p className="auth-card__eyebrow">City operations console</p>
          <h1 className="auth-card__title">Sign in</h1>
          <p className="auth-card__copy">
            Use the Phase 2 account seeded into the backend to unlock the shell
            sections your role allows.
          </p>
        </div>

        <form className="auth-form" onSubmit={handleSubmit}>
          <label className="auth-field">
            <span>Email</span>
            <input
              autoComplete="email"
              className="auth-input"
              name="email"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </label>

          <label className="auth-field">
            <span>Password</span>
            <input
              autoComplete="current-password"
              className="auth-input"
              name="password"
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
            />
          </label>

          {errorMessage !== null ? (
            <p className="auth-alert" role="alert">
              {errorMessage}
            </p>
          ) : null}

          <div className="auth-form__actions">
            <button className="auth-submit" disabled={isSubmitting} type="submit">
              {isSubmitting ? "Signing in..." : "Sign in"}
            </button>
          </div>
        </form>
      </section>
    </main>
  );
}
