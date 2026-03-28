import { AuthProvider } from "./auth/AuthProvider";
import type { SessionPayload } from "./auth/types";
import { AppRoutes } from "./routes";

type AppProps = {
  initialSession?: SessionPayload | null;
};

export default function App({ initialSession }: AppProps) {
  return (
    <AuthProvider initialSession={initialSession}>
      <AppRoutes />
    </AuthProvider>
  );
}
