"""构建独立 Windows Python 运行时。只复制明确允许的源码，不读取个人配置。"""
import argparse
import hashlib
import io
import json
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

VERSION = "3.13.16"
SHA256 = "97dae5274cc54867065e8d5a3226e48c35017ed332a0fdb0e27d5b5821961297"
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.python_dependencies import atlas_ref, export_runtime

ATLAS_REF = atlas_ref(ROOT)


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def write_sitecustomize(site):
    (site / 'sitecustomize.py').write_text('from desk_companion.bootstrap.account_bootstrap import initialize_runtime\ninitialize_runtime(only_marked=True)\nfrom desk_companion.infrastructure.runtime_extensions import activate\nactivate()\n',encoding='utf-8')


def export_atlas(source, destination):
    """Export only the pinned, committed source; shared by build and offline QA."""
    archive = subprocess.check_output(["git", "-C", str(source), "archive", "--format=zip", ATLAS_REF, "atlas", "LICENSE", "THIRD_PARTY_NOTICES.md"])
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        for name in package.namelist():
            if name.startswith('atlas/'):
                package.extract(name, destination)
        notices = Path(destination) / 'atlas/licenses'
        notices.mkdir(parents=True, exist_ok=True)
        (notices / 'Atlas-MIT.txt').write_bytes(package.read('LICENSE'))
        (notices / 'THIRD_PARTY_NOTICES.md').write_bytes(package.read('THIRD_PARTY_NOTICES.md'))
    return subprocess.check_output(["git", "-C", str(source), "rev-parse", ATLAS_REF], text=True).strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--atlas", type=Path, required=True)
    parser.add_argument("--skills",type=Path,required=True,help="tebb-skills checkout containing the pinned commit")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--python-zip", type=Path)
    args = parser.parse_args()
    # Validate both the project lock and its generated export before creating output.
    requirements = export_runtime(check=True)
    output = args.output.resolve()
    if output.exists():
        raise RuntimeError(f"输出目录已存在：{output}。请使用一个新目录。")
    archive = args.python_zip.read_bytes() if args.python_zip else urllib.request.urlopen(
        f"https://www.python.org/ftp/python/{VERSION}/python-{VERSION}-embed-amd64.zip", timeout=60
    ).read()
    if hashlib.sha256(archive).hexdigest() != SHA256:
        raise RuntimeError("Python 下载文件的 SHA256 不符。")
    runtime = output / "runtime"
    runtime.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        package.extractall(runtime)
    (runtime / "python313._pth").write_text(
        "python313.zip\n.\nLib/site-packages\nLib/site-packages/win32\nLib/site-packages/win32/lib\nLib/site-packages/Pythonwin\nimport site\n", encoding="utf-8"
    )
    # uv belongs to the build host. Bundled pip still owns opt-in user extensions.
    run("uv", "pip", "install", "--python", str(runtime / "python.exe"),
        "--require-hashes", "--no-build-isolation", "-r", str(requirements))
    site = runtime / "Lib/site-packages"
    # pywin32 的 DLL 必须在独立解释器的 DLL 搜索目录中。
    for dll in (site / "pywin32_system32").glob("*.dll"):
        shutil.copy2(dll, runtime / dll.name)
    shutil.copytree(ROOT / "desk_companion", site / "desk_companion",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.log", "*.ready", "node_modules"))
    # The shipped chat worker must run independently of the user's PATH.
    worker = site / 'desk_companion/pi_runtime'
    node_zip = urllib.request.urlopen(
        'https://nodejs.org/dist/v24.22.3/node-v24.22.3-win-x64.zip', timeout=120
    ).read()
    if hashlib.sha256(node_zip).hexdigest() != 'e612af99f626ab415ea225af6bce5c971feb448cb5cae250bb1c3fa50c5f7d9f':
        raise RuntimeError('Node 运行时归档校验失败。')
    with zipfile.ZipFile(io.BytesIO(node_zip)) as node_archive:
        prefix = 'node-v24.22.3-win-x64/'
        for name, destination in [('node.exe', 'node.exe'), ('LICENSE', 'NODE-LICENSE')]:
            (worker / destination).write_bytes(node_archive.read(prefix + name))
        import tempfile
        with tempfile.TemporaryDirectory() as npm_home:
            for member in node_archive.namelist():
                if member.startswith(prefix + 'node_modules/npm/'):
                    node_archive.extract(member, npm_home)
            npm_cli = Path(npm_home) / prefix / 'node_modules/npm/bin/npm-cli.js'
            run(str(worker / 'node.exe'), str(npm_cli), 'ci', '--ignore-scripts',
                '--omit=dev', '--no-audit', '--no-fund', cwd=worker)
    if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
    from scripts.skill_snapshot import export_snapshot
    skills=export_snapshot(args.skills,site/'skills')
    ref = export_atlas(args.atlas, site)
    provenance = {"python": VERSION, "python_sha256": SHA256, "atlas_commit": ref,"skills_repository":skills['repository'],"skills_commit":skills['commit']}
    provenance.update(uv=subprocess.check_output(['uv', '--version'], text=True).strip(),
                      uv_lock_sha256=hashlib.sha256((ROOT/'uv.lock').read_bytes()).hexdigest(),
                      runtime_requirements_sha256=hashlib.sha256(requirements.read_bytes()).hexdigest())
    (output / "runtime-provenance.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    run(str(runtime / "python.exe"), "-c", "from desk_companion.local_api.host import HeadlessApp; from atlas.llm.base import LLM; print('runtime imports OK')")
    lock = subprocess.check_output([str(runtime / "python.exe"), "-m", "pip", "freeze", "--all"], text=True)
    (output / "runtime-packages.txt").write_text(lock, encoding="utf-8")
    # Source interpreters are unchanged. Only the packaged interpreter activates
    # a compatible, explicitly installed user extension generation at startup.
    write_sitecustomize(site)
    print(output)


if __name__ == "__main__":
    main()
