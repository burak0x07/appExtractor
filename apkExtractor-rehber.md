# apkExtractor Rehberi (macOS + Android)

> Bu rehber **macOS** içindir. apkExtractor yalnızca **Android** cihazlarla çalışır, iPhone'dan uygulama çekemez.

## Nedir, ne işe yarar?

apkExtractor, Android telefonda yüklü bir uygulamanın kurulum dosyalarını (**APK**) Mac'e kopyalayan bir Python betiğidir. Çektiğin APK'yı jadx ya da apktool gibi araçlarla inceleyebilirsin.

Telefona iki yoldan bağlanabilir: **kabloyla ADB** ya da **Wi-Fi'dan SSH**. Yüklü uygulamaları listeler, aradığını bulur, APK'larını (parçalı uygulamalarda bütün parçalarını) indirir ve her birinin sağlam olduğunu doğrular. Telefondaki uygulamayı silmez ya da değiştirmez.

## Neler gerekiyor?

İki yoldan biri yeterli:

- **ADB (kablo, en kolay):** Mac'te `adb` kurulu olmalı (`brew install --cask android-platform-tools`). Telefonda **USB hata ayıklama** açık olmalı.
- **SSH (Wi-Fi):** Mac'te `paramiko` paketi, telefonda çalışan bir SSH sunucusu (örneğin Termux). Root şart değil, ama bazı APK'lar yalnızca root ile okunabilir.

## Kurulum (bir kere yapılır)

### Mac'te

Terminal'i açıp (Cmd + Boşluk → Terminal) betiği indir:

```bash
mkdir -p ~/pentest && curl -fsSL -o ~/pentest/apkExtractor.py https://raw.githubusercontent.com/burak0x07/Mobile-Pentest-Toolkit/refs/heads/main/apkExtractor.py
```

ADB için:

```bash
brew install --cask android-platform-tools
```

SSH yolunu kullanacaksan ayrıca:

```bash
python3 -m pip install --user paramiko
```

### Android'de (yalnızca SSH yolu için)

ADB kullanacaksan bu bölümü atlayabilirsin. SSH için en kolayı **Termux**: `pkg install openssh`, sonra `passwd` ile parola belirle, `whoami` ile kullanıcı adını öğren, `sshd` ile başlat (port **8022**).

## Nasıl çalıştırılır?

```bash
python3 ~/pentest/apkExtractor.py
```

Betik önce Mac'e kabloyla bağlı bir ADB cihazı olup olmadığına bakar. Varsa ilk soruda **boş bırakıp Enter'a basman** yeterli, ADB ile bağlanır. Yoksa SSH bilgisi istersin.

| Soru | Ne yazılır? | Örnek |
|---|---|---|
| Bağlantı bilgisi | ADB için boş bırak; SSH için `KULLANICI:IP:SIFRE[:PORT]` | `u0_a123:192.168.1.50:parolam:8022` |
| Uygulama | Paket adı, bir parçası ya da **ekrandaki adı** | `ikon` veya `com.enerjisa.ikon` |
| Kayıt klasörü | Mac'teki klasör, yoksa oluşturulur | `~/Desktop/apk` |

- SSH'ta port yazmazsan **22** kullanılır; Termux için sonuna `:8022` eklemen gerekir.
- Paket adı tutmazsa betik, uygulamanın **ekranda görünen adını** APK'ların içinde arar (örneğin `ikon` yazınca "İkon" adlı uygulamayı bulur). Bu birkaç saniye sürebilir.
- Birden fazla eşleşme olursa numaralı liste çıkar, istediğinin numarasını yazarsın.
- Root gereken bir APK'da telefon Magisk root izni sorabilir.

## Çıktıyı nasıl okumalısın?

- **Tek parça uygulama** → `klasör/paket.apk`
- **Parçalı uygulama** → `klasör/paket.apk` (ana dosya) ve yanında `klasör/paket_splits/` klasöründe parçalar. jadx ile incelemek için `paket.apk` yeterlidir.

**Sonuç satırına dikkat et:**

- `[OK] ... tüm dosyalar sağlam` → her şey indi ve doğrulandı.
- `[HATA] ... eksik ya da bozuk` → en az bir dosya yarım indi ya da bozuk. Her dosyanın yanındaki `[+]` sağlam, `[!]` sorunlu demektir. Başka cihaza kurmak istiyorsan yeniden çekmen gerekir; sadece kod inceleyeceksen `base.apk` sağlamsa iş görür.

## Sorun çıkarsa

- **ADB cihazı görünmüyor:** Telefonda USB hata ayıklama açık mı, kablo veri aktarıyor mu, "izin ver" dedin mi kontrol et.
- **"SSH bağlantısı başarısız":** Telefonda `sshd` çalışıyor mu, IP/port doğru mu, iki cihaz aynı ağda mı, şifre doğru mu bak.
- **"eşleşen paket yok":** Betik hem paket adına hem ekrandaki ada bakar; yine bulamazsa telefondaki paketleri listeler, doğru adı oradan seçersin.
- **"Ana APK alınamadı" / "root/su gerekir":** Uygulama root olmadan okunamıyordur. ADB'de telefonda root izni ver ya da root kullanıcıyla bağlan.
- **"Paket listesi alınamadı":** `pm` çalışmıyor ya da yetki yetmiyordur; root önerilir.

## Bilmende fayda var

- **Parçalı (split) uygulamalar eksiksiz iniyor.** Betik `pm path` ile bütün parçaları bulur. Google Play uygulamalarının çoğu parçalıdır.
- **Her indirilen dosya doğrulanıyor.** Bir parça bile yarım ya da bozuksa betik `[HATA]` verir ve "çıktı eksik" der; artık bozuk dosyaya yanlışlıkla `[OK]` demiyor.
- **Parolayı ekranda görünür yazıyorsun.** SSH bilgisini `KULLANICI:IP:SIFRE` olarak girdiğin için parola yazarken görünür; ortak ya da ekranı paylaşılan bir bilgisayarda dikkat et. Kablo (ADB) yolu parola istemez.
- **Aynı uygulamayı ikinci kez çekersen** aynı adla kaydedilir, eski dosyanın üzerine yazılır. Saklamak istediğini başka klasöre al.
- Yalnızca kendi cihazındaki ya da inceleme iznin olan uygulamalarda kullanmalısın.
