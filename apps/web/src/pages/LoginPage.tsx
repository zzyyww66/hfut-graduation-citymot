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
          <p className="auth-card__eyebrow">正在恢复会话</p>
          <h1 className="auth-card__title">检查访问权限</h1>
          <p className="auth-card__copy">
            正在重新连接基于角色的工作区...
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
        error instanceof Error ? error.message : "登录失败",
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card">
        <div className="auth-card__lead">
          <p className="auth-card__eyebrow">城市运营控制台</p>
          <h1 className="auth-card__title">登录</h1>
          <p className="auth-card__copy">
            使用后端预置的账户登录，解锁您角色对应的功能模块。
          </p>
        </div>

        <form className="auth-form" onSubmit={handleSubmit}>
          <label className="auth-field">
            <span>邮箱</span>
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
            <span>密码</span>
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
              {isSubmitting ? "登录中..." : "登录"}
            </button>
          </div>
        </form>
      </section>
    </main>
  );
}
