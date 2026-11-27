"""Install isolated, cross-platform dependencies and optional local models."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--clip", action="store_true", help="Install and download local CLIP")
    parser.add_argument("--speech", action="store_true", help="Install and download Whisper small")
    parser.add_argument("--enrich", action="store_true", help="Install all experimental local analyzers")
    parser.add_argument("--cuda-index", help="Official PyTorch CUDA wheel index, Windows/Linux only")
    parser.add_argument("--check", action="store_true", help="Check an already installed environment")
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        raise SystemExit("Python 3.10+ required. See references/setup.md.")
    env_dir = ROOT / ".venv"
    python = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    env = os.environ.copy()
    env["HF_HOME"] = str(ROOT / ".models" / "huggingface")
    env["TORCH_HOME"] = str(ROOT / ".models" / "torch")
    env["HF_HUB_DISABLE_TELEMETRY"] = "1"

    def run(command):
        subprocess.run([str(p) for p in command], check=True, env=env)

    def install(*arguments):
        arguments = ("-c", ROOT / "requirements.txt", *arguments)
        uv = shutil.which("uv")
        if uv:
            run([uv, "pip", "install", "--native-tls", "--python", python, *arguments])
        else:
            # Older bundled pip needs an explicit opt-in to the operating system CA store.
            run([python, "-m", "pip", "--use-feature=truststore", "install", *arguments])

    if not args.check:
        if not python.exists():
            venv.EnvBuilder(with_pip=True).create(env_dir)
        install("--upgrade", "pip")
        install("-r", ROOT / "requirements.txt")
        if args.clip or args.enrich:
            torch_args = ["torch>=2.4,<3", "torchvision>=0.19,<1"]
            if args.cuda_index:
                if sys.platform == "darwin":
                    raise SystemExit("CUDA is not supported on macOS.")
                torch_args += ["--index-url", args.cuda_index]
            install(*torch_args)
            install("open-clip-torch>=2.26,<4")
        if args.speech:
            install("faster-whisper>=1.1,<2")
        if args.enrich:
            install("-r", ROOT / "requirements-enrichment.txt")
        frozen = subprocess.check_output([str(python), "-m", "pip", "freeze"], text=True)
        (ROOT / "dependency-lock.txt").write_text(frozen, encoding="utf-8")
    if not python.exists():
        raise SystemExit("Environment missing. Run install.py without --check.")
    run([python, "-m", "pip", "check"])
    run([python, "-c",
         "import av, flask, numpy, scenedetect, cv2, imageio_ffmpeg, subprocess;"
         "p=imageio_ffmpeg.get_ffmpeg_exe();"
         "print('FFmpeg:',p);subprocess.run([p,'-version'],check=True,stdout=subprocess.DEVNULL);"
         "print('Core dependencies OK')"])
    if args.clip or args.enrich:
        run([python, ROOT / "scripts" / "analyze.py", "--download-clip"])
    if args.enrich:
        run([python, ROOT / "scripts" / "enrich.py", "--download-models"])
    if args.speech:
        run([python, "-c",
             "import os,truststore;truststore.inject_into_ssl();"
             "from faster_whisper import WhisperModel;"
             "WhisperModel('small',device='cpu',compute_type='int8',"
             "download_root=os.path.join(os.environ['HF_HOME'],'whisper'));"
             "print('Whisper small downloaded')"])
    print("Ready:", python)


if __name__ == "__main__":
    main()
