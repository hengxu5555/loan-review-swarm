"""Start a local workbench, generate demo inputs if absent, stop child processes on exit."""

import os
import signal
import subprocess
import sys
from contextlib import suppress
from pathlib import Path

from loguru import logger


def _stop(signum: int, frame: object) -> None:
    raise KeyboardInterrupt


def main() -> None:
    root = Path(__file__).resolve().parents[3]
    os.chdir(root)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root / "src") + os.pathsep + str(root)
    # This is a demo bank parameter, not a regulatory threshold.
    from loanreview.config import Settings

    configured = Settings()
    env.setdefault("ENTRUSTED_PAYMENT_THRESHOLD", str(configured.entrusted_payment_threshold or 500000))
    env.setdefault("ORCHESTRATION_MODE", "pipeline")
    if "demo_seal_detection" not in configured.model_fields_set:
        env.setdefault("DEMO_SEAL_DETECTION", "true")
    local_tessdata = root / "var" / "tessdata"
    if "ocr_backend" not in configured.model_fields_set and (local_tessdata / "chi_sim.traineddata").is_file():
        env.setdefault("OCR_BACKEND", "tesseract")
        env.setdefault("OCR_LANGUAGE", "chi_sim")
        env.setdefault("OCR_TESSDATA_DIR", str(local_tessdata))
    if not (root / "data/dev/dev-001/docs").exists():
        subprocess.run(
            [sys.executable, "-m", "datagen.generate", "--out", "data", "--split", "dev"], env=env, check=True
        )
    if not (root / "web/node_modules").exists():
        subprocess.run(["npm", "ci"], cwd=root / "web", check=True)
    processes = []
    signal.signal(signal.SIGTERM, _stop)
    try:
        processes.append(
            subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "loanreview.api.app:app", "--host", "127.0.0.1", "--port", "8000"],
                env=env,
                start_new_session=True,
            )
        )
        processes.append(
            subprocess.Popen(
                ["npm", "run", "dev", "--", "--port", "5173", "--strictPort"],
                cwd=root / "web",
                env=env,
                start_new_session=True,
            )
        )
        logger.info("本地工作台：http://127.0.0.1:5173；API文档：http://127.0.0.1:8000/docs")
        logger.info("仅模拟数据。样例签章只检测可见性；模型和OCR以本地配置为准。Ctrl+C停止。")
        while all(p.poll() is None for p in processes):
            try:
                processes[0].wait(timeout=1)
            except subprocess.TimeoutExpired:
                continue
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()


if __name__ == "__main__":
    main()
