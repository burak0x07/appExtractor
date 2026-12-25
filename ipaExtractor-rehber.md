# ipaExtractor Rehberi (macOS + iPhone)

> Bu rehber **macOS** içindir. ipaExtractor yalnızca **jailbreak'li iPhone ve iPad** ile çalışır. Android için apkExtractor kullanılır.

## Nedir, ne işe yarar?

ipaExtractor, iPhone'da yüklü bir uygulamayı **IPA** dosyası olarak Mac'e çeken bir Python betiğidir.

App Store uygulamaları telefonda şifreli durur, dosyayı olduğu gibi kopyalarsan kodunu inceleyemezsin. Betik uygulamayı telefonda açar, bellekte çözülmüş hâlini **frida** ile alır ve şifresiz bir IPA oluşturur. Bu dosyayı Ghidra, Hopper ya da class-dump gibi araçlarla inceleyebilirsin.

## Neler gerekiyor?

**Telefonda:**
- Jailbreak (telefon yeniden başladıysa önce `palera1n -l`)
- Sileo'dan **OpenSSH**
- Sileo'dan **Frida** (kaynak: `https://build.frida.re`)

**Mac'te:**
- Python 3 ile `frida`, `paramiko`, `scp` ve `tqdm` paketleri
- Betiğin yanında `ipaExtractor_lib` klasörü
- Kabloyla bağlanmak için `iproxy` (`brew install libusbmuxd`)

Mac'teki frida ile telefondaki frida'nın **sürümü aynı olmalıdır**. Farklıysa betik seni uyarır ve devam etmek isteyip istemediğini sorar.

## Kurulum (bir kere yapılır)

Komutları Mac'te Terminal'e (Cmd + Boşluk → Terminal) yazman gerekir.

**1.** Betiği indir:

```bash
mkdir -p ~/pentest && curl -fsSL -o ~/pentest/ipaExtractor.py https://raw.githubusercontent.com/burak0x07/Mobile-Pentest-Toolkit/refs/heads/main/ipaExtractor.py
```

**2.** Yardımcı klasörü kur. Asıl çekme işini açık kaynaklı [frida-ios-dump](https://github.com/AloneMonkey/frida-ios-dump) yapar, betik onu `ipaExtractor_lib` adıyla yanında arar:

```bash
git clone https://github.com/AloneMonkey/frida-ios-dump.git ~/pentest/ipaExtractor_lib
```

```bash
cd ~/pentest/ipaExtractor_lib && npm install
```

`npm: command not found` derse önce `brew install node` çalıştırman gerekir.

**3.** Python paketlerini kur. `17.32.1` yerine telefonundaki Frida sürümünü yazmalısın (Sileo'da Frida'nın sayfasında görünür):

```bash
python3 -m pip install --user frida==17.32.1 paramiko scp tqdm
```

## Nasıl çalıştırılır?

Önce telefonun kilidini aç ve işlem bitene kadar ekranın kapanmamasına dikkat et.

### Kabloyla (SSH'ı yalnızca kabloya açık olan telefonlar için)

Telefonu kabloyla bağla. Önce kablo tünelini aç, bu sekme açık kalsın:

```bash
iproxy -s 127.0.0.1 2222:22
```

Başka bir Terminal sekmesinde betiği çalıştır:

```bash
python3 ~/pentest/ipaExtractor.py
```

Bağlantı bilgisi olarak `mobile:127.0.0.1:2222` yazarsın.

### Wi-Fi ile (SSH'ı ağa açık olan telefonlar için)

Mac ile telefon aynı ağdaysa doğrudan çalıştırabilirsin:

```bash
python3 ~/pentest/ipaExtractor.py
```

Bağlantı bilgisi olarak telefonun adresini yazarsın, örneğin `mobile:192.168.1.103`. Adresi Ayarlar → Wi-Fi → bağlı olduğun ağın yanındaki (i) simgesinde görebilirsin.

### Betiğin sorduğu sorular

| Soru | Ne yazılır? | Örnek |
|---|---|---|
| Bağlantı bilgisi | `KULLANICI:IP[:PORT]` | `mobile:127.0.0.1:2222` |
| Şifre | Gizli sorulur, ekranda görünmez | — |
| Uygulama | Ekrandaki adı, paket adı ya da bir parçası | `ikon` veya `com.enerjisa.bendenbize` |
| Kayıt klasörü | Mac'teki klasör, yoksa oluşturulur | `~/Desktop/ipa` |

- **Şifre ayrı ve gizli sorulur.** `mobile` kullanıcısının şifresi, telefondaki **sudo parolasıdır**. İstersen `root` ve root parolasıyla da bağlanabilirsin. Mac'inde telefona SSH anahtarı tanımlıysa şifreyi boş geçebilirsin.
- Birden fazla uygulama eşleşirse numaralı bir liste çıkar, istediğinin numarasını yazarsın.
- Uygulama o an açıksa betik onu önce kapatır, sonra temiz başlatır. Çekme sırasında uygulama kendiliğinden açılır, bu normaldir.

## Çıktıyı nasıl okumalısın?

IPA, seçtiğin klasöre `UygulamaAdı-sürüm.ipa` olarak kaydedilir. Aynı ad varsa üzerine yazılmaz, sonuna `-2`, `-3` eklenir.

Betik son olarak IPA içindeki **bütün ikilileri** (ana ikili, framework'ler, eklentiler) kontrol eder:

- `[OK] Bütün ikililer şifresiz` — dosya statik analize tamamen hazırdır.
- `[OK] Ana ikili şifresiz. Ancak ... ek ikili hâlâ şifreli` — ana kodu inceleyebilirsin, ama listelenen framework'ler şifreli kalmıştır. Bazı uygulamalarda olağandır.
- `[HATA] Ana ikili hâlâ şifreli` — IPA işe yaramaz, yeniden denemelisin.

## Sorun çıkarsa

- **"SSH bağlantısı başarısız":** Telefon jailbreak'li mi, kablo takılı mı, şifre doğru mu kontrol edebilirsin. Kabloyla bağlanıyorsan `iproxy` sekmesinin açık olması gerekir.
- **"ipaExtractor_lib/dump.py bulunamadı" ya da "frida-objc-bridge eksik":** Kurulumun 2. adımını (git clone + npm install) yapman gerekir. Betik ekranda tam komutu yazar.
- **"SÜRÜM UYUŞMAZLIĞI":** Ekranda yazan `pip install frida==...` komutunu çalıştırıp sürümleri eşitlemen gerekir.
- **"frida-server bulunamadı" ya da "başlatılamadı":** Sileo'dan Frida'yı kurabilir, kuruluysa yeniden kurmayı deneyebilirsin.
- **"eşleşen uygulama yok":** Betik telefondaki uygulamaları listeler, doğru adı oradan bulabilirsin.
- **"Dump başarısız":** Telefonun kilidini açıp uygulamayı tamamen kapatıp yeniden deneyebilirsin. Jailbreak algılayan uygulamalar kendini kapatabilir; bu durumda betik tek başına yetmeyebilir.

## Bilmende fayda var

- **Şifre artık ekranda ve işlem listesinde görünmez.** Eski sürümde çekme sırasında Mac'in işlem listesinde (`ps`) görünebiliyordu; şimdi gizli soruluyor ve yardımcı araca güvenli biçimde aktarılıyor.
- **Çıkan IPA doğrudan başka bir telefona kurulmaz.** Yeniden imzalanması gerekir. Dosya inceleme amaçlıdır.
- Yalnızca kendi uygulamalarında ya da test etme iznin olan uygulamalarda kullanmalı, çıkan IPA'ları başkalarıyla paylaşmamalısın.
