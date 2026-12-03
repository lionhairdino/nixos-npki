# MagicLine4NX (드림시큐리티) — Ubuntu용 deb를 NixOS에서 쓰기 위한 FHS 패키지
#
# 빌드:  nix-build magicline4nx.nix -A magicline4nx -o result
# 실행:  ./result/bin/magicline4nx
# 디버그 셸:  nix-build magicline4nx.nix -A shell -o result-shell
{ pkgs ? import <nixpkgs> {} }:
let
  # deb를 원본 그대로 풀기 (바이너리 패치·strip 안 함)
  unpacked = pkgs.stdenvNoCC.mkDerivation {
    pname = "magicline4nx-unpacked";
    version = "deb";
    src = ./magicline4nx_x86_64.deb;
    nativeBuildInputs = [ pkgs.dpkg ];
    unpackPhase = "dpkg-deb -x $src .";
    dontFixup = true;
    installPhase = ''
      mkdir -p $out
      cp -a opt $out/
      [ -d usr ] && cp -a usr $out/ || true
    '';
  };

  # 옛 soname 호환 링크
  #  - libsasl2.so.2      : 번들 libldap-2.3이 요구 → nixpkgs cyrus_sasl(.so.3)로 연결
  #  - libcrypto.so.1.0.0 : 번들 libssl.so.6이 요구 → 번들 libcrypto.so.6(SONAME이 1.0.0)으로 연결
  compat = pkgs.runCommand "magicline4nx-compat" {} ''
    mkdir -p $out/lib
    ln -s ${pkgs.cyrus_sasl.out}/lib/libsasl2.so.3 $out/lib/libsasl2.so.2
    ln -s ${unpacked}/opt/MagicLine4NX/libcrypto.so.6 $out/lib/libcrypto.so.1.0.0
  '';

  common = {
    # 번들 Qt5(xcb)가 시스템에서 찾는 라이브러리
    targetPkgs = p: with p; [
      glib zlib dbus fontconfig freetype libGL libxkbcommon
      libx11 libxcb libxext libxrender libxi libsm libice
      libxcb-util libxcb-image libxcb-keysyms libxcb-render-util libxcb-wm
      stdenv.cc.cc.lib procps cyrus_sasl compat
    ];
    # 샌드박스 안의 /opt만 tmpfs로 덮고 그 위에 프로그램을 읽기 전용으로 연결
    extraBwrapArgs = [
      "--tmpfs /opt"
      "--ro-bind ${unpacked}/opt/MagicLine4NX /opt/MagicLine4NX"
    ];
    # ldconfig는 SONAME 기준이라 compat 링크는 LD_LIBRARY_PATH로 직접 지정
    profile = ''
      export QT_QPA_PLATFORM=xcb
      export QT_XKB_CONFIG_ROOT=${pkgs.xkeyboard_config}/share/X11/xkb
      export LD_LIBRARY_PATH=${compat}/lib''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
    '';
  };

  fhs   = pkgs.buildFHSEnv (common // { name = "magicline4nx";       runScript = "/opt/MagicLine4NX/MagicLine4NX.sh"; });
  shell = pkgs.buildFHSEnv (common // { name = "magicline4nx-shell"; runScript = "bash"; });
in { inherit unpacked shell; magicline4nx = fhs; }
