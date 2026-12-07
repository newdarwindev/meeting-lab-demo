"""Negative tests for stale, corrupt, extra and mixed-source release inputs."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle", required=True, type=Path)
    p.add_argument("--commit", required=True)
    a = p.parse_args()
    gate = Path(__file__).with_name("release_gate.py")

    def invoke(bundle, commit, expect_ok, root=Path.cwd()):
        result = subprocess.run([sys.executable, "-I", str(gate), "verify",
                                 "--bundle", str(bundle), "--commit", commit,
                                 "--root", str(root)], capture_output=True)
        if (result.returncode == 0) != expect_ok:
            raise AssertionError(result.stderr.decode(errors="replace"))

    invoke(a.bundle, a.commit, True)
    receipt = json.loads((a.bundle / "run.json").read_text())
    check = receipt["closing_check"]
    assert check["question"] == "Did feed B keep moving?"
    assert check["verdict"] == "pass"
    assert check["distinct_a_slates"] == 1
    assert check["distinct_b_images"] == check["after_transition_frames"] == (
        receipt["frame_count"] - receipt["transition_frame"])
    assert check["first_frame"] >= receipt["transition_frame"] + 3
    assert check["first_frame"] + check["hold_frames"] == receipt["frame_count"]
    assert check["hold_frames"] >= receipt["fps"] * 3
    invoke(a.bundle, "f" * 40 if a.commit != "f" * 40 else "0" * 40, False)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        broken = root / "broken"
        for mode in ("corrupt", "extra", "missing", "rewritten-manifest"):
            shutil.copytree(a.bundle, broken)
            if mode == "corrupt":
                path = broken / "fixture-reel.png"
                data = bytearray(path.read_bytes())
                data[32] ^= 1
                path.write_bytes(data)
            elif mode == "extra":
                (broken / "unexpected.txt").write_text("not allowed")
            elif mode == "missing":
                (broken / "left-slate.png").unlink()
            else:
                import hashlib
                path = broken / "run.json"
                path.write_text("{}\n")
                manifest = broken / "manifest.json"
                info = json.loads(manifest.read_text())
                info["files"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
                manifest.write_text(json.dumps(info))
            invoke(broken, a.commit, False)
            shutil.rmtree(broken)
        fixture_dir = root / "marketing-fixture"
        fixture_dir.mkdir()
        shutil.copyfile(gate.with_name("recorder.py"), fixture_dir / "recorder.py")
        fixture = json.loads(gate.with_name("storyboard.json").read_text())
        fixture["title"] = "CHANGED FIXTURE"
        (fixture_dir / "storyboard.json").write_text(json.dumps(fixture))
        invoke(a.bundle, a.commit, False, root)
        # Identical or oversized meeting captions must not create a fixture.
        for mode in ("same-cue", "large-cue", "short-hold", "overlapping-hold"):
            invalid = json.loads(gate.with_name("storyboard.json").read_text())
            if mode == "same-cue":
                invalid["meeting"]["after"] = invalid["meeting"]["before"]
            elif mode == "large-cue":
                invalid["meeting"]["after"] = "A" * 33
            elif mode == "short-hold":
                invalid["verdict_hold_seconds"] = 2
            else:
                invalid["transition_frame"] = 37
                invalid["verdict_hold_seconds"] = 4
            (fixture_dir / "storyboard.json").write_text(json.dumps(invalid))
            result = subprocess.run([sys.executable, "-I", str(fixture_dir / "recorder.py"),
                                     str(fixture_dir / "storyboard.json"),
                                     str(root / mode)], capture_output=True)
            if result.returncode == 0 or (root / mode).exists():
                raise AssertionError("Invalid meeting cue or evidence hold accepted")
    print("PASS: measured closing check; cue and hold guards; exact replay; stale commit; corruption; extra; missing; rewritten manifest; crossed fixture")


if __name__ == "__main__":
    main()
