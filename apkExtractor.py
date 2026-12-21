#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
apkExtractor — Android cihazdan (SSH üzerinden, root şart değil) APK çekme aracı.

Çalışma şekli (hepsi otomatik):
  1. SSH ile cihaza bağlanır (paramiko). Cihazda SSH sunucusu olmalı:
     Termux (pkg install openssh; sshd → port 8022), SimpleSSHD, Magisk modülü vb.
  2. `pm list packages -3 -f` ile üçüncü taraf uygulamaları ve APK yollarını listeler
     (başarısızsa /data/app/*/*/base.apk taramasına düşer).
  3. Verilen isim/paket adıyla eşleştirir; birden fazla eşleşirse seçtirir.
  4. base.apk (+ varsa split APK'lar) dosyalarını SFTP ile çeker; izin hatasında root ise `su -c cat` kullanır.
  5. ZIP imzası (PK) ve AndroidManifest.xml varlığını doğrular.

Gereksinimler (bilgisayar): python3 + `pip3 install --user paramiko`
Kullanım:
  python3 apkExtractor.py
  Format: KULLANICI:IP:SIFRE[:PORT]   (örnek: root:192.168.1.50:alpine   veya Termux: u0_a123:192.168.1.50:şifre:8022)
  Kullanıcı adı, ip ve parolayı şu formatta giriniz (KULLANICI:IP:SIFRE): root:192.168.1.50:alpine
  Uygulama ismini veya paket adını giriniz (örnek: ikon  ya da  com.enerjisa.ikon): ikon
  Dosyanın kopyalanacağı bilgisayar yolunu giriniz (örnek: /Users/tburakdirlik/Desktop/pentest/apkExtractor): /Users/tburakdirlik/Desktop/pentest/apkExtractor
Not: SIFRE boş bırakılırsa (KULLANICI:IP::PORT) bilgisayardaki SSH anahtarın kullanılır.
"""
import os
import re
import sys
import zipfile
import posixpath

try:
    import paramiko
except ImportError:  # pragma: no cover
    print('[!] Eksik Python paketi: paramiko')
    print('    Kur: python3 -m pip install --user paramiko')
    sys.exit(1)

DEFAULT_SSH_PORT = 22
PM = os.environ.get('APKX_PM_CMD', 'pm')  # yalnızca test içindir; Android'de `pm`


# ----------------------------------------------------------------------------- SSH yardımcıları
def ssh_connect(ip, port, user, password):
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        if password:
            cli.connect(ip, port=port, username=user, password=password, look_for_keys=False,
                        allow_agent=False, timeout=15, banner_timeout=30, auth_timeout=30)
        else:
            cli.connect(ip, port=port, username=user, look_for_keys=True, allow_agent=True,
                        timeout=15, banner_timeout=30, auth_timeout=30)
    except Exception as e:  # noqa: BLE001
        print('[!] SSH bağlantısı başarısız (%s@%s:%s): %s' % (user, ip, port, e))
        print('    Kontrol: cihaz aynı ağda mı, SSH sunucusu çalışıyor mu (Termux: sshd, port 8022), şifre doğru mu?')
        sys.exit(1)
    return cli


def run(ssh, cmd, timeout=120):
    _, out, err = ssh.exec_command(cmd, timeout=timeout)
    o = out.read().decode('utf-8', 'replace')
    e = err.read().decode('utf-8', 'replace')
    return o, e, out.channel.recv_exit_status()


def sh_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


# ----------------------------------------------------------------------------- uygulama listesi
def list_packages(ssh, root):
    """{paket: [apk yolları]} döner."""
    out, err, rc = run(ssh, '%s list packages -3 -f 2>/dev/null' % PM)
    pkgs = {}
    if rc == 0:
        for line in out.splitlines():
            m = re.match(r'^package:(.+?)=([A-Za-z0-9_.]+)\s*$', line.strip())
            if m:
                pkgs.setdefault(m.group(2), []).append(m.group(1))
    if pkgs:
        return pkgs, 'pm list packages -3 -f'
    # fallback: doğrudan /data/app taraması (path: /data/app/<random>/<pkg>-<suffix>/base.apk)
    out, _, _ = run(ssh, "ls /data/app/*/*/base.apk 2>/dev/null")
    for p in out.split():
        m = re.search(r'/data/app/[^/]+/([A-Za-z0-9_.]+?)-[A-Za-z0-9_~=+.-]+/base\.apk$', p)
        if m:
            pkgs.setdefault(m.group(1), []).append(p)
        elif p.endswith('.apk'):
            name = posixpath.basename(posixpath.dirname(p))
            pkgs.setdefault(name.split('-')[0], []).append(p)
    return pkgs, '/data/app/*/*/base.apk taraması'


def package_version(ssh, pkg):
    out, _, _ = run(ssh, "dumpsys package %s 2>/dev/null | grep -m1 -E 'versionName'" % sh_quote(pkg))
    m = re.search(r'versionName=([^\s]+)', out)
    return m.group(1) if m else '?'


def match_packages(pkgs, query):
    q = query.strip().lower()
    exact = [p for p in pkgs if p.lower() == q]
    if exact:
        return exact
    return [p for p in pkgs if q in p.lower()]


def choose_package(pkgs, query):
    hits = match_packages(pkgs, query)
    if not hits:
        print('[!] "%s" ile eşleşen paket yok. Cihazdaki üçüncü taraf uygulamalar:' % query)
        for p in sorted(pkgs):
            print('    ' + p)
        sys.exit(1)
    if len(hits) == 1:
        print('[+] Paket: %s  (%s)' % (hits[0], package_version(SSH_REF[0], hits[0])))
        return hits[0]
    print('[i] Birden fazla eşleşme:')
    for i, p in enumerate(hits, 1):
        print('    %d) %s' % (i, p))
    while True:
        try:
            sel = int(input('Seçim (numara): ').strip())
            if 1 <= sel <= len(hits):
                return hits[sel - 1]
        except ValueError:
            pass


SSH_REF = [None]


# ----------------------------------------------------------------------------- çekme
def pull_file(ssh, remote_path, local_path, root, su_available):
    """Önce SFTP; izin hatası alınırsa root ise `su -c cat` ile akıtarak yazar. (ok, yöntem) döner."""
    try:
        sftp = ssh.open_sftp()
        sftp.get(remote_path, local_path)
        sftp.close()
        if os.path.getsize(local_path) > 0:
            return True, 'sftp'
    except Exception:  # noqa: BLE001
        pass
    if not (root or su_available):
        return False, 'yetkin yok (root/su gerekir)'
    cmd = ('cat %s' % sh_quote(remote_path)) if root else ('su -c %s' % sh_quote('cat %s' % sh_quote(remote_path)))
    _, out, err = ssh.exec_command(cmd, timeout=600)
    with open(local_path, 'wb') as f:
        while True:
            chunk = out.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
    ok = os.path.getsize(local_path) > 0
    return ok, ('su -c cat' if not root else 'cat')


def is_apk(path):
    try:
        with open(path, 'rb') as f:
            if f.read(4) != b'PK\x03\x04':
                return False, 'ZIP imzası yok'
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
        if 'AndroidManifest.xml' not in names:
            return False, 'AndroidManifest.xml yok'
        return True, 'OK'
    except Exception as e:  # noqa: BLE001
        return False, str(e)


# ----------------------------------------------------------------------------- ana akış
def main():
    print('apkExtractor — Android cihazdan (SSH) APK çekme aracı')
    print('-' * 64, flush=True)

    print('Format: KULLANICI:IP:SIFRE[:PORT]   (örnek: root:192.168.1.50:alpine   Termux: u0_a123:192.168.1.50:sifre:8022)', flush=True)
    creds = input('Kullanıcı adı, ip ve parolayı şu formatta giriniz (KULLANICI:IP:SIFRE): ').strip()
    m = re.match(r'^([^:\s]+):([^:\s]+):([^:]*)(?::(\d+))?$', creds)
    if not m:
        print('[!] Hatalı format. Örnek: root:192.168.1.50:alpine  (kullanıcı, ip, şifre iki nokta ile ayrılır; port isteğe bağlı)')
        sys.exit(1)
    user, ip, password, port = m.group(1), m.group(2), m.group(3), int(m.group(4) or DEFAULT_SSH_PORT)
    print('[+] Kullanıcı: %s | IP: %s:%s | Şifre: %s' % (user, ip, port, '*' * len(password) if password else '(anahtar)'), flush=True)

    query = input('Uygulama ismini veya paket adını giriniz (örnek: ikon  ya da  com.enerjisa.ikon): ').strip()
    if not query:
        print('[!] Uygulama ismi/paket adı boş olamaz.')
        sys.exit(1)

    out_dir = input('Dosyanın kopyalanacağı bilgisayar yolunu giriniz (örnek: /Users/tburakdirlik/Desktop/pentest/apkExtractor): ').strip().rstrip('/')
    if not out_dir:
        print('[!] Çıktı yolu boş olamaz.')
        sys.exit(1)
    out_dir = os.path.abspath(os.path.expanduser(out_dir))
    print('[+] Çıktı klasörü: %s' % out_dir, flush=True)
    try:
        os.makedirs(out_dir, exist_ok=True)
    except PermissionError:
        print('[!] %s oluşturulamadı (macOS izni). Terminal\'e "Desktop/Dosyalar" erişimi ver ya da başka yol seç.' % out_dir)
        sys.exit(1)
    except OSError as e:
        print('[!] Çıktı yolu oluşturulamadı: %s' % e)
        sys.exit(1)

    print('[i] SSH bağlantısı: %s@%s:%s ...' % (user, ip, port))
    ssh = ssh_connect(ip, port, user, password)
    print('[+] Bağlandı')
    SSH_REF[0] = ssh

    uid, _, _ = run(ssh, 'id -u')
    root = uid.strip() == '0'
    _, _, rc_su = run(ssh, 'su -c id 2>/dev/null')
    su_ok = rc_su == 0
    print('[+] Kullanıcı: %s%s' % ('root' if root else 'root değil', ' | su kullanılabilir' if (not root and su_ok) else ''))
    model, _, _ = run(ssh, 'getprop ro.product.model; getprop ro.build.version.release')
    if model.strip():
        print('[+] Cihaz: %s | Android %s' % tuple(model.strip().splitlines() + ['?'])[:2])

    pkgs, how = list_packages(ssh, root)
    print('[i] Cihazda %d üçüncü taraf paket bulundu (%s)' % (len(pkgs), how))
    if not pkgs:
        print('[!] Paket listesi alınamadı. `pm` çalışmıyor olabilir; SSH kullanıcısının yetkilerini kontrol et (root önerilir).')
        sys.exit(1)
    pkg = choose_package(pkgs, query)
    paths = pkgs[pkg]

    local_base = os.path.join(out_dir, pkg + '.apk')
    base_remote = next((p for p in paths if p.endswith('base.apk')), paths[0])
    print('[i] Çekiliyor: %s' % base_remote)
    ok, how = pull_file(ssh, base_remote, local_base, root, su_ok)
    if not ok:
        print('[!] Çekme başarısız (%s). Root bir kullanıcı ile ya da Magisk cihazda `su` izni verip tekrar dene.' % how)
        sys.exit(1)
    good, msg = is_apk(local_base)
    print('[+] %s  (%.1f MB, %s) — %s' % (local_base, os.path.getsize(local_base) / 1e6, how, msg))

    splits = [p for p in paths if p != base_remote]
    if splits:
        sdir = os.path.join(out_dir, pkg + '_splits')
        os.makedirs(sdir, exist_ok=True)
        for sp in splits:
            lp = os.path.join(sdir, posixpath.basename(sp))
            ok, how = pull_file(ssh, sp, lp, root, su_ok)
            print('    %s %s (%s)' % ('[+]' if ok else '[!]', lp, how if ok else 'başarısız'))
        print('[i] Split APK\'lar (dil/ABI yapılandırmaları) %s altına alındı; jadx/apktool için base.apk yeterli.' % sdir)

    print()
    print('[OK] %s%s' % (local_base, '' if good else '  [!] DİKKAT: geçersiz APK gibi görünüyor (%s)' % msg))


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\n[i] İptal edildi.')
        sys.exit(130)
