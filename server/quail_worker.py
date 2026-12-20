"""Private Modal class. Deploy only this module, with no workspace or trace files."""

import os
import modal

APP = os.getenv("ENGINE_MODAL_APP","commons-engine-quail")
app = modal.App(APP)
image = (
    modal.Image.from_registry(
        "nvcr.io/nvidia/cuda:13.0.1-devel-ubuntu24.04", add_python="3.12"
    )
    .entrypoint([])
    .uv_pip_install("quail-engine==0.2.0")
    # Backport fsdatalab/quail#325 to the pinned wheel. Fail on source drift.
    .run_commands("""python - <<'PYFIX'
import pathlib, sysconfig
p = pathlib.Path(sysconfig.get_paths()["purelib"]) / "quail/backends/quail/executor/gdn.py"
src = p.read_text()
old = "q, k, v, g, beta, state, cu_seqlens, output_final_state,"
line = "return _flashinfer_delta_rule(" + chr(10) + "            " + old
assert src.count(line) == 1
p.write_text(src.replace(line, line.replace("cu_seqlens,", "cu_seqlens.long(),")))
PYFIX""")
    .env(
        {
            "HF_HOME": "/cache/hf",
            "TORCH_EXTENSIONS_DIR": "/cache/extensions",
            "TRITON_CACHE_DIR": "/cache/triton",
        }
    )
)
cache = modal.Volume.from_name(APP+"-cache", create_if_missing=True)


def read_sample(payload):
    import pyarrow as pa

    table = pa.ipc.open_stream(payload).read_all()
    if table.column_names != ["id", "content"]:
        raise ValueError("Invalid sample")
    return table


@app.cls(
    image=image,
    gpu="H100!",
    memory=32768,
    volumes={"/cache": cache},
    min_containers=0,
    max_containers=1,
    scaledown_window=60,
    retries=0,
    timeout=600,
    startup_timeout=900,
)
class Engine:
    model: str = modal.parameter(default="qwen3.8-27b-fp8")

    @modal.enter()
    def boot(self):
        from pathlib import Path

        # Keep upstream cache paths stable for compiled libraries with embedded paths.
        for name in ("flashinfer", "quail", "vllm"):
            target = Path("/cache/compiled") / name
            target.mkdir(parents=True, exist_ok=True)
            link = Path.home() / ".cache" / name
            link.parent.mkdir(exist_ok=True)
            if not link.exists():
                link.symlink_to(target, target_is_directory=True)
        import quail

        if self.model not in {"qwen3.8-27b-fp8", "qwen3-4b-fp8"}:
            raise ValueError("Unsupported model")
        self.config = quail.EngineConfig(model=self.model, device="h100-sxm")

    @modal.method()
    def run(self, payload: bytes, sql: str, plan_only: bool = False):
        import time

        import quail

        start = time.monotonic()
        table = read_sample(payload)
        with quail.Session(self.config) as session:
            session.register("sample", table, id_col="id")
            query = session.sql(sql, dialect="snowflake")
            response = {
                "model": self.model,
                "plan": str(query.explain()),
                "rows": len(table),
            }
            if not plan_only:
                result = query.run()
                response["matches"] = result.collect().to_pylist()
                report = result.report
                response["metrics"] = (
                    {
                        k: v
                        for k, v in report.items()
                        if isinstance(v, (int, float, str, bool))
                    }
                    if hasattr(report, "items")
                    else str(report)
                )
            response["worker_seconds"] = time.monotonic() - start
            return response
