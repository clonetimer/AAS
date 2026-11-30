"""Build self-contained Windows x64 diagnostic-only AAS portable media.

Network is a build-side concern only. Official CPython archive is pinned to the
published Windows release manifest SHA-256. Wheels are resolved from the exact
lock then installed from local files with --no-index/--require-hashes. The
result includes the existing AAS server/GUI, not another application.
"""
from __future__ import annotations
import argparse,hashlib,json,os,shutil,subprocess,sys,tempfile,urllib.request,zipfile
from email.parser import BytesParser
from pathlib import Path
from scripts.prepare_diagnostic_design_runtime import prepare
from scripts.server import diagnostic_active_discovery as discovery
from scripts.server import diagnostic_workbench_autogen as mechanism
from scripts import verify_diagnostic_portable as portable
from scripts.build_windows_offline_package import normalize_distribution,parse_lock,validate_wheelhouse,sha256_file

PYTHON_URL="https://www.python.org/ftp/python/3.11.9/python-3.11.9-embeddable-amd64.zip"
PYTHON_SHA="33b448f95fecb7c6f802157dbd5e6b40a2ad9bfc8b95ca634a06ba4073ad1ac0"
SOURCE_TOP={"core","scripts","detectors","evaluator","runner","src","utils","web","configs","licenses","native_plugins"}
ROOT_FILES={portable.GUIDE,"config.yaml","README.md","requirements.txt","requirements-diagnostic-design-runtime.txt","requirements-diagnostic-portable-lock.txt"}
DENIED_NAMES={".aas_admin.json",".aas-service.json",".aas-install.json",".env"}
DENIED_EXT={".db",".sqlite",".sqlite3",".pkl",".pickle",".joblib",".pt",".pth",".onnx",".zip",".whl",".log",".pyc",".pyo",".bak",".dll",".exe"}

def git(*args,cwd):
    return subprocess.check_output(["git","-C",str(cwd),*args])

def source_files(source,destination,commit):
    records=git("ls-tree","-rz","--full-tree",commit,cwd=source).split(b"\0")
    count=0
    for record in records:
        if not record:continue
        meta,raw=record.split(b"\t",1);mode,kind,blob=meta.decode().split()
        name=raw.decode("utf-8");rel=Path(name)
        if not (rel.parts[0] in SOURCE_TOP or name in ROOT_FILES or name.startswith("datasets/templates/") or name=="datasets/README.md"):continue
        if kind!="blob" or mode not in ("100644","100755") or rel.name in DENIED_NAMES or rel.suffix.lower() in DENIED_EXT or any(p.startswith(".") and p!=".aas_plugin_installations.json" for p in rel.parts):continue
        p=destination/rel;p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(git("cat-file","blob",blob,cwd=source));count+=1
    return count

def prune_bytecode(root):
    # pip/wheel contents or import hooks may contain caches even with -B.
    # They are not delivery inputs. Remove before manifest and after preflight.
    for p in sorted(root.rglob('__pycache__'),key=lambda x:len(x.parts),reverse=True):
        if p.is_dir():shutil.rmtree(p)
    for p in root.rglob('*'):
        if p.is_file() and p.suffix.lower() in ('.pyc','.pyo'):p.unlink()

def delivery_roster(root):
    files=[p for p in root.rglob('*') if p.is_file()]
    seen=set();result={}
    for p in sorted(files):
        rel=p.relative_to(root).as_posix()
        if p.is_symlink() or rel.casefold() in seen or '__pycache__' in p.parts or p.suffix.lower() in ('.pyc','.pyo'):
            raise ValueError("invalid delivery file: "+rel)
        seen.add(rel.casefold());result[rel]=p
    return result

def prepare_project_providers(root, autogen_checkout, mechanism_checkout, dor_checkout):
    runtime = root/"runtime"
    prepare(autogen_checkout, dor_checkout, runtime/"diagnostic_design")
    discovery.prepare(dor_checkout, runtime/"diagnostic_discovery")
    mechanism.prepare(mechanism_checkout, runtime/"diagnostic_mechanism_design")
    portable.verify_providers(root)


def prepare_project_example(root):
    # Preserve every sample (including its precision, order and line endings).
    # Only the two column aliases differ from the existing synthetic exercise.
    raw = (root/"web/visualization/diagnostic-design-example.csv").read_bytes()
    header, newline, records = raw.partition(b"\n")
    if header.rstrip(b"\r") != b"time_s,rw_speed,rw_temp,mode,label" or not records:
        raise ValueError("unexpected synthetic telemetry example header or missing records")
    destination = root/"examples/project-telemetry.csv"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(header.replace(b"rw_speed,rw_temp", b"command_u,response_y") + newline + records)


