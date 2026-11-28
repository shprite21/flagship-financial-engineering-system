"""Render public study ledgers and validate coupon curves against a frozen Treasury table."""
from __future__ import annotations

import argparse
import csv
from datetime import date
from hashlib import sha256
from importlib.metadata import version
import json
from math import exp, log, pi, sqrt
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, ScalarFormatter
import numpy as np
from scipy.integrate import quad

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parents[1] / "apps/engine"
sys.path.insert(0, str(ENGINE))
from qresearch.option_methods import MethodsConfig, european_pde, lattice
from qresearch.term_structure import CurveConfig, curve_study, discount_curve

SOURCE = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
          "?data=daily_treasury_yield_curve&field_tdr_date_value_month=202512")
SOURCE_SHA256 = "09f0a14a15295b1ff4f6e8cb17cefd4dc19d4113ffb68fb7de6eb9dae6871534"
TENORS = {0.5: "BC_6MONTH", 1: "BC_1YEAR", 2: "BC_2YEAR", 3: "BC_3YEAR",
          5: "BC_5YEAR", 7: "BC_7YEAR", 10: "BC_10YEAR"}
PORTFOLIOS = {
    "equal": ("Equal weight", "#555a62"), "static_mv": ("Static mean–variance", "#867040"),
    "rolling_mv": ("Rolling mean–variance", "#ba3d71"), "risk_parity": ("Risk parity", "#198278"),
    "static_cvar": ("Static minimum CVaR", "#8f58a5"),
    "pooled_budget": ("Pooled ES budget", "#ce6419"), "regime_budget": ("Regime ES budget", "#1457a4"),
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def treasury_study(path):
    if digest(path) != SOURCE_SHA256:
        raise ValueError("Treasury XML differs from the identified source capture")
    feed = ET.parse(path).getroot()
    observations = {}
    for entry in feed.findall(".//{*}properties"):
        row = {child.tag.rsplit("}", 1)[-1]: child.text for child in entry}
        day = date.fromisoformat(row["NEW_DATE"][:10])
        if (day.year, day.month) != (2025, 12) or day in observations:
            raise ValueError("Invalid Treasury observation date")
        quotes = np.array([float(row[key])/100 for key in TENORS.values()])
        if not np.isfinite(quotes).all():
            raise ValueError("Missing Treasury tenor")
        observations[day] = quotes
    if len(observations) != 22 or max(observations) != date(2025,12,31):
        raise ValueError("Expected 22 December 2025 curve observations")

    observed_t = np.array(list(TENORS), dtype=float)
    times = np.arange(.5, 10.5, .5)
    heldout, daily = [], []
    for day, quotes in sorted(observations.items()):
        constructed = np.interp(times, observed_t, quotes)
        dfs = discount_curve(constructed, 2)
        # A simultaneous cash-flow matrix provides an independent inverse of the
        # recursive par bootstrap. Each row is one hypothetical bond of face 1.
        cashflows = np.eye(len(times)) + np.tril(np.broadcast_to(constructed[:, None]/2, (len(times),len(times))))
        reference = np.linalg.solve(cashflows,np.ones(len(times)))
        if not np.allclose(dfs,reference,rtol=0,atol=2e-13):
            raise ValueError("Discount recursion disagrees with independent cash-flow system")
        # Out-of-tenor error evaluates genuinely unseen par rates on the same date.
        for i in range(1,len(observed_t)-1):
            prediction = np.interp(observed_t[i], np.delete(observed_t,i), np.delete(quotes,i))
            heldout.append(float((prediction-quotes[i])*10000))
        daily.append(dict(date=day.isoformat(), max_face_1_repricing_error=float(np.max(abs(cashflows@dfs-1))),
                          max_discount_difference=float(np.max(abs(dfs-reference)))))

    report = curve_study(CurveConfig(par_yields=constructed.tolist(), frequency=2, face=100.,
                                     bond_coupon=.05, shock_bp=100., quote_source="December 31, 2025 Treasury CMT reconstruction"))
    curve = report["results"]["Curve"]
    flows = np.full(len(times), 2.5)
    flows[-1] += 100.
    def bumped(shift):
        return float((flows * reference) @ np.exp(-shift * times))
    h = 1e-5
    plus, minus, clean = bumped(h), bumped(-h), bumped(0)
    duration = (minus-plus)/(2*h*clean)
    convexity = (plus+minus-2*clean)/(h*h*clean)
    checks = dict(price_difference=clean-curve["metrics"]["price"],
                  duration_fd_difference=duration-curve["metrics"]["parallel_zero_duration"],
                  convexity_fd_difference=convexity-curve["metrics"]["parallel_zero_convexity"],
                  stressed_price_difference=bumped(.01)-curve["metrics"]["stressed_price"])
    if any(abs(checks[key]) > tol for key,tol in
           [("price_difference",1e-11),("duration_fd_difference",1e-6),
            ("convexity_fd_difference",2e-5),("stressed_price_difference",1e-11)]):
        raise ValueError("Independent bond sensitivity check failed")
    return dict(source_url=SOURCE, source_sha256=SOURCE_SHA256, source_feed_updated=feed.find("{*}updated").text,
                month_observations=len(observations), as_of=max(observations).isoformat(),
                observed_years=observed_t.tolist(), observed_par_percent=(quotes*100).tolist(),
                heldout_quotes=len(heldout), heldout_interpolation_rmse_bp=float(np.sqrt(np.mean(np.square(heldout)))),
                heldout_interpolation_max_abs_bp=float(np.max(np.abs(heldout))), daily_validation=daily,
                metrics=curve["metrics"], calibrations=curve["calibrations"], nodes=curve["nodes"],
                independent_checks=checks)


def option_study(saved):
    c = MethodsConfig(option_type="put",rate=.05)
    saved_price = saved["metrics"]["price"]
    # Direct, discounted expectation under a normal shock independent of the BSM
    # CDF formula. The upper integral limit is the put's exercise boundary.
    drift = (c.rate-c.volatility**2/2)*c.maturity_years
    scale = c.volatility*sqrt(c.maturity_years)
    limit = (log(c.strike/c.spot)-drift)/scale
    def integrand(z):
        return exp(-c.rate*c.maturity_years-z*z/2)*(c.strike-c.spot*exp(drift+scale*z))/sqrt(2*pi)
    price, quadrature_error = quad(integrand,-np.inf,limit,epsabs=1e-12,epsrel=1e-12)
    if abs(price-saved_price) > 1e-10:
        raise ValueError("Independent Gaussian payoff integral differs from stored BSM price")
    nodes = []
    saved_refinements = {r["steps"]:r for r in saved["refinements"]}
    for steps in [16,32,64,128,256,512]:
        euro,american = lattice(c,steps)
        tri,american_tri = lattice(c,steps,True)
        pde = european_pde(c,steps)
        row = dict(steps=steps,binomial=euro,trinomial=tri,implicit_pde=pde,american=american,
                   american_trinomial=american_tri)
        if steps in saved_refinements and any(abs(value-saved_refinements[steps][key]) > 1e-10 for key,value in row.items()):
            raise ValueError("Stored options refinements changed")
        nodes.append(row)
    return dict(config=c.model_dump(), bsm=saved_price, discounted_payoff_integral=price,
                quadrature_error_estimate=quadrature_error, refinements=nodes, simulation=saved["metrics"])


def load_ledgers(folder, summary):
    ledgers = {}
    for name in ("wealth","forecasts"):
        path = folder / (name+".csv")
        if digest(path) != summary["artifact_sha256"][path.name]:
            raise ValueError(f"{path.name} differs from the study manifest")
        with path.open(encoding="utf-8",newline="") as stream:
            ledgers[name] = list(csv.DictReader(stream))
    wealth, risk = ledgers["wealth"], ledgers["forecasts"]
    if (len(risk) != summary["sessions"] or len(wealth) != len(risk)+1
            or any(r["date"] != w["date"] or r["information_through"] != previous["date"]
                   for r,w,previous in zip(risk,wealth[1:],wealth[:-1]))):
        raise ValueError("Forecast and account calendars differ")
    for key in PORTFOLIOS:
        pnl = float(wealth[-1][key])-float(wealth[0][key])
        if abs(pnl-summary["allocation"][key]["net_pnl"]) > 1e-6:
            raise ValueError("Plotted terminal wealth differs from published P&L")
    for key in ("historical","gaussian","student"):
        hits = sum(float(r["actual"]) > float(r[key+"_var"]) for r in risk)
        if hits != summary["risk"][key]["metrics"]["breaches"]:
            raise ValueError("Plotted forecast breaches differ from published coverage")
    return wealth, risk


def figure(title, ylabel, xlabel=""):
    fig = Figure(figsize=(9,4.6),layout="constrained")
    FigureCanvasAgg(fig)
    ax = fig.subplots()
    ax.set_title(title,loc="left",fontweight="semibold",fontsize=15,pad=12)
    ax.set_ylabel(ylabel)
    ax.set_xlabel(xlabel)
    ax.grid(axis="y",color="#d9dce2",lw=.65)
    ax.spines[["top","right"]].set_visible(False)
    ax.set_axisbelow(True)
    ax.margins(x=.012)
    return fig,ax


def plot_all(output, treasury, option, wealth, risk):
    fig,ax = figure("Portfolio wealth after modeled trading costs","USD thousands")
    date_axis = [date.fromisoformat(r["date"]) for r in wealth]
    for key,(label,color) in PORTFOLIOS.items():
        primary = key in {"regime_budget","pooled_budget"}
        ax.plot(date_axis,[float(r[key])/1000 for r in wealth],label=label,color=color,
                lw=1.9 if primary else 1,ls="--" if key=="pooled_budget" else "-",zorder=4 if primary else 2)
    ax.legend(ncol=4,loc="upper left",fontsize=8,frameon=False)
    ax.set_ylim(top=ax.get_ylim()[1]*1.09)
    fig.savefig(output/"portfolio-wealth.png", dpi=160)

    fig,ax = figure("One-session losses and forecasts for the equal-dollar basket","Loss as % of starting basket value")
    date_axis = [date.fromisoformat(r["date"]) for r in risk]
    loss = np.array([float(r["actual"]) for r in risk])*100
    ax.vlines(date_axis,0,loss,color="#8291a8",alpha=.65,lw=.7,label="Realized loss")
    for key,label,color in [("historical","Historical","#7056a1"),("gaussian","Gaussian","#1457a4"),
                            ("student","Student t (5 df)","#c6631f")]:
        ax.plot(date_axis,[100*float(r[key+"_var"]) for r in risk],lw=1.1,label=label+" 95% VaR",color=color)
    ax.axhline(0,color="#505967",lw=.65)
    ax.legend(loc="lower left",frameon=True,framealpha=.95,fontsize=8,ncol=2)
    fig.savefig(output/"forecast-losses.png",dpi=160)

    fig,ax = figure("European put price error under grid refinement","Absolute error per option unit (USD)","Time steps")
    rows = option["refinements"]
    for key,label,color,marker in [("binomial","Binomial","#1457a4","o"),("trinomial","Trinomial","#b75a18","s"),
                                    ("implicit_pde","Implicit PDE","#7955a6","^")]:
        ax.plot([r["steps"] for r in rows],[abs(r[key]-option["bsm"]) for r in rows],marker=marker,
                label=label,color=color,lw=1.6,ms=5)
    ax.set_xscale("log",base=2)
    ax.set_xticks([r["steps"] for r in rows])
    ax.xaxis.set_major_formatter(ScalarFormatter())
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(FuncFormatter(lambda x,_:f"{x:g}"))
    ax.legend(frameon=False)
    fig.savefig(output/"option-convergence.png",dpi=160)

    fig,ax = figure("U.S. Treasury par yields and constructed rates, 31 December 2025","Annual rate (%)","Maturity (years)")
    nodes = treasury["nodes"]
    for key,label,color,style in [("par_rate","Interpolated par coupon","#8d95a1","--"),
                                  ("zero","Continuous zero rate","#1457a4","-"),
                                  ("forward","Six-month forward","#b75a18","-")]:
        years=[n["years"] for n in nodes]
        rates=[n[key]*100 for n in nodes]
        if key=="forward":
            ax.stairs(rates,[0.,*years],baseline=None,label=label,color=color,lw=1.5)
        else:
            ax.plot(years,rates,label=label,color=color,ls=style,lw=1.6)
    ax.scatter(treasury["observed_years"],treasury["observed_par_percent"],label="Published par yields",s=30,
               color="#20272e",zorder=4)
    ax.legend(frameon=False,ncol=2,fontsize=9)
    fig.savefig(output/"treasury-curve.png",dpi=160)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results",type=Path,default=HERE/"results")
    parser.add_argument("--xml",type=Path,default=HERE/"figures/inputs/treasury-202512.xml")
    parser.add_argument("--output",type=Path,required=True,help="New report directory, or the figure directory on first generation")
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    if (args.output/"validation.json").exists():
        raise ValueError("Use a fresh report directory to preserve the earlier calculation")
    summary = json.loads((args.results/"summary.json").read_text(encoding="utf8"))
    treasury = treasury_study(args.xml)
    option = option_study(summary["illustrative_pricing"]["Convergence"])
    wealth,risk = load_ledgers(args.results,summary)
    plot_all(args.output,treasury,option,wealth,risk)
    evidence = dict(treasury=treasury,option=option,source_sha256=digest(Path(__file__)),
                    published_summary_sha256=digest(args.results/"summary.json"),
                    inputs={p:digest(args.results/p) for p in ("wealth.csv","forecasts.csv")},
                    engine_files={f:digest(ENGINE/"qresearch"/f) for f in ("option_methods.py","term_structure.py")},
                    dependencies={n:version(n) for n in ("numpy","scipy","matplotlib","pydantic")},
                    figures={p.name:digest(p) for p in sorted(args.output.glob("*.png"))})
    (args.output/"validation.json").write_text(json.dumps(evidence,indent=2,allow_nan=False)+"\n",encoding="utf8",newline="\n")
    print(f"Validated {len(risk)} forecasts, {len(treasury['daily_validation'])} Treasury curves and {len(option['refinements'])} option grids.")


if __name__ == "__main__":
    main()
