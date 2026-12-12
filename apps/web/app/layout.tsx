import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Flagship Financial Engineering System",
  description: "Learn financial engineering, test mathematical models and reproduce quantitative research in one workstation.",
  icons: {
    icon: "/favicon.svg",
    shortcut: "/favicon.svg",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <body className="antialiased">{children}</body>
    </html>
  );
}
