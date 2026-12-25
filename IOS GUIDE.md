# iPhone 8 Rehberi (macOS): Jailbreak, Ekran Yansıtma ve Root Bağlantısı

> **Bu rehber macOS içindir.** Bütün adımlar Apple Silicon (M1) işlemcili, macOS 15.6.1 yüklü bir Mac'te yapıldı. Buradaki komutlar Windows'ta çalışmaz. Windows bilgisayar için en alttaki kısa nota bakabilirsin.

Bu rehber, iPhone 8'e Mac üzerinden nasıl jailbreak atılacağını, telefon ekranının Mac'te nasıl açılıp kontrol edileceğini ve telefona root olarak nasıl bağlanılacağını anlatır.

**Kullanılan ortam**

| | |
|---|---|
| Bilgisayar | MacBook Air M1, macOS 15.6.1 |
| Telefon | iPhone 8 (GSM), iOS 16.7.16 |
| Jailbreak | palera1n v2.4, rootless |
| Ekran yansıtma | TrollVNC 3.2 |

## Başlamadan önce

### Komutlar nerede çalıştırılır?

Bu rehberdeki bütün komutlar telefonda değil, **Mac'teki Terminal uygulamasında** çalıştırılır.

1. Klavyede **Cmd + Boşluk** tuşlarına basınca arama kutusu açılır.
2. **Terminal** yazıp Enter'a basınca siyah ya da beyaz bir yazı penceresi gelir.
3. Komutu kopyalayıp bu pencereye **Cmd + V** ile yapıştırabilir, Enter'a basarak çalıştırabilirsin.

Terminal parola sorduğunda yazdığın karakterler ekranda görünmez. Bu normaldir, yazıp Enter'a basman yeterli.

### Telefon nasıl bağlanır?

Telefonun her işlemde Mac'e kabloyla bağlı olması gerekir. En sorunsuz yol, hub'ın USB-A portuna takılan USB-A → Lightning kablodur. Telefonda "Bu Bilgisayara Güven" sorusu çıkarsa onaylaman gerekir.

### Hangi işi hangi sırayla yapmalısın?

- **Telefon hiç kapanmadıysa** jailbreak hâlâ duruyordur. Doğrudan ekranı yansıtabilir ya da root olarak bağlanabilirsin.
- **Telefon kapanıp açıldıysa** jailbreak gitmiştir. Önce yeniden jailbreak atman, sonra diğer işlere geçmen gerekir.

## Kurulum: gerekli programlar nasıl yüklenir?

Bu bölüm **bir kere** yapılır. Şu anki Mac'inde ve telefonunda hepsi zaten kurulu, o yüzden doğrudan 1. bölüme geçebilirsin. Yeni bir Mac'e geçersen ya da bir şey silinirse buraya dönebilirsin.

### Mac'e kurulacaklar

**1. Homebrew.** Mac'e Terminal'den program kurmaya yarar. Kurulu olup olmadığını şöyle görebilirsin:

```bash
brew --version
```

