import "@fontsource-variable/gabarito";
import "@fontsource-variable/instrument-sans";
import "@fontsource-variable/noto-nastaliq-urdu";
import "./globals.css";
import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: { default: "CCP meetings", template: "%s | CCP meetings" },
  description: "Meetings with an AI teammate that listens, talks, draws and keeps the notes.",
  robots: { index: false },
};
export const viewport: Viewport = { themeColor: "#474150" };

export default function Root({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
