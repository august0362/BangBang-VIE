#!/usr/bin/env python3
"""Deploy Bang Bang VIE bằng một lệnh: asset (CDN R2 + server) rồi tới code game.

    python tools/deploy.py --check              # chỉ xem có gì cần đưa lên, không ghi gì
    python tools/deploy.py --yes -m "nội dung"  # làm hết, không hỏi
    python tools/deploy.py --setup-cdn          # nhập khoá R2 (một lần trên mỗi máy)

Thứ tự: kiểm tra -> test -> đẩy CDN -> chép asset lên server -> commit + push ->
server tự cập nhật (có backup DB và code) -> kiểm tra lại bản đang chạy.
Mọi điều kiện chặn đều được xét trước khi ghi bất cứ thứ gì.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import getpass
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import art  # noqa: E402
import deploy_assets_r2 as r2  # noqa: E402
import sync_assets as sync  # noqa: E402
from r2_client import R2Runner  # noqa: E402

BRANCH = "main"
PUBLIC = "https://august.tail451544.ts.net/bangbang-vie"
MANIFEST = ROOT / "runtime" / "asset-manifest"
CDN_ENV = Path.home() / ".bangbang-vie" / "r2.env"
CDN_KEYS = ("BB_R2_ENDPOINT", "BB_R2_BUCKET", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")
# Phải trùng các --exclude trong deployment/autoupdate/bangbang-vie-update.
KEPT_ON_SERVER = (
    "config/server_profile.json", "config/admin_remote.json", "server/admin_server.py",
    "server/admin_buff_launcher.py", "server/bangbang/network/admin_control_server.py",
    "server/bangbang/network/admin_ssh.py", "server/bangbang/application/admin_buff_launcher.py",
    "client/admin/", "tools/remote_admin.py")
TESTED = ROOT / "runtime" / "deploy-tested.json"
TESTED_SECONDS = 2 * 3600
STARTED = time.time()
SHIPPED = ("server", "client", "tools", "tests", "deployment", "config")
SECRET_NAME = re.compile(r"(^|/)(\.env.*|.*\.(key|pem|pfx|env)|id_rsa.*|credentials.*)$", re.I)


class Stop(Exception):
    """Lý do dừng, hiện cho người dùng."""


def step(text: str) -> None:
    print(f"\n== {text}  [{int(time.time() - STARTED)}s]", flush=True)


def run(cmd: list[str], *, check: bool = True, data: bytes | None = None, cwd: Path = ROOT) -> str:
    done = subprocess.run(cmd, cwd=cwd, input=data, capture_output=True)
    if check and done.returncode:
        text = (done.stderr or done.stdout).decode("utf-8", "replace").strip()
        raise Stop(f"Lệnh lỗi: {' '.join(cmd[:4])}…\n{text[-1500:]}")
    return done.stdout.decode("utf-8", "replace")


def git(*args: str, check: bool = True) -> str:
    return run(["git", "-c", "core.quotepath=off", *args], check=check).rstrip("\n")


def host(cmd: str, data: bytes | None = None) -> str:
    return run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", sync.HOST, cmd], data=data)


def in_game(script: str) -> str:
    """Chạy một đoạn Python trong container của game."""
    return host(f"sudo -n incus exec {sync.CT} -- python3 -I -", script.encode())


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "deploy-check", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


# -- khoá CDN ----------------------------------------------------------------
def cdn_config() -> dict[str, str] | None:
    values = {k: os.environ.get(k, "") for k in CDN_KEYS}
    if CDN_ENV.is_file():
        for line in CDN_ENV.read_text(encoding="utf-8").splitlines():
            name, eq, value = line.partition("=")
            if eq and name.strip() in values and not values[name.strip()]:
                values[name.strip()] = value.strip()
    return values if all(values.values()) else None


def cdn_runner(cfg: dict[str, str]) -> R2Runner:
    return R2Runner(cfg["BB_R2_ENDPOINT"], cfg["AWS_ACCESS_KEY_ID"], cfg["AWS_SECRET_ACCESS_KEY"])


def setup_cdn() -> None:
    print("Lấy ở Cloudflare > R2 > Manage API Tokens, quyền Object Read & Write cho đúng bucket của game.")
    print(f"Khoá chỉ lưu trên máy này: {CDN_ENV}\n")
    cfg = {"BB_R2_ENDPOINT": input("S3 endpoint (https://….r2.cloudflarestorage.com): ").strip().rstrip("/"),
           "BB_R2_BUCKET": input("Tên bucket: ").strip(),
           "AWS_ACCESS_KEY_ID": input("Access Key ID: ").strip(),
           "AWS_SECRET_ACCESS_KEY": getpass.getpass("Secret Access Key (không hiện khi gõ): ").strip()}
    if not all(cfg.values()):
        raise Stop("Chưa nhập đủ 4 mục.")
    runner = cdn_runner(cfg)
    status, _, text = runner.request("HEAD", cfg["BB_R2_BUCKET"], "assets/manifest.json")
    if status != 200:
        raise Stop(f"Không đọc được danh mục asset trong bucket (HTTP {status} {text}). Kiểm tra lại 4 mục trên.")
    status, _, text = runner.request("PUT", cfg["BB_R2_BUCKET"], "deploy-check/ok.txt", b"ok",
                                     {"content-type": "text/plain"})
    if status != 200:
        raise Stop(f"Khoá đọc được nhưng không ghi được (HTTP {status}). Cần quyền Object Read & Write.")
    CDN_ENV.parent.mkdir(parents=True, exist_ok=True)
    CDN_ENV.write_text("".join(f"{k}={v}\n" for k, v in cfg.items()), encoding="utf-8")
    print("\nXong: đọc và ghi CDN đều được. Từ giờ deploy sẽ tự đẩy asset lên CDN.")


# -- kiểm tra ----------------------------------------------------------------
def check_drift(commit: str) -> None:
    """Server có file sửa tay, khác bản đã deploy thì dừng để khỏi ghi đè mất."""
    want = {}
    for line in git("ls-tree", "-r", commit, "--", *SHIPPED).splitlines():
        meta, path = line.split("\t", 1)
        if not path.startswith(KEPT_ON_SERVER):
            want[path] = meta.split()[2]
    script = ("import hashlib,json,os\n"
              f"want=json.loads({json.dumps(json.dumps(want))})\nbad=[]\n"
              "for p,h in want.items():\n"
              f"    q=os.path.join({sync.APP!r},p)\n"
              "    d=open(q,'rb').read() if os.path.isfile(q) else None\n"
              "    if d is None or hashlib.sha1(b'blob %d\\0'%len(d)+d).hexdigest()!=h: bad.append(p)\n"
              "print(json.dumps(bad))\n")
    bad = json.loads(in_game(script))
    if bad:
        raise Stop("Server có file khác với bản đã deploy (ai đó sửa trực tiếp trên server). "
                   "Deploy sẽ ghi đè mất, nên mình dừng. Đưa các sửa đổi này vào project trước:\n  "
                   + "\n  ".join(bad[:30]) + (f"\n  … tổng {len(bad)} file" if len(bad) > 30 else "")
                   + "\nNếu chắc chắn bỏ được thì chạy lại với --overwrite-server.")


def check_syntax(files: list[str]) -> None:
    for rel in files:
        path = ROOT / rel
        if not path.is_file():
            continue
        if rel.endswith(".py"):
            try:
                compile(path.read_bytes(), rel, "exec")
            except SyntaxError as exc:
                raise Stop(f"Lỗi cú pháp {rel}:{exc.lineno}: {exc.msg}") from exc
        elif rel.startswith("client/dist/") and rel.endswith(".js"):
            run(["node", "--input-type=module", "--check"], data=path.read_bytes())


SLOW_TESTS = ("test_kakashi_copied_ult.py", "test_kakashi_two_uses.py")  # chạy trước, mỗi lớp một tiến trình


def run_tests() -> None:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8",
           "PYTHONPATH": str(ROOT), "BB_NO_PAUSE": "1"}
    jobs = {}
    for name in SLOW_TESTS:
        path = ROOT / "tools" / name
        for case in re.findall(r"^class (\w+Test)\(", path.read_text("utf-8"), re.M) if path.exists() else ():
            jobs[f"{name} {case}"] = [sys.executable, "-X", "utf8", str(path), case]
    for path in sorted([*(ROOT / "tools").glob("test_*.py"), *(ROOT / "tests").glob("test_*.py")]):
        if any(job.startswith(path.name + " ") for job in jobs):
            continue
        cmd = [sys.executable, "-X", "utf8", str(path)]
        if path.stem == "test_asset_delivery":
            cmd.append("DeliveryTests")  # NginxPolicyTests mô tả cấu hình nginx cũ
        jobs[path.name] = cmd
    jobs["tests/*.mjs"] = ["node", "--test", *map(str, sorted((ROOT / "tests").glob("*.mjs")))]

    def one(item):
        name, cmd = item
        try:
            done = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=300)
        except subprocess.TimeoutExpired:
            return name, "fail", "quá 300 giây"
        text = (done.stdout + done.stderr).decode("utf-8", "replace")
        missing = sorted(set(re.findall(r"No module named '([\w.]+)'", text)))
        if done.returncode and missing and not any((ROOT / m.split(".")[0]).exists() for m in missing):
            return name, "skip", "máy này thiếu " + ", ".join(missing)
        return name, "fail" if done.returncode else "ok", text[-1500:]

    with cf.ThreadPoolExecutor(5) as pool:
        results = list(pool.map(one, jobs.items()))
    failed = [r for r in results if r[1] == "fail"]
    print(f"Đạt {sum(r[1] == 'ok' for r in results)}/{len(results)} bộ test")
    for name, state, text in results:
        if state == "skip":
            print(f"  bỏ qua {name}: {text}")
    if failed:
        print("Bộ test hỏng: " + ", ".join(r[0] for r in failed))
        raise Stop("Test hỏng, chưa đưa gì lên:\n" + "\n".join(f"--- {n}\n{t}" for n, _, t in failed))


def code_state() -> dict[str, str]:
    """Dấu vết của mọi file code chưa commit, để biết code có đổi giữa chừng không."""
    names = {*git("diff", "--name-only", "--no-renames", "HEAD").splitlines(),
             *git("ls-files", "--others", "--exclude-standard").splitlines()}
    state = {"HEAD": git("rev-parse", "HEAD")}
    for name in sorted(names):
        path = ROOT / name
        state[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "đã xoá"
    return state


def ensure_unchanged(before: dict[str, str], progress: str) -> None:
    now = code_state()
    moved = sorted(n for n in {*before, *now} if before.get(n) != now.get(n))
    if moved:
        raise Stop("Code bị sửa trong lúc đang deploy (có cửa sổ khác đang làm trong thư mục này?). " + progress
                   + "Chờ bên đó xong rồi deploy lại.\n  " + "\n  ".join(moved[:20]))


def ensure_assets_unchanged(before: dict[str, str]) -> None:
    now = sync.local_hashes()
    moved = sorted(n for n in {*before, *now} if before.get(n) != now.get(n))
    if moved:
        raise Stop("File trong assets/ bị sửa trong lúc đang deploy (có cửa sổ khác đang làm trong thư mục này?). "
                   "Chưa đưa gì lên. Chờ bên đó xong rồi deploy lại.\n  " + "\n  ".join(moved[:20]))


def recently_tested(key: str) -> bool:
    try:
        saved = json.loads(TESTED.read_text("utf-8"))
        return saved["key"] == key and 0 <= time.time() - saved["at"] < TESTED_SECONDS
    except (OSError, ValueError, KeyError, TypeError):
        return False


def remember_tested(key: str) -> None:
    TESTED.parent.mkdir(parents=True, exist_ok=True)
    TESTED.write_text(json.dumps({"key": key, "at": time.time()}), encoding="utf-8")


def build_manifest(out: Path) -> str:
    text = run([sys.executable, "-X", "utf8", "-B", "tools/build_asset_manifest.py",
                "--verify-hashes", "--out", str(out)], check=False)
    try:
        report = json.loads(text.strip().splitlines()[-1])
    except (IndexError, ValueError) as exc:
        raise Stop("Không dựng được danh mục asset, chạy tay: python tools/build_asset_manifest.py --check") from exc
    if not report.get("ok"):
        raise Stop(f"Danh mục asset có lỗi: {json.dumps(report, ensure_ascii=False)[:1500]}")
    return report["version"]


def players_now() -> str:
    script = ("import sqlite3\n"
              f"d=sqlite3.connect('file:{sync.APP}/data/bangbang.sqlite3?mode=ro',uri=True)\n"
              "print(*d.execute('SELECT online_count,in_battle_count FROM server_player_samples_v1 "
              "ORDER BY ts_ms DESC LIMIT 1').fetchone())\n")
    try:
        online, fighting = in_game(script).split()
    except (Stop, ValueError):
        return "Ai đang trong trận sẽ bị ngắt."
    return f"Đang online {online} người, {fighting} người trong trận (sẽ bị ngắt)."


# -- kế hoạch ----------------------------------------------------------------
class Plan:
    message = ""

    def __init__(self, args) -> None:
        step("Kiểm tra máy này và GitHub")
        if git("branch", "--show-current") != BRANCH:
            raise Stop(f"Đang không ở nhánh {BRANCH}.")
        git("fetch", "-q", "origin", BRANCH)
        if int(git("rev-list", "--count", f"HEAD..origin/{BRANCH}")):
            raise Stop("GitHub có bản mới hơn máy này. Cần git pull trước.")
        self.dirty = git("status", "--porcelain", "--untracked-files=all").splitlines()
        self.message = args.message or ""
        self.state = code_state()
        for line in self.dirty:
            print("  " + line)
            path = line[3:].split(" -> ")[-1].strip('"')
            if line[:2].strip() != "D" and SECRET_NAME.search(path):
                raise Stop(f"{path} trông giống file bí mật, không đưa lên GitHub.")
            if (ROOT / path).is_file() and (ROOT / path).stat().st_size > 20_000_000:
                raise Stop(f"{path} nặng hơn 20 MB. File nặng để trong assets/, không để trong code.")

        step("Kiểm tra server")
        self.deployed = host(f"sudo -n incus exec {sync.CT} -- cat {sync.APP}/.deploy/deployed-commit").strip()
        if run(["git", "cat-file", "-t", self.deployed], check=False).strip() != "commit":
            raise Stop(f"Không tìm thấy bản {self.deployed[:12]} đang chạy trên server trong lịch sử git.")
        self.code = bool(self.dirty) or git("rev-parse", "HEAD") != self.deployed
        print(f"Server đang chạy {self.deployed[:12]}; " + ("có code mới" if self.code else "code đã là mới nhất"))
        if self.code and not args.overwrite_server:
            check_drift(self.deployed)

        step("Kiểm tra asset")
        problems = art.check()
        if problems:
            raise Stop("Ảnh tự làm chưa sẵn sàng, chạy: python tools/art.py\n" + "\n".join("  - " + p for p in problems[:20]))
        self.assets = sync.compare()
        with tempfile.TemporaryDirectory() as tmp:
            self.version = build_manifest(Path(tmp))
            try:  # soát trước mọi điều kiện của CDN, để không dừng giữa lúc đẩy
                r2.load_inventory(Path(tmp))
            except r2.DeliveryError as exc:
                raise Stop(f"CDN sẽ không nhận danh mục asset này: {exc}") from exc
        contract = json.loads(fetch(f"{PUBLIC}/api/assets/contract.json"))
        self.base = (contract.get("base") or "").rstrip("/")
        self.index = contract.get("manifest") != self.version
        self.cdn = bool(self.base) and json.loads(
            fetch(f"{self.base}/assets/manifest.json")).get("version") != self.version
        print("CDN: " + ("cần đẩy asset mới" if self.cdn else "đã khớp"))
        self.cdn_cfg = cdn_config()
        if self.cdn and not self.cdn_cfg:
            raise Stop("Có asset mới cần lên CDN nhưng máy này chưa có khoá R2. "
                       "Chạy deploy.bat --setup-cdn một lần rồi deploy lại.")

    @property
    def asset_files(self) -> int:
        return len(self.assets["new"]) + len(self.assets["changed"])

    @property
    def nothing(self) -> bool:
        return not (self.code or self.asset_files or self.index or self.cdn)

    def changed_code(self) -> list[str]:
        tracked = git("diff", "--name-only", self.deployed).splitlines()
        return tracked + git("ls-files", "--others", "--exclude-standard").splitlines()


# -- thực hiện ---------------------------------------------------------------
def push_cdn(plan: Plan) -> None:
    step("Đẩy asset lên CDN")
    # Nhật ký "đã tải gì" nằm trên server để máy nào deploy cũng dùng chung.
    state = host(f"sudo -n incus exec {sync.CT} -- cat {sync.APP}/runtime/asset-manifest/r2-state.json")
    json.loads(state)
    (MANIFEST / "r2-state.json").write_text(state, encoding="utf-8")
    cfg = plan.cdn_cfg
    try:
        r2.deploy(manifest_dir=MANIFEST, bucket=cfg["BB_R2_BUCKET"], endpoint=cfg["BB_R2_ENDPOINT"],
                  apply=True, aliases=True, workers=12, state_path=MANIFEST / "r2-state.json",
                  verify_hashes=False, runner=cdn_runner(cfg))
    except r2.DeliveryError as exc:
        raise Stop(f"CDN lỗi, game và server chưa bị đổi: {exc}") from exc


def push_index(version: str) -> None:
    step("Chép danh mục asset lên server")
    buffer = io.BytesIO()
    names = [f"{kind}-{version}.json" for kind in ("index", "manifest")] + [
        f"manifest-{version}.json.gz", "index.json", "manifest.json", "manifest.json.gz",
        "object-inventory.json", "build-report.json", "closure-report.json", "size-report.json", "r2-state.json"]
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name in names:
            if (MANIFEST / name).is_file():
                tar.add(MANIFEST / name, arcname=name)
    host(f"sudo -n incus exec {sync.CT} -- tar -xf - -C {sync.APP}/runtime/asset-manifest --no-same-owner",
         buffer.getvalue())


def push_code(plan: Plan) -> None:
    step("Đẩy code lên GitHub")
    ensure_unchanged(plan.state, "Asset đã lên CDN và server, code game chưa đổi. ")
    if plan.dirty:
        git("add", "-A")
        run(["git", "commit", "-q", "-F", "-"], data=plan.message.encode())
    git("push", "-q", "origin", BRANCH)
    head = git("rev-parse", "HEAD")
    if head == plan.deployed:
        return
    step("Server cập nhật game (tự backup, khởi động lại)")
    try:
        host("sudo -n systemctl start bangbang-vie-update")
    finally:
        print(host("tail -n 12 /var/log/bangbang-vie-update.log"))


def restart_game() -> None:
    step("Khởi động lại game để nhận asset mới")
    host(f"sudo -n incus exec {sync.CT} -- systemctl restart bangbang-vie.service")


def verify(plan: Plan, bundles: list[str], since: int) -> None:
    step("Kiểm tra bản đang chạy")
    problems = []
    for _ in range(60):
        health = host(f"sudo -n incus exec {sync.CT} -- curl -s -m 3 http://127.0.0.1:19200/health || true")
        if '"ok": true' in health:
            break
        time.sleep(1)
    else:
        problems.append("game không trả lời /health sau 60 giây")
    live = host(f"sudo -n incus exec {sync.CT} -- cat {sync.APP}/.deploy/deployed-commit").strip()
    if live != git("rev-parse", "HEAD"):
        problems.append(f"server đang ở bản {live[:12]}, không phải bản vừa đẩy")
    try:
        if json.loads(fetch(f"{PUBLIC}/api/assets/contract.json")).get("manifest") != plan.version:
            problems.append("server chưa dùng danh mục asset mới")
        if plan.base and json.loads(fetch(f"{plan.base}/assets/manifest.json?t={since}")).get("version") != plan.version:
            problems.append("CDN chưa có danh mục asset mới")
        for rel in bundles:
            name = rel.split("client/dist/bundles/", 1)[1]
            if hashlib.sha256(fetch(f"{PUBLIC}/html5/bundles/{name}")).digest() != hashlib.sha256(
                    (ROOT / rel).read_bytes()).digest():
                problems.append(f"người chơi vẫn nhận bản cũ của {name}")
    except (OSError, ValueError) as exc:
        problems.append(f"không mở được trang game: {exc}")
    errors = host(f"sudo -n incus exec {sync.CT} -- journalctl -u bangbang-vie --since=@{since} --no-pager"
                  " | grep -c Traceback || true").strip()
    if errors not in ("", "0"):
        problems.append(f"log game có {errors} lỗi từ lúc deploy")
    if problems:
        raise Stop("Đã đưa lên nhưng kiểm tra thấy vấn đề:\n  - " + "\n  - ".join(problems))
    print(f"Game chạy tốt, bản {live[:12]}; asset trên server và CDN đều khớp.")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="chỉ xem, không ghi gì")
    ap.add_argument("--yes", action="store_true", help="không hỏi xác nhận")
    ap.add_argument("-m", "--message", help="nội dung commit khi có code chưa lưu")
    ap.add_argument("--setup-cdn", action="store_true", help="nhập và thử khoá R2")
    ap.add_argument("--skip-tests", action="store_true", help="bỏ qua test (chỉ khi gấp)")
    ap.add_argument("--overwrite-server", action="store_true", help="ghi đè file bị sửa tay trên server")
    args = ap.parse_args()
    try:
        if args.setup_cdn:
            setup_cdn()
            return 0
        plan = Plan(args)
        if plan.nothing:
            print("\nMọi thứ trên server và CDN đã mới nhất. Không có gì để deploy.")
            return 0
        changed = plan.changed_code() if plan.code else []
        if plan.code:
            step("Kiểm tra code")
            check_syntax(changed)
            if args.skip_tests:
                print("Bỏ qua test theo yêu cầu.")
            else:
                key = hashlib.sha256(json.dumps([plan.state, plan.assets["local"], sys.version], sort_keys=True).encode()).hexdigest()
                if recently_tested(key):
                    print("Test đã đạt với đúng bản này trong 2 giờ qua, không chạy lại.")
                else:
                    build_manifest(MANIFEST)  # test đọc danh mục này; bản cũ còn ghi tên ảnh đã xoá
                    try:
                        run_tests()
                    except Stop:  # test hỏng vì file bị sửa giữa chừng thì báo đúng lý do đó
                        ensure_unchanged(plan.state, "Chưa đưa gì lên. ")
                        ensure_assets_unchanged(plan.assets["local"])
                        raise
                    ensure_unchanged(plan.state, "Chưa đưa gì lên. ")
                    ensure_assets_unchanged(plan.assets["local"])
                    remember_tested(key)

        step("Sẽ làm")
        if plan.cdn:
            print("  - Đẩy asset mới lên CDN")
        if plan.asset_files:
            print(f"  - Chép {plan.asset_files} file asset lên server")
        if plan.code:
            print(f"  - Cập nhật {len(changed)} file code")
        print(f"  - Khởi động lại game. {players_now()}")
        if args.check:
            print("\nChỉ xem, chưa đưa gì lên.")
            return 0
        if plan.dirty and not plan.message:
            if args.yes:
                raise Stop('Có code chưa lưu: cần thêm -m "nội dung thay đổi".')
            plan.message = input("\nMô tả ngắn thay đổi lần này: ").strip()
            if not plan.message:
                raise Stop("Chưa có mô tả, chưa đưa gì lên.")
        if not args.yes and input("\nDeploy luôn? [y/N] ").strip().lower() != "y":
            print("Đã huỷ, chưa đưa gì lên.")
            return 0

        ensure_unchanged(plan.state, "Chưa đưa gì lên. ")
        ensure_assets_unchanged(plan.assets["local"])
        since = int(time.time())
        if plan.cdn or plan.index:
            build_manifest(MANIFEST)
        if plan.cdn:
            push_cdn(plan)
        if plan.asset_files:
            step("Chép asset lên server")
            sync.push(plan.assets)
        if plan.cdn or plan.index:
            push_index(plan.version)
        if plan.code:
            push_code(plan)
        if git("rev-parse", "HEAD") == plan.deployed:
            restart_game()
        verify(plan, [f for f in changed if f.startswith("client/dist/bundles/") and (ROOT / f).is_file()][:40], since)
        print(f"\nDEPLOY XONG sau {int(time.time() - STARTED)} giây. Người chơi tải lại trang là có bản mới.")
        return 0
    except Stop as exc:
        print(f"\nDỪNG: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
