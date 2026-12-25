#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ipaExtractor — jailbreak'li iPhone/iPad'den (kablo ya da Wi-Fi üzerinden, SSH + frida) şifresi çözülmüş .ipa çekme aracı.

Çalışma şekli (hepsi otomatik):
  1. SSH ile cihaza bağlanır (paramiko), jailbreak türünü (rootless /var/jb veya rootful) tespit eder.
  2. frida-server cihazda çalışmıyorsa launchd üzerinden başlatır (root değilse sudo kullanır).
  3. Cihazdaki 127.0.0.1:27042'yi (frida-server) bilgisayarına SSH üzerinden tüneller.
  4. /var/containers/Bundle/Application altındaki tüm uygulamaları listeler, verilen isim/paket id ile eşleştirir.
  5. Uygulama açıksa kapatır, frida-ios-dump ile cihazda temiz başlatıp şifresini çözer, .ipa olarak paketler.
  6. IPA içindeki BÜTÜN ikililerin (ana ikili, framework, eklenti) cryptid değerine bakar.

Gereksinimler (bilgisayar): python3 + `pip3 install --user frida paramiko scp tqdm`
  - frida sürümü cihazdaki frida-server ile AYNI olmalı (araç kontrol eder, farklıysa sorar).
  - yanında `ipaExtractor_lib/` klasörü olmalı (dump.py, dump.js, node_modules/frida-objc-bridge):
      git clone https://github.com/AloneMonkey/frida-ios-dump.git ipaExtractor_lib
      cd ipaExtractor_lib && npm install