GUIDE_TEXT = r"""AAS 诊断项目 Windows 离线便携版 P4

1. 完整解压 ZIP 到新的本机可写目录，打开其中的 AAS 文件夹。保留原来的安装目录。
2. 首次启动前可双击「验证完整性.cmd」。从旧版迁移时，请先停止两套服务，在新目录首次启动前运行 Migrate-Projects.cmd，选择原 AAS 文件夹。
3. 双击 Start-AAS.cmd，在浏览器创建本机管理员账号并登录「机理诊断规划」。可保存设备和资料草稿、审核机理、预检回放、运行 DOR 离线规划、编译 autogen 设计需求。
4. 合成练习可从工作台载入合成执行器，审核竞争机理，按需使用内置合成回放。生成需求后保存项目并交接到异常检测，选用 examples/project-telemetry.csv 完成开发验证，将报告写回当前项目。示例仅用于学习，源自原有合成练习的同一批数值样本。
5. 双击 Stop-AAS.cmd 停止服务。再次从同一目录启动可继续已保存的项目。项目 JSON 包含已授权设备原文和当前回执，交付前请核对接收范围。
6. 逐项操作、数据位置、备份迁移、故障排查与人工验收请见 docs\P1C_PRODUCT_R1_P4_WINDOWS.md。

适用 Windows x64，需已安装浏览器。压缩包含固定版本 Python 3.11.9、依赖和三组本地算法组件，目标机无需另装 Python 或联网安装。系统可能需要 VC++ 运行库。此版本供地面离线研究试用；软件流程验证与独立设备效果验证分开记录。
"""


