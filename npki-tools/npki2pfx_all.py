#!/usr/bin/env python3
"""
npki2pfx_all.py — ~/NPKI 아래 모든 공동인증서를 PFX로 일괄 변환

- npki2pfx.py 와 같은 폴더에 두고 실행한다.
- 만료된 인증서는 기본적으로 건너뛴다 (--include-expired 로 포함).
- 앞에서 맞았던 비밀번호를 먼저 시도하고, 안 맞을 때만 물어본다.
  (비밀번호 입력란에서 그냥 Enter → 그 인증서 건너뛰기)
- 출력: <출력폴더>/<발급기관>_<이름>_<만료일>.pfx  (PFX 비밀번호 = 인증서 비밀번호)

사용법:
    python3 npki2pfx_all.py [-d ~/NPKI] [-o ~/pfx] [--include-expired]
"""
import argparse
import getpass
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import npki2pfx as N  # noqa: E402


def cert_info(path):
    def q(*args):
        return subprocess.run([N.OPENSSL, "x509", "-inform", "DER", "-in", path, "-noout", *args],
                              capture_output=True, text=True)
    subj = q("-subject", "-nameopt", "RFC2253,-esc_msb").stdout
    end = q("-enddate").stdout.strip().split("=", 1)[-1]
    valid = q("-checkend", "0").returncode == 0
    subj = subj.strip()
    cn = re.search(r"CN=([^,\n]+)", subj)
    ca = re.search(r"(?:^|,|subject=)O=([^,\n]+)", subj)
    end_iso = subprocess.run(["date", "-d", end, "+%F"], capture_output=True, text=True).stdout.strip()
    return {
        "cn": cn.group(1) if cn else "?",
        "ca": ca.group(1) if ca else "?",
        "end": end_iso or end,
        "valid": valid,
    }


def safe(s):
    return re.sub(r'[^\w.-]+', "_", s).strip("_") or "x"


def try_convert(d, pw, out):
    with open(os.path.join(d, "signCert.der"), "rb") as f:
        cert = f.read()
    _, _, ce = N.read_tlv(cert, 0)
    cert = cert[:ce]
    with open(os.path.join(d, "signPri.key"), "rb") as f:
        keyfile = f.read()
    alg, params, ct, epki = N.parse_epki(keyfile)
    key = N.decrypt_key(alg, params, ct, epki, pw)   # 틀리면 RuntimeError
    N.make_pfx(cert, key, pw, out)                    # 짝 검사 포함


def main():
    ap = argparse.ArgumentParser(description="NPKI 아래 모든 인증서를 PFX로 변환")
    ap.add_argument("-d", "--dir", default=os.path.expanduser("~/NPKI"))
    ap.add_argument("-o", "--out", default=os.path.expanduser("~/pfx"))
    ap.add_argument("--include-expired", action="store_true")
    a = ap.parse_args()

    certs = sorted(os.path.dirname(os.path.join(r, f))
                   for r, _, fs in os.walk(a.dir) for f in fs if f == "signCert.der")
    if not certs:
        print("인증서를 찾지 못했습니다:", a.dir)
        return
    os.makedirs(a.out, mode=0o700, exist_ok=True)

    known_pw = []                 # 이번 실행에서 맞았던 비밀번호 (메모리에만)
    done, skipped, failed = [], [], []

    for i, d in enumerate(certs, 1):
        if not os.path.exists(os.path.join(d, "signPri.key")):
            skipped.append((d, "signPri.key 없음"))
            continue
        info = cert_info(os.path.join(d, "signCert.der"))
        label = f"[{i}/{len(certs)}] {info['ca']} {info['cn']} (~{info['end']})"
        if not info["valid"] and not a.include_expired:
            print(f"{label}  → 만료, 건너뜀")
            skipped.append((d, "만료"))
            continue

        digits = re.sub(r"\D", "", info["cn"])
        name = safe(info["cn"].split("(")[0]) + (f"_{digits[-4:]}" if digits else "")
        base = os.path.join(a.out, f"{safe(info['ca'])}_{name}_{info['end']}")
        out, k = base + ".pfx", 2
        while os.path.exists(out):
            out, k = f"{base}_{k}.pfx", k + 1

        print(label)
        ok = False
        for pw in known_pw:                     # 이전 비밀번호 먼저
            try:
                try_convert(d, pw, out)
                ok = True
                break
            except RuntimeError:
                pass
        while not ok:
            try:
                pw = getpass.getpass("  비밀번호 (Enter=건너뛰기): ")
            except EOFError:
                pw = ""
            if not pw:
                break
            try:
                try_convert(d, pw, out)
                ok = True
                known_pw.append(pw)
            except RuntimeError as e:
                print("  ✗", str(e).splitlines()[0])
        if ok:
            print("  ✓", out)
            done.append(out)
        else:
            failed.append((d, "건너뜀/비밀번호"))

    print(f"\n완료 {len(done)}개, 건너뜀 {len(skipped)}개, 미변환 {len(failed)}개")
    print("출력 폴더:", a.out)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n중단")
        sys.exit(130)
