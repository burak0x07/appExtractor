# apkExtractor Rehberi (macOS + Android)

> Bu rehber **macOS** içindir. apkExtractor yalnızca **Android** cihazlarla çalışır, iPhone'dan uygulama çekemez.

## Nedir, ne işe yarar?

apkExtractor, Android telefonda yüklü bir uygulamanın kurulum dosyasını (**APK**) Mac'e kopyalayan bir Python betiğidir. Çektiğin APK'yı jadx ya da apktool gibi araçlarla inceleyebilirsin.

Telefona SSH ile bağlanır, senin yüklediğin uygulamaları listeler, aradığını bulup APK'sını indirir ve dosyanın sağlam olup olmadığını kontrol eder. Telefondaki uygulamayı silmez ya da değiştirmez.

## Neler gerekiyor?

- **Mac'te:** Python 3 ve `paramiko` paketi
- **Android'de:** Çalışan bir SSH sunucusu. Root şart değil, ama root'suz bazı telefonlarda uygulama listesi alınamayabilir.
- **Bağlantı:** Mac ile telefonun aynı ağda olması

## Kurulum (bir kere yapılır)

### Mac'te

Terminal'i açıp (Cmd + Boşluk → Terminal) betiği indirebilirsin:

```bash
mkdir -p ~/apkExtractor && curl -fsSL -o ~/apkExtractor/apkExtractor.py https://raw.githubusercontent.com/burak0x07/appExtractor/refs/heads/main/apkExtractor.py
```

Ardından gereken paketi kurabilirsin. Bu Mac'te zaten kurulu, yeni bir Mac'te gerekir:

```bash
python3 -m pip install --user paramiko
```

### Android'de

En kolay yol **Termux** uygulamasıdır. Termux'u açıp sırayla şunları yazabilirsin:

1. `pkg install openssh` SSH sunucusunu kurar.
2. `passwd` bağlanırken kullanacağın parolayı belirler. Parolada iki nokta (`:`) olmamalı, betik bunu ayraç olarak kullanıyor.
3. `whoami` kullanıcı adını gösterir (`u0_a123` gibi).
4. `sshd` sunucuyu başlatır. Termux **8022** portunu kullanır.

Telefonun IP adresini Ayarlar → Wi-Fi → bağlı olduğun ağın ayrıntılarında görebilirsin.

## Nasıl çalıştırılır?

Mac'te Terminal'e şunu yaz:

```bash
python3 ~/apkExtractor/apkExtractor.py
```

Betik sana sırayla üç şey sorar:

| Soru | Ne yazılır? | Örnek |
|---|---|---|
| Bağlantı bilgisi | `KULLANICI:IP:SIFRE:PORT` | `u0_a123:192.168.1.50:parolam:8022` |
| Uygulama | Paket adı ya da bir parçası | `ikon` veya `com.enerjisa.ikon` |
| Kayıt klasörü | Mac'teki klasör, yoksa oluşturulur | `~/Desktop/apk` |

- Port yazmazsan **22** kullanılır. Termux'ta sonuna `:8022` eklemen gerekir.
- Birden fazla uygulama eşleşirse numaralı bir liste çıkar, istediğinin numarasını yazabilirsin.
- Telefon root'luysa Magisk root izni sorabilir.

Sonunda `[OK]` ile başlayan satırı görürsen APK seçtiğin klasöre `paket.adı.apk` olarak kaydedilmiştir.

## Sorun çıkarsa

- **"SSH bağlantısı başarısız":** Telefonda `sshd` çalışıyor mu, IP ve port doğru mu, iki cihaz aynı ağda mı kontrol edebilirsin.
- **"Eşleşen paket yok":** Betik uygulamanın ekranda görünen adına değil, **paket adına** bakar. Hata verince telefondaki paketleri listeler, doğru adı oradan bulabilirsin. Telefonla gelen sistem uygulamaları listede çıkmaz.
- **"Paket listesi alınamadı":** SSH kullanıcısının yetkisi yetmiyordur. Root kullanıcıyla deneyebilir ya da aşağıdaki adb yolunu kullanabilirsin.
- **"Eksik Python paketi: paramiko":** Kurulumdaki `pip install` komutunu çalıştırman gerekir.

## Bilmende fayda var

- **Parola ekranda görünür.** Bağlantı bilgisini yazarken parolan gizlenmez, ekran paylaşırken dikkat etmelisin.
- **Parçalı uygulamalarda yalnızca ana APK iner.** Google Play uygulamalarının çoğu birkaç parçadan (split APK) oluşur. Betik bunları da çekmeyi amaçlıyor, ama kullandığı `pm list packages -f` komutu yalnızca `base.apk` yolunu verdiği için parçaları bulamıyor. Kodu jadx ile incelemek için ana APK çoğunlukla yeter, ama bu dosya başka bir telefona kurulmayabilir.
- **İşin bitince SSH'ı kapatabilirsin.** Termux'ta `pkill sshd` yeterli.
- Yalnızca kendi cihazındaki ya da inceleme iznin olan uygulamalarda kullanmalısın.

## Alternatif: kabloyla, SSH'sız

Telefonda USB hata ayıklama açıksa aynı işi `adb` ile de yapabilirsin. Bu yol split parçalarını da gösterir.

Paket adını bulmak için (`ikon` yerine aradığın kelimeyi yaz):

```bash
adb shell pm list packages -3 | grep -i ikon
```

Uygulamanın bütün APK yollarını görmek için:

```bash
adb shell pm path com.enerjisa.ikon
```

Çıkan her yolu, başındaki `package:` kısmı olmadan şöyle çekebilirsin:

```bash
adb pull /data/app/.../base.apk ~/Desktop/
```
