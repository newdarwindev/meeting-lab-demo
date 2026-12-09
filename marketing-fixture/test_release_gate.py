"""Negative tests for stale, corrupt, extra and mixed-source release inputs."""
import argparse
import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zlib


def check_pixels(gate, path, receipt):
    spec = importlib.util.spec_from_file_location("fixture_release_gate",gate)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    w,h=receipt["width"],receipt["height"]
    check=receipt["closing_check"]
    chunks=module.png_chunks(path)
    compressed=[blob if tag==b"IDAT" else blob[4:]
                for tag,blob in chunks if tag in {b"IDAT",b"fdAT"}]
    assert len(compressed)==receipt["frame_count"]
    roi={"waveform":check["waveform"],"counter":check["sample"],
         "meeting":receipt["meeting_input_sample"],"result":receipt["meeting_result_sample"]}
    evidence=json.loads(path.with_name("evidence.json").read_text())
    data=evidence["frames"]
    assert len(data)==len(compressed)
    assert evidence["fixture"]==json.loads(gate.with_name("storyboard.json").read_text())
    debug_chunks=module.png_chunks(path.with_name("fixture-debug.png"))
    debug_parts=[blob if tag==b"IDAT" else blob[4:] for tag,blob in debug_chunks
                 if tag in {b"IDAT",b"fdAT"}]
    assert len(debug_parts)==len(compressed)
    regions={name:[] for name in roi}
    font=dict(zip("0123456789","0E1315190E 040C04040E 0E1106081F 1E0106011E 12121F0202 "
                                  "1F101E011E 0E101E110E 1F01020408 0E110E110E 0E110F010E".split()))
    cut=check["first_frame"]
    final=check["first_final_frame"]
    seen=set()
    decoded_counts=[]
    for i,blob in enumerate(compressed):
        rows=zlib.decompress(blob)
        assert len(rows)==(w+1)*h and all(rows[y*(w+1)]==0 for y in range(h))
        for name,(x0,y0,x1,y1) in roi.items():
            regions[name].append(b"".join(rows[y*(w+1)+1+x0:y*(w+1)+1+x1] for y in range(y0,y1)))
        debug=zlib.decompress(debug_parts[i])
        assert len(debug)==(w+1)*receipt["debug_height"]
        assert debug[:len(rows)]==rows, "Debug view does not contain the actual clean frame"
        assert any(debug[len(rows):]), "Debug panel is empty"
        field=data[i]
        assert field["frame"]==i and field["time_ms"]==i*1000//receipt["fps"]
        assert field["source_frame"]==min(i,final)
        assert field["cue"]==evidence["fixture"]["meeting"]["before" if i<cut else "after"]
        assert field["feed_a"]==("active" if i<cut else "closed-slate") and field["feed_b"]=="active"
        for key,area in (("a_panel",receipt["left_sample"]),("b_waveform",check["waveform"])):
            x0,y0,x1,y1=area
            pixels=b"".join(rows[y*(w+1)+1+x0:y*(w+1)+1+x1] for y in range(y0,y1))
            sample=field[key]
            assert zlib.decompress(base64.b64decode(sample["palette_indices_zlib_base64"],validate=True))==pixels
            assert sample["sha256"]==hashlib.sha256(pixels).hexdigest()
        if i<cut:
            assert field["distinct_b_after_cutoff"] is None and field["sample_kind"]=="before-cutoff"
            continue
        if i<=final:
            seen.add(regions["waveform"][-1])
        n=len(seen)-1
        assert field["distinct_b_after_cutoff"]==n
        assert field["sample_kind"]==("baseline" if i==cut else "final-hold" if i>final else "counted")
        x0,y0,_,_=check["digits"]
        for digit_index,digit in enumerate(f"{n:02}"):
            assert all(rows[(y0+y*3)*(w+1)+1+x0+(digit_index*6+x)*3]==(8 if row&(16>>x) else 4)
                       for y,row in enumerate(bytes.fromhex(font[digit])) for x in range(5))
        decoded_counts.append(n)
    assert decoded_counts==list(range(check["distinct_b_images"]+1))+[
        check["distinct_b_images"]]*(check["hold_frames"]-1)
    assert len(set(regions["counter"][final:]))==1
    for name in ("meeting","result"):
        assert len(set(regions[name][:cut]))==len(set(regions[name][cut:]))==1
        assert regions[name][cut-1]!=regions[name][cut]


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
    assert check["distinct_b_images"] == check["after_transition_frames"] == 40
    assert check["first_frame"] == receipt["transition_frame"]
    assert check["first_final_frame"] == check["first_frame"] + 40
    assert check["first_final_frame"] + check["hold_frames"] == receipt["frame_count"]
    assert check["hold_frames"] >= receipt["fps"] * 3
    assert check["progression"] == list(range(41))
    check_pixels(gate,a.bundle / "fixture-reel.png",receipt)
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
        # A moving sequence label has no power to turn a static B waveform
        # into evidence. Mutate that signal only and require capture to fail.
        frozen = gate.with_name("recorder.py").read_text().replace(
            "n*(k%5+3)","0*(k%5+3)",1)
        (fixture_dir / "recorder.py").write_text(frozen)
        result = subprocess.run([sys.executable, "-I", str(fixture_dir / "recorder.py"),
                                 str(gate.with_name("storyboard.json")),
                                 str(root / "frozen-waveform")], capture_output=True)
        if (result.returncode == 0 or (root / "frozen-waveform").exists() or
                b"did not reach the required count" not in result.stderr):
            raise AssertionError("A frozen B waveform did not block capture")
    print("PASS: frame-matched debug overlay and exact raw samples; decoded live count, final hold and frozen-signal rejection; cue and hold guards; exact replay; stale commit; corruption; extra; missing; rewritten manifest; crossed fixture")


if __name__ == "__main__":
    main()
