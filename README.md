# NixOS에서 공동인증서 쓰기 — Windows 인증서 이전 + MagicLine4NX

Windows의 공동인증서를 NixOS로 옮기고, 은행 사이트가 요구하는 보안 프로그램
**MagicLine4NX**(드림시큐리티, Ubuntu용 deb)를 시스템 패키지 설치 없이 사용자 단위로 실행하는 절차.

> 비공식 개인 정리입니다. 드림시큐리티·인증기관·은행과 관계없으며, 업체 프로그램은 포함하지 않습니다.
> 스크립트는 인증서 비밀번호와 개인키를 다룹니다. 코드를 읽어 보고 오프라인에서 쓰기를 권장합니다.

---

## 0. 설치와 폴더 배치

```bash
mkdir -p ~/nix
git clone https://github.com/<계정>/nixos-npki.git ~/nix/nixos-npki
```

```
~/NPKI/                              ← 인증서만 (표준 위치, 보안 프로그램이 여기서 찾음)
 └─ <발급기관>/USER/cn=.../
      ├─ signCert.der
      └─ signPri.key

~/NPKI_expired/                      ← 만료 인증서 보관 (선택)

~/nix/nixos-npki/                    ← 이 저장소
 ├─ README.md
 ├─ magicline4nx/
 │   ├─ magicline4nx.nix
 │   ├─ magicline4nx_x86_64.deb      ← 은행 사이트에서 직접 받아 넣음 (저장소에 미포함)
 │   └─ result -> /nix/store/...     ← 빌드 결과 (GC 루트)
 └─ npki-tools/                      ← PFX 변환 스크립트
     ├─ npki2pfx.py
     └─ npki2pfx_all.py
```

- 인증서 폴더(`~/NPKI`)와 저장소는 섞지 않는다.
- `.deb`는 업체 배포물이라 재배포하지 않는다. `.gitignore`가 `*.deb`, 빌드 결과,
  인증서·개인키·PFX 파일의 커밋을 막는다.

> 테스트 환경: NixOS, MagicLine4NX v1.0.0.18 (`magicline4nx_x86_64.deb`).
> 다른 버전은 라이브러리 구성이 다를 수 있다 (8장의 검사 방법 참고).

---

## 1. Windows → Linux 인증서 이전

