import type { ReactNode } from "react";

export default function AccessLayout({ children }: { children: ReactNode }) {
  return <main className="access">{children}</main>;
}
