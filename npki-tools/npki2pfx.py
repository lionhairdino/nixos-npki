#!/usr/bin/env python3
"""
npki2pfx.py — 공동인증서(signCert.der + signPri.key) → 표준 PFX 변환

- 인증서 비밀번호로 개인키를 복호화한 뒤, 호환성 높은 3DES 방식 PFX로 다시 묶는다.
- 지원하는 개인키 암호화 방식
    * 1.2.410.200004.1.15  seedCBCWithSHA1 (KISA 국내 전용)
    * 1.2.410.200004.1.4   seedCBC         (KISA 국내 전용, 구형)
    * PBES2 (SEED/AES 등)                  → openssl pkcs8 로 처리
- 복호화된 키는 디스크에 쓰지 않고 파이프로만 전달한다.
- 필요: python3, openssl (SEED 복호화에 legacy provider 사용)

사용법:
    python3 npki2pfx.py <인증서폴더> [출력파일.pfx]
"""
import base64
import getpass
import hashlib
import os
import subprocess
import sys

OPENSSL = os.environ.get("OPENSSL", "openssl")
LEGACY = ["-provider", "legacy", "-provider", "default"]

# ---------- 최소 DER 파서 ----------

def read_tlv(b: bytes, i: int):
    tag = b[i]
    l = b[i + 1]
    if l < 0x80:
        hdr, n = 2, l
    else:
        k = l & 0x7F
        hdr, n = 2 + k, int.from_bytes(b[i + 2:i + 2 + k], "big")
    start = i + hdr
    return tag, start, start + n          # (tag, 내용 시작, 내용 끝)

def children(b: bytes, start: int, end: int):
    out, i = [], start
    while i < end:
        t, s, e = read_tlv(b, i)
        out.append((t, s, e))
        i = e
    return out

