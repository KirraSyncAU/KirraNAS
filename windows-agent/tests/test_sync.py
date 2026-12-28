import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "app"))
from sync_engine import Pair, run, plan

def test_dry_run_copies_nothing():
    with tempfile.TemporaryDirectory() as t:
        s, d = Path(t)/"pc", Path(t)/"nas"; s.mkdir(); (s/"a.txt").write_text("hi")
        r = run(Pair(str(s), str(d)), dry_run=True)
        assert r["planned"] == 1 and not (d/"a.txt").exists()

def test_sync_verified_and_no_delete():
    with tempfile.TemporaryDirectory() as t:
        s, d = Path(t)/"pc", Path(t)/"nas"; s.mkdir(); d.mkdir()
        (s/"a.txt").write_text("hello"); (d/"keep.txt").write_text("mine")
        r = run(Pair(str(s), str(d)), dry_run=False)
        assert r["copied"] == 1 and (d/"a.txt").read_text() == "hello"
        assert (d/"keep.txt").exists()  # never delete-mirroring
        r2 = run(Pair(str(s), str(d)), dry_run=False)
        assert r2["copied"] == 0 and r2["skipped"] >= 1

def test_conflict_keeps_both():
    with tempfile.TemporaryDirectory() as t:
        s, d = Path(t)/"pc", Path(t)/"nas"; s.mkdir(); d.mkdir()
        (s/"a.txt").write_text("pc version")
        (d/"a.txt").write_text("nas newer version")
        future = time.time() + 3600; os.utime(d/"a.txt", (future, future))
        r = run(Pair(str(s), str(d)), dry_run=False)
        assert r["conflicts"] == 1
        assert (d/"a.txt").read_text() == "nas newer version"
        assert list(d.glob("a.conflict-*.txt"))

if __name__ == "__main__":
    test_dry_run_copies_nothing(); test_sync_verified_and_no_delete()
    test_conflict_keeps_both(); print("3/3 pass")
