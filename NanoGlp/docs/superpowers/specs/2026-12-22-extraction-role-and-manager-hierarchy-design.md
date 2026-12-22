# Teknisyen (Ekstraksiyon) Rolü & Bağlı Yönetici Hiyerarşisi (`manager_id`) Tasarım Dokümanı

**Tarih:** 22.12.2026  
**Dal:** `feat/tree-authorization` (mevcut Yetki Ağacı dalı üzerine katkılı geliştirme)  
**Onay Durumu:** Kullanıcı tarafından onaylandı (`22.12.2026`).

---

## 1. Amaç ve Problem

1. **Ekstraksiyon Görev Ayrımı (`EXTRACTION_TECHNICIAN`):** Laboratuvarda tüm GLP çalışmalarındaki ekstraksiyon adımlarını tek yetkin personel (Koray — aynı zamanda `TRM_KABUL` Numune Kabul sorumlusu) yürütmektedir. Bugüne kadar tüm şablonlardaki `Ekstraksiyon` adımları genel `TECHNICIAN` rolüne bağlıydı; bu yüzden Koray'a `TECHNICIAN` verilseydi uygulama/gözlem/skorlama adımlarına da atanacaktı. Yeni `EXTRACTION_TECHNICIAN` (`Teknisyen (Ekstraksiyon)`) rolüyle Koray yalnız ekstraksiyon adımlarına atanacak, yeni eklenecek 2 teknisyen ise doğrudan `TECHNICIAN` rolüyle uygulama ve gözlem adımlarını üstlenecektir.
2. **Bağlı Yönetici / Eskalasyon Zinciri (`users.manager_id`):** İleride eklenecek 24 saatlik uygulama içi + e-posta bildirim eskalasyonu için (ör. `Teknisyen → Ezgi Nur Akın → Emine → Yiğit Kadir (SYSADMIN)`) kullanıcılar arası hiyerarşik yönetici bağı kurulmalıdır. Bugünkü teslim yalnız veri modeli, döngü korumalı API, Denetim İzi ve Yetki Ağacı / Kullanıcı Yönetimi arayüzünü kapsar; bildirim tetik kuralları kullanıcının hazırlayacağı listeye göre sonraki fazda eklenecektir.

---

## 2. Yaklaşım Seçimi

- **Seçilen Yaklaşım (Katkılı Genişletme):** Mevcut `users` tablosuna nullable `manager_id` FK sütunu eklemek, `EXTRACTION_TECHNICIAN` rolünü `UserRole` + `role_permissions` + `permission_catalog.py` tek kaynak kataloğuna eklemek ve `scheduling_engine.py` ile tüm şablon ekstraksiyon adımlarını bu role yönlendirmek.
- **Neden Alternatifler Uygun Değil:**
  - *Ayrı eskalasyon/organizasyon tablosu:* Mevcut `users` ve `/api/v1/users/auth-tree` modeliyle çift kaynak (split-brain) yaratır ve Yetki Ağacı düzenlemesini karmaşıklaştırır.
  - *Ekstraksiyonu kullanıcı adıyla (Koray) sabitlemek:* GLP rol tabanlı planlama ve personel değişikliği ilkelerine aykırıdır; rol tabanlı çözüm gelecekte ikinci bir ekstraksiyon teknisyeni eklendiğinde otomatik ölçeklenir.

---

## 3. Kapsam, Kısıtlar ve Değişmezler