1. Windows 탐색기 주소창에 `%USERPROFILE%\AppData\LocalLow\NPKI` 입력
   (USB 저장분은 `E:\NPKI\` 처럼 드라이브 최상위)
2. `NPKI` 폴더 **전체**를 Linux로 복사 (`cn=...` 폴더 이름 변경 금지)
3. 배치 및 권한

```bash
mkdir -p ~/NPKI
cp -r /복사해온/NPKI/* ~/NPKI/
chmod -R go-rwx ~/NPKI
```

> 파일 복사에는 비밀번호가 필요 없다. 개인키(`signPri.key`)는 암호화된 상태로 옮겨진다.
> zip으로 옮겨 한글 폴더명이 깨지면 `unzip -O cp949` 또는 tar 사용.

### 유효기간 확인

```bash
n=0
find ~/NPKI -name signCert.der | sort | while read -r f; do
  n=$((n+1)); dir=$(dirname "$f")
  end=$(openssl x509 -inform DER -in "$f" -noout -enddate | cut -d= -f2)
  if openssl x509 -inform DER -in "$f" -noout -checkend 0 >/dev/null; then st="유효"; else st="만료"; fi
  subj=$(openssl x509 -inform DER -in "$f" -noout -subject -nameopt RFC2253,-esc_msb)
  cn=$(echo "$subj" | sed -E 's/.*CN=([^,]+).*/\1/')
  ca=$(echo "$subj" | sed -E 's/.*O=([^,]+).*/\1/')
  echo "[$n] $st  ~$(date -d "$end" +%F)  $ca  $cn"
  echo "     ${dir#$HOME/}"; echo
done
```

### 만료 인증서 치우기 (삭제 대신 이동)

```bash
find ~/NPKI -name signCert.der | while read -r f; do
  if ! openssl x509 -inform DER -in "$f" -noout -checkend 0 >/dev/null; then
    d=$(dirname "$f"); rel=${d#$HOME/NPKI/}
    mkdir -p ~/NPKI_expired/"$(dirname "$rel")"
    mv "$d" ~/NPKI_expired/"$rel" && echo "이동: $rel"
  fi
done
```

---

## 2. (선택) PFX가 필요한 사이트

`signCert.der` + `signPri.key`를 표준 PFX(3DES)로 변환. PFX 비밀번호 = 인증서 비밀번호.
국내 전용 암호화(`1.2.410.200004.1.15`)와 SEED도 처리한다. 복호화된 키는 디스크에 쓰지 않는다.

```bash
cd ~/nix/nixos-npki/npki-tools
python3 npki2pfx.py ~/NPKI/<발급기관>/USER/cn=... ~/mycert.pfx   # 하나만
python3 npki2pfx_all.py                                          # 전부 → ~/pfx/
```

- 두 스크립트는 같은 폴더에 둘 것 (`npki2pfx_all.py`가 `npki2pfx.py`를 불러씀)
- 필요: `python3`, `openssl` (`nix-shell -p python3 openssl`)
- 만료 인증서는 기본으로 건너뜀 (`--include-expired`로 포함)
- 출처 불명의 Windows 변환 도구(exe)에 인증서 비밀번호를 넣지 말 것

---

## 3. MagicLine4NX 빌드

### 3-1. 파일 준비

```bash
cd ~/nix/nixos-npki/magicline4nx
# 은행 사이트에서 받은 Ubuntu용 magicline4nx_x86_64.deb 를 여기에 복사
cp ~/Downloads/magicline4nx_x86_64.deb .
```

### 3-2. 빌드

```bash
nix-build magicline4nx.nix -A magicline4nx -o result
```

- `result`는 빌드 결과를 가리키는 링크이자 GC 루트. 지우지 말 것.
- flakes 환경에서도 `nix-build`는 git 추적 여부와 무관하게 `.deb`를 읽는다.
- `.nix`나 `.deb`가 바뀌면 같은 명령으로 다시 빌드하면 된다. Nix가 바뀐 부분만 새로 만든다.

### 3-3. 패키지 구성 요약 (`magicline4nx.nix`)

| 항목 | 내용 |
|---|---|
| 방식 | `buildFHSEnv` (bubblewrap 샌드박스). 바이너리는 패치하지 않음 |
| `/opt/MagicLine4NX` | 샌드박스 안 `/opt`를 tmpfs로 덮고 deb 내용을 읽기 전용 연결 |
| `libsasl2.so.2` | nixpkgs `cyrus_sasl`(.so.3)로 호환 링크 |
| `libcrypto.so.1.0.0` | 번들 `libcrypto.so.6`(SONAME이 1.0.0)으로 호환 링크 |
| 호환 링크 경로 | `ldconfig`가 SONAME 기준이라 `LD_LIBRARY_PATH`로 지정 |
| 키보드(XKB) | `QT_XKB_CONFIG_ROOT`로 지정 (비밀번호 입력 창 때문에 필수) |
| 디버그 셸 | `-A shell` → 샌드박스 안 bash |

---

## 4. 루트 인증서 등록 (사용자·브라우저 프로필마다 1회)

에이전트가 `127.0.0.1`에서 HTTPS로 응답하므로 브라우저가 `Dreamsecurity ROOT CA`를 신뢰해야 한다.
**브라우저를 모두 닫고** 실행.

```bash
cd ~/nix/nixos-npki/magicline4nx
nix-shell -p nss.tools --run '
CA=$(nix-build magicline4nx.nix -A unpacked --no-out-link)/opt/MagicLine4NX/certificate/dreamsecurity-rootca.crt
mkdir -p ~/.pki/nssdb
[ -f ~/.pki/nssdb/cert9.db ] || certutil -N -d sql:$HOME/.pki/nssdb --empty-password
for d in ~/.pki/nssdb $(find ~/.mozilla -name cert9.db -printf "%h\n" 2>/dev/null); do
  certutil -A -n "Dreamsecurity ROOT CA" -t "CT,C,C" -i "$CA" -d sql:"$d" && echo "등록: $d"
done'
```

- Chrome/Chromium: `~/.pki/nssdb`
- Firefox: 프로필별 등록. 새 프로필을 만들면 다시 실행
- 등록 확인: `certutil -L -d sql:$HOME/.pki/nssdb | grep -i dream`

---

## 5. 실행과 확인

```bash
~/nix/nixos-npki/magicline4nx/result/bin/magicline4nx      # 백그라운드로 뜨고 바로 프롬프트 복귀

pgrep -af MagicLine4NX.ex                        # 프로세스
ss -ltnp | grep -i magic                         # 127.0.0.1:<포트> LISTEN
```

브라우저 확인:

1. `https://127.0.0.1:<포트>` 접속 → 경고 없이 `MagicLine4NX v1.0.0.xx` 문구가 나오면 정상
2. 은행 사이트 공동인증서 로그인 → MagicLine4NX 인증서 선택 창에 `~/NPKI` 인증서 목록이 보이면 완료
   (PFX가 아니라 `~/NPKI` 원본을 그대로 사용)

종료: `pkill -f MagicLine4NX.ex`

---

## 6. 로그인 시 자동 실행 (사용자 단위)

`MagicLine4NX.sh`는 프로그램을 백그라운드로 띄우고 바로 끝난다. 아래 둘 중 하나를 쓴다.

### A. XDG 자동시작 (GNOME/KDE/Xfce 등 데스크톱 환경)

```bash
mkdir -p ~/.config/autostart
cat > ~/.config/autostart/magicline4nx.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=MagicLine4NX
Exec=sh -c "$HOME/nix/nixos-npki/magicline4nx/result/bin/magicline4nx"
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF
```

### B. systemd 사용자 서비스 (`graphical-session.target`을 쓰는 환경)

```bash
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/magicline4nx.service <<'EOF'
[Unit]
Description=MagicLine4NX
PartOf=graphical-session.target
After=graphical-session.target

[Service]
Type=forking
ExecStart=%h/nix/nixos-npki/magicline4nx/result/bin/magicline4nx
ExecStop=/run/current-system/sw/bin/pkill -f MagicLine4NX.ex

[Install]
WantedBy=graphical-session.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now magicline4nx
systemctl --user status magicline4nx
```

`Type=forking`: 래퍼가 끝나도 남은 `MagicLine4NX.ex`를 서비스 프로세스로 추적한다.
창 관리자만 쓰는 환경에서 `graphical-session.target`이 시작되지 않으면 A 방식이나
창 관리자 설정의 자동 실행 기능을 쓴다.

---

## 7. 업데이트 / 제거

### 은행이 새 버전을 요구할 때

```bash
cd ~/nix/nixos-npki/magicline4nx
pkill -f MagicLine4NX.ex
# 새 deb를 같은 이름(magicline4nx_x86_64.deb)으로 덮어쓰기
nix-build magicline4nx.nix -A magicline4nx -o result
./result/bin/magicline4nx
```

루트 인증서가 바뀌었을 수 있으니 4단계를 다시 실행한다 (같은 이름이면 덮어씀).
새 버전에서 라이브러리 오류가 나면 8장의 검사 방법으로 빠진 것을 찾는다.

### 제거

```bash
pkill -f MagicLine4NX.ex
systemctl --user disable --now magicline4nx 2>/dev/null
rm -f ~/.config/systemd/user/magicline4nx.service ~/.config/autostart/magicline4nx.desktop
rm ~/nix/nixos-npki/magicline4nx/result ~/nix/nixos-npki/magicline4nx/result-shell 2>/dev/null
nix-collect-garbage
# 루트 인증서 제거
nix-shell -p nss.tools --run 'certutil -D -n "Dreamsecurity ROOT CA" -d sql:$HOME/.pki/nssdb'
```

### 가비지 정리

다시 빌드하면 이전 결과물은 참조가 끊긴 가비지가 된다. `nix-collect-garbage`로 지우거나
NixOS 설정에 자동 정리를 켠다.

```nix
nix.gc = { automatic = true; dates = "weekly"; options = "--delete-older-than 14d"; };
```

---

## 8. 문제 해결

| 증상 | 원인 | 조치 |
|---|---|---|
| `dpkg-deb: command not found` | NixOS 기본 미설치 | `nix-shell -p dpkg` 또는 `ar x` + `tar` |
| `xorg package set has been deprecated` 경고 | nixpkgs 이름 변경 | 경고에 나온 새 이름 사용 (현재 파일에 반영됨) |
| `bwrap: Can't mkdir parents for /opt/MagicLine4NX` | 호스트 `/opt`가 root 소유 | `--tmpfs /opt` (반영됨). 호스트에 폴더를 만들 필요 없음 |
| `libsasl2.so.2: cannot open` | 옛 soname | compat 링크 + `LD_LIBRARY_PATH` (반영됨) |
| `libcrypto.so.1.0.0 not found` (ldd) | 번들 libssl.so.6이 요구 | 번들 libcrypto.so.6으로 링크 (반영됨) |
| `Qt: Failed to create XKB context!` | 키보드 배치 정보 없음 | `QT_XKB_CONFIG_ROOT` (반영됨) |
| `https://127.0.0.1:<포트>`에서 인증서 경고 | 루트 인증서 미등록 | 4단계 실행 후 브라우저 재시작 |
| 은행 사이트가 계속 설치 요구 | 에이전트 미실행 또는 요구 버전이 더 높음 | 5단계 확인, 새 deb로 7단계 |
| 사이트에서 "사용할 수 없는 인증서" | 만료 또는 용도제한 인증서 | 1장의 유효기간 확인, 사이트 요구 인증서 종류 확인 |

### 빠진 라이브러리 한 번에 검사

```bash
cd ~/nix/nixos-npki/magicline4nx
nix-build magicline4nx.nix -A shell -o result-shell
./result-shell/bin/magicline4nx-shell -c '
cd /opt/MagicLine4NX &&
export LD_LIBRARY_PATH=/opt/MagicLine4NX:/opt/MagicLine4NX/certificate:$LD_LIBRARY_PATH &&
for f in *.ex *.so* platforms/*.so certificate/*; do ldd "$f" 2>/dev/null | grep "not found"; done | sort -u
echo "--- 검사 끝"'
```

`--- 검사 끝`만 나오면 정상이다.
샌드박스 셸에 명령을 넘길 때는 `-c '...'` 형식을 쓴다. 여러 줄을 붙여 넣으면
샌드박스 밖의 셸에서 실행될 수 있다.
