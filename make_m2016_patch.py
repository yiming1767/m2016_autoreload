"""
M2016 Auto Reload 独立补丁生成脚本。

来源与署名：
  * 原始自动装填逻辑与环境查询：HalfSugar（半糖）的 HelldiversOptimization
  * 提取来源框架与打包参考：HellBox（作者 07，MIT License）
  * LuaJIT 字节码工具：Mike Pall（MIT License）
  * 独立提取与修改：Tideworn

License: MIT

用法：
    python make_m2016_patch.py
    python make_m2016_patch.py --dry-run
    python make_m2016_patch.py --game-dir "D:\SteamLibrary\steamapps\common\Helldivers"
"""
import argparse
import functools
import hashlib
import os
import re
import struct
import subprocess
import sys
import zlib
from pathlib import Path

LUA = 0xA14E8DFA2CD117E2
CHUNK = 0x10000
VANILLA_BOOT = "resource_packages/boot"
VANILLA_BOOT_HASH = "9e13b2414b41b842"
STEAM_APP_ID = "394510"
CSM_RES = "lua/character_states/character_state_machine"

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LUA_FILE = HERE / "m2016_autoreload.lua"
OUT_DIR = HERE / "out_m2016"


def murmur64a(key: bytes, seed=0) -> int:
    m, r, mask = 0xC6A4A7935BD1E995, 47, (1 << 64) - 1
    h = (seed ^ (len(key) * m)) & mask
    n = len(key) // 8
    for i in range(n):
        k = struct.unpack_from("<Q", key, i * 8)[0]
        k = (k * m) & mask
        k ^= k >> r
        k = (k * m) & mask
        h ^= k
        h = (h * m) & mask
    tail = key[n * 8:]
    if tail:
        for i, b in enumerate(tail):
            h ^= b << (8 * i)
        h = (h * m) & mask
    h ^= h >> r
    h = (h * m) & mask
    h ^= h >> r
    return h


def decompress(data: bytes):
    assert struct.unpack_from("<I", data, 0)[0] == 0xF0000004
    size = struct.unpack_from("<I", data, 4)[0]
    off, out = 12, []
    while off < len(data):
        n = struct.unpack_from("<I", data, off)[0]
        off += 4
        chunk = data[off:off + n]
        off += n
        out.append(chunk if n == CHUNK else zlib.decompress(chunk))
    raw = b"".join(out)
    return raw, size


def _pack_block(block, level):
    z = zlib.compress(block, level)
    return block if len(z) >= CHUNK else z


def compress(raw: bytes, size: int, level: int = 9) -> bytes:
    blocks = [raw[i:i + CHUNK].ljust(CHUNK, b"\0") for i in range(0, len(raw), CHUNK)]
    zs = [_pack_block(b, level) for b in blocks]
    return b"".join(
        [struct.pack("<III", 0xF0000004, size, 0)]
        + [struct.pack("<I", len(z)) + z for z in zs]
    )


def parse(raw: bytes):
    n = struct.unpack_from("<I", raw, 0)[0]
    off = 4 + 256 + 16 * n
    res = []
    for _ in range(n):
        t, name, nv, _so = struct.unpack_from("<QQII", raw, off)
        off += 24
        vs = []
        for _ in range(nv):
            vs.append(struct.unpack_from("<III", raw, off))
            off += 12
        variants = []
        for lang, size, _ss in vs:
            variants.append((lang, off, size))
            off += size
        res.append((t, name, variants))
    return res


def entries_of(data: bytes, want=None):
    raw, size = decompress(data)
    raw = raw[:size]
    n = struct.unpack_from("<I", raw, 0)[0]
    props = raw[4:260]
    off = 4 + 256 + 16 * n
    out = {}
    for _ in range(n):
        t, name, nv, flags = struct.unpack_from("<QQII", raw, off)
        heads = [struct.unpack_from("<III", raw, off + 24 + 12 * i) for i in range(nv)]
        off += 24 + 12 * nv
        variants = []
        for lang, vsize, ss in heads:
            variants.append((lang, raw[off:off + vsize], ss))
            off += vsize
        if want is None or (t, name) in want:
            out[(t, name)] = (flags, variants)
    if raw[off:].strip(b"\0"):
        raise RuntimeError("游戏文件格式认不出")
    return props, out


