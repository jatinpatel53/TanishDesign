import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Tanish Solar Design Cloud",
  description: "Solar design, engineering checks, BOM and proposals",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-white text-slate-900 antialiased">{children}</body>
    </html>
  );
}
