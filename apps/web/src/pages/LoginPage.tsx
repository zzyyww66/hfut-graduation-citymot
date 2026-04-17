import { useId, useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";

import { useAuth } from "../auth/AuthProvider";
import { getDefaultShellPath } from "../layout/AppShell";
import {
  Alert,
  Button,
  Card,
  CardBody,
  Field,
  Skeleton,
  TextInput,
} from "../ui";

import styles from "./LoginPage.module.css";

type LoginLocationState = {
  from?: {
    pathname?: string;
  };
};

function BrandMark() {
  return (
    <div className={styles.logo} aria-hidden>
      MOT
    </div>
  );
}

function Watermark() {
  return <span className={styles.watermark}>城市 MOT</span>;
}

export function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { status, session, login } = useAuth();
  const emailId = useId();
  const passwordId = useId();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  if (status === "loading") {
    return (
      <main className={styles.page}>
        <Watermark />
        <Card className={styles.card}>
          <CardBody>
            <div className={styles.head}>
              <BrandMark />
              <Skeleton width={96} height={20} />
              <Skeleton width={220} height={13} />
            </div>
            <div className={styles.loading}>
              <Skeleton height={36} />
              <Skeleton height={36} />
              <Skeleton height={36} />
            </div>
          </CardBody>
        </Card>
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
      setErrorMessage(error instanceof Error ? error.message : "登录失败");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className={styles.page}>
      <Watermark />
      <Card className={styles.card}>
        <CardBody>
          <div className={styles.head}>
            <BrandMark />
            <h1 className={styles.title}>登录</h1>
            <p className={styles.hint}>使用系统分配的账户登录</p>
          </div>

          <form className={styles.form} onSubmit={handleSubmit} noValidate>
            <Field label="邮箱" htmlFor={emailId}>
              <TextInput
                id={emailId}
                name="email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
                disabled={isSubmitting}
              />
            </Field>

            <Field label="密码" htmlFor={passwordId}>
              <TextInput
                id={passwordId}
                name="password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                required
                disabled={isSubmitting}
              />
            </Field>

            {errorMessage !== null ? (
              <Alert tone="danger">{errorMessage}</Alert>
            ) : null}

            <Button
              type="submit"
              variant="primary"
              size="md"
              loading={isSubmitting}
              className={styles.submit}
            >
              登录
            </Button>
          </form>

          <div className={styles.footer}>v1.0 · 2026</div>
        </CardBody>
      </Card>
    </main>
  );
}
