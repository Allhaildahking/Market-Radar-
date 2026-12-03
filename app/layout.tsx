import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Market Radar — Real-time Financial Intelligence",
  description: "A high-density financial news terminal for market-moving events, macro releases and crypto liquidations.",
  applicationName: "Market Radar",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
