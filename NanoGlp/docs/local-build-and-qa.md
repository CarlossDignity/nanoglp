# Ön yüz derlemesi ve yerel QA

## Docker ile çalışan sunucu

Dockerfile, Node aşamasında `npm ci` ve `npm run build` çalıştırır.
Runtime image'a yalnız bu aşamanın yeni `dist` çıktısı kopyalanır.
Docker Compose ile `up -d --build` kullanılan mevcut sunucuda eski Git paketi sunulmaz.

Sunucudaki `.env`, Compose override, `backend/data` ve `backend/uploads`
yerel çalışma verileridir. Bu yönerge sunucuda geçiş, geri yükleme veya deploy çalıştırmaz.

## Docker dışında FastAPI ile arayüz sunma

Derlenmiş `frontend/dist` bir kaynak dosya değildir. Önceden Git'te bulunan paket
kaynak kodun gerisinde kalabildiği için takipten çıkarılmıştır; `.gitignore` zaten
bu dizini dışlar. Logo kaynağı `frontend/public/nanolab-logo.png` içinde korunur.

Klonladıktan veya ön yüz değişikliği çektikten sonra frontend dizininde:

```sh
npm ci
npm run build
```

Sonra backend dizininden API'yi başlatın. FastAPI arayüzü yerel `frontend/dist`
dizininden sunar; build yapılmadan güncel arayüzün sunulması beklenmez.
Alternatif geliştirme akışı: frontend'de `npm run dev`, ayrı terminalde yerel test API'si.

## İzole QA sırası

Gerçek `nanolab_glp.db`, uploads, `.env` ve çalışan uygulamaya dokunmayın.
Ayrı worktree ve geçici test veritabanı/yükleme dizini kullanın.
Önce frontend'i **varsayılan dist hedefine** derleyin; Chrome testleri API'nin sunduğu
bu paketi kullanır. Yalnız başka bir scratch dizinine build etmek, FastAPI'nin
varsayılan arayüzünü güncellemez.

Frontend dizininde:

```sh
npm ci
npm run build
node --test tests/*.test.mjs
```

Windows PowerShell joker karakteri genişletmezse:

```powershell
$qaTestFiles = Get-ChildItem -LiteralPath tests -Filter *.test.mjs -File |
    Select-Object -ExpandProperty FullName
node --test $qaTestFiles
```

Backend dizininde:

```sh
python -m unittest discover -s tests -p "test_*.py" -v
python tests/verify_engine.py
```

Tarayıcı testleri Chrome/Edge yoksa mevcut kurala göre atlanır; atlanan test
geçmiş sayılmaz. Chrome varsa eksik build açık hata verir.
CDP sekmesi göründüğünde origin hâlâ about:blank olabilir; localStorage yazmadan
önce test uygulamasının **tam origin** adresi ve sayfa hazırlığı beklenir.

## E-posta düzeltmesinin sınırı

Yeni e-posta kayıtları ve açık güncellemeler küçük harfle saklanır;
tekillik tüm yazma yollarında büyük/küçük harf duyarsız kontrol edilir.
Mevcut kullanıcılar otomatik birleştirilmez, silinmez veya topluca güncellenmez.
Eski veride birden fazla kullanıcıya karşılık gelen e-posta ile giriş,
rastgele hesabı seçmek yerine normal başarısız giriş yanıtı verir.
Bu durumda kullanıcı adıyla giriş yapılabilir; çakışan e-posta yönetici tarafından
açıkça düzeltilmelidir.
