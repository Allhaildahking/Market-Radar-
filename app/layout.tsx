import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Market Radar | Global Markets, News & Data",
  description: "Global market news, economic releases, market prices and digital asset intelligence in one place.",
  applicationName: "Market Radar",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
