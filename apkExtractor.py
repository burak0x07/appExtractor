#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
apkExtractor — Android cihazdan (ADB veya SSH üzerinden) APK çekme aracı.

Çalışma şekli (hepsi otomatik):
  * Bilgisayarda `adb` varsa ve bir cihaz bağlıysa (USB veya adb tcpip) ilk soruda ENTER'a basarak ADB kullanılır.
  * Yoksa SSH ile bağlanır (Termux sshd port 8022, SimpleSSHD, Magisk sshd modülü vb.).
  1. `pm list packages -3 -f` ile üçüncü taraf uygulamaları ve APK yollarını listeler
     (başarısızsa /data/app/*/*/base.apk taramasına düşer).
  2. Verilen isim/paket adıyla eşleştirir; birden fazla eşleşirse seçtirir.
  3. base.apk (+ varsa split APK'lar) dosyalarını çeker (ADB: adb pull / SSH: SFTP);
     izin hatasında root varsa `su -c cat` ile akıtarak yazar.
  4. ZIP imzası (PK) ve AndroidManifest.xml varlığını doğrular.

Gereksinimler (bilgisayar): ADB için `adb` (Android platform-tools); SSH için python3 + `pip3 install --user paramiko`
Kullanım:
  python3 apkExtractor.py
  Format: KULLANICI:IP:SIFRE[:PORT]   (örnek: root:192.168.1.50:alpine   Termux: u0_a123:192.168.1.50:sifre:8022)
  Kullanıcı adı, ip ve parolayı şu formatta giriniz (KULLANICI:IP:SIFRE):            ← ADB için boş geç
  Uygulama ismini veya paket adını giriniz (örnek: ikon  ya da  com.enerjisa.ikon): ikon
  Dosyanın kopyalanacağı bilgisayar yolunu giriniz (örnek: /Users/tburakdirlik/Desktop/pentest/apkExtractor): /Users/tburakdirlik/Desktop/pentest/apkExtractor
"""
import os
import re
import shutil
import struct
import subprocess
import sys
import zipfile
import posixpath

DEFAULT_SSH_PORT = 22


# ============================================================================= ADB taşıma katmanı
def find_adb():
    cands = [shutil.which('adb'), '/opt/homebrew/bin/adb', '/usr/local/bin/adb',
             os.path.expanduser('~/Library/Android/sdk/platform-tools/adb'),
             os.path.expanduser('~/Android/Sdk/platform-tools/adb')]
    for c in cands:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def adb_devices(adb):
    try:
        out = subprocess.run([adb, 'devices', '-l'], capture_output=True, text=True, timeout=20).stdout
    except Exception:  # noqa: BLE001
        return []
    devs = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == 'device':
            model = next((p.split(':', 1)[1] for p in parts if p.startswith('model:')), '?')
            devs.append((parts[0], model))
    return devs


class ADBTransport:
    desc = 'ADB'

    def __init__(self, adb, serial):
        self.adb, self.serial = adb, serial
        self.root = self.run('id -u')[0].strip() == '0'
        _, _, self.su_ok = self.run('su -c id', timeout=30)

    def run(self, cmd, timeout=120):
        try:
            p = subprocess.run([self.adb, '-s', self.serial, 'shell', cmd], capture_output=True, timeout=timeout)
            return p.stdout.decode('utf-8', 'replace'), p.stderr.decode('utf-8', 'replace'), p.returncode
        except subprocess.TimeoutExpired:
            return '', 'timeout', 124

    def read_bytes(self, cmd, timeout=300):
        try:
            p = subprocess.run([self.adb, '-s', self.serial, 'exec-out', cmd], capture_output=True, timeout=timeout)
            return p.stdout if p.returncode == 0 else b''
        except Exception:  # noqa: BLE001
            return b''

    def device_info(self):
        out, _, _ = self.run('getprop ro.product.model; getprop ro.build.version.release')
        m = out.strip().splitlines()
        return (m[0] if m else '?', m[1] if len(m) > 1 else '?')

    def pull(self, remote, local, use_su):
        """(ok, yöntem) — önce adb pull; yetki hatasında root/su ile akıt."""
        if not use_su:
            p = subprocess.run([self.adb, '-s', self.serial, 'pull', remote, local], capture_output=True, text=True, timeout=600)
            if p.returncode == 0 and os.path.isfile(local) and os.path.getsize(local) > 0:
                return True, 'adb pull'
        if not (self.root or self.su_ok):
            return False, 'yetkin yok (root/su gerekir)'
        cat = 'cat %s' % ("'" + remote.replace("'", "'\\''") + "'")
        cmd = cat if self.root else 'su -c %s' % ("'" + cat.replace("'", "'\\''") + "'")
        try:
            with open(local, 'wb') as f:
                p = subprocess.run([self.adb, '-s', self.serial, 'exec-out', cmd], stdout=f, stderr=subprocess.DEVNULL, timeout=600)
            ok = p.returncode == 0 and os.path.isfile(local) and os.path.getsize(local) > 0
            return ok, ('cat (root)' if self.root else 'su -c cat')
        except Exception:  # noqa: BLE001
            return False, 'su ile okunamadı'


# ============================================================================= SSH taşıma katmanı
def ssh_connect(ip, port, user, password):
    try:
        import paramiko
    except ImportError:  # pragma: no cover
        print('[!] SSH için paramiko eksik: python3 -m pip install --user paramiko   (veya ADB kullan: ilk soruda ENTER)')
        sys.exit(1)
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        if password:
            cli.connect(ip, port=port, username=user, password=password, look_for_keys=False, allow_agent=False,
                        timeout=15, banner_timeout=30, auth_timeout=30)
        else:
            cli.connect(ip, port=port, username=user, look_for_keys=True, allow_agent=True, timeout=15, banner_timeout=30, auth_timeout=30)
    except Exception as e:  # noqa: BLE001
        print('[!] SSH bağlantısı başarısız (%s@%s:%s): %s' % (user, ip, port, e))
        print('    Kontrol: cihaz aynı ağda mı, SSH sunucusu çalışıyor mu (Termux: sshd, port 8022), şifre doğru mu?')
        sys.exit(1)
    return SSHTransport(cli, '%s@%s:%s' % (user, ip, port))


class SSHTransport:
    def __init__(self, cli, desc):
        self.ssh, self.desc = cli, desc
        self.root = self.run('id -u')[0].strip() == '0'
        _, _, rc = self.run('su -c id 2>/dev/null', timeout=30)
        self.su_ok = rc == 0

    def run(self, cmd, timeout=120):
        _, out, err = self.ssh.exec_command(cmd, timeout=timeout)
        o = out.read().decode('utf-8', 'replace')
        e = err.read().decode('utf-8', 'replace')
        return o, e, out.channel.recv_exit_status()

    def read_bytes(self, cmd, timeout=300):
        try:
            _, out, _ = self.ssh.exec_command(cmd, timeout=timeout)
            return out.read()
        except Exception:  # noqa: BLE001
            return b''

    def device_info(self):
        out, _, _ = self.run('getprop ro.product.model; getprop ro.build.version.release 2>/dev/null')
        m = out.strip().splitlines()
        return (m[0] if m else '?', m[1] if len(m) > 1 else '?')

    def pull(self, remote, local, use_su):
        try:
            sftp = self.ssh.open_sftp()
            sftp.get(remote, local)
            sftp.close()
            if os.path.isfile(local) and os.path.getsize(local) > 0:
                return True, 'sftp'
        except Exception:  # noqa: BLE001
            pass
        if not (self.root or self.su_ok):
            return False, 'yetkin yok (root/su gerekir)'
        cat = 'cat %s' % ("'" + remote.replace("'", "'\\''") + "'")
        cmd = cat if self.root else 'su -c %s' % ("'" + cat.replace("'", "'\\''") + "'")
        _, out, _ = self.ssh.exec_command(cmd, timeout=600)
        with open(local, 'wb') as f:
            while True:
                chunk = out.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
        ok = os.path.isfile(local) and os.path.getsize(local) > 0
        return ok, ('cat (root)' if self.root else 'su -c cat')


# ============================================================================= ortak: liste / eşleme / doğrulama
def list_packages(t):
    out, err, rc = t.run('pm list packages -3 -f 2>/dev/null')
    pkgs = {}
    if rc == 0:
        last = None
        for line in out.splitlines():
            line = line.strip()
            if not line.startswith('package:'):
                continue
            rest = line[len('package:'):]
            if '=' in rest:                       # package:/path/base.apk=com.pkg
                path, pkg = rest.rsplit('=', 1)
                last = pkg.strip()
                pkgs.setdefault(last, []).append(path.strip())
            elif last:                            # split APK satırı: package:/path/split_config.xx.apk
                pkgs[last].append(rest.strip())
    if pkgs:
        return pkgs, 'pm list packages -3 -f'
    out, _, _ = t.run('ls /data/app/*/*/base.apk 2>/dev/null')
    for p in out.split():
        m = re.search(r'/data/app/[^/]+/([A-Za-z0-9_.]+?)-[A-Za-z0-9_~=+.-]+/base\.apk$', p)
        if m:
            pkgs.setdefault(m.group(1), []).append(p)
        elif p.endswith('.apk'):
            pkgs.setdefault(posixpath.basename(posixpath.dirname(p)).split('-')[0], []).append(p)
    return pkgs, '/data/app/*/*/base.apk taraması'


def package_version(t, pkg):
    out, _, _ = t.run("dumpsys package %s 2>/dev/null | grep -m1 versionName" % ("'" + pkg.replace("'", "'\\''") + "'"))
    m = re.search(r'versionName=([^\s]+)', out)
    return m.group(1) if m else '?'


def pm_paths(t, pkg):
    """`pm path` ile base + split APK yollarını döndürür (list çıktısında split'ler eksik olabilir)."""
    out, _, rc = t.run("pm path %s 2>/dev/null" % ("'" + pkg.replace("'", "'\\''") + "'"))
    paths = [l.strip()[len('package:'):] for l in out.splitlines() if l.strip().startswith('package:')]
    return paths if rc == 0 and paths else []


def match_packages(pkgs, query):
    q = query.strip().lower()
    exact = [p for p in pkgs if p.lower() == q]
    return exact or [p for p in pkgs if q in p.lower()]


# ---- uygulama adı (label) araması: APK içinden manifest + resources.arsc okunur, cihazda unzip gerekmez ----
def _read_range(t, path, start, length):
    cmd = "tail -c +%d '%s' 2>/dev/null </dev/null | head -c %d" % (start + 1, path.replace("'", "'\\''"), length)
    return t.read_bytes(cmd)


def read_zip_entry(t, path, entry, tail_size=131072):
    """APK'nın merkezi dizinini (dosya sonundan) okuyup entry'nin içeriğini döndürür; cihazda sadece stat/tail/head kullanır."""
    return read_zip_entries(t, path, [entry], tail_size).get(entry)


def read_zip_entries(t, path, entries, tail_size=131072):
    """Birden çok entry'yi tek merkezî dizin okumasıyla getirir: {name: bytes}. Cihazda unzip gerekmez."""
    import zlib
    q = path.replace("'", "'\\''")
    while tail_size <= 16 * 1024 * 1024:
        # stat + dosya sonu tek çağrıda: ilk satır boyut, gerisi bayt
        raw = t.read_bytes("stat -c %%s '%s'; tail -c %d '%s' 2>/dev/null </dev/null" % (q, tail_size, q))
        nl = raw.find(b'\n')
        try:
            fsize = int(raw[:nl].strip().split()[-1])
        except (ValueError, IndexError):
            return {}
        tail = raw[nl + 1:]
        base = fsize - len(tail)
        eocd = tail.rfind(b'PK\x05\x06')
        if eocd < 0 or eocd + 22 > len(tail) or _u32(tail, eocd + 16) < base:
            tail_size *= 8
            continue
        n_entries = _u16(tail, eocd + 10)
        i = _u32(tail, eocd + 16) - base
        found = {}
        for _ in range(n_entries):
            if tail[i:i + 4] != b'PK\x01\x02':
                break
            method = _u16(tail, i + 10)
            csize = _u32(tail, i + 20)
            nlen, elen, clen = struct.unpack('<HHH', tail[i + 28:i + 34])
            lho = _u32(tail, i + 42)
            name = tail[i + 46:i + 46 + nlen].decode('utf-8', 'replace')
            if name in entries:
                # yerel başlık + sıkıştırılmış veri tek okumada
                hdr = t.read_bytes("tail -c +%d '%s' 2>/dev/null </dev/null | head -c %d" % (lho + 1, q, 30 + 1024 + csize))
                if len(hdr) >= 30 and hdr[:4] == b'PK\x03\x04':
                    fn, ex = struct.unpack('<HH', hdr[26:30])
                    data = hdr[30 + fn + ex:30 + fn + ex + csize]
                    if method == 8:
                        try:
                            data = zlib.decompress(data, -15)
                        except Exception:  # noqa: BLE001
                            data = None
                    if data:
                        found[name] = data
            i += 46 + nlen + elen + clen
        return found
    return {}


def _norm(s):
    import unicodedata
    s = unicodedata.normalize('NFKD', s)
    return ''.join(c for c in s if not unicodedata.combining(c)).casefold()


def _string_pool(data):
    """Kaynak tablosu (resources.arsc) veya binary AndroidManifest.xml içinden ilk string pool chunk'ın stringlerini döndürür."""
    import struct
    out = []
    if len(data) < 16:
        return out
    i = struct.unpack('<H', data[2:4])[0]
    while i + 8 <= len(data):
        ctype, chs, csz = struct.unpack('<HHI', data[i:i + 8])
        if ctype == 0x0001:
            cnt, _sty, flags, sstart, _ststart = struct.unpack('<IIIII', data[i + 8:i + 28])
            offs = struct.unpack('<%dI' % cnt, data[i + 28:i + 28 + 4 * cnt])
            utf8 = bool(flags & 0x100)
            base = i + sstart
            for o in offs:
                p = base + o
                try:
                    if utf8:
                        n1 = data[p]; p += 1
                        if n1 & 0x80:
                            n1 = ((n1 & 0x7F) << 8) | data[p]; p += 1
                        n2 = data[p]; p += 1
                        if n2 & 0x80:
                            n2 = ((n2 & 0x7F) << 8) | data[p]; p += 1
                        out.append(data[p:p + n2].decode('utf-8', 'replace'))
                    else:
                        n1 = struct.unpack('<H', data[p:p + 2])[0]; p += 2
                        if n1 & 0x8000:
                            n1 = ((n1 & 0x7FFF) << 16) | struct.unpack('<H', data[p:p + 2])[0]; p += 2
                        out.append(data[p:p + 2 * n1].decode('utf-16-le', 'replace'))
                except Exception:  # noqa: BLE001
                    pass
            break
        if csz == 0:
            break
        i += csz
    return out


def _u16(d, o):
    return struct.unpack('<H', d[o:o + 2])[0]


def _u32(d, o):
    return struct.unpack('<I', d[o:o + 4])[0]


def _manifest_labels(man):
    """Binary AndroidManifest.xml: <application>/<activity> android:label değerleri → [(tag, dataType, data, rawString)]."""
    import struct
    strings = _string_pool(man)
    out = []
    i = _u16(man, 2)
    n = len(man)
    while i + 8 <= n:
        ctype, chs, csz = struct.unpack('<HHI', man[i:i + 8])
        if ctype == 0x0102:
            ext = i + chs                                   # ResXMLTree_attrExt
            name_idx = _u32(man, ext + 4)
            attr_start = _u16(man, ext + 8)
            attr_count = _u16(man, ext + 12)
            tag = strings[name_idx] if name_idx < len(strings) else ''
            if tag in ('application', 'activity', 'activity-alias') and attr_count:
                a0 = ext + attr_start
                asz = _u16(man, ext + 10) or 20
                for k in range(attr_count):
                    a = a0 + k * asz
                    if a + 20 > n:
                        break
                    an_idx = _u32(man, a + 4)
                    if an_idx < len(strings) and strings[an_idx] == 'label':
                        raw = _u32(man, a + 8)
                        dt = man[a + 15]
                        dval = _u32(man, a + 16)
                        out.append((tag, dt, dval, strings[raw] if raw != 0xFFFFFFFF and raw < len(strings) else None))
        if csz == 0:
            break
        i += csz
    return out


def _resolve_res(arsc, resid, gstrings):
    """resources.arsc içinden @0x7fTTTEEEE string kaynağını çözer (varsayılan konfigürasyon tercih edilir)."""
    import struct
    pkg_id, type_id, entry_id = (resid >> 24) & 0xFF, (resid >> 16) & 0xFF, resid & 0xFFFF
    i = _u16(arsc, 2)
    n = len(arsc)
    while i + 8 <= n:
        ctype, chs, csz = struct.unpack('<HHI', arsc[i:i + 8])
        if ctype == 0x0200 and _u32(arsc, i + 8) == pkg_id:
            end = i + csz
            j = i + chs
            best = None
            while j + 8 <= end:
                t2, h2, s2 = struct.unpack('<HHI', arsc[j:j + 8])
                if t2 == 0x0201 and arsc[j + 8] == type_id:
                    entry_count, entries_start = _u32(arsc, j + 12), _u32(arsc, j + 16)
                    lang = arsc[j + 28:j + 30]                      # ResTable_config.language
                    if entry_id < entry_count:
                        off_i = j + h2 + 4 * entry_id
                        if off_i + 4 <= end:
                            eoff = _u32(arsc, off_i)
                            if eoff != 0xFFFFFFFF:
                                e = j + entries_start + eoff
                                e_size, e_flags = _u16(arsc, e), _u16(arsc, e + 2)
                                if not (e_flags & 1):
                                    val = e + e_size
                                    if arsc[val + 3] == 0x03 and _u32(arsc, val + 4) < len(gstrings):
                                        s = gstrings[_u32(arsc, val + 4)]
                                        if lang == b'\x00\x00':
                                            return s
                                        if best is None:
                                            best = s
                if s2 == 0:
                    break
                j += s2
            return best
        if csz == 0:
            break
        i += csz
    return None


def app_labels(t, apk):
    """Uygulamanın görünen adı: önce <application android:label>, sonra aktivite etiketleri."""
    data = read_zip_entries(t, apk, ['AndroidManifest.xml', 'resources.arsc'])
    man = data.get('AndroidManifest.xml')
    if not man:
        return []
    entries = _manifest_labels(man)
    arsc, gstr = data.get('resources.arsc') or b'', []
    out = []
    for tag, dt, d, raw in entries:
        try:
            if dt == 0x03 and raw:
                out.append(raw)
            elif dt == 0x01 and arsc:
                if not gstr:
                    gstr = _string_pool(arsc)
                s = _resolve_res(arsc, d, gstr)
                if s:
                    out.append(s)
        except Exception:  # noqa: BLE001
            pass
    return out


def label_search(t, pkgs, query):
    """Paket adı eşleşmediyse: gerçek uygulama adı (manifest label → resources.arsc) ile karşılaştırır.
    Puan: ad birebir eşleşme 3, kelime olarak geçmesi 1; en yüksek puanlılar döner. Paketler paralel taranır."""
    from concurrent.futures import ThreadPoolExecutor
    q = _norm(query)
    word = re.compile(r'(^|[^0-9a-z])%s([^0-9a-z]|$)' % re.escape(q))

    def score(pkg):
        best = 0
        try:
            for lab in app_labels(t, pkgs[pkg][0]):
                nl = _norm(lab)
                if nl == q:
                    best = max(best, 3)
                elif word.search(nl):
                    best = max(best, 1)
        except Exception:  # noqa: BLE001
            pass
        return best, pkg

    with ThreadPoolExecutor(max_workers=6) as ex:
        scored = [r for r in ex.map(score, sorted(pkgs)) if r[0]]
    if not scored:
        return []
    top = max(s for s, _ in scored)
    return [p for s, p in scored if s == top]


def choose_package(t, pkgs, query):
    hits = match_packages(pkgs, query)
    if not hits:
        print('[i] Paket adında eşleşme yok; uygulama adı APK\'ların içinde aranıyor (%d paket, birkaç saniye)...' % len(pkgs), flush=True)
        hits = label_search(t, pkgs, query)
        if hits:
            print('[i] Uygulama adı eşleşmesi: %s' % ', '.join(hits))
    if not hits:
        print('[!] "%s" ile eşleşen paket yok. Cihazdaki üçüncü taraf uygulamalar:' % query)
        for p in sorted(pkgs):
            print('    ' + p)
        sys.exit(1)
    if len(hits) == 1:
        print('[+] Paket: %s  (%s)' % (hits[0], package_version(t, hits[0])))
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


def is_apk(path):
    try:
        with open(path, 'rb') as f:
            if f.read(4) != b'PK\x03\x04':
                return False, 'ZIP imzası yok (yarım inmiş olabilir)'
        with zipfile.ZipFile(path) as z:
            if 'AndroidManifest.xml' not in set(z.namelist()):
                return False, 'AndroidManifest.xml yok'
            bad = z.testzip()                     # her girdinin CRC'si: yarım/bozuk içeriği yakalar
            if bad is not None:
                return False, 'bozuk içerik: %s' % bad
        return True, 'OK'
    except Exception as e:  # noqa: BLE001
        return False, str(e)


# ============================================================================= ana akış
def main():
    print('apkExtractor — Android cihazdan (ADB / SSH) APK çekme aracı')
    print('-' * 64, flush=True)

    adb = find_adb()
    devs = adb_devices(adb) if adb else []
    if devs:
        print('[i] ADB cihazı bulundu: %s (%s)%s' % (devs[0][1], devs[0][0], '  [+%d cihaz daha, ilki kullanılır]' % (len(devs) - 1) if len(devs) > 1 else ''))

    print('Format: KULLANICI:IP:SIFRE[:PORT]   (örnek: root:192.168.1.50:alpine   Termux: u0_a123:192.168.1.50:sifre:8022)', flush=True)
    prompt = 'Kullanıcı adı, ip ve parolayı şu formatta giriniz (KULLANICI:IP:SIFRE)%s: ' % ('  [ADB için boş geç]' if devs else '')
    creds = input(prompt).strip()

    if not creds and devs:
        t = ADBTransport(adb, devs[0][0])
        print('[+] ADB ile bağlanıldı: %s' % devs[0][0])
    else:
        m = re.match(r'^([^:\s]+):([^:\s]+):([^:]*)(?::(\d+))?$', creds)
        if not m:
            print('[!] Hatalı format. Örnek: root:192.168.1.50:alpine  (kullanıcı, ip, şifre iki nokta ile ayrılır; port isteğe bağlı)')
            sys.exit(1)
        user, ip, password, port = m.group(1), m.group(2), m.group(3), int(m.group(4) or DEFAULT_SSH_PORT)
        print('[+] Kullanıcı: %s | IP: %s:%s | Şifre: %s' % (user, ip, port, '*' * len(password) if password else '(anahtar)'), flush=True)
        print('[i] SSH bağlantısı: %s@%s:%s ...' % (user, ip, port))
        t = ssh_connect(ip, port, user, password)
        print('[+] Bağlandı')

    print('[+] Kullanıcı: %s%s' % ('root' if t.root else 'root değil', ' | su kullanılabilir' if (not t.root and t.su_ok) else ''))
    model, android = t.device_info()
    if model != '?':
        print('[+] Cihaz: %s | Android %s' % (model, android))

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

    pkgs, how = list_packages(t)
    print('[i] Cihazda %d üçüncü taraf paket bulundu (%s)' % (len(pkgs), how))
    if not pkgs:
        print('[!] Paket listesi alınamadı. `pm` çalışmıyor olabilir; yetkileri kontrol et (root önerilir).')
        sys.exit(1)
    pkg = choose_package(t, pkgs, query)
    paths = pm_paths(t, pkg) or pkgs[pkg]
    failed = []

    def pull_checked(remote, local, etiket):
        """Çek, doğrula, sonucu yazdır. Eksik/bozuksa failed listesine ekler."""
        ok, how = t.pull(remote, local, use_su=False)
        if not ok:
            ok, how = t.pull(remote, local, use_su=True)
        if not ok:
            print('    [!] %s çekilemedi (%s)' % (etiket, how))
            failed.append('%s (çekilemedi)' % etiket)
            return
        good, msg = is_apk(local)
        print('    [%s] %s  (%.1f MB, %s) — %s' % ('+' if good else '!', local, os.path.getsize(local) / 1e6, how, msg))
        if not good:
            failed.append('%s (%s)' % (etiket, msg))

    local_base = os.path.join(out_dir, pkg + '.apk')
    base_remote = next((p for p in paths if p.endswith('base.apk')), paths[0])
    print('[i] Çekiliyor: %s' % base_remote)
    pull_checked(base_remote, local_base, 'base.apk')
    if failed:   # base çekilemediyse ya da bozuksa devam etmenin anlamı yok
        print('\n[HATA] Ana APK alınamadı: %s' % failed[0])
        print('       Root izni ver (Magisk: su istemi) ya da root kullanıcı ile tekrar dene.')
        sys.exit(1)

    splits = [p for p in paths if p != base_remote]
    if splits:
        sdir = os.path.join(out_dir, pkg + '_splits')
        os.makedirs(sdir, exist_ok=True)
        for sp in splits:
            pull_checked(sp, os.path.join(sdir, posixpath.basename(sp)), posixpath.basename(sp))
        print('[i] Split APK\'lar %s altına alındı.' % sdir)

    print()
    if failed:
        print('[HATA] %d dosya eksik ya da bozuk: %s' % (len(failed), ', '.join(failed)))
        print('       Çıktı eksik; jadx/apktool için base.apk yeter ama başka cihaza kurulamaz. Yeniden çekmen önerilir.')
        sys.exit(1)
    print('[OK] %s — tüm dosyalar sağlam.' % local_base)
    if splits:
        print('[i] jadx/apktool için base.apk yeterli. Başka cihaza kurmak için: adb install-multiple %s %s/*.apk' % (local_base, os.path.join(out_dir, pkg + '_splits')))


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\n[i] İptal edildi.')
        sys.exit(130)
