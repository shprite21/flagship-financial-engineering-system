import Monument from "@/components/monument/chain";
import "./monument.css";

export const metadata = {
  title: "Monument — Powered by FES",
  description: "Inspect and replay a synthetic NIFTY 50 option chain offline.",
};

export default function MonumentPage() {
  return <Monument />;
}
