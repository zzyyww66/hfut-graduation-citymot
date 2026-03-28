import {
  createContext,
  useContext,
  useEffect,
  useState,
  type PropsWithChildren,
} from "react";

import { ApiError } from "../lib/api";

import { clearStoredSession, persistSession, readStoredSession } from "./storage";
import { getCurrentSession, loginSession } from "./sessionApi";
import type { LoginCredentials, SessionPayload } from "./types";

type AuthState =
  | { status: "loading"; session: SessionPayload }
  | { status: "authenticated"; session: SessionPayload }
  | { status: "unauthenticated"; session: null };

type AuthContextValue = {
  status: AuthState["status"];
  session: SessionPayload | null;
  login: (credentials: LoginCredentials) => Promise<SessionPayload>;
  logout: () => void;
};

const AuthContext = createContext<AuthContextValue | null>(null);

function shouldClearSessionOnRestoreError(error: unknown): boolean {
  if (error instanceof ApiError) {
    return error.status === 401 || error.status === 403;
  }

  return error instanceof Error && error.message === "Invalid session payload.";
}

function getInitialAuthState(
  initialSession?: SessionPayload | null,
): AuthState {
  const storedSession =
    initialSession !== undefined ? initialSession : readStoredSession();

  if (storedSession === null) {
    return {
      status: "unauthenticated",
      session: null,
    };
  }

  return {
    status: "loading",
    session: storedSession,
  };
}

export function AuthProvider({
  children,
  initialSession,
}: PropsWithChildren<{ initialSession?: SessionPayload | null }>) {
  const [state, setState] = useState<AuthState>(() =>
    getInitialAuthState(initialSession),
  );

  useEffect(() => {
    if (state.status !== "loading") {
      return;
    }

    let isCurrent = true;

    getCurrentSession(state.session.access_token)
      .then((session) => {
        if (!isCurrent) {
          return;
        }

        persistSession(session);
        setState({
          status: "authenticated",
          session,
        });
      })
      .catch((error: unknown) => {
        if (!isCurrent) {
          return;
        }

        if (shouldClearSessionOnRestoreError(error)) {
          clearStoredSession();
          setState({
            status: "unauthenticated",
            session: null,
          });
          return;
        }

        setState({
          status: "authenticated",
          session: state.session,
        });
      });

    return () => {
      isCurrent = false;
    };
  }, [state.status, state.session]);

  async function login(credentials: LoginCredentials): Promise<SessionPayload> {
    const session = await loginSession(credentials);

    persistSession(session);
    setState({
      status: "authenticated",
      session,
    });

    return session;
  }

  function logout() {
    clearStoredSession();
    setState({
      status: "unauthenticated",
      session: null,
    });
  }

  return (
    <AuthContext.Provider
      value={{
        status: state.status,
        session: state.session,
        login,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);

  if (value === null) {
    throw new Error("useAuth must be used inside AuthProvider.");
  }

  return value;
}