### Kapsam Dışı (Bu Fazda Yapılmayacaklar)
- 24 saatlik otomatik eskalasyon bildirim tetiklerinin (cron/scheduler) yazılması — kullanıcının bildirim listesini hazırlamasından sonraki faza bırakıldı (`PROJECT_CONTEXT.md`'ye kaydedilir).
- Canlı `nanolab_glp.db` içindeki demo `Teknisyen 1/2` hesaplarının otomatik silinmesi/değiştirilmesi (`AGENTS.md` kuralı: canlı açılış mevcut hesapları asla değiştirmez veya tohumlamaz).
- Hemoliz (`ISO_10993_4_HEMO`) protokolünün yayına alınması — yalnız şablon adım rolü geleceğe hazır olacak şekilde `EXTRACTION_TECHNICIAN` yapılır; hazırlık durumu (`PROTOCOL_NOT_READY`) korunur.

### Değişmezler ve Güvenlik Kuralları
1. **Canlı SQLite Güvenliği:** `users.manager_id` tamamen katkılıdır (`ALTER TABLE users ADD COLUMN manager_id INTEGER` + `CREATE INDEX IF NOT EXISTS ix_users_manager_id`).
2. **Sıkı `SYSADMIN` Yetkisi:** `manager_id` yalnızca `SYSADMIN` tarafından atanabilir/değiştirilebilir; değişiklikler `AuditLog` (`CREATE_USER` / `UPDATE_USER`) içinde eski → yeni değerleriyle kaydedilir.
3. **Döngü ve Silme Koruması:** Kendi kendine atama (`user.id == manager_id`), çok adımlı döngü (`A → B → C → A`), pasif/var olmayan yönetici `400` ile reddedilir. Bir yönetici silinirse ona bağlı alt kullanıcıların `manager_id` alanı `None` olarak temizlenir.
4. **Koray Çift Rol İzolasyonu (`TRM_KABUL` + `EXTRACTION_TECHNICIAN`):**
   - `EXTRACTION_TECHNICIAN`, `EXCLUDED_WORKLOAD_ROLES`, `EXCLUDED_PERSONNEL_ROLES` ve `NON_OPERATOR_ROLES` dışında tutulur; böylece Koray iş yükünde ve ham veri girişinde yer alır.
   - Uygulama/gözlem/terminasyon adımları `UserRole.TECHNICIAN` istediği için Koray (`TECHNICIAN` rolü olmadan) bu adımlara asla atanmaz; yalnızca `UserRole.EXTRACTION_TECHNICIAN` adımlarına atanır.
5. **Şablon Kapsamı:** `templates.py` içindeki tüm `step_type == "Ekstraksiyon"` adımları (`ISO_10993_23_IC` #2, `ISO_10993_10_SENS` #2/#6/#10, `ISO_10993_11_ACUTE` #2, `ISO_10993_11_PYRO` #2, `ISO_10993_11_SUBACUTE` #2, `ISO_10993_11_SUBCHRONIC` #2) ve `ISO_10993_4_HEMO` #1 adımı `roles=(UserRole.EXTRACTION_TECHNICIAN,)` kullanır.
6. **Planlama Önceliği ve Güvenli Geçiş:**
   - DB'de en az 1 aktif `EXTRACTION_TECHNICIAN` varsa, tüm ekstraksiyon adımları **yalnızca** bu havuzdan atanır (normal `TECHNICIAN` asla karıştırılmaz); yedek teknisyen devri de yalnız bu havuzdan seçilir.
   - DB'de henüz hiç aktif `EXTRACTION_TECHNICIAN` tanımlı değilse (ör. canlı geçişte Koray'a henüz atanmadan önceki kısa aralık ve mevcut eski testler), planlama kırılmaması için geçici olarak `TECHNICIAN` havuzuna düşer.
   - Mevcut devam eden/onaylı eski çalışmalarda adım 2'de zaten `TECHNICIAN` atanmışsa çakışma motoru geriye dönük sahte `CRITICAL QUALIFICATION_MISMATCH` üretmez.

---

## 4. API ve Arayüz Sözleşmesi

- **`UserOut` & `GET /api/v1/users/auth-tree`:**
  - `manager_id: Optional[int]`
  - `manager_name: Optional[str]`
  - `escalation_chain: List[{id, full_name, username, role_label, is_sysadmin, is_auto_fallback}]`
- **`UserCreate` & `UserUpdate`:** `manager_id: Optional[int] = None` (`model_fields_set` ile açıkça `null` gönderilerek bağ kaldırılabilir).
- **UI (`AuthUserOverrideEditor.jsx`, `UserManagement.jsx`, `AuthTreeSidebar.jsx`, `Personnel.jsx`, `format.js`):**
  - Yetki Ağacı kişi panelinde **"Bağlı Olduğu Yönetici (Eskalasyon Zinciri)"** seçici + anlık canlı eskalasyon zinciri görseli.
  - Kullanıcı Oluştur / Düzenle modalında **"Bağlı Olduğu Yönetici"** seçici (döngü-güvenli liste).
  - Kullanıcı listesinde ve ağaç kenar çubuğunda kompakt üst yönetici bilgisi.
  - `Teknisyen (Ekstraksiyon)` rolü `Laboratuvar` dalında ve Personel İş Yükü / Kullanıcı rolleri listesinde eksiksiz etiketli (`Teknisyen (Ekstraksiyon)`, kısa: `Ekstr. Tek.`).
