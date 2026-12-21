#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ipaExtractor — jailbreak'li iPhone/iPad'den (Wi-Fi üzerinden, SSH + frida) şifresi çözülmüş .ipa çekme aracı.

Çalışma şekli (hepsi otomatik):
  1. SSH ile cihaza bağlanır (paramiko), jailbreak türünü (rootless /var/jb veya rootful) tespit eder.
  2. frida-server cihazda çalışmıyorsa launchd üzerinden başlatır (root değilse sudo kullanır).
  3. Cihazdaki 127.0.0.1:27042'yi (frida-server) bilgisayarına SSH üzerinden tüneller.
  4. /var/containers/Bundle/Application altındaki tüm uygulamaları listeler, verilen isim/paket id ile eşleştirir.
  5. frida-ios-dump ile uygulamayı cihazda başlatıp şifresini çözer, .ipa olarak paketler.
  6. Ana ikilinin cryptid=0 (şifresiz) olduğunu doğrular.

Gereksinimler (bilgisayar): python3 + `pip3 install --user frida paramiko scp tqdm`
  - frida sürümü cihazdaki frida-server ile AYNI olmalı (araç kontrol eder, uyarır).
  - yanında `ipaExtractor_lib/` klasörü olmalı (dump.py, dump.js, node_modules/frida-objc-bridge).
