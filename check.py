"""Bộ kiểm thử toàn diện A-Z cho K2D TOOL v2.0.
Chạy: python check.py
- Không bao giờ chạm vào data/tool.db, data/settings.json, tài khoản hay API key thật.
- Mọi dịch vụ bên ngoài (TikTok, YouTube, Telegram, Proxy, GPM) đều được giả lập (mock).
- Cuối cùng in ĐẠT (exit 0) hoặc CÓ LỖI (exit 1).
"""
from __future__ import annotations

import ast
import builtins
import importlib
import inspect
import py_compile
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

ROOT = Path(__file__).resolve().parent
PY_FILES = [ROOT / "main.py"] + sorted((ROOT / "app").glob("*.py"))

PASS_COUNT = 0
FAILURES: list[tuple[str, str]] = []


def run_check(name: str, fn) -> None:
    global PASS_COUNT
    try:
        fn()
        PASS_COUNT += 1
        print(f"[PASS] {name}")
    except Exception as e:
        FAILURES.append((name, f"{type(e).__name__}: {e}"))
        print(f"[FAIL] {name} -> {type(e).__name__}: {e}")


# ------------------------------------------------------------------ 1. Static & Syntax
def test_syntax_and_imports() -> None:
    for p in PY_FILES:
        py_compile.compile(str(p), doraise=True)
    for p in sorted((ROOT / "app").glob("*.py")):
        importlib.import_module(f"app.{p.stem}")


def test_no_unused_imports() -> None:
    unused = []
    for p in PY_FILES:
        src = p.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(p))
        used = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                used.add(node.id)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                for tok in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", node.value):
                    used.add(tok)
        for node in tree.body:
            if isinstance(node, ast.Import):
                for a in node.names:
                    nm = a.asname or a.name.split(".")[0]
                    if nm not in used:
                        unused.append(f"{p.name}:{node.lineno} import {a.name}")
            elif isinstance(node, ast.ImportFrom) and node.module != "__future__":
                for a in node.names:
                    if a.name != "*":
                        nm = a.asname or a.name
                        if nm not in used:
                            unused.append(f"{p.name}:{node.lineno} from {node.module} import {a.name}")
    assert not unused, f"Import thừa: {unused}"


def test_lexical_undefined_names() -> None:
    bset = set(dir(builtins)) | {"__name__", "__file__", "__doc__", "__package__", "__spec__", "__annotations__"}

    def collect_defs(stmts):
        defs = set()
        for node in stmts:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defs.add(node.name)
            elif isinstance(node, ast.Import):
                for a in node.names:
                    defs.add(a.asname or a.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                for a in node.names:
                    if a.name != "*":
                        defs.add(a.asname or a.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    for sub in ast.walk(t):
                        if isinstance(sub, ast.Name):
                            defs.add(sub.id)
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name):
                defs.add(node.target.id)
            elif isinstance(node, (ast.For, ast.AsyncFor)):
                for sub in ast.walk(node.target):
                    if isinstance(sub, ast.Name):
                        defs.add(sub.id)
                defs |= collect_defs(node.body) | collect_defs(node.orelse)
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    if item.optional_vars:
                        for sub in ast.walk(item.optional_vars):
                            if isinstance(sub, ast.Name):
                                defs.add(sub.id)
                defs |= collect_defs(node.body)
            elif isinstance(node, (ast.If, ast.While)):
                defs |= collect_defs(node.body) | collect_defs(node.orelse)
            elif isinstance(node, ast.Try):
                defs |= collect_defs(node.body) | collect_defs(node.orelse) | collect_defs(node.finalbody)
                for h in node.handlers:
                    if h.name:
                        defs.add(h.name)
                    defs |= collect_defs(h.body)
        return defs

    undef = []
    for p in PY_FILES:
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))

        def check_expr(node, env):
            if node is None:
                return
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                if node.id not in env:
                    undef.append(f"{p.name}:{node.lineno}->{node.id}")
                return
            if isinstance(node, ast.Lambda):
                lenv = set(env)
                for a in (node.args.posonlyargs + node.args.args + node.args.kwonlyargs):
                    lenv.add(a.arg)
                if node.args.vararg:
                    lenv.add(node.args.vararg.arg)
                if node.args.kwarg:
                    lenv.add(node.args.kwarg.arg)
                for d in (node.args.defaults + node.args.kw_defaults):
                    check_expr(d, env)
                check_expr(node.body, lenv)
                return
            if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                cenv = set(env)
                for g in node.generators:
                    check_expr(g.iter, cenv)
                    for sub in ast.walk(g.target):
                        if isinstance(sub, ast.Name):
                            cenv.add(sub.id)
                    for ifc in g.ifs:
                        check_expr(ifc, cenv)
                if isinstance(node, ast.DictComp):
                    check_expr(node.key, cenv)
                    check_expr(node.value, cenv)
                else:
                    check_expr(node.elt, cenv)
                return
            for ch in ast.iter_child_nodes(node):
                check_expr(ch, env)

        def check_stmts(stmts, env):
            for node in stmts:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for dec in node.decorator_list:
                        check_expr(dec, env)
                    for d in (node.args.defaults + node.args.kw_defaults):
                        check_expr(d, env)
                    fenv = set(env) | collect_defs(node.body)
                    for a in (node.args.posonlyargs + node.args.args + node.args.kwonlyargs):
                        fenv.add(a.arg)
                    if node.args.vararg:
                        fenv.add(node.args.vararg.arg)
                    if node.args.kwarg:
                        fenv.add(node.args.kwarg.arg)
                    check_stmts(node.body, fenv)
                elif isinstance(node, ast.ClassDef):
                    for b in node.bases:
                        check_expr(b, env)
                    check_stmts(node.body, set(env) | collect_defs(node.body))
                elif isinstance(node, (ast.For, ast.AsyncFor)):
                    check_expr(node.iter, env)
                    check_stmts(node.body, env)
                    check_stmts(node.orelse, env)
                elif isinstance(node, (ast.With, ast.AsyncWith)):
                    for item in node.items:
                        check_expr(item.context_expr, env)
                    check_stmts(node.body, env)
                elif isinstance(node, (ast.If, ast.While)):
                    check_expr(node.test, env)
                    check_stmts(node.body, env)
                    check_stmts(node.orelse, env)
                elif isinstance(node, ast.Try):
                    check_stmts(node.body, env)
                    for h in node.handlers:
                        if h.type:
                            check_expr(h.type, env)
                        check_stmts(h.body, env)
                    check_stmts(node.orelse, env)
                    check_stmts(node.finalbody, env)
                elif not isinstance(node, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.Pass, ast.Break, ast.Continue)):
                    check_expr(node, env)

        check_stmts(tree.body, set(bset) | collect_defs(tree.body))
    assert not undef, f"Biến chưa khai báo: {undef[:10]}"