def make_patch(props: bytes, entries) -> bytes:
    keys = sorted(entries)
    head = [struct.pack("<I", len(keys)), bytes(props)]
    head += [struct.pack("<QQ", t, n) for t, n in keys]
    body = []
    for t, n in keys:
        flags, variants = entries[(t, n)]
        if any(ss for _l, _d, ss in variants):
            raise RuntimeError("这个资源有 stream 部分，不支持")
        body.append(struct.pack("<QQII", t, n, len(variants), flags))
        body += [struct.pack("<III", lang, len(d), 0) for lang, d, _ss in variants]
        body += [d for _l, d, _ss in variants]
    raw = b"".join(head + body)
    return compress(raw, len(raw), level=6)


def diff_patch(base_data: bytes, new_data: bytes):
    props, base = entries_of(base_data)
    _p, new = entries_of(new_data)
    changed = {k: v for k, v in new.items() if base.get(k) != v}
    return make_patch(props, changed) if changed else None


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def steam_roots():
    import winreg
    roots = []
    for hive, key, value in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
    ):
        try:
            with winreg.OpenKey(hive, key) as k:
                path = os.path.normpath(winreg.QueryValueEx(k, value)[0])
        except OSError:
            continue
        if os.path.isdir(path) and path.lower() not in [r.lower() for r in roots]:
            roots.append(path)
    return roots


def steam_libraries():
    libs = []
    for root in steam_roots():
        libs.append(root)
        vdf = os.path.join(root, "steamapps", "libraryfolders.vdf")
        if os.path.exists(vdf):
            for m in re.finditer(r'"path"\s+"([^"]+)"', read_text(Path(vdf))):
                libs.append(os.path.normpath(m.group(1).replace("\\\\", "\\")))
    seen, out = set(), []
    for lib in libs:
        if lib.lower() not in seen and os.path.isdir(lib):
            seen.add(lib.lower())
            out.append(lib)
    return out


@functools.cache
def auto_game_dir():
    for lib in steam_libraries():
        apps = os.path.join(lib, "steamapps")
        installdir = "Helldivers"
        acf = os.path.join(apps, f"appmanifest_{STEAM_APP_ID}.acf")
        if os.path.exists(acf):
            m = re.search(r'"installdir"\s+"([^"]+)"', read_text(Path(acf)))
            if m:
                installdir = m.group(1)
        path = os.path.join(apps, "common", installdir)
        if os.path.exists(os.path.join(path, "contents", VANILLA_BOOT_HASH)):
            return path
    raise RuntimeError("没有自动找到 Helldivers 目录，请用 --game-dir 指定")


def boot_package(contents: Path):
    ini = contents / "settings.ini"
    try:
        text = ini.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return VANILLA_BOOT
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    m = re.search(r'^boot_package\s*=\s*"([^"]*)"', text, flags=re.M)
    return m.group(1) if m else VANILLA_BOOT


def core_bundle_name(contents: Path):
    pkg = boot_package(contents)
    if not pkg or pkg == VANILLA_BOOT:
        return VANILLA_BOOT_HASH
    return "%016x" % murmur64a(pkg.encode())


def find_luajit():
    candidates = [
        ROOT / "tools" / "luajit-2.0" / "src" / "luajit.exe",
        HERE / "luajit-2.0" / "src" / "luajit.exe",
        Path(sys.executable).parent / "luajit.exe",
        Path("luajit.exe"),
    ]
    for p in candidates:
        if p.exists():
            return p
    raise RuntimeError(
        "找不到 tools/luajit-2.0/src/luajit.exe。\n"
        "请从 HellBox Releases 包或 LuaJIT v2.0 放入 tools/luajit-2.0/src/。"
    )


def lua_blob(raw: bytes, res: str):
    want = murmur64a(res.encode())
    for t, name, variants in parse(raw):
        if t == LUA and name == want:
            _lang, off, size = variants[0]
            return raw[off:off + size]
    return None


def vanilla_source(raw: bytes, res: str) -> str:
    blob = lua_blob(raw, res)
    if blob is None:
        raise RuntimeError(f"启动包里找不到 {res}")
    bc = blob[8:]
    if bc[8:11] != b"\x1bLJ" and bc[:3] != b"\x1bLJ":
        # blob 前 8 字节是资源头，真正 bytecode 是 blob[8:]
        pass
    assert bc[:3] == b"\x1bLJ", f"{res} 不是 LuaJIT 字节码"
    parts = []
    for c in bc:
        parts.append(chr(c) if 32 <= c < 127 and c not in (34, 92) else "\\%03d" % c)
    return (
        f'-- vanilla {res}\n'
        'do\n'
        f'\tlocal vanilla = assert(loadstring("{"".join(parts)}", "@{res}"))\n'
        '\tvanilla(...)\n'
        'end\n'
    )


