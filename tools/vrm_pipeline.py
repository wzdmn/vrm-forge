#!/usr/bin/env python3
"""Automated image -> VRM pipeline for the MVP (and CLI use).

Full run:
    upload image -> Tripo generation (30 credits)
                 -> local Blender decimate (0 credits)
                 -> upload decimated GLB -> Tripo rig (25 credits)
                 -> skirt fix3 -> split -> morph/MToon -> spring bones
                 -> VRM export                       (all local, 0 credits)

Local decimation replaces Tripo decimate (35 credits): the generated GLB
is already on disk, Blender collapse with face protection was validated on
the assembled character, and only the small decimated file is uploaded for
rigging.  A full character therefore costs 55 Tripo credits, not 90.

Every step is gated by tools/checkpoints.py; a failing gate stops the
pipeline, records the failed step and reason in pipeline-state.json, and
exits non-zero.  Re-running in the same workdir resumes: completed steps
(including paid Tripo steps, whose task IDs are checkpointed by the
helpers) are not repeated.

Dry run from an existing rigged GLB (0 credits):
    python3 tools/vrm_pipeline.py --rigged rigged.glb --workdir out/ \
        --name "测试角色"

Full run:
    python3 tools/vrm_pipeline.py --image 立绘.png --workdir out/ \
        --name "角色名" [--tripo-bin tripo/] [--no-rig]

Progress is printed as `PIPELINE_PROGRESS {json}` lines for the MVP worker
to mirror into the task queue; human-readable logs go to <workdir>/logs/.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
KIT_ROOT = os.path.dirname(TOOLS_DIR)
sys.path.insert(0, TOOLS_DIR)
from auto_params import derive_face_params, derive_spring_params  # noqa: E402
from checkpoints import emit, validate_file  # noqa: E402

STEPS = ["generate", "decimate", "rig", "fix3", "split", "morph",
         "spring", "export"]
STEP_LABEL = {
    "generate": "生成中（Tripo）", "decimate": "本地减面中（Blender）",
    "rig": "绑骨中（Tripo）", "fix3": "裙摆修复中（fix3）",
    "split": "网格分割中", "morph": "表情 + MToon 导出中",
    "spring": "弹簧骨 + 碰撞体中", "export": "VRM 终检中",
}
STEP_PROGRESS = {"generate": 18, "decimate": 38, "rig": 52, "fix3": 60,
                 "split": 68, "morph": 80, "spring": 92, "export": 98}
GEN_CREDITS = 30
RIG_CREDITS = 25


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path, fallback=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return fallback


def save_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


class Pipeline:
    def __init__(self, args):
        self.args = args
        self.workdir = os.path.abspath(args.workdir)
        self.logs = os.path.join(self.workdir, "logs")
        self.segdir = os.path.join(self.workdir, "segment")
        os.makedirs(self.logs, exist_ok=True)
        os.makedirs(self.segdir, exist_ok=True)
        self.state_path = os.path.join(self.workdir, "pipeline-state.json")
        self.state = load_json(self.state_path, None) or {
            "name": args.name, "status": "running", "steps": {},
            "credits_spent": 0, "outputs": {}, "task_ids": {},
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        self.state["name"] = args.name
        self.state["status"] = "running"
        self.state.pop("failed_step", None)
        self.state.pop("error", None)
        self._check_input_identity()
        self.save()

    def _check_input_identity(self):
        source = self.args.image or self.args.rigged or self.args.decimated
        identity = {"mode": ("image" if self.args.image else
                             "rigged" if self.args.rigged else "decimated"),
                    "source": os.path.abspath(source) if source else None,
                    "sha256": sha256(source) if source and os.path.exists(source) else None,
                    "rig": not self.args.no_rig}
        old = self.state.get("input")
        if old and old != identity and self.state.get("steps"):
            raise ValueError(
                "workdir already holds a pipeline for a different input; "
                "use a fresh --workdir (refusing to mix paid-step state)")
        self.state["input"] = identity

    def save(self):
        self.state["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_json(self.state_path, self.state)

    def progress(self, step, status="running", detail=None):
        payload = {"step": step, "status": status,
                   "stage": STEP_LABEL.get(step, step),
                   "progress": STEP_PROGRESS.get(step, 0),
                   "credits_spent": self.state.get("credits_spent", 0)}
        if detail:
            payload["detail"] = detail
        print("PIPELINE_PROGRESS " + json.dumps(payload, ensure_ascii=False),
              flush=True)

    def step_done(self, step):
        rec = self.state["steps"].get(step) or {}
        if rec.get("status") not in ("done", "skipped"):
            return False
        output = rec.get("output")
        return bool(output and os.path.exists(output))

    def begin(self, step):
        self.state["steps"][step] = {
            "status": "running",
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        self.state["current_step"] = step
        self.save()
        self.progress(step)

    def finish(self, step, output, extra=None):
        rec = self.state["steps"].setdefault(step, {})
        rec.update({"status": "done", "output": os.path.abspath(output),
                    "finished_at": time.strftime("%Y-%m-%d %H:%M:%S")})
        if extra:
            rec.update(extra)
        self.state["outputs"][step] = os.path.abspath(output)
        self.save()
        self.progress(step, status="done")

    def skip(self, step, output, reason):
        self.state["steps"][step] = {
            "status": "skipped", "output": os.path.abspath(output),
            "reason": reason,
            "finished_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        self.state["outputs"][step] = os.path.abspath(output)
        self.save()

    def fail(self, step, message):
        rec = self.state["steps"].setdefault(step, {})
        rec.update({"status": "failed", "error": message,
                    "finished_at": time.strftime("%Y-%m-%d %H:%M:%S")})
        self.state.update({"status": "failed", "failed_step": step,
                           "error": message})
        self.save()
        self.progress(step, status="failed", detail=message)
        print(f"PIPELINE FAILED at {step}: {message}", file=sys.stderr,
              flush=True)
        return 1

    def run(self, step, argv, env_extra=None):
        """Run a subprocess, tee output to logs/<step>.log, return (rc, text)."""
        log_path = os.path.join(self.logs, f"{step}.log")
        env = dict(os.environ)
        if env_extra:
            env.update(env_extra)
        print(f"[{step}] $ {' '.join(str(a) for a in argv)}", flush=True)
        proc = subprocess.Popen([str(a) for a in argv],
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True,
                                env=env, cwd=self.workdir)
        lines = []
        with open(log_path, "a", encoding="utf-8") as log:
            for line in proc.stdout:
                lines.append(line)
                log.write(line)
                print(f"[{step}] {line}", end="", flush=True)
        proc.wait()
        return proc.returncode, "".join(lines)

    def gate(self, step, path, ref=None, workdir=None, status=None,
             rig_check=None):
        """Run a checkpoint gate; raise ValueError with details on failure."""
        ok, metrics, checks = validate_file(
            step, path, ref=ref, workdir=workdir or self.workdir,
            status=status, rig_check=rig_check)
        emit(step, workdir or self.workdir, metrics, checks, source=path)
        if not ok:
            failed = [f"{c['name']}: {c['detail']}" for c in checks
                      if c["passed"] is False]
            raise ValueError(f"checkpoint {step} failed: "
                             + "; ".join(failed))
        return metrics

    # -- individual steps -------------------------------------------------
    def do_generate(self):
        if self.step_done("generate"):
            return self.state["outputs"]["generate"]
        self.begin("generate")
        gen_dir = os.path.join(self.workdir, "generate")
        helper = os.path.join(self.args.tripo_bin, "tripo_generate.py")
        rc, _out = self.run("generate",
                            [sys.executable, helper,
                             os.path.abspath(self.args.image), gen_dir])
        result = load_json(os.path.join(gen_dir, "generate-result.json"), {})
        if rc != 0 or result.get("status") != "success" \
                or not result.get("downloaded_glb"):
            raise ValueError(
                f"Tripo generation failed (rc={rc}, "
                f"status={result.get('status')}); see logs/generate.log")
        self.state["task_ids"]["gen"] = result.get("task_id")
        if not self.state["steps"]["generate"].get("credits_counted"):
            self.state["credits_spent"] = \
                self.state.get("credits_spent", 0) + GEN_CREDITS
            self.state["steps"]["generate"]["credits_counted"] = True
        self.gate("generate", result["downloaded_glb"], status="success")
        self.finish("generate", result["downloaded_glb"],
                    {"task_id": result.get("task_id")})
        return result["downloaded_glb"]

    def do_decimate(self, generated):
        if self.step_done("decimate"):
            return self.state["outputs"]["decimate"]
        self.begin("decimate")
        out = os.path.join(self.workdir, "decimated.glb")
        script = os.path.join(TOOLS_DIR, "head-body", "decimate_local.py")
        rc, _out = self.run("decimate", [
            self.args.blender, "-b", "--python", script, "--",
            os.path.abspath(generated), out,
            os.path.join(self.workdir, "decimate-local.json"), "19500"])
        if rc != 0 or not os.path.exists(out):
            raise ValueError(f"local decimate failed (rc={rc}); "
                             "see logs/decimate.log")
        metrics = self.gate("decimate", out)
        self.finish("decimate", out, {"metrics": metrics})
        return out

    def do_rig(self, decimated):
        if self.step_done("rig"):
            return self.state["outputs"]["rig"]
        self.begin("rig")
        rig_dir = os.path.join(self.workdir, "rig")
        helper = os.path.join(self.args.tripo_bin, "tripo_upload_rig.py")
        rc, _out = self.run("rig", [sys.executable, helper,
                                    os.path.abspath(decimated), rig_dir,
                                    "--ref", os.path.abspath(decimated)])
        result = load_json(os.path.join(rig_dir, "rig-result.json"), {})
        if rc != 0 or not result.get("downloaded_glb") \
                or not os.path.exists(result["downloaded_glb"]):
            raise ValueError(f"Tripo rig failed (rc={rc}); see logs/rig.log")
        self.state["task_ids"]["rig"] = result.get("rig_task_id")
        if not self.state["steps"]["rig"].get("credits_counted"):
            self.state["credits_spent"] = \
                self.state.get("credits_spent", 0) + RIG_CREDITS
            self.state["steps"]["rig"]["credits_counted"] = True
        self.gate("rig", result["downloaded_glb"], ref=decimated,
                  rig_check=result.get("rig_check_final"))
        self.finish("rig", result["downloaded_glb"],
                    {"task_id": result.get("rig_task_id")})
        return result["downloaded_glb"]

    def do_fix3(self, rigged):
        if self.step_done("fix3"):
            return self.state["outputs"]["fix3"]
        self.begin("fix3")
        out = os.path.join(self.workdir, "fixed.glb")
        script = os.path.join(TOOLS_DIR, "skirt_fix.py")
        rc, _out = self.run("fix3", [sys.executable, script,
                                     os.path.abspath(rigged), out,
                                     "--workdir", self.workdir])
        if rc != 0 or not os.path.exists(out):
            raise ValueError(f"skirt fix3 failed (rc={rc}); see logs/fix3.log "
                             "and check-fix3.json")
        self.finish("fix3", out)
        return out

    def do_split(self, fixed):
        if self.step_done("split"):
            return self.state["outputs"]["split"]
        self.begin("split")
        split_params, morph_params, diagnostics = derive_face_params(fixed)
        segmented = os.path.join(self.segdir, "segmented.glb")
        split_params.update({"src": os.path.abspath(fixed),
                             "out": segmented, "workdir": self.segdir})
        morph_params.update({
            "segmented_glb": segmented,
            "out_vrm": os.path.join(self.workdir, "morph.vrm"),
            "out_blend": os.path.join(self.workdir, "morph.blend"),
            "workdir": self.segdir,
            "meta_name": f"{self.args.name} (vrm-forge auto pipeline)"})
        save_json(os.path.join(self.workdir, "auto-params.json"),
                  {"diagnostics": diagnostics, "split": split_params,
                   "morph": morph_params})
        save_json(os.path.join(self.workdir, "split_params.json"),
                  split_params)
        save_json(os.path.join(self.workdir, "morph_params.json"),
                  morph_params)
        script = os.path.join(TOOLS_DIR, "segmentation", "split_gen.py")
        rc, _out = self.run("split", [sys.executable, script,
                                      os.path.join(self.workdir,
                                                   "split_params.json")])
        if rc != 0 or not os.path.exists(segmented):
            raise ValueError(f"split failed (rc={rc}); see logs/split.log")
        report = load_json(os.path.join(self.segdir, "split_report.json"), {})
        parts = {k: v.get("tris", 0)
                 for k, v in (report.get("parts") or {}).items()}
        for part in ("eyeA", "eyeB", "mouth"):
            if not 3 <= parts.get(part, 0) <= 600:
                raise ValueError(
                    f"auto split looks wrong: {part}={parts.get(part)} tris "
                    f"(parts={parts}); eye/mouth auto-location is not "
                    "reliable for this model, stopping before morph")
        for part in ("hair", "skirt", "body"):
            if parts.get(part, 0) < 100:
                raise ValueError(
                    f"auto split looks wrong: {part}={parts.get(part)} tris "
                    f"(parts={parts}); stopping before morph")
        self.gate("split", segmented, ref=fixed, workdir=self.segdir)
        self.finish("split", segmented, {"parts": parts,
                                         "diagnostics": diagnostics})
        return segmented

    def do_morph(self, segmented, fixed):
        if self.step_done("morph"):
            return self.state["outputs"]["morph"]
        self.begin("morph")
        params_path = os.path.join(self.workdir, "morph_params.json")
        if not os.path.exists(params_path):
            raise ValueError("morph_params.json missing; re-run split step")
        script = os.path.join(TOOLS_DIR, "segmentation",
                              "morph_export_gen.py")
        rc, out = self.run("morph", [self.args.blender, "-b", "--python",
                                     script, "--", params_path])
        morph_vrm = os.path.join(self.workdir, "morph.vrm")
        if rc != 0 or not os.path.exists(morph_vrm):
            raise ValueError(f"morph/MToon export failed (rc={rc}); "
                             "see logs/morph.log")
        moved = {m.group(1): int(m.group(2)) for m in re.finditer(
            r"(blinkLeft|blinkRight|aa|ih|ou|ee|oh) verts moved: (\d+)",
            out)}
        weak = [k for k in ("blinkLeft", "blinkRight",
                            "aa", "ih", "ou", "ee", "oh")
                if moved.get(k, 0) < 3]
        if weak:
            raise ValueError(
                f"morphs moved too few verts {moved} (weak: {weak}); "
                "auto eye/mouth location is not reliable for this model")
        metrics = self.gate("morph", morph_vrm, ref=fixed)
        self.finish("morph", morph_vrm,
                    {"moved_verts": moved, "metrics": metrics})
        return morph_vrm

    def do_spring(self, fixed):
        if self.step_done("spring"):
            return self.state["outputs"]["spring"]
        self.begin("spring")
        spring = derive_spring_params(fixed, self.segdir)
        diagnostics = spring.pop("_diagnostics", {})
        spring.update({
            "blend_in": os.path.join(self.workdir, "morph.blend"),
            "blend_out": os.path.join(self.workdir, "spring.blend"),
            "out_vrm": os.path.join(self.workdir, "character.vrm"),
            "workdir": self.segdir})
        params_path = os.path.join(self.workdir, "spring_params.json")
        save_json(params_path, spring)
        script = os.path.join(TOOLS_DIR, "segmentation",
                              "spring_bones_gen.py")
        rc, _out = self.run("spring", [self.args.blender, "-b", "--python",
                                       script, "--", params_path])
        vrm = os.path.join(self.workdir, "character.vrm")
        if rc != 0 or not os.path.exists(vrm):
            raise ValueError(f"spring bones failed (rc={rc}); "
                             "see logs/spring.log")
        metrics = self.gate("spring", vrm, ref=fixed)
        self.finish("spring", vrm, {"diagnostics": diagnostics,
                                    "metrics": metrics})
        return vrm

    def do_export(self, vrm, fixed):
        if self.step_done("export"):
            return self.state["outputs"]["export"]
        self.begin("export")
        metrics = self.gate("export", vrm, ref=fixed)
        self.finish("export", vrm, {"metrics": metrics})
        return vrm

    def execute(self):
        step = "generate"
        try:
            if self.args.rigged:
                if not os.path.exists(self.args.rigged):
                    raise ValueError(f"rigged GLB not found: {self.args.rigged}")
                for skipped in ("generate", "decimate", "rig"):
                    if not self.step_done(skipped):
                        self.skip(skipped, self.args.rigged,
                                  "dry run from existing rigged GLB")
                rigged = os.path.abspath(self.args.rigged)
            elif self.args.decimated:
                if not os.path.exists(self.args.decimated):
                    raise ValueError(
                        f"decimated GLB not found: {self.args.decimated}")
                for skipped in ("generate", "decimate"):
                    if not self.step_done(skipped):
                        self.skip(skipped, self.args.decimated,
                                  "from existing decimated GLB")
                step = "rig"
                rigged = self.do_rig(os.path.abspath(self.args.decimated))
            else:
                if not self.args.image or not os.path.exists(self.args.image):
                    raise ValueError(f"image not found: {self.args.image}")
                step = "generate"
                generated = self.do_generate()
                step = "decimate"
                decimated = self.do_decimate(generated)
                if self.args.no_rig:
                    self.state.update({"status": "done",
                                       "current_step": None})
                    self.save()
                    print("PIPELINE DONE (no-rig: generation + local "
                          "decimate only, no VRM)", flush=True)
                    return 0
                step = "rig"
                rigged = self.do_rig(decimated)
            step = "fix3"
            fixed = self.do_fix3(rigged)
            step = "split"
            segmented = self.do_split(fixed)
            step = "morph"
            self.do_morph(segmented, fixed)
            step = "spring"
            vrm = self.do_spring(fixed)
            step = "export"
            self.do_export(vrm, fixed)
        except Exception as exc:  # noqa: BLE001 - recorded in state
            return self.fail(step, str(exc))
        self.state.update({"status": "done", "current_step": None,
                           "finished_at": time.strftime("%Y-%m-%d %H:%M:%S")})
        self.save()
        print(f"PIPELINE DONE vrm={self.state['outputs'].get('export')} "
              f"credits_spent={self.state.get('credits_spent', 0)}",
              flush=True)
        return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workdir", required=True)
    parser.add_argument("--name", default="未命名角色")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--image", help="full-body illustration (paid: 55)")
    group.add_argument("--rigged", help="existing rigged GLB (dry run, 0)")
    group.add_argument("--decimated",
                       help="existing decimated GLB (rig only, 25)")
    parser.add_argument("--no-rig", action="store_true",
                        help="image mode only: generate + local decimate")
    parser.add_argument("--tripo-bin",
                        default=os.path.join(KIT_ROOT, "tripo"),
                        help="directory holding tripo_generate.py / "
                             "tripo_upload_rig.py")
    parser.add_argument("--blender", default=shutil.which("blender")
                        or "blender")
    args = parser.parse_args(argv)
    try:
        pipeline = Pipeline(args)
    except Exception as exc:  # noqa: BLE001
        print(f"PIPELINE FAILED before start: {exc}", file=sys.stderr)
        return 1
    return pipeline.execute()


if __name__ == "__main__":
    raise SystemExit(main())
