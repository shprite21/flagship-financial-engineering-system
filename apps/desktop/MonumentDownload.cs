using System;
using System.Text.RegularExpressions;

// Called only for an authenticated local service origin.
public static class MonumentDownload
{
    private const string Root = "/integrations/engine/api/research/monument/";

    public static bool Matches(Uri url, string mime, string name)
    {
        if (url.Query.Length != 0 || url.Fragment.Length != 0 || mime != "application/json"
            || !url.AbsolutePath.StartsWith(Root, StringComparison.Ordinal)) return false;
        string route = url.AbsolutePath.Substring(Root.Length);
        if (Regex.IsMatch(route, @"\Acoverage/as-of/[0-9T:.-]+Z\z"))
            return Regex.IsMatch(name, @"\Amonument-reports-[0-9a-f]{64}\.json\z");
        string[] parts = route.Split('/');
        if (parts.Length != 3) return false;
        if (parts[0] == "monitor")
            return parts[1] == "export" && Regex.IsMatch(parts[2], @"\A[0-9a-f]{64}\z")
                && name == "monument-capture-" + parts[2] + ".json";
        if (parts[2] != "export" || !Regex.IsMatch(parts[1], @"\A[0-9a-f]{64}\z")) return false;
        string prefix;
        switch (parts[0])
        {
            case "snapshots": prefix = ""; break;
            case "tapes": prefix = "tape-"; break;
            case "surfaces": prefix = "surface-"; break;
            case "forecasts": prefix = "forecast-"; break;
            case "attributions": prefix = "attribution-"; break;
            case "breadth": prefix = "breadth-"; break;
            case "correlation": prefix = "correlation-"; break;
            case "decisions": prefix = "decision-"; break;
            case "momentum": prefix = "momentum-"; break;
            case "direction": prefix = "direction-"; break;
            case "variance": prefix = "variance-"; break;
            default: return false;
        }
        return name == "monument-" + prefix + parts[1] + ".json";
    }
}
