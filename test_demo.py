"""Regression tests for the simulator and command-line package."""
import csv
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET

from run_demo import experiment
from simulator import Job, POLICIES, Scenario, make_workload, simulate, summarize

HERE=Path(__file__).parent


class SimulatorTests(unittest.TestCase):
    def test_upload_integrates_bandwidth_across_both_boundaries(self):
        s=Scenario(nominal_mbps=8,slow_mbps=2,slow_from_ms=100,slow_until_ms=300,
                   cloud_one_way_ms=3,cloud_speed=4)
        row=simulate([Job(1,0,200,40,400)],s,"cloud_only")[0]
        self.assertAlmostEqual(row.upload_finish_ms,354.8)
        self.assertAlmostEqual(row.compute_start_ms,357.8)
        self.assertAlmostEqual(row.finish_ms,370.8)

    def test_prediction_at_arrival_does_not_peek_at_future_slowdown(self):
        slow=Scenario(slow_from_ms=30,slow_until_ms=300)
        stable=replace(slow,slow_mbps=slow.nominal_mbps)
        job=Job(1,0,384,420,360)
        a=simulate([job],slow,"link_aware")[0]
        b=simulate([job],stable,"link_aware")[0]
        self.assertEqual(a.site,b.site)
        self.assertEqual(a.predicted_cloud_finish_ms,b.predicted_cloud_finish_ms)
        self.assertEqual(a.site,"cloud")
        self.assertGreater(a.finish_ms,b.finish_ms)

    def test_constant_link_makes_the_two_adaptive_policies_identical(self):
        s=Scenario(slow_mbps=20)
        jobs=make_workload()
        self.assertEqual(simulate(jobs,s,"queue_only"),simulate(jobs,s,"link_aware"))

    def test_fifo_upload_and_processor_queues_do_not_overlap(self):
        jobs=make_workload()
        for policy in POLICIES:
            with self.subTest(policy=policy):
                rows=simulate(jobs,policy=policy)
                self.assertEqual([r.job_id for r in rows],[j.id for j in jobs])
                for site in ("edge","cloud"):
                    matching=[r for r in rows if r.site==site]
                    for r in matching:
                        self.assertGreaterEqual(r.finish_ms,r.compute_finish_ms)
                        self.assertGreaterEqual(r.compute_start_ms,r.arrival_ms)
                        if site=="cloud":
                            self.assertGreaterEqual(r.compute_start_ms,r.upload_finish_ms)
                        else:
                            self.assertIsNone(r.upload_finish_ms)
                    for x,y in zip(matching,matching[1:]):
                        self.assertGreaterEqual(y.compute_start_ms,x.compute_finish_ms)
                        if site=="cloud":
                            self.assertGreaterEqual(y.upload_start_ms,x.upload_finish_ms)

    def test_exact_deadline_is_on_time(self):
        j=Job(1,0,32,50,58)
        r=simulate([j],policy="edge_only")[0]
        self.assertEqual(r.latency_ms,58)
        self.assertFalse(r.missed)
        self.assertTrue(simulate([replace(j,deadline_ms=57)],policy="edge_only")[0].missed)

    def test_slower_link_changes_placement_for_a_large_request(self):
        j=Job(1,4000,300,230,260)
        aware=simulate([j],policy="link_aware")[0]
        blind=simulate([j],policy="queue_only")[0]
        self.assertEqual(aware.site,"edge")
        self.assertEqual(blind.site,"cloud")
        self.assertLess(aware.latency_ms,blind.latency_ms)

    def test_summary_phases_are_partitioned_by_arrival(self):
        s=Scenario()
        rows=simulate(make_workload(),s)
        m=summarize(rows,s)
        for key in ("jobs","missed","cloud"):
            self.assertEqual(sum(p[key] for p in m["arrival_phase"].values()),m["overall"][key])
        self.assertEqual(m["overall"]["jobs"],120)

    def test_invalid_configs_and_repeated_ids(self):
        with self.assertRaises(ValueError):
            Scenario(slow_mbps=0)
        with self.assertRaises(ValueError):
            Scenario(slow_from_ms=40,slow_until_ms=30)
        with self.assertRaises(ValueError):
            simulate([Job(1,0,32,70,200)]*2)

    def test_default_campaign_reproducibility_and_tradeoff(self):
        with tempfile.TemporaryDirectory() as a,tempfile.TemporaryDirectory() as b:
            x,y=experiment(a),experiment(b)
            self.assertEqual(x,y)
            p=x["scenarios"]["degraded"]["policies"]
            self.assertEqual(p["link_aware"]["overall"]["p95_ms"],555)
            self.assertEqual(p["queue_only"]["overall"]["p95_ms"],1009.152)
            self.assertEqual(p["link_aware"]["overall"]["missed"],25)
            self.assertEqual(p["queue_only"]["overall"]["missed"],21)
            for name in ("workload.csv","runs.csv","summary.json","report.html","placements.svg"):
                self.assertEqual((Path(a)/name).read_bytes(),(Path(b)/name).read_bytes())
            with (Path(a)/"runs.csv").open(newline="") as stream:
                self.assertEqual(len(list(csv.DictReader(stream))),960)
            ET.parse(Path(a)/"placements.svg")
            self.assertIn("missed 4 more deadlines",(Path(a)/"report.html").read_text())

    def test_cli_and_invalid_input(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"output with spaces"
            cmd=[sys.executable,str(HERE/"run_demo.py"),"--out",str(path),"--jobs","12"]
            result=subprocess.run(cmd,capture_output=True,text=True,check=True)
            self.assertIn("link_aware",result.stdout)
            self.assertEqual(json.loads((path/"summary.json").read_text())["job_count"],12)
            bad=subprocess.run(cmd+["--slow-mbps","20"],capture_output=True,text=True)
            self.assertEqual(bad.returncode,2)
            self.assertIn("must be slower",bad.stderr)
            self.assertNotIn("Traceback",bad.stderr)


if __name__=="__main__":
    unittest.main()
