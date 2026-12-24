"""Generate a self-contained experiment brief and SVG figure."""
from html import escape
import json
from pathlib import Path
import math
from xml.etree import ElementTree as ET

LABELS={"edge_only":"Edge only","cloud_only":"Cloud only","queue_only":"Queue-aware","link_aware":"Link-aware"}
PHASES={"before":"Before slowdown","slowdown":"During slowdown","recovery":"After recovery"}


def draw_routing(scenario, runs):
    width,height,left,right=1000,405,182,960
    if not runs["link_aware"]:
        raise ValueError("The placement plot needs at least one job.")
    end=max(runs["link_aware"][-1].arrival_ms,scenario.slow_until_ms)
    tick=max(1000,math.ceil(end/7/1000)*1000)
    axis=math.ceil(end/tick)*tick
    x=lambda t:left+(right-left)*t/axis
    def add(parent,kind,attrs,text=None):
        e=ET.SubElement(parent,kind,{k:str(v) for k,v in attrs.items()})
        e.text=text
        return e
    def text(xx,yy,s,**kw):
        return add(g,"text",{"x":xx,"y":yy,**kw},str(s))
    def rule(x1,y1,x2,y2,stroke="#bcc4d8",**kw):
        return add(g,"line",{"x1":x1,"y1":y1,"x2":x2,"y2":y2,"stroke":stroke,**kw})
    root=ET.Element("svg",xmlns="http://www.w3.org/2000/svg",width=str(width),height=str(height),
                    viewBox=f"0 0 {width} {height}",role="img")
    add(root,"title",{},"Where jobs were routed as the WAN slowed")
    add(root,"desc",{},"Two policy strips. Filled marks show edge and cloud placements by arrival time; crosses indicate missed deadlines.")
    add(root,"rect",{"width":width,"height":height,"fill":"#eaecf4"})
    g=add(root,"g",{"font-family":"DejaVu Sans,sans-serif","font-size":13,"fill":"#252237"})
    mono={"font-family":"DejaVu Sans Mono,monospace"}
    caps={**mono,"font-size":10,"letter-spacing":"1.45","font-weight":"bold","fill":"#505a74"}
    berry="#9c451f"; teal="#08665d"; navy="#5635a4"
    text(32,27,"ROUTING LAB   /   ARRIVAL TRACE",**caps)
    text(32,61,"When the WAN slows",**{"font-family":"DejaVu Sans,sans-serif","font-size":31})
    text(960,59,"JOB ARRIVAL TIME",**{**caps,"text-anchor":"end"})
    rule(32,79,960,79,"#7785a0")
    x0,x1=x(scenario.slow_from_ms),x(scenario.slow_until_ms)
    add(g,"rect",{"x":x0,"y":88,"width":max(0,x1-x0),"height":238,"fill":"#e8e0f6"})
    text((x0+x1)/2,109,f"WAN: {scenario.slow_mbps:g} Mbps",**{**mono,"font-size":11,"text-anchor":"middle","fill":berry})
    for ms in range(0,axis+1,tick):
        xx=x(ms)
        rule(xx,118,xx,326)
        text(xx,348,f"{ms/1000:g}",**{**mono,"font-size":11,"text-anchor":"middle","fill":"#505a74"})
    text(977,348,"s",**{**mono,"font-size":11,"fill":"#505a74"})
    for k,p in enumerate(("queue_only","link_aware")):
        y=146+k*101
        text(32,y-9,f"0{k+1}  {LABELS[p].upper()}",**caps)
        text(54,y+10,"Edge",fill=teal)
        text(54,y+41,"Cloud",fill=navy)
        rule(left,y+5,right,y+5,"#7785a0")
        rule(left,y+36,right,y+36,"#7785a0")
        for r in runs[p]:
            xx=x(r.arrival_ms)
            yy=y+(5 if r.site=="edge" else 36)
            color=teal if r.site=="edge" else navy
            node=add(g,"g",{})
            add(node,"title",{},f"Job {r.job_id}: {r.site}, {r.latency_ms:.1f} ms, "+("missed deadline" if r.missed else "on time"))
            if r.missed:
                add(node,"path",{"d":f"M{xx-2.7},{yy-3}l5.4,6m-5.4,0l5.4,-6","stroke":berry,"stroke-width":1.65,"fill":"none"})
            else:
                add(node,"circle",{"cx":xx,"cy":yy,"r":2.55,"fill":color})
    rule(32,365,960,365,"#7785a0")
    for xx,label,color in ((36,"Edge · on time",teal),(230,"Cloud · on time",navy),(439,"Missed deadline",berry)):
        if color==berry:
            add(g,"path",{"d":f"M{xx-3},378l6,6m-6,0l6,-6","stroke":berry,"stroke-width":1.8,"fill":"none"})
        else:
            add(g,"circle",{"cx":xx,"cy":381,"r":3,"fill":color})
        text(xx+12,385,label,**{**mono,"font-size":12,"fill":color})
    return ET.tostring(root, encoding="unicode")


def report_html(scenario, summaries, runs, seed, job_count):
    metrics=summaries["degraded"]["policies"]
    a=metrics["link_aware"]["overall"]
    b=metrics["queue_only"]["overall"]
    delta=b["p95_ms"]-a["p95_ms"]
    direction=f"{abs(delta):,.0f} ms {'lower' if delta>0 else 'higher'} p95" if delta else "the same p95"
    diff=a["missed"]-b["missed"]
    outcome=(f"missed {abs(diff)} {'more' if diff>0 else 'fewer'} deadline{'s' if abs(diff)!=1 else ''}"
             if diff else f"missed the same number of deadlines ({a['missed']})")
    note=f"In the slowdown run, Link-aware had {direction} than Queue-aware and {outcome}."
    fields=("job_id","arrival_ms","input_kib","site","bandwidth_at_arrival_mbps",
            "deadline_ms","latency_ms","deadline_missed","predicted_edge_finish_ms","predicted_cloud_finish_ms")
    condensed={mode:{policy:[] for policy in LABELS} for mode in summaries}
    for row in runs:
        condensed[row["scenario"]][row["policy"]].append([row[key] for key in fields])
    payload=json.dumps({"runs":condensed,"metrics":summaries,"labels":LABELS,
        "seed":seed,"count":job_count,"down":scenario.slow_from_ms,"up":scenario.slow_until_ms,
        "nominal":scenario.nominal_mbps,"slow":scenario.slow_mbps},separators=(",",":"))
    template=Path(__file__).with_name("routing_console.html").read_text(encoding="utf-8")
    return template.replace("__RUN_DATA__",payload).replace("__FINDING__",escape(note))