Sürüm numarası çıkıyorsa kuruludur. `command not found` diyorsa [brew.sh](https://brew.sh) sayfasındaki kurulum komutunu Terminal'e yapıştırıp ekrandaki adımları izleyebilirsin.

**2. iPhone bağlantı araçları.** Mac'in telefonla kablo üzerinden konuşmasını sağlar. Ekran yansıtma ve root bağlantısı bunları kullanır:

```bash
brew install libimobiledevice libusbmuxd
```

**3. palera1n.** Jailbreak'i yapan programdır. Resmi sitesi [palera.in](https://palera.in). Şu komut programı indirir ve kurar:

```bash
/bin/sh -c "$(curl -fsSL https://static.palera.in/scripts/install.sh)"
```

- Başına `sudo` eklememelisin, kurulum bunu kabul etmiyor.
- Hangi sürümü istediğini sorarsa Enter'a basarak kararlı sürümü seçebilirsin.
- `Add ... to your PATH permanently?` diye sorarsa `Y` yazıp Enter'a basman gerekir. Böylece `palera1n` komutu her yerden çalışır.

Terminal'i kapatıp yeniden açtıktan sonra kurulumu şöyle kontrol edebilirsin:

```bash
palera1n --version
```

**4. iphone-ekran.** Bu, internetten inen bir program değil, bu Mac için hazırlanmış küçük bir betiktir. Tek komutla kablo bağlantısını kurup telefon ekranını açar. Yeniden oluşturman gerekirse aşağıdaki bloğun tamamını kopyalayıp Terminal'e yapıştırabilirsin:

```bash
mkdir -p ~/.local/bin
cat > ~/.local/bin/iphone-ekran <<'SON'
#!/bin/bash
# iPhone ekranini kablodan Mac'te acar (TrollVNC)
PORT=15901
if [ "$1" = "kapat" ]; then pkill -f "iproxy -s 127.0.0.1 $PORT:5901" && echo "Baglanti kapatildi." || echo "Zaten kapali."; exit 0; fi
if ! /opt/homebrew/bin/idevice_id -l 2>/dev/null | grep -q .; then echo "iPhone gorunmuyor: kabloyu tak, kilidi ac."; exit 1; fi
if ! lsof -nP -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then
  nohup /opt/homebrew/bin/iproxy -s 127.0.0.1 $PORT:5901 >/dev/null 2>&1 &
  sleep 1
fi
if ! (sleep 1) | nc -w 3 127.0.0.1 $PORT 2>/dev/null | head -c 3 | grep -q RFB; then echo "TrollVNC yanit vermiyor. Telefon yeniden basladiysa once: palera1n -l"; exit 1; fi
open "vnc://127.0.0.1:$PORT" && echo "Ekran aciliyor."
SON
chmod +x ~/.local/bin/iphone-ekran
```

### Telefona kurulacaklar

Bunlar için telefonun önce jailbreak'li olması gerekir. Yani sıfırdan kuruyorsan **önce 1. bölümdeki jailbreak'i yapıp** sonra buraya dönmelisin.

**1. Sileo.** Jailbreak'li telefonun uygulama mağazasıdır. Ana ekrandaki **palera1n** uygulamasını açıp Sileo'yu kurabilirsin. Kurulum sırasında belirlediğin parola, 4. bölümde anlatılan **sudo parolasıdır**.

**2. OpenSSH.** Telefona root olarak bağlanmak için gerekir. Sileo'da `openssh` diye aratıp kurabilirsin. Yeni kurulan OpenSSH Wi-Fi'dan da erişilebilir olur, o yüzden root parolanın kolay tahmin edilmemesi önemlidir.

**3. TrollVNC.** Telefon ekranını Mac'e gönderir. Havoc mağazasında paralı, ama geliştiricisi aynı paketi GitHub'da ücretsiz yayınlıyor:

1. Telefonda Safari'den [TrollVNC sürümler sayfasını](https://github.com/OwnGoalStudio/TrollVNC/releases/latest) açıp adı **`iphoneos-arm64.deb`** ile biten dosyayı indir. `arm` ve `arm64e` ile bitenler bu telefona uygun değil.
2. Dosyalar uygulamasında indirilen dosyaya basıp Paylaş → Sileo'yu seçerek kurabilirsin. Kurulum sırasında istenen ek paketleri kabul etmen gerekir.
3. Telefonda Ayarlar → TrollVNC'ye girip şunları ayarla:

   | Ayar | Değer |
   |---|---|
   | Enabled | Açık |
   | Bind Address | `127.0.0.1` (yalnızca kablodan erişilsin diye) |
   | TCP Port | `5901` |
   | Full-access Password | Kendi belirleyeceğin, en fazla 8 karakterlik bir parola |
   | View-only | Kapalı |
   | Scale | `0.5` (daha akıcı görüntü için) |

4. Apply'a, ardından Restart'a basınca ayarlar geçerli olur.

TrollVNC kurulur kurulmaz parolasız çalışmaya başlar. Bu yüzden parolayı ve Bind Address'i hemen ayarlamak iyi olur.

## 1. Jailbreak nasıl atılır?

palera1n'in jailbreak'i kalıcı değildir, telefon her kapandığında gider. Yüklediğin tweak'ler ve ayarlar silinmez, yeniden jailbreak attığında geri gelirler.

**Hazırlık:** Telefonun şarjının en az %20 olması, açık ve kabloya takılı durması iyi olur. Şarj azken telefon işlemin ortasında kapanabilir.

**Adımlar:**

1. Mac'te Terminal'i açıp şu komutu çalıştır (`command not found` derse yukarıdaki Kurulum bölümünden palera1n'i yüklemen gerekir):

   ```bash
   palera1n -l
   ```

   Telefon kurtarma moduna geçer, ekranında kablo ve bilgisayar simgesi belirir.

2. Terminalde `Press Enter when ready for DFU mode` yazısı çıkınca telefonu eline alıp Enter'a basabilirsin. Kısa bir geri sayım başlar. Bu sırada telefona değil, terminaldeki yazıya bakmak işini kolaylaştırır.

3. `Hold volume down + side button` yazınca **ses kısma tuşu ile yan tuşa birlikte** basılı tutman gerekir.

4. Yazı `Hold volume down button` olunca **yan tuşu bırakıp** yalnızca ses kısma tuşunu tutmaya devam edersin.

5. `Device entered DFU mode successfully` yazınca ses kısma tuşunu da bırakabilirsin. Telefonun ekranı simsiyah olur, bu beklenen durumdur.

6. Terminalde **`Checkmate!`** yazısını görünce **kabloyu telefondan çıkarıp hemen geri takman** gerekir. Bu Mac'te jailbreak ancak bu şekilde tamamlandı. Bunun için yaklaşık 20 saniyen var.

7. Gerisini palera1n kendisi yapar. Terminalde `Booting Kernel...` yazısı çıkar ve telefon kendiliğinden açılır.

Telefon açıldığında ana ekranda **palera1n** ve **Sileo** uygulamalarını görüyorsan jailbreak tamamdır. Tweak'ler çalışmıyorsa palera1n uygulamasından Respring yapabilirsin.

### Jailbreak tutmazsa

İlk denemede olmaması çok normaldir, genelde sebebi tuş zamanlamasıdır.

- **Elma logosu çıktıysa** yan tuşu biraz geç bırakmışsındır. palera1n çoğunlukla kendisi başa döner ve yeniden Enter'a basmanı bekler.
- **`Checkmate!` sonrasında takıldıysa** kabloyu çıkarıp takmayı bir kez daha deneyebilirsin.
- **Telefon siyah ekranda kaldıysa** zorla yeniden başlatabilirsin: ses açma tuşuna basıp bırak, ses kısma tuşuna basıp bırak, sonra elma logosu çıkana kadar yan tuşu basılı tut. Telefon açılınca komutu tekrar çalıştırabilirsin.

## 2. Telefonun ekranı Mac'e nasıl yansıtılır?

Telefondaki **TrollVNC**, ekranı kablo üzerinden Mac'e gönderir. Mac'in kendi Ekran Paylaşma uygulaması da bu görüntüyü açar. Böylece telefonu fare ve klavyeyle kontrol edebilirsin.

**Adımlar:**

1. Telefonun kabloyla bağlı, jailbreak'li ve kilidinin açık olduğundan emin ol.
2. Mac'te Terminal'i açıp şu komutu çalıştır:

   ```bash
   iphone-ekran
   ```

3. Açılan pencere parola sorarsa **TrollVNC parolanı** girmen gerekir. Parolayı anahtar zincirine kaydedersen bir sonraki sefer sormaz.

Bağlantı arka planda çalıştığı için komuttan sonra Terminal'i kapatabilirsin. İşin bittiğinde bağlantıyı tamamen kapatmak istersen:

```bash
iphone-ekran kapat
```

### Telefon Mac'ten nasıl kontrol edilir?

| Yapmak istediğin | Mac'te karşılığı |
|---|---|
| Dokunmak | Sol tık |
| Kaydırmak | Basılı tutup sürüklemek ya da fare tekerleği |
| Ana ekrana dönmek | Sağ tık (trackpad'de iki parmakla tıklamak) |
| Açık uygulamaları görmek | Hızlıca iki kez sağ tık |
| Geri gitmek | Ekranın sol kenarından sağa sürüklemek ya da sol üstteki "Geri" yazısına tıklamak |
| Ekranı kilitlemek ya da açmak | Orta tık |
| Yazı yazmak | Mac'in klavyesi |

### Ekranla ilgili sorun çıkarsa

- **Görüntü yavaş ya da bulanıksa** telefonda Ayarlar → TrollVNC → **Scale** değerini değiştirebilirsin. Şu an 0.5. Değer küçüldükçe hızlanır, büyüdükçe netleşir. Değişiklikten sonra Apply, ardından Restart'a basman gerekir.
- **Görüntü donduysa** Ekran Paylaşma'yı Cmd + Q ile kapatıp `iphone-ekran` komutunu yeniden çalıştırabilirsin.
- **Görüntü var ama tıklamalar işlemiyorsa** Ekran Paylaşma'nın Görüntü menüsünden Kontrol modunu seçebilirsin.
- **"iPhone gorunmuyor" yazıyorsa** kablo tam takılı değildir ya da telefonun kilidi kapalıdır.
- **"TrollVNC yanit vermiyor" yazıyorsa** telefon büyük ihtimalle yeniden başlamış, jailbreak gitmiştir. 1. bölümdeki adımlarla yeniden jailbreak atman gerekir.

## 3. Telefona root olarak nasıl bağlanılır?

Root, telefondaki en yetkili kullanıcıdır. Bu bağlantıyla telefonun içinde komut çalıştırabilirsin.

1. Mac'te Terminal'i açıp şu komutu çalıştır:

   ```bash
   (iproxy -s 127.0.0.1 2222:22 >/dev/null 2>&1 &); sleep 1; ssh -p 2222 root@127.0.0.1
   ```

2. İlk bağlantıda `Are you sure you want to continue connecting?` diye sorabilir. `yes` yazıp Enter'a basman yeterli.
3. Ardından **root parolanı** girersin.

Bağlandıktan sonra yazdığın komutlar artık Mac'te değil, **telefonda** çalışır. Root'un her dosyayı silme yetkisi olduğu için, ne yaptığını bilmediğin bir komutu burada çalıştırmamak iyi olur. Çıkmak için `exit` yazabilirsin.

Root yetkisi gerekmeyen işlerde komuttaki `root` yerine `mobile` yazarak normal kullanıcıyla da bağlanabilirsin.

## 4. Hangi parola nerede kullanılıyor?

Birbirine benzeyen üç ayrı parola var:

| Parola | Ne zaman sorulur? |
|---|---|
| **sudo parolası** (mobile kullanıcısının) | Telefonda `sudo` ile başlayan bir komut çalıştırınca |
| **root parolası** | Telefona root olarak bağlanınca |
| **TrollVNC parolası** | Telefon ekranını Mac'te açınca |

Güvenlik için parolaların kendisi bu rehberde yazmıyor. Mac'teki Parolalar uygulamasında saklayabilirsin.

## 5. Yapmaman gerekenler

- **iOS'u güncellememelisin.** Yeni sürümde jailbreak çalışmayabilir ve eski sürüme dönemeyebilirsin.
- **Ekran parolası ya da Touch ID açmamalısın.** iPhone 8'de jailbreak'liyken çalışmazlar, sonraki jailbreak'lerin de tutmamasına yol açabilirler.
- **Jailbreak'liyken "Tüm İçerikleri ve Ayarları Sil"i kullanmamalısın.** Telefonu sıfırlaman gerekirse önce jailbreak'i kaldırmak gerekir.
- **Rootful ile rootless'ı karıştırmamalısın.** Bu telefonda rootless kullanılıyor, o yüzden "create fakefs" adımına da gerek yok.

## 6. Bilmende fayda var

**Güvenlik:** SSH ve TrollVNC yalnızca kablo üzerinden çalışacak şekilde ayarlandı. Aynı Wi-Fi'daki biri telefona bu yollarla bağlanamaz, sen de Wi-Fi'dan bağlanamazsın. Sileo'dan OpenSSH'ı günceller ya da yeniden kurarsan SSH tarafındaki bu ayar sıfırlanabilir. Eski SSH ayarlarının yedeği telefonda `/var/jb/etc/ssh/` klasöründeki `.yedek` uzantılı dosyalarda duruyor.

**Windows bilgisayarla jailbreak:** Mac yanında değilse SanDisk flash bellekteki palen1x'i eskisi gibi kullanabilirsin. Bilgisayarı flash'tan başlatıp yalnızca **rootless** seçmen yeterli. Bu flash yalnızca Intel/AMD işlemcili bilgisayarlarda açılır, M1 Mac'te açılmaz.
