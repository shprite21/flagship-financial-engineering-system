"""Classify the evidence available for the specific research inputs of a run."""
from evidence.storage import digest


def assess(history):
    source = history.get("source", {})
    checked = []
    if history.get("synthetic") or source.get("synthetic"):
        grade = "Synthetic"
        checked.append(("Data origin","Generated scenario"))
    elif source.get("kind") == "Dated payroll and Dow energy archive":
        grade = "Partially verified"
        checked.extend((row["check"],row["finding"]) for row in source["integrity_checks"])
    elif source.get("kind") == "Normalized supplied market observations":
        membership = history.get("results",{}).get("Universe membership",{}).get("observations",[])
        coverage_gap = not membership or any(r["state"] == "unknown" for r in membership)
        grade = "Insufficient historical coverage" if coverage_gap else "Partially verified"
        checked.extend([
            ("Price availability", "Selected as of each decision" if source["decision_time_eligible"]
             else ", ".join(source["decision_time_limits"])),
            ("Membership", "Missing membership evidence for some or all decisions" if coverage_gap else "Source-declared dated states"),
            ("Exit valuation", f"{sum(bool(r.get('unvalued_exit')) for r in membership)} instrument-session rows with unknown proceeds"),
            ("Share units", "Eligible under source terms" if source["share_execution_eligible"] else ", ".join(source["share_execution_limits"]))])
    elif source.get("metadata",{}).get("survivorship_bias"):
        grade = "Insufficient historical coverage"
        checked.append(("Selection", "Fixed selection of names. Historical membership and exit coverage are unverified."))
    else:
        grade = "Unverified"
        checked.append(("Source coverage","No independently dated universe and price-availability evidence"))
    return dict(classification=grade, observations_sha256=history.get("observations_sha256"),
                source_sha256=digest(source), checks=[dict(check=k,finding=v) for k,v in checked],
                review="Benchmark choice, omitted trials, data snooping and publication bias require a research record and independent review.")
