"""Run a reproducible offline experiment with no third-party dependencies."""
from argparse import ArgumentParser
import csv
from dataclasses import asdict,replace
import json
from pathlib import Path
import sys

from report import draw_routing,report_html
from simulator import POLICIES,Scenario,make_workload,simulate,summarize


def csv_rows(file, records):
    with file.open("w",encoding="utf-8",newline="") as out:
        first,*rest=records
        writer=csv.DictWriter(out,fieldnames=list(first),lineterminator="\n")
        writer.writeheader()
        writer.writerows([first,*rest])


def experiment(out,seed=47,count=120,slow_mbps=2.5):
    if not 1<=count<=2000:
        raise ValueError("Choose between 1 and 2,000 jobs.")
    degraded=Scenario(slow_mbps=slow_mbps)
    if degraded.slow_mbps>=degraded.nominal_mbps:
        raise ValueError("The degraded link must be slower than the nominal link.")
    stable=replace(degraded,slow_mbps=degraded.nominal_mbps)
    jobs=make_workload(seed,count)
    output={"seed":seed,"job_count":count,"scenarios":{}}
    runs=[]
    trace={}
    for mode,scenario in (("stable",stable),("degraded",degraded)):
        summaries={}
        for policy in POLICIES:
            results=simulate(jobs,scenario,policy)
            summaries[policy]=summarize(results,scenario)
            if mode=="degraded":
                trace[policy]=results
            for row in results:
                details=asdict(row)
                values={k:round(v,6) if isinstance(v,float) else v for k,v in details.items()}
                runs.append({"scenario":mode,"policy":policy,"phase":scenario.phase(row.arrival_ms),**values,
                             "latency_ms":round(row.latency_ms,6),"deadline_missed":int(row.missed)})
        output["scenarios"][mode]={"parameters":asdict(scenario),"policies":summaries}
    out=Path(out)
    out.mkdir(parents=True,exist_ok=True)
    csv_rows(out/"workload.csv",[asdict(j) for j in jobs])
    csv_rows(out/"runs.csv",runs)
    (out/"summary.json").write_text(json.dumps(output,indent=2)+"\n",encoding="utf-8")
    timeline=draw_routing(degraded,trace)
    (out/"placements.svg").write_text(timeline,encoding="utf-8")
    (out/"report.html").write_text(report_html(degraded,output["scenarios"],runs,seed,count),encoding="utf-8")
    return output


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=Path("results"))
    parser.add_argument("--seed",type=int,default=47)
    parser.add_argument("--jobs",type=int,default=120)
    parser.add_argument("--slow-mbps",type=float,default=2.5)
    args=parser.parse_args()
    try:
        stats=experiment(args.out,args.seed,args.jobs,args.slow_mbps)
    except (ValueError,OSError) as exc:
        print(f"Error: {exc}",file=sys.stderr)
        return 2
    print("Degraded link | policy      p95 (ms)  missed")
    for p,m in stats["scenarios"]["degraded"]["policies"].items():
        o=m["overall"]
        print(f"                {p:<12}{o['p95_ms']:>9,.1f}  {o['missed']:>3}/{o['jobs']}")
    print("Report:",args.out/"report.html")
    return 0


if __name__=="__main__":
    sys.exit(main())
