"""The live folder of Python Control's scans is the Data viewer's: the Assistant must not move it.

Data acquisition runs in the Assistant's process (ui/acquisition_host.py) and Python Control's engine takes its
folders from module constants. The Assistant used to point engine.LIVE_DIR at <data folder>/assistant_scans/_live,
so the scans started in Data acquisition wrote their live data there while the Data viewer (a program of its own)
read Python Control's scan_results/_live: no live data in the viewer (srv, 2026-12-03, first real SPEM)."""
import os


def test_the_assistant_leaves_the_live_folder_where_the_data_viewer_reads_it(make_assistant, monkeypatch):
    from beamtime_assistant import python_control
    python_control.ensure()
    from acquisition import engine
    from ui import viewer

    live = os.environ["ANTARES_LIVE_DIR"]                # the tests' own (conftest), read by both programs
    monkeypatch.setattr(engine, "LIVE_DIR", live)        # another test may have moved it
    monkeypatch.setattr(engine, "LIVE_FILE", os.path.join(live, "live.jsonl"))
    results = engine.RESULTS
    monkeypatch.setattr(engine, "RESULTS", results)      # restored after the test (the Assistant changes it)
    a = make_assistant()
    assert engine.LIVE_DIR == live and engine.LIVE_FILE == os.path.join(live, "live.jsonl")
    assert viewer.LIVE_DIR == engine.LIVE_DIR            # the Data viewer program reads the same folder
    assert engine.RESULTS.endswith("assistant_scans")    # the Assistant's own result files still go to its folder
    assert a.beamline is not None