def decode_oid(b: bytes) -> str:
    parts = [b[0] // 40, b[0] % 40]
    v = 0
    for x in b[1:]:
        v = (v << 7) | (x & 0x7F)
        if not x & 0x80:
            parts.append(v)
            v = 0
    return ".".join(map(str, parts))

def parse_epki(der: bytes):
    """EncryptedPrivateKeyInfo → (alg_oid, params_bytes(TLV 전체), ciphertext)"""
    t, s, e = read_tlv(der, 0)
    algid, enc = children(der, s, e)[:2]
    a_children = children(der, algid[1], algid[2])
    oid_t, oid_s, oid_e = a_children[0]
    alg = decode_oid(der[oid_s:oid_e])
    params = None
    if len(a_children) > 1:
        pt, ps, pe = a_children[1]
        params = (der, ps, pe)
    return alg, params, der[enc[1]:enc[2]], der[:e]

def kisa_params(params):
    """SEQUENCE { salt OCTET STRING, iterationCount INTEGER }"""
    der, s, e = params
    (st, ss, se), (it, is_, ie) = children(der, s, e)[:2]
    return der[ss:se], int.from_bytes(der[is_:ie], "big")

# ---------- KISA 방식 키 유도 ----------

def pbkdf1_sha1(pw: bytes, salt: bytes, iters: int) -> bytes:
    d = hashlib.sha1(pw + salt).digest()
    for _ in range(iters - 1):
        d = hashlib.sha1(d).digest()
    return d                                  # 20 bytes

def seed_cbc_decrypt(key: bytes, iv: bytes, ct: bytes) -> bytes:
    r = subprocess.run(
        [OPENSSL, "enc", "-d", "-seed-cbc", "-K", key.hex(), "-iv", iv.hex(), *LEGACY],
        input=ct, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("복호화 실패 — 비밀번호가 틀렸을 가능성이 큽니다.\n"
                           + r.stderr.decode(errors="replace").strip())
    return r.stdout

def decrypt_key(alg, params, ct, epki_der, pw: str) -> bytes:
    """평문 PrivateKeyInfo(DER) 반환"""
    pwb = pw.encode("utf-8")
    if alg == "1.2.410.200004.1.15":          # seedCBCWithSHA1
        salt, it = kisa_params(params)
        dk = pbkdf1_sha1(pwb, salt, it)
        key = dk[:16]
        iv = hashlib.sha1(dk[16:20]).digest()[:16]
        pt = seed_cbc_decrypt(key, iv, ct)
    elif alg == "1.2.410.200004.1.4":         # seedCBC (구형)
        salt, it = kisa_params(params)
        dk = pbkdf1_sha1(pwb, salt, it)
        pt = seed_cbc_decrypt(dk[:16], b"0123456789012345", ct)
    else:                                     # PBES2 등은 openssl 에 맡김
        r = subprocess.run(
            [OPENSSL, "pkcs8", "-inform", "DER", "-outform", "DER",
             "-passin", "env:NPKI_PW", *LEGACY],
            input=epki_der, capture_output=True,
            env={**os.environ, "NPKI_PW": pw})
        if r.returncode != 0:
            raise RuntimeError("openssl pkcs8 실패 (알고리즘 %s)\n%s"
                               % (alg, r.stderr.decode(errors="replace").strip()))
        pt = r.stdout
    if not pt or pt[0] != 0x30:
        raise RuntimeError("복호화 결과가 올바른 개인키가 아닙니다 — 비밀번호를 확인하세요.")
    return pt

# ---------- PFX 생성 ----------

def to_pem(der: bytes, label: str) -> bytes:
    b64 = base64.encodebytes(der).replace(b"\n", b"")
    lines = [b64[i:i + 64] for i in range(0, len(b64), 64)]
    return (b"-----BEGIN %s-----\n" % label.encode() + b"\n".join(lines)
            + b"\n-----END %s-----\n" % label.encode())

def check_pair(cert_pem: bytes, key_pem: bytes):
    a = subprocess.run([OPENSSL, "x509", "-noout", "-pubkey"], input=cert_pem, capture_output=True).stdout
    b = subprocess.run([OPENSSL, "pkey", "-pubout"], input=key_pem, capture_output=True).stdout
    if not a or a != b:
        raise RuntimeError("개인키와 인증서가 짝이 맞지 않습니다 (비밀번호 또는 파일 확인).")

def make_pfx(cert_der: bytes, key_der: bytes, pw: str, out: str):
    cert_pem = to_pem(cert_der, "CERTIFICATE")
    key_pem = to_pem(key_der, "PRIVATE KEY")
    check_pair(cert_pem, key_pem)
    # 인증서는 0600 임시파일 대신 파일 디스크립터 파이프로, 키는 stdin 으로 전달
    rfd, wfd = os.pipe()
    os.write(wfd, cert_pem)
    os.close(wfd)
    try:
        r = subprocess.run(
            [OPENSSL, "pkcs12", "-export", "-legacy",
             "-in", f"/dev/fd/{rfd}", "-inkey", "/dev/stdin",
             "-passout", "env:NPKI_PW", "-out", out],
            input=key_pem, capture_output=True, pass_fds=(rfd,),
            env={**os.environ, "NPKI_PW": pw})
    finally:
        os.close(rfd)
    if r.returncode != 0:
        raise RuntimeError("PFX 생성 실패\n" + r.stderr.decode(errors="replace").strip())
    os.chmod(out, 0o600)

def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    d = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else "mycert.pfx"
    with open(os.path.join(d, "signCert.der"), "rb") as f:
        cert = f.read()
    with open(os.path.join(d, "signPri.key"), "rb") as f:
        keyfile = f.read()
    _, _, ce = read_tlv(cert, 0)
    cert = cert[:ce]

    alg, params, ct, epki_der = parse_epki(keyfile)
    print("개인키 암호화 방식:", alg)

    pw = getpass.getpass("인증서 비밀번호: ")
    key_der = decrypt_key(alg, params, ct, epki_der, pw)
    make_pfx(cert, key_der, pw, out)
    print(f"생성: {out}  (PFX 비밀번호 = 인증서 비밀번호, 3DES/SHA1-MAC)")

if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, IndexError) as e:
        print("오류:", e, file=sys.stderr)
        sys.exit(1)