def build(source,autogen,dor,output,*,autogen_mechanism):
    if os.name!="nt" or sys.version_info[:2]!=(3,11):raise ValueError("Windows CPython 3.11 build host required")
    source=Path(source).resolve();output=Path(output).resolve()
    if output.exists():raise FileExistsError(output)
    commit=git("rev-parse","HEAD",cwd=source).decode().strip()
    with tempfile.TemporaryDirectory(prefix="aas-portable-build-") as td:
        tmp=Path(td);root=tmp/"AAS";root.mkdir()
        count=source_files(source,root,commit)
        lock=root/"requirements-diagnostic-portable-lock.txt"
        required=dict(parse_lock(lock))
        python_zip=tmp/"python.zip"
        with urllib.request.urlopen(PYTHON_URL,timeout=90) as r,python_zip.open("wb") as f:shutil.copyfileobj(r,f)
        if sha256_file(python_zip)!=PYTHON_SHA:raise ValueError("official CPython archive SHA-256 mismatch")
        runtime=root/".python311";runtime.mkdir()
        with zipfile.ZipFile(python_zip) as z:
            if z.testzip():raise ValueError("runtime ZIP CRC")
            for member in z.infolist():
                path=runtime/member.filename
                if runtime.resolve() not in path.resolve().parents or member.filename.startswith(("/","\\")):raise ValueError("runtime path traversal")
            z.extractall(runtime)
        (runtime/"python311._pth").write_text("python311.zip\n.\nLib/site-packages\n..\nimport site\n",encoding="ascii")
        wheelhouse=tmp/"wheels";wheelhouse.mkdir()
        subprocess.check_call([sys.executable,"-m","pip","download","--disable-pip-version-check","--only-binary=:all:","--no-deps","--index-url","https://pypi.org/simple","-r",str(lock),"-d",str(wheelhouse)])
        validate_wheelhouse(lock,wheelhouse)
        receipt={};hash_lock=[]
        for wheel in sorted(wheelhouse.glob("*.whl")):
            with zipfile.ZipFile(wheel) as z:
                info=BytesParser().parsebytes(z.read(next(n for n in z.namelist() if n.endswith(".dist-info/METADATA"))))
            name=normalize_distribution(info["Name"]);ver=info["Version"];digest=sha256_file(wheel)
            receipt[wheel.name]={"distribution":name,"version":ver,"sha256":digest,"bytes":wheel.stat().st_size}
            hash_lock.append(name+"=="+ver+" --hash=sha256:"+digest)
        locked=tmp/"requirements-hashed.txt";locked.write_text("\n".join(hash_lock)+"\n",encoding="ascii")
        site=runtime/"Lib/site-packages";site.mkdir(parents=True)
        env=dict(os.environ);env["PIP_NO_INDEX"]="1";env["PIP_DISABLE_PIP_VERSION_CHECK"]="1";env["PIP_CONFIG_FILE"]=os.devnull
        subprocess.check_call([sys.executable,"-m","pip","install","--no-index","--find-links",str(wheelhouse),"--require-hashes","--no-deps","--no-compile","--target",str(site),"-r",str(locked)],env=env)
        # Generated command wrappers reference the builder interpreter; users use
        # Start-AAS.cmd and bundled python only, never those wrappers.
        for p in (site/"bin",site/"Scripts"):
            if p.exists():shutil.rmtree(p)
        prepare_project_providers(root, autogen, autogen_mechanism, dor)
        prepare_project_example(root)
        for name in ("Start-AAS.ps1","Start-AAS.cmd","Stop-AAS.ps1","Stop-AAS.cmd","Migrate-Projects.cmd"):
            p=root/name;p.write_bytes(git("show",commit+":deploy/windows/"+name,cwd=source))
        (root/"验证完整性.cmd").write_bytes(b'@echo off\r\n"%~dp0.python311\\python.exe" -B "%~dp0scripts\\verify_diagnostic_portable.py"\r\nset RC=%ERRORLEVEL%\r\nif not "%RC%"=="0" echo Verification failed.\r\npause\r\nexit /b %RC%\r\n')
        (root/"使用说明.txt").write_text(GUIDE_TEXT, encoding="utf-8-sig")
        provenance = {"python_url": PYTHON_URL, "python_sha256": PYTHON_SHA, "wheel_hashes": receipt,
                      "source_commit": commit, "provider_commits": portable.PROVIDER_COMMITS,
                      "provider_blobs": portable.PROVIDER_BLOBS}
        (root/"runtime/provenance.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
        prune_bytecode(root)
        roster=delivery_roster(root)
        marker = {"schema": portable.SCHEMA, "product_name": portable.PRODUCT_NAME,
                  "product_version": portable.PRODUCT_VERSION, "scope": portable.SCOPE, "source_commit": commit,
                  "provider_commits": portable.PROVIDER_COMMITS, "packages": required,
                  "entries": {name: {"sha256": sha256_file(p), "bytes": p.stat().st_size} for name, p in roster.items()}}
        (root/"portable-diagnostic.json").write_text(json.dumps(marker,ensure_ascii=False,indent=2),encoding="utf-8")
        exe=runtime/"python.exe"
        subprocess.check_call([str(exe),"-B","-m","pip","check"],cwd=root,env=env)
        subprocess.check_call([str(exe),"-B",str(root/"scripts/verify_diagnostic_portable.py")],cwd=root,env=env)
        # Recheck the exact roster after preflight, including non-cache changes.
        prune_bytecode(root)
        actual_roster=delivery_roster(root)
        expected_names=set(marker["entries"])|{"portable-diagnostic.json"}
        if set(actual_roster)!=expected_names:
            raise ValueError("portable preflight changed file roster: missing="+repr(sorted(expected_names-set(actual_roster))[:20])+" extra="+repr(sorted(set(actual_roster)-expected_names)[:20]))
        output.parent.mkdir(parents=True,exist_ok=True)
        with zipfile.ZipFile(output,"w",zipfile.ZIP_DEFLATED,compresslevel=6,allowZip64=True) as z:
            for name,p in actual_roster.items():z.write(p,"AAS/"+name)
        with zipfile.ZipFile(output) as z:
            if z.testzip():raise ValueError("portable output CRC failure")
            actual={n[4:] for n in z.namelist() if not n.endswith("/")}
            if actual!=expected_names:raise ValueError("portable output roster mismatch: missing="+repr(sorted(expected_names-actual)[:20])+" extra="+repr(sorted(actual-expected_names)[:20]))
            for name,m in marker["entries"].items():
                h=hashlib.sha256()
                with z.open("AAS/"+name) as stream:
                    for block in iter(lambda:stream.read(1024*1024),b""):h.update(block)
                if h.hexdigest()!=m["sha256"] or z.getinfo("AAS/"+name).file_size!=m["bytes"]:raise ValueError("portable output hash mismatch")
    return {"status":"BUILT","source_commit":commit,"bytes":output.stat().st_size,"sha256":sha256_file(output),"source_files":count,"manifest_entries":len(marker["entries"]),"wheel_count":len(receipt),"scope":portable.SCOPE,"product_name":portable.PRODUCT_NAME,"product_version":portable.PRODUCT_VERSION,"provider_commits":portable.PROVIDER_COMMITS}

def main():
    p=argparse.ArgumentParser();p.add_argument("--source",required=True);p.add_argument("--autogen",required=True);p.add_argument("--autogen-mechanism",required=True);p.add_argument("--dor",required=True);p.add_argument("--out",required=True);p.add_argument("--receipt",required=True)
    a=p.parse_args();r=build(a.source,a.autogen,a.dor,a.out,autogen_mechanism=a.autogen_mechanism);Path(a.receipt).write_text(json.dumps(r,indent=2),encoding="utf-8");print(json.dumps(r))
if __name__=="__main__":main()