def test_deps_and_assets() -> None:
    for pkg in ("requests", "playwright", "PIL", "yt_dlp", "camoufox", "socks", "sqlite3", "tkinter"):
        importlib.import_module(pkg)
    for rel in (
        "app/studio_scrape.js",
        "app/assets/k2d_logo.ico",
        "app/assets/k2d_logo.png",
        "app/assets/k2d_logo_64.png",
        "app/assets/k2d_logo_44.png",
        "app/assets/k2d_logo_22.png",
        "app/assets/default_avt.png",
        "requirements.txt",
    ):
        assert (ROOT / rel).exists(), f"Thiếu file bắt buộc: {rel}"
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    for need in ("requests", "playwright", "yt-dlp", "camoufox", "pillow"):
        assert need in req, f"Thiếu {need} trong requirements.txt"


def test_cross_module_tasks_and_signatures() -> None:
    from app import excel_io, proxy_store, tiktok_api, video_downloader, video_render, winembed
    w_txt = (ROOT / "app/worker.py").read_text(encoding="utf-8")
    m_h = re.search(r"handlers\s*=\s*\{(.*?)\}", w_txt, re.S)
    valid_tasks = set(re.findall(r'"([a-z0-9_]+)"\s*:', m_h.group(1)))
    for fn in ("app/gui.py", "app/dialogs.py", "app/pro_dialogs.py"):
        txt = (ROOT / fn).read_text(encoding="utf-8")
        for m in re.finditer(r'(?:run_task|runner\.start|run)\(\s*"([a-z0-9_]+)"', txt):
            assert m.group(1) in valid_tasks, f"Task không tồn tại trong {fn}: {m.group(1)}"
    mod_map = {
        "tiktok_api": tiktok_api,
        "excel_io": excel_io,
        "proxy_store": proxy_store,
        "video_render": video_render,
        "video_downloader": video_downloader,
        "winembed": winembed,
    }
    for fn in ("app/gui.py", "app/dialogs.py", "app/pro_dialogs.py", "app/youtube_sync.py", "app/worker.py"):
        tree = ast.parse((ROOT / fn).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if isinstance(node.func.value, ast.Name) and node.func.value.id in mod_map:
                    m = mod_map[node.func.value.id]
                    target = getattr(m, node.func.attr, None)
                    assert target is not None, f"Thiếu hàm {node.func.value.id}.{node.func.attr} gọi từ {fn}:{node.lineno}"
                    if callable(target):
                        sig = inspect.signature(target)
                        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
                        for kw in node.keywords:
                            if kw.arg and not has_varkw:
                                assert kw.arg in sig.parameters, f"Sai tham số {kw.arg} tại {fn}:{node.lineno}"


# ------------------------------------------------------------------ 2. Security & Redaction
def test_no_hardcoded_secrets() -> None:
    pats = (
        r"AIza[0-9A-Za-z_-]{30,}",
        r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b",
        r"-----BEGIN .*PRIVATE KEY-----",
    )
    for p in PY_FILES:
        txt = p.read_text(encoding="utf-8")
        for pat in pats:
            assert not re.search(pat, txt), f"Phát hiện bí mật hardcode trong {p.name}"


def test_secret_redaction_notifier_and_youtube() -> None:
    from app import config, notifier, youtube_sync

    fake_tg = "123456789" + ":" + "AAFakeSecretTelegramTokenXYZ987654"
    with patch("app.notifier.requests.post", side_effect=requests.ConnectionError(f"Err https://api.telegram.org/bot{fake_tg}/sendMessage")):
        ok, err = notifier.send_telegram(fake_tg, "123", "test")
        assert not ok and fake_tg not in err and "[REDACTED]" in err

    fake_k1 = "AIza" + "SyFakeKeyOne" + ("1" * 21)
    fake_k2 = "AIza" + "SyFakeKeyTwo" + ("2" * 21)
    logs: list[str] = []
    with tempfile.TemporaryDirectory() as td:
        orig_sf = config.SETTINGS_FILE
        config.SETTINGS_FILE = Path(td) / "s.json"
        try:
            s = dict(config.DEFAULTS)
            s["yt_api_keys"] = f"{fake_k1}\n{fake_k2}"
            config.save(s)

            def fake_get(url, params=None, timeout=20):
                k = (params or {}).get("key", "")
                if k == fake_k1:
                    return MagicMock(status_code=403, text='{"error":{"message":"quotaExceeded"}}')
                raise requests.ConnectionError(f"Offline {url}?key={k}")

            with patch("app.youtube_sync.requests.get", side_effect=fake_get), \
                 patch("yt_dlp.YoutubeDL") as mydl:
                mydl.return_value.__enter__.return_value.extract_info.side_effect = RuntimeError("offline")
                try:
                    youtube_sync.list_new("@demo", 5, s, log=logs.append)
                except Exception:
                    pass
            joined = "\n".join(logs)
            assert fake_k1[:12] not in joined and fake_k2[:12] not in joined, f"Lộ YouTube API key: {joined}"
        finally:
            config.SETTINGS_FILE = orig_sf


def test_db_sqli_whitelist_and_edge_cases() -> None:
    from app.db import DB
    with tempfile.TemporaryDirectory() as td:
        d = DB(Path(td) / "edge.db")
        try:
            aid = d.add_account("pid' OR '1'='1", "Tên lạ 🚀 '; DROP TABLE accounts;--", username="@weird")
            assert d.account(aid)["profile_name"].startswith("Tên lạ")
            for fn, obj_id in ((d.update_account, aid),):
                try:
                    fn(obj_id, **{"note='hacked' WHERE 1=1 --": "x"})
                    raise AssertionError("Không chặn tên cột SQL injection!")
                except ValueError:
                    pass
            assert d.load_folder(aid, str(Path(td) / "missing_dir")) == 0
            # Batch load + batch delete
            vdir = Path(td) / "vids"
            vdir.mkdir()
            for i in range(25):
                (vdir / f"v_{i}.mp4").write_bytes(b"0" * 32)
            assert d.load_folder(aid, str(vdir)) == 25
            vids = [r["id"] for r in d.videos(aid)]
            d.delete_videos(vids)
            assert len(d.videos(aid)) == 0
        finally:
            d.conn.close()


def test_excel_security_and_corrupt_files() -> None:
    from app import excel_io
    with tempfile.TemporaryDirectory() as td:
        # Empty CSV
        p_empty = Path(td) / "empty.csv"
        p_empty.write_text("", encoding="utf-8")
        assert excel_io.import_accounts_spreadsheet(p_empty) == []

        # Corrupt xlsx -> ValueError
        p_corrupt = Path(td) / "corrupt.xlsx"
        p_corrupt.write_bytes(b"NOT A ZIP \x00\xff")
        try:
            excel_io.import_accounts_spreadsheet(p_corrupt)
            raise AssertionError("Phải báo ValueError cho xlsx hỏng")
        except ValueError:
            pass

        # Malicious DOCTYPE/XXE xlsx -> ValueError
        p_xxe = Path(td) / "xxe.xlsx"
        with zipfile.ZipFile(p_xxe, "w") as zf:
            zf.writestr("xl/worksheets/sheet1.xml", '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><worksheet/>')
        try:
            excel_io.read_xlsx(p_xxe)
            raise AssertionError("Phải chặn XML DOCTYPE/ENTITY")
        except ValueError:
            pass

        # Bad shared-string index inside xlsx -> no crash
        p_bad_si = Path(td) / "bad_si.xlsx"
        with zipfile.ZipFile(p_bad_si, "w") as zf:
            zf.writestr("xl/sharedStrings.xml", '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>ok</t></si></sst>')
            zf.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c r="A1" t="s"><v>NOTINT</v></c></row></sheetData></worksheet>')
        assert isinstance(excel_io.read_xlsx(p_bad_si), list)

        # Round-trip valid export/import
        sample = [{"profile_name": "p1", "username": "u1", "email": "e@x.com", "followers": 100, "earned": 12.5}]
        px, pc = Path(td) / "a.xlsx", Path(td) / "a.csv"
        excel_io.export_accounts_excel(px, sample)
        excel_io.export_accounts_csv(pc, sample)
        assert len(excel_io.import_accounts_spreadsheet(px)) == 1
        assert len(excel_io.import_accounts_spreadsheet(pc)) == 1


# ------------------------------------------------------------------ 3. Edge Cases & Mocked Services
def test_auth_mail_and_parsers_edge_cases() -> None:
    from app import auth_mail, tiktok_uploader
    code, rem = auth_mail.generate_totp("JBSWY3DPEHPK3PXP")
    assert len(code) == 6 and code.isdigit() and 1 <= rem <= 30
    for bad in ("", "   ", "!!!", "1890"):
        try:
            auth_mail.generate_totp(bad)
            raise AssertionError(f"Expected ValueError for {bad!r}")
        except ValueError:
            pass
    # Bad JSON cookie + malformed expires
    for raw in ("", "{broken", "[1,2]", '{"cookies":"bad"}', '[{"name":"sid","value":"1","expires":"bad_float"}]', "k=v; TiếngViệt=🎉"):
        assert isinstance(auth_mail.parse_cookies(raw), list)
    # Overflow / bad parse_posted & parse_count
    for bad in ("", None, "abc", "2026-99-99", "9999999999999 days ago"):
        tiktok_uploader.parse_posted(bad)
    for bad in ("", None, "abc", "12.5K", "1,234", "2.5M", "1.2TR", "-5"):
        assert isinstance(tiktok_uploader.parse_count(bad), int)


def test_tiktok_api_mocked_and_offline() -> None:
    from app import tiktok_api
    # Remote DNS for socks5://
    assert tiktok_api._proxy_dict("socks5://u:p@1.2.3.4:1080")["https"].startswith("socks5h://")
    assert tiktok_api._proxy_dict("1.2.3.4:1080:u:p", "socks5")["https"].startswith("socks5h://")

    # Offline resilience
    acc = {"id": 1, "username": "demo", "cookie": "sessionid=abc", "proxy": "", "ptype": "http", "country": "GB", "followers": 15000, "kyc": "Yes"}
    with patch("requests.Session.get", side_effect=requests.ConnectionError("offline")), \
         patch("requests.Session.post", side_effect=requests.ConnectionError("offline")):
        assert tiktok_api.api_check_login(acc) is None
        assert tiktok_api.api_check_country(acc) == ""
        assert tiktok_api.api_check_monetization(acc) is None
        assert tiktok_api.api_check_kyc(acc) is None
        assert tiktok_api.api_scan_revenue(acc) is None
        assert tiktok_api.api_check_paypal(acc) is None
        assert tiktok_api.api_list_channel_videos(acc) is None

    # Mocked BKT status detection (missing CRP on 15k GB account -> Tắt KT / Không có CRP)
    fake_all = MagicMock(ok=True, text='{"status_code":0}')
    fake_all.json.return_value = {"status_code": 0, "active_m10n_programs": [], "eligible_to_apply_m10n_programs": [], "ineligible_to_apply_m10n_programs": []}
    fake_rev = MagicMock(ok=True, text='{"status_code":0}')
    fake_rev.json.return_value = {"status_code": 0, "m10n_active_programs": []}
    with patch("requests.Session.get", side_effect=[fake_all, fake_rev]):
        bkt = tiktok_api.api_check_monetization(acc)
        assert bkt and bkt["status"] == "Tắt KT / Không có CRP"

    # Mocked bulk_update_videos_privacy (regression test for list->str + stop callable bug)
    fake_ses = MagicMock()
    with patch("app.tiktok_api.api_list_channel_videos", return_value=[
        {"video_id": "v1", "privacy": "Công khai", "views": 10, "stage": ""},
        {"video_id": "v2", "privacy": "Công khai", "views": 9999, "stage": ""},
    ]):
        done, total = tiktok_api.bulk_update_videos_privacy(fake_ses, acc, target_privacy="private", max_views=50, stop=lambda: False)
        assert (done, total) == (1, 1)
        fake_ses.set_video_privacy.assert_called_once_with("v1", "private")

    # _do_apply_bkt pre-check via HTTP skips launching browser & shows 1 consolidated summary popup for multi-account batch
    from app import config, worker
    from app.db import DB
    with tempfile.TemporaryDirectory() as td:
        orig_lf = config.LOG_FILE
        config.LOG_FILE = Path(td) / "bkt.log"
        d = DB(Path(td) / "bkt.db")
        try:
            aid1 = d.add_account("local-b1", "b1", username="u1", cookie="sessionid=abc", country="GB", followers=10500)
            aid2 = d.add_account("local-b2", "b2", username="u2", cookie="sessionid=def", country="GB", followers=500)
            r = worker.Runner(d, lambda _m: None, lambda: None)
            notices = []
            r.on_notice = lambda t, m: notices.append((t, m))
            with patch("app.tiktok_api.api_check_monetization", side_effect=[
                {"status": "Tắt KT / Không có CRP", "cs": "No", "reapply": "No", "earned": 0.0, "rpm": "—"},
                {"status": "Chưa đủ ĐK BKT", "cs": "No", "reapply": "No", "earned": 0.0, "rpm": "—"},
            ]), patch.object(r, "_start_profile", side_effect=AssertionError("Không được mở trình duyệt khi đã biết Tắt KT / Chưa đủ ĐK!")):
                assert r.start("apply_bkt", [aid1, aid2])
                deadline = time.time() + 3.0
                while (r.running or not notices) and time.time() < deadline:
                    time.sleep(0.03)
            assert d.account(aid1)["status"] == "Tắt KT / Không có CRP"
            assert len(notices) == 1 and "b1" in notices[0][1] and "b2" in notices[0][1]

            # _do_auto_login missing password & dead cookie -> skips browser, shows failure banner & popup
            aid3 = d.add_account("local-b3", "mainoo", username="mainoo", cookie="dead=1", password="")
            notices.clear()
            with patch("app.tiktok_api.api_check_login", return_value={"logged": False}), \
                 patch.object(r, "_start_profile", side_effect=AssertionError("Không được mở trình duyệt khi thiếu Email/Mật khẩu!")):
                assert r.start("auto_login", [aid3])
                deadline = time.time() + 3.0
                while (r.running or not notices) and time.time() < deadline:
                    time.sleep(0.03)
            assert d.account(aid3)["status"] == "Thiếu Email/Mật khẩu"
            assert r.activity.startswith("✗")
            assert len(notices) == 1 and "mainoo" in notices[0][1]
        finally:
            d.conn.close()
            config.LOG_FILE = orig_lf


def test_proxy_and_browser_helpers() -> None:
    from app import local_browser, proxy_store, winembed
    assert proxy_store.format_proxy_url("socks5://u:p@1.2.3.4:1080") == "socks5h://u:p@1.2.3.4:1080"
    for bad in ("", "   ", "bad", "1.2.3.4:abc", "::::", "http://"):
        r = local_browser.parse_proxy_parts(bad)
        assert r is None or len(r) == 5
    # HTTP & SOCKS5 local relay startup/close + DNS host-resolver-rules cho proxy tên miền không mật khẩu
    assert "EXCLUDE gate.proxy.com" in local_browser.build_host_resolver_rule("gate.proxy.com", via_relay=False)
    assert "EXCLUDE gate.proxy.com" not in local_browser.build_host_resolver_rule("gate.proxy.com", via_relay=True)
    # Camoufox fast host_gpu disk+thread cache + no blocking 124MB mmdb re-download
    from app import camoufox_browser
    camoufox_browser.install_fast_host_gpu_cache()
    from camoufox import geolocation as cf_geo, host_rendering
    assert getattr(host_rendering._host_gpu, "_k2d_cached", False)
    assert getattr(cf_geo.needs_update, "_k2d_fast", False)
    if cf_geo.get_mmdb_path("ipv4", cf_geo.load_geoip_config()).exists():
        assert cf_geo.needs_update() is False
    r1 = local_browser._HttpAuthProxyRelay("127.0.0.1", 9999, "u", "p", scheme="http")
    r2 = local_browser._HttpAuthProxyRelay("127.0.0.1", 9999, "u", "p", scheme="socks5")
    r1.close()
    r2.close()
    # Proxy timeout + stop_event cancel
    ev = threading.Event()
    rows = [{"id": i, "proxy": f"1.2.3.{i}:8080", "ptype": "http"} for i in range(1, 20)]

    def slow_px(pid, px, pt, timeout=8):
        time.sleep(0.04)
        ev.set()
        return proxy_store.ProxyCheckResult(pid, px, False, "Die (Timeout)")

    with patch("app.proxy_store.check_single_proxy", side_effect=slow_px):
        res = proxy_store.check_proxies_batch(rows, workers=2, stop_event=ev)
        assert len(res) < len(rows)

    # Zero-overlap half-height grid slots
    for n in range(1, 7):
        slots = winembed.compute_grid_slots(n)
        for i in range(len(slots)):
            x1, y1, w1, h1 = slots[i]
            for j in range(i + 1, len(slots)):
                x2, y2, w2, h2 = slots[j]
                assert max(0, min(x1 + w1, x2 + w2) - max(x1, x2)) * max(0, min(y1 + h1, y2 + h2) - max(y1, y2)) == 0


def test_video_corrupt_and_silent_ffprobe() -> None:
    from app import video_render
    from app.worker import precheck_video
    with tempfile.TemporaryDirectory() as td:
        assert precheck_video(str(Path(td) / "missing.mp4")) != ""
        tiny = Path(td) / "tiny.mp4"
        tiny.write_bytes(b"123")
        assert precheck_video(str(tiny)) != ""
        corrupt = Path(td) / "corrupt.mp4"
        corrupt.write_bytes(b"\x00" * 50000)
        assert video_render.probe_duration(corrupt) == 0.0
        assert precheck_video(str(corrupt)) != ""
        ff = shutil.which("ffmpeg")
        if ff:
            mp4 = Path(td) / "ok.mp4"
            subprocess.run(
                [ff, "-y", "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi", "-i", "testsrc=size=320x240:rate=15:duration=2.0",
                 "-c:v", "libx264", str(mp4)],
                capture_output=True, creationflags=0x08000000, timeout=15, check=True,
            )
            assert 1.5 <= video_render.probe_duration(mp4) <= 2.5
            assert precheck_video(str(mp4)) == ""


def test_config_corrupt_and_stop_mid_run() -> None:
    from app import config, worker, youtube_sync
    from app.db import DB
    with tempfile.TemporaryDirectory() as td:
        orig_sf, orig_lf = config.SETTINGS_FILE, config.LOG_FILE
        config.SETTINGS_FILE = Path(td) / "settings.json"
        config.LOG_FILE = Path(td) / "stop.log"
        d = DB(Path(td) / "stop.db")
        try:
            config.SETTINGS_FILE.write_text("{bad json!!!", encoding="utf-8")
            s = config.load()
            assert s["threads"] == config.DEFAULTS["threads"]

            aids = [d.add_account(f"local-{i}", f"a{i}", username=f"u{i}", cookie="sessionid=x") for i in range(6)]
            r = worker.Runner(d, lambda _m: None, lambda: None)

            def slow_check(acc):
                time.sleep(0.15)
                return {"logged": True, "username": acc["username"], "country": "US", "sec_uid": ""}

            with patch("app.tiktok_api.api_check_login", side_effect=slow_check):
                assert r.start("check", aids)
                time.sleep(0.06)
                r.stop()
                deadline = time.time() + 3.0
                while r.running and time.time() < deadline:
                    time.sleep(0.04)
                assert not r.running

            s["yt_interval_sec"] = 60
            config.save(s)
            yt = youtube_sync.YTWatcher(d, lambda _m: None, lambda: None, r)
            yt.start()
            time.sleep(0.08)
            yt.stop()
            deadline = time.time() + 3.0
            while yt.running and time.time() < deadline:
                time.sleep(0.04)
            assert not yt.running
        finally:
            d.conn.close()
            config.SETTINGS_FILE = orig_sf
            config.LOG_FILE = orig_lf


# ------------------------------------------------------------------ 4. Full Mocked GUI + All 22 Dialogs + Close While Running
def test_gui_all_dialogs_and_close_while_running() -> None:
    import app.config as cfg
    import app.ui_theme as ui
    from app import dialogs, pro_dialogs
    from app.gui import App

    orig_wait = ui.Dlg.wait_window
    ui.Dlg.wait_window = lambda self: self.update()
    with tempfile.TemporaryDirectory() as td:
        orig_db, orig_sf, orig_lf = cfg.DB_FILE, cfg.SETTINGS_FILE, cfg.LOG_FILE
        cfg.DB_FILE = Path(td) / "gui.db"
        cfg.SETTINGS_FILE = Path(td) / "gui.json"
        cfg.LOG_FILE = Path(td) / "gui.log"
        app = None
        try:
            app = App()
            app.update()
            aid1 = app.db.add_account("local-g1", "acc1", username="user1", logged="Yes", views_30d=1000, followers=12000, views_total=50000, likes=3000, posts=20, country="GB", kyc="Yes")
            aid2 = app.db.add_account("local-g2", "acc2", username="user2", logged="No")
            vid1 = app.db.add_video(str(Path(td) / "v1.mp4"), account_id=aid1, caption="Demo 1")
            app.db.save_channel_videos(aid1, [
                {"video_id": "111", "title": "V1", "views": 500, "likes": 10, "comments": 1, "shares": 0, "privacy": "Công khai", "stage": "", "posted": "2026-12-01 10:00:00", "duration": "00:01:02"},
                {"video_id": "222", "title": "V2", "views": 0, "likes": 0, "comments": 0, "shares": 0, "privacy": "Công khai", "stage": "Vi phạm / Bị gỡ", "posted": "2026-12-02 10:00:00", "duration": "00:00:30"},
            ])
            app.refresh()
            app.update()

            # Sort all 14 columns + search + color + copy + scroll + tab switch
            for k in list(app.SORT.keys()):
                app.sort_by(k)
            app.acc_tree.selection_set((str(aid1), str(aid2)))
            app.vid_tree.selection_set((str(vid1),))
            app.set_row_color("row_green")
            app.set_row_color("")
            for f in ("username", "channel_url", "cookie", "proxy", "email", "full"):
                app.copy_field(f)
            app._toggle_log()
            app._toggle_log()
            app._show_page(1)
            app.update()
            app._show_page(0)
            app.update()

            # All 22 dialogs & windows
            acc_row = app.db.account(aid1)
            for ctor in (
                lambda: dialogs.ProfileDlg(app, "builtin", None),
                lambda: dialogs.ProfileDlg(app, "builtin", acc_row),
                lambda: dialogs.BulkAddDlg(app),
                lambda: dialogs.BulkProxyDlg(app, 2),
                lambda: dialogs.MoveProjectDlg(app, ["Dự án mặc định"], 2),
                lambda: dialogs.MinPayDlg(app),
                lambda: dialogs.SettingsDlg(app),
                lambda: dialogs.AccountTrashDlg(app),
                lambda: dialogs.VideoTrashDlg(app, aid1),
                lambda: dialogs.AssignChannelDlg(app, [vid1]),
                lambda: dialogs.BatchTitleDlg(app, 1),
                lambda: dialogs.AutoAppealDlg(app, "user1", "222"),
                lambda: dialogs.ExportTxtDlg(app, [acc_row]),
                lambda: dialogs.ProfileDataWindow(app, aid1, tab=0),
                lambda: dialogs.ProfileDataWindow(app, aid1, tab=1),
                lambda: dialogs.ProfileDataWindow(app, aid1, tab=2),
                lambda: dialogs.MonitorWindow(app),
                lambda: pro_dialogs.BatchVideoEditDlg(app, [vid1]),
                lambda: pro_dialogs.MultiDownloadDlg(app),
                lambda: pro_dialogs.ProxyStoreDlg(app),
                lambda: pro_dialogs.BulkEditProfileDlg(app, [aid1, aid2]),
                lambda: pro_dialogs.BulkPrivacyDlg(app, 2),
            ):
                w = ctor()
                w.update()
                if w.winfo_exists():
                    w.destroy()

            # SettingsDlg rejects bad numeric input
            sd = dialogs.SettingsDlg(app)
            sd.vars["browser_grid_cols"].set("abc")
            shown = []
            with patch("app.dialogs.messagebox.showerror", side_effect=lambda *a, **k: shown.append(a)):
                sd.ok()
            assert len(shown) == 1
            sd.destroy()

            # BulkAddDlg handles empty/malformed/unicode lines
            bd = dialogs.BulkAddDlg(app)
            bd.t.delete("1.0", "end")
            bd.t.insert("1.0", "   \n||||\nweird_u 🚀|pass|m@x.com\n")
            with patch("app.dialogs.messagebox.showinfo"), patch("app.dialogs.messagebox.showwarning"):
                bd.go()
            assert len(app.db.accounts()) >= 3

            # ProfileDataWindow preserves selection across reload
            pdw = dialogs.ProfileDataWindow(app, aid1, tab=1)
            pdw.update()
            pdw.ctree.selection_set(["111", "222"])
            pdw.reload()
            assert list(pdw.ctree.selection()) == ["111", "222"]
            pdw.destroy()

            # BulkPrivacyDlg & MultiDownloadDlg reject bad numeric input cleanly
            bpd = pro_dialogs.BulkPrivacyDlg(app, 2)
            bpd.mode_v.set("video")
            bpd.only_low_v.set(True)
            bpd.max_views_v.set("abc")
            warned = []
            with patch("app.pro_dialogs.messagebox.showwarning", side_effect=lambda *a, **k: warned.append(a)):
                bpd._ok()
            assert len(warned) == 1 and bpd.winfo_exists()
            bpd.max_views_v.set("500")
            bpd._ok()
            assert bpd.result and bpd.result["extra"]["max_views"] == 500

            mdd = pro_dialogs.MultiDownloadDlg(app)
            mdd.urls_txt.insert("1.0", "https://example.com/v1\n")
            mdd.max_v.set("xyz")
            warned2 = []
            with patch("app.pro_dialogs.messagebox.showwarning", side_effect=lambda *a, **k: warned2.append(a)):
                mdd._start()
            assert len(warned2) == 1 and not mdd.running
            mdd._close()

            # MonitorWindow cancels _poll_id timer on close
            mw = dialogs.MonitorWindow(app)
            mw.update()
            assert mw._poll_id is not None
            mw.close()
            assert mw._poll_id is None

            # Close while task is running -> clean exit with cancelled after timers
            def slow_check(_a):
                time.sleep(0.2)
                return None

            with patch("app.tiktok_api.api_check_login", side_effect=slow_check), \
                 patch("app.gui.messagebox.askyesno", return_value=True):
                app.runner.start("check", [aid1])
                time.sleep(0.05)
                app._close()
                deadline = time.time() + 2.0
                while app.runner.running and time.time() < deadline:
                    time.sleep(0.04)
                assert app._closing and not app.runner.running
        finally:
            if app is not None:
                try:
                    app.db.conn.close()
                except Exception:
                    pass
            ui.Dlg.wait_window = orig_wait
            cfg.DB_FILE, cfg.SETTINGS_FILE, cfg.LOG_FILE = orig_db, orig_sf, orig_lf


def test_hardening_gpm_mail_downloader_proxy_config() -> None:
    from app import auth_mail, config, gpm_client, notifier, proxy_store, tiktok_api, video_downloader, youtube_sync

    # 1. GPMClient non-JSON & null data -> clean GPMError
    cli = gpm_client.GPMClient("http://127.0.0.1:9999")
    bad_r = MagicMock(status_code=200)
    bad_r.raise_for_status.return_value = None
    bad_r.json.side_effect = ValueError("not json")
    with patch.object(cli.s, "get", return_value=bad_r):
        try:
            cli._get("profiles")
            raise AssertionError("Phải ném GPMError khi GPM trả non-JSON")
        except gpm_client.GPMError:
            pass
    null_r = MagicMock(status_code=200)
    null_r.raise_for_status.return_value = None
    null_r.json.return_value = {"success": True, "data": None}
    with patch.object(cli.s, "get", return_value=null_r):
        try:
            cli.start("p1")
            raise AssertionError("Phải ném GPMError khi GPM trả data=None")
        except gpm_client.GPMError:
            pass

    # 2. Telegram notifier handles non-JSON 200 OK cleanly
    bad_tg = MagicMock(ok=True, text="<html>502 Bad Gateway</html>")
    bad_tg.json.side_effect = ValueError("not json")
    with patch("app.notifier.requests.post", return_value=bad_tg):
        ok, _err = notifier.send_telegram("12345:FAKE_TG_TOK", "1", "hi")
        assert not ok

    # 3. auth_mail invalid charset + secret redaction + non-dict Mail.tm
    assert isinstance(auth_mail._decode_hdr("=?x-bogus-charset?B?SGVsbG8=?="), str)
    with patch("app.auth_mail.requests.post", side_effect=RuntimeError("boom PASS_SECRET_999")):
        res = auth_mail.read_mailtm("a@mail.tm", "PASS_SECRET_999")
        assert not res["ok"] and "PASS_SECRET_999" not in res["error"]

    # 4. proxy_store & tiktok_api special-char password encoding + captive 200 fail + empty proxy
    assert not proxy_store.check_single_proxy(1, "   ", "http", timeout=1).live
    fake_fail = MagicMock(status_code=200)
    fake_fail.json.return_value = {"status": "fail", "message": "reserved"}
    with patch("app.proxy_store.requests.get", return_value=fake_fail):
        assert not proxy_store.check_single_proxy(2, "1.2.3.4:8080", "http", timeout=1).live
    pu = proxy_store.format_proxy_url("1.2.3.4:1080:usr:p@ss#1", "socks5")
    assert pu.startswith("socks5h://") and "p%40ss%231@" in pu
    td_px = tiktok_api._proxy_dict("1.2.3.4:1080:usr:p@ss#1", "socks5")
    assert td_px and td_px["https"].startswith("socks5h://") and "p%40ss%231@" in td_px["https"]

    # 5. video_downloader entries=None, socks5h, proxy password redaction
    vpu = video_downloader._format_proxy("1.2.3.4:1080:usr:p@ss#1", "socks5")
    assert vpu and vpu.startswith("socks5h://") and "p%40ss%231@" in vpu
    with tempfile.TemporaryDirectory() as td:
        with patch("yt_dlp.YoutubeDL") as mydl:
            mydl.return_value.__enter__.return_value.extract_info.return_value = {"entries": None}
            items, _errs = video_downloader.download_urls(["https://example.com/v"], td)
            assert items == []
        with patch("yt_dlp.YoutubeDL") as mydl:
            mydl.return_value.__enter__.return_value.extract_info.side_effect = RuntimeError("Fail via socks5h://usr:TOPSECRET@1.2.3.4:1080")
            logs: list[str] = []
            _items, errs = video_downloader.download_urls(["https://example.com/v"], td, proxy="1.2.3.4:1080:usr:TOPSECRET", ptype="socks5", log=logs.append)
            assert "TOPSECRET" not in " ".join(errs + logs)

    # 6. youtube_sync handles yt-dlp None cleanly + config atomic save & non-dict JSON
    with patch("yt_dlp.YoutubeDL") as mydl:
        mydl.return_value.__enter__.return_value.extract_info.return_value = None
        items, _mode = youtube_sync.list_new("@badchannel", 5, {"yt_api_keys": ""})
        assert items == []
    with tempfile.TemporaryDirectory() as td:
        orig_sf = config.SETTINGS_FILE
        config.SETTINGS_FILE = Path(td) / "settings.json"
        try:
            config.SETTINGS_FILE.write_text('["not","a","dict"]', encoding="utf-8")
            s = config.load()
            assert s["threads"] == config.DEFAULTS["threads"]
            config.save(s)
            assert config.SETTINGS_FILE.exists() and not config.SETTINGS_FILE.with_suffix(".json.tmp").exists()
        finally:
            config.SETTINGS_FILE = orig_sf


def main() -> int:
    print("=== K2D TOOL v2.0 — KIỂM THỬ TOÀN DIỆN (check.py) ===")
    checks = [
        ("1. Cú pháp & Import toàn bộ 23 file", test_syntax_and_imports),
        ("2. Kiểm tra không có import thừa", test_no_unused_imports),
        ("3. Kiểm tra biến chưa khai báo (AST lexical)", test_lexical_undefined_names),
        ("4. Thư viện, FFmpeg/ffprobe & file tài nguyên", test_deps_and_assets),
        ("5. Đối chiếu tên tác vụ & chữ ký hàm liên module", test_cross_module_tasks_and_signatures),
        ("6. Quét không có khóa/mật khẩu hardcode", test_no_hardcoded_secrets),
        ("7. Che giấu Telegram token & YouTube API key khi lỗi/quota", test_secret_redaction_notifier_and_youtube),
        ("8. Chống SQL injection cột DB & nạp thư mục thiếu", test_db_sqli_whitelist_and_edge_cases),
        ("9. An toàn Excel/CSV (file rỗng, hỏng, XXE DOCTYPE, round-trip)", test_excel_security_and_corrupt_files),
        ("10. 2FA TOTP, Cookie lỗi định dạng & Parser thời gian/số", test_auth_mail_and_parsers_edge_cases),
        ("11. TikTok API offline, BKT/Tắt KT & đổi riêng tư hàng loạt (mock)", test_tiktok_api_mocked_and_offline),
        ("12. Proxy HTTP/SOCKS5 relay, chống rò DNS, dừng check & chia lưới", test_proxy_and_browser_helpers),
        ("13. Video hỏng/thiếu & ffprobe chạy ẩn không nháy CMD", test_video_corrupt_and_silent_ffprobe),
        ("14. settings.json hỏng & bấm Dừng giữa chừng (Runner/YTWatcher)", test_config_corrupt_and_stop_mid_run),
        ("15. Giao diện thật, cả 22 hộp thoại & đóng cửa sổ khi đang chạy", test_gui_all_dialogs_and_close_while_running),
        ("16. Phòng thủ GPM/Mail/Downloader/Proxy/Config/YT biên lỗi & bảo mật", test_hardening_gpm_mail_downloader_proxy_config),
    ]
    for name, fn in checks:
        run_check(name, fn)

    print(f"\nTổng kết: {PASS_COUNT}/{len(checks)} mục đạt, {len(FAILURES)} lỗi.")
    if FAILURES:
        for nm, err in FAILURES:
            print(f"  - {nm}: {err}")
        print("CÓ LỖI")
        return 1
    print("ĐẠT")
    return 0


if __name__ == "__main__":
    sys.exit(main())
