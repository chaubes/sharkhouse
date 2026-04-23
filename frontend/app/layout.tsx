import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "sharkhouse — pitch your startup to five AI investor sharks",
  description:
    "Submit a pitch and watch five distinct AI investor personas debate it peer-to-peer. Each shark has a sharp opinion; the Chair synthesises the verdict.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen flex flex-col">
        <header className="border-b border-slate-800/60 px-6 py-4 flex items-center justify-between">
          <Link href="/" className="font-mono text-sm tracking-tight text-slate-200 hover:text-white">
            <span className="text-amber-400">sharkhouse</span>
            <span className="text-slate-500"> · pitch the sharks</span>
          </Link>
          <nav className="text-xs text-slate-500 flex gap-4">
            <Link href="/pitch" className="hover:text-slate-200">submit a pitch</Link>
            <a
              href="https://github.com"
              target="_blank"
              rel="noreferrer"
              className="hover:text-slate-200"
            >
              source
            </a>
          </nav>
        </header>
        <main className="flex-1">{children}</main>
        <footer className="border-t border-slate-800/60 px-6 py-3 text-xs text-slate-600 flex justify-between">
          <span>
            AI Simulation — these investors are fictional composites. Not investment advice.
          </span>
          <span>v0.6.0</span>
        </footer>
      </body>
    </html>
  );
}