Cihazda: OpenSSH (Sileo) + Frida (https://build.frida.re reposu). Ekran kilitli olmamalı.

Kullanım:
  python3 ipaExtractor.py        (veya  ./ipaExtractor.py)
  Bağlantı formatı: KULLANICI:IP[:PORT]
    Kablo : önce `iproxy -s 127.0.0.1 2222:22`, sonra  mobile:127.0.0.1:2222
    Wi-Fi : mobile:192.168.1.103   (port yazılmazsa 22)
  Şifre ayrıca ve gizli sorulur. Boş bırakılırsa bilgisayardaki SSH anahtarı kullanılır.
  Eski format (KULLANICI:IP:SIFRE[:PORT]) da çalışır, ama şifre ekranda görünür.
Çıktı: <klasör>/<uygulama>-<sürüm>.ipa  (aynı ad varsa -2, -3 eklenir, üzerine yazılmaz)
"""
import getpass
import json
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
        print('    Kur (betiğin olduğu klasörde):')
        print('      cd "%s"' % HERE)
        print('      git clone https://github.com/AloneMonkey/frida-ios-dump.git ipaExtractor_lib')
        print('      cd ipaExtractor_lib && npm install')
        sys.exit(1)
    if not os.path.isdir(os.path.join(LIB, 'node_modules', 'frida-objc-bridge')):
        print('[!] frida-objc-bridge eksik. Kur: cd "%s" && npm install' % LIB)
        sys.exit(1)
    return frida_ver


# ----------------------------------------------------------------------------- bağlantı bilgisi
def parse_creds(text):
    """KULLANICI:IP[:PORT] çözer. Eski KULLANICI:IP:SIFRE[:PORT] biçimini de tanır.

    (kullanıcı, ip, port, şifre) döner; şifre None ise ayrıca sorulmalıdır. Hatalıysa None döner.
    """
    parts = text.strip().split(':')
    if len(parts) < 2 or not parts[0] or not parts[1] or re.search(r'\s', parts[0] + parts[1]):
        return None

    def is_port(s):
        return s.isascii() and s.isdigit() and 0 < int(s) < 65536

    user, ip, rest = parts[0], parts[1], parts[2:]
    if not rest:
        return user, ip, DEFAULT_SSH_PORT, None
    if len(rest) == 1 and is_port(rest[0]):
        return user, ip, int(rest[0]), None
    if len(rest) > 1 and is_port(rest[-1]):
        return user, ip, int(rest[-1]), ':'.join(rest[:-1])
    return user, ip, DEFAULT_SSH_PORT, ':'.join(rest)


# ----------------------------------------------------------------------------- SSH yardımcıları
def ssh_connect(ip, port, user, password):
    import paramiko
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    use_keys = not password
    try:
        cli.connect(ip, port=port, username=user, password=password or None, look_for_keys=use_keys,
                    allow_agent=use_keys, timeout=15, banner_timeout=30, auth_timeout=30)
    except Exception as e:  # noqa: BLE001
        print('[!] SSH bağlantısı başarısız (%s@%s:%s): %s' % (user, ip, port, e))
        print('    Kontrol: cihaz jailbreak\'li mi, OpenSSH kurulu mu, şifre doğru mu?')
        print('    Kabloyla bağlanıyorsan iproxy açık mı: iproxy -s 127.0.0.1 2222:22')
        sys.exit(1)
    return cli


def run(ssh, cmd, timeout=60, stdin=None):
    inp, out, err = ssh.exec_command(cmd, timeout=timeout)
    if stdin is not None:
        inp.write(stdin)
        inp.flush()
        inp.channel.shutdown_write()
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
            o, e, rc = run(ssh, load, timeout=30)
        else:
            if not password:
                password = getpass.getpass('sudo şifresi (yazarken görünmez): ')
            # şifre komut satırına değil, sudo'nun girdisine yazılır
            o, e, rc = run(ssh, "sudo -S -p '' %s" % load, timeout=30, stdin=password + '\n')
        if rc != 0:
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
                    'short': str(pl.get('CFBundleShortVersionString', '') or pl.get('CFBundleVersion', '')),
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
def macho_cryptids(data):
    """Mach-O içindeki her mimarinin cryptid değeri; Mach-O değilse None (0 = şifresiz)."""
    def thin(b):
        is64 = b[:4] == b'\xcf\xfa\xed\xfe'
        if not is64 and b[:4] != b'\xce\xfa\xed\xfe':
            return None
        ncmds, off = struct.unpack('<I', b[16:20])[0], 32 if is64 else 28
        for _ in range(ncmds):
            if off + 8 > len(b):
                break
            cmd, size = struct.unpack('<II', b[off:off + 8])
            if cmd in (0x21, 0x2C):  # LC_ENCRYPTION_INFO / LC_ENCRYPTION_INFO_64
                return struct.unpack('<I', b[off + 16:off + 20])[0]
            if size < 8:
                break
            off += size
        return 0  # şifreleme bilgisi yok = zaten şifresiz

    if data[:4] == b'\xca\xfe\xba\xbe':  # birden fazla mimari (fat)
        n = struct.unpack('>I', data[4:8])[0]
        if not 0 < n < 16:
            return None
        res = []
        for i in range(n):
            off = struct.unpack('>I', data[16 + i * 20:20 + i * 20])[0]
            res.append(thin(data[off:off + (1 << 20)]))
        return [c for c in res if c is not None] or None
    c = thin(data)
    return None if c is None else [c]


def scan_ipa(zip_path, exec_name):
    """(ana ikili şifresiz mi, hâlâ şifreli ikililerin listesi, bakılan ikili sayısı) döner.

    İlk değer ana ikili bulunamaz/okunamazsa None olur.
    """
    main_ok, encrypted, total = None, [], 0
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            if info.is_dir() or info.file_size < 32:
                continue
            with z.open(info) as f:
                head = f.read(4)
                if head == b'\xca\xfe\xba\xbe':
                    data = head + f.read()
                elif head in (b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe'):
                    data = head + f.read(1 << 20)
                else:
                    continue
            ids = macho_cryptids(data)
            if ids is None:
                continue
            total += 1
            clean = not any(ids)
            parts = info.filename.split('/')
            if len(parts) == 3 and parts[0] == 'Payload' and parts[2] == exec_name:
                main_ok = clean
            if not clean:
                encrypted.append('/'.join(parts[2:]))
    return main_ok, encrypted, total


def unique_base(base):
    """<base>.ipa doluysa -2, -3 ... ekler; uzantısız yolu döner."""
    n, cand = 2, base
    while os.path.exists(cand + '.ipa'):
        cand = '%s-%d' % (base, n)
        n += 1
    return cand


def close_running_app(local_port, bundle_id):
    """Uygulama açıksa kapatır: arka planda uyuyan uygulamaya frida bağlanamaz, dump.py temiz başlatsın."""
    import frida
    address = '127.0.0.1:%d' % local_port
    manager = frida.get_device_manager()
    try:
        device = manager.add_remote_device(address)
        pid = next((a.pid for a in device.enumerate_applications() if a.identifier == bundle_id and a.pid), None)
        if pid:
            print('[i] Uygulama zaten açık, temiz başlatmak için kapatılıyor...', flush=True)
            device.kill(pid)
            for _ in range(10):
                time.sleep(0.5)
                if not any(a.pid for a in device.enumerate_applications() if a.identifier == bundle_id):
                    break
    except Exception as e:  # noqa: BLE001
        print('[!] Uygulama kapatılamadı (%s). Hata alırsan telefonda elle kapatıp tekrar dene.' % e)
    finally:
        try:
            manager.remove_remote_device(address)
        except Exception:  # noqa: BLE001
            pass


# dump.py'ye argümanlar stdin'den verilir; şifre işlem listesinde (ps) görünmez.
DUMP_RUNNER = ('import sys, json, runpy; a = json.loads(sys.stdin.readline()); sys.argv = a; '
               'runpy.run_path(a[0], run_name="__main__")')


def run_dump(args):
    p = subprocess.Popen([sys.executable, '-c', DUMP_RUNNER], cwd=LIB, stdin=subprocess.PIPE)
    try:
        p.stdin.write((json.dumps([DUMP_PY] + args) + '\n').encode('utf-8'))
        p.stdin.close()
        return p.wait()
    except KeyboardInterrupt:
        p.wait()  # dump.py kendi temizliğini yapsın
        raise


# ----------------------------------------------------------------------------- ana akış
def main():
    print('ipaExtractor — jailbreak\'li cihazdan şifresi çözülmüş .ipa çekme aracı')
    print('-' * 64, flush=True)
    frida_ver = check_deps()

    print('Format: KULLANICI:IP[:PORT]   (kablo: mobile:127.0.0.1:2222   Wi-Fi: mobile:192.168.1.103)', flush=True)
    creds = parse_creds(input('Bağlantı bilgisi: '))
    if not creds:
        print('[!] Hatalı format. Örnek: mobile:127.0.0.1:2222  ya da  mobile:192.168.1.103')
        return 1
    user, ip, port, password = creds
    if password is None:
        password = getpass.getpass('Şifre (yazarken görünmez; SSH anahtarı için boş bırak): ')
    elif password:
        print('[i] Şifreyi bağlantı bilgisine yazdın, ekranda göründü. Bir dahakine boş geç, ayrıca gizli sorulur.')
    print('[+] Kullanıcı: %s | IP: %s:%s | Giriş: %s' % (user, ip, port, 'şifre' if password else 'SSH anahtarı'), flush=True)

    query = input('Uygulama adı ya da paket adı (örnek: ikon  ya da  com.enerjisa.bendenbize): ').strip()
    if not query:
        print('[!] Uygulama ismi/paket id boş olamaz.')
        return 1

    out_dir = input('Kaydedilecek klasör (örnek: ~/Desktop/ipa): ').strip()
    if not out_dir:
        print('[!] Çıktı yolu boş olamaz.')
        return 1
    out_dir = os.path.abspath(os.path.expanduser(out_dir))
    print('[+] Çıktı klasörü: %s' % out_dir, flush=True)
    try:
        os.makedirs(out_dir, exist_ok=True)
    except PermissionError:
        print('[!] %s oluşturulamadı (macOS izni). Terminal\'e "Desktop/Dosyalar" erişimi ver ya da başka yol seç.' % out_dir)
        return 1
    except OSError as e:
        print('[!] Çıktı yolu oluşturulamadı: %s' % e)
        return 1

    print('[i] SSH bağlantısı: %s@%s:%s ...' % (user, ip, port), flush=True)
    ssh = ssh_connect(ip, port, user, password)
    try:
        return extract(ssh, (user, ip, port, password), query, out_dir, frida_ver)
    finally:
        ssh.close()


def extract(ssh, creds, query, out_dir, frida_ver):
    user, ip, port, password = creds
    print('[+] Bağlandı')

    rootless, frida_bin, plist = detect_jailbreak(ssh)
    print('[+] Jailbreak: %s' % ('rootless (/var/jb)' if rootless else 'rootful'))

    dev_frida = frida_server_version(ssh, frida_bin)
    if dev_frida:
        print('[+] Cihaz frida-server: %s | bilgisayar frida: %s' % (dev_frida, frida_ver))
        if dev_frida != frida_ver:
            print('[!] SÜRÜM UYUŞMAZLIĞI — dump büyük ihtimalle başarısız olur.')
            print('    Kur: python3 -m pip install --user frida==%s' % dev_frida)
            if input('Yine de devam edilsin mi? (e/H): ').strip().lower() not in ('e', 'evet'):
                return 1
    else:
        print('[!] Cihazda frida-server bulunamadı (%s). Sileo -> https://build.frida.re -> Frida kur.' % frida_bin)
        return 1

    ensure_frida_server(ssh, user, password, frida_bin, plist)

    local_port = free_local_port()
    fwd = Forwarder(ssh.get_transport(), local_port)
    fwd.start()
    print('[+] Tünel: 127.0.0.1:%d -> cihaz 127.0.0.1:%d' % (local_port, FRIDA_PORT))

    apps = list_apps(ssh)
    print('[i] Cihazda %d uygulama bulundu' % len(apps))
    app = choose_app(apps, query)

    if not app.get('bundle_id'):
        print('[!] Uygulamanın Info.plist dosyası okunamadı, çekilemiyor: %s' % app['dir'])
        return 1
    name = app.get('display') or app['dir_name']
    if app.get('short'):
        name += '-' + app['short']
    out_ipa = unique_base(os.path.join(out_dir, re.sub(r'[/\\:\x00-\x1f]', '_', name)))
    print('[i] Dump başlıyor. Telefonun ekranı açık kalsın, uygulama kendiliğinden açılacak...', flush=True)
    try:
        close_running_app(local_port, app['bundle_id'])
        rc = run_dump(['-R', '127.0.0.1:%d' % local_port,
                       '--ssh-transport', 'tcp',
                       '-H', ip, '-p', str(port), '-u', user, '-P', password or '',
                       '-o', out_ipa,
                       app['bundle_id']])
    finally:
        fwd.stop()
    final = out_ipa + '.ipa'
    if rc != 0 or not os.path.isfile(final):
        print('[HATA] Dump başarısız (çıkış kodu %s).' % rc)
        print('       Telefonun kilidini aç, uygulamayı tamamen kapat ve tekrar dene. Jailbreak algılayan uygulamalar kendini kapatabilir.')
        return 1

    main_ok, encrypted, total = scan_ipa(final, app.get('exec', ''))
    print()
    print('[i] %s  (%.1f MB, %d ikili kontrol edildi)' % (final, os.path.getsize(final) / 1e6, total))
    if main_ok is False:
        print('[HATA] Ana ikili hâlâ şifreli, IPA statik analize uygun değil.')
    elif main_ok is None:
        print('[!] Ana ikili kontrol edilemedi; IPA kaydedildi ama şifresiz olduğu doğrulanamadı.')
    elif encrypted:
        print('[OK] Ana ikili şifresiz. Ancak %d ek ikili hâlâ şifreli:' % len(encrypted))
        for e in encrypted:
            print('     - ' + e)
    else:
        print('[OK] Bütün ikililer şifresiz (cryptid=0) — statik analize hazır.')
    print('[i] Uygulama telefonda açık kaldıysa kapatabilirsin; frida-server arka planda çalışmaya devam eder.')
    return 0 if main_ok else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print('\n[i] İptal edildi.')
        sys.exit(130)