def compile_lua(luajit: Path, lua_text: str):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    src = OUT_DIR / "m2016_combined.lua"
    out = OUT_DIR / "m2016_combined.ljbc"
    src.write_text(lua_text, encoding="utf-8", newline="\n")
    subprocess.run(
        [str(luajit), "-b", "-s", str(src), str(out)],
        check=True,
        cwd=str(luajit.parent),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return out.read_bytes()


def rebuild(raw: bytes, replace):
    n = struct.unpack_from("<I", raw, 0)[0]
    head = 4 + 256 + 16 * n
    out = [raw[:head]]
    off = head
    done = set()
    for _ in range(n):
        t, name, nv, so = struct.unpack_from("<QQII", raw, off)
        vs = [struct.unpack_from("<III", raw, off + 24 + 12 * i) for i in range(nv)]
        off += 24 + 12 * nv
        datas = []
        for _lang, size, _ss in vs:
            datas.append(raw[off:off + size])
            off += size
        if t == LUA and name in replace:
            assert nv == 1
            old = datas[0]
            assert old[8:11] == b"\x1bLJ"
            assert struct.unpack_from("<I", old, 0)[0] == len(old) - 8
            bc = replace[name]
            datas = [struct.pack("<I", len(bc)) + old[4:8] + bc]
            vs = [(vs[0][0], len(datas[0]), vs[0][2])]
            done.add(name)
        out.append(struct.pack("<QQII", t, name, nv, so))
        out += [struct.pack("<III", *v) for v in vs]
        out += datas
    assert done == set(replace), "有资源没找到"
    assert raw[off:].strip(b"\0") == b"", "资源之后不是全 0"
    return b"".join(out)


def next_patch_slot(contents: Path, bundle: str) -> int:
    slots = set()
    pat = re.compile(rf"^{re.escape(bundle)}\.patch_(\d+)$", re.I)
    for name in os.listdir(contents):
        m = pat.match(name)
        if m:
            slots.add(int(m.group(1)))
    slot = 0
    while slot in slots:
        slot += 1
    return slot


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game-dir")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not LUA_FILE.exists():
        raise SystemExit(f"缺少 {LUA_FILE}")

    game_dir = Path(args.game_dir) if args.game_dir else Path(auto_game_dir())
    contents = game_dir / "contents"
    bundle = core_bundle_name(contents)
    base_path = contents / bundle
    if not base_path.exists():
        raise SystemExit(f"找不到启动包：{base_path}")

    base_data = base_path.read_bytes()
    raw, size = decompress(base_data)
    raw = raw[:size]

    luajit = find_luajit()
    combined = vanilla_source(raw, CSM_RES) + "\n" + LUA_FILE.read_text(encoding="utf-8-sig")
    bc = compile_lua(luajit, combined)

    replace = {murmur64a(CSM_RES.encode()): bc}
    new_raw = rebuild(raw, replace)
    new_data = compress(new_raw, len(new_raw))
    patch_data = diff_patch(base_data, new_data)
    if not patch_data:
        raise SystemExit("没有差异，补丁为空")

    slot = next_patch_slot(contents, bundle)
    target = contents / f"{bundle}.patch_{slot}"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    preview = OUT_DIR / f"{bundle}.patch_{slot}"
    preview.write_bytes(patch_data)

    print(f"启动包：{base_path}")
    print(f"启动包哈希：{bundle}")
    print(f"补丁：{preview}")
    print(f"目标槽位：{target}")

    if args.dry_run:
        print("dry-run：未复制到游戏目录。")
        return

    if target.exists():
        raise SystemExit(f"目标已存在：{target}")
    target.write_bytes(patch_data)
    print("已写入游戏 contents。现在直接启动游戏即可，不需要运行 HellBox.exe。")
    print("如果之前装过 HellBox 核心补丁，建议先关闭 HellBox 核心/删除旧 HellBox patch，再运行本脚本。")


if __name__ == "__main__":
    main()