Cihazda: OpenSSH (Sileo) + Frida (https://build.frida.re reposu). Ekran kilitli olmamalı.

Kullanım:
  python3 ipaExtractor.py        (veya  ./ipaExtractor.py)
  Format: KULLANICI:IP:SIFRE   (örnek: root:192.168.1.103:alpine)
  Kullanıcı adı, ip ve parolayı şu formatta giriniz (KULLANICI:IP:SIFRE): mobile:192.168.1.103:alpine
  Uygulama ismini veya paket adını giriniz (örnek: ikon  ya da  com.enerjisa.bendenbize): ikon
  Dosyanın kopyalanacağı bilgisayar yolunu giriniz (örnek: /Users/tburakdirlik/Desktop/pentest/ipaExtractor): /Users/tburakdirlik/Desktop/pentest/ipaExtractor
"""
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import zipfile
import posixpath

HERE = os.path.dirname(os.path.realpath(__file__))


def _find_lib():
    """ipaExtractor_lib önce scriptin yanında, sonra bir üst klasörde aranır."""
    for cand in (os.path.join(HERE, 'ipaExtractor_lib'), os.path.join(HERE, '..', 'ipaExtractor_lib')):
        if os.path.isfile(os.path.join(cand, 'dump.py')):
            return os.path.abspath(cand)
    return os.path.join(HERE, 'ipaExtractor_lib')


LIB = _find_lib()
DUMP_PY = os.path.join(LIB, 'dump.py')
DEFAULT_SSH_PORT = 22
FRIDA_PORT = 27042  # frida-server'in cihazda dinlediği port


# ----------------------------------------------------------------------------- bağımlılıklar
def check_deps():
    missing = []
    try:
        import frida  # noqa: F401
        frida_ver = frida.__version__
    except ImportError:
        missing.append('frida'); frida_ver = None
    for mod in ('paramiko', 'scp', 'tqdm'):
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        print('[!] Eksik Python paketleri: ' + ', '.join(missing))
        print('    Kur: python3 -m pip install --user ' + ' '.join(missing))
        sys.exit(1)
    if not os.path.isfile(DUMP_PY):
        print('[!] ipaExtractor_lib/dump.py bulunamadı: ' + DUMP_PY)
        sys.exit(1)
    return frida_ver


# ----------------------------------------------------------------------------- SSH yardımcıları
def ssh_connect(ip, port, user, password):
    import paramiko
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        cli.connect(ip, port=port, username=user, password=password, look_for_keys=False,
                    allow_agent=False, timeout=15, banner_timeout=30, auth_timeout=30)
    except Exception as e:  # noqa: BLE001
        print('[!] SSH bağlantısı başarısız (%s@%s:%s): %s' % (user, ip, port, e))
        print('    Kontrol: cihaz aynı ağda mı, OpenSSH kurulu mu, şifre doğru mu?')
        sys.exit(1)
    return cli


def run(ssh, cmd, timeout=60):
    _, out, err = ssh.exec_command(cmd, timeout=timeout)
    o = out.read().decode('utf-8', 'replace')
    e = err.read().decode('utf-8', 'replace')
    return o, e, out.channel.recv_exit_status()


def detect_jailbreak(ssh):
    """(rootless mı?, frida-server yolu, launchd plist yolu)"""
    o, _, _ = run(ssh, 'ls -d /var/jb 2>/dev/null')
    if o.strip() == '/var/jb':
        return True, '/var/jb/usr/sbin/frida-server', '/var/jb/Library/LaunchDaemons/re.frida.server.plist'
    return False, '/usr/sbin/frida-server', '/Library/LaunchDaemons/re.frida.server.plist'


def frida_server_running(ssh):
    o, _, _ = run(ssh, "ps -A | grep '[f]rida-server'")
    return bool(o.strip())


def frida_server_version(ssh, path):
    o, _, _ = run(ssh, "'%s' --version 2>/dev/null" % path)
    return o.strip()


def device_frida_port_open(ssh):
    """Cihazın kendi 127.0.0.1:FRIDA_PORT'una SSH kanalıyla bağlanmayı dener."""
    try:
        ch = ssh.get_transport().open_channel('direct-tcpip', ('127.0.0.1', FRIDA_PORT), ('127.0.0.1', 0))
        ch.close()
        return True
    except Exception:  # noqa: BLE001
        return False


def ensure_frida_server(ssh, user, password, frida_bin, plist):
    if frida_server_running(ssh) and device_frida_port_open(ssh):
        print('[+] frida-server cihazda zaten çalışıyor')
        return
    if not frida_server_running(ssh):
        print('[i] frida-server başlatılıyor (launchd, root)...')
        load = 'launchctl load -w %s' % plist
        if user == 'root':
            cmd = load
        else:
            cmd = "echo '%s' | sudo -S %s" % (password.replace("'", "'\\''"), load)
        o, e, rc = run(ssh, cmd, timeout=30)
        if rc != 0 and 'Password' not in e:
            print('[!] launchctl çıktısı: %s%s' % (o.strip(), e.strip()))
    for _ in range(15):
        if device_frida_port_open(ssh):
            print('[+] frida-server %d portunda dinliyor' % FRIDA_PORT)
            return
        time.sleep(1)
    print('[!] frida-server başlatılamadı. Sileo -> Sources -> https://build.frida.re -> "Frida" kurulu mu?')
    print('    Elle dene (NewTerm): sudo launchctl load -w %s' % plist)
    sys.exit(1)


def free_local_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Forwarder(threading.Thread):
    """SSH transport üzerinden 127.0.0.1:<local> -> cihaz 127.0.0.1:FRIDA_PORT TCP tüneli (ssh -L benzeri)."""

    def __init__(self, transport, local_port):
        super().__init__(daemon=True)
        self.transport, self.local_port = transport, local_port
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', local_port))
        self.sock.listen(8)

    def run(self):
        while True:
            try:
                client, addr = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self.pump, args=(client, addr), daemon=True).start()

    def pump(self, client, addr):
        try:
            remote = self.transport.open_channel('direct-tcpip', ('127.0.0.1', FRIDA_PORT), addr)
        except Exception:  # noqa: BLE001
            client.close(); return

        def pipe(src, dst):
            try:
                while True:
                    data = src.recv(65536)
                    if not data:
                        break
                    dst.sendall(data)
            except Exception:  # noqa: BLE001
                pass
            finally:
                for s in (src, dst):
                    try:
                        s.close()
                    except Exception:  # noqa: BLE001
                        pass

        threading.Thread(target=pipe, args=(client, remote), daemon=True).start()
        pipe(remote, client)

    def stop(self):
        try:
            self.sock.close()
        except Exception:  # noqa: BLE001
            pass


