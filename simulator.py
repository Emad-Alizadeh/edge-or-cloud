"""Deterministic, event-driven edge/cloud placement on synthetic workloads."""
from collections import deque
from dataclasses import dataclass, asdict
import math
import random
import statistics

POLICIES = ("edge_only", "cloud_only", "queue_only", "link_aware")
TOL = 1e-8


@dataclass(frozen=True)
class Job:
    id: int
    arrival_ms: float
    input_kib: int
    work_ms: float
    deadline_ms: float       # time budget relative to arrival

    @property
    def kbit(self):
        return self.input_kib * 8192 / 1000


@dataclass(frozen=True)
class Scenario:
    nominal_mbps: float = 20
    slow_mbps: float = 2.5
    slow_from_ms: float = 3800
    slow_until_ms: float = 7600
    edge_speed: float = 1
    cloud_speed: float = 4
    local_one_way_ms: float = 4
    cloud_one_way_ms: float = 26

    def __post_init__(self):
        if not all(math.isfinite(x) for x in asdict(self).values()):
            raise ValueError("Scenario settings must be finite.")
        if min(self.nominal_mbps,self.slow_mbps,self.edge_speed,self.cloud_speed)<=0:
            raise ValueError("Bandwidths and CPU speeds must be positive.")
        if not 0<=self.slow_from_ms<self.slow_until_ms or min(self.local_one_way_ms,self.cloud_one_way_ms)<0:
            raise ValueError("Invalid slowdown window or propagation latency.")

    def rate(self,t):
        return self.slow_mbps if self.slow_from_ms<=t<self.slow_until_ms else self.nominal_mbps

    def next_change(self,t):
        return next((s for s in (self.slow_from_ms,self.slow_until_ms) if s>t),math.inf)

    def phase(self,t):
        return "before" if t<self.slow_from_ms else "slowdown" if t<self.slow_until_ms else "recovery"


@dataclass(frozen=True)
class Run:
    job_id: int
    arrival_ms: float
    input_kib: int
    site: str
    bandwidth_at_arrival_mbps: float
    upload_start_ms: float | None
    upload_finish_ms: float | None
    compute_start_ms: float
    compute_finish_ms: float
    finish_ms: float
    deadline_ms: float
    predicted_edge_finish_ms: float
    predicted_cloud_finish_ms: float

    @property
    def latency_ms(self):
        return self.finish_ms-self.arrival_ms

    @property
    def missed(self):
        return self.latency_ms>self.deadline_ms+TOL


@dataclass
class Upload:
    job: Job
    kbit_left: float
    seen_mbps: float
    edge_eta: float
    cloud_eta: float
    start_ms: float | None = None


def make_workload(seed=47,count=120):
    rng=random.Random(seed)
    t=0
    jobs=[]
    for i in range(count):
        # A burst coincides partly with the degraded link. Every policy sees
        # identical arrival times, input sizes, CPU work, and deadlines.
        if i:
            t+=rng.randint(48,83) if 42<=i<77 else rng.randint(87,141)
        work=rng.randint(55,180)
        size=rng.choice((32,64,96,128,192,256,384))
        slack=rng.choice((220,280,360))
        jobs.append(Job(i+1,t,size,work,slack))
    return jobs


def simulate(jobs,scenario=Scenario(),policy="link_aware"):
    if policy not in POLICIES:
        raise ValueError("Unrecognized policy.")
    ordered=sorted(jobs,key=lambda j:(j.arrival_ms,j.id))
    seen=set()
    for j in ordered:
        if j.id in seen or not all(math.isfinite(x) for x in (j.arrival_ms,j.input_kib,j.work_ms,j.deadline_ms)):
            raise ValueError("Jobs must have unique IDs and finite parameters.")
        if j.arrival_ms<0 or min(j.input_kib,j.work_ms,j.deadline_ms)<=0:
            raise ValueError("Invalid job values.")
        seen.add(j.id)

    pending=deque()
    out=[]
    edge_free=cloud_free=clock=0.0

    def finish_upload(u,t):
        nonlocal cloud_free
        ready=t+scenario.cloud_one_way_ms
        start=max(ready,cloud_free)
        cloud_free=start+u.job.work_ms/scenario.cloud_speed
        out.append(Run(u.job.id,u.job.arrival_ms,u.job.input_kib,"cloud",u.seen_mbps,
                       u.start_ms,t,start,cloud_free,cloud_free+scenario.cloud_one_way_ms,
                       u.job.deadline_ms,u.edge_eta,u.cloud_eta))

    def advance(stop):
        nonlocal clock
        while pending and clock<stop:
            u=pending[0]
            if u.start_ms is None:
                u.start_ms=clock
            rate=scenario.rate(clock)
            horizon=min(stop,scenario.next_change(clock))
            end=clock+u.kbit_left/rate
            if end<=horizon:
                clock=end
                finish_upload(pending.popleft(),clock)
            else:
                u.kbit_left-=rate*(horizon-clock)
                clock=horizon
        if stop!=math.inf:
            clock=stop

    def predict_cloud(job,rate):
        # Forecast queued transfers at the observed rate, not future rates.
        # cloud_free only captures transfers completed by the decision time.
        cursor=job.arrival_ms
        free=cloud_free
        for waiting in pending:
            cursor+=waiting.kbit_left/rate
            free=max(free,cursor+scenario.cloud_one_way_ms)+waiting.job.work_ms/scenario.cloud_speed
        cursor+=job.kbit/rate
        return max(free,cursor+scenario.cloud_one_way_ms)+job.work_ms/scenario.cloud_speed+scenario.cloud_one_way_ms

    for j in ordered:
        advance(j.arrival_ms)
        actual_rate=scenario.rate(clock)
        estimate=scenario.nominal_mbps if policy=="queue_only" else actual_rate
        edge_start=max(edge_free,clock+scenario.local_one_way_ms)
        edge_finish=edge_start+j.work_ms/scenario.edge_speed
        edge_eta=edge_finish+scenario.local_one_way_ms
        cloud_eta=predict_cloud(j,estimate)
        local=(policy=="edge_only" or (policy!="cloud_only" and edge_eta<=cloud_eta))
        if local:
            edge_free=edge_finish
            out.append(Run(j.id,j.arrival_ms,j.input_kib,"edge",actual_rate,None,None,
                           edge_start,edge_finish,edge_eta,j.deadline_ms,edge_eta,cloud_eta))
        else:
            pending.append(Upload(j,j.kbit,actual_rate,edge_eta,cloud_eta))
    advance(math.inf)
    return sorted(out,key=lambda v:(v.arrival_ms,v.job_id))


def percentile(numbers,p):
    return sorted(numbers)[math.ceil(len(numbers)*p)-1] if numbers else None


def summarize(rows,scenario):
    def metrics(v):
        times=[r.latency_ms for r in v]
        missed=sum(r.missed for r in v)
        return {"jobs":len(v),"cloud":sum(r.site=="cloud" for r in v),
                "median_ms":round(statistics.median(times),3) if v else None,
                "p95_ms":round(percentile(times,.95),3) if v else None,
                "missed":missed,"miss_rate_pct":round(100*missed/len(v),2) if v else None}
    return {"overall":metrics(rows),
            "arrival_phase":{p:metrics([r for r in rows if scenario.phase(r.arrival_ms)==p])
                             for p in ("before","slowdown","recovery")}}
