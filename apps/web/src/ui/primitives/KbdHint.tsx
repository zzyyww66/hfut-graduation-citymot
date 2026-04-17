import type { ReactNode } from "react";

export function KbdHint({ children }: { children: ReactNode }) {
  return <kbd className="ds-kbd">{children}</kbd>;
}