# ----------------------------------------------------------------------------- uygulama listesi
def list_apps(ssh):
    sftp = ssh.open_sftp()
    apps = []
    base = '/var/containers/Bundle/Application'
    try:
        uuids = sftp.listdir(base)
    except Exception as e:  # noqa: BLE001
        print('[!] Uygulama dizini okunamadı: %s' % e)
        sys.exit(1)
    for uuid in uuids:
        d = posixpath.join(base, uuid)
        try:
            entries = sftp.listdir(d)
        except Exception:  # noqa: BLE001
            continue
        for e in entries:
            if not e.endswith('.app'):
                continue
            app_dir = posixpath.join(d, e)
            info = {}
            try:
                with sftp.open(posixpath.join(app_dir, 'Info.plist'), 'rb') as f:
                    import plistlib
                    pl = plistlib.loads(f.read())
                info = {
                    'bundle_id': pl.get('CFBundleIdentifier', ''),
                    'name': pl.get('CFBundleName', ''),
                    'display': pl.get('CFBundleDisplayName', '') or pl.get('CFBundleName', ''),
                    'exec': pl.get('CFBundleExecutable', ''),
                    'version': '%s (%s)' % (pl.get('CFBundleShortVersionString', '?'), pl.get('CFBundleVersion', '?')),
                }
            except Exception:  # noqa: BLE001
                pass
            info['dir'] = app_dir
            info['dir_name'] = e[:-4]
            apps.append(info)
    sftp.close()
    return apps


def match_apps(apps, query):
    q = query.strip().lower()

    def fields(a):
        return [a.get('bundle_id', ''), a.get('display', ''), a.get('name', ''), a.get('dir_name', '')]

    exact = [a for a in apps if q in [f.lower() for f in fields(a)]]
    if exact:
        return exact
    return [a for a in apps if any(q in f.lower() for f in fields(a))]


def choose_app(apps, query):
    hits = match_apps(apps, query)
    if not hits:
        print('[!] "%s" ile eşleşen uygulama yok. Cihazdaki kullanıcı uygulamaları:' % query)
        for a in apps:
            if a.get('bundle_id') and not a['bundle_id'].startswith(('com.apple.', 'com.MobileSMS', 'com.DataDetectors')):
                print('    %-40s %s' % (a.get('bundle_id', ''), a.get('display', '')))
        sys.exit(1)
    if len(hits) == 1:
        a = hits[0]
        print('[+] Uygulama: %s  %s  %s' % (a.get('display', ''), a.get('bundle_id', ''), a.get('version', '')))
        return a
    print('[i] Birden fazla eşleşme:')
    for i, a in enumerate(hits, 1):
        print('    %d) %-40s %s  %s' % (i, a.get('bundle_id', ''), a.get('display', ''), a.get('version', '')))
    while True:
        try:
            sel = int(input('Seçim (numara): ').strip())
            if 1 <= sel <= len(hits):
                return hits[sel - 1]
        except ValueError:
            pass


# ----------------------------------------------------------------------------- doğrulama
def cryptid_of(zip_path, exec_name):
    """IPA içindeki ana ikilinin LC_ENCRYPTION_INFO_64 cryptid değerini döndürür (0 = şifresiz)."""
    with zipfile.ZipFile(zip_path) as z:
        target = None
        for n in z.namelist():
            parts = n.split('/')
            if len(parts) == 3 and parts[0] == 'Payload' and parts[2] == exec_name:
                target = n
                break
        if not target:
            return None, None
        b = z.read(target)[:65536]
    if b[:4] != b'\xcf\xfa\xed\xfe':  # thin 64-bit mach-o değilse (fat vb.) — cryptid okunamaz
        return None, len(b)
    ncmds = struct.unpack('<I', b[16:20])[0]
    off = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack('<II', b[off:off + 8])
        if cmd == 0x2C:  # LC_ENCRYPTION_INFO_64
            cryptid = struct.unpack('<I', b[off + 16:off + 20])[0]
            return cryptid, len(b)
        off += size
    return 0, len(b)  # şifreleme load command'ı yok = zaten şifresiz


# ----------------------------------------------------------------------------- ana akış
def main():
    print('ipaExtractor — jailbreak\'li cihazdan şifresi çözülmüş .ipa çekme aracı')
    print('-' * 64, flush=True)
    frida_ver = check_deps()

    print('Format: KULLANICI:IP:SIFRE   (örnek: root:192.168.1.103:alpine)', flush=True)
    creds = input('Kullanıcı adı, ip ve parolayı şu formatta giriniz (KULLANICI:IP:SIFRE): ').strip()
    m = re.match(r'^([^:\s]+):([^:\s]+):(.+)$', creds)
    if not m:
        print('[!] Hatalı format. Örnek: root:192.168.1.103:alpine  (kullanıcı, ip, şifre iki nokta ile ayrılır)')
        sys.exit(1)
    user, ip, password = m.group(1), m.group(2), m.group(3)
    print('[+] Kullanıcı: %s | IP: %s | Şifre: %s' % (user, ip, '*' * len(password)), flush=True)

    query = input('Uygulama ismini veya paket adını giriniz (örnek: ikon  ya da  com.enerjisa.bendenbize): ').strip()
    if not query:
        print('[!] Uygulama ismi/paket id boş olamaz.')
        sys.exit(1)

    out_dir = input('Dosyanın kopyalanacağı bilgisayar yolunu giriniz (örnek: /Users/tburakdirlik/Desktop/pentest/ipaExtractor): ').strip().rstrip('/')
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

    print('[i] SSH bağlantısı: %s@%s ...' % (user, ip))
    ssh = ssh_connect(ip, DEFAULT_SSH_PORT, user, password)
    print('[+] Bağlandı')

    rootless, frida_bin, plist = detect_jailbreak(ssh)
    print('[+] Jailbreak: %s' % ('rootless (/var/jb)' if rootless else 'rootful'))

    dev_frida = frida_server_version(ssh, frida_bin)
    if dev_frida:
        print('[+] Cihaz frida-server: %s | bilgisayar frida: %s' % (dev_frida, frida_ver))
        if dev_frida != frida_ver:
            print('[!] SÜRÜM UYUŞMAZLIĞI — dump başarısız olabilir. Kur: python3 -m pip install --user frida==%s' % dev_frida)
    else:
        print('[!] Cihazda frida-server bulunamadı (%s). Sileo -> https://build.frida.re -> Frida kur.' % frida_bin)
        sys.exit(1)

    ensure_frida_server(ssh, user, password, frida_bin, plist)

    local_port = free_local_port()
    fwd = Forwarder(ssh.get_transport(), local_port)
    fwd.start()
    print('[+] Tünel: 127.0.0.1:%d -> cihaz 127.0.0.1:%d' % (local_port, FRIDA_PORT))

    apps = list_apps(ssh)
    print('[i] Cihazda %d uygulama bulundu' % len(apps))
    app = choose_app(apps, query)

    out_ipa = os.path.join(out_dir, (app.get('display') or app.get('dir_name') or 'app').replace('/', '_'))
    print('[i] Dump başlıyor (uygulama cihazda başlatılacak, jailbreak uyarısı normal)...')
    cmd = [sys.executable, DUMP_PY,
           '-R', '127.0.0.1:%d' % local_port,
           '--ssh-transport', 'tcp',
           '-H', ip, '-p', str(DEFAULT_SSH_PORT), '-u', user, '-P', password,
           '-o', out_ipa,
           app['bundle_id']]
    try:
        rc = subprocess.call(cmd, cwd=LIB)
    finally:
        fwd.stop()
    final = out_ipa + '.ipa'
    if rc != 0 or not os.path.isfile(final):
        print('[!] Dump başarısız (çıkış kodu %s). Çıktı: %s' % (rc, final if os.path.isfile(final) else '(dosya yok)'))
        sys.exit(1)

    cryptid, _ = cryptid_of(final, app.get('exec', ''))
    size_mb = os.path.getsize(final) / 1e6
    print()
    print('[OK] %s  (%.1f MB)' % (final, size_mb))
    if cryptid == 0:
        print('[OK] Ana ikili şifresiz (cryptid=0) — statik analize hazır.')
    elif cryptid is None:
        print('[!] Ana ikilide cryptid okunamadı; IPA yine de kaydedildi.')
    else:
        print('[!] DİKKAT: cryptid=%s — ikili hâlâ şifreli görünüyor.' % cryptid)
    print('[i] Cihazda uygulama açık kaldıysa kapatabilirsin; frida-server arka planda çalışmaya devam eder.')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\n[i] İptal edildi.')
        sys.exit(130)
